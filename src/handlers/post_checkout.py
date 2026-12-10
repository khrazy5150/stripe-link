import json
import os
import re
from urllib.parse import urlencode

from stripe_link.common import (
    error_response, json_response, path_params, query_params, resolve_stripe_mode,
    stripe_mode_from_session_id, tenant_id_from_event,
)
from stripe_link.domain import order_bumps
from stripe_link.domain.connect_sync import site_domain_verified
from stripe_link.domain.funnels import FunnelError, post_purchase_plan, resolve_funnel_transition
from stripe_link.domain.opportunities import STAGE_LANDING, STAGE_POST_PURCHASE, stage_opportunities
from stripe_link.repositories.documents import (
    RepositoryError,
    offers_repository,
    pages_repository,
    products_repository,
    sites_repository,
)
from stripe_link.runtime.artifacts import artifact_paths
from stripe_link.runtime.publishing import find_site_for_page, platform_serving_enabled, public_url, site_page_slug


# A synthetic post-purchase funnel artifact id (`{base}__…`) maps to a reserved funnel slug so the funnel serves
# on the custom domain (plans/SALES_FUNNELS.md P2b). The sequential upsell's step is carried separately as the
# funnel_step query param by the caller, so the slug is stepless here.
_FUNNEL_SUFFIX_SLUGS = (("__thank_you", "/thank-you"), ("__upsell_carousel", "/upsell"), ("__downsell_carousel", "/downsell"),
                        ("__extras", "/extras"))
_SEQ_UPSELL_RE = re.compile(r"^(?P<base>.+)__upsell_(?P<seq>\d+)$")


def _funnel_reserved_slug(next_page_id):
    """The reserved funnel slug for a synthetic funnel artifact id, or None if it isn't one."""
    for suffix, slug in _FUNNEL_SUFFIX_SLUGS:
        if next_page_id.endswith(suffix):
            return slug
    return "/upsell" if _SEQ_UPSELL_RE.match(next_page_id) else None


def _site_allowed_origins(site):
    """The absolute origins this Site is legitimately served from — the allow-list a buyer-supplied `origin`
    must match before we redirect the funnel to it (open-redirect guard). A verified custom domain and, once
    platform serving is wired, the free platform host both qualify (plans/PLATFORM_HOSTNAME_SERVING.md Slice 3)."""
    hosting = (site or {}).get("hosting") or {}
    origins = []
    custom_domain = str(hosting.get("custom_domain") or "").strip()
    if site_domain_verified(site) and custom_domain:
        origins.append(f"https://{custom_domain}")
    platform_hostname = str(hosting.get("platform_hostname") or "").strip()
    if platform_hostname and platform_serving_enabled():
        origins.append(f"https://{platform_hostname}")
    return origins


def _redirect_base(site, origin_host):
    """The host to keep the funnel on, after payment.

    Prefer the buyer's own origin -- a funnel entered on the platform host stays there, one entered on the
    custom domain stays there -- but ONLY when it is a legitimate Site origin, so a forged `origin` cannot
    open-redirect the buyer off-Site.

    The fallback order then walks `_site_allowed_origins`, which already knows every host this Site is
    legitimately served from. It used to check the verified custom domain alone and return "" otherwise,
    which sent the buyer to the raw artifact URL. Measured 2026-09-28: NO site in dev or prod has a
    custom domain and none is verified, while ten have a working platform hostname -- so that branch had
    never once been taken and every post-purchase redirect on the platform was landing on the artifact.
    The data to route them properly was already on the record and simply not read.

    This matters beyond tidiness. Closing the artifact route (plans/ARTIFACT_ACCESS_BOUNDARY.md) breaks
    post-purchase wherever this still falls through, and the TODO expected that to be "the newest
    tenants who have not set up a domain yet". It is everyone.
    """
    origin_host = str(origin_host or "").strip().rstrip("/")
    allowed = _site_allowed_origins(site)
    if origin_host and origin_host in allowed:
        return origin_host
    # First legitimate origin, in the order _site_allowed_origins lists them: verified custom domain,
    # then the free platform host. One source for "where may this Site be served", not two.
    return allowed[0] if allowed else ""


