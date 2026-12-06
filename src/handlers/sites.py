import logging
import os
import re
import secrets
import string
import time

from stripe_link.cloudflare_secrets import get_cloudflare_api_token
from stripe_link.common import error_response, json_response, parse_json_body, path_params, query_params, resolve_stripe_mode, tenant_id_from_event
from stripe_link.domain.connect_sync import compute_site_eligibility, connect_state_fields, site_domain_verified, site_seo_enabled
from stripe_link.domain.business_email import (
    CODE_DIGITS,
    check_code,
    is_disposable,
    looks_like_email,
    preserve_email_verification,
    start_verification,
)
from stripe_link.domain.sitemap import generate_indexnow_key
from stripe_link.domain.sites import SITE_ID_RE, fit_page_labels, page_label
from stripe_link.stripe_client import stripe_request
from stripe_link.stripe_platform_secrets import get_platform_secret_key
from stripe_link.domain.slugs import sanitize_slug
from stripe_link.domain.custom_domains import (
    creator_hosting_domain,
    creator_serving_enabled,
    record_hosting_history,
    site_index_records,
    usernames_left,
    CustomDomainError,
    assert_valid_domain,
    create_custom_hostname,
    custom_hostname_dns_records,
    delete_custom_hostname,
    derive_status,
    diagnose_dns_records,
    find_custom_hostname,
    get_custom_hostname,
    domain_index_record,
    platform_domain_index_record,
    get_dcv_delegation_uuid,
    is_apex_domain,
    normalize_domain,
    normalize_route_path,
    observe_name_servers,
    registrable_root,
    retrigger_ssl_validation,
)

logger = logging.getLogger(__name__)
from stripe_link.domain.documents import DocumentValidationError, validate_site
from stripe_link.domain.social_links import (
    preserve_verification,
    site_backlink_host,
    verify_entry,
)
from stripe_link.domain.funnels import is_reserved_slug
from stripe_link.entitlement_gate import require_capability
from stripe_link.repositories.documents import (
    RepositoryError,
    custom_domains_index_repository,
    pages_repository,
    sites_repository,
    stripe_keys_repository,
    subdomain_registry,
)

SITE_SCHEMA_VERSION = "2026-07-20"
_ID_ALPHABET = string.ascii_letters + string.digits
_SITE_ID_RE = SITE_ID_RE          # the shared contract (domain/sites.py), not a local copy
_HOSTNAME_RE = re.compile(r"^(?!https?://)([a-z0-9-]+\.)+[a-z]{2,}$")
# A DNS label: lowercase alphanumerics + interior hyphens, no leading/trailing hyphen.
_SUBDOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
MIN_SUBDOMAIN_LENGTH = 3
MAX_SUBDOMAIN_LENGTH = 63
# The tenant free-hosting domain lives in config, never hardcoded (plans/SITE_OBJECT.md §6).
DEFAULT_HOSTING_DOMAIN = "jbay.uk"

# Labels nobody may claim: infrastructure names, platform brands, and impersonation-prone words.
RESERVED_SUBDOMAINS = frozenset({
    "www", "api", "app", "apps", "admin", "administrator", "dashboard", "portal", "console",
    "mail", "email", "smtp", "imap", "pop", "ns", "ns1", "ns2", "dns", "mx", "webmail",
    "ftp", "cdn", "static", "assets", "media", "img", "images", "files", "download", "downloads",
    "checkout", "pay", "payment", "payments", "billing", "invoice", "invoices", "order", "orders",
    "store", "shop", "go", "link", "links", "url", "m", "mobile", "wap",
    "help", "support", "docs", "doc", "blog", "news", "status", "about", "contact",
    "dev", "development", "staging", "stage", "test", "testing", "sandbox", "demo", "preview", "beta", "alpha",
    "root", "host", "hosting", "localhost", "internal", "system", "platform", "official",
    "auth", "login", "signin", "signup", "register", "account", "accounts", "profile", "user", "users",
    "security", "abuse", "postmaster", "hostmaster", "noc", "no-reply", "noreply",
    "juniorbay", "jbay", "automizepro", "stripe", "connect",
})


def generate_site_id() -> str:
    return "site_" + "".join(secrets.choice(_ID_ALPHABET) for _ in range(14))


def _slugify(value) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return slug or "site"


def hosting_domain() -> str:
    return str(os.environ.get("PLATFORM_HOSTING_DOMAIN") or DEFAULT_HOSTING_DOMAIN).strip() or DEFAULT_HOSTING_DOMAIN


def normalize_subdomain(value) -> str:
    """Coerce free text into a DNS label: lowercase, non-alphanumerics → hyphens, collapse runs,
    trim, cap length. Returns "" when nothing usable remains."""
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower())
    slug = re.sub(r"-{2,}", "-", slug).strip("-")
    return slug[:MAX_SUBDOMAIN_LENGTH].strip("-")


def subdomain_rule_error(label: str) -> str | None:
    """Return a human-readable reason `label` is unusable (too short/long, bad chars, reserved), else None.
    Assumes `label` is already normalized."""
    if len(label) < MIN_SUBDOMAIN_LENGTH:
        return f"Store name must be at least {MIN_SUBDOMAIN_LENGTH} characters."
    if len(label) > MAX_SUBDOMAIN_LENGTH:
        return f"Store name must be at most {MAX_SUBDOMAIN_LENGTH} characters."
    if not _SUBDOMAIN_RE.match(label):
        return "Use lowercase letters, numbers, and hyphens only (no leading or trailing hyphen)."
    if label in RESERVED_SUBDOMAINS:
        return "That name is reserved. Please choose another."
    return None


def suggest_subdomains(seed, registry, *, limit: int = 4) -> list:
    """Offer a few available alternatives derived from `seed` (used when a name is taken/invalid)."""
    base = normalize_subdomain(seed) or "store"
    base = base[: MAX_SUBDOMAIN_LENGTH - 8].strip("-") or "store"
    out: list = []
    for suffix in ("-2", "-store", "-shop", "-co", "-3", "-online", "-hq", "-1", "-official"):
        candidate = normalize_subdomain(base + suffix)
        if not candidate or candidate in out or subdomain_rule_error(candidate):
            continue
        if registry.owner_of(candidate) is None:
            out.append(candidate)
        if len(out) >= limit:
            break
    return out


# A test-mode Site serves on a DIFFERENT hostname from its live twin. They are two rows of one Site
# (SITE#live#… / SITE#test#…) but the edge keeps one index row per hostname, so sharing a hostname meant the
# last publish won -- and once archiving stopped serving (2026-09-18), archiving one mode silently took the
# other off the air. Found on prod 2026-09-20.
#
# `{label}-test` rather than `{label}.test.…`: one label level, so the existing `*.jbay.uk` certificate and
# the zone-wide Worker route both cover it with no new infrastructure. The cost is that `maria-test` is
# itself a legal label someone else could claim, which `_reserve_subdomain` closes by claiming BOTH names.
TEST_HOST_SUFFIX = "-test"


def platform_hostname_for(label: str, domain: str, mode: str) -> str:
    """The hostname a Site of this mode serves on. NOT named `test_*`: pytest collects any importable
    function with that prefix, so a production helper called `test_mode_hostname` became a failing test in
    every module that imported it."""
    if not label or not domain:
        return ""
    return f"{label}{TEST_HOST_SUFFIX}.{domain}" if mode == "test" else f"{label}.{domain}"


def _ensure_platform_hostname(document: dict, mode: str = "live") -> None:
    """Build the platform hostname from the configured hosting domain when the client didn't send a full one.
    Keeps the tenant-free-hosting domain server-side/config-driven. The client may pass hosting.platform_subdomain
    (a desired name); otherwise we slugify the Site name."""
    hosting = document.get("hosting")
    if not isinstance(hosting, dict):
        return
    hosting.setdefault("type", "platform")
    # An explicitly-sent platform_subdomain WINS. It used to lose: the editor posts the Site back whole, so it
    # carries the old platform_hostname alongside the newly typed subdomain, and a valid hostname made this
    # return early having thrown the subdomain away. Renaming a store address from the editor therefore did
    # nothing at all, silently (reported 2026-09-18) -- which is also why the retired-hostname redirect had
    # never once fired in practice. The field means "this is the name I want"; nothing else can mean that.
    def host_for(label: str) -> str:
        return platform_hostname_for(label, hosting_domain(), mode)

    desired = normalize_subdomain(hosting.pop("platform_subdomain", "") or "")
    if desired:
        hosting["platform_hostname"] = host_for(desired)
        return
    current = str(hosting.get("platform_hostname") or "")
    if _HOSTNAME_RE.match(current):
        # An existing hostname is kept -- unless it belongs to the OTHER mode, which is the migration case:
        # every test-mode Site created before 2026-09-20 carries its live twin's hostname.
        if host_for(platform_label(current)) != current:
            hosting["platform_hostname"] = host_for(platform_label(current))
        return
    subdomain = normalize_subdomain(document.get("name") or document.get("site_id")) or "site"
    hosting["platform_hostname"] = host_for(subdomain)


def platform_label(hostname: str) -> str:
    """The tenant's CLAIMED label, with any mode suffix stripped -- `maria-test.jbay.uk` -> `maria`.

    One label is reserved per tenant and both hostnames are derived from it, so this is how any hostname is
    traced back to the reservation that owns it.
    """
    first = str(hostname or "").split(".")[0]
    return first[: -len(TEST_HOST_SUFFIX)] if first.endswith(TEST_HOST_SUFFIX) else first


