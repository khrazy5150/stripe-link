import os
import re

from stripe_link.common import error_response, header_value, json_response, query_params
from stripe_link.domain.experiments import (
    experiment_route_block,
    running_experiment_for,
    variant_of_running_experiment,
)
from stripe_link.repositories.documents import experiments_repository
from stripe_link.domain.custom_domains import (
    creator_host_key, normalize_domain, normalize_route_path, route_target)
from stripe_link.repositories.documents import RepositoryError, custom_domains_index_repository
# public_url comes from `artifacts`, NOT `publishing`. It is the same three-line function, and importing
# it from publishing cost 383ms of cold start on the hot path of every custom domain (measured
# 2026-10-25) to pull in a publish pipeline this handler never runs.
from stripe_link.runtime.artifacts import artifact_paths, public_url
from stripe_link.sabbath_site import closure_for_site

# A root-level well-known file (robots.txt, sitemap.xml, or an IndexNow key) — served from a sibling artifact
# under the homepage page_id. Single path segment only: no directories, no traversal.
_WELL_KNOWN_PATH = re.compile(r"^/[A-Za-z0-9._-]+\.(txt|xml)$")


def sabbath_closed_url(record, closure) -> str:
    """The closed page's URL, carrying what it needs to SAY -- nothing it needs to decide.

    Empty when there is no API base configured, which leaves the store serving normally: a tenant whose
    shop stayed open through their Sabbath has a setting that did not work, while one whose shop went
    blank has lost the week's trade.
    """
    base = os.environ.get("PUBLIC_API_BASE_URL", "").rstrip("/")
    if not base:
        return ""
    from urllib.parse import urlencode

    query = urlencode({
        "until": closure.resume_at.isoformat(),
        "tz": closure.timezone_name or "UTC",
        "store": str(record.get("site_name") or record.get("domain") or ""),
    })
    return f"{base}/sabbath/closed?{query}"


def _funnel_artifact_page_id(base_page_id, entry, funnel_step):
    """The synthetic post-purchase funnel artifact a reserved funnel slug serves (plans/SALES_FUNNELS.md P2b).
    Derived from the base sales page_id + the entry's `funnel_role`/`strategy` + the request's funnel_step, to
    match what the publisher synthesizes: `{base}__upsell_{n}` (sequence, n from funnel_step, 1-based) or
    `{base}__upsell_carousel` (carousel); `{base}__downsell_carousel`; `{base}__thank_you`."""
    role = str(entry.get("funnel_role") or "")
    strategy = str(entry.get("strategy") or "sequence")
    if role == "thank_you":
        return f"{base_page_id}__thank_you"
    if role == "extras":
        return f"{base_page_id}__extras"  # the add-ons step before checkout (ORDER_BUMP_PLATFORM_FEE.md B1.15)
    if role == "downsell":
        return f"{base_page_id}__downsell_carousel"  # only attached in carousel mode
    if role == "upsell":
        if strategy == "carousel":
            return f"{base_page_id}__upsell_carousel"
        step = str(funnel_step or "").strip()
        n = step if (step.isdigit() and int(step) >= 1) else "1"
        return f"{base_page_id}__upsell_{n}"
    return base_page_id


def _site_page_ids(routes):
    """Every page_id this Site actually routes. The allow-list a buyer-supplied `funnel_page` must be in.

    A funnel redirect names which page's funnel it is, and that name arrives in a query string a buyer can
    edit. Serving whatever page_id it asks for would turn one tenant's host into a viewer for anyone's
    unpublished artifact, so it is only honoured when this Site already routes it.
    """
    found = set()
    for entry in (routes or {}).values():
        if not isinstance(entry, dict) or entry.get("enabled", True) is False:
            continue
        target = route_target(entry)
        if isinstance(target, dict) and target.get("kind") == "page" and target.get("page_id"):
            found.add(str(target["page_id"]))
    return found


