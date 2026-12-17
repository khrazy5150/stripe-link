

def _products_ship_physical(products_by_id) -> bool:
    """Does anything the renderer loaded actually require shipping?

    The same derivation `render_page` performs for the composer. Duplicated rather than imported
    because publishing holds the products and the renderer holds the composer, and a shared helper
    between them would be a third place to keep the question in sync.
    """
    return any(shipping_scope.requires_shipping(product) for product in (products_by_id or {}).values())


def _products_deliver_file(products_by_id) -> bool:
    """Does anything on this offer hand the buyer a FILE?

    The digital counterpart of the question above, and asked for the same reason: the thank-you page is one
    artifact and the element has to be in it before any buyer arrives. Only the ORDER knows whether a
    particular purchase includes the file, so the element still removes itself when asked -- this decides
    whether it is worth putting there at all, and keeps a download placeholder off the thank-you page of an
    offer that has no file to give.
    """
    return any(isinstance(product.get("digital_asset"), dict)
               and (product.get("digital_asset") or {}).get("bucket_key")
               for product in (products_by_id or {}).values())

import copy
import json
from datetime import datetime, timezone
import base64
import logging
import os
import time

from ..domain.event_pages import baked_until

logger = logging.getLogger(__name__)

# Cache-Control for a PUBLISHED page artifact. The browser must revalidate every load (max-age=0) so a re-publish
# is visible without a hard refresh — the old `max-age=300` let the browser serve a 5-minute-stale copy. The CDN
# still caches it (s-maxage=300) for speed, and a publish invalidates the CDN, so the browser's revalidation
# (a cheap ETag 304 when unchanged) fetches the new artifact the moment it's live.
PUBLISHED_PAGE_CACHE_CONTROL = "public, max-age=0, s-maxage=300, must-revalidate"
from typing import Any

from stripe_link.domain.documents import (
    DocumentValidationError,
    validate_offer_document,
    validate_page_document,
    validate_product_document,
    validate_route,
    validate_site,
)
from stripe_link.runtime.artifacts import artifact_paths, cloudfront_path, public_url
from stripe_link.runtime.artifacts import ROUTE_MODES, route_mode  # noqa: F401 - re-exported
from stripe_link.domain.bnpl import messaging_method_types
from stripe_link.domain.composition import (composition_forbids_indexing, composition_key,
                                            expand_title_tokens, has_title_tokens)
from stripe_link.domain.reviews import in_mode as reviews_in_mode
from stripe_link.domain.sites import find_site_for_page
from stripe_link.domain.social_links import section_own_links
from stripe_link.domain.tips import stamp_tip_jar
from stripe_link.domain.connect_sync import site_domain_verified, site_seo_enabled
from stripe_link.domain.custom_domains import (
    creator_hosting_domain, creator_page_url, creator_serving_enabled, site_index_records)
from stripe_link.domain.funnels import funnel_slug_entries, post_purchase_plan
from stripe_link.domain.opportunities import (STAGE_CHECKOUT, STAGE_LANDING, STAGE_POST_PURCHASE,
                                              STAGE_POST_REGISTRATION, stage_opportunities)
from stripe_link.domain.shipping import config_for_site, shipping_is_quotable
from stripe_link.domain import buyer_guarantees as buyer_guarantees_module
from stripe_link.domain import refund_policy as refund_policy_module
from stripe_link.domain import order_bumps
from stripe_link.domain import shipping_scope
from stripe_link.runtime.upsell_pages import (
    EXTRAS_SUFFIX,
    synthesize_downsell_carousel_page,
    synthesize_extras_page,
    synthesize_thank_you_page,
    synthesize_upsell_carousel_page,
    synthesize_upsell_page,
    upsell_scaffold,
)
from stripe_link.runtime.html import (
    INDEXABLE_ROBOTS,
    NOINDEX_FOLLOW_ROBOTS,
    NOINDEX_ROBOTS,
    RenderError,
    THIN_CONTENT_MIN_WORDS,
    first_offer_product,
    indexable_word_count,
    page_robots_directive,
    render_page,
    FONT_EMBED,
)


class PublishError(RuntimeError):
    """A page could not be published.

    Raised for PERMANENT data conditions: the offer/product/service the page points at is gone, or a
    tenant_id does not match. Retrying never turns one of these into a success, so the stream handler drops
    the record rather than reporting a batch item failure (see handlers/page_publish.py).
    """


class PublishConfigError(PublishError):
    """The environment is wrong, not the data -- a bucket name is unset.

    Separated from PublishError because this one IS worth retrying: a fix-forward deploy repairs it, and the
    buffered stream records then render instead of being dropped on the floor.
    """


def page_slug(page: dict[str, Any]) -> str:
    slug = ((page.get("route") or {}).get("slug") or page.get("page_id") or "").strip("/")
    if not slug:
        raise PublishError("Page route.slug or page_id is required for publishing.")
    return slug


def _page_mode(page: dict[str, Any]) -> str:
    """The Stripe mode a page's artifacts partition under (plans/STRIPE_MODE_DECOUPLING.md P5)."""
    return "live" if str(page.get("stripe_mode") or "").strip().lower() == "live" else "test"


def identity_page_id(tenant_id: str, page_id: str, experiments_repository: Any | None) -> str:
    """The page whose PUBLIC IDENTITY this artifact should carry — normally itself.

    A non-control variant of a running experiment is not "a page": it is an alternative rendering of the
    page under test, which the edge serves behind THAT page's URL (plans/AB_TESTING.md A2). So its artifact
    must claim the tested page's identity — canonical, robots and home_url all derive from the slug this
    returns.

    Both alternatives are wrong, in opposite directions. Carrying its OWN identity while attached bakes a
    canonical pointing at its own slug; served at the control's URL that asks Google to move the tested
    page's ranking signals onto the variant's. Carrying its own identity while UNATTACHED makes
    `on_custom_domain` false and bakes noindex; served at the control's URL that de-indexes the very page
    the test exists to improve.

    Best-effort: an experiment that cannot be read leaves the page with its own identity, which is what it
    had before this existed. Publishing must never fail over an A/B lookup.
    """
    if experiments_repository is None or not tenant_id or not page_id:
        return page_id
    try:
        from stripe_link.domain.experiments import variant_of_running_experiment

        experiment = variant_of_running_experiment(page_id, experiments_repository.list_for_tenant(tenant_id))
        if not experiment:
            return page_id
        return str(experiment.get("control_page_id") or "") or page_id
    except Exception as exc:  # noqa: BLE001 - publishing matters more than experiment-aware SEO
        # Logged, not swallowed. This fallback is indistinguishable from "not a variant", so a broken
        # lookup silently produces an artifact with the WRONG canonical -- and on a live custom domain,
        # noindex on the page being tested. A missing grant or a bad read must be visible.
        print(f"experiment identity lookup failed for {page_id}: {type(exc).__name__}: {exc}")
        return page_id


def site_page_type(site: dict[str, Any] | None, page_id: str) -> str:
    """The page_type the Site records for this page (drives robots/sitemap eligibility). Defaults to 'landing'
    when the page has no Site entry (legacy pages)."""
    for entry in ((site or {}).get("pages") or {}).values():
        if isinstance(entry, dict) and entry.get("page_id") == page_id:
            return str(entry.get("page_type") or "landing")
    return "landing"


def site_homepage_page_id(site: dict[str, Any] | None) -> str:
    """The page served at the Site root ("/") — the one a verified custom domain shows (homepage-only serving,
    plans/SITE_OBJECT.md §2.6 first slice). "" when the Site has no root page yet."""
    root = ((site or {}).get("pages") or {}).get("/")
    return str(root.get("page_id") or "") if isinstance(root, dict) else ""


def page_has_own_social_links(page: dict[str, Any]) -> bool:
    """Whether the page carries its own profile links, rather than inheriting the Site's."""
    return any(
        section_own_links(section)
        for section in (page.get("sections") or [])
        if isinstance(section, dict) and section.get("type") == "social_links"
    )


def site_page_slug(site: dict[str, Any] | None, page_id: str) -> str:
    """The Site route slug this page serves AT — its own address. "/" for the homepage, "" when the page
    is not attached to the Site (so it is not served on the custom domain).

    **Reserved funnel slugs are not a page's address.** `/upsell` and `/thank-you` carry the base sales
    page's id because that is what their synthetic artifact derives from, not because the page lives
    there — the Workout Bundle lives at `/dietary-supplement-bundle` and `/thank-you` is a step in its
    funnel. This returned whichever route matched FIRST, so once a page owned funnel slugs as well as its
    own, the Landing Pages card advertised the page's public URL as `…/thank-you` (author, 2026-10-02).

    It also made the root unrecognisable to `attach_funnel_slugs`, which asks whether this slug is "/":
    a homepage that owned `/thank-you` could answer "/thank-you" and stop being treated as the root.
    """
    for slug, entry in ((site or {}).get("pages") or {}).items():
        if not isinstance(entry, dict) or entry.get("page_id") != page_id:
            continue
        if entry.get("funnel_role"):
            continue  # a derived funnel route, not this page's own address
        return str(slug)
    return ""


def platform_serving_enabled() -> bool:
    """Whether Sites are served on their free platform host ({label}.<hosting-domain>). Gated
    (plans/PLATFORM_HOSTNAME_SERVING.md Slice 2) so a platform-only Site doesn't render storefront chrome +
    relative internal links that dead-end before the *.jbay.uk/*.jbay.be edge Worker is wired. Default off;
    flip PLATFORM_SERVING_ENABLED on per environment once the edge route is live (the ops slice)."""
    return str(os.environ.get("PLATFORM_SERVING_ENABLED") or "").strip().lower() in ("1", "true", "yes", "on")


def site_is_served(site: dict[str, Any] | None) -> bool:
    """Whether the Site is reachable at a clean host — a verified custom domain, or (once wired) the free
    platform host — so funnel/context slugs are worth attaching and the resolver route table should carry them
    (plans/PLATFORM_HOSTNAME_SERVING.md Slice 3). Page-independent (cf. site_serving_origin, which needs a slug)."""
    if site_domain_verified(site):
        return True
    platform_hostname = str(((site or {}).get("hosting") or {}).get("platform_hostname") or "").strip()
    return bool(platform_hostname and platform_serving_enabled())


def site_serving_origin(site: dict[str, Any] | None, page_site_slug: str) -> str:
    """The absolute origin the page is served from — the anchor for its canonical/og:url, storefront chrome, and
    breadcrumb root. A verified custom domain (indexed, branded) when the page is routed there; else the free
    platform host (navigable, always noindex) once platform serving is wired. "" when neither applies — the page
    keeps its interim artifact identity and renders no chrome (plans/PLATFORM_HOSTNAME_SERVING.md Slice 2)."""
    hosting = (site or {}).get("hosting") or {}
    custom_domain = str(hosting.get("custom_domain") or "").strip()
    if site_domain_verified(site) and custom_domain and page_site_slug:
        return f"https://{custom_domain}"
    platform_hostname = str(hosting.get("platform_hostname") or "").strip()
    if platform_hostname and page_site_slug and platform_serving_enabled():
        return f"https://{platform_hostname}"
    return ""


