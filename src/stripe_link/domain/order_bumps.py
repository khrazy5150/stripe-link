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
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class BumpUnavailable(ValueError):
    """A requested add-on is not one this offer can sell right now. The buyer is told; nothing is charged."""

    code = "bump_unavailable"
    buyer_message = "One of the add-ons is no longer available. Please review your order."


def requested_ids(raw: Any) -> list[str]:
    """The price ids a request names, de-duplicated in order. Accepts "a,b", ["a","b"] or nothing.

    Collapsing repeats here is the "duplicate selection" rule (B1.8): a double-submitted or tampered request
    naming the same add-on twice buys it once, at quantity 1. A malformed id is refused rather than dropped,
    because silently ignoring part of what the buyer asked for is the failure this whole change exists to end.
    """
    if raw is None or raw == "":
        return []
    parts = raw if isinstance(raw, (list, tuple)) else str(raw).split(",")
    out: list[str] = []
    for part in parts:
        value = str(part or "").strip()
        if not value:
            continue
        if not _ID.match(value):
            raise BumpUnavailable(f"malformed add-on id {value[:24]!r}")
        if value not in out:
            out.append(value)
    if len(out) > MAX_BUMPS:
        raise BumpUnavailable(f"{len(out)} add-ons requested; at most {MAX_BUMPS}")
    return out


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


def resolve(offer: dict[str, Any], products_by_id: dict[str, Any], requested: list[str], *,
            key_mode: str, currency: str) -> list[dict[str, Any]]:
    """The chosen add-ons as resolved sale lines, in the order requested. Raises `BumpUnavailable`.

    `currency` is the order's; an add-on priced in another is refused. Empty skips the check (a shipping
    quote prices a parcel and has no order currency; checkout enforces it).

    Each line has the shape `pricing.resolve_offer` gives its items, plus `order_bump: True` and the price's
    `shipping_surcharge`, so everything downstream -- the fee context, the shipping quote, COGS, the payload --
    treats it as one more line of the sale.
    """
    if not requested:
        return []
    by_price = {entry["price_id"]: entry for entry in offered(offer, products_by_id, key_mode=key_mode)}
    lines: list[dict[str, Any]] = []
    for price_id in requested:
        entry = by_price.get(price_id)
        if entry is None:
            raise BumpUnavailable(f"{price_id!r} is not an add-on this offer sells")
        product, price = entry["product"], entry["price"]
        line_currency = str(price.get("currency") or "usd").lower()
        if currency and line_currency != str(currency).lower():
            raise BumpUnavailable(f"{price_id!r} is priced in {line_currency}, the order in {currency}")
        unit_amount = int(price.get("unit_amount") or 0)
        lines.append({
            "kind": "product",
            "product_id": entry["product_id"],
            "service_id": "",
            "product_name": str(product.get("name") or ""),
            "price_id": price_id,
            "currency": line_currency,
            "unit_amount": unit_amount,
            "quantity": 1,
            "price_quantity": int(price.get("quantity") or 1),
            "label": str(price.get("label") or ""),
            "context": ORDER_BUMP_CONTEXT,
            "line_amount": unit_amount,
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
