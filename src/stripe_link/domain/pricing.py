from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from stripe_link.domain import tips
from stripe_link.domain.opportunities import (
    SERVICE_SELECTION_CHOICE,
    STAGE_CHECKOUT,
    STAGE_LANDING,
    service_selection,
    stage_opportunities,
)
from stripe_link.domain.booking_credits import bookings_per_cycle
from stripe_link.domain.service_pricing import resolve_service_price, service_booking_flow


class PricingError(ValueError):
    pass


# Contexts never used for a listicle slide (funnel-only or, for now, flash_sale which needs its toggle).
_LISTICLE_EXCLUDED_CONTEXTS = {"upsell", "downsell", "order_bump", "flash_sale", "post_registration"}
# When no default is designated, prefer the regular (standard) single-unit price over an ad-hoc sale.
_LISTICLE_CONTEXT_RANK = {"standard": 0, "sale": 1}


def context_paired_price(
    product: dict[str, Any], base_price: dict[str, Any], context: str
) -> dict[str, Any] | None:
    """The product's price in `context` (sale/flash_sale) paired to `base_price` by matching quantity
    (plans/SALES_FUNNELS.md — "pair by quantity + context"). None when the product has no such tier."""
    if not base_price:
        return None
    qty = int(base_price.get("quantity") or 1)
    for price in product.get("prices") or []:
        if str(price.get("context") or "standard") == context and int(price.get("quantity") or 1) == qty:
            return price
    return None


# The ONE pairing rule: a page's /sale and /flash-sale views, ordinary checkout and a webinar's
# limited-time price all find "this tier at that context" through it. Kept under its first name too.
_context_paired_price = context_paired_price


def offer_charging_paired_price(
    offer: dict[str, Any], products_by_id: dict[str, dict[str, Any]], *, product_id: str, price_id: str,
    context: str,
) -> dict[str, Any] | None:
    """A copy of `offer` that charges `price_id` for `product_id`, or None when that is not the product's
    `context` price paired to a price the offer already sells (plans/WEBINAR_SALES.md §19).

    A /sale or /flash-sale view shows each tier at its paired price -- same quantity, other context -- and
    its button sends that price's id. The offer itself lists only what it sells every day, so checkout
    either ignored the id and charged the standard price for what the page had shown cheaper (a fixed
    item), or refused it as "not selectable" (a choice of tiers). This is the same pairing the renderer
    used, applied where the money is taken. WHETHER the price may be charged right now is not decided
    here: that is the page's window, and the caller's to check.
    """
    import copy

    product = products_by_id.get(str(product_id or "")) or {}
    prices = {str(price.get("price_id") or ""): price for price in product.get("prices") or []}
    wanted = prices.get(str(price_id or ""))
    if not wanted or str(wanted.get("context") or "standard") != context:
        return None

    def paired(base_id: Any) -> bool:
        base = prices.get(str(base_id or ""))
        return bool(base) and str(base.get("context") or "standard") == "standard" \
            and _context_paired_price(product, base, context) is wanted

    adjusted = copy.deepcopy(offer)
    changed = False
    entries = [entry for key in ("items", "purchase_opportunities") for entry in adjusted.get(key) or []
               if isinstance(entry, dict) and str(entry.get("product_id") or "") == str(product_id)
               and str(entry.get("stage") or "landing") == "landing"]
    for entry in entries:
        options = entry.get("selectable_prices") or []
        if options:
            if any(str(option.get("price_id") or "") == str(price_id) for option in options):
                continue
            base = next((option for option in options if paired(option.get("price_id"))), None)
            if base:
                options.append({**base, "price_id": str(price_id)})
                changed = True
        else:
            # One price, named as `price_id` or -- on a listicle item -- only as `default_price_id`, or
            # left to the product's own default. Whichever names it is the one that is swapped.
            field = "price_id" if entry.get("price_id") else "default_price_id"
            if paired(entry.get(field) or product.get("default_price_id")):
                entry[field] = str(price_id)
                changed = True
    if not changed:
        return None
    # An offer admits its own context and nothing else unless it says otherwise, so the paired context is
    # admitted here, for this one request, beside whatever it already allowed.
    eligibility = dict(adjusted.get("eligibility") or {})
    allowed = list(eligibility.get("allowed_price_contexts") or [adjusted.get("context") or "standard"])
    if context not in allowed:
        eligibility["allowed_price_contexts"] = [*allowed, context]
        adjusted["eligibility"] = eligibility
    return adjusted