def _next_page_url(site, tenant_id, next_page_id, pages_domain, origin_host=None, mode="live"):
    """The buyer-facing URL for the funnel's next page. Keep the buyer on the host they entered on (validated
    custom domain or platform host) so they never leave mid-funnel (plans/SITE_OBJECT.md §2.6): a synthetic
    funnel artifact serves at its reserved slug (/upsell //downsell //thank-you, P2b) when that slug is attached;
    a real page at its own slug; otherwise fall back to the interim platform artifact URL."""
    base = _redirect_base(site, origin_host)
    if base:
        pages = (site or {}).get("pages") or {}
        reserved = _funnel_reserved_slug(next_page_id)
        # Only route to the reserved slug if this Site actually has the funnel attached there (published).
        if reserved and isinstance(pages.get(reserved), dict) and pages[reserved].get("funnel_role"):
            return f"{base}{reserved}"
        slug = site_page_slug(site, next_page_id)
        if slug:
            path = "" if slug == "/" else slug.lstrip("/")
            return f"{base}/{path}"
        # The Site is served, but this page has no route on it. Funnel attachment is best-effort by design --
        # "a failure here must never block publishing the artifact itself" -- so a real buyer can reach here
        # mid-funnel, and the old answer was the raw artifact URL, which stops existing the moment the artifact
        # route closes (plans/ARTIFACT_ACCESS_BOUNDARY.md P0).
        #
        # **The Site root is NOT "a host we govern, which always works".** That was the assumption and it is
        # false: a Site with no page attached at "/" 404s there, and a buyer who had just paid landed on it
        # (author, 2026-10-02).
        #
        # And it happens to EVERY funnel on a Site whose landing pages live at real slugs, because
        # `attach_funnel_slugs` only lets the page at "/" own `/upsell`. A landing page does not need a
        # homepage -- the author's point, and the history agrees: funnels ran off the ARTIFACT URL, which
        # needs no Site, no slug and no homepage, and still serves today.
        #
        # What changed is `PLATFORM_SERVING_ENABLED`. Once the platform host counted as a legitimate
        # redirect target, `_redirect_base` stopped being empty, this branch started running, and the
        # artifact fallback below became unreachable -- so switching platform serving on silently broke
        # funnels for every page not at "/".
        #
        # A FUNNEL ARTIFACT is not an orphan page. It exists, it serves, and it is the thing the buyer is
        # mid-flow towards -- so send them to it. A non-funnel page with no route genuinely has nowhere
        # better to go than the Site root, which is the case the root fallback was written for and keeps.
        if reserved:
            return _artifact_url(tenant_id, next_page_id, pages_domain, mode, site,
                                 reason="no_site_route")
        return base
    return _artifact_url(tenant_id, next_page_id, pages_domain, mode, site, reason="no_served_site")


def _artifact_url(tenant_id, next_page_id, pages_domain, mode, site, *, reason):
    """The funnel artifact's own URL — no Site, no slug, no homepage required.

    The LAST artifact-URL producer on a buyer-facing path, and the one thing still standing between here
    and closing the route (plans/ARTIFACT_ACCESS_BOUNDARY.md P1). Logged rather than assumed, because P1
    must not deny until this line is observed dead in real traffic and a silent fallback proves nothing --
    and `reason` says WHICH gap kept it alive, since the two are different work:

    - `no_served_site`  the page belongs to no served Site at all. Post-payment this should be
      unreachable, since checkout requires a published page.
    - `no_site_route`   the Site is served but the funnel artifact has no route on it. Reached by every
      funnel whose landing page is not at "/", which is most of them (2026-10-02). Closing the artifact
      route before this is fixed would break those funnels outright, so the count here is the gate.
    """
    print(json.dumps({"artifact_fallback": {
        "phase": "P0", "path": "post_checkout", "reason": reason, "tenant": tenant_id,
        "page_id": next_page_id, "stripe_mode": mode, "has_site": bool(site),
        "served": bool(_site_allowed_origins(site)),
    }}))
    return public_url(pages_domain, artifact_paths(tenant_id, next_page_id, mode=mode)["published"])


