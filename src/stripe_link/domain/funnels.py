import re
from typing import Any

from stripe_link.domain.opportunities import opportunities_from_offer


class FunnelError(ValueError):
    pass


# Slugs the sales funnel owns — tenants may never assign a page to these manually (plans/SALES_FUNNELS.md).
# "/" is the sales page; the others are funnel views/steps the builder auto-provisions.
RESERVED_SITE_SLUGS = frozenset({"/", "/sale", "/flash-sale", "/upsell", "/downsell", "/thank-you", "/extras"})


def is_reserved_slug(slug: str) -> bool:
    """True when `slug` is a funnel-reserved route. Expects a canonical slug (lowercased, no trailing slash),
    e.g. the output of normalize_route_path."""
    return str(slug or "").strip().lower() in RESERVED_SITE_SLUGS


_SLUG_SEGMENT_RE = re.compile(r"[^a-z0-9]+")


def funnel_step_slug(step_id: str) -> str:
    """A Site route slug derived from a funnel step_id: lowercased, non-alphanumerics folded to hyphens
    ("upsell_1" -> "/upsell-1"). Empty string when nothing usable remains."""
    segment = _SLUG_SEGMENT_RE.sub("-", str(step_id or "").lower()).strip("-")
    return f"/{segment}" if segment else ""


def offer_product_ids(offer: dict[str, Any]) -> list[str]:
    """Every product the offer references, in the offer's own order, deduped.

    This is the part that genuinely belongs to the OFFER: which products participate. What each product
    then DOES (landing item, order bump, upsell, downsell) belongs to the product's pricing contexts.
    """
    seen: set[str] = set()
    ids: list[str] = []
    for opp in opportunities_from_offer(offer):
        product_id = str(opp.get("product_id") or "")
        if product_id and product_id not in seen:
            seen.add(product_id)
            ids.append(product_id)
    return ids


def funnel_context_items(offer: dict[str, Any], products_by_id: dict[str, dict[str, Any]], context: str) -> list[dict[str, Any]]:
    """The offer's products that have a price in `context` (upsell/downsell/order_bump), in offer order.

    DERIVED from product pricing, not read from the offer's stored `placement.surface`
    (plans/OFFER_MODEL_REDESIGN.md §6: "every role is inferred from each product's pricing context").

    This used to filter the stored opportunities by their recorded surface, which made the model
    half-derived and asymmetric: DELETING an upsell price took effect immediately (the stored opportunity
    stopped resolving), while ADDING one did nothing until the tenant re-saved every offer containing that
    product. The offer was caching a query — "which of my products have an upsell price" — that nothing
    invalidated. Deriving it removes the staleness class rather than managing it; nothing is lost, because
    a role is a property of the product's pricing and is not configurable per offer.

    Only the FIRST price in a context is used per product; extra ones are ignored (the builder warns).
    A product with no price in `context` simply is not one, so a funnel only ever presents charges that
    actually exist. Returns [{product_id, price_id, product, price}].
    """
    items: list[dict[str, Any]] = []
    for product_id in offer_product_ids(offer):
        product = products_by_id.get(product_id)
        if not product:
            continue
        price = next(
            (p for p in (product.get("prices") or []) if str(p.get("context") or "standard") == context),
            None,
        )
        if price:
            items.append({
                "product_id": product_id,
                "price_id": str(price.get("price_id") or ""),
                "product": product,
                "price": price,
            })
    return items


# The customer-facing cap on serialized upsell screens: <= this many upsell slots render one-at-a-time
# (sequence); more than this render as a single carousel of ALL upsells (plans/OFFER_MODEL_REDESIGN.md §6).
# Mirrored by the dashboard (Offers.vue MAX_SEQUENTIAL_UPSELLS) so the editor's funnel preview agrees.
MAX_SEQUENTIAL_UPSELLS = 3