def handler(event, context, repository=None, registry=None, tenant_repo=None):
    # THE SCHEDULED SWEEP, not an API call. EventBridge delivers a bare event with no httpMethod, so it
    # must be answered before anything reads one. It shares this function rather than owning one because
    # the stack sits near CloudFormation's 1MB transform limit, and because this IS its home: it re-asks
    # the question check_domain answers exactly once (plans/DOMAIN_HEALTH_SWEEP.md).
    if str((event or {}).get("source") or "") == "aws.events":
        from handlers.domain_health_sweep import handler as sweep_domain_health

        return sweep_domain_health(event, context)

    mode = resolve_stripe_mode(event)
    repository = repository or sites_repository(mode=mode)
    method = (event or {}).get("httpMethod", "").upper()
    if method == "OPTIONS":
        return json_response({})
    site_id = path_params(event).get("site_id")
    resource = (event or {}).get("resource") or ""
    if method == "GET" and resource.endswith("/subdomain"):
        return check_subdomain(event, registry or subdomain_registry())
    if method == "PATCH" and site_id and resource.endswith("/status"):
        return update_site_status(event, repository, site_id, mode=mode)
    if method == "POST" and site_id and resource.endswith("/homepage"):
        return set_homepage(event, repository, site_id, mode=mode)
    if method == "POST" and site_id and resource.endswith("/social/check"):
        return check_social_links(event, repository, site_id)
    if method == "POST" and site_id and resource.endswith("/business-email/start"):
        return start_site_email_verification(event, repository, site_id)
    if method == "POST" and site_id and resource.endswith("/business-email/confirm"):
        return confirm_site_email(event, repository, site_id)
    if method == "POST" and site_id and resource.endswith("/pages"):
        return attach_page(event, repository, site_id, mode=mode)
    if method == "DELETE" and site_id and resource.endswith("/pages"):
        return detach_page(event, repository, site_id, mode=mode)
    if site_id and resource.endswith(("/domain", "/domain/check")):
        # Custom domains are LIVE-ONLY, and `live` is a STRIPE MODE, not a deployment (author, 2026-10-23).
        #
        # This refused every request on a non-prod DEPLOYMENT, on the stated grounds that "custom-domain
        # serving is handled by the single production edge Worker". There is no single Worker: the setup
        # script provisions one per environment -- `jb-custom-domain-router-dev` on jbay.be and `-prod` on
        # jbay.uk -- each pointed at its own stack's API base. So the gate was blocking a live-mode Site on
        # the sandbox stack from a flow its own edge Worker can serve, which also meant the sitemap and
        # robots.txt could never be exercised anywhere but prod.
        #
        # What stops a TEST Site taking a real domain is `_reject_non_live_site`, which reads
        # `site.environment` and guards both connect and check. That is the axis that matters, and its own
        # docstring already said so: "The router already refuses this on non-prod DEPLOYMENTS, but that is
        # a different axis." Disconnect is deliberately ungated -- dropping a stale domain must stay
        # possible whatever mode the Site is in.
        if method == "POST" and resource.endswith("/domain/check"):
            return check_domain(event, repository, site_id, mode=mode)
        if method == "POST" and resource.endswith("/domain"):
            return connect_domain(event, repository, site_id)
        if method == "DELETE" and resource.endswith("/domain"):
            return disconnect_domain(event, repository, site_id, mode=mode)
    if site_id and resource.endswith("/managed-dns"):
        # Imported on the route, not at module level: this handler is also the scheduled domain-health
        # sweep's entry point, and that path has no business paying for the Cloudflare zone client.
        from handlers.managed_dns_api import handle as handle_managed_dns

        gate = _reject_non_live_site(repository.get(tenant_id_from_event(event) or "", site_id) or {})
        if gate is not None and method != "DELETE":
            # Same rule as a custom domain: a TEST-mode Site must not take a real domain, for the
            # reputational reason `_reject_non_live_site` gives. Teardown stays open in any mode, because
            # handing a domain back must never be the thing that is blocked.
            return gate
        return handle_managed_dns(event, repository, site_id, method, mode)
    if method == "POST":
        gate = require_capability(event, "sites", tenant_repo)
        if gate is not None:
            return gate
        return create_site(event, repository, registry, mode=mode)
    if method == "GET":
        if site_id:
            return get_site(event, repository, site_id)
        return list_sites(event, repository)
    if method == "DELETE" and site_id:
        return delete_site(event, repository, site_id, registry=registry, mode=mode)
    return error_response(f"Unsupported method '{method}'.", status_code=405, code="method_not_allowed")


def _unique_slug(pages: dict, seed) -> str:
    """A Site route slug from `seed`, not already used in `pages`."""
    base = "/" + _slugify(seed)
    slug, n = base, 2
    while slug in pages:
        slug, n = f"{base}-{n}", n + 1
    return slug


def _attach_page_to_site(pages: dict, *, page_id, slug, page_type, category=None, label=None) -> None:
    """Place `page_id` at `slug` in the route map with `page_type` (+ optional category label). A different
    page already at `slug` is displaced to its own slug so it stays reachable; the incoming page is detached
    from any other slug it held (its existing label is kept unless a new one is given). Mutates `pages`."""
    occupant = pages.get(slug)
    if isinstance(occupant, dict) and occupant.get("page_id") and occupant["page_id"] != page_id:
        # DISPLACED TO A READABLE ADDRESS. The seed used to fall back to the page_id, so a page pushed off
        # its slug landed on `/page-k8chttv912n` -- an unreadable URL, on a page that is otherwise
        # perfectly indexable, chosen by nobody. Two Roundups sharing one derived slug was all it took.
        #
        # The slug it already HAD is the best thing to name it after: the tenant (or the generator) meant
        # those words, and `_unique_slug` numbers the collision, so the page moves from
        # `/winter-gift-guide` to `/winter-gift-guide-2` rather than to its primary key.
        #
        # Uniqueness is checked against the map BEFORE the pop, or the seed would resolve straight back to
        # the slug just vacated and the incoming page would overwrite the occupant it had displaced.
        #
        # THE ROOT IS NOT A NAME. A displaced homepage has no words in its slug -- `_slugify("/")` yields
        # the generic "site" -- so that one keeps the page_id it always had rather than being moved to a
        # meaningless `/site` that could collide with a real page. The homepage path is left exactly as it
        # was; this fixes the case where there were words to keep.
        has_words = bool(str(slug or "").strip("/").strip())
        seed = occupant.get("label") or (slug if has_words else occupant["page_id"])
        taken = dict(pages)
        pages.pop(slug)
        pages[_unique_slug(taken, seed)] = dict(occupant)
    existing_label = None
    # CARRIED OVER, exactly as the label is. These three are denormalized facts about the PAGE, not about
    # the slug it happens to sit at, so rebuilding the entry from scratch must not drop them when a page
    # simply MOVES. `offer_id` is the one that bites: a catalog grid resolves its members through it
    # (runtime/publishing.py :: _collection_grid_items), so an entry without it is silently dropped from
    # every grid that lists the page -- the listicle renders blank and nothing says why. Re-publishing the
    # page was the only way to get it back, which is why "attach, THEN publish" had become folklore.
    carried = {}
    for existing_slug, entry in list(pages.items()):
        if isinstance(entry, dict) and entry.get("page_id") == page_id:
            existing_label = entry.get("label")
            carried = {key: entry[key] for key in ("offer_id", "category", "composition") if entry.get(key)}
            if existing_slug != slug:
                pages.pop(existing_slug)
    new_entry = {"page_id": page_id, "page_type": page_type, "enabled": True}
    new_entry.update(carried)
    if label or existing_label:
        new_entry["label"] = page_label(label or existing_label)
    if category:  # an explicit category still wins over the carried one
        new_entry["category"] = category
    pages[slug] = new_entry


def _put_site_index_records(saved: dict) -> None:
    """Sync the denormalized edge-resolver records for a Site: the custom-domain record (only when one is
    connected) AND the free platform-hostname record (always) so the Site serves on `{label}.<hosting-domain>`
    too (navigable free/test stores, plans/PLATFORM_HOSTNAME_SERVING.md). Best-effort — never fail a save on it."""
    try:
        repo = custom_domains_index_repository()
        for record in site_index_records(saved, creator_hosting_domain() if creator_serving_enabled() else ""):
            repo.put(record)
    except Exception:  # noqa: BLE001
        pass


def _save_site_pages(repository, site, pages_repo=None, mode="test"):
    """Validate + persist a Site whose route map changed, and refresh the domain-index route table when a
    custom domain serves it. Returns (saved_site, error_response|None).

    THE single write path for `Site.pages` -- all three callers come through here -- which is why the
    page->Site reverse edge is reconciled here rather than at each attach point. Stamping in three places
    is three chances to miss one, and a page carrying the wrong `site_id` would make an email claim the
    wrong business (plans/SITE_AS_BUSINESS_IDENTITY.md §3.1).
    """
    before = {str(entry.get("page_id") or "")
              for entry in ((repository.get(str(site.get("tenant_id") or ""),
                                            str(site.get("site_id") or "")) or {}).get("pages") or {}).values()
              if entry.get("page_id")}
    site["updated_at"] = int(time.time())
    try:
        _assert_pages_unassigned(repository, site)  # a page belongs to at most one Site — attach can't steal it
        validate_site(site)
        saved = repository.put(site)
    except (DocumentValidationError, RepositoryError) as exc:
        # LOGGED, not just returned. Every rejection here is a sentence the tenant reads on their screen
        # and nobody can read afterwards: the route map is rebuilt in memory, handed to validate_site, and
        # the failure goes straight to the browser. A tenant reporting "setting the homepage gives me an
        # error" left nothing in CloudWatch to search for, so the only way to learn which of the rules
        # fired was to ask them to read it back (2026-10-30). The route map goes with it, because WHICH
        # slug is invalid is the whole question and the message names only one of them.
        logger.warning("site %s route map rejected for %s: %s | pages=%s",
                       site.get("site_id"), site.get("tenant_id"), exc,
                       sorted((site.get("pages") or {}).keys()))
        return None, error_response(str(exc), code="invalid_site")
    _put_site_index_records(saved)  # custom-domain (if any) + the free platform-hostname record
    _reconcile_page_site_ids(saved, before, pages_repo, mode=mode)
    return saved, None