def single_unit_price(
    product: dict[str, Any],
    allowed_price_ids: Iterable[str] | None = None,
    default_price_id: str | None = None,
    context: str = "standard",
) -> dict[str, Any]:
    """The single-unit price for a listicle slide, in the active pricing `context`.

    Resolves the standard single-unit price (see _base_single_unit_price), then on a /sale or /flash-sale
    view (context in {sale, flash_sale}) swaps to the paired context price of the SAME quantity tier when the
    product carries one, falling back to standard otherwise. Standard views and products with no context
    price are unchanged, so listicles keep ignoring funnel contexts by default (plans/SALES_FUNNELS.md P1).
    """
    base = _base_single_unit_price(product, allowed_price_ids, default_price_id)
    if str(context or "standard") in ("sale", "flash_sale"):
        paired = _context_paired_price(product, base, str(context))
        if paired:
            return paired
    return base


def _base_single_unit_price(
    product: dict[str, Any],
    allowed_price_ids: Iterable[str] | None = None,
    default_price_id: str | None = None,
) -> dict[str, Any]:
    """The price for ONE unit of a product, for listicle slides (plans/LISTICLE_AND_CART.md).

    The offer is the contract, so resolution follows what the merchant designated:

    1. The item's **default price** (``default_price_id``) when it is a single unit — this is the headline
       price shown in the catalog, and what the builder preview shows. It wins even over a cheaper sale.
    2. Otherwise the cheapest eligible single-unit price among ``allowed_price_ids`` (the item's selectable
       prices) — or the whole catalog when no selection is given — excluding quantity tiers (> 1) and funnel
       contexts (upsell/downsell/order_bump/flash_sale), preferring standard over sale.
    3. Otherwise the first selected price (mirrors the preview's ``cards[0]`` fallback).

    Passing only the product (no selection) scans the whole catalog and can pick a price the offer never
    exposed, so callers on the listicle path must pass the item's selection + default.
    """
    pool = product.get("prices") or []
    by_id = {str(price.get("price_id") or ""): price for price in pool}
    # 1. The merchant's designated default price, when it is a single unit.
    default_id = str(default_price_id or "")
    if default_id and default_id in by_id and int(by_id[default_id].get("quantity") or 1) <= 1:
        return by_id[default_id]
    restricted = allowed_price_ids is not None
    if restricted:
        allowed = [str(pid) for pid in allowed_price_ids if pid]
        pool = [by_id[pid] for pid in allowed if pid in by_id]
    candidates = [
        price for price in pool
        if int(price.get("quantity") or 1) <= 1
        and str(price.get("context") or "standard") not in _LISTICLE_EXCLUDED_CONTEXTS
    ]
    if not candidates:
        return pool[0] if (restricted and pool) else {}
    candidates.sort(key=lambda price: (
        _LISTICLE_CONTEXT_RANK.get(str(price.get("context") or "standard"), 2),
        int(price.get("unit_amount") or 0),
    ))
    return candidates[0]


def _price_summary(price: dict[str, Any]) -> dict[str, Any] | None:
    """A lightweight price the renderer can display without touching the product doc."""
    if not price:
        return None
    return {
        "price_id": str(price.get("price_id") or ""),
        "unit_amount": int(price.get("unit_amount") or 0),
        # Product prices store the regular price as compare_at_unit_amount (the price selector reads that);
        # fall back to compare_at_amount for any legacy/synthetic records.
        "compare_at_amount": int(price.get("compare_at_unit_amount") or price.get("compare_at_amount") or 0),
        "currency": str(price.get("currency") or "usd"),
        "label": str(price.get("label") or ""),
        "badge": str(price.get("badge") or ""),
        "context": str(price.get("context") or "standard"),
    }


