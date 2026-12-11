"""Which lines of a sale are a parcel, and whose parcel -- the one place that question is answered
(plans/SHIPPING_MANAGEMENT.md §3.2, §9.5).

ONE CLASSIFICATION (Stage 3). Before Stage 0 the question was asked inline in fourteen places and in four
different ways; Stage 0 gathered the four here unchanged; Stage 3 makes them one. Precedence, highest first
(approved 2026-12-10):

    1. `product_type` decides whether a product can ship at all. Only `physical` can.
    2. Within physical, an explicit `requires_shipping: false` wins. Absent or true means it ships.
    3. `shipping_management` is read only for a product that ships. It chooses `platform` or `external`.

    none      digital, service, physical that says it is not shipped     no address, no charge, no parcel
    platform  physical, Junior Bay ships it                               address, charge, parcel, label
    external  physical, the merchant or a supplier ships it               address, charge, NO parcel, NO label

Two shapes sit outside that table and keep the answers they have always had, because nothing new is known
about them:

- **No product document at all** (a line whose product could not be loaded). Not classified. The packer
  still keeps the line -- dropping it would silently shrink the parcel -- and nothing else counts it.
- **A document with no `product_type`.** Product validation refuses these since Stage 3, so this is only an
  older record. Its `requires_shipping` decides: true ships, false does not, absent is the unknown case above.

The four historical question names remain for their callers. They are now the same answer asked four ways,
except `never_ships`, which is deliberately narrower: only an outright "no" keeps a line out of the packer.

Pure: no I/O, no SDKs.
"""
from __future__ import annotations

from typing import Any

PHYSICAL = "physical"

NONE, PLATFORM, EXTERNAL = "none", "platform", "external"
MANAGEMENT = (PLATFORM, EXTERNAL)
# Not a class a product can be given: what an absent or untyped, unanswered document is.
UNKNOWN = ""


def _fulfillment(product: dict[str, Any] | None) -> dict[str, Any]:
    fulfillment = (product or {}).get("fulfillment")
    return fulfillment if isinstance(fulfillment, dict) else {}


def _managed_by(product: dict[str, Any] | None) -> str:
    return EXTERNAL if str(_fulfillment(product).get("shipping_management") or "").strip() == EXTERNAL else PLATFORM


def classify(product: dict[str, Any] | None) -> str:
    """`none`, `platform` or `external` for a product document; `""` when there is nothing to classify."""
    product = product if isinstance(product, dict) else {}
    kind = str(product.get("product_type") or "").strip()
    answer = _fulfillment(product).get("requires_shipping")
    if kind == PHYSICAL:
        return NONE if answer is False else _managed_by(product)
    if kind:
        return NONE
    if answer is False:
        return NONE
    return _managed_by(product) if answer else UNKNOWN


def line_management(line: dict[str, Any] | None, product: dict[str, Any] | None = None) -> str:
    """The class of ONE LINE: what the sale recorded, or -- for a line with no record -- the live product.

    An order line written since Stage 3 carries `shipping_management` (`platform`, `external`), the value
    checkout priced with, so editing the product afterwards cannot change what that order needs. A line
    without it is an older order and behaves exactly as it always did: classified from the product as it is
    now. Nothing is guessed and nothing is rewritten (plans/SHIPPING_MANAGEMENT.md §5.1).
    """
    recorded = str((line or {}).get("shipping_management") or "").strip()
    if recorded in MANAGEMENT:
        return recorded
    return classify(product)


# ---------------------------------------------------------------------------------------------------------
# The snapshot: who ships each physical line, as checkout priced it, carried to the order
# (plans/SHIPPING_MANAGEMENT.md §5.1). Stripe is the only thing that travels from a session to its webhook
# and from a subscription to its renewals, so the answer rides in metadata.
# ---------------------------------------------------------------------------------------------------------

# `price_id:p,price_id:e` -- our price ids, physical lines only. A metadata value holds 500 characters, so a
# long cart continues under `ship_mgmt_2`...; a cart longer than every chunk leaves its last lines without a
# record, and those are classified from the product as an older order's are.
SNAPSHOT_KEYS = ("ship_mgmt", "ship_mgmt_2", "ship_mgmt_3", "ship_mgmt_4")
_SNAPSHOT_CODES = {PLATFORM: "p", EXTERNAL: "e"}
_SNAPSHOT_LIMIT = 500