def _reconcile_page_site_ids(site, before_page_ids, pages_repo=None, mode="test"):
    """Write the page->Site reverse edge for pages that JOINED or LEFT this Site.

    Only the difference is written. A Site with thirty pages saved for an unrelated reason must not
    rewrite thirty page documents -- that is thirty chances to collide with a tenant editing one of them,
    for no change at all.

    Best-effort by design: the route map in `Site.pages` is the source of truth and has already been
    persisted. A failure here leaves a stale reverse edge, which the backfill repairs; raising would undo
    a Site save the tenant already saw succeed.
    """
    tenant_id = str((site or {}).get("tenant_id") or "")
    site_id = str((site or {}).get("site_id") or "")
    if not tenant_id or not site_id:
        return
    now = {str(entry.get("page_id") or "")
           for entry in ((site or {}).get("pages") or {}).values() if entry.get("page_id")}
    joined, left = now - set(before_page_ids or ()), set(before_page_ids or ()) - now
    if not joined and not left:
        return
    try:
        if pages_repo is None:
            from stripe_link.repositories.documents import pages_repository

            pages_repo = pages_repository(mode=mode)
        for page_id in sorted(joined):
            pages_repo.set_site_id(tenant_id, page_id, site_id)
        for page_id in sorted(left):
            # Cleared, not reassigned: a detached page belongs to no Site until it is attached again, and
            # leaving the old id would have it answer "whose business is this?" with a Site that no longer
            # routes it.
            pages_repo.set_site_id(tenant_id, page_id, "")
    except Exception as exc:  # noqa: BLE001 - see the docstring; the route map is already saved
        logger.warning("page site_id reconcile failed for site %s: %s", site_id, exc)


def set_homepage(event, repository, site_id, mode="test", pages_repo=None):
    """Make a page the Site's homepage: attach it at "/" with page_type=homepage (plans/SITE_OBJECT.md §2.5b).
    Any different page currently at "/" moves to its own slug so it stays served — and linkable from the new
    homepage's catalog grid."""
    try:
        body = parse_json_body(event)
    except ValueError as exc:
        return error_response(str(exc), code="invalid_request")
    tenant_id = tenant_id_from_event(event, body)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    page_id = str(body.get("page_id") or "").strip()
    if not page_id:
        return error_response("page_id is required.", code="missing_page")
    site = repository.get(tenant_id, site_id)
    if not site:
        return error_response("Site not found.", status_code=404, code="not_found")
    pages = dict(site.get("pages") or {})
    _attach_page_to_site(pages, page_id=page_id, slug="/",
                         page_type=str(body.get("page_type") or "homepage").strip() or "homepage")
    # THE SAME LINK `attach_page` records, and it was missing here -- the two actions place a page on the
    # Site and differ only in which slug. A homepage set but not yet re-published therefore had no
    # `offer_id` on its entry, so a catalog grid listing it dropped it silently: the listicle that is the
    # Site's own homepage rendered blank, which is how this was found (2026-11-05).
    _record_offer_link_on_attach(pages, page_id, tenant_id, mode=mode)
    site["pages"] = pages
    saved, error = _save_site_pages(repository, site, pages_repo, mode=mode)
    return error or json_response({"site": saved})


def attach_page(event, repository, site_id, mode="test", pages_repo=None):
    """Attach a page to the Site at a chosen slug with a page_type (+ optional category for a category page).
    The generalized route-map primitive (plans/SITE_OBJECT.md §2.5b Slice 2); the storefront/category builder
    uses it, and it seeds the full route-map editor later."""
    try:
        body = parse_json_body(event)
    except ValueError as exc:
        return error_response(str(exc), code="invalid_request")
    tenant_id = tenant_id_from_event(event, body)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    page_id = str(body.get("page_id") or "").strip()
    if not page_id:
        return error_response("page_id is required.", code="missing_page")
    # NORMALIZED, THEN SANITIZED. `normalize_route_path` lowercases and adds the leading slash, and stops
    # there -- so a space or an underscore survived it and was refused several frames later by
    # `_SITE_SLUG_RE` as "Site page slug '/a b' is invalid", which reads as a bug rather than as a typo.
    # Sanitizing here means the tenant gets the slug they meant instead of a rejection; the input does the
    # same as they type, so what they see is what they get.
    slug = normalize_route_path(body.get("slug"))
    if slug and slug != "/":
        # PER SEGMENT. A category page lives at `/category/supplements`, and `_SITE_SLUG_RE` allows the
        # nesting -- sanitising the whole path in one pass would fold the separator into a hyphen and
        # quietly move every nested page to a new address.
        segments = [sanitize_slug(part, fallback="") for part in slug.lstrip("/").split("/")]
        slug = "/" + "/".join(part for part in segments if part)
    if slug == "/" or not slug:
        logger.info("attach rejected for %s: slug %r is empty or the root", tenant_id, body.get("slug"))
        return error_response("Use the homepage action to place a page at the root.", code="invalid_slug")
    if is_reserved_slug(slug):
        logger.info("attach rejected for %s: slug %r is reserved", tenant_id, slug)
        return error_response(
            f"'{slug}' is reserved for the sales funnel and can't be assigned manually.",
            code="reserved_slug",
        )
    site = repository.get(tenant_id, site_id)
    if not site:
        return error_response("Site not found.", status_code=404, code="not_found")
    pages = dict(site.get("pages") or {})
    # THE ROOT IS NOT A SLOT THIS ACTION MAY EMPTY. Attach already refuses to place a page AT "/" and
    # points at the homepage action; it did not stop the mirror image -- moving the page that is ALREADY
    # at "/" somewhere else. `_attach_page_to_site` pops a page from its old slug, so attaching the
    # homepage at a tidier address silently left the Site with no root at all, and a verified custom
    # domain answering 404 at its own front door with nothing on screen to say why (2026-11-05).
    #
    # Refused rather than auto-promoting another page: which page becomes the homepage is a decision only
    # the tenant can make, and guessing would replace a visible 404 with a storefront quietly serving
    # something nobody chose. `set_homepage` is one click and already moves the displaced page to its own
    # slug, so the way out is the action this message names.
    if str((pages.get("/") or {}).get("page_id") or "") == page_id:
        logger.info("attach rejected for %s: page %s is the homepage of %s", tenant_id, page_id, site_id)
        return error_response(
            "That page is this Site's homepage. Set another page as the homepage first — "
            "the current one moves to its own slug automatically.",
            code="homepage_move_refused",
        )
    _attach_page_to_site(
        pages, page_id=page_id, slug=slug,
        page_type=str(body.get("page_type") or "landing").strip() or "landing",
        category=str(body.get("category") or "").strip() or None,
        label=str(body.get("label") or "").strip() or None,
    )
    _record_offer_link_on_attach(pages, page_id, tenant_id, mode=mode)
    site["pages"] = pages
    saved, error = _save_site_pages(repository, site, pages_repo, mode=mode)
    if error is None:
        # The page now HAS an identity; its artifact was rendered without one. See _republish_page.
        _republish_page(tenant_id, page_id, pages_repo, mode=mode)
    return error or json_response({"site": saved})


def _record_offer_link_on_attach(pages: dict, page_id: str, tenant_id: str, mode: str = "test") -> None:
    """Record a just-attached PUBLISHED offer page's offer_id on its route-map entry immediately, so it's
    eligible for storefront grids without waiting for a re-publish. (Publishing denormalizes the same link via
    _denormalize_page_catalog; this makes attach-a-product-then-see-it-in-the-store work in one step. Only
    published pages qualify — a draft has no live artifact to link to.) Best-effort: never block the attach."""
    try:
        page = pages_repository(mode=mode).get(tenant_id, page_id)
    except Exception:  # noqa: BLE001 - a lookup failure just defers the link to the next publish
        return
    if not page or page.get("status") != "published":
        return
    offer_id = str(page.get("offer_id") or "")
    if not offer_id:
        return
    for entry in pages.values():
        if isinstance(entry, dict) and entry.get("page_id") == page_id:
            entry["offer_id"] = offer_id


def detach_page(event, repository, site_id, mode="test", pages_repo=None):
    """Remove a page from the Site's route map, freeing it to be attached to another Site (a page belongs to
    at most one Site — plans/SITE_OBJECT.md §2.5b). `page_id` comes from the query string. Idempotent: a page
    not on this Site is a no-op success."""
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    page_id = str(query_params(event).get("page_id") or "").strip()
    if not page_id:
        return error_response("page_id is required.", code="missing_page")
    site = repository.get(tenant_id, site_id)
    if not site:
        return error_response("Site not found.", status_code=404, code="not_found")
    pages = {slug: entry for slug, entry in (site.get("pages") or {}).items()
             if not (isinstance(entry, dict) and entry.get("page_id") == page_id)}
    site["pages"] = pages
    saved, error = _save_site_pages(repository, site, pages_repo, mode=mode)
    if error is None:
        # The mirror of attach: the page must stop claiming an identity it no longer has.
        _republish_page(tenant_id, page_id, pages_repo, mode=mode)
    return error or json_response({"site": saved})


def check_subdomain(event, registry):
    """Availability check for a desired platform subdomain. Public to the dashboard; returns the
    normalized label, whether it's free, why not, and a few suggestions. `site_id` (optional) lets a
    Site re-check its own current label without seeing it as 'taken'."""
    params = (event or {}).get("queryStringParameters") or {}
    raw = params.get("name") or params.get("subdomain") or ""
    site_id = params.get("site_id") or ""
    label = normalize_subdomain(raw)
    result = {
        "input": raw,
        "normalized": label,
        "hostname": f"{label}.{hosting_domain()}" if label else "",
        "available": False,
        "reason": "",
        "suggestions": [],
        "owned_by_you": False,
    }
    rule = subdomain_rule_error(label)
    if rule:
        result["reason"] = rule
        result["suggestions"] = suggest_subdomains(raw, registry) if label else []
        return json_response(result)
    reservation = registry.reservation_of(label)
    if reservation and reservation.get("site_id") != site_id:
        tenant_id = tenant_id_from_event(event)
        # If the reservation belongs to this tenant, the label isn't "taken" — it's their own Site's address
        # in the other mode. Point them at Copy to Live instead of a dead-end + alternative names.
        if tenant_id and reservation.get("tenant_id") == tenant_id:
            result["owned_by_you"] = True
            result["reason"] = "You already use this address on another Site of yours — use Copy to Live to bring it here."
        else:
            result["reason"] = "That name is already taken."
            result["suggestions"] = suggest_subdomains(label, registry)
        return json_response(result)
    result["available"] = True
    return json_response(result)


