"""Buying a label on the server's terms, not the screen's.

plans/SHIPPING_MANAGEMENT.md §5.5. A label is money that cannot be un-spent, and until Stage 4 the endpoint
that spends it believed four things the browser told it: which parcel, how big, at what rate, and what it
cost. Any of them could be wrong, stale or invented, and the cost went on to the ledger.

Now the client names an order, a parcel number and a rate id, and everything else is the server's:

  - the parcel is re-packed from the order's platform lines;
  - the rates are the ones this server fetched for that parcel and that address, kept on the shipment row as
    a `draft`;
  - the cost is the stored rate's;
  - the row moves `draft` -> `purchasing` -> `purchased` by conditional writes, so two requests cannot both
    reach the carrier.

Everything here is pure. The handler reads and writes; this decides.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from stripe_link.domain import shipping_scope
from stripe_link.domain.fulfilment import PLATFORM
from stripe_link.domain.fulfilment_groups import destination_key
from stripe_link.domain.shipping_quotes import destination_changed, destination_review

# How long fetched rates can be bought. Long enough to select forty rows and press Buy; short enough that a
# price shown this morning is not a price this afternoon. (Shippo itself sells a rate for seven days.)
RATE_TTL_SECONDS = 60 * 60

# How long a `purchasing` row is left alone before a retry may conclude nothing was bought. The carrier call
# times out at 20 seconds; a purchase the provider has no record of two minutes later did not happen.
SETTLE_SECONDS = 120

# What is kept of a rate. The id is what gets bought and the amount is what gets recorded.
STORED_RATE_FIELDS = ("rate_id", "carrier", "service", "service_token", "amount", "currency",
                      "estimated_days", "provider")

# Statuses a fresh quote may replace: an earlier quote, a purchase the carrier refused, a voided label.
REQUOTABLE = ("draft", "failed", "voided")


def _text(value: Any) -> str:
    return str(value or "").strip()


def parcel_key(parcel: dict[str, Any] | None) -> str:
    """A parcel flattened for comparison: its size, weight, carrier packaging and what is in it.

    Two parcels with the same key are the same box holding the same things. Anything else -- an item
    measured since, an order line added, a different box chosen by the packer -- is a different parcel,
    and a rate quoted for one is not a rate for the other.
    """
    parcel = parcel or {}
    shape = {key: _text(parcel.get(key)) for key in
             ("length", "width", "height", "distance_unit", "weight", "mass_unit", "template")}
    shape["packed_from"] = sorted(_text(item) for item in parcel.get("packed_from") or [])
    return hashlib.sha256(json.dumps(shape, sort_keys=True).encode("utf-8")).hexdigest()[:24]


def address_key(address: dict[str, Any] | None) -> str:
    return destination_key({"shipping_address": address or {}})


def stored_rates(rates: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out = []
    for rate in rates or []:
        if not isinstance(rate, dict) or not _text(rate.get("rate_id")):
            continue
        entry = {key: rate[key] for key in STORED_RATE_FIELDS if rate.get(key) not in (None, "")}
        entry["amount"] = int(rate.get("amount") or 0)
        out.append(entry)
    return out


def parcel_items(parcel: dict[str, Any] | None, lines: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """What a parcel holds, as `{product_id, quantity[, price_id]}`. The price id is added only where one
    order line names that product -- two lines selling the same product cannot be told apart in a box."""
    counts: dict[str, int] = {}
    for product_id in (parcel or {}).get("packed_from") or []:
        key = _text(product_id)
        if key:
            counts[key] = counts.get(key, 0) + 1
    prices: dict[str, set[str]] = {}
    for line in lines or []:
        product_id, price_id = _text(line.get("product_id")), _text(line.get("price_id"))
        if product_id and price_id:
            prices.setdefault(product_id, set()).add(price_id)
    return [{"product_id": product_id, "quantity": quantity,
             **({"price_id": next(iter(prices[product_id]))} if len(prices.get(product_id) or ()) == 1 else {})}
            for product_id, quantity in counts.items()]


def build_draft(*, order: dict[str, Any], shipment_id: str, sequence: int, from_address: dict[str, Any],
                parcel: dict[str, Any], rates: list[dict[str, Any]], items: list[dict[str, Any]],
                now: int, ttl: int = RATE_TTL_SECONDS,
                order_ids: list[str] | None = None) -> dict[str, Any]:
    """The rates this server fetched, bound to what they were fetched FOR.

    A `draft` shipment: not a parcel and not a purchase, and every reader of shipments skips it. It exists
    so that the purchase can be checked against something the browser never held.
    """
    to_address = order.get("shipping_address") if isinstance(order.get("shipping_address"), dict) else {}
    return {
        "schema_version": "2026-05-29",
        "document_type": "shipment",
        "tenant_id": _text(order.get("tenant_id")),
        "shipment_id": shipment_id,
        "order_id": _text(order.get("order_id")),
        "sequence": int(sequence),
        "kind": "outbound",
        "status": "draft",
        "stripe_mode": "live" if _text(order.get("stripe_mode")) == "live" else "test",
        # A bought label covers the items in its parcel and nothing else (§5.3). It never marks an item
        # the merchant ships some other way as shipped.
        "covers": PLATFORM,
        "items": list(items or []),
        # The orders whose items are in this parcel. An order that was not shippable when it was packed
        # is not here, and can never be read as shipped by it.
        "order_ids": [_text(i) for i in (order_ids or [order.get("order_id")]) if _text(i)],
        "to_address": dict(to_address),
        "from_address": dict(from_address or {}),
        "parcel": dict(parcel or {}),
        "quote": {
            "rates": stored_rates(rates),
            "parcel_key": parcel_key(parcel),
            "destination_key": address_key(to_address),
            "quoted_at": int(now),
            "expires_at": int(now) + int(ttl),
        },
        "created_at": int(now),
        "updated_at": int(now),
    }


class RateRefused(Exception):
    """The rate named cannot be bought for this order as it stands. Carries a code and a merchant message."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