def _resolve_slug(slug, routes, homepage_page_id, funnel_step="", funnel_page=""):
    """Map a normalized request slug to the (page_id, price_context) that serves it, reading only the
    denormalized route table on the domain-index record (plans/SITE_OBJECT.md §2.6). A Sale/Flash-Sale context
    view (plans/SALES_FUNNELS.md P1c) carries a `price_context` so it serves the base page's sibling artifact.
    A reserved funnel slug (P2b) carries a `funnel_role`, so it serves a synthetic funnel artifact derived from
    the base page_id + the request's funnel_step (funnel artifacts are never context-varied). A legacy record
    without a route table serves the homepage for every path; the root always falls back."""
    def _homepage():
        return ({"kind": "page", "page_id": homepage_page_id} if homepage_page_id else None), ""

    if not isinstance(routes, dict):
        return _homepage()  # legacy record: homepage-only serving
    entry = routes.get(slug)
    if isinstance(entry, dict) and entry.get("enabled", True) is not False:
        target = route_target(entry)
        if target and target.get("kind") == "page":
            base_page_id = str(target.get("page_id") or "")
            if entry.get("funnel_role"):  # a reserved funnel slug serves a synthetic artifact (P2b)
                # WHICH page's funnel, when the redirect said so. One reserved `/upsell` slug can serve
                # every page on the Site this way, so a funnel no longer has to belong to the page at "/"
                # -- which is what confined post-purchase funnels to one landing page per Site, and left
                # Sites with no homepage unable to run one at all (author, 2026-10-02).
                #
                # `post_checkout` has sent `funnel_page` on every funnel redirect since it was written;
                # nothing read it. Honoured only for a page this Site already routes (see
                # `_site_page_ids`), so an edited query string cannot borrow the host to serve someone
                # else's artifact.
                requested = str(funnel_page or "").strip()
                if requested and requested != base_page_id and requested in _site_page_ids(routes):
                    base_page_id = requested
                return {"kind": "page", "page_id": _funnel_artifact_page_id(base_page_id, entry, funnel_step)}, ""
            return {"kind": "page", "page_id": base_page_id}, str(entry.get("price_context") or "")
        return target, ""  # redirect / external / collection RouteTarget
    if slug == "/":
        return _homepage()
    return None, ""


def _creator_lookup(host, path):
    """On the shared creator apex, the index key is `{host}/{username}` and the username is eaten from the path.

    Every creator shares one hostname there, so the host alone identifies nobody -- the first path segment is
    the only thing that says whose page this is. Returns (index_key, remaining_path); the remaining path is
    what the normal slug machinery then resolves, so `jbay.page/maria` is that hub's root exactly the way
    `maria.jbay.uk/` is.

    ("", path) when this is not the creator apex, or when the apex was hit with no username at all -- the bare
    domain belongs to the platform, not to whoever claims it first.
    """
    domain = normalize_domain(os.environ.get("CREATOR_HOSTING_DOMAIN") or "")
    if not domain or normalize_domain(host) != domain:
        return "", path
    segments = str(path or "").strip("/").split("/", 1)
    username = segments[0].strip().lower()
    if not username:
        return "", path
    return creator_host_key(domain, username), "/" + (segments[1] if len(segments) > 1 else "")


def _experiment_for_page(tenant_id, page_id, mode, price_context, experiments_repo, pages_domain):
    """What this page's experiments mean for serving it: `(edge block, serves_as_variant)`.

    Two different questions about the same page, answered from ONE read of the table, and kept apart on
    purpose (plans/AB_TESTING.md A2):

    * Is this page the CONTROL of a running experiment? Then the edge gets the experiment definition and
      swaps the origin artifact behind this same URL. That URL is the tested page's own address and keeps
      its SEO identity untouched -- it is the ranking page the test exists to improve.
    * Is this page a non-control VARIANT, asked for here AS ITS OWN RESOURCE at a slug someone attached?
      Then it is a second public URL showing near-identical content, and that is the one to keep out of
      the index.

    Answered independently rather than as an if/else: a page could be the control of one experiment and a
    variant of another, and each answer should still be correct.

    Never fails the request: an experiment is an enhancement, and a page that cannot look one up must still
    serve. A resolve that 500s here would take a tenant's whole site down over an A/B test.
    """
    if not page_id or not tenant_id:
        return {}, False
    try:
        repo = experiments_repo or (experiments_repository(mode=mode) if os.environ.get("EXPERIMENTS_TABLE") else None)
        if repo is None:
            return {}, False
        experiments = repo.list_for_tenant(tenant_id)
        serves_as_variant = variant_of_running_experiment(page_id, experiments) is not None
        experiment = running_experiment_for(page_id, experiments)
        if not experiment:
            return {}, serves_as_variant
        return experiment_route_block(
            experiment,
            lambda variant_page_id: public_url(
                pages_domain,
                artifact_paths(tenant_id, variant_page_id, context=price_context, mode=mode)["published"],
            ),
            api_base=os.environ.get("PUBLIC_API_BASE_URL", ""),
            mode=mode,
        ), serves_as_variant
    except Exception:  # noqa: BLE001 - serving the page matters more than running the experiment
        return {}, False