def create_site(event, repository, registry=None, mode="test"):
    registry = registry or subdomain_registry()
    try:
        document = parse_json_body(event)
        if not isinstance(document, dict):
            return error_response("Site body must be an object.", code="invalid_site")
        if not _SITE_ID_RE.match(str(document.get("site_id") or "")):
            document["site_id"] = generate_site_id()
        document["document_type"] = "site"
        # SERVER-OWNED, like document_type and updated_at above it, and for a sharper reason.
        #
        # A Site used to say which books it belongs to TWICE -- `stripe_mode`, stamped by the mode-scoped
        # repository, and `environment`, which arrived in the payload and was what the live-only domain
        # gate read. A document sent with environment="live" during a test-mode request landed in the TEST
        # partition and still passed that gate: the reputational harm the gate exists to prevent ("a test
        # Site serving a real domain would present sandbox pages as a real business"), reached by a
        # different door. Setting it server-side from the request's mode closed that door; collapsing the
        # two fields into one (2026-10-23) removes the door.
        #
        # Still written here, before validate_site, rather than left to the repository's stamp on put --
        # the document has to be valid before anything else looks at it, and both come from `mode`.
        document["stripe_mode"] = "live" if mode == "live" else "test"
        # And the abolished name does not get to come back through the door it left by. Nothing reads
        # `environment` on a Site any more, so a client-supplied one is inert today -- but it would be
        # stored, and the next reader to reach for the familiar word would find it there and believe it.
        # Dropping it here also migrates a legacy row the moment it is next saved.
        document.pop("environment", None)
        document.setdefault("schema_version", SITE_SCHEMA_VERSION)
        document.setdefault("tenant_id", tenant_id_from_event(event, document))
        now = int(time.time())
        document.setdefault("created_at", now)
        document["updated_at"] = now
        _ensure_platform_hostname(document, mode)
        # Read the stored Site BEFORE validating: same_as verification state is server-owned and has to be
        # restored from what we stored, not taken from the payload. A client that could send
        # verification.state="verified" could assert any brand's real profile as its own identity in our
        # JSON-LD -- which is the whole reason sameAs is gated. See domain/social_links.py.
        existing = repository.get(str(document.get("tenant_id") or ""), str(document.get("site_id") or ""))
        organization = document.get("organization")
        if isinstance(organization, dict) and organization.get("same_as") is not None:
            organization["same_as"] = preserve_verification(organization, (existing or {}).get("organization"))
        if isinstance(organization, dict):
            # The same merge for the business email, and for the same reason: `email_verified` decides
            # whether SES puts that address in a Reply-To, so a client that could set it could receive
            # another business's customer replies. Changing the address drops the proof
            # (plans/SITE_AS_BUSINESS_IDENTITY.md §P3).
            organization.update(preserve_email_verification(organization, (existing or {}).get("organization")))
        # THE CAP, and only for a Site that does not exist yet. This endpoint is an upsert, so gating it
        # unconditionally would lock a tenant out of EDITING the Sites they already have the moment they
        # went over -- the opposite of a soft-lock, and it would strand them with no way to archive their
        # way back under (plans/SITE_AS_BUSINESS_IDENTITY.md §P5).
        if existing is None:
            over = _site_cap_error(str(document.get("tenant_id") or ""), repository, mode)
            if over is not None:
                return over
        else:
            # SOFT-LOCK. An existing Site over the cap keeps serving every published page -- taking a
            # storefront down for a lapsed subscription is not a lever we have -- but its EDITING stops.
            # Archiving is deliberately still allowed through `delete_site`/archive, because archiving is
            # how the tenant chooses which Sites stay active and it must never be the thing that is
            # blocked (plans/SITE_AS_BUSINESS_IDENTITY.md §P5).
            locked = _locked_site_error(existing, repository, mode)
            if locked is not None:
                return locked
        record_hosting_history(existing, document)
        fit_page_labels(document.get("pages"))  # derived from page names, which can outrun the cap
        validate_site(document)
        _assert_pages_unassigned(repository, document)
        _reserve_subdomain(registry, document)
        # An edit that flips the Site's search visibility (seo_enabled) must re-render the pages, since robots +
        # the storefront chrome are baked into each artifact at publish time (mirrors archive re-render).
        saved = repository.put(document)
        if existing is not None and site_seo_enabled(existing) != site_seo_enabled(saved):
            _republish_site_pages(str(saved.get("tenant_id") or ""), saved, mode=mode)
        return json_response({"site": saved}, status_code=201)
    # CustomDomainError included because the username cap raises it. Left out, a tenant spending their last
    # rename would have got a 500 instead of the sentence explaining what happened.
    except (CustomDomainError, DocumentValidationError, ValueError, RepositoryError) as exc:
        return error_response(str(exc), code="invalid_site")


def _site_allowance(tenant_id: str, mode: str = "") -> dict:
    """How many Sites this tenant may run in `mode` (plans/SITE_AS_BUSINESS_IDENTITY.md §P5).

    FAILS OPEN, like `require_capability` beside it: a cap that cannot read its own inputs must not 500 a
    tenant action or stop a paying customer working. Enforcement degrades to "allowed", never to broken.

    THE TENANT PROFILE ONLY. The paid numbers are denormalized there by the billing webhook precisely so
    this path never reads PlatformPlansTable -- the same rule `ai_generations` follows. Reaching for the
    plans table here to look up the free floor would buy a new IAM grant and an extra read on every Site
    write, to learn a constant.
    """
    from stripe_link.domain.site_quota import UNLIMITED, site_allowance
    from stripe_link.repositories.documents import tenant_profiles_repository

    try:
        tenant = tenant_profiles_repository().get(tenant_id, tenant_id)
    except Exception:  # noqa: BLE001 - see the docstring
        logger.exception("site cap: could not read the profile for %s", tenant_id)
        return {"allowance": UNLIMITED, "source": "unreadable"}
    return site_allowance(tenant)


def _countable_sites(tenant_id: str, repository, mode: str) -> list[dict]:
    """The tenant's cap-countable Sites IN THIS MODE. The repository is already mode-scoped, so this is
    the mode's own partition rather than a filter anyone has to remember to apply."""
    from stripe_link.domain.site_quota import countable_sites

    return countable_sites(repository.list_for_tenant(tenant_id) or [])


def _site_cap_error(tenant_id: str, repository, mode: str):
    """A 403 when creating one more Site would exceed the plan, else None."""
    from stripe_link.domain.site_quota import UNLIMITED, over_cap_message

    if not tenant_id:
        return None
    allowance = _site_allowance(tenant_id, mode)["allowance"]
    if allowance == UNLIMITED:
        return None
    try:
        count = len(_countable_sites(tenant_id, repository, mode))
    except Exception:  # noqa: BLE001 - fail open; a cap that cannot count must not block
        logger.exception("site cap: could not count Sites for %s", tenant_id)
        return None
    if count < max(int(allowance), 0):
        return None
    logger.info("site cap reached for %s in %s: %s of %s", tenant_id, mode, count, allowance)
    return error_response(over_cap_message(allowance), status_code=403, code="site_cap_reached")


def _locked_site_error(site: dict, repository, mode: str):
    """A 403 when this Site is over the tenant's cap, else None. Fails open like its siblings."""
    from stripe_link.domain.site_quota import UNLIMITED, locked_site_ids, over_cap_message

    tenant_id = str((site or {}).get("tenant_id") or "")
    site_id = str((site or {}).get("site_id") or "")
    if not tenant_id or not site_id:
        return None
    allowance = _site_allowance(tenant_id, mode)["allowance"]
    if allowance == UNLIMITED:
        return None
    try:
        locked = locked_site_ids(repository.list_for_tenant(tenant_id) or [], allowance)
    except Exception:  # noqa: BLE001 - fail open
        logger.exception("site cap: could not resolve locked Sites for %s", tenant_id)
        return None
    if site_id not in locked:
        return None
    logger.info("site %s is over the cap for %s (%s allowed)", site_id, tenant_id, allowance)
    return error_response(
        f"This Site is paused because it is over your plan's limit. {over_cap_message(allowance)}",
        status_code=403, code="site_over_cap",
    )


def _reserve_subdomain(registry, document: dict) -> None:
    """Atomically claim the Site's platform subdomain in the global registry (first-claim-wins).
    Custom-domain hosting is validated/reserved elsewhere, so it's skipped here."""
    hosting = document.get("hosting") or {}
    if hosting.get("type") == "custom":
        return
    hostname = str(hosting.get("platform_hostname") or "")
    # The LABEL, not the hostname's first part: a test-mode Site's host is `{label}-test`, and both modes
    # must trace back to the one reservation the tenant owns.
    label = platform_label(hostname)
    if not label:
        return
    rule = subdomain_rule_error(label)
    if rule:
        raise DocumentValidationError(rule)
    now = int(time.time())
    site_id = str(document.get("site_id") or "")
    tenant_id = str(document.get("tenant_id") or "")
    # BOTH names are claimed together. `{label}-test` is itself a legal label, so without this a second
    # tenant could claim `maria-test` and take over the first tenant's test-mode host -- the one hole in
    # choosing a suffix over a whole extra subdomain level.
    for name in (label, f"{label}{TEST_HOST_SUFFIX}"):
        if registry.reserve(name, site_id=site_id, tenant_id=tenant_id, now=now):
            continue
        suggestions = suggest_subdomains(label, registry)
        hint = f" Try: {', '.join(suggestions)}." if suggestions else ""
        raise DocumentValidationError(f"The address '{hostname}' is already taken.{hint}")
    _reserve_creator_username(registry, document, fallback=label)