def expand_offer(
    offer: dict[str, Any],
    products_by_id: dict[str, dict[str, Any]],
    services_by_id: dict[str, dict[str, Any]] | None = None,
    context: str = "standard",
) -> dict[str, Any]:
    """Expand-on-read: turn each offer item's product_id/service_id into a self-contained snapshot the
    landing-page renderers consume WITHOUT further lookups. Storage stays normalized — this is the single
    source of the ExpandedOffer shape (plans/CONVERSION_CONTEXT.md). Non-item fields pass through unchanged.
    """
    services_by_id = services_by_id or {}
    items: list[dict[str, Any]] = []
    for item in stage_opportunities(offer, STAGE_LANDING):
        product_id = str(item.get("product_id") or "")
        service_id = str(item.get("service_id") or "")
        if product_id and product_id in products_by_id:
            product = products_by_id[product_id]
            images = [image for image in (product.get("images") or []) if image]
            # The item's designated single price + the prices it exposes (the offer is the contract).
            item_default_price_id = str(item.get("default_price_id") or item.get("price_id") or product.get("default_price_id") or "")
            selectable_ids = [o.get("price_id") for o in item.get("selectable_prices") or []]
            single = single_unit_price(product, selectable_ids or ([item_default_price_id] if item_default_price_id else None), item_default_price_id, context)
            selectable = []
            for option in item.get("selectable_prices") or []:
                price = next((p for p in (product.get("prices") or []) if p.get("price_id") == option.get("price_id")), None)
                if price:
                    summary = _price_summary(price)
                    summary["label"] = str(option.get("label") or summary["label"])
                    summary["badge"] = str(option.get("badge") or summary["badge"])
                    selectable.append(summary)
            items.append({
                "kind": "product",
                "product": {
                    "product_id": product_id,
                    "headline": str(product.get("name") or ""),
                    "subheadline": str(product.get("description") or ""),
                    "hero_image": images[0] if images else "",
                    "gallery": images,
                    "badges": list(product.get("badges") or []),
                },
                "pricing": {
                    "default_price_id": str(item.get("default_price_id") or item.get("price_id") or product.get("default_price_id") or ""),
                    "single_unit_price": _price_summary(single),
                    "selectable_prices": selectable,
                },
            })
        elif service_id and service_id in services_by_id:
            service = services_by_id[service_id]
            presentation = service.get("presentation") or {}
            hero_image = str(presentation.get("hero_image_url") or "")
            svc_price = dict(service.get("price") or (service.get("prices") or [{}])[0])
            svc_price.setdefault("price_id", item.get("price_id") or service.get("default_price_id") or "")
            items.append({
                "kind": "service",
                "product": {
                    "product_id": service_id,
                    "headline": str(service.get("name") or ""),
                    "subheadline": str(service.get("description") or ""),
                    "hero_image": hero_image,
                    "gallery": [hero_image] if hero_image else [],
                    "badges": [],
                },
                "pricing": {
                    "default_price_id": str(item.get("price_id") or service.get("default_price_id") or ""),
                    "single_unit_price": _price_summary(svc_price),
                    "selectable_prices": [],
                },
            })
    expanded = {key: value for key, value in offer.items() if key != "items"}
    expanded["items"] = items
    return expanded


@dataclass(frozen=True)
class ResolvedOfferItem:
    product_id: str
    product_name: str
    price_id: str
    currency: str
    unit_amount: int
    quantity: int
    price_quantity: int
    label: str
    context: str
    line_amount: int
    selectable: bool
    kind: str = "product"
    # How often this line CHARGES, when it charges more than once: {"interval", "interval_count"}, straight
    # off the price. Carried on the resolved line rather than re-read from the product later because the
    # checkout session's mode is decided from the lines -- and a subscription price on a line that does not
    # say so becomes a one-off charge with nothing reporting it.
    recurring: dict[str, Any] | None = None
    trial_period_days: int = 0
    trial_price: int = 0
    service_id: str = ""
    # How many bookings one paid cycle of a RECURRING service grants. Zero on everything else. Carried on
    # the resolved line so the checkout metadata can hand it to the webhook, which never sees the service.
    bookings_per_cycle: int = 0
    booking_flow: str = ""
    fulfillment_mode: str = "scheduled"
    duration_minutes: int = 0
    default_fulfiller_id: str = ""