def handler(event, context, *, index_repo=None, pages_domain=None, experiments_repo=None):
    """Public endpoint: given a custom domain hostname, resolve where to reverse-proxy it.

    Called by the Cloudflare Worker on every request to a custom hostname. Deliberately
    has no tenant auth and no knowledge of Offer/Product/Stripe state -- pure routing,
    reading only the denormalized domain index (never TenantConfig directly), matching
    the funnel/offer separation principle documented in schemas/README.md.
    """
    method = (event or {}).get("httpMethod", "GET").upper()
    if method == "OPTIONS":
        return json_response({})
    if method != "GET":
        return error_response(f"Unsupported method '{method}'.", status_code=405, code="method_not_allowed")

    index_repo = index_repo or custom_domains_index_repository()
    pages_domain = pages_domain if pages_domain is not None else os.environ.get("PAGES_DISTRIBUTION_DOMAIN", "")

    host = str(query_params(event).get("host") or header_value(event, "host") or "").strip()
    if not host:
        return error_response("host is required.", code="missing_host")

    # Read the path up front: on the creator apex it carries the username, which is part of the lookup key.
    qp = query_params(event)
    path = str(qp.get("path") or "")
    creator_key, path = _creator_lookup(host, path)

    try:
        record = index_repo.find_by_id(creator_key or normalize_domain(host))
    except RepositoryError as exc:
        return error_response(str(exc), code="repository_error")

    if not record or record.get("status") != "active":
        return error_response("Domain is not active.", status_code=404, code="not_active")

    # A www→apex redirect hostname: 301 to the canonical apex, preserving the path/query (the Worker appends
    # them to this scheme+host base). plans/SITE_OBJECT.md §2.6b.
    redirect_to = str(record.get("redirect_to") or "").strip()
    if redirect_to:
        # preserve_path: this is a HOST-level move (www -> apex), so /a/b must land on /a/b at the new host.
        # A per-path target below is the opposite -- it names the exact destination and appending to it would
        # invent a URL nobody asked for.
        return json_response({"route": {"type": "redirect", "location": f"https://{redirect_to}",
                                        "preserve_path": True}})

    tenant_id = str(record.get("tenant_id") or "")
    homepage_page_id = str(record.get("target_page_id") or "")
    # Serve the artifact from the Site's mode partition (plans/STRIPE_MODE_DECOUPLING.md P5): live at the root
    # key, test under `test/`. Records predating this default to live (root) via artifact_paths.
    record_mode = "test" if str(record.get("stripe_mode") or "").strip().lower() == "test" else "live"
    key_prefix = "test/" if record_mode == "test" else ""

    # A well-known crawl file (/robots.txt, /sitemap.xml, /{key}.txt) is served from the sibling artifact the
    # publisher wrote under the homepage page_id. Every other path routes through the Site's slug map: the
    # homepage at "/", funnel/collection pages at their slugs, an unknown slug is a 404.
    # A crawl file is never part of an experiment: robots.txt and sitemap.xml belong to the site, not to a
    # page, and varying them per visitor would be incoherent.
    page_id_under_test, price_context_under_test = "", ""
    if path and _WELL_KNOWN_PATH.match(path):
        artifact_key = f"{key_prefix}{homepage_page_id}{path}"
    else:
        # funnel_step selects which sequential upsell a reserved /upsell slug serves (P2b); the Worker forwards
        # the buyer's query string, so it arrives here alongside path.
        funnel_step = str(qp.get("funnel_step") or "")
        # WHOSE funnel. Forwarded by the Worker alongside funnel_step; validated against this Site's own
        # routes before it is believed.
        funnel_page = str(qp.get("funnel_page") or "")
        target, price_context = _resolve_slug(normalize_route_path(path), record.get("routes"),
                                              homepage_page_id, funnel_step, funnel_page)
        if not target:
            return error_response("No page is published at this path.", status_code=404, code="no_route")
        kind = str(target.get("kind") or "")
        # A per-path redirect/external RouteTarget (plans/SITE_COLLECTIONS.md P1c) → 301, path-preserved by the
        # Worker like the domain-level www→apex redirect above.
        if kind in ("redirect", "external"):
            location = str(target.get("location") or target.get("url") or "").strip()
            if not location:
                return error_response("No page is published at this path.", status_code=404, code="no_route")
            return json_response({"route": {"type": "redirect", "location": location}})
        # kind=page → serve its artifact (byte-identical to before). A routed collection (kind=collection) has no
        # rendered artifact yet — that's a later slice; treat it as no route for now.
        page_id = str(target.get("page_id") or "") if kind == "page" else ""
        if not page_id:
            return error_response("No page is published at this path.", status_code=404, code="no_route")
        artifact_key = artifact_paths(tenant_id, page_id, context=price_context, mode=record_mode)["published"]
        page_id_under_test, price_context_under_test = page_id, price_context

    origin_url = public_url(pages_domain, artifact_key)
    if not origin_url:
        return error_response("Pages distribution domain is not configured.", status_code=500, code="pages_domain_not_configured")

    # CLOSED FOR THE SABBATH -- decided here, on the one path every live store request already goes
    # through, so the Worker needs no change: it proxies whatever `origin_url` names. Checked AFTER the
    # artifact URL is resolved, so a Site whose page does not exist still 404s rather than reporting
    # itself shut (plans/TODO.md "Sabbath mode" P3).
    #
    # `noindex` is deliberately NOT set. The closed page answers 503 with `Retry-After`, which tells a
    # crawler the URL is fine and to come back; adding noindex on top is a contradictory signal that can
    # cost the tenant the ranking of a page that is merely shut until sundown.
    closure = closure_for_site(tenant_id, str(record.get("site_id") or ""), record_mode)
    if closure is not None:
        closed_url = sabbath_closed_url(record, closure)
        if closed_url:
            return json_response({"route": {"type": "origin_url", "origin_url": closed_url}})

    route = {"type": "origin_url", "origin_url": origin_url}
    # A/B: hand the edge the experiment DEFINITION and let it assign (plans/AB_TESTING.md A1). `origin_url`
    # above stays the CONTROL's, so a Worker that does not understand `experiment` still serves the control
    # -- the backend can ship before the edge does, and a Worker rollback degrades to no experiment rather
    # than to a broken page.
    experiment_block, serves_as_variant = _experiment_for_page(
        tenant_id, page_id_under_test, record_mode, price_context_under_test, experiments_repo,
        pages_domain,
    )
    if experiment_block:
        route["experiment"] = experiment_block
    # The free platform hostname ({label}.<hosting-domain>) is a navigable but NEVER-indexed store surface
    # (reputation-isolation floor). Tell the Worker to stamp X-Robots-Tag so the same artifact is noindex here
    # even when its HTML says index,follow on the custom domain (plans/PLATFORM_HOSTNAME_SERVING.md).
    if record.get("host_kind") in ("platform", "creator"):
        route["noindex"] = True
    # The OTHER reason to refuse indexing, and the only one an experiment may ever cause: this page is a
    # variant of a running experiment AND has been attached to a public slug of its own, so it competes with
    # the page under test on the tenant's own domain. Note what is NOT here -- the control's URL is left
    # exactly as it was. An experiment must never make the tested URL non-indexable; swapping the artifact
    # behind that URL is invisible to a crawler, which sees one address serving one page, as it always did.
    if serves_as_variant:
        route["noindex"] = True
    return json_response({"route": route})
