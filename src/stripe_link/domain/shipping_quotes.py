"""What the buyer was offered, what the carrier actually charged, and the gap between them.

plans/LIVE_SHIPPING_RATES.md. A quote is the record of an answer `resolve_options` already gave -- it is
NOT a second way of deciding a price. Nothing here rates anything; it remembers a rating so that the amount
reaching Stripe is the server's own number rather than one the browser handed back.

Three rules shape this module, all the author's, 2026-10-01:

1. **The quote is immutable.** Written once at quote time and never updated. A re-quote mints a NEW row.
   What happens later -- the label the tenant actually buys -- is a SEPARATE record pointing at it. That
   keeps three facts separately answerable: what the customer was charged, what the carrier charged, and
   the margin. `ledger.shipping_margin` returns None today for exactly the want of the second one.

2. **The browser never sends an amount.** It sends a `quote_id` and a `service_token`; the amount is read
   off the stored row. An amount in the DOM is an amount someone can edit -- the shipping element already
   follows this rule for the service, and the quote extends it to the price.

3. **A cheaper label is not an alert.** Variance flags in ONE direction. A tenant does not need to be told
   they made money.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any

# How long a quoted price is honoured. Long enough to read a page and decide, short enough that a carrier's
# own pricing has not moved underneath it.
QUOTE_TTL_SECONDS = 30 * 60

# The row outlives the PRICE so a buyer who wandered off and came back, or a support question asked the
# next morning, still finds it. It is not the audit record: **the ORDER carries its own snapshot of the
# quoted service, amount and destination**, and that is what survives forever. Dividing it this way is what
# lets the quote row double as a cache (see `cache_id`) without a cache eviction ever destroying evidence.
QUOTE_RETENTION_SECONDS = 7 * 24 * 60 * 60

# threshold = max($2.00, 25% x quoted). Flat floor so trivial rates do not flag on pennies; a percentage so
# a $20 rate is not held to the same absolute tolerance as a $4 one (author's table, 2026-10-01).
VARIANCE_FLOOR = 200
VARIANCE_RATE = Decimal("0.25")

# What a caller should DO, rather than merely whether the quote was good. The branching at checkout is the
# whole point of validating, so it is named here and tested here instead of being re-derived per caller.
USE, REQUOTE, FALLBACK, USE_CHEAPEST = "use", "requote", "fallback", "use_cheapest"


def _whole(value: Any) -> int:
    try:
        return int(Decimal(str(value)))
    except Exception:  # noqa: BLE001 - any unparseable amount is zero, never a crash in the buyer's path
        return 0


def _text(value: Any) -> str:
    return str(value or "").strip()


def _num(value: Any) -> str:
    """Dimensions and weights as a STABLE string, so a fingerprint does not change with float formatting."""
    try:
        return str(Decimal(str(value)).quantize(Decimal("0.01")))
    except Exception:  # noqa: BLE001
        return "0.00"


def normalize_destination(destination: dict[str, Any] | None) -> dict[str, str]:
    """Country, postal code and region in the one shape everything downstream compares.

    Postal codes are upper-cased and stripped of spaces: a Canadian buyer typing "k1a 0b1" and "K1A0B1"
    is at one address, and a fingerprint that disagreed would spend a carrier call to learn that.
    """
    source = destination or {}
    return {
        "country": _text(source.get("country")).upper()[:2],
        "postal_code": _text(source.get("postal_code")).upper().replace(" ", ""),
        "region": _text(source.get("region")).upper()[:3],
    }


# Bumped whenever what the fingerprint covers changes, so a row minted under the old definition can never
# match a new one: it is not found by the cache, and a buyer still holding its id is re-priced at checkout.
# 2: the pricing context joined the cart (a quote was being shared across Sites, 2026-12-10).
FINGERPRINT_VERSION = 2

# Parts of a shipping config that say nothing about what a parcel costs. Everything ELSE is hashed. A
# denylist on purpose: a setting nobody thought to list invalidates a few quotes, where an allowlist
# would let a new pricing field be ignored and the wrong price reused.
_CONFIG_NOT_PRICING = frozenset({"updated_at", "created_at", "sites", "tenant_id", "document_type",
                                 "schema_version", "return_address"})
_PROVIDER_NOT_PRICING = frozenset({"keys", "connection_status", "last_tested_at", "key_error"})


def _canonical(value: Any) -> Any:
    """A document as one stable shape: a stored 5, 5.0 and Decimal('5') are the same setting."""
    if isinstance(value, dict):
        return {str(key): _canonical(item) for key, item in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float, Decimal)):
        try:
            return format(Decimal(str(value)).normalize(), "f")
        except Exception:  # noqa: BLE001
            return str(value)
    return str(value)


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(_canonical(value), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def pricing_context(*, offer: dict[str, Any] | None, config: dict[str, Any] | None,
                    units: dict[str, Any] | None = None) -> str:
    """Everything that decides a shipping price and is NOT the cart or the destination, as one value.

    The fingerprint used to cover the cart, the parcels and the destination only. The rules that turn those
    into a price were left out, so the same offer on two Sites with different shipping rules shared one
    row: a carrier-rated Site handed back a per-item Site's $2.99 for every service, and checkout charged
    it (found on DEV, 2026-12-10). A rule edited inside a quote's half hour was reused the same way.

    Covers:
    - the EFFECTIVE config, which is the account's settings with this page's Site laid over them and
      this mode's carrier account resolved: zones and their rules, services, external fallback, boxes,
      ship-from address, the Site the override came from. So a different Site, a different rule, a moved
      warehouse or another carrier account is a different quote;
    - the offer's own shipping settings (override, table, eligibility);
    - how many of the things are packed by us and how many ship externally, which the parcels alone do
      not say.

    Tenant and mode are in `cache_id`; the cart, its physical quantities and the destination are the rest
    of `fingerprint`.
    """
    config = config if isinstance(config, dict) else {}
    priced = {key: value for key, value in config.items() if key not in _CONFIG_NOT_PRICING}
    if isinstance(priced.get("provider"), dict):
        priced["provider"] = {key: value for key, value in priced["provider"].items()
                              if key not in _PROVIDER_NOT_PRICING}
    return _digest({
        "config": priced,
        "offer_shipping": (offer or {}).get("shipping") if isinstance(offer, dict) else None,
        "units": {str(key): _whole(value) for key, value in (units or {}).items()},
    })


def fingerprint(*, offer_id: Any, items: list[dict[str, Any]] | None,
                parcels: list[dict[str, Any]] | None,
                destination: dict[str, Any] | None, pricing: Any = "") -> str:
    """One value answering "is this the same cart, going to the same place, in the same boxes, priced by
    the same rules?". `pricing` is `pricing_context(...)`; a caller that passes none never matches one
    that does.

    Covers the PARCELS and not just the line items, because the parcel is what a carrier priced. Two carts
    with identical lines pack identically, so including both is redundant -- but a packer change, a box
    added, or a product whose weight was corrected all SHOULD invalidate a quote, and only the parcel side
    notices those.
    """
    payload = {
        "v": FINGERPRINT_VERSION,
        "pricing": _text(pricing),
        "offer": _text(offer_id),
        "items": sorted(
            [_text(i.get("product_id")), _text(i.get("price_id")), _whole(i.get("quantity") or 1)]
            for i in (items or [])
        ),
        "parcels": sorted(
            [_num(p.get("length")), _num(p.get("width")), _num(p.get("height")),
             _num(p.get("weight")), _text(p.get("template"))]
            for p in (parcels or [])
        ),
        "to": normalize_destination(destination),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def cache_id(*, tenant_id: Any, mode: Any, cart_fingerprint: Any) -> str:
    """The quote id for this cart, to this place, for this tenant -- the same every time.

    Deriving the id instead of randomising it turns the quote row into its own cache: a buyer toggling
    between services, reloading, or coming back in ten minutes reads the row they already have with a
    single `get`, no carrier call and no index to maintain. A miss or an expired row mints the next one at
    the same id.

    Safe only because the ORDER keeps its own snapshot of what it transacted on (see
    QUOTE_RETENTION_SECONDS). If the row were the audit record, re-minting over it would be destroying
    evidence; because it is not, re-minting is just a cache refill.

    Two buyers with an identical cart going to an identical postcode legitimately share one quote -- the
    answer is the same answer. Their ORDERS stay separate, and so do their label-time records, which are
    keyed per order rather than per quote for exactly this reason.
    """
    seed = f"{_text(tenant_id)}|{_text(mode)}|{_text(cart_fingerprint)}"
    return "shq_" + hashlib.sha256(seed.encode()).hexdigest()[:32]


def build_quote(*, quote_id: str, tenant_id: str, mode: str, offer_id: str,
                destination: dict[str, Any] | None, parcels: list[dict[str, Any]] | None,
                items: list[dict[str, Any]] | None, options: list[dict[str, Any]] | None,
                source: str = "", currency: str = "usd", now: int = 0,
                pricing: Any = "") -> dict[str, Any]:
    """The row, assembled. Pure -- the caller persists it.

    `mode` is written and matched later so a TEST quote can never price a LIVE checkout. The two run
    against different carrier keys and, in sandbox, against carriers that do not exist in production.
    """
    now = int(now or 0)
    clean = [opt for opt in (normalize_quote_option(o) for o in (options or [])) if opt]
    return {
        "quote_id": _text(quote_id),
        "tenant_id": _text(tenant_id),
        "mode": _text(mode),
        "offer_id": _text(offer_id),
        "destination": normalize_destination(destination),
        "fingerprint": fingerprint(offer_id=offer_id, items=items, parcels=parcels,
                                   destination=destination, pricing=pricing),
        "fingerprint_version": FINGERPRINT_VERSION,
        "parcels": [
            {"length": _num(p.get("length")), "width": _num(p.get("width")),
             "height": _num(p.get("height")), "weight": _num(p.get("weight")),
             "box_name": _text(p.get("box_name") or p.get("name")), "template": _text(p.get("template"))}
            for p in (parcels or [])
        ],
        # The LINES this was quoted for, not just the parcels they packed into. A post-purchase upsell has
        # to re-pack the original order WITH the extra item to know what it really adds, and parcels cannot
        # be unpacked back into items (plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P1, revised 2026-10-02).
        "items": [{"product_id": _text(i.get("product_id")), "price_id": _text(i.get("price_id")),
                   "quantity": max(1, _whole(i.get("quantity") or 1))}
                  for i in (items or []) if _text(i.get("product_id"))],
        "options": clean,
        "source": _text(source),
        "currency": _text(currency).lower() or "usd",
        "created_at": now,
        "expires_at": now + QUOTE_TTL_SECONDS,
        "retention_expires_at": now + QUOTE_RETENTION_SECONDS,
    }


def normalize_quote_option(option: Any) -> dict[str, Any] | None:
    """One offerable service. Dropped entirely without a token: a service nobody can name cannot be chosen
    later, and an unnamed row in a quote is an amount with no way to validate the pick against it."""
    if not isinstance(option, dict):
        return None
    token = _text(option.get("service_token"))
    if not token:
        return None
    out = {
        "service_token": token,
        "carrier": _text(option.get("carrier")),
        "label": _text(option.get("label")) or token,
        "amount": _whole(option.get("amount")),
    }
    # `external_amount`: the part of `amount` that is the zone's external fallback and not the carrier's
    # price (plans/SHIPPING_MANAGEMENT.md §4.3). Kept so a cached quote can be handed back to the resolver
    # as carrier rates without the fallback being added a second time.
    for key in ("estimated_days", "transit_days_min", "transit_days_max", "external_amount"):
        value = option.get(key)
        if value is not None:
            try:
                out[key] = int(value)
            except (TypeError, ValueError):
                pass
    return out


def option_for(quote: dict[str, Any] | None, service_token: Any) -> dict[str, Any] | None:
    token = _text(service_token)
    for option in (quote or {}).get("options") or []:
        if _text(option.get("service_token")) == token:
            return option
    return None


def cheapest_option(quote: dict[str, Any] | None) -> dict[str, Any] | None:
    options = [o for o in (quote or {}).get("options") or [] if isinstance(o, dict)]
    return min(options, key=lambda o: _whole(o.get("amount"))) if options else None


def is_expired(quote: dict[str, Any] | None, now: int) -> bool:
    return int((quote or {}).get("expires_at") or 0) <= int(now or 0)


def validate(quote: dict[str, Any] | None, *, tenant_id: str, mode: str, offer_id: str,
             cart_fingerprint: str, service_token: str, now: int) -> dict[str, Any]:
    """Whether this quote may price this checkout, and what to do when it may not.

    Returns `{action, reason, option}`. The ACTION is the point -- "invalid" is not a plan, and each kind
    of invalid wants a different answer:

    - `fallback`  the quote is not ours to use at all (missing, wrong tenant, wrong mode, wrong offer).
                  Ignore it and let `checkout_shipping`'s zone path answer, exactly as it does for a buyer
                  who never touched the element.
    - `requote`   the quote WAS ours but no longer describes this purchase (expired, or the cart changed
                  under the buyer). Ask the carrier again rather than charging a number that has rotted.
    - `use_cheapest` the chosen service is not in the quote -- a stale page, or a tampered token. The row's
                  own cheapest option is both safe and buyer-favourable; it is never a price we did not
                  compute.
    - `use`       everything matches.
    """
    if not quote:
        return {"action": FALLBACK, "reason": "missing", "option": None}
    if _text(quote.get("tenant_id")) != _text(tenant_id):
        return {"action": FALLBACK, "reason": "tenant_mismatch", "option": None}
    if _text(quote.get("mode")) != _text(mode):
        return {"action": FALLBACK, "reason": "mode_mismatch", "option": None}
    if _text(quote.get("offer_id")) != _text(offer_id):
        return {"action": FALLBACK, "reason": "offer_mismatch", "option": None}
    if _text(quote.get("fingerprint")) != _text(cart_fingerprint):
        return {"action": REQUOTE, "reason": "cart_changed", "option": None}
    if is_expired(quote, now):
        return {"action": REQUOTE, "reason": "expired", "option": None}
    chosen = option_for(quote, service_token)
    if not chosen:
        return {"action": USE_CHEAPEST, "reason": "service_unavailable", "option": cheapest_option(quote)}
    return {"action": USE, "reason": "", "option": chosen}


def agreed_shipping(metadata: dict[str, Any] | None,
                    shipping_address: dict[str, Any] | None) -> dict[str, Any]:
    """The buyer's half of the audit pair, read off a completed Checkout Session.

    Returns `{"shipping_quote": {...}}` so it spreads into an order document exactly like
    `buyer_paid_shipping`, or **`{}` when no quote priced this sale** -- a zone-priced or unpriced order
    gets no block at all rather than one full of empty strings claiming a quote that never existed.

    This is the record that outlives the quote row. It carries BOTH postcodes because a variance has to
    explain itself: "you were charged more than you quoted" is an assertion, "quoted 80202, shipped to
    80205" is a reason the tenant can check (author, 2026-10-01).

    The carrier's price is NOT here. It does not exist yet -- it is learned when the tenant buys the
    label, and lands in a separate record (`build_actual`).
    """
    meta = metadata or {}
    quote_id = _text(meta.get("shipping_quote_id"))
    if not quote_id:
        return {}
    quoted_postal = normalize_destination({"postal_code": meta.get("shipping_postal_code")})["postal_code"]
    actual_postal = normalize_destination(
        {"postal_code": (shipping_address or {}).get("postal_code")})["postal_code"]
    return {"shipping_quote": {
        "quote_id": quote_id,
        "service_token": _text(meta.get("shipping_service")),
        "quoted_amount": _whole(meta.get("shipping_quoted_amount")),
        "quoted_postal_code": quoted_postal,
        "actual_postal_code": actual_postal,
        # Hosted Checkout prefills a shipping address but gives us no way to LOCK it, so a buyer can type
        # a different one after we quoted. Recorded rather than blocked: refusing to ship over a postcode
        # change is worse than the problem it solves.
        "destination_matches": bool(quoted_postal) and quoted_postal == actual_postal,
        # WHETHER THE POSTCODE COULD HAVE MOVED THE PRICE. Only a carrier's rate does; a flat or box
        # price is the same anywhere in the country. Absent on every order placed before this was
        # stamped, and those are never held for review -- nothing is guessed about them.
        **({"rated_by": _text(meta.get("shipping_rated_by"))} if _text(meta.get("shipping_rated_by")) else {}),
        # HOW MUCH OF THE QUOTED FIGURE WAS NOT THE PARCEL'S: the external shipping fallback, which the
        # buyer saw folded into one Shipping charge. A changed postcode is judged against the parcel's
        # share alone (plans/SHIPPING_MANAGEMENT.md §5.5), so the two are kept apart here.
        **({"external_amount": _whole(meta.get("shipping_external_amount"))}
           if _text(meta.get("shipping_external_amount")) else {}),
    }}


def destination_changed(order: dict[str, Any] | None) -> dict[str, Any]:
    """The buyer paid a CARRIER quote for one postcode and gave Stripe another. `{}` otherwise.

    The fact a label purchase is held on (plans/ORDER_BUMP_PLATFORM_FEE.md B1.12): the carrier will bill
    for where the parcel actually goes, and nobody has yet agreed to pay the difference.
    """
    agreed = (order or {}).get("shipping_quote")
    if not isinstance(agreed, dict) or agreed.get("rated_by") != "carrier":
        return {}
    quoted, actual = _text(agreed.get("quoted_postal_code")), _text(agreed.get("actual_postal_code"))
    if not quoted or agreed.get("destination_matches") or quoted == actual:
        return {}
    return {"quoted_postal_code": quoted, "actual_postal_code": actual,
            "quoted_amount": _whole(agreed.get("quoted_amount")),
            "service_token": _text(agreed.get("service_token"))}


class ShippingQuoteRequired(Exception):
    """This sale's shipping can only be priced from a quote, and there is no usable one.

    Raised instead of opening a Checkout Session with no shipping rate (plans/SHIPPING_MANAGEMENT.md
    Stage 1; the HIGH pre-launch item in plans/TODO.md). `reason` is for the log and the API body;
    `buyer_message` is the only text a buyer sees.
    """

    code = "shipping_quote_required"
    buyer_message = ("Please choose your shipping destination and enter your postal code to see shipping "
                     "options, then try again.")
    title = "Shipping needs your postal code"

    def __init__(self, reason: str, *, quote_reason: str = ""):
        super().__init__(reason)
        self.reason = _text(reason)
        self.quote_reason = _text(quote_reason)


class ExternalShippingFallbackRequired(ShippingQuoteRequired):
    """The sale holds products shipped outside Junior Bay, the destination's method prices a parcel, and the
    zone has not said what those products cost to ship (plans/SHIPPING_MANAGEMENT.md §4.2).

    Unset is never free, so the sale is refused. A buyer cannot fix this -- no postcode helps -- so the
    message does not ask them to try; the MERCHANT is told on the Shipping screen. A sale of platform
    products only never reaches here, whatever the zone is missing.
    """

    code = "external_shipping_fallback_required"
    buyer_message = ("Shipping can't be calculated for this order at the moment. Please contact the seller "
                     "to complete your purchase.")
    title = "Shipping isn't available for this order"


class ShippingMeasurementsRequired(ShippingQuoteRequired):
    """The sale holds a product Junior Bay packs, the destination is priced from the parcel, and the
    product has no measurements. Incomplete configuration, not free shipping (§9.12). The merchant's to
    fix, so the buyer is told only that shipping cannot be worked out."""

    code = "shipping_measurements_required"
    buyer_message = ExternalShippingFallbackRequired.buyer_message
    title = ExternalShippingFallbackRequired.title


# What a destination's rule is still waiting for when it cannot be priced without a quote. `zone` (nobody
# serves this country) and "" (priced, or nothing to price) are deliberately absent: neither is a missing
# quote.
QUOTE_NEEDS = frozenset({"carrier", "box_price", "services"})
# The destination's rate is known and is not the same everywhere the tenant ships, so the buyer's country
# has to be known before a price can be shown (`shipping_charges.checkout_shipping`).
DESTINATION_NEEDED = "destination"
# The zone has no external fallback and the sale needs one (`shipping_charges.resolve_options`).
EXTERNAL_FALLBACK_NEEDED = "external_fallback"
# A product Junior Bay packs has no measurements, and this destination's price comes from the parcel
# (`shipping_charges.resolve_options`). Refused wherever it is found; never priced at zero.
MEASUREMENTS_NEEDED = "measurements"


def refusal(needs: str, *, quote_reason: str = "") -> ShippingQuoteRequired:
    """The exception that refuses a checkout for this `needs`: the buyer's to fix, or the merchant's."""
    kind = {EXTERNAL_FALLBACK_NEEDED: ExternalShippingFallbackRequired,
            MEASUREMENTS_NEEDED: ShippingMeasurementsRequired}.get(_text(needs), ShippingQuoteRequired)
    return kind(needs, quote_reason=quote_reason)


def quote_requirement(*, needs: str, has_parcel: bool) -> str:
    """Why this checkout must be refused, or "" when it may proceed with what it has.

    ONE predicate for "a quote is required", shared by the endpoint that tells the page and the checkout
    that enforces it. Two conditions, both needed:

    - the destination's rule could not be priced from the tenant's settings alone (`needs`); and
    - there IS a parcel. An order of things nobody measured has no parcel to rate, and that case keeps its
      existing answer -- it ships free and the TENANT is told (plans/SHIPPING_BEYOND_THE_FIRST_SALE.md
      P0a). That is a decision already made, not a quote that went missing.
    """
    needs = _text(needs)
    if needs == MEASUREMENTS_NEEDED:
        # Refused BECAUSE nothing could be packed. This replaces the old answer for a parcel-priced
        # destination, where an unmeasured product shipped free and only the tenant was told.
        return needs
    if needs == EXTERNAL_FALLBACK_NEEDED:
        # Nothing to do with a parcel either: it is the part of the sale that is NOT in one that cannot be
        # priced. Refused whether or not anything else was measured (Stage 3).
        return needs
    if needs == DESTINATION_NEEDED:
        # Not a question of size at all: the tenant's own rates differ by country and no country was named.
        # Measured or not, charging nothing would be a guess (Stage 2).
        return needs
    return needs if needs in QUOTE_NEEDS and has_parcel else ""


def destination_review(agreed: dict[str, Any] | None, *, rerated_amount: Any = None,
                       error: str = "", now: int = 0) -> dict[str, Any]:
    """What to do about a buyer who paid a quote for one postcode and gave Stripe another.

    Hosted Checkout cannot lock the address, so this is decided AFTER payment
    (plans/ORDER_BUMP_PLATFORM_FEE.md B1.12). Returns `{}` when the postcodes match or no quote priced the
    sale -- nothing happened, so nothing is recorded. Otherwise `{"requote": {...}, "review_required": bool}`:

    - re-rated within the label-variance threshold, or cheaper: recorded, no hold;
    - re-rated above it: `review_required`;
    - could not be re-rated: `review_required`, because an unknown difference is not a small one.

    Only the LABEL is ever held. The payment, the receipt and any digital delivery are not this function's
    business.
    """
    agreed = agreed or {}
    if not destination_changed({"shipping_quote": agreed}):
        return {}
    quoted = _whole(agreed.get("quoted_amount"))
    record: dict[str, Any] = {"postal_code": _text(agreed.get("actual_postal_code")),
                              "quoted_postal_code": _text(agreed.get("quoted_postal_code")),
                              "quoted_amount": quoted, "rated_at": int(now or 0)}
    if rerated_amount is None:
        record["failed"] = _text(error) or "not_rated"
        return {"requote": record, "review_required": True}
    amount = _whole(rerated_amount)
    difference = amount - quoted
    record.update(amount=amount, difference=difference, threshold=variance_threshold(quoted))
    return {"requote": record, "review_required": difference > variance_threshold(quoted)}


def variance_threshold(quoted_amount: Any) -> int:
    """max($2.00, 25% of the quote). The author's table, 2026-10-01."""
    quoted = _whole(quoted_amount)
    return max(VARIANCE_FLOOR, int(Decimal(quoted) * VARIANCE_RATE))


