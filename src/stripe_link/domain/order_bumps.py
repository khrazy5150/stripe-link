"""Order bumps chosen on OUR page, before the Checkout Session exists (plans/ORDER_BUMP_PLATFORM_FEE.md B1).

Until B1 a bump was a Stripe `optional_items` entry the buyer ticked on Stripe's hosted page, after the session's
`application_fee_amount` and shipping options were fixed -- so the platform fee was never collected on it and
its parcel never reached the shipping quote. Now the buyer ticks it on the landing page, the page sends OUR
price ids, and the bump is resolved here into an ordinary line of the sale: priced, fee'd and quoted like the
items it sits beside.

The page is an input, never the authority. It names price ids; everything else -- that the id belongs to this
offer's checkout stage, that the product is active, that the price is an `order_bump` price, what it costs --
is decided here from our own records. Pure: no I/O, so every rule is testable without AWS.

Configuration is unchanged: a bump is still a product price in the `order_bump` context, placed on the offer
as a checkout-stage opportunity (`offer.funnel.order_bumps` or `purchase_opportunities`).
"""
from __future__ import annotations

import re
from typing import Any

from stripe_link.domain.opportunities import STAGE_CHECKOUT, stage_opportunities

ORDER_BUMP_CONTEXT = "order_bump"
# More than any real offer carries, few enough that a hostile query string cannot make us resolve hundreds.
MAX_BUMPS = 10
# How many of ONE add-on a buyer may take when the merchant allows more than one. Enough to match a basket of
# bottles with a clip each; small enough that a mistyped or tampered quantity cannot become a large charge.
MAX_BUMP_QUANTITY = 10
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class BumpUnavailable(ValueError):
    """A requested add-on is not one this offer can sell right now. The buyer is told; nothing is charged."""

    code = "bump_unavailable"
    buyer_message = "One of the add-ons is no longer available. Please review your order."


def requested(raw: Any) -> list[tuple[str, int]]:
    """`[(price_id, quantity)]` a request names, de-duplicated in order. Accepts "a,b:3", ["a","b:3"] or nothing.

    A token is a price id, optionally `:quantity` (1 when absent, which is every page published before
    quantities existed). Collapsing repeats here is the "duplicate selection" rule (B1.8): a double-submitted
    or tampered request naming the same add-on twice keeps the first. A malformed id or quantity is refused
    rather than dropped, because silently ignoring part of what the buyer asked for is the failure this whole
    change exists to end. Whether this add-on may be bought more than once is `resolve`'s question.
    """
    if raw is None or raw == "":
        return []
    parts = raw if isinstance(raw, (list, tuple)) else str(raw).split(",")
    out: list[tuple[str, int]] = []
    for part in parts:
        token = str(part or "").strip()
        if not token:
            continue
        value, sep, count = token.partition(":")
        if not _ID.match(value):
            raise BumpUnavailable(f"malformed add-on id {value[:24]!r}")
        quantity = 1
        if sep:
            if not count.isdigit() or not 1 <= int(count) <= MAX_BUMP_QUANTITY:
                raise BumpUnavailable(f"add-on quantity {count[:8]!r} is not 1-{MAX_BUMP_QUANTITY}")
            quantity = int(count)
        if value not in (seen for seen, _q in out):
            out.append((value, quantity))
    if len(out) > MAX_BUMPS:
        raise BumpUnavailable(f"{len(out)} add-ons requested; at most {MAX_BUMPS}")
    return out


def requested_ids(raw: Any) -> list[str]:
    """The price ids a request names, without their quantities."""
    return [price_id for price_id, _quantity in requested(raw)]


def allows_multiple(price: dict[str, Any] | None) -> bool:
    """Whether the merchant lets a buyer take more than one of this add-on. On unless they turned it off: a
    loss leader at a deep discount is the case for one, matching a basket of items the case for several."""
    return (price or {}).get("allow_multiple") is not False


def _price(product: dict[str, Any], price_id: str) -> dict[str, Any]:
    return next((p for p in product.get("prices") or [] if str(p.get("price_id") or "") == price_id), {})


def _active(product: dict[str, Any]) -> bool:
    status = product.get("status") or ("archived" if product.get("active") is False else "active")
    return str(status).lower() == "active"