def attach_funnel_pages(site: dict[str, Any], page: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Attach the pages a Page's inline funnel references (upsell/downsell/thank-you) to the Site at derived
    slugs so the whole funnel routes on the custom domain (plans/SITE_OBJECT.md §2.6). Idempotent and
    non-destructive: a page already attached at any slug is left in place, and a slug already taken by a
    different page is suffixed. Returns (site, changed)."""
    entries = funnel_slug_entries(page.get("post_checkout") or {})
    if not entries:
        return site, False
    pages = dict(site.get("pages") or {})
    attached_ids = {e.get("page_id") for e in pages.values() if isinstance(e, dict)}
    changed = False
    for entry in entries:
        page_id = entry["page_id"]
        if page_id in attached_ids:
            continue  # already routes somewhere — never move a page the tenant may have placed deliberately
        slug, suffix = entry["slug"], 2
        while slug in pages:
            slug, suffix = f"{entry['slug']}-{suffix}", suffix + 1
        pages[slug] = {"page_id": page_id, "page_type": entry["page_type"], "enabled": True}
        attached_ids.add(page_id)
        changed = True
    if not changed:
        return site, False
    return {**site, "pages": pages}, True


_CONTEXT_VIEW_SLUGS = (("sale", "/sale"), ("flash_sale", "/flash-sale"))


def context_view_contexts(page: dict[str, Any]) -> list[str]:
    """The enabled Sale/Flash-Sale contexts for a page — the context artifacts to publish (P1c)."""
    contexts = []
    if (page.get("sale") or {}).get("enabled"):
        contexts.append("sale")
    if (page.get("flash_sale") or {}).get("enabled"):
        contexts.append("flash_sale")
    return contexts


def attach_context_view_slugs(site: dict[str, Any], page: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Add/remove the reserved `/sale` `/flash-sale` route entries for the Site's ROOT sales page based on its
    toggles (plans/SALES_FUNNELS.md P1c). Each entry points at the same page_id + a `price_context`, so the
    resolver serves the sibling context artifact. Only the page at the Site's "/" gets them. Returns
    (site, changed)."""
    page_id = str(page.get("page_id") or "")
    if str(site_page_slug(site, page_id)) != "/":
        return site, False
    pages = dict(site.get("pages") or {})
    enabled = set(context_view_contexts(page))
    changed = False
    for ctx, slug in _CONTEXT_VIEW_SLUGS:
        entry = {"page_id": page_id, "page_type": "landing", "price_context": ctx, "enabled": True}
        if ctx in enabled:
            if pages.get(slug) != entry:
                pages[slug] = entry
                changed = True
        elif isinstance(pages.get(slug), dict) and pages[slug].get("price_context") == ctx:
            del pages[slug]  # toggled off — retire its route
            changed = True
    return ({**site, "pages": pages}, True) if changed else (site, False)


def attach_funnel_slugs(
    site: dict[str, Any], page: dict[str, Any], offer: dict[str, Any], products_by_id: dict[str, dict[str, Any]]
) -> tuple[dict[str, Any], bool]:
    """Add/remove the reserved funnel slugs (`/upsell`, `/downsell`, `/thank-you`, and `/extras` before checkout) for the Site's
    ROOT sales page so the funnel stays on the custom domain instead of bouncing to the platform host
    (plans/SALES_FUNNELS.md P2b). Each entry points at the base page_id + a `funnel_role` + the offer's
    sequence/carousel `strategy`; the resolver derives the synthetic funnel artifact (`{page_id}__upsell_N`,
    `__upsell_carousel`, `__downsell_carousel`, `__thank_you`) from those + the request's funnel_step.

    ANY page with a post-purchase funnel owns them, and only when the offer actually has one (resolvable
    upsells). `/downsell` gets its own slug ONLY in carousel mode — in sequence mode the downsell is an
    in-place swap on the upsell page, not a separate artifact. Returns (site, changed).

    **It used to be only the page at the Site's "/".** That confined post-purchase funnels to one landing
    page per Site, and left a Site with no homepage unable to run one at all — which is most of them, since
    a landing page needs no homepage (author, 2026-10-02). The reserved slug is still one per Site, so the
    `page_id` stored on it is just the DEFAULT for a bare `/upsell`; `post_checkout` sends `funnel_page` on
    every real funnel redirect and `custom_domains_resolve` now honours it, so whichever page the buyer
    actually bought from is the funnel they get. The root page keeps the default when there is one, so a
    Site that worked before behaves identically."""
    page_id = str(page.get("page_id") or "")
    if not page_id:
        return site, False
    plan = post_purchase_plan(offer, products_by_id)
    upsells = plan.get("upsells") or []
    strategy = str(plan.get("strategy") or "sequence")
    desired: dict[str, dict[str, Any]] = {}
    if upsells:  # a funnel exists only when there are upsells (thank-you is synthesized off them too)
        desired["/upsell"] = {"page_id": page_id, "page_type": "funnel_step", "funnel_role": "upsell", "strategy": strategy, "enabled": True}
        if strategy == "carousel" and any(entry.get("downsell") for entry in upsells):
            desired["/downsell"] = {"page_id": page_id, "page_type": "funnel_step", "funnel_role": "downsell", "strategy": strategy, "enabled": True}
        desired["/thank-you"] = {"page_id": page_id, "page_type": "thank_you", "funnel_role": "thank_you", "strategy": strategy, "enabled": True}
    # The Extras step before checkout (plans/ORDER_BUMP_PLATFORM_FEE.md B1.15): its own reserved slug, present
    # exactly when publish writes the `{page_id}__extras` artifact, whether or not there is an upsell funnel.
    if order_bumps.extras_offered(offer, products_by_id):
        desired["/extras"] = {"page_id": page_id, "page_type": "funnel_step", "funnel_role": "extras", "strategy": strategy, "enabled": True}
    pages = dict(site.get("pages") or {})
    # The ROOT page keeps the default when there is one, so a Site that worked before is unchanged. Any
    # other page only claims a slug nobody ELSE holds -- it must not steal the default from the root, nor
    # overwrite a tenant's own same-named page.
    #
    # "Nobody else" is doing real work here. The first version of this filter skipped every slug that was
    # already occupied, INCLUDING the ones this very page owned -- so a second publish of the same page
    # dropped them from `desired`, the retire loop below saw them as unwanted, and deleted the page's own
    # funnel routes. Republishing a page silently destroyed its funnel (author, 2026-10-02).
    is_root = str(site_page_slug(site, page_id)) == "/"
    if not is_root:
        def _held_by_another(slug):
            held = pages.get(slug)
            return isinstance(held, dict) and str(held.get("page_id") or "") != page_id

        desired = {slug: entry for slug, entry in desired.items() if not _held_by_another(slug)}
    # A slug the TENANT already uses for a page of their own (no `funnel_role`) is theirs, root page or not.
    # `/extras` became reserved on 2026-12-09, after tenants could have put a page there; reserving it stops
    # new ones, and this keeps an existing one from being overwritten by a publish.
    desired = {slug: entry for slug, entry in desired.items()
               if not (isinstance(pages.get(slug), dict) and not pages[slug].get("funnel_role"))}
    changed = False
    for slug, entry in desired.items():
        if pages.get(slug) != entry:
            pages[slug] = entry
            changed = True
    # Retire any of OUR funnel slugs (identified by funnel_role) no longer desired — e.g. upsells removed, or a
    # carousel→sequence change that drops /downsell. Never touch a tenant's own same-named page (no funnel_role).
    #
    # And never touch ANOTHER PAGE'S funnel slug. Only the page at "/" used to reach this code, so the entry
    # found here was always its own; now that any page with a funnel can claim one, a second page publishing
    # would otherwise delete the first page's `/upsell` on its way past — silently breaking a working funnel
    # every time an unrelated page was republished.
    for slug in ("/upsell", "/downsell", "/thank-you", "/extras"):
        existing = pages.get(slug)
        if not isinstance(existing, dict) or not existing.get("funnel_role"):
            continue
        if str(existing.get("page_id") or "") != page_id:
            continue
        if slug not in desired:
            del pages[slug]
            changed = True
    return ({**site, "pages": pages}, True) if changed else (site, False)


def load_page_collections(collections_repository: Any, tenant_id: str, page: dict[str, Any]) -> dict[str, Any]:
    """Load the Collections a page's catalog_grid sections reference (collection-embeds, plans/SITE_COLLECTIONS.md
    P1), keyed by collection_id. Best-effort: a missing collection just leaves that grid to its inline config."""
    if collections_repository is None:
        return {}
    ids = {
        str(s.get("collection_id") or "")
        for s in (page.get("sections") or [])
        if isinstance(s, dict) and s.get("type") == "catalog_grid" and s.get("collection_id")
    }
    ids.discard("")
    out: dict[str, Any] = {}
    for cid in ids:
        try:
            collection = collections_repository.get(tenant_id, cid)
        except Exception:  # noqa: BLE001 - a load failure just falls back to the grid's inline config
            collection = None
        if collection:
            out[cid] = collection
    return out


def _collection_grid_items(collection: dict[str, Any], entries: dict[str, Any],
                           slug_offer_by_page: dict[str, tuple[str, str]]) -> list[dict[str, str]]:
    """Resolve a Collection's members to grid items ({offer_id, Site slug}) against the Site route map — the same
    "only real, navigable, published Site pages" guarantee as the other grid modes. `all`/`category` pull from
    the map; `manual` keeps the tenant's ordered page references, dropping any not published on the Site."""
    rule = str(collection.get("rule") or "manual")
    # `page_id` rides along so a Roundup's per-entry copy can be bound to the page the tenant PICKED
    # rather than to the offer behind it (plans/ROUNDUP_PAGES.md open question 2). Two pages can serve the
    # same offer -- a seasonal variant, a second language -- and the pitch belongs to the page.
    if rule == "all":
        return [{"offer_id": str(e["offer_id"]), "slug": slug, "page_id": str(e.get("page_id") or "")}
                for slug, e in entries.items() if isinstance(e, dict) and e.get("offer_id")]
    if rule == "category":
        cat = str(collection.get("category") or "")
        return [{"offer_id": str(e["offer_id"]), "slug": slug, "page_id": str(e.get("page_id") or "")}
                for slug, e in entries.items()
                if isinstance(e, dict) and e.get("offer_id") and str(e.get("category") or "") == cat]
    items = []
    for page_id in collection.get("members") or []:
        hit = slug_offer_by_page.get(str(page_id))
        if hit:
            slug, offer_id = hit
            items.append({"offer_id": offer_id, "slug": slug, "page_id": str(page_id)})
    return items


def catalog_grid_to_collection(section: dict[str, Any], site: dict[str, Any] | None, tenant_id: str,
                               collection_id: str) -> dict[str, Any] | None:
    """Convert one inline catalog_grid section into a Collection document, rewriting the section into a
    collection-embed that references it (plans/SITE_COLLECTIONS.md P1d migration). Idempotent: a section that
    already carries a collection_id yields None (already migrated). The Collection's rule is derived from the
    inline config — scope='all' → 'all', a category → 'category', else the curated items → 'manual' with members
    resolved to page_ids via the Site route map (offer_id → page_id). Mutates the section: sets collection_id
    and drops the now-migrated inline scope/category/items. The caller persists the returned Collection FIRST,
    then the rewritten page, so the reference always resolves."""
    if not isinstance(section, dict) or section.get("type") != "catalog_grid" or section.get("collection_id"):
        return None
    heading = str(section.get("heading") or "").strip()
    collection: dict[str, Any] = {
        "document_type": "collection", "tenant_id": tenant_id,
        "site_id": str((site or {}).get("site_id") or ""),
        "collection_id": collection_id, "name": heading or "Products",
    }
    scope = str(section.get("scope") or "").strip()
    category = str(section.get("category") or "").strip()
    if scope == "all":
        collection["rule"] = "all"
    elif category:
        collection["rule"] = "category"
        collection["category"] = category
    else:
        collection["rule"] = "manual"
        page_by_offer = {
            str(e["offer_id"]): str(e["page_id"])
            for e in ((site or {}).get("pages") or {}).values()
            if isinstance(e, dict) and e.get("offer_id") and e.get("page_id")
        }
        collection["members"] = [
            page_by_offer[oid]
            for item in (section.get("items") or [])
            for oid in [str((item or {}).get("offer_id") or "")]
            if oid in page_by_offer
        ]
    if heading:
        collection["presentation"] = {"heading": heading}
    section["collection_id"] = collection_id
    for inline in ("scope", "category", "items"):
        section.pop(inline, None)
    return collection


def backfill_page_collections(pages_repository: Any, sites_repository: Any, collections_repository: Any,
                              tenant_id: str, *, id_factory, dry_run: bool = True) -> dict[str, Any]:
    """Migrate a tenant's inline catalog_grids to Collections (plans/SITE_COLLECTIONS.md P1d). For each page with
    a catalog_grid lacking a collection_id, mint a Collection from its inline config and rewrite the section.
    Persists each Collection FIRST, then the changed page, so the embed always resolves. Idempotent — a re-run
    skips already-migrated grids. `dry_run` reports the plan without writing. Returns a summary."""
    summary: dict[str, Any] = {"pages_scanned": 0, "pages_migrated": 0, "collections_created": 0, "collections": []}
    for stored in pages_repository.list_for_tenant(tenant_id):
        summary["pages_scanned"] += 1
        page_id = str(stored.get("page_id") or "")
        if not any(isinstance(s, dict) and s.get("type") == "catalog_grid" and not s.get("collection_id")
                   for s in (stored.get("sections") or [])):
            continue
        # Work on a copy so the repo's object is never mutated (esp. in dry_run); we only persist our own copy.
        page = copy.deepcopy(stored)
        grids = [s for s in (page.get("sections") or [])
                 if isinstance(s, dict) and s.get("type") == "catalog_grid" and not s.get("collection_id")]
        site = find_site_for_page(sites_repository, tenant_id, page_id)
        new_collections = []
        for section in grids:
            collection = catalog_grid_to_collection(section, site, tenant_id, id_factory())
            if collection:
                collection.setdefault("schema_version", "2026-07-31")
                new_collections.append(collection)
        if not new_collections:
            continue
        if not dry_run:
            for collection in new_collections:
                collections_repository.put(collection)
            pages_repository.put(page)
        summary["pages_migrated"] += 1
        summary["collections_created"] += len(new_collections)
        summary["collections"].extend(
            {"collection_id": c["collection_id"], "page_id": page_id, "rule": c["rule"],
             "members": len(c.get("members") or [])} for c in new_collections)
    return summary


def roundup_item_count(page: dict[str, Any], collections_by_id: dict[str, Any] | None) -> int | None:
    """How many items this page actually lists, or None when there is nothing countable on it.

    MANUAL COLLECTIONS ONLY (plans/ROUNDUP_PAGES.md open question 4, decided). A manual collection's
    membership changes only when the tenant edits it, and P2 re-renders every page embedding it on that
    write -- so a count taken here cannot drift. `all` and `category` collections change membership when
    a PAGE publishes, a direction nothing is wired to, so a number printed for them would go quietly
    wrong. A count that is right most of the time is worse than no count, because it gets trusted.

    Counted from the RESOLVED items, after `resolve_category_grids` has dropped members that are not
    published on the Site -- so the headline can never claim more than the page shows.
    """
    collections_by_id = collections_by_id or {}
    total = None
    for section in page.get("sections") or []:
        if not isinstance(section, dict) or section.get("type") != "catalog_grid":
            continue
        collection = collections_by_id.get(str(section.get("collection_id") or ""))
        if not collection or str(collection.get("rule") or "manual") != "manual":
            continue
        total = (total or 0) + len(section.get("items") or [])
    return total


def expand_roundup_titles(page: dict[str, Any], collections_by_id: dict[str, Any] | None,
                          *, year: int) -> None:
    """Resolve `{count}` / `{year}` in the page's headline and SEO title, in place, at publish.

    Both fields, because between them they are all four surfaces the plan requires to agree: the hero's
    `headline` IS the h1, and `seo.title` feeds the `<title>`, `og:title` (which is the title up to the
    brand separator) and the `CollectionPage` name in `collection_json_ld`. A count that updated in three
    of the four would make the page contradict itself, which is the failure this whole feature is about.

    Expanded here rather than at render because artifacts are pre-rendered and served from the CDN: there
    is no request-time hook, and publish is the moment the resolved item list is known.
    """
    count = roundup_item_count(page, collections_by_id)
    seo = page.get("seo")
    if isinstance(seo, dict) and has_title_tokens(seo.get("title")):
        seo["title"] = expand_title_tokens(str(seo.get("title")), count=count, year=year)
    for section in page.get("sections") or []:
        if not isinstance(section, dict) or section.get("type") != "hero":
            continue
        for field in ("headline", "subheadline"):
            if has_title_tokens(section.get(field)):
                section[field] = expand_title_tokens(str(section.get(field)), count=count, year=year)


def resolve_category_grids(page: dict[str, Any], site: dict[str, Any] | None,
                           collections_by_id: dict[str, Any] | None = None) -> None:
    """Populate a catalog_grid's items from the Site route map (plans/SITE_OBJECT.md §2.5b Slice 2) so every
    card links to a real, navigable Site page. All modes (re)resolve from the route map (the source of truth) at
    publish: `scope="all"` → EVERY offer page on the Site (a brand-first storefront that fills itself); a
    `category` → offer pages in that category; a CURATED grid → the tenant's picked offers, kept ONLY when the
    offer is a published page on this Site and re-pointed to that page's Site slug (a picked page that isn't on
    the Site — or isn't published — is dropped so the grid never links to a dead path). An entry carries its
    offer_id once the page has published on the Site (_denormalize_page_catalog). Runs before offers load so the
    referenced offers get bundled."""
    if not site:
        return
    entries = (site or {}).get("pages") or {}
    collections_by_id = collections_by_id or {}
    # offer_id -> Site slug, for the offer pages published on this Site (the navigable ones).
    slug_by_offer = {
        str(entry["offer_id"]): slug
        for slug, entry in entries.items()
        if isinstance(entry, dict) and entry.get("offer_id")
    }
    # The page behind each offer, so a curated grid's items carry `page_id` like every other mode. The
    # three modes must produce IDENTICAL item shapes -- `test_migration_is_behavior_preserving` compares
    # an inline grid against the same grid migrated to a Collection, and a field present in one and not
    # the other would make a migration that changes nothing look like one that changes something.
    page_by_offer = {
        str(entry["offer_id"]): str(entry.get("page_id") or "")
        for slug, entry in entries.items()
        if isinstance(entry, dict) and entry.get("offer_id")
    }
    # page_id -> (Site slug, offer_id), for resolving a Collection's ordered page-id members.
    slug_offer_by_page = {
        str(entry["page_id"]): (slug, str(entry["offer_id"]))
        for slug, entry in entries.items()
        if isinstance(entry, dict) and entry.get("page_id") and entry.get("offer_id")
    }
    for section in page.get("sections") or []:
        if section.get("type") != "catalog_grid":
            continue
        # A collection-embed: the grid's items come from the referenced Collection's rule, not its inline config.
        collection = collections_by_id.get(str(section.get("collection_id") or ""))
        if collection is not None:
            section["items"] = _collection_grid_items(collection, entries, slug_offer_by_page)
            collection_presentation = collection.get("presentation") or {}
            if not str(section.get("heading") or "").strip():
                heading = str(collection_presentation.get("heading") or "").strip()
                if heading:
                    section["heading"] = heading
            # Layout travels the same road as the heading, with the same precedence: the section wins if
            # it says anything, else the Collection decides how its own members are arranged. Absent on
            # both means `grid`, which is what every Collection rendered before this existed.
            if not str(section.get("layout") or "").strip():
                layout = str(collection_presentation.get("layout") or "").strip()
                if layout:
                    section["layout"] = layout
            continue
        scope = str(section.get("scope") or "").strip()
        category = str(section.get("category") or "").strip()
        if scope == "all" or category:
            section["items"] = [
                {"offer_id": str(entry.get("offer_id")), "slug": slug,
                 "page_id": str(entry.get("page_id") or "")}
                for slug, entry in entries.items()
                if isinstance(entry, dict) and entry.get("offer_id")
                and (scope == "all" or str(entry.get("category") or "") == category)
            ]
        else:  # curated — keep the tenant's order, drop off-Site/unpublished, re-point to the Site slug
            section["items"] = [
                {"offer_id": oid, "slug": slug_by_offer[oid], "page_id": page_by_offer.get(oid, "")}
                for item in (section.get("items") or [])
                for oid in [str((item or {}).get("offer_id") or "")]
                if oid in slug_by_offer
            ]


def resolve_related_products(page: dict[str, Any], site: dict[str, Any] | None, category: str, current_page_id: str) -> list[str]:
    """Fill related_products sections with other Site pages in `category` (excluding this page), a same-category
    internal-link rail (plans/SITE_OBJECT.md §2.5b Slice 3 / SEO-13). Returns the offer_ids added so the
    publisher can bundle their offers. Empty when the page has no category or Site."""
    if not site or not category:
        return []
    entries = (site or {}).get("pages") or {}
    added: list[str] = []
    for section in page.get("sections") or []:
        if section.get("type") != "related_products":
            continue
        limit = int(section.get("limit") or 6)
        items: list[dict[str, str]] = []
        for slug, entry in entries.items():
            if not isinstance(entry, dict) or entry.get("page_id") == current_page_id:
                continue
            offer_id = str(entry.get("offer_id") or "")
            if offer_id and str(entry.get("category") or "") == category:
                items.append({"offer_id": offer_id, "slug": slug})
                added.append(offer_id)
                if len(items) >= limit:
                    break
        section["items"] = items
    return added


def _enable_site_route(site: dict[str, Any], page_id: str) -> bool:
    """Flip a page's Site route entry(ies) to enabled. The dashboard sets `enabled = (status == "published")` at
    attach time, so a draft page's route is disabled and the edge resolver 404s it ("store not active"). When a
    page is published server-side (e.g. the collection-draft cascade) with no dashboard round-trip, its route
    must be re-enabled here or the storefront card that links to it dead-ends. Returns whether anything changed."""
    changed = False
    for entry in (site.get("pages") or {}).values():
        if isinstance(entry, dict) and entry.get("page_id") == page_id and entry.get("enabled") is not True:
            entry["enabled"] = True
            changed = True
    return changed


def _assert_site_within_cap(site: dict[str, Any] | None, tenant_id: str,
                            sites_repository: Any, tenant_profiles_repository: Any) -> None:
    """Raise `PublishError` when this page's Site is over the tenant's plan cap (§P5).

    FAILS OPEN on anything it cannot read. A quota it cannot resolve must not stop a tenant publishing:
    the harm of wrongly refusing a paying customer's page is immediate and visible, and the harm of
    publishing one page too many is a number in a table. The create gate is the lever that matters.

    A page with NO Site is never capped -- an unattached page (a legacy one, an A/B variant held off the
    route map) belongs to no Site, so there is no allowance it can be over.
    """
    if not site or sites_repository is None or tenant_profiles_repository is None:
        return
    try:
        from stripe_link.domain.site_quota import UNLIMITED, locked_site_ids, over_cap_message, site_allowance

        tenant = tenant_profiles_repository.get(tenant_id, tenant_id)
        allowance = site_allowance(tenant)["allowance"]
        if allowance == UNLIMITED:
            return
        locked = locked_site_ids(sites_repository.list_for_tenant(tenant_id) or [], allowance)
    except Exception:  # noqa: BLE001 - see the docstring
        logger.exception("site cap: could not resolve the cap while publishing for %s", tenant_id)
        return
    if str(site.get("site_id") or "") in locked:
        raise PublishError(
            f"Site '{site.get('site_id')}' is over this plan's limit, so its pages cannot be "
            f"republished. {over_cap_message(allowance)}"
        )


def _denormalize_page_catalog(site: dict[str, Any], page_id: str, offer_id: str, category: str,
                              composition: str = "") -> bool:
    """Record a landing page's offer_id + product category on its Site route-map entry so category pages can
    resolve grids off the map. Returns whether anything changed.

    Also records the page's COMPOSITION, which is what lets the creator-domain record find the Site's link hub
    without a second read. The composition is a property of the OFFER, which the edge resolver never loads and
    the Site document does not otherwise carry -- so the publisher, which has both in hand, writes it down at
    the one moment it is known for certain.
    """
    changed = False
    for entry in (site.get("pages") or {}).values():
        if isinstance(entry, dict) and entry.get("page_id") == page_id:
            if offer_id and entry.get("offer_id") != offer_id:
                entry["offer_id"] = offer_id
                changed = True
            if category and entry.get("category") != category:
                entry["category"] = category
                changed = True
            if composition and entry.get("composition") != composition:
                entry["composition"] = composition
                changed = True
    return changed


# At most this many image URLs per page in the sitemap. The cap is on the Site document, not the XML: the
# route map lives in one DynamoDB item, so unbounded per-page image lists would eventually be what stops a
# Site saving at all.
_SITEMAP_IMAGES_PER_PAGE = 5


def _denormalize_page_crawl(site: dict[str, Any], page_id: str, *, indexable: bool, lastmod: int,
                           image_urls: list[str]) -> dict[str, dict[str, Any]]:
    """Record on the page's Site route entry what the sitemap needs to know about it. Returns whether
    anything changed.

    Written AFTER the artifacts render, because `indexable` is the page's final robots answer and the
    thin-content demotion that can produce it is only known once there is HTML to count words in. That is
    the whole reason this is denormalized rather than recomputed: a sitemap built by re-deriving each
    page's directive would have to re-render every page on the Site to be correct, and one built by
    skipping the thin-content check would advertise URLs that publish `noindex`
    (plans/OFFERLESS_PAGES_IN_BUILDER.md P5).
    """
    changes: dict[str, dict[str, Any]] = {}
    images = [url for url in image_urls if url][:_SITEMAP_IMAGES_PER_PAGE]
    for slug, entry in (site.get("pages") or {}).items():
        if not (isinstance(entry, dict) and entry.get("page_id") == page_id):
            continue
        fact: dict[str, Any] = {}
        if entry.get("indexable") != indexable:
            fact["indexable"] = indexable
        if lastmod and entry.get("lastmod") != lastmod:
            fact["lastmod"] = lastmod
        # An empty list is a REMOVAL, not a skip: a page whose images were deleted must stop advertising
        # them, and "no images" is a fact worth recording.
        if images != [url for url in (entry.get("images") or []) if url]:
            fact["images"] = images
        if not fact:
            continue
        # The in-memory Site is updated too, because publish_site_crawl_files builds this publish's
        # sitemap from it a few lines later and must see the answer this page just produced.
        entry.update({k: v for k, v in fact.items() if k != "images"})
        if "images" in fact:
            if images:
                entry["images"] = images
            else:
                entry.pop("images", None)
        changes[slug] = fact
    return changes


def site_sitemap_entries(site: dict[str, Any] | None, custom_domain: str) -> list[dict[str, Any]]:
    """Every indexable page on the Site, as sitemap entries — one per PAGE, at its own address.

    One page owns several slugs: its own, plus the `/sale` and `/flash-sale` context views and the reserved
    `/upsell`, `/downsell` and `/thank-you` funnel steps. Only its own address belongs here. The context
    views are the same page at a different price and listing both would be submitting our own duplicate
    content; the funnel slugs serve synthetic artifacts that are `noindex` by page_type anyway. Keying the
    result by page_id and asking `site_page_slug` for the address is what enforces that — that function
    already owns the rule that a reserved funnel slug is not a page's address.

    Excluded: routes that are disabled (a draft page's route is disabled at attach, and the resolver 404s
    it), and any page whose `indexable` flag is not exactly True — absent means it has not published since
    the flag existed, and a URL we cannot vouch for does not go in.
    """
    if not (site and custom_domain):
        return []
    root = f"https://{custom_domain}"
    best: dict[str, dict[str, Any]] = {}
    for entry in ((site or {}).get("pages") or {}).values():
        if not isinstance(entry, dict):
            continue
        page_id = str(entry.get("page_id") or "")
        if not page_id or page_id in best:
            continue
        if entry.get("enabled") is not True or entry.get("indexable") is not True:
            continue
        slug = site_page_slug(site, page_id)
        if not slug:
            continue
        path = "" if slug == "/" else slug.lstrip("/")
        item: dict[str, Any] = {"loc": f"{root}/{path}"}
        if entry.get("lastmod"):
            item["lastmod"] = entry["lastmod"]
        images = [url for url in (entry.get("images") or []) if url]
        if images:
            item["images"] = images[:_SITEMAP_IMAGES_PER_PAGE]
        best[page_id] = item
    # Homepage first, then by path, so the file is stable between publishes and reads like the site.
    return sorted(best.values(), key=lambda item: (item["loc"] != f"{root}/", item["loc"]))


def cascade_publish_collection_drafts(page: dict[str, Any], collections_by_id: dict[str, Any],
                                      site: dict[str, Any] | None, *, pages_repository: Any, now: int) -> dict[str, Any]:
    """Auto-publish the never-published draft member pages the tenant selected into any MANUAL collection this
    page embeds (plans/SITE_COLLECTIONS.md). The tenant already picked them into the collection; don't make them
    hunt each draft down and publish it by hand before it shows in the grid. For each such member: flip it to
    published (its own PagesTable write re-enters the publish stream and renders its artifact) and denormalize its
    offer_id onto the in-memory Site route entry, so THIS page's grid includes it in the current render.

    EVERY draft member is published, regardless of whether it was live before: published pages can't be edited, so
    a tenant unpublishes → edits → previews → routinely forgets to re-publish; asking them to remember which pages
    were once live isn't reasonable. An already-published member is not re-written, but its Site route is still
    healed (enabled + offer_id denormalized) so a card can't dead-end on a stale-disabled route. Archived members
    are left alone. Best-effort per member; a bad member never blocks the parent publish. Returns
    {"published": [page_id...], "site_changed": bool}. Terminates: only DRAFT members get a page write, so an
    already-published member's own publish stream can't re-cascade (a route heal is a Site write, not a page write)."""
    published: list[str] = []
    site_changed = False
    if not pages_repository:
        return {"published": published, "site_changed": site_changed}
    tenant_id = str(page.get("tenant_id") or "")
    # The explicitly selected member page_ids across every embedded manual collection (deduped, order-preserving).
    member_ids: list[str] = []
    seen: set[str] = set()
    for section in page.get("sections") or []:
        if not (isinstance(section, dict) and section.get("type") == "catalog_grid"):
            continue
        collection = collections_by_id.get(str(section.get("collection_id") or ""))
        if not collection or collection.get("rule") != "manual":
            continue
        for pid in collection.get("members") or []:
            pid = str(pid)
            if pid and pid not in seen:
                seen.add(pid)
                member_ids.append(pid)
    for pid in member_ids:
        try:
            member = pages_repository.get(tenant_id, pid)
        except Exception:  # noqa: BLE001 — one unreadable member must not block the parent publish
            logger.warning("cascade: could not read collection member %s", pid, exc_info=True)
            member = None
        if not member or member.get("status") == "archived":
            continue  # a gone/archived member has nothing to publish or route
        # Publish a draft member. A once-published, since-unpublished member IS republished (the tenant likely
        # just forgot). The member's own PagesTable write re-renders it; an ALREADY-published member is not
        # re-written (no page write → its own stream can't re-cascade → the cascade terminates).
        if member.get("status") == "draft":
            member["status"] = "published"
            member["published_at"] = now
            member["updated_at"] = now
            try:
                pages_repository.put(member)
            except Exception:  # noqa: BLE001
                logger.warning("cascade: could not publish draft member %s", pid, exc_info=True)
                continue
            published.append(pid)
        # For EVERY live member (just-published or already-published), make sure the Site map lets its card
        # resolve — a Site write only, so it never re-triggers a page stream. Self-heals a stale-disabled route
        # (e.g. a member published outside this cascade whose route the dashboard left disabled from draft time):
        #   - enable its route entry — a disabled route 404s the card ("store not active");
        #   - denormalize its offer_id (needed for grid resolution) — already on the member doc, no extra load.
        if member.get("status") == "published":
            if site and _enable_site_route(site, pid):
                site_changed = True
            if site and member.get("offer_id") and _denormalize_page_catalog(site, pid, str(member.get("offer_id") or ""), ""):
                site_changed = True
    return {"published": published, "site_changed": site_changed}


def load_page_reviews(reviews_repository: Any | None, tenant_id: str, products_by_id: dict[str, Any], site_id: str = "", mode: str = "live") -> list[dict[str, Any]]:
    """Approved, first-party reviews for this page (plans/REVIEWS.md): product-target reviews for the page's
    products (→ Product aggregateRating/review markup + visible block) AND business-target reviews for the
    owning Site (→ a visible trust block, NO self-serving AggregateRating). Best-effort.

    **Scoped to the page's own Stripe mode.** Reviews are not mode-scoped in storage, so until now a review
    written from a TEST purchase rendered on the LIVE page and was counted in its AggregateRating -- a
    fabricated-looking star rating in the markup Google reads, which is the one thing this system exists
    not to do. A review that cannot prove its mode is withheld rather than shown: see `reviews.in_mode`.
    """
    if not reviews_repository or not tenant_id:
        return []
    try:
        reviews = reviews_repository.list_for_tenant(tenant_id)
    except Exception:  # noqa: BLE001 — reviews are an enhancement; never fail a publish on them
        return []
    reviews = reviews_in_mode(reviews, mode, include_unplaceable=False)
    out = []
    for r in reviews:
        if not isinstance(r, dict) or r.get("status") != "approved" or r.get("source") == "gbp":
            continue
        target = r.get("target") or {}
        target_id = str(target.get("id") or "")
        if target.get("type") == "product" and target_id in (products_by_id or {}):
            out.append(r)
        elif target.get("type") == "business" and site_id and target_id == str(site_id):
            out.append(r)
    return out


def detach_page_from_sites(sites_repository: Any | None, domains_index_repository: Any | None, tenant_id: str, page_id: str) -> int:
    """Remove page_id from the route map of any Site that references it (a page belongs to at most one Site).
    Called server-side when a page is deleted/archived so no Site is left pointing at a gone page — the
    authoritative backstop for the dashboard's own detach (covers direct-API deletes too). Best-effort;
    returns the number of Sites changed."""
    if not sites_repository or not tenant_id or not page_id:
        return 0
    changed = 0
    for site in sites_repository.list_for_tenant(tenant_id):
        pages = site.get("pages") or {}
        remaining = {slug: entry for slug, entry in pages.items()
                     if not (isinstance(entry, dict) and entry.get("page_id") == page_id)}
        if len(remaining) == len(pages):
            continue
        site["pages"] = remaining
        site["updated_at"] = int(time.time())
        try:
            validate_site(site)
            sites_repository.put(site)
            if (site.get("hosting") or {}).get("custom_domain"):
                _sync_domain_index(site, domains_index_repository)
            changed += 1
        except Exception:  # noqa: BLE001 — one bad Site shouldn't block artifact cleanup
            pass
    return changed


def _sync_domain_index(site: dict[str, Any], domains_index_repository: Any | None) -> None:
    """Rewrite the denormalized domain-index record(s) so the edge resolver sees the Site's new routes right
    away — the custom-domain record (only when one is connected) AND the Site's free platform-hostname record
    (always, for navigable free/test stores, plans/PLATFORM_HOSTNAME_SERVING.md). Uses the injected repository
    in tests; falls back to the real one in the Lambda. Best-effort."""
    repo = domains_index_repository
    if repo is None:
        from stripe_link.repositories.documents import custom_domains_index_repository

        repo = custom_domains_index_repository()
    # ONE builder for every row: the addresses this Site answers on (custom domain, platform host, creator
    # apex) AND the ones it must stop answering on (retired handles, moved-from hostnames, an archived Site).
    # The two callers used to assemble that list separately, so a rule added here would not have existed in
    # the sites handler.
    for record in site_index_records(site, creator_hosting_domain() if creator_serving_enabled() else ""):
        repo.put(record)


def artifact_targets(
    page: dict[str, Any],
    *,
    environment: str,
    pages_bucket: str,
    preview_bucket: str,
    pages_domain: str = "",
    preview_domain: str = "",
) -> list[dict[str, str]]:
    tenant_id = str(page.get("tenant_id") or "").strip()
    page_id = str(page.get("page_id") or "").strip()
    slug = page_slug(page)
    if not tenant_id or not page_id:
        raise PublishError("Page tenant_id and page_id are required for publishing.")
    paths = artifact_paths(tenant_id, page_id, slug, mode=_page_mode(page))

    targets = [
        {
            "kind": "preview",
            "bucket": preview_bucket,
            "key": paths["preview"],
            "cache_control": "no-cache, no-store, must-revalidate",
            "url": public_url(preview_domain, paths["preview"]),
        }
    ]

    if page.get("status") == "published":
        targets.append({
            "kind": "published",
            "bucket": pages_bucket,
            "key": paths["published"],
            "cache_control": PUBLISHED_PAGE_CACHE_CONTROL,
            "url": public_url(pages_domain, paths["published"]),
        })

    missing_bucket = [target["kind"] for target in targets if not target.get("bucket")]
    if missing_bucket:
        raise PublishConfigError(f"Missing bucket configuration for: {', '.join(missing_bucket)}.")
    return targets





def _holds_code(page: Any, short_code: str) -> bool:
    """Does this stored page lay claim to the code? An archived page has given its link up."""
    return bool(page) and str(page.get("short_code") or "").strip() == short_code \
        and str(page.get("status") or "") != "archived"


def _other_copy_holds(route: dict[str, Any], page: dict[str, Any], short_code: str, page_in_mode: Any) -> bool | None:
    """Whether ANOTHER mode's copy of this page holds the code the route carries. None when it cannot be
    asked, which every caller treats as "yes": ownership that cannot be verified is not ownership."""
    if page_in_mode is None:
        return None
    tenant_id, page_id = str(page.get("tenant_id") or ""), str(page.get("page_id") or "")
    declared = route_mode(route)
    others = [declared] if declared else [mode for mode in ROUTE_MODES if mode != _page_mode(page)]
    try:
        return any(_holds_code(page_in_mode(tenant_id, page_id, mode), short_code)
                   for mode in others if mode != _page_mode(page))
    except Exception:  # noqa: BLE001 - a lookup that failed has verified nothing
        return None


def register_page_route(routes_repository: Any, page: dict[str, Any], *, page_in_mode: Any = None) -> bool:
    """Upsert the code->page route that lets {stage}-test.juniorbay.com/published/{short_code} resolve.

    THE INVARIANT (plans/WEBINAR_SALES.md §21.6): one short code belongs to exactly one tenant, one page
    and one mode. The route used to be written by whichever copy of a page was saved first and never
    corrected, so a page copied to the other mode shared its link with the original and the link served
    whichever mode had got there first.

    - No route: this page takes the code.
    - The route is this page's, in this mode: nothing to do.
    - The route names ANOTHER page or tenant: never overwritten. Logged; this page has no link until it
      has a code of its own.
    - The route names this page id in another mode, or in no mode: corrected ONLY when the other mode's
      copy verifiably does not hold the code (`page_in_mode(tenant, page_id, mode)`). When it does, or
      when that cannot be asked, the route is left exactly as it is.
    """
    if routes_repository is None:
        return False
    short_code = str(page.get("short_code") or "").strip()
    tenant_id = str(page.get("tenant_id") or "").strip()
    page_id = str(page.get("page_id") or "").strip()
    if not (short_code and tenant_id and page_id):
        return False
    mode = _page_mode(page)
    existing = routes_repository.find_by_id(short_code)
    if existing:
        if existing.get("target_type") != "page" or existing.get("target_page_id") != page_id \
                or existing.get("tenant_id") != tenant_id:
            logger.error("short code %s belongs to another route; page %s (%s) was not given it",
                         short_code, page_id, mode)
            return False
        if route_mode(existing) == mode:
            return False
        if _other_copy_holds(existing, page, short_code, page_in_mode) is not False:
            logger.error("short code %s is held by the %s copy of page %s; the %s copy was not given it",
                         short_code, route_mode(existing) or "other", page_id, mode)
            return False
    now = int(time.time())
    document = {
        "schema_version": "2026-05-29",
        "document_type": "route",
        "tenant_id": tenant_id,
        "short_code": short_code,
        "target_type": "page",
        "target_page_id": page_id,
        "stripe_mode": mode,
        "created_at": int((existing or {}).get("created_at") or now),
        "updated_at": now,
    }
    validate_route(document)
    routes_repository.put(document)
    return True


def deregister_page_route(routes_repository: Any, page: dict[str, Any], *, page_in_mode: Any = None) -> bool:
    """Retire the shareable link of a page that was archived or deleted -- ITS link, and nobody else's.

    It used to delete by code alone, so archiving the test copy of a page took down the live copy's link
    with it. Now the route must name this tenant, this page and this page's mode. A route with no mode is
    removed only when no other copy verifiably holds the code.
    """
    if routes_repository is None:
        return False
    short_code = str(page.get("short_code") or "").strip()
    tenant_id = str(page.get("tenant_id") or "").strip()
    page_id = str(page.get("page_id") or "").strip()
    if not (short_code and tenant_id and page_id):
        return False
    existing = routes_repository.find_by_id(short_code)
    if not existing or existing.get("target_type") != "page" or existing.get("tenant_id") != tenant_id \
            or existing.get("target_page_id") != page_id:
        return False
    declared = route_mode(existing)
    if declared and declared != _page_mode(page):
        return False
    if not declared and _other_copy_holds(existing, page, short_code, page_in_mode) is not False:
        return False
    return bool(routes_repository.delete(tenant_id, short_code))


def checkout_base_url_for_page(page: dict[str, Any], offer: dict[str, Any], environment: str) -> str:
    configured = str(page.get("checkout_url") or os.environ.get("CHECKOUT_BASE_URL") or "").strip()
    if configured:
        return configured

    # Host-agnostic: both modes check out on the SAME endpoint; the mode travels as ?mode= on the Buy URL
    # (baked by build_checkout_url from offer.stripe_mode), so we no longer pick a mode-specific host
    # (plans/STRIPE_MODE_DECOUPLING.md P4). `environment` is retained for signature compatibility.
    # Deploy-set per stage (template Globals, derived from ApiCustomDomainName). No hardcoded URL fallback —
    # empty if unset so a misconfiguration is loud, never a silent wrong-environment checkout host.
    return str(os.environ.get("PUBLIC_CHECKOUT_BASE_URL") or "").strip()


def strip_document_keys(document: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in document.items()
        if key not in {"PK", "SK", "GSI1PK", "GSI1SK", "GSI2PK", "GSI2SK", "GSI3PK", "GSI3SK"}
    }


def referenced_offer_ids(page: dict[str, Any]) -> list[str]:
    """Offer ids a page references beyond its primary offer: product_carousel slides and catalog_grid cards.
    A storefront/collection page has no primary offer at all and sources every card from here."""
    ids: list[str] = []

    def _add(offer_id: Any) -> None:
        text = str(offer_id or "")
        if text and text not in ids:
            ids.append(text)

    for section in page.get("sections", []):
        if section.get("type") == "product_carousel":
            for offer_id in section.get("offer_ids") or []:
                _add(offer_id)
        elif section.get("type") == "catalog_grid":
            for item in section.get("items") or []:
                _add((item or {}).get("offer_id"))
    return ids


def _load_offer_bundle(
    tenant_id: str,
    offer_id: str,
    *,
    offers_repository: Any,
    products_repository: Any,
    services_repository: Any | None,
    products_by_id: dict[str, dict[str, Any]],
    services_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Load one offer + its products/services into the shared maps. Reused for the page's primary offer
    and each carousel-referenced offer, so a listicle page resolves every slide's price."""
    offer = offers_repository.get(tenant_id, offer_id)
    if not offer:
        raise PublishError(f"Offer '{offer_id}' was not found.")
    validate_offer_document(offer)
    if offer.get("tenant_id") != tenant_id:
        raise PublishError("Page and offer tenant_id must match.")
    for item in stage_opportunities(offer, STAGE_LANDING):
        service_id = str(item.get("service_id") or "")
        if service_id:
            if service_id in services_by_id:
                continue
            if services_repository is None:
                raise PublishError(f"Services repository unavailable for offer '{offer_id}'.")
            service = services_repository.get(tenant_id, service_id)
            if not service:
                raise PublishError(f"Service '{service_id}' was not found for offer '{offer_id}'.")
            if service.get("tenant_id") != tenant_id:
                raise PublishError("Page and service tenant_id must match.")
            services_by_id[service_id] = service
            continue
        product_id = str(item.get("product_id") or "")
        if not product_id or product_id in products_by_id:
            continue
        product = products_repository.get(tenant_id, product_id)
        if not product:
            raise PublishError(f"Product '{product_id}' was not found for offer '{offer_id}'.")
        validate_product_document(product)
        if product.get("tenant_id") != tenant_id:
            raise PublishError("Page and product tenant_id must match.")
        products_by_id[product_id] = product
    # Also load post-purchase (upsell/downsell) products so the funnel's upsell screens can render (P3.2b),
    # and the checkout-stage ADD-ONS so the page can offer them before checkout
    # (plans/ORDER_BUMP_PLATFORM_FEE.md B1.1). Best-effort: a dangling product is skipped by its renderer,
    # so it must not fail the publish.
    #
    # And the one product a registration offer shows AFTER REGISTERING. It was left out, so the element
    # that sells it found no product and rendered nothing on every page that had it: the Offers screen
    # saved the product, the page showed the registration form, and nobody was ever asked (found on DEV,
    # 2026-12-15, the first time the purchase was walked through; plans/WEBINAR_SALES.md §17.13).
    for item in [*stage_opportunities(offer, STAGE_POST_PURCHASE), *stage_opportunities(offer, STAGE_CHECKOUT),
                 *stage_opportunities(offer, STAGE_POST_REGISTRATION)]:
        product_id = str(item.get("product_id") or "")
        if not product_id or product_id in products_by_id:
            continue
        product = products_repository.get(tenant_id, product_id)
        if not product or product.get("tenant_id") != tenant_id:
            continue
        try:
            validate_product_document(product)
        except DocumentValidationError:
            continue
        products_by_id[product_id] = product
    return offer


def _load_events_for_products(
    tenant_id: str, products_by_id: dict[str, dict[str, Any]], events_repository: Any | None,
    *, mode: str | None = None, sittings: Any | None = None, now: int | None = None,
) -> dict[str, dict[str, Any]]:
    """The scheduled events this page's products register for, by id (plans/WEBINAR.md §5).

    Deliberately NOT part of `load_render_context`: that function resolves what the offer SELLS, and an
    event is not sold -- it is announced. Keeping it out also leaves that function's return shape alone.

    A missing event never raises. A product pointing at a deleted session must not jam the publish stream;
    the page simply renders without a picker, which `render_email_cta` already handles.
    """
    if events_repository is None or not tenant_id:
        return {}
    found: dict[str, dict[str, Any]] = {}
    for product in products_by_id.values():
        event_id = str(((product or {}).get("lead_capture") or {}).get("event_id") or "")
        if not event_id or event_id in found:
            continue
        try:
            scheduled = events_repository.get(tenant_id, event_id)
        except Exception:  # noqa: BLE001 — a page must publish whether or not this read succeeds
            logger.warning("Could not read event %s for tenant %s", event_id, tenant_id)
            continue
        if scheduled:
            found[event_id] = (_baked_for_mode(tenant_id, scheduled, mode, sittings, now,
                                               events_table=str(getattr(events_repository, "table_name", "") or ""))
                               if mode else scheduled)
    return found


def _baked_for_mode(tenant_id: str, scheduled: dict[str, Any], mode: str, sittings: Any | None,
                    now: int | None, *, events_table: str = "") -> dict[str, Any]:
    """The event as THIS MODE's page shows it (plans/WEBINAR_SALES.md §7.2, §22.9): its sessions written
    out -- a recurring event's from its rule, some way ahead -- each with this mode's own seat count.

    The counts are read from the mode's session records. If they cannot be read the page still
    publishes, with the event's own figures: a page that will not render is worse than a seat count
    that is a render behind, and the server decides every registration whatever the page says.
    """
    import time as _time

    from ..domain.event_changes import read_mode_sessions
    from ..domain.event_pages import bake

    moment = int(now if now is not None else _time.time())
    records = None
    try:
        if sittings is None and events_table:
            # The READER, not the store: the renderer reads session records and must reach nothing else.
            # They are in the table the event itself was just read from, so that table is named rather
            # than looked up again -- a function that renders no events is then given nothing new.
            from ..repositories.sitting_reader import SittingReader
            sittings = SittingReader(events_table=events_table)
        if sittings is not None:
            records = read_mode_sessions(sittings, tenant_id, scheduled, mode, now=moment)
    except Exception:  # noqa: BLE001
        logger.warning("Could not read %s session records of event %s", mode, scheduled.get("event_id"))
    return bake(scheduled, records, now=moment)


def load_render_context(
    page: dict[str, Any],
    *,
    offers_repository: Any,
    products_repository: Any,
    services_repository: Any | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    tenant_id = str(page.get("tenant_id") or "")
    products_by_id: dict[str, dict[str, Any]] = {}
    services_by_id: dict[str, dict[str, Any]] = {}
    offers_by_id: dict[str, dict[str, Any]] = {}

    # A storefront/collection page has no primary offer — it renders a grid of other pages' offers. Skip the
    # primary-offer load then; the catalog_grid/carousel offers below are all it needs (plans/SITE_OBJECT §2.5b).
    primary_offer_id = str(page.get("offer_id") or "")
    if primary_offer_id:
        offer = _load_offer_bundle(
            tenant_id, primary_offer_id,
            offers_repository=offers_repository, products_repository=products_repository,
            services_repository=services_repository, products_by_id=products_by_id, services_by_id=services_by_id,
        )
        offers_by_id[str(offer.get("offer_id") or "")] = offer
    else:
        offer = {}

    for referenced_id in referenced_offer_ids(page):
        if referenced_id in offers_by_id:
            continue
        offers_by_id[referenced_id] = _load_offer_bundle(
            tenant_id, referenced_id,
            offers_repository=offers_repository, products_repository=products_repository,
            services_repository=services_repository, products_by_id=products_by_id, services_by_id=services_by_id,
        )

    # What this page IS, decided once and carried by the offer from here on: the composer, the CTA label and
    # the page-health checks all read the offer and never its products (domain/tips.py stamp_tip_jar).
    offer = stamp_tip_jar(offer, products_by_id)
    return offer, products_by_id, services_by_id, offers_by_id


def _prune_unrenderable_landing_items(offer: dict[str, Any], products_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Drop legacy landing items that reference a price no longer on their product (a dangling reference from a
    since-edited product). Such an item makes render_offer_price_selector / resolve_offer raise, which fails the
    whole page publish AND — on the DynamoDB stream — jams the shard, blocking route registration for every
    other page. A stale offer must degrade gracefully (render without the dead item), never take down publishing.
    Services and new-model purchase_opportunities are left untouched; a re-save through the offer editor is the
    real cleanup (plans/OFFER_MODEL_REDESIGN.md P4)."""
    items = offer.get("items")
    if not isinstance(items, list) or not items:
        return offer
    kept: list[Any] = []
    changed = False
    for item in items:
        if not isinstance(item, dict) or item.get("service_id"):
            kept.append(item)
            continue
        product = products_by_id.get(str(item.get("product_id") or ""))
        if product is None:
            changed = True  # missing product would raise in the selector — drop it
            continue
        price_ids = {str(p.get("price_id")) for p in (product.get("prices") or []) if isinstance(p, dict)}
        selectable = item.get("selectable_prices")
        if isinstance(selectable, list) and selectable:
            valid = [sp for sp in selectable if isinstance(sp, dict) and str(sp.get("price_id")) in price_ids]
            if not valid:
                changed = True  # no renderable tier remains — drop the item
                continue
            if len(valid) == len(selectable):
                kept.append(item)
                continue
            pruned_item = dict(item)
            pruned_item["selectable_prices"] = valid
            if str(pruned_item.get("default_price_id") or "") not in {str(sp.get("price_id")) for sp in valid}:
                pruned_item["default_price_id"] = valid[0].get("price_id")
            kept.append(pruned_item)
            changed = True
        elif str(item.get("price_id") or "") in price_ids:
            kept.append(item)
        else:
            changed = True  # fixed price is a dangling reference — drop the item
    if not changed:
        return offer
    pruned = dict(offer)
    pruned["items"] = kept
    return pruned


def _bnpl_messaging_config(stripe_keys_repository: Any, tenant_id: str, offer: dict[str, Any]) -> dict[str, Any] | None:
    """On-page BNPL messaging config from the tenant's stripe_keys for the offer's Stripe mode (P3,
    plans/BNPL_PAYMENT_METHODS.md): {publishable_key, payment_method_types, country}, or None when there's no
    publishable key or no enabled+active installment method. The renderer fills amount/currency from the resolved
    offer. Best-effort — a lookup failure just omits the messaging, never blocks the publish."""
    if stripe_keys_repository is None or not (offer or {}).get("offer_id"):
        return None
    try:
        mode = "live" if str(offer.get("stripe_mode") or "").strip().lower() == "live" else "test"
        keys = stripe_keys_repository.get(tenant_id, mode=mode) or {}
        publishable_key = str(keys.get("publishable_key") or "").strip()
        types = messaging_method_types((keys.get("payment_methods") or {}).get("bnpl"))
        if not publishable_key or not types:
            return None
        return {
            "publishable_key": publishable_key,
            "payment_method_types": types,
            "country": str((keys.get("payment_methods") or {}).get("account_country") or ""),
        }
    except Exception:  # noqa: BLE001 — messaging is an enhancement; never fail a publish on it
        return None


def load_tenant_preferences(repository: Any | None, tenant_id: str) -> dict[str, Any]:
    """The tenant's store-level preferences, from its TENANT PROFILE, or {} when unreadable.

    Deliberately NOT user_preferences, which plans/FONT_SERVICE.md §9 originally specified. That table is
    keyed (tenant_id, user_id), pages carry no owner, and publish runs from a DynamoDB stream holding only
    the page -- so there is no user to look up. It is also the wrong home on its own terms: type is a
    property of the STORE customers see, not of a staff login, and two people editing one store should not
    produce pages in different typefaces.

    Failsafe, in the same spirit as platform_config: a page must publish whether or not this read succeeds.
    Failing closed would mean a page silently refusing to publish over a preference nobody set.
    """
    if repository is None or not tenant_id:
        return {}
    try:
        return repository.get(tenant_id, tenant_id) or {}
    except Exception:  # never let a preference read block a publish
        logger.warning("Could not read the tenant profile for %s; falling back to the preset", tenant_id)
        return {}


def attach_owner_display_name(preferences: dict[str, Any], repository: Any | None, tenant_id: str) -> dict[str, Any]:
    """Copy the owner's display name onto the render preferences, for the hero identity block.

    The canonical string lives on the USER profile -- it is what the Profile page edits and what the
    dashboard's user pill shows -- while the tenant profile only carries `owner.first_name`/`last_name`,
    written once at signup and never updated since. So a tenant who renamed themselves would see the old name
    on every page, which is the freezing problem this codebase keeps rediscovering.

    Read at (tenant_id, tenant_id) because that IS the owner: signup derives the tenant id from the first
    user's id (`auth.py`, custom:client_id defaulting to user_id), so the owner's row is the one whose
    user_id equals the tenant. A page carries no author and publish runs from a stream holding only the page,
    so the owner is the only person there is to ask about.

    Best-effort, like every other preference read here: a page must publish whether or not this succeeds, and
    the tenant profile's signup-time name is a perfectly good fallback.
    """
    if repository is None or not tenant_id:
        return preferences
    try:
        profile = repository.get(tenant_id, tenant_id) or {}
    except Exception:  # noqa: BLE001
        return preferences
    name = str(profile.get("display_name") or "").strip()
    # The BUSINESS name travels with it. It is the canonical one (plans/LANDING_PAGE_DEFAULT_COPY.md puts
    # business identity on the user profile), and without it here a page not yet attached to a Site had no
    # business to name at all -- so the brand label fell through to the page's own filename.
    business = str(((profile.get("business") or {}).get("name") or "")).strip()
    resolved = dict(preferences)
    if name:
        resolved["display_name"] = name
    if business:
        resolved["business_name"] = business
    return resolved


# A tenant font is the ONE font a page still fetches cross-origin: the catalogue's are embedded by the
# service via fs=true. That fetch is exactly the request Chromium and Firefox refuse for a missing
# Access-Control-Allow-Origin which curl -- same machine, same network, same origin header -- is served
# correctly every time (plans/FONT_SERVICE.md 12b, still unexplained). Embedding it removes the request
# rather than the symptom, and matches what the catalogue fonts already do.
#
# Beyond this, fall back to the URL: a font this large would bloat every page carrying it, and a URL that
# MIGHT be blocked beats a page that is certainly heavy.
MAX_EMBEDDED_FONT_BYTES = 400 * 1024


def embed_imported_fonts(preferences: dict[str, Any], s3_client: Any, bucket: str) -> dict[str, Any]:
    """Return preferences whose imported faces carry their bytes as a data: URI.

    Done at PUBLISH, so it costs one S3 read per font when a page is saved and nothing at view time.
    Failsafe throughout: a face that cannot be read keeps its URL, because a page that publishes with a
    possibly-blocked font is better than a page that will not publish at all.
    """
    fonts = (preferences or {}).get("fonts") if isinstance(preferences, dict) else None
    imported = (fonts or {}).get("imported") if isinstance(fonts, dict) else None
    if not isinstance(imported, list) or not imported or not s3_client or not bucket:
        return preferences or {}

    embedded = []
    for face in imported:
        if not isinstance(face, dict):
            continue
        key = _tenant_font_key(str(face.get("url") or ""))
        if not key:
            embedded.append(face)
            continue
        try:
            body = s3_client.get_object(Bucket=bucket, Key=key)["Body"].read()
            if not body or body[:4] != b"wOF2" or len(body) > MAX_EMBEDDED_FONT_BYTES:
                embedded.append(face)
                continue
            embedded.append({**face, "data_uri":
                             "data:font/woff2;base64," + base64.b64encode(body).decode("ascii")})
        except Exception:
            logger.warning("Could not embed tenant font %s; falling back to its URL", key)
            embedded.append(face)
    return {**preferences, "fonts": {**fonts, "imported": embedded}}


def _tenant_font_key(url: str) -> str:
    """The bucket key for a tenant font URL, or "" for anything outside that prefix."""
    marker = "/fonts/tenant/"
    index = url.find(marker)
    if index < 0:
        return ""
    return "fonts/tenant/" + url[index + len(marker):]


def publish_page_document(
    page: dict[str, Any],
    *,
    offers_repository: Any,
    products_repository: Any,
    services_repository: Any | None = None,
    sites_repository: Any | None = None,
    pages_repository: Any | None = None,
    domains_index_repository: Any | None = None,
    reviews_repository: Any | None = None,
    collections_repository: Any | None = None,
    stripe_keys_repository: Any | None = None,
    tenant_profiles_repository: Any | None = None,
    experiments_repository: Any | None = None,
    events_repository: Any | None = None,
    # The tenant's refund defaults. The product stopped carrying a stamped copy (P3), so the promise is
    # composed HERE, at the one moment the live default and the product are both in hand.
    platform_config_repository: Any | None = None,
    # The tenant's shipping ZONES, for one question: can a shipping price be produced for this offer at
    # all? Nothing else in publish needs them, and they are not on the page or the offer -- the rule type
    # is tenant-level and changes independently of both, so it cannot be denormalised onto either without
    # going stale the next time the tenant switches from flat to live.
    shipping_config_repository: Any | None = None,
    s3_client: Any,
    pages_bucket: str,
    preview_bucket: str,
    environment: str,
    pages_domain: str = "",
    preview_domain: str = "",
    checkout_url: str | None = None,
    api_base_url: str = "",
    cloudfront_client: Any | None = None,
    pages_distribution_id: str = "",
) -> dict[str, Any]:
    page = strip_document_keys(page)
    validate_page_document(page)
    tenant_id = str(page.get("tenant_id") or "")
    page_id = str(page.get("page_id") or "")
    # A2: a variant of a running experiment borrows the TESTED page's identity, and that has to start HERE,
    # with which Site we look in. A variant is required to be unattached while it is tested (Option A), so
    # resolving the Site from the variant's own page_id finds nothing at all -- no Site, no slug, and the
    # artifact falls back to its interim identity: a canonical pointing at the raw artifact URL and, on a
    # live custom domain, noindex. Substituting only the slug lookups further down is not enough, because
    # by then `site` is already None. Found in QA 2026-09-21, after the slug-level substitution alone
    # silently changed nothing.
    #
    # The Site that owns the CONTROL is also the right one for everything else this function does with it:
    # an inline funnel on the variant must attach to the Site the visitor is actually on, and the
    # Organization graph and storefront chrome belong to the tested page's Site.
    seo_identity_page_id = identity_page_id(tenant_id, page_id, experiments_repository)
    # The Site supplies the page's public identity (Organization for the entity graph). Optional: legacy pages
    # without a Site still publish, falling back to the interim identity (plans/SITE_OBJECT.md §2.2).
    #
    # READ CONSISTENTLY. Publishing is almost always triggered BY a write that just changed the thing this
    # read depends on: attaching a page or setting a homepage saves the Site and then re-puts the page to
    # fire this stream, so an eventually-consistent query can return the Site as it was a second earlier.
    # The page then renders with the slug it USED to have -- and `canonical_path` is derived from it, so
    # the artifact serving at `/` declared `canonical: /amazing-gift-ideas`, a URL that 404s, on an
    # indexable homepage (measured 2026-10-30: artifact 08:57:05, written after the move, still stale).
    #
    # It usually won the race, which is what made it nasty: intermittent, and the page looks right unless
    # you read the canonical. One consistent query per publish is the cheapest honest fix -- this is a
    # background stream handler, not a request path, and the base-table query supports it.
    site = find_site_for_page(sites_repository, tenant_id, seo_identity_page_id, consistent=True)
    # THE SOFT-LOCK's second half (plans/SITE_AS_BUSINESS_IDENTITY.md §P5). A Site over the plan's cap
    # keeps every artifact it has already published -- nothing is deleted and the shop stays open -- but it
    # stops producing NEW ones. Refused as a PublishError, which this pipeline treats as permanent and
    # drops loudly, because no number of retries turns "you are over your plan" into a success.
    _assert_site_within_cap(site, tenant_id, sites_repository, tenant_profiles_repository)
    # A catalog_grid (including a collection-embed) resolves its cards from the Site route map BEFORE offers
    # load, so the referenced offers get bundled by load_render_context (plans/SITE_OBJECT.md §2.5b Slice 2,
    # plans/SITE_COLLECTIONS.md P1). Collections referenced by the page are loaded here.
    collections_by_id = load_page_collections(collections_repository, tenant_id, page)
    # When this page goes live, auto-publish the never-published draft members the tenant selected into any
    # embedded manual collection, so the grid fills itself instead of the tenant hunting each draft down
    # (plans/SITE_COLLECTIONS.md). Denormalizes them onto the in-memory Site first so THIS render includes them.
    if page.get("status") == "published" and pages_repository is not None:
        cascade = cascade_publish_collection_drafts(
            page, collections_by_id, site, pages_repository=pages_repository, now=int(time.time()))
        if cascade["site_changed"] and site and sites_repository is not None:
            try:
                validate_site(site)
                site = sites_repository.put(site)
                _sync_domain_index(site, domains_index_repository)
            except Exception:  # noqa: BLE001 — the parent artifact must publish even if the Site write fails
                pass
    resolve_category_grids(page, site, collections_by_id)
    # AFTER the grids resolve: the count is of what the page will actually show, not what was picked.
    expand_roundup_titles(page, collections_by_id, year=datetime.now(timezone.utc).year)
    offer, products_by_id, services_by_id, offers_by_id = load_render_context(
        page,
        offers_repository=offers_repository,
        products_repository=products_repository,
        services_repository=services_repository,
    )
    # Guard against a stale offer (a landing item pointing at a since-removed price) crashing the render and
    # jamming the publish stream (plans/OFFER_MODEL_REDESIGN.md P4). Prune the primary offer + its map entry.
    events_by_id = _load_events_for_products(
        str(page.get("tenant_id") or ""), products_by_id, events_repository, mode=_page_mode(page))
    offer = _prune_unrenderable_landing_items(offer, products_by_id)
    if offer.get("offer_id"):
        offers_by_id[str(offer["offer_id"])] = offer
    # A page with no Site normally still publishes, falling back to the interim identity -- a checkout page
    # carries its own content, so losing the store's name and its Organization graph degrades it rather than
    # emptying it. A LINK-IN-BIO page is the exception: the Site is not the identity around the content, it IS
    # the content. social_links renders the Site's profiles and the brand mark renders its name, so an
    # unattached one publishes as a blank page under the platform's brand -- UNLESS the page lists its own
    # links, which is the whole point of the page-local override: a creator who never opens the Sites screen
    # still gets a working hub. So the test is not "has a Site", it is "would render nothing", which is the
    # only condition worth refusing over.
    #
    # Enforced HERE and not only in the builder because the builder's preview resolves the Site this page will
    # attach to -- which is exactly what made the failure baffling from the outside (reported 2026-09-10:
    # glyphs in the preview, nothing on the saved page). The preview is right about the page and wrong about
    # the page's situation; this is the line that says so, at the moment it starts to matter.
    # Gated on PUBLISHED, not on every call: this function also runs for a draft save (it always writes the
    # preview artifact), and a draft is allowed to be incomplete -- that is what a draft is for. Refusing here
    # would have made a Social Page unsaveable until its Site existed, which is worse than the bug.
    if (site is None and page.get("status") == "published"
            and composition_key(offer) == "lead_social" and not page_has_own_social_links(page)):
        raise RenderError(
            "This link page has no links on it. Either list them on the page itself, or attach the page to a "
            "Site and it will use the profiles from your Business identity."
        )
    # Denormalize this landing page's offer + product category onto its Site route-map entry (so category
    # pages resolve off the map), then fill any related-products rail from other pages in the same category
    # and bundle their offers. Best-effort — never blocks the artifact publish.
    if site and page.get("offer_id"):
        try:
            category = str(first_offer_product(offer, products_by_id).get("product_category") or "")
            if sites_repository is not None and _denormalize_page_catalog(
                    site, page_id, str(page.get("offer_id") or ""), category, composition_key(offer)):
                validate_site(site)
                site = sites_repository.put(site)
                _sync_domain_index(site, domains_index_repository)
            for related_id in resolve_related_products(page, site, category, page_id):
                if related_id in offers_by_id:
                    continue
                try:
                    offers_by_id[related_id] = _load_offer_bundle(
                        tenant_id, related_id,
                        offers_repository=offers_repository, products_repository=products_repository,
                        services_repository=services_repository, products_by_id=products_by_id, services_by_id=services_by_id,
                    )
                except Exception:
                    pass
        except Exception:
            pass
    # Self-referencing canonical (plans/ON_PAGE_SEO_REQUIREMENTS.md SEO-01). Interim: the published artifact
    # URL where the page actually lives; clean root-domain paths arrive with the Site object.
    page_mode = _page_mode(page)
    published_paths = artifact_paths(tenant_id, page_id, page_slug(page), mode=page_mode)
    canonical_url = public_url(pages_domain, published_paths["published"])
    # Serve the whole inline funnel on the Site's clean host (verified custom domain OR the free platform host):
    # attach the funnel's pages at slugs so the edge resolver can route them, and refresh the denormalized route
    # table. Best-effort — a failure here must never block publishing the artifact itself (plans/SITE_OBJECT.md
    # §2.6, PLATFORM_HOSTNAME_SERVING.md Slice 3).
    if site and sites_repository is not None and site_is_served(site) and page.get("post_checkout"):
        try:
            updated_site, changed = attach_funnel_pages(site, page)
            if changed:
                validate_site(updated_site)
                site = sites_repository.put(updated_site)
                _sync_domain_index(site, domains_index_repository)
        except Exception:
            pass
    checkout = checkout_url or checkout_base_url_for_page(page, offer, environment)
    targets = artifact_targets(
        page,
        environment=environment,
        pages_bucket=pages_bucket,
        preview_bucket=preview_bucket,
        pages_domain=pages_domain,
        preview_domain=preview_domain,
    )

    # Render per target so the robots directive is correct per artifact. Only a published artifact in LIVE
    # Stripe mode, on an eligible Site (verified custom domain + Stripe Connect), on an indexable
    # page_type, gets index,follow; everything on a platform host stays noindex (plans/SITE_OBJECT.md §2.2,
    # TP-08, SEO-02). Eligibility is recomputed on the account.updated webhook and stored on the Site.
    # Said "in production" until 2026-10-23: the deployment stopped being the axis when Stripe mode was
    # decoupled from it, and a live-mode store is a real shop whichever stack renders it.
    page_id = str(page.get("page_id") or "")
    # `seo_identity_page_id` was resolved before the Site lookup above -- page_type, slug, canonical, robots
    # and home_url all flow from it.
    page_type = site_page_type(site, seo_identity_page_id)
    # Canonical + indexing switch to the Site's verified custom domain for any page actually served there —
    # every page with a slug in the Site's route map, at its own slug (homepage at "/", funnel/collection
    # pages at their slugs). Pages not attached to a verified Site keep the interim artifact canonical and
    # stay noindex (plans/SITE_OBJECT.md §2.6).
    page_site_slug = site_page_slug(site, seo_identity_page_id)
    on_custom_domain = bool(site_domain_verified(site) and page_site_slug)
    custom_domain = ((site or {}).get("hosting") or {}).get("custom_domain")
    # The Site's serving origin — a verified custom domain (indexed) or, once wired, the free platform host
    # (navigable, noindex). Drives canonical/og:url AND home_url (the storefront chrome + breadcrumb root), so
    # the two always share an origin — the breadcrumb's home-detection depends on that alignment (Slice 2).
    serving_origin = site_serving_origin(site, page_site_slug)
    canonical_path = "" if page_site_slug in ("", "/") else page_site_slug.lstrip("/")
    page_canonical = f"{serving_origin}/{canonical_path}" if serving_origin else canonical_url
    page_home_url = f"{serving_origin}/" if serving_origin else ""
    # A link hub PREFERS its creator URL, and takes it whole rather than as origin + slug: `jbay.page/maria`
    # IS the page, where `jbay.page/maria/link-bio` would be a slug nobody typed. It stays reachable on the
    # Site's own host -- it is attached there like any other page -- so the canonical is what says which of
    # the two addresses is the real one, and the hub's `home` is itself.
    if creator_serving_enabled() and site:
        creator_url = creator_page_url(site, page_id, creator_hosting_domain())
        if creator_url:
            page_canonical = creator_url
            page_home_url = creator_url
    eligibility = ((site or {}).get("indexing") or {}).get("eligibility") or "blocked"
    site_archived = (site or {}).get("status") == "archived"
    seo_enabled = site_seo_enabled(site)  # Site-level "discover in search" switch; off → force noindex + no crawl

    page_reviews = load_page_reviews(reviews_repository, tenant_id, products_by_id,
                                     str((site or {}).get("site_id") or ""), mode=_page_mode(page))

    bnpl_messaging = _bnpl_messaging_config(stripe_keys_repository, tenant_id, offer)

    # The tenant's own font preference (plans/FONT_SERVICE.md §9). Read HERE, at publish, not per request:
    # a page is a static artifact, so this costs one read when the page is saved and nothing at view time.
    # Optional and failsafe -- a preferences read must never stop a page publishing, and its absence simply
    # leaves the preset in charge, which is what every page did before this was wired up.
    # ONE switch governs both halves of embedding: the catalogue's fonts (fs=true, in the stylesheet the
    # renderer links) and the tenant's own (a data: URI, here). They existed for the same reason -- the
    # cross-origin font fetch that Chromium and Firefox blocked -- so they should not be able to disagree.
    tenant_preferences = load_tenant_preferences(tenant_profiles_repository, tenant_id)
    # The hero identity block renders the OWNER's current name, not the one recorded at signup. Imported
    # inside the function, as the other optional repositories here are, so the module does not pull a table
    # binding it may never use.
    owner_repo = None
    if os.environ.get("USER_PROFILES_TABLE"):
        from stripe_link.repositories.documents import user_profiles_repository

        owner_repo = user_profiles_repository()
    tenant_preferences = attach_owner_display_name(tenant_preferences, owner_repo, tenant_id)
    if FONT_EMBED:
        tenant_preferences = embed_imported_fonts(
            tenant_preferences, s3_client, os.environ.get("FONTS_BUCKET", ""),
        )

    # THE REFUND PROMISE, RESOLVED NOW. Composed from the live tenant default plus any product override
    # and baked into the artifact being rendered -- IN MEMORY ONLY. Nothing is written back to the
    # product table: the author's rule is that nothing alters old data, and the artifact is the snapshot.
    # A class the tenant never set resolves to nothing, and the product's policy is REMOVED so the
    # renderer's existing "no policy, no section" branch does the rest.
    if platform_config_repository is not None:
        try:
            tenant_config = platform_config_repository.get(tenant_id) or {}
            # The guarantees travel the same road for the same reason: generated server-side, baked into
            # the artifact, refreshed at every publish. A wording fix in the module reaches every page
            # without a tenant editing anything.
            resolved_guarantees = buyer_guarantees_module.resolve(tenant_config)
            for section in page.get("sections") or []:
                if isinstance(section, dict) and section.get("type") == "buyer_guarantees":
                    section["guarantees"] = resolved_guarantees
            for product in products_by_id.values():
                resolved = refund_policy_module.resolve(tenant_config=tenant_config, product=product)
                if resolved.get("mode") == "unset":
                    product.pop("refund_policy", None)
                else:
                    product["refund_policy"] = resolved
        except Exception:  # noqa: BLE001 - a page must publish even when settings are unreadable
            # Left exactly as loaded. An unreadable config must not be mistaken for "the tenant set
            # nothing" -- those say opposite things, and the second silently deletes a live promise.
            logger.exception("refund defaults unreadable for %s; leaving policies as stored", tenant_id)

    # CAN THIS OFFER'S SHIPPING BE PRICED? Only `live` and `flat_rate_box` zones read a dimension, so a
    # flat or free store keeps its shipping element whatever is measured -- taking away the one field that
    # collects a postcode is how an order shipped a Large box for $7.83 with $0 collected (2026-10-06).
    # Best-effort: an unreadable config answers True, because the expensive mistake is hiding the element.
    shipping_quotable = True
    shipping_config: dict[str, Any] | None = None
    if shipping_config_repository is not None:
        try:
            # THIS PAGE'S business (plans/SHIPPING_PER_SITE.md §S5), through the `site_id` edge the page
            # already carries -- so a digital-only shop publishes without a postcode field while its
            # sibling that ships keeps one. No extra read: the override rides on the same document.
            shipping_config = config_for_site(shipping_config_repository.get(tenant_id) or {},
                                              str((page or {}).get("site_id") or ""))
            shipping_quotable = shipping_is_quotable(list(products_by_id.values()), shipping_config)
        except Exception:  # noqa: BLE001 - a page must publish even when the shipping config is unreadable
            logger.exception("shipping config unreadable for %s; leaving the element in place", tenant_id)

    # Where checkout adds an add-on's own postage, so the cart drawer names it only where it is charged.
    addon_postage_rule = None
    if shipping_config is not None:
        try:
            addon_postage_rule = order_bumps.postage_rule(
                offer, shipping_config,
                kinds=order_bumps.postage_kinds(products_by_id.values()))
        except Exception:  # noqa: BLE001 - a page must publish; without the rule the note is shown, as checkout charges it with no zones
            logger.exception("add-on postage rule unreadable for %s", tenant_id)

    # The tenant's services SITE-WIDE, for the Organization's hasOfferCatalog. A separate read from
    # `services_by_id` on purpose: that map holds only the services this page's offers reference, so a
    # catalog built from it would claim a different set of services on every page of the same Site.
    # Best-effort — the catalog is a bonus signal, and a page must still publish without it.
    service_catalog: list[dict[str, Any]] = []
    if services_repository is not None:
        try:
            service_catalog = services_repository.list_for_tenant(tenant_id)
        except Exception:  # noqa: BLE001 - never block a publish on an optional structured-data signal
            logger.exception("service catalog unreadable for %s; publishing without hasOfferCatalog", tenant_id)

    def _render(robots: str, kind: str = "") -> str:
        return render_page(
            page, offer, products_by_id, checkout_url=checkout, api_base_url=api_base_url,
            services_by_id=services_by_id, offers_by_id=offers_by_id, canonical_url=page_canonical,
            robots=robots, site=site, page_type=page_type, reviews=page_reviews, home_url=page_home_url,
            bnpl_messaging=bnpl_messaging, preferences=tenant_preferences,
            events_by_id=events_by_id, kind=kind, shipping_quotable=shipping_quotable,
            service_catalog=service_catalog, addon_postage_rule=addon_postage_rule,
        )

    artifacts = []
    indexable_words = None
    published_robots = ""
    for target in targets:
        # The page's STRIPE MODE decides, not the platform stack. A live-mode store on a verified custom
        # domain is a real shop whether sandbox or prod renders it; a test-mode page is test data either
        # way. The test-mode override that used to be applied on the next line is inside the directive now,
        # so one function answers "may search engines see this?" (author, 2026-10-23).
        robots = page_robots_directive(
            kind=target["kind"], mode=page_mode, eligibility=eligibility,
            page_type=page_type, on_custom_domain=on_custom_domain, site_archived=site_archived,
            seo_enabled=seo_enabled,
        )
        # A bridge page is never indexable either, whatever the Site's eligibility (plans/LEAD_GEN_PAGES.md §5).
        # It exists to send the visitor elsewhere, which is the thin doorway shape search engines penalise, and
        # it carries no content of its own to rank. A rule with no tenant override, deliberately: every other
        # robots input here is a condition the tenant can eventually satisfy, and this one never becomes true.
        if composition_forbids_indexing(offer):
            robots = NOINDEX_ROBOTS
        html = _render(robots, target["kind"])
        # Thin-content gate (SEO-08): an otherwise-indexable page with too little unique body text is demoted
        # to noindex,follow so a doorway-thin page can't drag the whole Site's ranking down. Body text is
        # robots-invariant, so measure once and re-render only the rare indexable+thin artifact.
        if robots == INDEXABLE_ROBOTS:
            if indexable_words is None:
                indexable_words = indexable_word_count(html)
            if indexable_words < THIN_CONTENT_MIN_WORDS:
                robots = NOINDEX_FOLLOW_ROBOTS
                html = _render(robots, target["kind"])
        if target["kind"] == "published":
            published_robots = robots
        # HOW FAR AHEAD THIS PAGE KNOWS ITS SESSIONS, stamped on the published artifact so the sweep can
        # tell when to ask for a new render and whether the last one it asked for happened (§7.2, §7.3).
        horizon = baked_until(events_by_id) if target["kind"] == "published" else 0
        s3_client.put_object(
            Bucket=target["bucket"],
            Key=target["key"],
            Body=html.encode("utf-8"),
            ContentType="text/html; charset=utf-8",
            CacheControl=target["cache_control"],
            **({"Metadata": {"baked-until": str(horizon)}} if horizon else {}),
        )
        artifacts.append({
            "kind": target["kind"],
            "bucket": target["bucket"],
            "key": target["key"],
            "url": target["url"],
        })

    # Sale / Flash-Sale context views (plans/SALES_FUNNELS.md P1c): render each enabled context once and write
    # it as a sibling artifact — always noindex (it is duplicate content of "/"). The PREVIEW context artifact
    # is written on every save so {stage}-test.juniorbay.com/preview/{code}/sale works for drafts too (Phase B); the
    # PUBLISHED context artifact is written only when the page is published. On a verified custom domain root
    # page, attach the reserved /sale //flash-sale slugs so the resolver routes them.
    for ctx in context_view_contexts(page):
        ctx_html = render_page(
            page, offer, products_by_id, checkout_url=checkout, api_base_url=api_base_url,
            services_by_id=services_by_id, offers_by_id=offers_by_id, canonical_url=page_canonical,
            robots=NOINDEX_ROBOTS, site=site, page_type=page_type, reviews=page_reviews, price_context=ctx,
            home_url=page_home_url, bnpl_messaging=bnpl_messaging, service_catalog=service_catalog,
        )
        if preview_bucket:
            pv_key = artifact_paths(tenant_id, page_id, context=ctx, mode=page_mode)["preview"]
            s3_client.put_object(
                Bucket=preview_bucket, Key=pv_key, Body=ctx_html.encode("utf-8"),
                ContentType="text/html; charset=utf-8", CacheControl="no-cache, no-store, must-revalidate",
            )
            artifacts.append({"kind": f"preview:{ctx}", "bucket": preview_bucket, "key": pv_key, "url": public_url(preview_domain, pv_key)})
        if page.get("status") == "published" and pages_bucket:
            ctx_key = artifact_paths(tenant_id, page_id, context=ctx, mode=page_mode)["published"]
            s3_client.put_object(
                Bucket=pages_bucket, Key=ctx_key, Body=ctx_html.encode("utf-8"),
                ContentType="text/html; charset=utf-8", CacheControl=PUBLISHED_PAGE_CACHE_CONTROL,
            )
            artifacts.append({"kind": f"published:{ctx}", "bucket": pages_bucket, "key": ctx_key, "url": public_url(pages_domain, ctx_key)})

    # Post-purchase upsell screens (plans/OFFER_MODEL_REDESIGN.md §6, P3.2b): each upsell in the offer's plan
    # is rendered as a Universal Bundle artifact (synthetic page + single-item offer at the upsell price,
    # inheriting this page's theme) so the sequence-indexed post-checkout router can serve it at
    # {page_id}__upsell_{n}. Always noindex — a funnel step is never an organic entry point. Empty for any
    # offer without upsell-context prices, so this is a no-op for ordinary pages.
    def _write_funnel_artifact(fp_page_id: str, fp_html: str, kind: str) -> None:
        if preview_bucket:
            pv_key = artifact_paths(tenant_id, fp_page_id, mode=page_mode)["preview"]
            s3_client.put_object(
                Bucket=preview_bucket, Key=pv_key, Body=fp_html.encode("utf-8"),
                ContentType="text/html; charset=utf-8", CacheControl="no-cache, no-store, must-revalidate",
            )
            artifacts.append({"kind": f"preview:{kind}", "bucket": preview_bucket, "key": pv_key, "url": public_url(preview_domain, pv_key)})
        if page.get("status") == "published" and pages_bucket:
            pub_key = artifact_paths(tenant_id, fp_page_id, mode=page_mode)["published"]
            s3_client.put_object(
                Bucket=pages_bucket, Key=pub_key, Body=fp_html.encode("utf-8"),
                ContentType="text/html; charset=utf-8", CacheControl=PUBLISHED_PAGE_CACHE_CONTROL,
            )
            artifacts.append({"kind": f"published:{kind}", "bucket": pages_bucket, "key": pub_key, "url": public_url(pages_domain, pub_key)})

    scaffold = upsell_scaffold(page)
    plan = post_purchase_plan(offer, products_by_id)
    upsell_entries = plan["upsells"]
    if plan["strategy"] == "carousel":
        # Carousel mode (>= MAX_SEQUENTIAL_UPSELLS upsells, §6): ONE grid of ALL upsells at {page_id}__upsell_
        # carousel — never the per-sequence pages — plus, when any upsell product carries a downsell price, ONE
        # downsell carousel at {page_id}__downsell_carousel. The self-contained section needs no product map.
        uc_page, uc_offer = synthesize_upsell_carousel_page(
            plan, source_page=page, source_offer=offer, scaffold=scaffold,
        )
        uc_html = render_page(
            uc_page, uc_offer, {}, checkout_url=checkout, api_base_url=api_base_url,
            robots=NOINDEX_ROBOTS, site=site, page_type="funnel_step",
        )
        _write_funnel_artifact(str(uc_page["page_id"]), uc_html, "upsell_carousel")
        downsell_carousel = synthesize_downsell_carousel_page(
            plan, source_page=page, source_offer=offer, scaffold=scaffold,
        )
        if downsell_carousel:
            dc_page, dc_offer = downsell_carousel
            dc_html = render_page(
                dc_page, dc_offer, {}, checkout_url=checkout, api_base_url=api_base_url,
                robots=NOINDEX_ROBOTS, site=site, page_type="funnel_step",
            )
            _write_funnel_artifact(str(dc_page["page_id"]), dc_html, "downsell_carousel")
    else:
        for entry in upsell_entries:
            up_page, up_offer = synthesize_upsell_page(
                entry, source_page=page, source_offer=offer, scaffold=scaffold,
            )
            up_html = render_page(
                up_page, up_offer, {entry["product_id"]: entry["product"]},
                selected_prices={entry["product_id"]: entry["price_id"]},
                checkout_url=checkout, api_base_url=api_base_url,
                robots=NOINDEX_ROBOTS, site=site, page_type="funnel_step",
                # The upsell product's own reviews surface on its page too (Phase 1b); page_reviews already
                # covers every offer product (it's loaded from products_by_id, which includes the funnel ones).
                reviews=page_reviews,
            )
            _write_funnel_artifact(str(up_page["page_id"]), up_html, f"upsell_{entry['sequence']}")

    # The Extras step (plans/ORDER_BUMP_PLATFORM_FEE.md B1.15): the offer's add-ons on a page of their own,
    # between Buy Now and Stripe Checkout, generated from the existing configuration. Noindex like every
    # funnel step. An offer that no longer has add-ons loses the page, so a stale one cannot keep selling
    # them; the router already sends that buyer straight to checkout.
    extras = synthesize_extras_page(source_page=page, source_offer=offer, products_by_id=products_by_id,
                                    shipping_config=shipping_config) if offer else None
    if extras:
        ex_page, ex_offer = extras
        ex_html = render_page(
            ex_page, ex_offer, {}, checkout_url=checkout, api_base_url=api_base_url,
            robots=NOINDEX_ROBOTS, site=site, page_type="funnel_step",
        )
        _write_funnel_artifact(str(ex_page["page_id"]), ex_html, EXTRAS_SUFFIX)
    else:
        stale = artifact_paths(tenant_id, f"{page_id}__{EXTRAS_SUFFIX}", mode=page_mode)
        for bucket, key in ((preview_bucket, stale["preview"]), (pages_bucket, stale["published"])):
            if bucket:
                try:
                    s3_client.delete_object(Bucket=bucket, Key=key)
                except Exception:  # noqa: BLE001 - stale-artifact cleanup must never block the publish
                    pass

    # A funnel needs a terminus: synthesize the thank-you screen (Universal Bundle, no price) so every path
    # through the funnel lands on a real "Thank you" at {page_id}__thank_you instead of the landing page.
    # P3.5 makes its copy editable.
    #
    # Written for EVERY published page, not only one with upsells. It was gated on `upsell_entries` until
    # 2026-10-08, which meant an offer with a thank-you configured and no upsells rendered nothing, and its
    # buyer was bounced to `?checkout=success` at the end of a real purchase -- while the builder's Purchase
    # Flow said "ALWAYS -> Thank-you page" and its Live Preview showed the screen. The builder was promising
    # something publish never produced, and only a live sale revealed it. The artifact is small, noindex, and
    # unreachable unless the router sends someone to it, so there is nothing to gain by withholding it.
    ty_page, ty_offer = synthesize_thank_you_page(
        page, offer, ships_physical=_products_ship_physical(products_by_id),
        delivers_file=_products_deliver_file(products_by_id))
    ty_html = render_page(
        ty_page, ty_offer, {}, checkout_url=checkout, api_base_url=api_base_url,
        robots=NOINDEX_ROBOTS, site=site, page_type="thank_you",
    )
    _write_funnel_artifact(str(ty_page["page_id"]), ty_html, "thank_you")

    # Remove stale context artifacts for contexts that are no longer enabled (e.g. Sale toggled off) so
    # /sale //flash-sale stop serving. Best-effort — a delete of a missing key is a harmless no-op.
    enabled_ctx = set(context_view_contexts(page))
    for ctx in ("sale", "flash_sale"):
        if ctx in enabled_ctx:
            continue
        stale = artifact_paths(tenant_id, page_id, context=ctx, mode=page_mode)
        for bucket, key in ((preview_bucket, stale["preview"]), (pages_bucket, stale["published"])):
            if not bucket:
                continue
            try:
                s3_client.delete_object(Bucket=bucket, Key=key)
            except Exception:  # noqa: BLE001 - stale-artifact cleanup must never block the publish
                pass

    if site and sites_repository is not None:
        # Record what the SITEMAP needs about this page, before the crawl files below are written from it
        # (P5). Here rather than beside the other denormalization further up, because `published_robots` is
        # the artifact's FINAL directive and is only known once the HTML exists -- the thin-content
        # demotion counts rendered words.
        #
        # In its OWN try, not folded into the one below. That one swallows everything so a route-attach
        # failure cannot block the publish, so anything sharing it inherits a silent failure AND takes the
        # rest of the block down with it -- a bad Site write here would have skipped `_sync_domain_index`
        # and left the edge resolver stale, with nothing said. See [[feedback-one-guess-hides-the-cause]].
        try:
            crawl_facts = _denormalize_page_crawl(
                site, page_id,
                indexable=published_robots == INDEXABLE_ROBOTS,
                lastmod=int(page.get("updated_at") or page.get("published_at") or 0),
                image_urls=_homepage_image_urls(offer, products_by_id),
            )
            if crawl_facts:
                # A TARGETED update, not put(site). Verifying a domain republishes every page at once, and
                # a whole-document write restores each sibling's flag from the copy this invocation read a
                # second ago -- which is how two indexable pages came to be stored as noindex while their
                # artifacts and the sitemap were both correct (shop.coderbay.net, 2026-10-23).
                sites_repository.update_route_crawl_facts(
                    str(page.get("tenant_id") or ""), str(site.get("site_id") or ""), crawl_facts)
        except Exception:  # noqa: BLE001 - a sitemap fact is never worth failing a publish over
            logger.exception("sitemap denormalization failed for page %s", page_id)
        try:
            if serving_origin:
                updated_site, changed_ctx = attach_context_view_slugs(site, page)
                # Post-purchase funnel slugs (/upsell //downsell //thank-you) so the funnel stays on the serving
                # host (custom domain or platform host); derived from the offer's plan, retired when the funnel
                # goes away (P2b, PLATFORM_HOSTNAME_SERVING.md Slice 3).
                updated_site, changed_funnel = attach_funnel_slugs(updated_site, page, offer, products_by_id)
                if changed_ctx or changed_funnel:
                    validate_site(updated_site)
                    site = sites_repository.put(updated_site)
            # Always refresh the denormalized domain-index record(s) — the custom domain (if any) AND the free
            # platform hostname — so the edge resolver reflects the Site's current routes on EVERY publish, not
            # only when a slug was newly attached. Without this, re-publishing a page whose slugs were already
            # attached never (re)writes the platform-host record, so {label}.<hosting-domain> stays unresolvable
            # (plans/PLATFORM_HOSTNAME_SERVING.md). Idempotent; the custom record stays inactive until verified.
            _sync_domain_index(site, domains_index_repository)
        except Exception:  # noqa: BLE001 - route attach/sync must never block the artifact publish
            pass

    # Per-Site crawl files (SEO-14/15): when the served homepage on a verified custom domain publishes, write
    # robots.txt / sitemap.xml / {indexnow_key}.txt next to it (keyed under the homepage page_id so the
    # path-aware resolver can serve them at the domain root) and ping IndexNow with the changed URL.
    crawl = {}
    # LIVE MODE, not the prod stack (author, 2026-10-23). A sandbox Site running in live mode on a verified
    # custom domain gets its robots.txt and sitemap.xml like any other; a test-mode Site gets none,
    # wherever it runs. Before the mode decoupling those were the same condition, and reading
    # `environment == "prod"` as "this is the real one" is the confusion that outlived it.
    if page_mode == "live" and on_custom_domain and custom_domain:
        # Under the SITE'S ROOT page, which is where custom_domains_resolve serves /sitemap.xml and
        # /robots.txt from. Passing the publishing page's own id wrote all three files to a prefix nothing
        # reads, so publishing anything but the homepage left the live sitemap untouched (P5). Falls back to
        # this page when the Site has no root yet -- then this page IS what the domain will serve.
        crawl_page_id = site_homepage_page_id(site) or page_id
        crawl = publish_site_crawl_files(
            site=site, homepage_page_id=crawl_page_id, custom_domain=custom_domain, page=page,
            image_urls=_homepage_image_urls(offer, products_by_id), s3_client=s3_client, pages_bucket=pages_bucket,
            homepage_indexable=published_robots == INDEXABLE_ROBOTS,
        )

    invalidation = invalidate_published_artifact(
        artifacts,
        cloudfront_client=cloudfront_client,
        distribution_id=pages_distribution_id,
        page_id=str(page.get("page_id") or ""),
    )

    return {
        "page_id": page.get("page_id"),
        "tenant_id": page.get("tenant_id"),
        "status": page.get("status"),
        "artifacts": artifacts,
        "invalidation": invalidation,
        "crawl": crawl,
    }


def render_funnel_step_html(
    step: str,
    page: dict[str, Any],
    offer: dict[str, Any],
    products_by_id: dict[str, dict[str, Any]],
    *,
    checkout_url: str | None = None,
    api_base_url: str = "",
    site: dict[str, Any] | None = None,
    reviews: list[dict[str, Any]] | None = None,
) -> str:
    """Render ONE post-purchase funnel step to HTML for the dashboard Live Preview (SALES_FUNNELS.md P3.5).

    `step` is 'thank_you', 'upsell:N' (the Nth sequential upsell, 0-based), 'upsell_carousel', or
    'downsell_carousel'. This MIRRORS the publish-time synthesis in publish_page_document — same synthesize_*
    calls, same render_page args — so the preview is byte-identical to the published funnel page (one renderer).
    It only renders; it never writes artifacts. Raises RenderError for an unknown or unavailable step."""
    scaffold = upsell_scaffold(page)
    # Reviews for the upsell product surface on its page too (Phase 1b) — the reviews list is keyed by product,
    # so render_reviews_block shows only the upsell product's; the thank-you page (no product) ignores it.
    common = dict(checkout_url=checkout_url, api_base_url=api_base_url, robots=NOINDEX_ROBOTS, site=site, reviews=reviews)
    if step == "thank_you":
        # `preview=True`: the Live Preview has no order behind a session_id, so the shipping element shows
        # a marked example date instead of trying to fetch one.
        ty_page, ty_offer = synthesize_thank_you_page(
            page, offer, preview=True, ships_physical=_products_ship_physical(products_by_id),
            delivers_file=_products_deliver_file(products_by_id))
        return render_page(ty_page, ty_offer, {}, page_type="thank_you", **common)
    plan = post_purchase_plan(offer, products_by_id)
    if step == "upsell_carousel" or (step.startswith("upsell:") and plan["strategy"] == "carousel"):
        # More than MAX_SEQUENTIAL_UPSELLS upsells render as ONE grid — there are no per-index upsell pages.
        uc_page, uc_offer = synthesize_upsell_carousel_page(plan, source_page=page, source_offer=offer, scaffold=scaffold)
        return render_page(uc_page, uc_offer, {}, page_type="funnel_step", **common)
    if step == "downsell_carousel":
        result = synthesize_downsell_carousel_page(plan, source_page=page, source_offer=offer, scaffold=scaffold)
        if not result:
            raise RenderError("This funnel has no downsell carousel.")
        dc_page, dc_offer = result
        return render_page(dc_page, dc_offer, {}, page_type="funnel_step", **common)
    if step.startswith("upsell:"):
        try:
            index = int(step.split(":", 1)[1])
        except ValueError as exc:
            raise RenderError(f"Invalid funnel step '{step}'.") from exc
        entries = plan["upsells"]
        if not (0 <= index < len(entries)):
            raise RenderError(f"Upsell step {index} is out of range.")
        entry = entries[index]
        up_page, up_offer = synthesize_upsell_page(entry, source_page=page, source_offer=offer, scaffold=scaffold)
        return render_page(
            up_page, up_offer, {entry["product_id"]: entry["product"]},
            selected_prices={entry["product_id"]: entry["price_id"]}, page_type="funnel_step", **common,
        )
    raise RenderError(f"Unknown funnel step '{step}'.")


def _homepage_image_urls(offer: dict[str, Any], products_by_id: dict[str, dict[str, Any]]) -> list[str]:
    from stripe_link.runtime.html import first_offer_product, seo_image_url

    product = first_offer_product(offer, products_by_id) or {}
    return [seo_image_url(image) for image in (product.get("images") or []) if image][:5]


def publish_site_crawl_files(*, site, homepage_page_id, custom_domain, page, image_urls, s3_client, pages_bucket, indexnow_opener=None, homepage_indexable=True):
    """Generate + write the Site's crawl files under the homepage artifact key, and submit the page that just
    published to IndexNow. Best-effort on the IndexNow ping — never fail a publish on it.

    THE SITEMAP COVERS THE WHOLE SITE. It held exactly one URL, the homepage, for as long as a Site could
    only serve one page; so a tenant with a storefront, three category pages, an about page and a dozen
    product pages advertised one of them, and the other sixteen were discoverable only by a crawler
    following links (plans/OFFERLESS_PAGES_IN_BUILDER.md P5). The rest come from the Site's own route map,
    via the `indexable`/`lastmod`/`images` facts each page's publish records on its entry — see
    `_denormalize_page_crawl` for why they are stored rather than recomputed.

    `homepage_page_id` must be the page the RESOLVER serves these files from, which is the Site's root page
    (custom_domains_resolve maps /sitemap.xml to `{target_page_id}/sitemap.xml`). It used to be passed the
    page currently publishing, so publishing anything other than the homepage wrote all three files under a
    prefix nothing reads — which did not matter while the sitemap only ever described the homepage, and
    matters completely now that publishing a product page is supposed to add it.
    """
    from stripe_link.domain.sitemap import robots_txt, sitemap_xml

    # An archived Site — or a Site whose tenant turned search visibility OFF (seo_enabled False) — drops its whole
    # domain from crawling: empty sitemap + disallow-all robots (paired with the noindex meta re-rendered onto
    # each page). No IndexNow ping either.
    suppress = (site or {}).get("status") == "archived" or not site_seo_enabled(site)
    root = f"https://{custom_domain}/"
    page_id = str(page.get("page_id") or "")
    page_slug = site_page_slug(site, page_id)
    page_url = root if page_slug in ("", "/") else f"{root}{page_slug.lstrip('/')}"

    entries = [] if suppress else site_sitemap_entries(site, custom_domain)
    # The page that just published is the one page whose answer we hold live, so it overrides whatever its
    # route entry says. `homepage_indexable` is the artifact's FINAL directive rather than a re-derivation,
    # so every reason it can be noindex counts automatically: a bridge page (plans/LEAD_GEN_PAGES.md §5), a
    # test-mode page, or one the thin-content gate demoted. The denormalized flag is written in the same
    # breath, so this only matters for the ordering of a single publish — but getting it from the artifact
    # means a sitemap is never one publish behind the page it describes.
    if not suppress:
        entries = [item for item in entries if item["loc"] != page_url]
        if homepage_indexable:
            live: dict[str, Any] = {"loc": page_url}
            lastmod = page.get("updated_at") or page.get("published_at")
            if lastmod:
                live["lastmod"] = lastmod
            images = [url for url in image_urls if url][:_SITEMAP_IMAGES_PER_PAGE]
            if images:
                live["images"] = images
            entries.append(live)
        entries.sort(key=lambda item: (item["loc"] != root, item["loc"]))

    sitemap = sitemap_xml(entries)
    robots = robots_txt(f"https://{custom_domain}/sitemap.xml", allow=not suppress)
    prefix = f"{homepage_page_id}/"
    cache = "public, max-age=300"
    s3_client.put_object(Bucket=pages_bucket, Key=prefix + "sitemap.xml", Body=sitemap.encode("utf-8"),
                         ContentType="application/xml; charset=utf-8", CacheControl=cache)
    s3_client.put_object(Bucket=pages_bucket, Key=prefix + "robots.txt", Body=robots.encode("utf-8"),
                         ContentType="text/plain; charset=utf-8", CacheControl=cache)
    key = str(((site or {}).get("seo") or {}).get("indexnow_key") or "").strip()
    listable = not suppress and homepage_indexable
    if key and listable:
        s3_client.put_object(Bucket=pages_bucket, Key=prefix + f"{key}.txt", Body=key.encode("utf-8"),
                             ContentType="text/plain; charset=utf-8", CacheControl=cache)
        # Submit THE PAGE THAT CHANGED, not the root. Pinging the homepage because a product page published
        # tells the crawler to re-fetch the one URL that did not change, and says nothing about the one that
        # did — the whole point of IndexNow.
        submit_indexnow(custom_domain, key, [page_url], opener=indexnow_opener)
    return {"root": root, "sitemap": root + "sitemap.xml", "urls": len(entries),
            "indexnow_submitted": bool(key) and listable, "indexnow_url": page_url if (key and listable) else ""}


def submit_indexnow(host: str, key: str, urls: list[str], *, opener=None) -> bool:
    from urllib.request import Request, urlopen

    from stripe_link.domain.sitemap import INDEXNOW_ENDPOINT, indexnow_body

    if not host or not key or not urls:
        return False
    body = json.dumps(indexnow_body(host, key, urls)).encode("utf-8")
    request = Request(INDEXNOW_ENDPOINT, data=body, headers={"Content-Type": "application/json; charset=utf-8"}, method="POST")
    try:
        with (opener or urlopen)(request, timeout=10) as response:
            response.read()
        return True
    except Exception:
        return False


def delete_page_artifacts(
    page: dict[str, Any],
    *,
    s3_client: Any,
    pages_bucket: str,
    preview_bucket: str,
    cloudfront_client: Any | None = None,
    pages_distribution_id: str = "",
) -> dict[str, Any]:
    page = strip_document_keys(page)
    tenant_id = str(page.get("tenant_id") or "").strip()
    page_id = str(page.get("page_id") or "").strip()
    slug = page_slug(page)
    if not tenant_id or not page_id:
        raise PublishError("Page tenant_id and page_id are required for artifact deletion.")
    paths = artifact_paths(tenant_id, page_id, slug, mode=_page_mode(page))
    targets = [
        {"kind": "preview", "bucket": preview_bucket, "key": paths["preview"]},
        {"kind": "page", "bucket": pages_bucket, "key": paths["published"]},
    ]
    deleted = []
    for target in targets:
        if not target.get("bucket"):
            continue
        s3_client.delete_object(Bucket=target["bucket"], Key=target["key"])
        deleted.append(target)

    invalidation = invalidate_path(
        paths["published"],
        cloudfront_client=cloudfront_client,
        distribution_id=pages_distribution_id,
        caller_reference=f"{page_id}:delete:{int(time.time() * 1000)}",
    )
    return {
        "page_id": page_id,
        "tenant_id": tenant_id,
        "artifacts": deleted,
        "invalidation": invalidation,
    }


def invalidate_published_artifact(
    artifacts: list[dict[str, str]],
    *,
    cloudfront_client: Any | None,
    distribution_id: str,
    page_id: str,
) -> dict[str, Any] | None:
    if not cloudfront_client or not distribution_id:
        return None

    published = next((artifact for artifact in artifacts if artifact.get("kind") == "published"), None)
    if not published:
        return None

    return invalidate_path(
        published["key"],
        cloudfront_client=cloudfront_client,
        distribution_id=distribution_id,
        caller_reference=f"{page_id}:publish:{int(time.time() * 1000)}",
    )


def invalidate_path(
    key: str,
    *,
    cloudfront_client: Any | None,
    distribution_id: str,
    caller_reference: str,
) -> dict[str, Any] | None:
    if not cloudfront_client or not distribution_id:
        return None

    path = cloudfront_path(key)
    response = cloudfront_client.create_invalidation(
        DistributionId=distribution_id,
        InvalidationBatch={
            "Paths": {
                "Quantity": 1,
                "Items": [path],
            },
            "CallerReference": caller_reference,
        },
    )
    return {
        "distribution_id": distribution_id,
        "paths": [path],
        "id": ((response or {}).get("Invalidation") or {}).get("Id"),
    }


def manifest_json(result: dict[str, Any]) -> str:
    return json.dumps(result, sort_keys=True)