def post_purchase_plan(
    offer: dict[str, Any], products_by_id: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """The offer's post-purchase experience, DERIVED from its upsell opportunities (plans/OFFER_MODEL_REDESIGN.md
    §6). This is the single source of truth the sequencer, the renderer, and the one-click charge all obey.

    Returns {"strategy": "sequence"|"carousel", "upsells": [entry, ...]} where each entry is
    {"sequence", "product_id", "price_id", "product", "price", "downsell"}. `sequence` is 1-based and is the
    idempotency key `process_upsell` charges under. `downsell` is the SAME product's downsell-context price
    (the in-place second-chance shown when that upsell is declined) or None — paired by product_id, so a
    downsell-only product is never surfaced (the documented gap). `strategy` is `carousel` when there are more
    than MAX_SEQUENTIAL_UPSELLS upsells (all shown at once), else `sequence` (one at a time). No upsells ->
    {"strategy": "sequence", "upsells": []}.
    """
    downsells_by_product = {
        item["product_id"]: item
        for item in funnel_context_items(offer, products_by_id, "downsell")
    }
    upsells: list[dict[str, Any]] = []
    for index, item in enumerate(funnel_context_items(offer, products_by_id, "upsell"), start=1):
        downsell = downsells_by_product.get(item["product_id"])
        upsells.append({
            "sequence": index,
            "product_id": item["product_id"],
            "price_id": item["price_id"],
            "product": item["product"],
            "price": item["price"],
            "downsell": {
                "price_id": downsell["price_id"], "price": downsell["price"], "product": downsell["product"],
            } if downsell else None,
        })
    strategy = "carousel" if len(upsells) > MAX_SEQUENTIAL_UPSELLS else "sequence"
    return {"strategy": strategy, "upsells": upsells}


# The price context that makes a product the thing offered right after a free registration
# (plans/POST_REGISTRATION_OFFER.md). A context rather than a stored flag, for the same reason every other
# funnel role is one: deleting the price must retire the offer immediately, and adding one must not wait for
# every offer holding that product to be re-saved.
POST_REGISTRATION_CONTEXT = "post_registration"


def post_registration_offer(
    offer: dict[str, Any], products_by_id: dict[str, dict[str, Any]]
) -> dict[str, Any] | None:
    """The ONE paid thing shown the instant a free registration succeeds, or None.

    Derived exactly as every other funnel role is: a product participating in this offer that carries a
    price in the `post_registration` context. Returns {product_id, price_id, product, price}.

    **Why this can never be one-click charged.** `post_purchase_plan` feeds the one-click charge, and it
    selects on the `upsell`/`downsell` contexts; `process_upsell` independently refuses anything outside
    `allowed_price_contexts = ["upsell", "downsell"]`. A `post_registration` price is therefore invisible to
    both. That is deliberate and load-bearing: at this moment the visitor has given an email address and
    nothing else, so there is no PaymentIntent to charge again and the only correct route is a normal
    Checkout session. Two independent allowlists keep it that way; `tests/test_post_registration_offer.py`
    holds both, because a guarantee nothing asserts is a guarantee nobody notices breaking.

    **One, not a sequence.** The upsell stage earns its sequencing from a buyer who has already paid. A
    visitor who has only just handed over an email has spent no money and owes no attention; a second and
    third ask here reads as a toll gate. `placement.surface` already allows `downsell`, so a later
    second-chance needs no model change -- it is left out because nobody has asked for it.
    """
    items = funnel_context_items(offer, products_by_id, POST_REGISTRATION_CONTEXT)
    return items[0] if items else None


# How the after-registration offer is illustrated (`offer.presentation.post_registration.image`). The
# setting is the OFFER's: the same product can sit behind several offers, and whether a picture helps is a
# question about this offer's moment, not about the product.
POST_REGISTRATION_IMAGE_SOURCES = {"none", "product", "custom"}


def post_registration_image(offer: dict[str, Any], found: dict[str, Any] | None) -> str:
    """The image URL the after-registration offer shows, or "" for a text-only offer.

    * ``product`` — the product's own picture (the price's image, else the product's first). This is also
      what an offer saved before the setting existed means, because that is what those offers showed.
    * ``custom`` — the offer's own ``image_url``. A custom choice with no URL is text-only: falling back to
      the product picture would show something the tenant replaced.
    * ``none`` — no image.
    """
    presentation = offer.get("presentation") if isinstance(offer, dict) else None
    setting = (presentation or {}).get("post_registration") if isinstance(presentation, dict) else None
    setting = setting if isinstance(setting, dict) else {}
    source = str(setting.get("image") or "product")
    if source == "custom":
        return str(setting.get("image_url") or "").strip()
    if source != "product" or not found:
        return ""
    price = found.get("price") or {}
    product = found.get("product") or {}
    return str(price.get("image_url") or (product.get("images") or [""])[0] or "").strip()


def funnel_reserved_slugs(offer: dict[str, Any], products_by_id: dict[str, dict[str, Any]]) -> list[str]:
    """The reserved funnel slugs a sales offer's post-purchase funnel needs, in flow order (plans/
    SALES_FUNNELS.md P2b): `/upsell` when the offer has resolvable upsells, then `/downsell` when it has
    resolvable downsells, then always `/thank-you`. The builder auto-provisions exactly these pages."""
    slugs: list[str] = []
    if funnel_context_items(offer, products_by_id, "upsell"):
        slugs.append("/upsell")
    if funnel_context_items(offer, products_by_id, "downsell"):
        slugs.append("/downsell")
    slugs.append("/thank-you")
    return slugs


def funnel_slug_entries(post_checkout: dict[str, Any]) -> list[dict[str, str]]:
    """The Site.pages entries the pages of a Page's inline funnel need so the whole funnel routes on the
    custom domain (plans/SITE_OBJECT.md §2.6): the thank-you page at /thank-you and each funnel step at a
    slug from its step_id. All are noindex — post-checkout pages are never organic search entry points.
    Returns [] for an external thank-you URL, a detached funnel_id, or no funnel."""
    if not isinstance(post_checkout, dict) or post_checkout.get("funnel_id"):
        return []
    entries: list[dict[str, str]] = []
    thank_you = post_checkout.get("thank_you_page") or {}
    if thank_you.get("page_id"):
        entries.append({"slug": "/thank-you", "page_id": str(thank_you["page_id"]), "page_type": "thank_you"})
    for step in post_checkout.get("funnel_steps") or []:
        page_id = str(step.get("page_id") or "")
        slug = funnel_step_slug(step.get("step_id"))
        if page_id and slug:
            entries.append({"slug": slug, "page_id": page_id, "page_type": "funnel_step"})
    return entries


def resolve_funnel_transition(
    post_checkout: dict[str, Any],
    *,
    current_step_id: str | None,
    outcome: str,
) -> dict[str, Any]:
    """Resolve the next post-checkout destination for a Page's inline funnel (Phase 1 only).

    Pure routing decision: this never touches Offer, Product, or Stripe state. The caller
    is responsible for any charge (e.g. a one-click upsell) completing *before* asking for
    the "accept" transition — this function has no way to know whether a charge happened.

    `current_step_id=None` resolves the destination immediately after the entry checkout
    (before any funnel step has been shown): the first step, or thank_you if there are no
    steps. Otherwise `current_step_id` must match a step_id in `funnel_steps`, and `outcome`
    ("accept" or "decline") selects that step's on_accept/on_decline target.

    Returns either {"kind": "page", "page_id": ..., "step_id": ...} or {"kind": "url", "url": ...}.
    """
    if outcome not in ("accept", "decline"):
        raise FunnelError("outcome must be 'accept' or 'decline'.")
    if post_checkout.get("funnel_id"):
        raise FunnelError("Detached funnel resolution (Phase 2) is not yet supported.")

    steps = post_checkout.get("funnel_steps") or []
    thank_you_page = post_checkout.get("thank_you_page") or {}

    if current_step_id is None:
        if steps:
            return _step_destination(steps[0])
        return _thank_you_destination(thank_you_page)

    step = _find_step(steps, current_step_id)
    if step is None:
        raise FunnelError(f"Funnel step '{current_step_id}' was not found.")

    target = step.get("on_accept") if outcome == "accept" else step.get("on_decline")
    if not target or target == "thank_you":
        return _thank_you_destination(thank_you_page)

    next_step = _find_step(steps, target)
    if next_step is None:
        raise FunnelError(f"Funnel step target '{target}' was not found.")
    return _step_destination(next_step)


def _find_step(steps: list[dict[str, Any]], step_id: str) -> dict[str, Any] | None:
    return next((step for step in steps if step.get("step_id") == step_id), None)


def _step_destination(step: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "page", "page_id": step.get("page_id", ""), "step_id": step.get("step_id", "")}


def _thank_you_destination(thank_you_page: dict[str, Any]) -> dict[str, Any]:
    if thank_you_page.get("url"):
        return {"kind": "url", "url": thank_you_page["url"]}
    if thank_you_page.get("page_id"):
        return {"kind": "page", "page_id": thank_you_page["page_id"], "step_id": "thank_you"}
    raise FunnelError("post_checkout.thank_you_page is not configured.")


SALE_CONTEXT = "sale"
FLASH_SALE_CONTEXT = "flash_sale"
# The price contexts a page VIEW swaps in (/sale, /flash-sale), each kept on the page under its own key.
PAGE_VIEW_CONTEXTS = (FLASH_SALE_CONTEXT, SALE_CONTEXT)

_ENDED = "This offer has ended."


def page_view_price_refusal(page: dict[str, Any] | None, *, offer_id: str, context: str, now: int) -> str:
    """Why a sale or flash sale price may NOT be charged from this page right now, or "" when it may
    (plans/WEBINAR_SALES.md §6.2, §19; decision §12.1-2).

    A page view shows these prices; the page's own settings say when. Until this existed the settings
    were kept by the page's script alone, and checkout either ignored the price the view sent or accepted
    it at any time. The rule is the one the page already shows, by the SERVER's clock, and it is built
    from what must be present: no page, another offer's page, a view that is switched off, all refuse.

      * `sale`        on while enabled; `ends_at` is optional (absent = no end).
      * `flash_sale`  on while enabled and inside `starts_on` (optional) .. `ends_at` (required).
    """
    page = page or {}
    if context not in PAGE_VIEW_CONTEXTS:
        return _ENDED
    settings = page.get(context)
    if not isinstance(settings, dict) or not settings.get("enabled") or not offer_id \
            or str(page.get("offer_id") or "") != str(offer_id):
        return _ENDED
    try:
        starts, ends = int(settings.get("starts_on") or 0), int(settings.get("ends_at") or 0)
    except (TypeError, ValueError):
        return _ENDED
    if context == FLASH_SALE_CONTEXT and not ends:
        return _ENDED
    if context == FLASH_SALE_CONTEXT and starts and int(now) < starts:
        return "This offer has not started yet."
    if ends and int(now) >= ends:
        return _ENDED
    return ""


def page_flash_sale_refusal(page: dict[str, Any] | None, *, offer_id: str, now: int) -> str:
    return page_view_price_refusal(page, offer_id=offer_id, context=FLASH_SALE_CONTEXT, now=now)