def _sellable(product: dict[str, Any], price: dict[str, Any], key_mode: str) -> str:
    """Why this product/price cannot be a bump, or "" when it can."""
    if not product:
        return "product not found"
    if not _active(product):
        return "product not active"
    if not price:
        return "price not found"
    if price.get("active") is False:
        return "price not active"
    if str(price.get("context") or "") != ORDER_BUMP_CONTEXT:
        return "not an order_bump price"
    # One-time only (B1.10). A recurring add-on would start a second subscription nobody configured.
    if str(price.get("pricing_model") or "") == "recurring" or price.get("recurring"):
        return "recurring add-on prices are not offered"
    product_mode = product.get("stripe_mode")
    if product_mode is not None and product_mode != key_mode:
        return f"product belongs to {product_mode} mode"
    if int(price.get("unit_amount") or 0) <= 0:
        return "no amount"
    return ""


def offered(offer: dict[str, Any], products_by_id: dict[str, Any], *, key_mode: str) -> list[dict[str, Any]]:
    """The add-ons this offer can sell, in the merchant's order, one per product.

    What the page renders, and the only ids a request may name. Two stored entries for the same product show
    once -- the first -- so a buyer is never shown the same add-on twice (B1.8). A bump for the SAME product as
    the landing item is kept: the dashboard supports "standard + order_bump" on one product deliberately.
    """
    out: list[dict[str, Any]] = []
    seen_products: set[str] = set()
    for opportunity in stage_opportunities(offer or {}, STAGE_CHECKOUT):
        product_id = str(opportunity.get("product_id") or "")
        price_id = str(opportunity.get("price_id") or "")
        if not product_id or not price_id or product_id in seen_products:
            continue
        product = products_by_id.get(product_id) or {}
        price = _price(product, price_id)
        if _sellable(product, price, key_mode):
            continue
        seen_products.add(product_id)
        out.append({"product": product, "price": price, "product_id": product_id, "price_id": price_id})
    return out


def resolve(offer: dict[str, Any], products_by_id: dict[str, Any], wanted: list[Any], *,
            key_mode: str, currency: str) -> list[dict[str, Any]]:
    """The chosen add-ons as resolved sale lines, in the order requested. Raises `BumpUnavailable`.

    `currency` is the order's; an add-on priced in another is refused. Empty skips the check (a shipping
    quote prices a parcel and has no order currency; checkout enforces it).

    Each line has the shape `pricing.resolve_offer` gives its items, plus `order_bump: True` and the price's
    `shipping_surcharge`, so everything downstream -- the fee context, the shipping quote, COGS, the payload --
    treats it as one more line of the sale.

    `wanted` is `requested(...)`'s pairs; a bare price id means one. More than one of an add-on the merchant
    sells singly is refused, never quietly cut to one -- the buyer would pay for something other than what
    they chose.
    """
    if not wanted:
        return []
    by_price = {entry["price_id"]: entry for entry in offered(offer, products_by_id, key_mode=key_mode)}
    lines: list[dict[str, Any]] = []
    for want in wanted:
        price_id, quantity = (want, 1) if isinstance(want, str) else (str(want[0]), int(want[1]))
        entry = by_price.get(price_id)
        if entry is None:
            raise BumpUnavailable(f"{price_id!r} is not an add-on this offer sells")
        product, price = entry["product"], entry["price"]
        line_currency = str(price.get("currency") or "usd").lower()
        if currency and line_currency != str(currency).lower():
            raise BumpUnavailable(f"{price_id!r} is priced in {line_currency}, the order in {currency}")
        if not 1 <= quantity <= MAX_BUMP_QUANTITY:
            raise BumpUnavailable(f"{price_id!r} quantity {quantity} is not 1-{MAX_BUMP_QUANTITY}")
        if quantity > 1 and not allows_multiple(price):
            raise BumpUnavailable(f"{price_id!r} is sold one per order")
        unit_amount = int(price.get("unit_amount") or 0)
        lines.append({
            "kind": "product",
            "product_id": entry["product_id"],
            "service_id": "",
            "product_name": str(product.get("name") or ""),
            "price_id": price_id,
            "currency": line_currency,
            "unit_amount": unit_amount,
            "quantity": quantity,
            "price_quantity": int(price.get("quantity") or 1),
            "label": str(price.get("label") or ""),
            "context": ORDER_BUMP_CONTEXT,
            "line_amount": unit_amount * quantity,
            "selectable": False,
            "recurring": {},
            "trial_period_days": 0,
            "trial_price": 0,
            "order_bump": True,
            "shipping_surcharge": max(0, int(price.get("shipping_surcharge") or 0)),
        })
    return lines