def _load_post_purchase_plan(tenant_id, page, offers_repo, products_repo):
    """The offer's derived post-purchase plan (plans/OFFER_MODEL_REDESIGN.md §6). Best-effort: any failure to
    load the offer/products yields an empty plan, so the handler falls back to legacy page-step routing rather
    than 500ing."""
    if not offers_repo or not products_repo:
        return {"strategy": "sequence", "upsells": []}
    try:
        offer = offers_repo.get(tenant_id, str(page.get("offer_id") or "")) or {}
        products_by_id = {}
        for opp in stage_opportunities(offer, STAGE_POST_PURCHASE):
            product_id = str(opp.get("product_id") or "")
            if product_id and product_id not in products_by_id:
                product = products_repo.get(tenant_id, product_id)
                if product:
                    products_by_id[product_id] = product
        return post_purchase_plan(offer, products_by_id)
    except Exception:  # noqa: BLE001 - a plan-load failure must degrade to legacy routing, never 500
        return {"strategy": "sequence", "upsells": []}


def _receipt_signal(receipts, *, tenant_id, mode, session_id, ended, now=None):
    """Tell the receipts domain where the buyer is in the funnel (plans/CUSTOMER_RECEIPTS.md §6b).

    The thank-you hop ENDS the funnel: stamp it (idempotent) and finalize the updated receipt if one is owed.
    Any other hop is activity, which restarts an owed update's quiet window. This route is a GET, so a
    refresh, a prefetch or a link scanner lands here too: both calls are no-ops once nothing is owed, and
    neither ever charges anyone. The delivery the finalizer queues is sent by the sweep.

    Never raises and never delays the redirect on a failure: the sweep finalizes an abandoned funnel anyway.
    """
    if receipts is None or not session_id or not tenant_id:
        return
    import time

    from stripe_link.domain.receipting.model import parent_order_id
    from stripe_link.domain.receipting.service import finalize_receipt, mark_funnel_ended, touch_activity

    now = int(now if now is not None else time.time())
    order_id = parent_order_id(session_id)
    try:
        if ended:
            if mark_funnel_ended(receipts, tenant_id=tenant_id, mode=mode, order_id=order_id, now=now):
                finalize_receipt(receipts, tenant_id=tenant_id, mode=mode, order_id=order_id, now=now)
        else:
            touch_activity(receipts, tenant_id=tenant_id, mode=mode, order_id=order_id, now=now)
    except Exception as exc:  # noqa: BLE001 - see docstring
        print(f"[post-checkout] receipt signal for {order_id} failed: {type(exc).__name__}: {exc}")


# What the Extras step carries from the Buy Now click to /checkout, and nothing else: exactly the parameters
# /checkout reads for a product sale. Not trusted for anything -- /checkout re-validates every one as it
# always has -- but naming them keeps a stray parameter from riding along to Stripe. Tips never reach the step.
EXTRAS_FORWARD = (
    "clientID", "offer", "page_id", "mode", "product_id", "service_id", "price_id", "quantity",
    "success_url", "cancel_url", "coupon", "src", "ship_to_country", "shipping_quote", "shipping_service",
    "country", "region", "postal_code", "event_id", "occurrence_id", "lead_id",
)


def _is_extras_request(event):
    route = str((event or {}).get("resource") or (event or {}).get("path") or "")
    return route.rstrip("/").endswith("/extras")