def _reserve_creator_username(registry, document: dict, *, fallback: str) -> None:
    """Claim the Site's link-in-bio handle in the SAME registry as subdomain labels.

    One namespace is what stops `maria.jbay.uk` and `jbay.page/maria` being different people. It costs a
    second row only when the handle differs from the label; when it matches, `reserve` is idempotent for the
    Site that already owns it, so the common case writes nothing new.
    """
    handle = str((document.get("hosting") or {}).get("creator_username") or "").strip().lower()
    if not handle or handle == fallback:
        return
    rule = subdomain_rule_error(handle)
    if rule:
        raise DocumentValidationError(rule)
    claimed = registry.reserve(
        handle,
        site_id=str(document.get("site_id") or ""),
        tenant_id=str(document.get("tenant_id") or ""),
        now=int(time.time()),
    )
    if not claimed:
        suggestions = suggest_subdomains(handle, registry)
        hint = f" Try: {', '.join(suggestions)}." if suggestions else ""
        raise DocumentValidationError(f"The username '{handle}' is already taken.{hint}")


def get_site(event, repository, site_id):
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    site = repository.get(tenant_id, site_id)
    if not site:
        return error_response("Site not found.", status_code=404, code="not_found")
    return json_response({"site": site})


def list_sites(event, repository):
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    sites = repository.list_for_tenant(tenant_id)
    _refresh_eligibility(repository, tenant_id, sites)
    # Tell the dashboard THIS environment's free-tier hosting domain (prod jbay.uk / test jbay.be) so the
    # "store address" suffix + copy reflect the env instead of a hardcoded value.
    # TWO facts, deliberately separate. `creator_domain` is the apex, present as soon as the environment has
    # one -- the dashboard needs it to ASK for a handle, and handles must be claimable before the domain goes
    # live or every tenant created in the meantime ends up with one auto-derived from their store label, which
    # is the thing the field exists to avoid. `creator_serving` says whether it actually RESOLVES yet, which is
    # the narrower question of whether a hub may advertise that URL as its public address.
    # usernames_left travels WITH each Site so the builder can say "2 changes left" before the tenant commits
    # to one. A cap discovered at the point of refusal reads as a bug; one known in advance is a guardrail.
    for site in sites:
        site["usernames_left"] = usernames_left(site)
    # The Site cap travels the same road as `usernames_left` above, for the reason stated there: a cap
    # discovered at the point of refusal reads as a bug, one known in advance is a guardrail. §P5 shipped
    # the enforcement without this, which left a tenant to meet their own plan limit as a 403.
    cap = _site_cap_state(tenant_id, sites)
    for site in sites:
        site["over_cap"] = str(site.get("site_id") or "") in cap["locked_site_ids"]
    return json_response({"sites": sites, "hosting_domain": hosting_domain(),
                          "creator_domain": creator_hosting_domain(),
                          "creator_serving": creator_serving_enabled(),
                          "site_cap": {key: cap[key] for key in ("allowance", "used", "remaining",
                                                                 "unlimited", "source")}})


def _site_cap_state(tenant_id: str, sites: list[dict]) -> dict:
    """What the Sites screen needs to show the cap BEFORE it bites: the number, how much is spent, and
    which Sites are over it.

    Computed from the Sites the caller already loaded, so showing the cap costs one profile read and no
    extra query. Fails open to `unlimited`, like every other gate here -- a screen that cannot resolve
    the cap shows no limit rather than inventing one and telling a paying tenant they are full.
    """
    from stripe_link.domain.site_quota import UNLIMITED, countable_sites, locked_site_ids

    # THE SAME resolver the gates use. Resolving it a second way here is how a screen and a refusal come
    # to disagree about whether a tenant is full -- the exact confusion this slice exists to remove.
    resolved = _site_allowance(tenant_id)
    allowance = resolved["allowance"]
    used = len(countable_sites(sites))
    unlimited = allowance == UNLIMITED
    return {
        "allowance": None if unlimited else max(int(allowance), 0),
        "used": used,
        # None rather than a negative number: "−1 left" is not a sentence any screen should have to print.
        "remaining": None if unlimited else max(int(allowance) - used, 0),
        "unlimited": unlimited,
        "source": resolved["source"],
        "locked_site_ids": set() if unlimited else locked_site_ids(sites, allowance),
    }


def _refresh_eligibility(repository, tenant_id, sites):
    """Recompute each Site's indexing eligibility from the live Connect + domain state and persist any change,
    so the badge self-heals when the Sites screen loads (e.g. after a domain verified or Connect was captured).
    Best-effort: never fail the listing on a recompute error."""
    now = int(time.time())
    for site in sites:
        try:
            changed = False
            connect_verified, connect_restricted = _connect_state(tenant_id, site.get("stripe_mode"))
            eligibility = compute_site_eligibility(
                site, connect_verified=connect_verified, connect_restricted=connect_restricted,
                domain_verified=site_domain_verified(site),
            )
            if eligibility != (site.get("indexing") or {}).get("eligibility"):
                site["indexing"] = {**(site.get("indexing") or {}), "eligibility": eligibility, "eligibility_updated_at": now}
                changed = True
            # Backfill an IndexNow key for a verified Site that predates key generation (needed for SEO-15).
            if site_domain_verified(site) and not ((site.get("seo") or {}).get("indexnow_key")):
                site["seo"] = {**(site.get("seo") or {}), "indexnow_key": generate_indexnow_key()}
                changed = True
            if changed:
                site["updated_at"] = now
                repository.put(site)
        except Exception:
            continue


def update_site_status(event, repository, site_id, mode="test"):
    try:
        body = parse_json_body(event)
    except ValueError as exc:
        return error_response(str(exc), code="invalid_site_status")
    status = str(body.get("status") or "").strip()
    if status not in {"draft", "active", "archived"}:
        return error_response("Site status must be one of: draft, active, archived.", code="invalid_site_status")
    tenant_id = tenant_id_from_event(event, body)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    site = repository.get(tenant_id, site_id)
    if not site:
        return error_response("Site not found.", status_code=404, code="not_found")
    status_changed = str(site.get("status") or "") != status
    site["status"] = status
    site["updated_at"] = int(time.time())
    try:
        saved = repository.put(site)
    except RepositoryError as exc:
        return error_response(str(exc), code="invalid_site_status")
    # Archiving/reactivating changes each page's robots directive (noindex when archived), so re-render the
    # Site's pages immediately — the dashboard tells the tenant it takes effect now.
    if status_changed:
        _republish_site_pages(tenant_id, saved, mode=mode)
    return json_response({"site": saved})


def delete_site(event, repository, site_id, *, registry=None, other_mode_repo=None, mode="live"):
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    deleted = repository.delete(tenant_id, site_id)
    if not deleted:
        return error_response("Site not found.", status_code=404, code="not_found")
    # Deleted FIRST, released after. The other order frees the name while the Site still answers on it,
    # and another tenant could claim a live address out from under it.
    released = _release_subdomain_if_gone(
        deleted, tenant_id, site_id, mode=mode, registry=registry, other_mode_repo=other_mode_repo)
    return json_response({"site": deleted, "released_subdomains": released})


def _release_subdomain_if_gone(site, tenant_id, site_id, *, mode, registry=None, other_mode_repo=None):
    """Free the Site's platform names, but only once the Site is gone from BOTH modes.

    A reservation is NOT per mode. `_reserve_subdomain` claims `{label}` and `{label}-test` together and
    says why: "`{label}-test` is itself a legal label, so without this a second tenant could claim
    `maria-test` and take over the first tenant's test-mode host." They are one claim in two rows, owned
    by one site_id -- and because a site_id survives a cross-mode copy, the live Site and its test
    counterpart share it.

    So releasing on a single-mode delete would be wrong twice over: it would hand back a name the Site in
    the other mode is still answering on, and it would reopen exactly the hijack hole that pairing closes.
    The Site row IS mode-scoped, so deleting the test one leaves the live one untouched -- which is
    precisely why "is it gone?" has to be asked of both.

    Best-effort: a release that fails leaves the reservation in place, which is the state this code was
    written to improve on and never worse than it.
    """
    hosting = site.get("hosting") if isinstance(site.get("hosting"), dict) else {}
    if hosting.get("type") == "custom":
        return []
    label = platform_label(hosting.get("platform_hostname"))
    if not label:
        return []
    other = "test" if str(mode) == "live" else "live"
    try:
        repo = other_mode_repo if other_mode_repo is not None else sites_repository(mode=other)
        if repo.get(tenant_id, site_id):
            return []          # still live in the other mode: the claim is still in use
    except Exception:  # noqa: BLE001 - an unreadable sibling means we cannot prove it is gone, so keep it
        return []
    registry = registry or subdomain_registry()
    released = []
    for name in (label, f"{label}{TEST_HOST_SUFFIX}"):
        try:
            if registry.release(name, site_id=site_id):
                released.append(name)
        except Exception:  # noqa: BLE001 - the Site is already deleted; a stuck name must not 500
            logger.warning("Could not release subdomain %s for site %s", name, site_id)
    return released


# ---------------------------------------------------------------------------------------------------------
# Custom-domain bridge (plans/SITE_OBJECT.md §2.6 first slice): a Site connects its own domain, which serves
# the Site's homepage (the "/" page) via the existing Cloudflare-for-SaaS resolver. On verification the domain
# becomes canonical and the Site can be index-eligible. Path-aware multi-page serving is deferred.
# ---------------------------------------------------------------------------------------------------------

def _cloudflare_config():
    zone_id = os.environ.get("CLOUDFLARE_ZONE_ID", "")
    api_token = get_cloudflare_api_token()
    target_host = os.environ.get("CUSTOM_DOMAIN_TARGET_HOST", "domains.jbay.uk")
    return zone_id, api_token, target_host