def with_bumps(resolved: dict[str, Any], bump_lines: list[dict[str, Any]]) -> dict[str, Any]:
    """`resolved` with the chosen add-ons appended and the subtotal grown by their merchandise.

    The subtotal is what `fees.build_fee_context` charges the platform fee on, so this is the line that makes
    Stripe collect the fee on a bump (B1.4). Postage folded in as a surcharge is NOT merchandise and is not
    counted here -- it is added to the Stripe line later, only when shipping does not already cover the parcel.
    """
    if not bump_lines:
        return resolved
    return {
        **resolved,
        "items": list(resolved.get("items") or []) + list(bump_lines),
        "subtotal": int(resolved.get("subtotal") or 0) + sum(int(l["line_amount"]) for l in bump_lines),
    }


def quote_lines(bump_lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The add-ons as shipping-quote lines, the shape the quote endpoint and checkout both fingerprint."""
    return [{"product_id": l["product_id"], "price_id": l["price_id"], "quantity": int(l.get("quantity") or 1)}
            for l in bump_lines]


def key_mode(offer: dict[str, Any] | None) -> str:
    """The Stripe mode of the key a checkout for this offer uses, as `build_checkout_payload` decides it."""
    return "live" if (offer or {}).get("stripe_mode") == "live" else "test"


def ships_physical(product: dict[str, Any] | None) -> bool:
    """Whether this product goes in a parcel -- the add-ons whose selection changes the shipping quote."""
    product = product or {}
    return (product.get("product_type") == "physical"
            or bool((product.get("fulfillment") or {}).get("requires_shipping")))


def load_products(tenant_id: str, offer: dict[str, Any], products_by_id: dict[str, Any], products_repo: Any) -> dict[str, Any]:
    """Load the products the offer sells as add-ons, which need not be among its landing items. In place.

    `products_repo` is anything with `get(tenant_id, product_id)`; the caller supplies it, so this stays free
    of I/O of its own.
    """
    for bump in stage_opportunities(offer or {}, STAGE_CHECKOUT):
        bump_product_id = str(bump.get("product_id") or "")
        if bump_product_id and bump_product_id not in products_by_id:
            bump_product = products_repo.get(tenant_id, bump_product_id)
            if bump_product:
                products_by_id[bump_product_id] = bump_product
    return products_by_id


# ---------------------------------------------------------------------------------------------------------
# The Extras step (B1.15): a page of its own between the landing page and Stripe Checkout, generated from the
# offer's existing add-on configuration. The landing page stays about the main product; a buyer who clicks Buy
# Now on an offer with add-ons sees them here, once, before the session is created.
# ---------------------------------------------------------------------------------------------------------

def extras_offered(offer: dict[str, Any] | None, products_by_id: dict[str, Any]) -> list[dict[str, Any]]:
    """The add-ons the Extras step shows for this offer, or [] when the offer has no Extras step.

    The step exists exactly when `offered` is non-empty, except:
      - a TIP JAR: a supporter choosing an amount is not shown products to buy (approved 2026-12-09);
      - a LISTICLE: its buyers shop through the cart drawer, which already offers the add-ons.
    Same list `resolve` accepts, so the step can never present an add-on checkout then refuses.
    """
    from stripe_link.domain.opportunities import derived_offer_type
    from stripe_link.domain.tips import offer_is_tip_jar

    offer = offer or {}
    if derived_offer_type(offer) == "listicle" or offer_is_tip_jar(offer, products_by_id):
        return []
    return offered(offer, products_by_id, key_mode=key_mode(offer))


POSTAGE_ADDED = "added"            # the add-on's postage charge is added to the order, as shown
POSTAGE_AT_CHECKOUT = "at_checkout"  # shipping prices the parcel itself; the add-on carries no separate charge
# A carrier zone prices the parcel only from a QUOTE (the buyer's postcode, via the shipping element). Without
# one Stripe charges no shipping at all, so checkout keeps the add-on's own postage charge.
POSTAGE_UNLESS_QUOTED = "unless_quoted"


def postage_rule(offer: dict[str, Any] | None, shipping_config: dict[str, Any] | None) -> dict[str, Any]:
    """Whether an add-on's postage charge is added at checkout, by destination: `{"default", "countries"}`.

    Mirrors checkout's `_shipping_prices_bumps` so the Extras step shows the postage the buyer will actually
    pay (safeguard 4). Checkout drops the add-on's own postage charge when shipping already prices its parcel:
      - the offer's own shipping options charge PER ITEM (the price rises with the add-on); or
      - with no offer options, the destination's zone is a carrier quote (`live`) or a box price
        (`flat_rate_box`).
    Otherwise -- a flat rate, free shipping, or none -- the add-on's postage charge is the only postage it
    pays, and it is added.

    A carrier zone is UNLESS_QUOTED: it prices the parcel only when the buyer's postcode produced a quote;
    without one there is no shipping charge and the add-on's own is added. The page knows whether it holds a
    quote, so it resolves that (`postage_for(..., quoted=)` here, the same test in the scripts).

    `default` answers for a buyer whose destination is not known yet (and so holds no quote). A
    subscription keeps the charge regardless; the page applies that, knowing the selected price.
    """
    from stripe_link.domain.shipping_charges import options_for
    from stripe_link.domain.shipping_zones import ANYWHERE, FLAT_RATE_BOX, LIVE, zone_countries, zones_of

    one = options_for(offer, item_count=1)
    if one:
        two = options_for(offer, item_count=2)
        rises = min(int(o.get("amount") or 0) for o in two) > min(int(o.get("amount") or 0) for o in one)
        fixed = POSTAGE_AT_CHECKOUT if rises else POSTAGE_ADDED
        return {"default": fixed, "countries": {}, "elsewhere": fixed}

    def mode(zone: dict[str, Any]) -> str:
        kind = str(((zone or {}).get("rule") or {}).get("type") or "").lower()
        if kind == LIVE:
            return POSTAGE_UNLESS_QUOTED
        return POSTAGE_AT_CHECKOUT if kind == FLAT_RATE_BOX else POSTAGE_ADDED

    countries: dict[str, str] = {}
    catch_all: str | None = None
    for zone in zones_of(shipping_config):
        for code in zone_countries(zone):
            if code == ANYWHERE:
                catch_all = catch_all or mode(zone)
            else:
                countries.setdefault(code, mode(zone))  # the first zone listing a country wins (zone_for)
    modes = set(countries.values()) | ({catch_all} if catch_all else set())
    # NO DESTINATION means no quote either, and checkout prices every destination at once: it charges a
    # shipping option (and so drops the add-on's charge) only when every zone is a box price that agrees.
    # Anything else -- a carrier zone, a flat or free one in the mix -- leaves the add-on's charge on, as
    # was found on a dev cart on 2026-12-09 where the page promised "at checkout" and Stripe added $1.50.
    default = POSTAGE_AT_CHECKOUT if modes == {POSTAGE_AT_CHECKOUT} else POSTAGE_ADDED
    # A known destination no zone lists is the catch-all's, when there is one.
    return {"default": default, "countries": countries, "elsewhere": catch_all or default}


def postage_for(rule: dict[str, Any], country: str = "", *, quoted: bool = False) -> str:
    """The mode `postage_rule` gives one destination; `default` when the destination is unknown. A carrier
    zone resolves by whether the buyer holds a shipping quote."""
    code = str(country or "").strip().upper()
    if not code:
        found = rule.get("default") or POSTAGE_ADDED
    else:
        found = ((rule.get("countries") or {}).get(code) or rule.get("elsewhere") or rule.get("default")
                 or POSTAGE_ADDED)
    if found == POSTAGE_UNLESS_QUOTED:
        return POSTAGE_AT_CHECKOUT if quoted else POSTAGE_ADDED
    return found