def offer_price_index(offer: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """`{local_price_id: {product_id, quantity?, label?}}` for every price this offer can sell.

    Two jobs, one pass, because both need the same walk of the offer and the offer is read once per order.

    **Which tier sold.** A tiered offer prices 1 / 2 / 3 of a thing as three Prices of the same product,
    so Stripe's line item says `quantity: 1` and carries the product's name whichever the buyer picked.
    `selectable_prices` is the only place that says otherwise, and it carries the tenant's own words for
    it. **The label belongs to the (offer, price) PAIR, not the price** -- `price_NxQYoPLerzo` is "1 Item"
    in one offer and "Every day" in another (real data, 2026-10-06) -- which is why it is resolved here
    rather than stamped onto the Stripe Price at sync time.

    **Which product a line sold.** An order's line items name a product and carry a Stripe price; they do
    not carry OUR product id, so a ledger entry could only ever be attributed to the order's PRIMARY
    product. With the whole order's gross against it, that is not an approximation, it is wrong: Creatine
    Gummies read as $2,700.55 earned where its own lines total $320.38, and a bump product that had
    genuinely sold $28.90 read as zero because it is never primary (measured 2026-10-06).

    Covers CHECKOUT-stage opportunities as well as landing items, because an order bump is exactly the
    line that was being mis-attributed.
    """
    index: dict[str, dict[str, Any]] = {}

    def record(price_id: str, product_id: str, *, quantity: Any = None, label: Any = None) -> None:
        price_id = str(price_id or "")
        if not price_id:
            return
        entry = index.setdefault(price_id, {})
        if product_id:
            entry["product_id"] = str(product_id)
        if quantity is not None:
            entry["quantity"] = max(1, int(quantity or 1))
        label = str(label or "").strip()
        if label:
            entry["label"] = label

    for item in (offer or {}).get("items") or []:
        product_id = str(item.get("product_id") or "")
        for choice in item.get("selectable_prices") or []:
            record(choice.get("price_id"), product_id,
                   quantity=choice.get("quantity") or 1, label=choice.get("label"))
        # An item with one fixed price has no `selectable_prices` to walk.
        record(item.get("price_id"), product_id)

    for bump in stage_opportunities(offer or {}, STAGE_CHECKOUT):
        record(bump.get("price_id"), str(bump.get("product_id") or ""))

    return index


def offer_price_tiers(offer: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """The tier half of `offer_price_index`, kept for callers that only want size and label."""
    return {price_id: {k: v for k, v in entry.items() if k in ("quantity", "label")}
            for price_id, entry in offer_price_index(offer).items()
            if "quantity" in entry or "label" in entry}


def load_offer_products(tenant_id: str, offer: dict[str, Any], products_repo: Any) -> dict[str, dict[str, Any]]:
    products_by_id = {}
    for item in stage_opportunities(offer, STAGE_LANDING):
        product_id = str(item.get("product_id") or "")
        if not product_id:
            continue  # service items are loaded separately
        product = products_repo.get(tenant_id, product_id)
        if not product:
            raise PricingError(f"Product '{product_id}' was not found.")
        products_by_id[product_id] = product
    return products_by_id


def load_offer_services(tenant_id: str, offer: dict[str, Any], services_repo: Any) -> dict[str, dict[str, Any]]:
    services_by_id = {}
    for item in stage_opportunities(offer, STAGE_LANDING):
        service_id = str(item.get("service_id") or "")
        if not service_id:
            continue
        if services_repo is None:
            raise PricingError("Services repository is unavailable for a service offer item.")
        service = services_repo.get(tenant_id, service_id)
        if not service:
            raise PricingError(f"Service '{service_id}' was not found.")
        services_by_id[service_id] = service
    return services_by_id


def service_fulfillment_mode(service: dict[str, Any]) -> str:
    mode = str((service or {}).get("fulfillment_mode") or "scheduled").strip()
    return mode if mode in {"scheduled", "no_booking"} else "scheduled"


def booking_groups_for(offer: dict[str, Any], services_by_id: dict[str, dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Expand the Offer's service_booking_mode into groups of SCHEDULED service items — the single
    place grouping is computed. single_visit -> one group with all scheduled items; separate_visits
    -> one group per item. no_booking services are excluded (they never book). Returns item groups."""
    mode = str((offer or {}).get("service_booking_mode") or "single_visit")
    scheduled = [
        item
        for item in (stage_opportunities(offer, STAGE_LANDING))
        if str(item.get("service_id") or "")
        and service_fulfillment_mode(services_by_id.get(str(item.get("service_id") or ""))) != "no_booking"
    ]
    if not scheduled:
        return []
    if mode == "separate_visits":
        return [[item] for item in scheduled]
    return [scheduled]


def resolve_service_offer_item(
    item: dict[str, Any],
    service: dict[str, Any],
    offer_context: str,
    selected_prices: dict[str, str] | None = None,
) -> ResolvedOfferItem:
    service_id = str(item.get("service_id") or "")
    if service.get("service_id") != service_id:
        raise PricingError(f"Offer item service '{service_id}' does not match service '{service.get('service_id', '')}'.")
    if service.get("active") is False:
        raise PricingError(f"Service '{service_id}' is not active.")
    price = resolve_service_price(service, selected_service_price_id(item, selected_prices))
    if not price:
        raise PricingError(f"Price '{item.get('price_id', '')}' was not found on service '{service_id}'.")
    # A service price may be one_time or recurring; anything else (a pay-what-you-want service) has no
    # implementation and must fail loudly rather than resolve to a plausible wrong number. The guard stays
    # even though validate_service refuses to STORE one: a hand-edited or imported document reaches here
    # without ever passing the validator, and charging someone the wrong way is worse than refusing them.
    pricing_model = str(price.get("pricing_model") or "one_time")
    if pricing_model not in {"one_time", "recurring"}:
        raise PricingError(
            f"Service '{service_id}' has a '{pricing_model}' price, which is not supported."
        )
    price_context = str(price.get("context") or "standard")
    quantity = int(item.get("quantity", 1))
    unit_amount = int(price.get("unit_amount", 0))
    flow = str(item.get("booking_flow") or "").strip() or service_booking_flow(service)
    return ResolvedOfferItem(
        product_id="",
        product_name=str(service.get("name") or ""),
        price_id=str(price.get("price_id") or ""),
        currency=str(price.get("currency") or "usd"),
        unit_amount=unit_amount,
        quantity=quantity,
        price_quantity=int(price.get("quantity") or 1),
        label=str(item.get("display_label") or selectable_price_override(item, str(price.get("price_id") or "")).get("label")
                  or price.get("label") or service.get("name") or ""),
        context=price_context,
        line_amount=unit_amount * quantity,
        selectable=False,
        kind="service",
        service_id=service_id,
        booking_flow=flow,
        fulfillment_mode=service_fulfillment_mode(service),
        duration_minutes=int(service.get("duration_minutes") or 0),
        default_fulfiller_id=str(service.get("default_fulfiller_id") or ""),
        bookings_per_cycle=(bookings_per_cycle(service) if pricing_model == "recurring" else 0),
        # The SAME helper the product resolver uses. Omitting it is exactly how a recurring service price
        # came to resolve as a one-off charge: `recurring` stayed None, and checkout picks its Stripe mode
        # from whether ANY resolved line carries one.
        **recurring_terms(price),
    )


def find_price(product: dict[str, Any], price_id: str) -> dict[str, Any]:
    for price in product.get("prices", []):
        if price.get("price_id") == price_id:
            return price
    raise PricingError(f"Price '{price_id}' was not found on product '{product.get('product_id', '')}'.")


def selected_price_id_for_item(item: dict[str, Any], selected_prices: dict[str, str]) -> str:
    product_id = item.get("product_id", "")
    selectable_prices = item.get("selectable_prices") or []
    if selectable_prices:
        selected_price_id = selected_prices.get(product_id) or item.get("default_price_id", "")
        allowed_price_ids = {price.get("price_id") for price in selectable_prices}
        if selected_price_id not in allowed_price_ids:
            raise PricingError(f"Selected price '{selected_price_id}' is not selectable for product '{product_id}'.")
        return selected_price_id
    return item.get("price_id", "")


def service_price_options(item: dict[str, Any]) -> list[dict[str, Any]]:
    """The price options a SERVICE offer item exposes on the page.

    A 'selectable' service item lists them explicitly -- one service, several ways to buy it (a single
    session, or a plan drawn down on). A fixed item carries one `price_id`; normalise it to a one-entry list
    so the renderer and the resolver walk the same shape either way (plans/SERVICE_CHOICE.md).
    """
    options = item.get("selectable_prices") or []
    if options:
        return [dict(option) for option in options if option.get("price_id")]
    price_id = str(item.get("price_id") or "")
    return [{"price_id": price_id}] if price_id else []


def selected_service_price_id(item: dict[str, Any], selected_prices: dict[str, str] | None = None) -> str:
    """Which price of a service item the buyer is being charged.

    Their pick wins when it is one the item actually offers; otherwise the item's default, otherwise the
    first option. A price that is NOT offered is refused rather than silently swapped -- the same rule
    products get in selected_price_id_for_item, for the same reason: quietly charging an amount the page
    never showed is worse than an error.
    """
    options = service_price_options(item)
    if not options:
        return str(item.get("price_id") or "")
    allowed = [str(option.get("price_id")) for option in options]
    if not item.get("selectable_prices"):
        return allowed[0]
    wanted = str((selected_prices or {}).get(str(item.get("service_id") or "")) or "")
    if wanted:
        if wanted not in allowed:
            raise PricingError(
                f"Selected price '{wanted}' is not selectable for service '{item.get('service_id', '')}'.")
        return wanted
    fallback = str(item.get("default_price_id") or "")
    return fallback if fallback in allowed else allowed[0]


def selectable_price_override(item: dict[str, Any], price_id: str) -> dict[str, Any]:
    for price in item.get("selectable_prices") or []:
        if price.get("price_id") == price_id:
            return price
    return {}


def price_units(offer: dict[str, Any] | None, product: dict[str, Any] | None, price_id: Any) -> int:
    """How many things ONE of this price holds, from our own records: 3 for a "3 Items" tier, 2 for a 2-pack.

    The same rule `resolve_offer_item` applies to a line it resolves -- the offer's own tier quantity wins,
    then the price's -- for a caller that holds a product and a price id but has not resolved the offer
    (the shipping quote, which must count what checkout will count). Never taken from the page.
    """
    product = product or {}
    product_id = str(product.get("product_id") or "")
    wanted = str(price_id or "")
    for item in (offer or {}).get("items") or []:
        if str(item.get("product_id") or "") != product_id:
            continue
        wanted = wanted or str(item.get("price_id") or "")
        override = selectable_price_override(item, wanted)
        if override.get("quantity"):
            return max(1, int(override["quantity"]))
    wanted = wanted or str(product.get("default_price_id") or "")
    for price in product.get("prices") or []:
        if str(price.get("price_id") or "") == wanted:
            return max(1, int(price.get("quantity") or 1))
    return 1


PROMOTIONAL_CONTEXTS = ("flash_sale", "sale")

# THE PRICE LOCK. A checkout opened at a flash price can be paid for this long and no longer, wherever the
# flash price came from (a page's Flash Sale or a webinar's limited-time price). Stripe will not expire a
# session sooner than 30 minutes after it is created; the margin keeps our own request above that floor.
FLASH_CHECKOUT_LOCK_SECONDS = 30 * 60
FLASH_CHECKOUT_LOCK_MARGIN_SECONDS = 60


def flash_checkout_expires_at(now: int) -> int:
    """When a checkout opened at a flash price stops being payable (plans/WEBINAR_SALES.md §19, §20)."""
    return int(now) + FLASH_CHECKOUT_LOCK_SECONDS + FLASH_CHECKOUT_LOCK_MARGIN_SECONDS


def _listed_price_ids(offer: dict[str, Any], product_id: str) -> set[str]:
    """Every price the offer itself names for this product on the landing stage."""
    listed: set[str] = set()
    for key in ("items", "purchase_opportunities"):
        for entry in offer.get(key) or []:
            if not isinstance(entry, dict) or str(entry.get("product_id") or "") != str(product_id) \
                    or str(entry.get("stage") or "landing") != "landing":
                continue
            listed.update(str(entry.get(field) or "") for field in ("price_id", "default_price_id"))
            listed.update(str(option.get("price_id") or "") for option in entry.get("selectable_prices") or []
                          if isinstance(option, dict))
    listed.discard("")
    return listed


def offer_lists_price(offer: dict[str, Any], product_id: str, price_id: str) -> bool:
    return bool(price_id) and str(price_id) in _listed_price_ids(offer, product_id)


def standard_twin(product: dict[str, Any] | None, price: dict[str, Any] | None) -> dict[str, Any] | None:
    """The standard price a sale / flash sale price is the discounted version of: same product, same
    quantity. None for a price that is not promotional, or that has no such twin."""
    if not product or not price or str(price.get("context") or "standard") not in PROMOTIONAL_CONTEXTS:
        return None
    return context_paired_price(product, price, "standard")


def promotional_context(offer: dict[str, Any], products_by_id: dict[str, dict[str, Any]], *,
                        product_id: str, price_id: str) -> str:
    """"sale" / "flash_sale" when charging this price is a PROMOTION that needs its window, else "".

    A flash sale price always is: the deadline is the point of it. A sale price is one when the offer also
    sells the standard price it discounts -- same product, same quantity. Listed beside its twin it is not
    a tier of its own: no page shows it as a card outside a sale view, so it was a price a buyer could ask
    for by id at any time and get. A sale-context price whose standard twin the offer does NOT sell stands
    alone -- it is simply what the tenant charges for that tier every day -- and is left to them
    (plans/WEBINAR_SALES.md §20.1).
    """
    product = products_by_id.get(str(product_id or "")) or {}
    price = next((row for row in product.get("prices") or []
                  if str(row.get("price_id") or "") == str(price_id or "")), None)
    context = str((price or {}).get("context") or "standard")
    if context not in PROMOTIONAL_CONTEXTS:
        return ""
    if context == "flash_sale":
        return context
    twin = standard_twin(product, price)
    return context if twin and str(twin.get("price_id") or "") in _listed_price_ids(offer, product_id) else ""


def offer_in_price_context(
    offer: dict[str, Any], products_by_id: dict[str, dict[str, Any]],
    selected_prices: dict[str, str] | None, context: str,
) -> tuple[dict[str, Any], dict[str, str]]:
    """The offer and the selection as a /sale or /flash-sale VIEW shows them: every product whose selected
    price has a pair in `context` charges the pair. Unchanged for any other context.

    The view's cards were swapped by the renderer while everything derived from the RESOLVED offer -- the
    button's own link, its amount, the financing message -- still described the standard price, so a
    visitor without JavaScript saw one price and was sent to pay another. This is the same pairing, applied
    once, before the offer is resolved for the page.
    """
    selected = dict(selected_prices or {})
    if context not in PROMOTIONAL_CONTEXTS:
        return offer, selected
    for entry in [e for key in ("purchase_opportunities", "items") for e in offer.get(key) or []
                  if isinstance(e, dict) and str(e.get("stage") or "landing") == "landing"]:
        product_id = str(entry.get("product_id") or "")
        product = products_by_id.get(product_id)
        if not product:
            continue
        current = selected.get(product_id) or str(entry.get("price_id") or entry.get("default_price_id") or "")
        base = next((row for row in product.get("prices") or []
                     if str(row.get("price_id") or "") == current), None)
        paired = context_paired_price(product, base, context) if base else None
        if not paired or str(base.get("context") or "standard") != "standard":
            continue
        adjusted = offer_charging_paired_price(offer, products_by_id, product_id=product_id,
                                               price_id=str(paired.get("price_id") or ""), context=context)
        if adjusted:
            offer, selected[product_id] = adjusted, str(paired.get("price_id") or "")
    return offer, selected


def resolve_offer_item(
    item: dict[str, Any],
    product: dict[str, Any],
    offer_context: str,
    selected_prices: dict[str, str] | None = None,
) -> ResolvedOfferItem:
    product_id = item.get("product_id")
    if product.get("product_id") != product_id:
        raise PricingError(f"Offer item product '{product_id}' does not match product '{product.get('product_id', '')}'.")
    product_status = product.get("status") or ("archived" if product.get("active") is False else "active")
    if product_status == "archived":
        raise PricingError(f"Product '{product_id}' is not active.")

    selected_prices = selected_prices or {}
    price_id = selected_price_id_for_item(item, selected_prices)
    price = find_price(product, price_id)
    if price.get("active") is False:
        raise PricingError(f"Price '{price.get('price_id', '')}' is not active.")

    price_context = price.get("context", "standard")
    allowed_contexts = item.get("allowed_price_contexts")
    if not allowed_contexts:
        # `sale` / `flash_sale` are legitimate PRE-purchase prices for the standard sales offer (the /sale and
        # /flash-sale context views select them), so a standard offer accepts them without per-item config.
        # Funnel contexts (upsell/downsell/order_bump) stay restricted to their own offers.
        allowed_contexts = ["standard", "sale", "flash_sale"] if offer_context == "standard" else [offer_context]
    if offer_context and price_context not in allowed_contexts:
        raise PricingError(
            f"Price '{price.get('price_id', '')}' context '{price_context}' is not valid for offer context '{offer_context}'."
        )

    item_quantity = int(item.get("quantity", 1))
    override = selectable_price_override(item, price_id)
    unit_amount = int(price.get("unit_amount", 0))
    if not unit_amount and tips.is_tip_price(price):
        # A TIP JAR carries no unit_amount -- the buyer picks -- so the line resolves to the amount the page
        # shows CHECKED: the smallest preset. Without it every surface that reads a resolved line (the CTA's
        # label, the fee context, a checkout that somehow arrives with no chosen amount) reported $0.00.
        charges = tips.preset_charges(price)
        unit_amount = charges[0] if charges else 0
    return ResolvedOfferItem(
        product_id=product_id,
        product_name=product.get("name", ""),
        price_id=price.get("price_id", ""),
        currency=price.get("currency", "usd"),
        unit_amount=unit_amount,
        quantity=item_quantity,
        price_quantity=int(override.get("quantity") or price.get("quantity", 1)),
        label=item.get("display_label") or override.get("label") or price.get("label", ""),
        context=price_context,
        line_amount=unit_amount * item_quantity,
        selectable=bool(item.get("selectable_prices")),
        **recurring_terms(price),
    )


def recurring_terms(price: dict[str, Any]) -> dict[str, Any]:
    """The repeat terms of one price, or nothing when it does not repeat.

    Gated on `pricing_model` rather than on the mere presence of a `recurring` object, so a stale block left
    on a price that was switched back to one-time cannot quietly resubscribe anybody.
    """
    if str(price.get("pricing_model") or "") != "recurring":
        return {}
    recurring = price.get("recurring")
    if not isinstance(recurring, dict) or not recurring.get("interval"):
        return {}
    return {
        "recurring": {
            "interval": str(recurring["interval"]),
            "interval_count": int(recurring.get("interval_count") or 1),
        },
        "trial_period_days": int(price.get("trial_period_days") or 0),
        "trial_price": int(price.get("trial_price") or 0),
    }


def chosen_service_item(
    items: list[dict[str, Any]],
    selected_service_id: str = "",
    default_service_id: str = "",
) -> dict[str, Any] | None:
    """The ONE service item a choice-mode offer sells.

    The buyer's pick wins; then the offer's default; then the first service listed. Never nothing when
    services exist -- a page whose CTA arrives without a selection (clicked before the JS ran, or a link
    shared without one) must still charge the option the page shows checked, which is the same order the
    renderer uses to decide which card is checked.
    """
    services = [item for item in items if item.get("service_id")]
    if not services:
        return None
    for wanted in (selected_service_id, default_service_id):
        if not wanted:
            continue
        for item in services:
            if str(item.get("service_id")) == str(wanted):
                return item
    return services[0]


def resolve_offer(
    offer: dict[str, Any],
    products_by_id: dict[str, dict[str, Any]],
    selected_prices: dict[str, str] | None = None,
    services_by_id: dict[str, dict[str, Any]] | None = None,
    selected_service_id: str = "",
) -> dict[str, Any]:
    offer_status = offer.get("status") or ("active" if offer.get("active") is True else "archived")
    if offer_status != "active":
        raise PricingError(f"Offer '{offer.get('offer_id', '')}' is not active.")

    offer_context = offer.get("context", "standard")
    eligibility = offer.get("eligibility") or {}
    allowed_price_contexts = eligibility.get("allowed_price_contexts") or [offer_context]
    services_by_id = services_by_id or {}

    landing_items = list(stage_opportunities(offer, STAGE_LANDING))
    # CHOICE: the offer's services are alternatives, so exactly one is charged. BUNDLE (the default, and
    # what every offer written before service_selection existed means) charges all of them -- "massage +
    # facial in one visit" (plans/SERVICE_CHOICE.md).
    if service_selection(offer) == SERVICE_SELECTION_CHOICE:
        keep = chosen_service_item(
            landing_items, selected_service_id, str(offer.get("default_service_id") or ""),
        )
        landing_items = [
            item for item in landing_items
            if not item.get("service_id") or item is keep
        ]

    resolved_items: list[ResolvedOfferItem] = []
    for item in landing_items:
        service_id = str(item.get("service_id") or "")
        if service_id:
            service = services_by_id.get(service_id)
            if not service:
                raise PricingError(f"Service '{service_id}' was not provided for offer resolution.")
            resolved_items.append(resolve_service_offer_item(item, service, offer_context, selected_prices))
            continue
        product_id = item.get("product_id", "")
        product = products_by_id.get(product_id)
        if not product:
            raise PricingError(f"Product '{product_id}' was not provided for offer resolution.")
        item_with_context = {**item, "allowed_price_contexts": allowed_price_contexts}
        resolved_items.append(resolve_offer_item(item_with_context, product, offer_context, selected_prices))

    return {
        "offer_id": offer.get("offer_id", ""),
        "tenant_id": offer.get("tenant_id", ""),
        "context": offer_context,
        "currency": resolved_items[0].currency if resolved_items else "usd",
        "subtotal": sum(item.line_amount for item in resolved_items),
        "items": [
            {
                "kind": item.kind,
                "product_id": item.product_id,
                "service_id": item.service_id,
                "product_name": item.product_name,
                "price_id": item.price_id,
                "currency": item.currency,
                "unit_amount": item.unit_amount,
                "quantity": item.quantity,
                "price_quantity": item.price_quantity,
                "label": item.label,
                "context": item.context,
                "line_amount": item.line_amount,
                "selectable": item.selectable,
                "recurring": item.recurring,
                "trial_period_days": item.trial_period_days,
                "trial_price": item.trial_price,
                "booking_flow": item.booking_flow,
                "fulfillment_mode": item.fulfillment_mode,
                "bookings_per_cycle": item.bookings_per_cycle,
                "duration_minutes": item.duration_minutes,
                "default_fulfiller_id": item.default_fulfiller_id,
            }
            for item in resolved_items
        ],
    }


def merge_resolved_offers(primary: dict[str, Any], additions: list[dict[str, Any]]) -> dict[str, Any]:
    """Fold resolved order-bump offers into the primary resolved offer for a single checkout session.

    Each addition is itself the output of resolve_offer() for a distinct order-bump Offer document
    (context/price-context "order_bump"), so its own eligibility/active-status checks already ran.
    """
    currency = primary.get("currency", "usd")
    items = list(primary.get("items") or [])
    subtotal = int(primary.get("subtotal") or 0)
    for addition in additions:
        addition_currency = addition.get("currency", "usd")
        if addition.get("items") and addition_currency != currency:
            raise PricingError("Order bump currency does not match the primary offer currency.")
        items.extend(addition.get("items") or [])
        subtotal += int(addition.get("subtotal") or 0)
    return {**primary, "items": items, "subtotal": subtotal}