def variance(*, quoted_amount: Any, actual_amount: Any) -> dict[str, Any]:
    """What the label cost against what the buyer paid, and whether it is worth the tenant's attention.

    `flagged` is ONE-DIRECTIONAL. A label cheaper than the quote is recorded as a saving and raises
    nothing: an alert that fires when a tenant makes money trains them to ignore alerts.
    """
    quoted, actual = _whole(quoted_amount), _whole(actual_amount)
    delta = actual - quoted
    threshold = variance_threshold(quoted)
    return {
        "quoted_amount": quoted,
        "actual_amount": actual,
        "delta": delta,
        "threshold": threshold,
        "flagged": delta > threshold,
        "direction": "over" if delta > 0 else ("under" if delta < 0 else "exact"),
    }


def order_variance(order: dict[str, Any] | None,
                   shipment: dict[str, Any] | None) -> dict[str, Any]:
    """The shipping-cost variance for ONE order, from data a caller already holds.

    plans/LIVE_SHIPPING_RATES.md phase 5. The durable audit row lives in `shipping_actual`, written when
    the label is bought -- but the Orders view already loads both halves (the order carries the quote, the
    shipment carries the label's cost), so it derives the same numbers rather than paying a read per row.
    One order list would otherwise be N extra lookups to display a badge most orders never show.

    Returns `{}` when there is nothing to compare, which is most orders: no quote priced it, or no label
    has been bought yet.
    """
    agreed = (order or {}).get("shipping_quote") or {}
    cost = (shipment or {}).get("cost") or {}
    if not agreed.get("quote_id") or cost.get("amount") is None:
        return {}
    out = variance(quoted_amount=agreed.get("quoted_amount"), actual_amount=cost.get("amount"))
    out["quoted_postal_code"] = _text(agreed.get("quoted_postal_code"))
    out["actual_postal_code"] = _text(agreed.get("actual_postal_code"))
    out["destination_matches"] = bool(agreed.get("destination_matches"))
    out["quoted_service_token"] = _text(agreed.get("service_token"))
    out["service_token"] = _text(shipment.get("service")) or out["quoted_service_token"]
    out["service_substituted"] = bool(
        out["quoted_service_token"] and out["service_token"] != out["quoted_service_token"])
    return out


def build_actual(*, quote_id: str, order_id: str, service_token: str, amount: Any,
                 quoted_amount: Any, destination: dict[str, Any] | None,
                 quoted_destination: dict[str, Any] | None, carrier: str = "",
                 currency: str = "usd", now: int = 0) -> dict[str, Any]:
    """What the carrier actually charged. A SEPARATE record -- the quote is never touched.

    Carries BOTH postal codes so a variance explains itself. "You were charged more than you quoted" is an
    assertion; "quoted 80202, shipped to 80205" is a reason the tenant can check.
    """
    return {
        "quote_id": _text(quote_id),
        "order_id": _text(order_id),
        "service_token": _text(service_token),
        "carrier": _text(carrier),
        "currency": _text(currency).lower() or "usd",
        "destination": normalize_destination(destination),
        "quoted_destination": normalize_destination(quoted_destination),
        "created_at": int(now or 0),
        "retention_expires_at": int(now or 0) + QUOTE_RETENTION_SECONDS,
        **variance(quoted_amount=quoted_amount, actual_amount=amount),
    }
