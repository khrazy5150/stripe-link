"""Can this order be shipped, and if not, whose problem is it?

plans/ORDER_FULFILMENT.md keeps three gates deliberately distinct, because conflating them is what produces
the unactionable "Rates Unavailable" with no path forward:

  TENANT gate   no provider key, no ship-from address     blocks EVERY row -- one banner, not forty rows.
                                                          Already answered by `label_readiness`.
  ORDER gate    no address, wrong country, already gone    blocks this row and the tenant cannot fix it.
                                                          Not a failure: it simply is not a parcel.
  PRODUCT gate  an item with no dimensions                 blocks this row and the tenant CAN fix it --
                                                          the only gate that earns a call to action, and
                                                          it names the product rather than saying
                                                          "package required".

Everything here is pure. The handler joins the documents; this decides what they mean.
"""
from typing import Any

from stripe_link.domain import shipping_scope
from stripe_link.domain.address_validation import blocking_reason
from stripe_link.domain.carriers import carrier_registry, find_service
from stripe_link.domain.receipting.model import is_confirmed_order
from stripe_link.domain.shipping_quotes import destination_changed

# An order whose payment Stripe has not confirmed (a delayed method that slipped past the platform block).
# Nothing ships on money that may never arrive (plans/PAYMENT_METHOD_SETTINGS.md §8a).
PAYMENT_NOT_CONFIRMED = "This order's payment hasn't been confirmed. Don't ship it yet."

# Where a label can be bought today. Checkout already allows CA (handlers/checkout.py), so a Canadian order
# can arrive that we cannot label without a customs declaration -- it must be refused HERE, in the row,
# rather than at the moment money is spent.
LABELABLE_COUNTRIES = ("US",)

NOT_SHIPPABLE = "not_shippable"
NEEDS_INFO = "needs_info"
READY = "ready"
SHIPPED = "shipped"
# A physical order with nothing of ours to pack: every item ships outside Junior Bay. Not "Needs info" --
# nothing is missing -- and not "Ready", because there is no label to buy. It waits for Mark shipped.
AWAITING_SHIPMENT = "awaiting_shipment"
# One part has gone and the other has not (plans/SHIPPING_MANAGEMENT.md §5.3).
PARTIALLY_SHIPPED = "partially_shipped"

# The two parts an order can have. A shipment says which it covers; one written before parts existed says
# nothing and covers everything, which is what it always meant.
PLATFORM = shipping_scope.PLATFORM
EXTERNAL = shipping_scope.EXTERNAL
COVERS_ALL = "all"
PARTS = (PLATFORM, EXTERNAL)
SHIPPED_STATUSES = ("purchased", "shipped")
# Statuses that are a claim or a quote, not a parcel: rates held for a purchase, and a purchase in flight.
PENDING_STATUSES = ("draft",)