REQUOTE = "Get rates for this order again, then buy the label."


def bound_rate(draft: dict[str, Any] | None, *, tenant_id: str, order_id: str, shipment_id: str,
               parcel: dict[str, Any], to_address: dict[str, Any] | None, rate_id: str,
               now: int) -> dict[str, Any]:
    """The stored rate for `rate_id`, or `RateRefused`. Every binding is checked; none is assumed.

    Tenant and order are checked even though the row was read by tenant and by an id derived from the
    order: the check costs nothing, and "it could not have been another order's row" is exactly the kind
    of reasoning a later change to how rows are found would quietly break.
    """
    draft = draft or {}
    quote = draft.get("quote") if isinstance(draft.get("quote"), dict) else {}
    if _text(draft.get("status")) != "draft" or not quote.get("rates"):
        raise RateRefused("rate_not_quoted", f"No rates are held for this parcel. {REQUOTE}")
    if (_text(draft.get("tenant_id")) != _text(tenant_id) or _text(draft.get("order_id")) != _text(order_id)
            or _text(draft.get("shipment_id")) != _text(shipment_id)
            or _text(draft.get("covers")) not in ("", PLATFORM)):
        raise RateRefused("rate_not_for_order", f"Those rates were not quoted for this order. {REQUOTE}")
    if int(quote.get("expires_at") or 0) <= int(now):
        raise RateRefused("rate_expired", f"Those rates have expired. {REQUOTE}")
    if _text(quote.get("destination_key")) != address_key(to_address):
        raise RateRefused("rate_address_changed",
                          f"The shipping address changed after these rates were quoted. {REQUOTE}")
    if _text(quote.get("parcel_key")) != parcel_key(parcel):
        raise RateRefused("rate_parcel_changed",
                          f"The parcel changed after these rates were quoted. {REQUOTE}")
    rate = next((r for r in quote["rates"] if _text(r.get("rate_id")) == _text(rate_id)), None)
    if rate is None:
        raise RateRefused("rate_not_quoted", f"That rate was not quoted for this parcel. {REQUOTE}")
    return rate


# --- the postcode tolerance ------------------------------------------------------------------------