def _apex_proxy_ips():
    """The static A/AAAA IPs for apex proxying (plans/SITE_OBJECT.md §2.6b), read from config. Empty until
    Cloudflare apex proxying is procured — then apex domains switch from ALIAS/flattening guidance to plain
    A/AAAA records (works on every provider, incl. Route 53) with no code change."""
    def _ips(name):
        return tuple(ip.strip() for ip in str(os.environ.get(name) or "").split(",") if ip.strip())
    return _ips("CLOUDFLARE_APEX_IPV4"), _ips("CLOUDFLARE_APEX_IPV6")


def _connect_state(tenant_id, stripe_mode):
    """(connect_verified, connect_restricted) for the tenant. Prefers the Connect verification the
    account.updated webhook captured on the stripe_keys doc; if it was never captured (a pre-existing connected
    account that hasn't had an update) but the tenant has a connected account, pulls the live status from
    Stripe ONCE and persists it — so eligibility reflects reality instead of a missing webhook."""
    mode = "live" if stripe_mode == "live" else "test"
    try:
        keys_repo = stripe_keys_repository()
        keys = keys_repo.get(tenant_id, mode)
    except Exception:
        return False, False
    state = str((keys or {}).get("connect_verification") or "")
    if state:
        return state == "verified", state == "restricted"
    account_id = str((keys or {}).get("connect_account_id") or "").strip()
    if not account_id:
        return False, False
    try:
        api_key = get_platform_secret_key(mode)
        if not api_key:
            return False, False
        account = stripe_request("GET", f"/accounts/{account_id}", api_key=api_key)
    except Exception:
        return False, False
    fields = connect_state_fields(account, now=int(time.time()))
    try:
        keys_repo.put({**keys, **fields, "mode": mode})
    except Exception:
        pass
    new_state = fields.get("connect_verification")
    return new_state == "verified", new_state == "restricted"


def _ensure_homepage(document, homepage_page_id):
    """The custom domain serves the Site's homepage — the page at slug "/". Returns its page_id, designating
    the requested page as homepage (moving it to "/") when the Site doesn't have one yet."""
    pages = document.get("pages") or {}
    root = pages.get("/")
    if isinstance(root, dict) and root.get("page_id"):
        return root["page_id"]
    homepage_page_id = str(homepage_page_id or "").strip()
    if not homepage_page_id:
        return None
    for slug, entry in list(pages.items()):
        if isinstance(entry, dict) and entry.get("page_id") == homepage_page_id:
            pages.pop(slug)
            pages["/"] = dict(entry)
            document["pages"] = pages
            return homepage_page_id
    # The Site doesn't track this page yet (it was created after the Site, before the page↔Site editor exists)
    # — attach the chosen page as the homepage so the domain has something to serve.
    pages["/"] = {"page_id": homepage_page_id, "page_type": "landing", "enabled": True}
    document["pages"] = pages
    return homepage_page_id


def _tag_www_records(records, domain):
    """Annotate the paired www hostname's DNS rows so the dashboard explains they set up a redirect, not a
    second live site — the www host 301s to the apex once its cert issues."""
    note = f"Points www at us so it 301-redirects to {domain} (your canonical root domain)."
    for rec in records or []:
        rec["note"] = note
    return records or []


def _setup_www_redirect(domain, *, zone_id, api_token, target_host, dcv_uuid, site_id, tenant_id):
    """For an APEX custom domain, provision a `www.<apex>` custom hostname that 301-redirects to the apex (the
    canonical, SEO — plans/SITE_OBJECT.md §2.6b). Best-effort: the apex works regardless of www. The redirect
    is driven by a `redirect_to` field on the www domain-index record (the resolver/Worker read it). Returns
    (www_hostname_id, www_dns_records, www_status), all empty on failure."""
    www = f"www.{domain}"
    try:
        www_hostname = create_custom_hostname(www, zone_id=zone_id, api_token=api_token)
    except CustomDomainError:
        www_hostname = find_custom_hostname(www, zone_id=zone_id, api_token=api_token)
    if not www_hostname:
        return "", [], ""
    www_records = _tag_www_records(
        custom_hostname_dns_records(www_hostname, hostname=www, dns_target=target_host, dcv_delegation_uuid=dcv_uuid), domain
    )
    www_status, _ = derive_status(cloudflare_hostname=www_hostname)
    try:
        custom_domains_index_repository().put(
            {"tenant_id": tenant_id, "domain": www, "redirect_to": domain, "status": www_status, "site_id": site_id}
        )
    except Exception:
        pass
    return str(www_hostname.get("id") or ""), www_records, www_status


def _teardown_www_redirect(provisioning, domain, *, zone_id, api_token, tenant_id):
    """Best-effort teardown of the paired www→apex redirect (Cloudflare hostname + index record) on disconnect."""
    www_id = str((provisioning or {}).get("www_custom_hostname_id") or "")
    if www_id and zone_id and api_token:
        try:
            delete_custom_hostname(www_id, zone_id=zone_id, api_token=api_token)
        except CustomDomainError:
            pass
    if domain:
        try:
            custom_domains_index_repository().delete(tenant_id, f"www.{domain}")
        except RepositoryError:
            pass


def _refresh_www_status(provisioning, domain, *, zone_id, api_token, dcv_uuid, site_id, tenant_id):
    """Re-poll the paired www hostname's status and re-write its redirect index record, so the www→apex
    redirect goes live once www's certificate issues. Best-effort; returns the fresh www dns_records (or [])."""
    www_id = str((provisioning or {}).get("www_custom_hostname_id") or "")
    if not www_id or not zone_id or not api_token:
        return []
    www = f"www.{domain}"
    try:
        www_hostname = get_custom_hostname(www_id, zone_id=zone_id, api_token=api_token)
    except CustomDomainError:
        return list((provisioning or {}).get("www_dns_records") or [])
    www_status, _ = derive_status(cloudflare_hostname=www_hostname)
    www_records = _tag_www_records(
        custom_hostname_dns_records(www_hostname, hostname=www, dns_target=provisioning.get("dns_target") or "", dcv_delegation_uuid=dcv_uuid), domain
    )
    provisioning["www_status"] = www_status
    provisioning["www_dns_records"] = www_records
    try:
        custom_domains_index_repository().put(
            {"tenant_id": tenant_id, "domain": www, "redirect_to": domain, "status": www_status, "site_id": site_id}
        )
    except Exception:
        pass
    return www_records


def _recompute_eligibility(site, tenant_id, now):
    connect_verified, connect_restricted = _connect_state(tenant_id, site.get("stripe_mode"))
    eligibility = compute_site_eligibility(
        site, connect_verified=connect_verified, connect_restricted=connect_restricted,
        domain_verified=site_domain_verified(site),
    )
    # `reasons` is DROPPED, not merged past. It was never written by this side -- the dashboard seeds it
    # once at Site creation (`["no_custom_domain"]`) and nothing has updated it since -- so merging the
    # old `indexing` dict carried a stale reason forward over every recomputation. A Site on a live
    # custom domain ended up storing `eligibility: "eligible"` beside `reasons: ["no_custom_domain"]`:
    # the verdict and its stated cause flatly contradicting each other in one record.
    #
    # Nothing reads it today, so this is not a live bug -- it is the shape of one. Every emitter wrote and
    # none withdrew, which is how a notice outlives its cause; the next reader to trust that field would
    # inherit the contradiction rather than discover it (`feedback_a_notice_must_mirror_its_predicate`).
    indexing = {key: value for key, value in (site.get("indexing") or {}).items() if key != "reasons"}
    site["indexing"] = {**indexing, "eligibility": eligibility, "eligibility_updated_at": now}
    return eligibility


def start_site_email_verification(event, repository, site_id, *, mailer_send=None,
                                  now_fn=lambda: int(time.time()), code_fn=None, validator=None):
    """Mail a code to the address this Site wants its customer replies to reach.

    This began as the Site-scoped twin of an account-level `profile.start_business_email_verification`,
    deliberately a twin rather than a generalisation: the two stored their pending record in different
    documents, and the only thing they genuinely shared -- the rules about codes -- already lived in
    `domain/business_email.py`. §P4 then deleted the account-level one, so this is the ONLY way a tenant
    proves a reply address, and `domain/business_email.py` is where its rules are still tested.

    The code goes to the NEW address, which is the whole point: it proves the tenant controls the mailbox
    they are asking us to put in every Reply-To for this business. It is salted with the SITE, so proving
    one Site's mailbox confirms nothing about another (§P3).
    """
    from stripe_link.email_validation import check_email
    from stripe_link.mailer import send_email

    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    site = repository.get(tenant_id, site_id)
    if not site:
        return error_response("Site not found.", status_code=404, code="not_found")

    email = str((parse_json_body(event) or {}).get("email") or "").strip().lower()
    if not looks_like_email(email):
        return error_response("That does not look like an email address.", code="invalid_email")
    if is_disposable(email):
        return error_response("That looks like a disposable address. Please use your business email.",
                              code="disposable_email")
    # Debounce fails OPEN: an outage must not stop a tenant setting up a business.
    verdict = (validator or check_email)(email)
    if not verdict["allowed"]:
        return error_response(verdict["reason"], code="rejected_email")

    code = str(code_fn() if code_fn else secrets.randbelow(10 ** CODE_DIGITS)).zfill(CODE_DIGITS)
    now = int(now_fn())
    organization = dict(site.get("organization") or {})
    organization["email_verification"] = start_verification(
        email, tenant_id=tenant_id, code=code, now=now, site_id=site_id)
    site["organization"] = organization
    try:
        repository.put(site)
    except (RepositoryError, ValueError) as exc:
        return error_response(str(exc), code="save_failed")

    try:
        (mailer_send or send_email)(
            to=email,
            subject="Your Junior Bay verification code",
            text=f"Your verification code is {code}. It expires in 5 minutes.",
            html=f"<p>Your verification code is <strong>{code}</strong>.</p><p>It expires in 5 minutes.</p>",
            signature=False,  # platform -> tenant: they already have the store the sign-off advertises
        )
    except Exception:  # noqa: BLE001 - tell the tenant; a code they never receive is a dead end
        return error_response("We could not send the code. Please check the address and try again.",
                              status_code=502, code="send_failed")
    # `catch_all` is reported, never blocking -- the code is what proves the mailbox exists.
    return json_response({"status": "sent", "catch_all": bool(verdict.get("catch_all"))})