def extras_redirect(event, *, mode, repository, sites_repo, offers_repo, products_repo, pages_domain, checkout_base):
    """GET /pages/{page_id}/extras -- the Buy Now click on an offer with add-ons (plans/ORDER_BUMP_PLATFORM_FEE.md
    B1.15). 303s to the page's generated Extras step, on the host the buyer came from.

    Decides two things the static pages cannot:
      - WHERE: the Extras step on the buyer's own host, by the same open-redirect guard the post-purchase
        funnel uses. The destination is never read from the request.
      - WHICH add-ons are still for sale, now (`avail`). The Extras page was generated at publish; an add-on
        archived since must not be offered as valid (safeguard 1). The page hides any card not listed; when
        none is left the buyer goes straight to checkout, as an offer without add-ons does. /checkout refuses
        an ineligible one regardless.
    Everything else is forwarded by name (EXTRAS_FORWARD) for /checkout to re-validate (safeguard 2).
    """
    params = query_params(event)
    page_id = path_params(event).get("page_id")
    tenant_id = str(params.get("clientID") or "").strip() or tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    if not page_id:
        return error_response("page_id is required.", code="missing_page")
    try:
        page = repository.get(tenant_id, page_id)
        if not page:
            return error_response("Page not found.", status_code=404, code="not_found")
        available = []
        if offers_repo and products_repo:
            offer = offers_repo.get(tenant_id, str(page.get("offer_id") or "")) or {}
            products_by_id = {}
            for item in stage_opportunities(offer, STAGE_LANDING):
                product_id = str(item.get("product_id") or "")
                if product_id and product_id not in products_by_id:
                    product = products_repo.get(tenant_id, product_id)
                    if product:
                        products_by_id[product_id] = product
            order_bumps.load_products(tenant_id, offer, products_by_id, products_repo)
            available = [entry["price_id"] for entry in order_bumps.extras_offered(offer, products_by_id)]
        query = [(key, str(params[key])) for key in EXTRAS_FORWARD if str(params.get(key) or "").strip()]
        if not available:
            if not checkout_base:
                return error_response("Checkout is not configured.", status_code=500, code="checkout_not_configured")
            sep = "&" if "?" in checkout_base else "?"
            return redirect_response(f"{checkout_base}{sep}{urlencode(query)}")
        site = find_site_for_page(sites_repo, tenant_id, page_id)
        url = _next_page_url(site, tenant_id, f"{page_id}__extras", pages_domain,
                             str(params.get("origin") or "").strip(), mode=mode)
        if not url:
            return error_response("Pages distribution domain is not configured.", status_code=500,
                                  code="pages_domain_not_configured")
    except RepositoryError as exc:
        return error_response(str(exc), status_code=500, code="repository_error")
    # `funnel_page` tells the Site resolver whose Extras step this is, when another page holds the default
    # `/extras` slug -- the same hint every post-purchase redirect carries.
    query += [("funnel_page", page_id), ("avail", ",".join(available))]
    sep = "&" if "?" in url else "?"
    return redirect_response(f"{url}{sep}{urlencode(query)}")