def comparable_quote(order: dict[str, Any] | None, group: list[dict[str, Any]] | None = None,
                     products_by_id: dict[str, Any] | None = None,
                     index: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the buyer paid for THIS PARCEL, so a re-rate has something equal to stand against.

    `{"amount": cents}` or `{"error": why}`.

    The quoted figure the order carries is what the buyer was shown, which can hold three different things:
    the carrier's price for the parcel, the external shipping fallback, and -- beside it, never in it -- an
    add-on's own shipping charge. Only the first is the parcel's. So:

      - the external fallback is taken OUT. It is not what a carrier charges and does not move with a
        postcode;
      - an add-on's own charge was never in the quoted figure, and stays out;
      - what a follow-on purchase paid to join the parcel is added IN, because the parcel being rated now
        holds that item too.

    And where the parcel cannot be the one that was quoted, it says so instead of comparing anyway. An
    add-on that rides in the parcel and was ticked after the quote locked was not in it, so the two parcels
    differ and the difference in price is not only the postcode's.

    Since the add-ons step re-quotes with the chosen add-ons in the box, checkout stamps `bumps_in_quote`
    when the quote the buyer paid already held them. Then the parcel IS the quoted one and compares like
    any other. Holding it anyway asked for a say-so on every order with an add-on, at a difference of $0.00
    (found on a paid DEV order, 2026-12-11).
    """
    from stripe_link.domain.fulfilment import resolve_order_lines

    order = order or {}
    agreed = order.get("shipping_quote") if isinstance(order.get("shipping_quote"), dict) else {}
    if not agreed:
        return {"error": "not_quoted"}
    metadata = order.get("metadata") if isinstance(order.get("metadata"), dict) else {}
    external = int(agreed.get("external_amount") or metadata.get("shipping_external_amount") or 0)
    amount = int(agreed.get("quoted_amount") or 0) - external
    if amount < 0:
        return {"error": "contents_differ"}
    add_ons_quoted = _text(metadata.get("bumps_in_quote")) == "1"
    for line in resolve_order_lines(order, index or {}):
        if not line.get("is_order_bump") or add_ons_quoted:
            continue
        product = (products_by_id or {}).get(_text(line.get("product_id")))
        if shipping_scope.line_management(line, product) not in (shipping_scope.NONE, shipping_scope.EXTERNAL):
            return {"error": "contents_differ"}
    for member in (group or [])[1:]:
        if _text(member.get("order_id")) == _text(order.get("order_id")):
            continue
        lines = resolve_order_lines(member, index or {})
        kinds = {shipping_scope.line_management(line, (products_by_id or {}).get(_text(line.get("product_id"))))
                 for line in lines}
        if kinds <= {shipping_scope.NONE, shipping_scope.EXTERNAL}:
            continue                      # nothing of it is in the parcel; what it paid is not the parcel's
        if shipping_scope.EXTERNAL in kinds:
            return {"error": "contents_differ"}
        amount += int(member.get("shipping_amount") or 0)
    return {"amount": amount, "external_amount": external}


def shipping_review(order: dict[str, Any] | None, rates: list[dict[str, Any]] | None, *,
                    group: list[dict[str, Any]] | None = None, products_by_id: dict[str, Any] | None = None,
                    index: dict[str, Any] | None = None, parcel_count: int = 1,
                    now: int = 0) -> dict[str, Any]:
    """Whether a changed postcode needs the merchant's say-so before a label is bought. `{}` when the
    postcode did not change or no carrier quote priced the sale.

    The policy (author, 2026-12-10): the greater of $2.00 or 25% of the original comparable parcel rate.
    Cheaper, or dearer within that, needs nothing. Dearer beyond it needs an acknowledgement. A re-rate
    that failed or cannot be verified holds the label, because an unknown difference is not a small one.

    Like for like: the same parcel contents, and the SERVICE THE BUYER CHOSE re-rated to the new address.
    """
    order = order or {}
    changed = destination_changed(order)
    if not changed:
        return {}
    agreed = dict(order.get("shipping_quote") or {})
    comparable = comparable_quote(order, group, products_by_id, index)
    match = next((r for r in rates or []
                  if _text(r.get("service_token")) == changed["service_token"]), None)
    if parcel_count != 1:
        error = "several_parcels"
    elif comparable.get("error"):
        error = comparable["error"]
    elif match is None:
        error = "service_unavailable"
    else:
        error = ""
    if error:
        return destination_review(agreed, error=error, now=now)
    agreed["quoted_amount"] = comparable["amount"]
    review = destination_review(agreed, rerated_amount=int(match.get("amount") or 0), now=now)
    if review and comparable.get("external_amount"):
        review["requote"]["external_amount_excluded"] = int(comparable["external_amount"])
    return review


# --- recovery --------------------------------------------------------------------------------------

def stale_claim(shipment: dict[str, Any] | None, now: int, *, settle: int = SETTLE_SECONDS) -> bool:
    """Whether a `purchasing` row is old enough that a purchase still in flight is no longer plausible."""
    claimed = int((shipment or {}).get("claimed_at") or (shipment or {}).get("updated_at") or 0)
    return int(now) - claimed >= int(settle)