def confirm_site_email(event, repository, site_id, *, now_fn=lambda: int(time.time())):
    """Confirm the code, and only then does the address become this Site's Reply-To.

    Written HERE and nowhere else. The write boundary in `create_site` discards whatever a client sends
    for `email_verified`, so this is the single producer of a verified state -- the same arrangement
    `check_social_links` has for sameAs.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    site = repository.get(tenant_id, site_id)
    if not site:
        return error_response("Site not found.", status_code=404, code="not_found")

    organization = dict(site.get("organization") or {})
    pending = organization.get("email_verification")
    now = int(now_fn())
    ok, reason = check_code(pending, str((parse_json_body(event) or {}).get("code") or ""),
                            tenant_id=tenant_id, now=now, site_id=site_id)
    if not ok:
        # Count the attempt BEFORE returning, or the cap is advisory.
        if isinstance(pending, dict):
            pending["attempts"] = int(pending.get("attempts") or 0) + 1
            organization["email_verification"] = pending
            site["organization"] = organization
            try:
                repository.put(site)
            except (RepositoryError, ValueError):
                pass
        return error_response(reason, code="invalid_code")

    organization["email"] = pending["pending_email"]
    organization["email_verified"] = True
    organization["email_verified_at"] = now
    organization.pop("email_verification", None)
    site["organization"] = organization
    try:
        repository.put(site)
    except (RepositoryError, ValueError) as exc:
        return error_response(str(exc), code="save_failed")
    return json_response({"status": "verified", "email": organization["email"], "site": site})


def check_social_links(event, repository, site_id):
    """Re-check every checkable social profile on this Site and record what we found.

    Deliberately checks ALL of them in one request rather than one per row. Each fetch is a second or
    two and the cap is 6, so the worst case sits well inside API Gateway's 29s -- and a per-row endpoint
    would invite a tenant to sit and click, turning a slow social host into a queue of retries.

    Verification is only ever written HERE. The write boundary in create_site discards whatever a client
    sends, so this is the single producer of a `verified` state.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    site = repository.get(tenant_id, site_id)
    if not site:
        return error_response("Site not found.", status_code=404, code="not_found")
    organization = site.get("organization") or {}
    entries = organization.get("same_as") or []
    if not entries:
        return json_response({"site": site, "checked": 0})
    backlink_host = site_backlink_host(site)
    if not backlink_host:
        return error_response(
            "This Site has no address yet, so there is nothing for a profile to link back to.",
            code="no_backlink_host")
    now = int(time.time())
    checked = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        entry["verification"] = verify_entry(entry, backlink_host, now)
        if entry["verification"].get("method"):
            checked += 1
    organization["same_as"] = entries
    site["organization"] = organization
    site["updated_at"] = now
    saved = repository.put(site)
    return json_response({"site": saved, "checked": checked, "backlink_host": backlink_host})


LIVE_ONLY_MESSAGE = "Custom domains are available on your live Site only. Switch to Live to connect a domain."


def _reject_non_live_site(site):
    """Custom domains are a LIVE-only feature, and the axis that matters is the SITE's Stripe mode.

    The reason is reputational, not technical: a test Site serving a real domain would present sandbox
    pages as a real business, and search engines have no way to tell the difference. That is a
    reputation the tenant cannot get back.

    The router used to refuse this on non-prod DEPLOYMENTS as well, which was a different axis and the
    weaker of the two: on the prod deployment a test-mode Site passed that check, and neither connect nor
    check looked again -- so the only thing standing between a test Site and a real domain was the
    dashboard choosing not to render the form. Client-side gates are not access control. That deployment
    gate is gone (2026-10-23); this one is the whole guard.
    """
    if str(site.get("stripe_mode") or "").lower() != "live":
        return error_response(LIVE_ONLY_MESSAGE, status_code=403, code="custom_domains_live_only")
    return None


def connect_domain(event, repository, site_id):
    try:
        body = parse_json_body(event)
    except ValueError as exc:
        return error_response(str(exc), code="invalid_domain")
    tenant_id = tenant_id_from_event(event, body)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    site = repository.get(tenant_id, site_id)
    if not site:
        return error_response("Site not found.", status_code=404, code="not_found")
    gate = _reject_non_live_site(site)
    if gate is not None:
        return gate
    zone_id, api_token, target_host = _cloudflare_config()
    if not zone_id or not api_token:
        return error_response("Custom domains are not configured.", status_code=500, code="cloudflare_not_configured")
    domain = normalize_domain(body.get("domain"))
    try:
        assert_valid_domain(domain)
    except CustomDomainError as exc:
        return error_response(exc.message, status_code=exc.status_code, code="invalid_domain")
    # A DOMAIN THAT DOES NOT EXIST. `assert_valid_domain` checks the SHAPE of the name, not whether
    # anyone has registered it, so skincare.shop -- NXDOMAIN at the .shop registry -- passed it and would
    # have had a Cloudflare custom hostname created for it: pending forever, verifiable by nobody, and
    # ours to clean up. Same orphan the managed-DNS gate refuses to create a zone for.
    #
    # Only a DEFINITE answer refuses. `observe_name_servers` returns `(values, answered)`, and an empty
    # list with `answered` False means our lookup fell over, not that the domain is absent -- blocking
    # there would charge our own flaky DNS to the tenant.
    name_servers, answered = observe_name_servers(registrable_root(domain))
    if answered and not name_servers:
        return error_response(
            "We cannot find this domain. It has no nameservers at all, which usually means the name is "
            "misspelled or not registered yet.", code="domain_not_found")
    homepage_id = _ensure_homepage(site, body.get("homepage_page_id"))
    if not homepage_id:
        return error_response("Choose which page your domain should show as its homepage.", code="homepage_required")
    try:
        cloudflare_hostname = create_custom_hostname(domain, zone_id=zone_id, api_token=api_token)
    except CustomDomainError as exc:
        # A prior partial attempt (or a retry) may have already created the Cloudflare hostname — reuse it so
        # connect is idempotent instead of dead-ending on 'duplicate custom hostname'.
        cloudflare_hostname = find_custom_hostname(domain, zone_id=zone_id, api_token=api_token)
        if not cloudflare_hostname:
            return error_response(exc.message, status_code=exc.status_code, code="custom_domain_error")
    dcv_uuid = get_dcv_delegation_uuid(zone_id=zone_id, api_token=api_token)
    apex_ipv4, apex_ipv6 = _apex_proxy_ips()
    dns_records = custom_hostname_dns_records(cloudflare_hostname, hostname=domain, dns_target=target_host, dcv_delegation_uuid=dcv_uuid, apex_ipv4=apex_ipv4, apex_ipv6=apex_ipv6)
    status, ssl_status = derive_status(cloudflare_hostname=cloudflare_hostname)
    now = int(time.time())
    hosting = site.get("hosting") or {}
    hosting["custom_domain"] = domain
    hosting.setdefault("type", "platform")  # stays platform until verified — see check_domain
    hosting["verification"] = {"verified": False, "method": "cloudflare_saas"}
    site["hosting"] = hosting
    provisioning = {
        "custom_hostname_id": str(cloudflare_hostname.get("id") or ""),
        "dns_records": dns_records,
        "dns_target": target_host,
        "status": status,
        "ssl_status": ssl_status,
        "homepage_page_id": homepage_id,
        "updated_at": now,
    }
    # An apex domain also gets a www.<apex> hostname that 301s to the apex (the canonical). Best-effort; the
    # apex serves regardless. Its DNS record is shown alongside the apex's.
    if is_apex_domain(domain):
        www_id, www_records, www_status = _setup_www_redirect(
            domain, zone_id=zone_id, api_token=api_token, target_host=target_host, dcv_uuid=dcv_uuid,
            site_id=site_id, tenant_id=tenant_id,
        )
        if www_id:
            provisioning["www_custom_hostname_id"] = www_id
            provisioning["www_dns_records"] = www_records
            provisioning["www_status"] = www_status
            dns_records = dns_records + www_records
            provisioning["dns_records"] = dns_records
    site["domain_provisioning"] = provisioning
    site["updated_at"] = now
    try:
        validate_site(site)
        saved = repository.put(site)
    except (DocumentValidationError, RepositoryError) as exc:
        return error_response(str(exc), code="invalid_domain")
    _put_site_index_records(saved)
    return json_response(
        {"site": saved, "dns_target": target_host, "dns_records": dns_records, "status": status},
        status_code=201,
    )


def _republish_page(tenant_id, page_id, pages_repo=None, mode="test", now=None):
    """Re-render ONE page by re-putting its document, which fires the publish stream.

    Attaching a page to a Site writes the SITE, never the page -- so the Pages stream does not fire and the
    artifact keeps whatever identity it was published with. For most page types that is a degraded page (no
    store name, no Organization graph). For a link-in-bio page it is an EMPTY page: `social_links` renders the
    Site's profiles, so an artifact published seconds before the attach has no links on it, and nothing ever
    re-renders it. Measured on a real page 2026-09-11 -- artifact at 21:12:50, attach at 21:13:14.

    Detach is the mirror: the page must stop claiming an identity it no longer has.

    Best-effort, like every other re-publish here: attaching must not fail because a re-render did not happen.
    """
    try:
        pages_repo = pages_repo or pages_repository(mode=mode)
        page = pages_repo.get(tenant_id, page_id)
        if page:
            page["updated_at"] = int(now if now is not None else time.time())
            pages_repo.put(page)  # a MODIFY fires page_publish, which re-runs publish_page_document
    except Exception:  # noqa: BLE001
        pass