def product_index(products: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    """Every id a line might name -> the product document.

    An order line carries `stripe_product_id` and `stripe_price_id`; `packable_items()` keys on our own
    `product_id`. Without this an order cannot be packed at all, however well measured its products are.
    """
    index: dict[str, dict[str, Any]] = {}
    for product in products or []:
        if not isinstance(product, dict):
            continue
        for key in (product.get("product_id"), product.get("stripe_product_id")):
            identifier = str(key or "").strip()
            if identifier:
                index.setdefault(identifier, product)
        for price in product.get("prices") or []:
            identifier = str((price or {}).get("stripe_price_id") or "").strip()
            if identifier:
                index.setdefault(identifier, product)
    return index


def resolve_order_lines(order: dict[str, Any], index: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Order lines with `product_id` filled in wherever the catalogue can be reached.

    A line we cannot resolve is KEPT, with no product_id. Dropping it would silently shrink the parcel --
    the packer would quote postage for two items when three are going in the box.
    """
    resolved = []
    for line in order.get("line_items") or []:
        if not isinstance(line, dict):
            continue
        product = None
        for key in ("product_id", "stripe_product_id", "stripe_price_id"):
            product = index.get(str(line.get(key) or "").strip())
            if product:
                break
        entry = dict(line)
        if product:
            entry["product_id"] = str(product.get("product_id") or "")
        # HOW MANY THINGS ARE ACTUALLY IN THE BOX. A tiered offer prices 3 of something as ONE Stripe
        # Price, so Stripe reports `quantity: 1` and the packer sized the parcel for a single unit -- a
        # box too small and a label too cheap, which the carrier re-bills weeks later. The buyer's own
        # quote was right (the landing page passes the tier's quantity to `shipping_quote`), so the two
        # halves of the same sale disagreed. Found 2026-10-06, the moment `unit_quantity` existed to
        # compare against.
        #
        # Multiplied, not replaced: a buyer can take two of the "3 Items" tier, and that is six.
        if shipping_scope.included_units(line) > 1:
            entry["quantity"] = shipping_scope.physical_units(line)
        resolved.append(entry)
    if resolved:
        return resolved
    # Older orders and renewals carry a `product` block instead of line_items.
    product_block = order.get("product") or {}
    identifier = str(product_block.get("product_id") or "").strip()
    if identifier:
        return [{"product_id": identifier, "quantity": 1, "name": product_block.get("name") or "",
                 # A one-click purchase records who ships it here (`handlers/upsell.upsell_order`).
                 **({"shipping_management": product_block["shipping_management"]}
                    if product_block.get("shipping_management") else {})}]
    return []


def _address_country(order: dict[str, Any]) -> str:
    address = order.get("shipping_address") or {}
    return str(address.get("country") or "").strip().upper()


def order_gate(order: dict[str, Any], *, shipment: dict[str, Any] | None = None,
               countries: tuple[str, ...] = LABELABLE_COUNTRIES) -> list[str]:
    """Why this order is not a parcel the tenant can act on. Empty means nothing here stands in the way.

    None of these are the tenant's mistake, so none of them get a call to action.
    """
    reasons = []
    if not (order.get("shipping_address") or {}):
        reasons.append("No shipping address — this order is not a physical shipment.")
    else:
        country = _address_country(order)
        if country and country not in countries:
            reasons.append(
                f"Ships to {country}. International labels are not supported yet — "
                "mark it shipped manually once you have posted it.")
        # Structurally complete is not the same as deliverable, and only a carrier can answer the
        # second. The verdict is stored on the order rather than recomputed, so this stays free.
        undeliverable = blocking_reason(order)
        if undeliverable:
            reasons.append(undeliverable)
    status = str(order.get("payment_status") or order.get("status") or "").strip().lower()
    if not is_confirmed_order(order):
        # The same predicate `buy_label` refuses on, so the row and the button cannot disagree.
        reasons.append(PAYMENT_NOT_CONFIRMED)
    if status in {"refunded", "cancelled", "canceled"}:
        reasons.append(f"Order is {status}.")
    if (shipment or {}).get("status") in {"purchased", "shipped"}:
        reasons.append("Already shipped.")
    return reasons


def product_gate(lines: list[dict[str, Any]], products_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """What is missing from the CATALOGUE before this order can be packed.

    Returns the products to fix, not a sentence, because this gate is the one with a call to action and the
    screen needs the ids to link to.
    """
    unmeasured: list[dict[str, str]] = []
    unresolved = 0
    for line in lines or []:
        product_id = str(line.get("product_id") or "").strip()
        product = products_by_id.get(product_id) if product_id else None
        if not product:
            unresolved += 1
            continue
        fulfillment = product.get("fulfillment") or {}
        # Not posted, or posted outside Junior Bay: neither goes in our parcel, so neither needs a size.
        # The line's own record wins where it has one (plans/SHIPPING_MANAGEMENT.md §5.1).
        if shipping_scope.line_management(line, product) in (shipping_scope.NONE, shipping_scope.EXTERNAL):
            continue
        own = fulfillment.get("item_dimensions") or {}
        has_own = all(own.get(field) for field in ("length_in", "width_in", "height_in"))
        # A declared box is the EXCEPTION route and it is still a complete answer: an item that always
        # ships alone in a known box needs no dimensions of its own.
        # The box lives under `dimensions`, where `packable_items` reads it. This looked one level up, found
        # nothing, and so the exception never applied (plans/SHIPPING_MANAGEMENT.md D5).
        declared = fulfillment.get("dimensions") or {}
        ships_alone_with_box = bool(fulfillment.get("ships_alone")) and all(
            declared.get(field) for field in ("length_in", "width_in", "height_in"))
        if not has_own and not ships_alone_with_box:
            unmeasured.append({
                "product_id": product_id,
                "name": str(product.get("name") or product_id),
            })
    return {"unmeasured": unmeasured, "unresolved_lines": unresolved}


def general_gate(order: dict[str, Any]) -> list[str]:
    """Why NOTHING about this order should leave, however it ships. A subset of `order_gate`: the reasons
    that are about the order and its money, not about whether a label can be printed for it."""
    reasons = []
    if not (order.get("shipping_address") or {}):
        reasons.append("No shipping address — this order is not a physical shipment.")
    reasons.extend(payment_gate(order))
    return reasons


def payment_gate(order: dict[str, Any]) -> list[str]:
    """Unconfirmed, refunded or cancelled. The one test the label AND Mark shipped both refuse on."""
    reasons = []
    if not is_confirmed_order(order):
        reasons.append(PAYMENT_NOT_CONFIRMED)
    # BOTH fields, each on its own. `payment_status` says what happened to the money and `status` what
    # happened to the order, and an order cancelled while its payment still reads "paid" is cancelled.
    stopped = next((value for value in (_lowered(order.get("payment_status")), _lowered(order.get("status")))
                    if value in {"refunded", "cancelled", "canceled"}), "")
    if stopped:
        reasons.append(f"Order is {'cancelled' if stopped == 'canceled' else stopped}.")
    return reasons


def _lowered(value: Any) -> str:
    return str(value or "").strip().lower()


def shipment_orders(shipment: dict[str, Any] | None) -> set[str] | None:
    """The orders this shipment says it carried, or None for a record from before it said (= every order
    it was ever read with, as it always meant)."""
    named = (shipment or {}).get("order_ids")
    if not isinstance(named, list) or not named:
        return None
    return {str(order_id) for order_id in named if order_id}


def shipment_applies(shipment: dict[str, Any] | None, order_id: Any) -> bool:
    named = shipment_orders(shipment)
    return named is None or str(order_id or "") in named


def shipping_together(order: dict[str, Any], group: list[dict[str, Any]] | None,
                      shipments: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The orders whose items go out WITH this one, first order first. Always contains `order`.

    A follow-on purchase rides in the first order's box, but each order is its own payment. **Every order
    must pass the payment and cancellation test on its own**: a confirmed first order does not vouch for a
    follow-on purchase whose money has not arrived, and a cancelled one takes nothing with it. An order
    that fails stands alone (and is refused by its own gate); the rest ship without it.

    An order that only became shippable AFTER the others had gone also stands alone, so it can never
    inherit a shipment that did not carry it. That is known from the shipment, which names its orders.
    """
    order_id = str((order or {}).get("order_id") or "")
    members = [m for m in (group or []) if isinstance(m, dict)]
    if payment_gate(order) or not any(str(m.get("order_id") or "") == order_id for m in members):
        return [order]
    able = [m for m in members if not payment_gate(m)]
    named: set[str] = set()
    for shipment in shipments or []:
        if isinstance(shipment, dict) and is_outbound(shipment) and (
                has_shipped(shipment) or str(shipment.get("status") or "") == "purchasing"):
            named |= shipment_orders(shipment) or set()
    if named:
        if order_id not in named:
            return [order]
        able = [m for m in able if str(m.get("order_id") or "") in named]
    return able or [order]


def label_gate(order: dict[str, Any], *, countries: tuple[str, ...] = LABELABLE_COUNTRIES) -> list[str]:
    """Why a LABEL cannot be bought for an order that could otherwise ship. Says nothing about an item the
    merchant posts some other way: their supplier does not need our carrier to reach Canada."""
    reasons = []
    if not (order.get("shipping_address") or {}):
        return reasons
    country = _address_country(order)
    if country and country not in countries:
        reasons.append(
            f"Ships to {country}. International labels are not supported yet — "
            "mark it shipped manually once you have posted it.")
    undeliverable = blocking_reason(order)
    if undeliverable:
        reasons.append(undeliverable)
    return reasons


def shipment_covers(shipment: dict[str, Any] | None) -> str:
    """`platform`, `external` or `all`. A shipment with no record covers everything: every one written
    before an order could have two parts shipped the whole order, and still does."""
    covers = str((shipment or {}).get("covers") or "").strip()
    return covers if covers in PARTS else COVERS_ALL


def is_outbound(shipment: dict[str, Any] | None) -> bool:
    return str((shipment or {}).get("kind") or "outbound") == "outbound"


def has_shipped(shipment: dict[str, Any] | None) -> bool:
    return str((shipment or {}).get("status") or "") in SHIPPED_STATUSES


def covered_parts(shipments: list[dict[str, Any]] | None) -> set[str]:
    """The parts that have gone, from every outbound shipment that is a bought label or a recorded post."""
    covered: set[str] = set()
    for shipment in shipments or []:
        if not isinstance(shipment, dict) or not is_outbound(shipment) or not has_shipped(shipment):
            continue
        covers = shipment_covers(shipment)
        covered.update(PARTS if covers == COVERS_ALL else (covers,))
    return covered


def order_parts(lines: list[dict[str, Any]] | None,
                products_by_id: dict[str, dict[str, Any]] | None) -> dict[str, Any]:
    """The physical lines, split by who ships them. `{platform: [...], external: [...], none, unresolved}`.

    The line's own record decides where it has one. A line with neither a record nor a product we can read
    stays in the platform part and is counted `unresolved`, exactly as the product gate has always treated
    it: something of unknown size that the tenant has to look at, never something quietly left out.
    """
    parts: dict[str, Any] = {PLATFORM: [], EXTERNAL: [], "none": 0, "unresolved": 0}
    for line in lines or []:
        if not isinstance(line, dict):
            continue
        product_id = str(line.get("product_id") or "").strip()
        product = (products_by_id or {}).get(product_id) if product_id else None
        kind = shipping_scope.line_management(line, product)
        if kind == shipping_scope.NONE:
            parts["none"] += 1
            continue
        item = {
            "product_id": product_id,
            "price_id": str(line.get("price_id") or line.get("stripe_price_id") or ""),
            "quantity": max(1, int(line.get("quantity") or 1)),
            "name": str((product or {}).get("name") or line.get("name") or product_id),
        }
        if kind == EXTERNAL:
            parts[EXTERNAL].append(item)
            continue
        if not product:
            parts["unresolved"] += 1
        parts[PLATFORM].append(item)
    return parts


def _names(items: list[dict[str, Any]]) -> str:
    seen: list[str] = []
    for item in items or []:
        name = str(item.get("name") or item.get("product_id") or "").strip()
        if name and name not in seen:
            seen.append(name)
    return _and_more(seen) if seen else "items"


def order_fulfilment_state(
    order: dict[str, Any],
    *,
    products_by_id: dict[str, dict[str, Any]] | None = None,
    index: dict[str, dict[str, Any]] | None = None,
    shipment: dict[str, Any] | None = None,
    shipments: list[dict[str, Any]] | None = None,
    group: list[dict[str, Any]] | None = None,
    countries: tuple[str, ...] = LABELABLE_COUNTRIES,
) -> dict[str, Any]:
    """One order's fulfilment state, computed once on the server.

    The screen must never compute this itself: the buy endpoint and the row would then be able to disagree
    about whether an order is eligible, and the tenant would find out which was right by pressing a button.

    `shipments` is EVERY shipment of the order (and of the orders that ship with it), not the newest one:
    an order can have two parts, each shipped by its own record (plans/SHIPPING_MANAGEMENT.md §5.3).
    `shipment` alone is still accepted and means "the only one". `group` is the orders sharing the parcel,
    parent first; the parts are read across all of them, because the parcel is.
    """
    index = index if index is not None else {}
    products_by_id = products_by_id if products_by_id is not None else {}
    lines = resolve_order_lines(order, index)
    if shipments is None:
        shipments = [shipment] if shipment else []
    whole_group = [m for m in (group or []) if isinstance(m, dict)]
    if whole_group:
        # Only the orders that may actually ship with this one, each judged on its own money.
        group = shipping_together(order, whole_group, shipments)
    held_back = [m for m in whole_group
                 if payment_gate(m) and str(m.get("order_id") or "") != str(order.get("order_id") or "")]
    together = {str(m.get("order_id") or "") for m in (group or [order])}
    shipments = [s for s in shipments if isinstance(s, dict)
                 and any(shipment_applies(s, order_id) for order_id in together)]
    real = [s for s in shipments if str(s.get("status") or "") not in PENDING_STATUSES]
    if shipment is None and real:
        # For the cells that show ONE carrier and ONE tracking link: the newest, as it always was.
        shipment = max(real, key=lambda s: int(s.get("updated_at") or 0))

    part_lines = lines
    if group and len(group) > 1:
        part_lines = [line for member in group for line in resolve_order_lines(member, index)]
    parts = order_parts(part_lines, products_by_id)
    present = [part for part in PARTS if parts[part]]
    covered = covered_parts(real)
    outstanding = [part for part in present if part not in covered]
    any_shipped = bool(covered)

    general = general_gate(order)
    label_blocked = label_gate(order, countries=countries)
    gate_products = product_gate(lines, products_by_id)
    unmeasured = bool(gate_products["unmeasured"] or gate_products["unresolved_lines"])
    # Every line was read and none of them is posted: a download with an address on it is not a parcel
    # (D7). An order whose lines could not be read at all says nothing, and keeps its old answer.
    nothing_ships = bool(part_lines) and not present and parts["none"] == len(part_lines)

    blocked: list[str] = []
    if any_shipped and not outstanding:
        status = SHIPPED
        blocked = general + label_blocked + ["Already shipped."]
    elif general:
        status, blocked = NOT_SHIPPABLE, general + label_blocked
    elif nothing_ships:
        status, blocked = NOT_SHIPPABLE, ["Nothing in this order needs shipping."]
    elif any_shipped:
        status = PARTIALLY_SHIPPED
    elif present == [EXTERNAL]:
        status = AWAITING_SHIPMENT
    elif label_blocked:
        status, blocked = NOT_SHIPPABLE, label_blocked
    elif unmeasured:
        status = NEEDS_INFO
    else:
        status = READY

    platform_due = PLATFORM in outstanding or (not present and not any_shipped)
    needs_info = unmeasured and platform_due and status in (NEEDS_INFO, PARTIALLY_SHIPPED) and not label_blocked
    reasons = list(blocked)
    if status == PARTIALLY_SHIPPED:
        if PLATFORM in outstanding:
            reasons.append(f"Still to ship: {_names(parts[PLATFORM])}.")
            reasons.extend(label_blocked)
        if EXTERNAL in outstanding:
            reasons.append(f"Still to ship: {_names(parts[EXTERNAL])} — shipped outside Junior Bay. "
                           "Mark it shipped when it has gone.")
    elif status == AWAITING_SHIPMENT:
        reasons.append("Shipped outside Junior Bay. Mark it shipped when it has gone.")
    elif status in (READY, NEEDS_INFO) and EXTERNAL in outstanding:
        reasons.append(f"{_names(parts[EXTERNAL])} ship{'s' if len(parts[EXTERNAL]) == 1 else ''} outside "
                       "Junior Bay and will not be in this parcel.")
    if held_back and not general and status != SHIPPED:
        reasons.append(
            f"{len(held_back)} additional purchase{'' if len(held_back) == 1 else 's'} for this customer "
            "cannot ship yet (payment not confirmed, refunded or cancelled) and "
            f"{'is' if len(held_back) == 1 else 'are'} not included.")
    if needs_info:
        names = [item["name"] for item in gate_products["unmeasured"]]
        if names:
            one = len(names) == 1
            reasons.append(
                f"{_and_more(names)} {'has' if one else 'have'} no size — "
                f"add {'its' if one else 'their'} measurements to buy a label.")
        if gate_products["unresolved_lines"]:
            # Not the tenant's mistake and not fixable from the products screen, so say what it IS: the
            # line names a Stripe product this catalogue does not hold (a deleted product, or a test-mode
            # sale being read by the production backend).
            reasons.append(
                f"{gate_products['unresolved_lines']} item(s) are not in your catalogue, so this order "
                "cannot be packed automatically.")

    # Only a row with a parcel of OURS still to go can have a label bought for it.
    eligible = status == READY or (
        status == PARTIALLY_SHIPPED and PLATFORM in outstanding and not label_blocked and not unmeasured)
    state = {
        "status": status,
        # Selectable in the table. Shipped orders and non-parcels are not failures, they are simply not
        # work; only a row with a platform parcel outstanding can have a label bought for it.
        "eligible": eligible,
        "gate": "order" if blocked and status != SHIPPED else ("product" if needs_info else ""),
        "reasons": reasons,
        # Only when the PRODUCT gate is the live one. An order with nowhere to ship to is not a measuring
        # problem, and offering "+ Add package info" there sends the tenant to fix the wrong thing --
        # they would measure the product and the row would still not be shippable.
        "needs_measurement": gate_products["unmeasured"] if needs_info else [],
        "lines": lines,
        "shipment": shipment or None,
        # WHAT THERE IS TO SHIP, AND WHAT HAS GONE. Absent parts are absent: a platform-only order has no
        # `external` key, so nothing downstream has to tell "none" from "not shipped".
        # Each part that has gone also says HOW: its own carrier, tracking and state. The row used to show
        # the newest shipment for the whole order, so a parcel's tracking vanished the moment the other
        # part was recorded (seen on a paid DEV order, 2026-12-11).
        "parts": {part: _part(parts[part], part, real) for part in present},
        "outstanding": outstanding,
        # Recording a shipment by hand: allowed for whatever has not gone, on money that has arrived.
        "can_mark_shipped": not payment_gate(order) and (bool(outstanding) or (not present and not any_shipped)),
    }
    if len(real) > 1 or (status == PARTIALLY_SHIPPED and real):
        state["shipments"] = sorted(real, key=lambda s: int(s.get("updated_at") or 0))
    # The buyer paid a carrier quote for one postcode and shipped to another. Not a gate -- the order
    # can still be rated, which is how the difference becomes a number -- but the label endpoint will
    # not spend on it until the tenant has seen that number and agreed (shipping_quotes).
    if platform_due and status != SHIPPED and destination_changed(order):
        state["destination_changed"] = destination_changed(order)
    return state


def shipment_name(shipment: dict[str, Any] | None) -> str:
    """What carried it, as a tenant would say it: "UPS Ground", "USPS Ground Advantage".

    A bought label keeps its carrier and service on the rate that was chosen; a shipment recorded by hand
    keeps the keys picked in the form ("usps", "ground_advantage"). Neither is fit to print as stored.
    """
    shipment = shipment or {}
    rate = shipment.get("chosen_rate") if isinstance(shipment.get("chosen_rate"), dict) else {}
    carrier = str(shipment.get("carrier") or rate.get("carrier") or "").strip()
    service = str(shipment.get("service") or rate.get("service") or "").strip()
    known = find_service(carrier, service) if carrier and service else None
    if known:
        return str(known.get("label") or "")
    carrier = str((carrier_registry().get(carrier.lower()) or {}).get("label") or carrier)
    if not service or service.lower() == carrier.lower():
        return carrier
    # The service often names the carrier already ("USPS Ground Advantage"); saying both repeats it.
    return service if service.lower().startswith(carrier.lower()) else f"{carrier} {service}".strip()


def shipment_status(shipment: dict[str, Any] | None) -> dict[str, str] | None:
    """One shipment's own state, or None when it has none worth showing (a draft, a void)."""
    shipment = shipment or {}
    tracked = _TRACKING.get(str(shipment.get("tracking_status") or "").strip().upper())
    if tracked:
        # The CARRIER's own sentence for the latest scan as the note -- "Left with resident", "Delivery
        # attempted, no answer". It was "" here while nothing wrote a tracking status at all; now that
        # `domain/tracking.py` feeds this, an empty note would store the one line a tenant chasing a
        # parcel actually wants and never show it.
        return _status(tracked, str(shipment.get("tracking_detail") or ""))
    status = str(shipment.get("status") or "")
    if status == "failed":
        # The carrier's sentence, not the record around it. A failed purchase stores `{"at", "message"}`,
        # and printing that whole put a Python dict on the Orders screen (a paid DEV order, 2026-12-11).
        error = shipment.get("error")
        if isinstance(error, dict):
            error = error.get("message")
        return _status("failed", str(error or ""))
    if status == "shipped":
        # Marked shipped by hand. We have no carrier scan, so "in transit" is the honest ceiling.
        return _status("in_transit", "")
    if status == "purchased":
        return _status("label_purchased", "")
    return None


def _part(items: list[dict[str, Any]], part: str, shipments: list[dict[str, Any]]) -> dict[str, Any]:
    """One part of the order: what is in it, whether it has gone, and the shipment that took it."""
    took = [s for s in shipments if is_outbound(s) and has_shipped(s)
            and shipment_covers(s) in (part, COVERS_ALL)]
    entry: dict[str, Any] = {"items": items, "shipped": bool(took)}
    if took:
        shipment = max(took, key=lambda s: int(s.get("updated_at") or 0))
        cost = shipment.get("cost") if isinstance(shipment.get("cost"), dict) else None
        entry["shipment"] = {
            "shipment_id": str(shipment.get("shipment_id") or ""),
            "name": shipment_name(shipment),
            "tracking_number": str(shipment.get("tracking_number") or ""),
            "tracking_url": str(shipment.get("tracking_url") or ""),
            "label_url": str(shipment.get("label_url") or ""),
            "shipped_at": shipment.get("shipped_at") or shipment.get("purchased_at") or "",
            "cost": cost if cost and cost.get("amount") else None,
            "delivery": shipment_status(shipment) or _status("in_transit", ""),
        }
    return entry


def _and_more(names: list[str], shown: int = 2) -> str:
    if len(names) <= shown:
        return " and ".join(names) if len(names) == 2 else ", ".join(names)
    return f"{', '.join(names[:shown])} and {len(names) - shown} more"


# --- delivery status -------------------------------------------------------------------------------
# What the Orders table's Status column says. This is the DELIVERY story, not the payment one: a refunded
# order can still be in transit, and a paid one can be undeliverable.

NOT_SHIPPABLE_LABEL = "Not Shippable"

# key -> (label, badge class). Ordered roughly as a parcel progresses.
DELIVERY_STATUSES = {
    NOT_SHIPPABLE: (NOT_SHIPPABLE_LABEL, "inactive"),
    NEEDS_INFO: ("Needs info", "warning"),
    READY: ("Ready to ship", "active"),
    AWAITING_SHIPMENT: ("Awaiting shipment", "active"),
    PARTIALLY_SHIPPED: ("Partially shipped", "warning"),
    "label_purchased": ("Label purchased", "active"),
    "in_transit": ("In transit", "active"),
    "delivered": ("Delivered", "active"),
    "returned": ("Returned", "warning"),
    "failed": ("Label failed", "archived"),
}

# What a carrier's tracking vocabulary means to us. Providers differ in casing and in the exact words, so
# the mapping is explicit rather than a lowercase-and-hope.
_TRACKING = {
    "DELIVERED": "delivered",
    "TRANSIT": "in_transit",
    "IN_TRANSIT": "in_transit",
    "PRE_TRANSIT": "label_purchased",
    "RETURNED": "returned",
    "RETURN_TO_SENDER": "returned",
    "FAILURE": "failed",
}


# How far along a shipped part is, for choosing which of two to report. A return needs the tenant before
# anything else does, so it comes first.
_PROGRESS = {"returned": 0, "label_purchased": 1, "in_transit": 2, "delivered": 3}


def delivery_status(order: dict[str, Any], state: dict[str, Any] | None = None) -> dict[str, str]:
    """The Status cell: `{key, label, badge, note}`.

    **"Not Shippable" is a terminal fact about the ORDER, not a step it is stuck on** -- a download, a
    service, an order with no address, an address too incomplete to label, or a country we cannot label
    to. It is deliberately NOT the same as "Needs info", which is a physical order whose product has not
    been measured yet: that one becomes shippable the moment the tenant types some dimensions, and telling
    them it is unshippable would send them looking for the wrong fix.

    Tracking, when a provider has told us any, outranks our own view: once a carrier says delivered, what
    our gates think about measurements stopped mattering.
    """
    state = state if state is not None else (order.get("fulfilment") or {})
    shipment = state.get("shipment") or {}

    if str(state.get("status") or "") == PARTIALLY_SHIPPED:
        # One part's tracking is not the order's story while the other part has not left.
        return _status(PARTIALLY_SHIPPED, "; ".join(state.get("reasons") or []))

    # Both parts have gone, each by its own shipment. The order is only as far along as the part that is
    # furthest behind: "Delivered" on the strength of one parcel is not true of the other.
    theirs = [part["shipment"]["delivery"] for part in (state.get("parts") or {}).values()
              if isinstance(part, dict) and isinstance(part.get("shipment"), dict)
              and isinstance(part["shipment"].get("delivery"), dict)]
    if len(theirs) > 1:
        return dict(min(theirs, key=lambda shown: _PROGRESS.get(str(shown.get("key") or ""), 0)))

    own = shipment_status(shipment)
    if own:
        return own

    key = str(state.get("status") or NOT_SHIPPABLE)
    note = "; ".join(state.get("reasons") or [])
    if key not in DELIVERY_STATUSES:
        key = NOT_SHIPPABLE
    return _status(key, note)


def _status(key: str, note: str) -> dict[str, str]:
    label, badge = DELIVERY_STATUSES.get(key, (NOT_SHIPPABLE_LABEL, "inactive"))
    return {"key": key, "label": label, "badge": badge, "note": note}


def can_buy_label(state: dict[str, Any] | None) -> bool:
    """Whether the Label button does anything: only an order with a parcel of ours still to go."""
    return bool((state or {}).get("eligible"))
