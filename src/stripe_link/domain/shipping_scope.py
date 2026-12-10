"""Which lines of a sale are a parcel -- the one place that question is answered
(plans/SHIPPING_MANAGEMENT.md §3.2, Stage 0).

Before this module the question was asked inline in fourteen places and in four different ways. Each of the
four is kept here EXACTLY as it was, under its own name, because Stage 0 changes no behaviour: a product on
which the four disagree is charged and packed today the way it was yesterday. What Stage 0 buys is that the
disagreement is now visible in one file, pinned by tests, and reported to the author before anything is
unified (plans/SHIPPING_MANAGEMENT.md §9.2, decision 15).

The four, and who asks each:

    never_ships        `requires_shipping is False`      the packer, the label gate, readiness, returns
    requires_shipping  `requires_shipping` is truthy     the page composer, publishing, quotability
    is_physical        `product_type == "physical"`      checkout's address collection and unit count
    ships              either of the two above           the shipping-config read, add-ons, the page element

They differ on a product that says `physical` but `requires_shipping: false` (the dashboard writes that for
a physical lead-capture product), on one that requires shipping without being typed `physical`, and on one
that carries no `requires_shipping` at all: the packer INCLUDES such a product, the page composer does not.

Pure: no I/O, no SDKs.
"""
from __future__ import annotations

from typing import Any

PHYSICAL = "physical"


def _fulfillment(product: dict[str, Any] | None) -> dict[str, Any]:
    fulfillment = (product or {}).get("fulfillment")
    return fulfillment if isinstance(fulfillment, dict) else {}


def never_ships(product: dict[str, Any] | None) -> bool:
    """The product said outright that it is not posted. Absent or null is NOT that answer.

    The packer's test: everything else goes in a parcel, including a product with no fulfillment block at
    all, so that an under-described product is over-packed rather than silently left out of the box.
    """
    return _fulfillment(product).get("requires_shipping") is False


def requires_shipping(product: dict[str, Any] | None) -> bool:
    """The product said outright that it IS posted."""
    return bool(_fulfillment(product).get("requires_shipping"))


def is_physical(product: dict[str, Any] | None) -> bool:
    """The product is typed physical, whatever its fulfillment block says."""
    return (product or {}).get("product_type") == PHYSICAL


def ships(product: dict[str, Any] | None) -> bool:
    """Either signal: typed physical, or says it requires shipping."""
    return is_physical(product) or requires_shipping(product)


def physical_units(line: dict[str, Any] | None) -> int:
    """How many things this one line puts in a box: the buyer's quantity times the units the price includes.

    TWO DIFFERENT NUMBERS, multiplied exactly once. A "3 Items" tier is one Stripe line of quantity 1 that
    holds three things, and a buyer may take two of it, which is six. The units a price includes arrive as
    `unit_quantity` on a stored order line and as `price_quantity` on a line resolved for checkout; a line
    carries one or the other, never a product of both.
    """
    line = line or {}
    quantity = max(1, _whole(line.get("quantity"), 1))
    included = _whole(line.get("unit_quantity"), 0) or _whole(line.get("price_quantity"), 0)
    return quantity * max(1, included)


def _whole(value: Any, default: int) -> int:
    """An int, tolerating the `Decimal` a stored document hands back and the junk a request might."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