def _republish_site_pages(tenant_id, site, pages_repo=None, mode="test"):
    """Re-publish every page attached to the Site by re-putting its page doc, firing the publish stream. Called
    when a custom domain FIRST verifies: the reserved /sale //flash-sale + post-purchase funnel slugs, and each
    page's canonical/robots/index-eligibility, are computed at publish time gated on the domain being verified
    (`on_custom_domain`), so without this a page published BEFORE verification never picks them up until the
    tenant manually re-saves (plans/SALES_FUNNELS.md P2b). Best-effort — a verify must never fail on this."""
    try:
        pages_repo = pages_repo or pages_repository(mode=mode)
        seen = set()
        now = int(time.time())
        for entry in (site.get("pages") or {}).values():
            page_id = str(entry.get("page_id") or "") if isinstance(entry, dict) else ""
            if not page_id or page_id in seen:
                continue
            seen.add(page_id)
            _republish_page(tenant_id, page_id, pages_repo, mode=mode, now=now)
    except Exception:  # noqa: BLE001 - re-publish is a best-effort side effect of verification
        pass


def check_domain(event, repository, site_id, pages_repo=None, mode="test"):
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    site = repository.get(tenant_id, site_id)
    if not site:
        return error_response("Site not found.", status_code=404, code="not_found")
    gate = _reject_non_live_site(site)
    if gate is not None:
        return gate
    was_verified = bool(((site.get("hosting") or {}).get("verification") or {}).get("verified"))
    provisioning = site.get("domain_provisioning") or {}
    hostname_id = str(provisioning.get("custom_hostname_id") or "")
    domain = str((site.get("hosting") or {}).get("custom_domain") or "")
    if not hostname_id or not domain:
        return error_response("No custom domain is connected to this Site.", code="no_domain")
    zone_id, api_token, target_host = _cloudflare_config()
    try:
        cloudflare_hostname = get_custom_hostname(hostname_id, zone_id=zone_id, api_token=api_token)
    except CustomDomainError as exc:
        return error_response(exc.message, status_code=exc.status_code, code="custom_domain_error")
    dcv_uuid = get_dcv_delegation_uuid(zone_id=zone_id, api_token=api_token)
    apex_ipv4, apex_ipv6 = _apex_proxy_ips()
    dns_records = custom_hostname_dns_records(cloudflare_hostname, hostname=domain, dns_target=provisioning.get("dns_target") or target_host, dcv_delegation_uuid=dcv_uuid, apex_ipv4=apex_ipv4, apex_ipv6=apex_ipv6)
    status, ssl_status = derive_status(cloudflare_hostname=cloudflare_hostname)
    # Routing is confirmed but the cert is still pending: actively re-run DCV so a "Verify" click issues the
    # certificate now instead of waiting for Cloudflare's next poll. Only safe with delegation (dcv_uuid set),
    # where Cloudflare owns the challenge record.
    if status == "pending_ssl" and dcv_uuid:
        try:
            refreshed = retrigger_ssl_validation(hostname_id, zone_id=zone_id, api_token=api_token)
            if refreshed:
                # Rebind, not just the derived pair: the hint below reads verification_errors off this
                # object, and a stale copy would explain a state we no longer have.
                cloudflare_hostname = refreshed
                status, ssl_status = derive_status(cloudflare_hostname=refreshed)
        except CustomDomainError:
            pass
    now = int(time.time())
    verified = status == "active"
    # Refresh the paired www→apex redirect hostname (apex domains only) and show its DNS record alongside.
    if is_apex_domain(domain):
        www_records = _refresh_www_status(provisioning, domain, zone_id=zone_id, api_token=api_token, dcv_uuid=dcv_uuid, site_id=site_id, tenant_id=tenant_id)
        if www_records:
            dns_records = dns_records + www_records
    provisioning.update({"status": status, "ssl_status": ssl_status, "dns_records": dns_records, "updated_at": now})
    site["domain_provisioning"] = provisioning
    hosting = site.get("hosting") or {}
    hosting["type"] = "custom" if verified else "platform"
    hosting["verification"] = {"verified": verified, "method": "cloudflare_saas", **({"verified_at": now} if verified else {})}
    site["hosting"] = hosting
    if verified:
        # A verified Site needs an IndexNow key (hosted at /{key}.txt, submitted on publish). Generate once.
        seo = dict(site.get("seo") or {})
        if not seo.get("indexnow_key"):
            seo["indexnow_key"] = generate_indexnow_key()
            site["seo"] = seo
    _recompute_eligibility(site, tenant_id, now)
    site["updated_at"] = now
    try:
        validate_site(site)
        saved = repository.put(site)
    except (DocumentValidationError, RepositoryError) as exc:
        return error_response(str(exc), code="invalid_domain")
    _put_site_index_records(saved)
    # First verification: re-publish the Site's pages so publish-time, verified-domain-gated work (reserved
    # /sale //flash-sale + funnel slugs, per-page canonical/robots/index-eligibility) attaches for pages that
    # were published before the domain verified. The index above still reflects pre-verify pages.routes; the
    # re-publish updates pages.routes and re-syncs the index right after.
    if verified and not was_verified:
        _republish_site_pages(tenant_id, saved, pages_repo, mode=mode)
    # When not yet verified, tell the tenant exactly why: a record that isn't resolving (wrong name/value) vs.
    # records that look right but the certificate is still issuing.
    diagnostics, hint = [], ""
    if not verified:
        diagnostics = diagnose_dns_records(dns_records)
        missing = [d for d in diagnostics if not d.get("resolved")]
        if missing:
            parts = [f"{d['name']} ({d['note']})" if d.get("note") else d["name"] for d in missing]
            hint = "These records aren't resolving yet — check the name, type, and value exactly as shown: " + "; ".join(parts) + "."
        else:
            # Every record resolves and we are still not verified, so DO NOT guess at "the certificate is
            # issuing" -- that sentence sent a tenant away to wait for something that had already finished
            # (coderbay.net, 2026-10-23: ssl.status active, hostname pending, cause unreported). Cloudflare
            # says why in `verification_errors`; quote it rather than inventing a kinder story.
            errors = [str(err) for err in (cloudflare_hostname.get("verification_errors") or []) if err]
            if errors and is_apex_domain(domain):
                # Cloudflare will not activate an apex that is merely POINTED at it; the apex has to
                # resolve THROUGH the SaaS target, which means the provider's CNAME flattening / ALIAS /
                # ANAME. Route 53 has none, so for that tenant the honest answer is a different provider
                # or the www hostname -- not "wait a bit longer".
                hint = ("The certificate has issued, but Cloudflare won't activate the root domain: it "
                        "needs the apex to resolve through our target, which takes a DNS provider with "
                        "CNAME flattening, ALIAS or ANAME. Route 53 has none of those — use your www "
                        "subdomain, or move DNS to a provider that does. Cloudflare reports: "
                        + "; ".join(errors))
            elif errors:
                hint = "Your records resolve, but Cloudflare reports: " + "; ".join(errors)
            elif ssl_status and ssl_status != "active":
                hint = "Your DNS records look correct. Cloudflare is issuing the certificate — this can take a few minutes. Re-check shortly."
            else:
                hint = "Your DNS records look correct. Cloudflare hasn't finished activating the domain yet — re-check shortly."
    return json_response({"site": saved, "status": status, "dns_records": dns_records, "diagnostics": diagnostics, "hint": hint})


def disconnect_domain(event, repository, site_id, pages_repo=None, mode="test"):
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    site = repository.get(tenant_id, site_id)
    if not site:
        return error_response("Site not found.", status_code=404, code="not_found")
    provisioning = site.get("domain_provisioning") or {}
    hostname_id = str(provisioning.get("custom_hostname_id") or "")
    domain = str((site.get("hosting") or {}).get("custom_domain") or "")
    zone_id, api_token, _ = _cloudflare_config()
    if hostname_id and zone_id and api_token:
        try:
            delete_custom_hostname(hostname_id, zone_id=zone_id, api_token=api_token)
        except CustomDomainError:
            pass  # best-effort teardown; the Cloudflare hostname may already be gone
    _teardown_www_redirect(provisioning, domain, zone_id=zone_id, api_token=api_token, tenant_id=tenant_id)
    now = int(time.time())
    hosting = site.get("hosting") or {}
    hosting["custom_domain"] = None
    hosting["type"] = "platform"
    hosting.pop("verification", None)
    site["hosting"] = hosting
    site.pop("domain_provisioning", None)
    _recompute_eligibility(site, tenant_id, now)
    site["updated_at"] = now
    try:
        validate_site(site)
        saved = repository.put(site)
    except (DocumentValidationError, RepositoryError) as exc:
        return error_response(str(exc), code="invalid_domain")
    if domain:
        try:
            custom_domains_index_repository().delete(tenant_id, domain)
        except RepositoryError:
            pass
    # The mirror of the FIRST-VERIFY re-publish, and it was missing. `on_custom_domain` is baked into each
    # published artifact -- canonical, robots, and (since 2026-09-09) whether an external link_cards
    # destination is a real anchor or an inert tile. A page published while the domain was live therefore
    # keeps CLICKABLE arbitrary links in its artifact, and that artifact goes on serving from the shared
    # platform host after the domain is gone. That is precisely the reputation-isolation hole §7 exists to
    # close, reopened by stale state rather than by a bad rule.
    _republish_site_pages(tenant_id, saved, pages_repo, mode=mode)
    return json_response({"site": saved, "disconnected": True})


def _assert_pages_unassigned(repository, document):
    """A page_id belongs to at most one Site (Site.schema.json). Reject a create/update that claims a page
    already routed by another of the tenant's Sites."""
    tenant_id = str(document.get("tenant_id") or "")
    site_id = str(document.get("site_id") or "")
    mine = {str(entry.get("page_id") or "") for entry in (document.get("pages") or {}).values() if entry.get("page_id")}
    if not mine or not tenant_id:
        return
    for other in repository.list_for_tenant(tenant_id):
        if other.get("site_id") == site_id:
            continue
        theirs = {str(entry.get("page_id") or "") for entry in (other.get("pages") or {}).values()}
        clash = mine & theirs
        if clash:
            raise DocumentValidationError(
                f"Page '{sorted(clash)[0]}' already belongs to Site '{other.get('site_id')}'. A page can belong to only one Site."
            )