def handler(event, context, *, repository=None, pages_domain=None, sites_repo=None, offers_repo=None, products_repo=None,
            receipts=None):
    method = (event or {}).get("httpMethod", "GET").upper()
    if method == "OPTIONS":
        return json_response({})
    if method != "GET":
        return error_response(f"Unsupported method '{method}'.", status_code=405, code="method_not_allowed")
    if _is_extras_request(event):
        mode = resolve_stripe_mode(event)
        return extras_redirect(
            event, mode=mode,
            repository=repository or pages_repository(mode=mode),
            sites_repo=sites_repo or (sites_repository(mode=mode) if os.environ.get("SITES_TABLE") else None),
            offers_repo=offers_repo or (offers_repository(mode=mode) if os.environ.get("OFFERS_TABLE") else None),
            products_repo=products_repo or (products_repository(mode=mode) if os.environ.get("PRODUCTS_TABLE") else None),
            pages_domain=pages_domain if pages_domain is not None else os.environ.get("PAGES_DISTRIBUTION_DOMAIN", ""),
            checkout_base=str(os.environ.get("PUBLIC_CHECKOUT_BASE_URL") or "").strip(),
        )

    # The SESSION ID decides the mode when it is present, and the page that built this URL sets `mode` as
    # well. Both are carried deliberately -- the comment in runtime/html.py records the day only `mode`
    # was there and a forgetful URL sent a live buyer's funnel looking for PAGE#test#... ("A test purchase
    # matched the default and worked, so only live buyers ever saw it").
    #
    # Preferring the session id removes the dependency on remembering: `cs_live_...` is not a test session
    # whatever a query string says, and a URL that drops `mode` now still resolves. Falls back to the
    # request when Stripe's {CHECKOUT_SESSION_ID} placeholder was never substituted.
    mode = stripe_mode_from_session_id(query_params(event).get("session_id")) or resolve_stripe_mode(event)
    repository = repository or pages_repository(mode=mode)
    sites_repo = sites_repo or (sites_repository(mode=mode) if os.environ.get("SITES_TABLE") else None)
    offers_repo = offers_repo or (offers_repository(mode=mode) if os.environ.get("OFFERS_TABLE") else None)
    products_repo = products_repo or (products_repository(mode=mode) if os.environ.get("PRODUCTS_TABLE") else None)
    pages_domain = pages_domain if pages_domain is not None else os.environ.get("PAGES_DISTRIBUTION_DOMAIN", "")
    if receipts is None and os.environ.get("RECEIPTS_TABLE"):
        from stripe_link.repositories.receipts import DynamoReceiptStore

        receipts = DynamoReceiptStore()

    page_id = path_params(event).get("page_id")
    params = query_params(event)
    tenant_id = tenant_id_from_event(event)
    outcome = str(params.get("outcome") or "").strip().lower()
    current_step_id = str(params.get("step_id") or "").strip() or None
    session_id = str(params.get("session_id") or "").strip()
    # The buyer's entry host (window.location.origin), so the funnel stays on the platform host or custom domain
    # they came in on (Slice 3). Validated against the Site's known origins before use — never trusted directly.
    origin_host = str(params.get("origin") or "").strip()

    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    if not page_id:
        return error_response("page_id is required.", code="missing_page")

    try:
        page = repository.get(tenant_id, page_id)
        if not page:
            return error_response("Page not found.", status_code=404, code="not_found")

        site = find_site_for_page(sites_repo, tenant_id, page_id)
        plan = _load_post_purchase_plan(tenant_id, page, offers_repo, products_repo)
        upsells = plan["upsells"]

        def _funnel_redirect(next_page_id, extra_query=None):
            """Redirect to a funnel artifact ({page_id}__…), carrying funnel_page/session so the next screen's
            island keeps the funnel context. Returns a 500 when the pages domain isn't configured."""
            _receipt_signal(receipts, tenant_id=tenant_id, mode=mode, session_id=session_id,
                            ended=next_page_id.endswith("__thank_you"))
            url = _next_page_url(site, tenant_id, next_page_id, pages_domain, origin_host, mode=mode)
            if not url:
                return error_response("Pages distribution domain is not configured.", status_code=500, code="pages_domain_not_configured")
            query = dict(extra_query or {})
            if session_id:
                query["session_id"] = session_id
            if query:
                sep = "&" if "?" in url else "?"
                url = f"{url}{sep}{urlencode(query)}"
            return redirect_response(url)

        # Post-purchase routing when the offer derives upsells (plans/OFFER_MODEL_REDESIGN.md §6): the plan is the
        # source of truth, recomputed each hop. Strategy is derived from the upsell count.
        if upsells:
            if outcome not in ("accept", "decline"):
                return error_response("outcome must be 'accept' or 'decline'.", code="funnel_error")
            if plan["strategy"] == "carousel":
                # Carousel: the first hop (no step_id, from the Stripe success_url) → the upsell carousel. Its
                # single dismiss (step_id="upsell_carousel") → the downsell carousel when any upsell product
                # carries a downsell price, else thank-you; the downsell carousel's dismiss → thank-you. Per-card
                # Adds charge via /upsell/charge and stay on the grid, so only the dismiss reaches this router.
                if not current_step_id:
                    return _funnel_redirect(f"{page_id}__upsell_carousel", {"funnel_page": page_id})
                if current_step_id == "upsell_carousel" and any(e.get("downsell") for e in upsells):
                    return _funnel_redirect(f"{page_id}__downsell_carousel", {"funnel_page": page_id})
                return _funnel_redirect(f"{page_id}__thank_you")
            # Sequence: `step_id` carries the current 1-based sequence; the first hop has none, so it resolves to
            # upsell 1. Accept advances; decline swaps to the in-place downsell client-side then advances. Past
            # the last upsell → the synthesized thank-you screen at {page_id}__thank_you.
            current_seq = int(current_step_id) if (current_step_id or "").isdigit() else 0
            next_seq = current_seq + 1
            if next_seq <= len(upsells):
                return _funnel_redirect(f"{page_id}__upsell_{next_seq}", {"funnel_page": page_id, "funnel_step": str(next_seq)})
            return _funnel_redirect(f"{page_id}__thank_you")
        else:
            destination = resolve_funnel_transition(
                page.get("post_checkout") or {}, current_step_id=current_step_id, outcome=outcome,
            )
    except FunnelError as exc:
        return error_response(str(exc), code="funnel_error")
    except RepositoryError as exc:
        return error_response(str(exc), code="repository_error")

    if destination["kind"] == "url":
        _receipt_signal(receipts, tenant_id=tenant_id, mode=mode, session_id=session_id, ended=False)
        return redirect_response(destination["url"])

    next_page_id = destination["page_id"]
    next_step_id = destination.get("step_id", "")
    _receipt_signal(receipts, tenant_id=tenant_id, mode=mode, session_id=session_id,
                    ended=next_step_id == "thank_you")
    # The editor can reference a thank-you page that was never created as a Page document -- it configures
    # one and previews it, but the document behind `thank_you_page.page_id` need not exist. When it does
    # not, use the SYNTHESIZED screen at {page_id}__thank_you, which publish now writes for every page and
    # which renders the very copy the editor shows.
    #
    # Bouncing to the entry page's `?checkout=success` used to be the only option here, and it is what a
    # real buyer got on 2026-10-08: the funnel said "ALWAYS -> Thank-you page", and they were returned to
    # the landing page they had just bought from. It stays as the last resort, for a page published before
    # the artifact became unconditional -- those heal on their next publish.
    if next_step_id == "thank_you":
        try:
            thanks = repository.get(tenant_id, next_page_id) if next_page_id else None
        except RepositoryError:
            thanks = None
        if not thanks or thanks.get("status") != "published":
            synthesized = _next_page_url(site, tenant_id, f"{page_id}__thank_you", pages_domain,
                                         origin_host, mode=mode)
            if synthesized:
                query = {"session_id": session_id} if session_id else {}
                if query:
                    sep = "&" if "?" in synthesized else "?"
                    synthesized = f"{synthesized}{sep}{urlencode(query)}"
                return redirect_response(synthesized)
            entry_url = _next_page_url(site, tenant_id, page_id, pages_domain, origin_host, mode=mode)
            if not entry_url:
                return error_response("Pages distribution domain is not configured.", status_code=500, code="pages_domain_not_configured")
            separator = "&" if "?" in entry_url else "?"
            return redirect_response(f"{entry_url}{separator}checkout=success")

    url = _next_page_url(site, tenant_id, next_page_id, pages_domain, origin_host, mode=mode)
    if not url:
        return error_response("Pages distribution domain is not configured.", status_code=500, code="pages_domain_not_configured")

    query = {}
    if session_id:
        query["session_id"] = session_id
    if next_step_id and next_step_id != "thank_you":
        query["funnel_page"] = page_id
        query["funnel_step"] = next_step_id
    if query:
        url = f"{url}?{urlencode(query)}"
    return redirect_response(url)


def _thank_you_destination(post_checkout):
    """The offer-derived funnel terminates at the page's configured thank-you page. Raises when none is set
    (same as legacy routing) — P3.5 makes the thank-you page a required part of the post-checkout config."""
    thank_you = post_checkout.get("thank_you_page") or {}
    if thank_you.get("url"):
        return {"kind": "url", "url": thank_you["url"]}
    if thank_you.get("page_id"):
        return {"kind": "page", "page_id": thank_you["page_id"], "step_id": "thank_you"}
    raise FunnelError("post_checkout.thank_you_page is not configured.")


def redirect_response(url):
    return {
        "statusCode": 303,
        "headers": {
            "Location": url,
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,Authorization,X-Tenant-Id,X-Client-Id,X-Environment,X-Stripe-Mode",
            "Access-Control-Allow-Methods": "OPTIONS,GET",
        },
        "body": "",
    }