def snapshot_metadata(lines: list[dict[str, Any]] | None,
                      products_by_id: dict[str, Any] | None) -> dict[str, str]:
    """`{metadata key: value}` recording who ships each physical line of this sale. `{}` when none ship."""
    entries: list[str] = []
    seen: set[str] = set()
    for line in lines or []:
        if not isinstance(line, dict):
            continue
        price_id = str(line.get("price_id") or "").strip()
        kind = line_management(line, (products_by_id or {}).get(str(line.get("product_id") or "")))
        if not price_id or price_id in seen or kind not in _SNAPSHOT_CODES or ":" in price_id or "," in price_id:
            continue
        seen.add(price_id)
        entries.append(f"{price_id}:{_SNAPSHOT_CODES[kind]}")
    out: dict[str, str] = {}
    chunk: list[str] = []
    keys = list(SNAPSHOT_KEYS)
    for entry in entries:
        if chunk and len(",".join(chunk + [entry])) > _SNAPSHOT_LIMIT:
            out[keys.pop(0)] = ",".join(chunk)
            chunk = []
            if not keys:
                return out
        chunk.append(entry)
    if chunk and keys:
        out[keys[0]] = ",".join(chunk)
    return out


def snapshot_from_metadata(metadata: dict[str, Any] | None) -> dict[str, str]:
    """`{our price id: "platform" | "external"}` from a session's or subscription's metadata. Tolerant: an
    entry it cannot read is skipped, and a sale with no record answers `{}` -- which is every older one."""
    codes = {code: kind for kind, code in _SNAPSHOT_CODES.items()}
    out: dict[str, str] = {}
    for key in SNAPSHOT_KEYS:
        for entry in str((metadata or {}).get(key) or "").split(","):
            price_id, _, code = entry.strip().rpartition(":")
            if price_id and code in codes:
                out[price_id] = codes[code]
    return out


# WHETHER A MERCHANT MAY CHOOSE `external`. True from Stage 5: pricing (Stage 3), fulfilment, mixed orders
# and the label safeguards (Stage 4) are all in place behind it. Kept as a switch, not deleted, so the one
# value can be withdrawn without touching the rules that read it.
EXTERNAL_SELECTABLE = True


def _positive(value: Any) -> bool:
    try:
        return float(value or 0) > 0       # float(), because stored numbers arrive as Decimal
    except (TypeError, ValueError):
        return False


def is_measured(product: dict[str, Any] | None) -> bool:
    """Whether a parcel can be worked out for this product: a size AND a weight of its own, or a declared
    box it always ships alone in (with its packed weight). THE definition checkout, the product notice and
    the publishing warning all mean, so they cannot disagree.

    Says nothing about who ships it. A product shipped outside Junior Bay is never asked.
    """
    fulfillment = _fulfillment(product)
    own = fulfillment.get("item_dimensions") if isinstance(fulfillment.get("item_dimensions"), dict) else {}
    if all(_positive(own.get(field)) for field in ("length_in", "width_in", "height_in")) and _positive(
            own.get("weight_lb") or fulfillment.get("weight_lb")):
        return True
    declared = fulfillment.get("dimensions") if isinstance(fulfillment.get("dimensions"), dict) else {}
    return bool(fulfillment.get("ships_alone")) and _positive(fulfillment.get("weight_lb")) and all(
        _positive(declared.get(field)) for field in ("length_in", "width_in", "height_in"))


def unmeasured_platform(lines: list[dict[str, Any]] | None,
                        products_by_id: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The lines Junior Bay would have to pack and cannot: `[{product_id, name, units}]`.

    plans/SHIPPING_MANAGEMENT.md §9.12. Only a method that prices a PARCEL cares (by carrier, or by box);
    `shipping_charges.resolve_options` is where that is decided. A line whose product is not in the map is
    not listed: nothing is known about it, and that case keeps its own answer.
    """
    out: list[dict[str, Any]] = []
    for line in lines or []:
        if not isinstance(line, dict):
            continue
        product_id = str(line.get("product_id") or "")
        product = (products_by_id or {}).get(product_id)
        if not product or line_management(line, product) != PLATFORM or is_measured(product):
            continue
        out.append({"product_id": product_id, "name": str(product.get("name") or product_id),
                    "units": physical_units(line)})
    return out


def unmeasured_units(lines: list[dict[str, Any]] | None, products_by_id: dict[str, Any] | None) -> int:
    return sum(item["units"] for item in unmeasured_platform(lines, products_by_id))


def normalize_product(document: dict[str, Any] | None) -> None:
    """State what an unanswered physical product means, in place, before it is validated and stored.

    A physical product with no `requires_shipping` ships (precedence rule 2). Writing `true` makes the
    record say so, instead of leaving every reader to apply the default. Nothing else is touched, and an
    explicit `false` is the merchant's answer and stays.
    """
    if not isinstance(document, dict) or document.get("product_type") != PHYSICAL:
        return
    fulfillment = document.get("fulfillment")
    if isinstance(fulfillment, dict) and fulfillment.get("requires_shipping") is None:
        fulfillment["requires_shipping"] = True


def never_ships(product: dict[str, Any] | None) -> bool:
    """The product is not posted. An absent or unanswered document is NOT that answer.

    The packer's test: everything else goes in a parcel, including a product with no document at all, so
    that an under-described product is over-packed rather than silently left out of the box.
    """
    return classify(product) == NONE


def ships(product: dict[str, Any] | None) -> bool:
    """The product is a physical thing going to an address, whoever posts it."""
    return classify(product) in MANAGEMENT


# The same answer under the names their callers have always used.
requires_shipping = ships
is_physical = ships


def is_external(product: dict[str, Any] | None) -> bool:
    """Shipped, but not by Junior Bay: it is charged for and never packed, rated or labelled."""
    return classify(product) == EXTERNAL


def is_platform(product: dict[str, Any] | None) -> bool:
    """Shipped by Junior Bay: the only class that goes in a parcel."""
    return classify(product) == PLATFORM


def unit_split(lines: list[dict[str, Any]] | None, products_by_id: dict[str, Any] | None) -> dict[str, int]:
    """`{platform, external}` physical units across these lines, each line counted once.

    The two numbers every mixed sale is priced from: the platform units are what gets packed, the external
    units are what the zone's external fallback is charged for (plans/SHIPPING_MANAGEMENT.md §4.3).
    """
    counts = {PLATFORM: 0, EXTERNAL: 0}
    for line in lines or []:
        if not isinstance(line, dict):
            continue
        kind = line_management(line, (products_by_id or {}).get(str(line.get("product_id") or "")))
        if kind in counts:
            counts[kind] += physical_units(line)
    return counts


def physical_units(line: dict[str, Any] | None) -> int:
    """How many things this one line puts in a box: the buyer's quantity times the units the price includes.

    TWO DIFFERENT NUMBERS, multiplied exactly once. A "3 Items" tier is one Stripe line of quantity 1 that
    holds three things, and a buyer may take two of it, which is six. The units a price includes arrive as
    `unit_quantity` on a stored order line and as `price_quantity` on a line resolved for checkout; a line
    carries one or the other, never a product of both.
    """
    line = line or {}
    quantity = max(1, _whole(line.get("quantity"), 1))
    return quantity * max(1, included_units(line))


# The three names the units a price includes travel under. `unit_quantity` is an order line's tier size
# (it also feeds the ledger's unit count); `shipping_unit_quantity` is the same fact for a line the offer's
# tiers do not describe, kept apart so that recording it changes no report; `price_quantity` is a line
# resolved for checkout.
_INCLUDED_KEYS = ("unit_quantity", "shipping_unit_quantity", "price_quantity")


def included_units(line: dict[str, Any] | None) -> int:
    """How many things ONE of this line's price holds. 1 unless the line says otherwise."""
    for key in _INCLUDED_KEYS:
        value = _whole((line or {}).get(key), 0)
        if value > 0:
            return value
    return 1


def shipping_lines(lines: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """The same lines with `quantity` restated as PHYSICAL units, for everything that packs or counts.

    The one conversion every shipping consumer shares: the quote, checkout's re-pack and fingerprint, the
    box price, the per-item count and the label. A returned line no longer carries the units its price
    includes, so nothing downstream can multiply a second time. Every other key is kept.

    PURCHASE quantity is a different number and is not touched anywhere else: Stripe's line quantity, the
    merchandise amount, the platform fee and an add-on's own shipping charge all still read the original
    lines (plans/SHIPPING_MANAGEMENT.md §9.2, decision 15).
    """
    out = []
    for line in lines or []:
        if not isinstance(line, dict):
            continue
        restated = {key: value for key, value in line.items() if key not in _INCLUDED_KEYS}
        restated["quantity"] = physical_units(line)
        out.append(restated)
    return out


def _whole(value: Any, default: int) -> int:
    """An int, tolerating the `Decimal` a stored document hands back and the junk a request might."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
