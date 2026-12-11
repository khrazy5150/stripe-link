"""What outbound shipping costs THE BUYER. Pure -- no I/O, no carrier calls.

plans/SHIPPING_CHARGES.md. Three numbers in this system are called "shipping" and they are not the same:

    InventoryLot.inbound_shipping   cost of ACQUIRING stock          (plans/INVENTORY_COST_BASIS.md)
    Order.shipping_cost             what the CARRIER charged us      (domain/rate_policy.py buys it)
    Order.shipping_amount           what the BUYER paid              <- this module

The author's point that settled the design, 2026-09-30: *"shipping could vary (ground, 2-day shipping,
overnight) and those costs can't be baked in."* Shipping speed is a BUYER's choice, so this module returns a
LIST of priced options rather than an amount. A price fixed before the buyer chooses cannot contain a cost
that depends on what they pick -- which is why there is no `baked` mode.

**This module does not decide `order.shipping_amount`.** It decides what to OFFER. The buyer picks, and Stripe
reports the choice on the completed session; `handlers/stripe_webhook` records it beside `shipping_address`.
Anything that computes a single amount at session-creation time is wrong for the variable case.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

CHARGED, FREE = "charged", "free"

# How an option's price is WORKED OUT, not what it is. The author, 2026-09-30: shipping rules may be *"free,
# flat rate, per item, threshold-based, weight-based, potentially carrier-derived"*, and **Stripe's own
# Shipping Rate is a FIXED amount** -- so JuniorBay has to resolve the rule to a number before Stripe ever
# sees it. A stored flat amount covers `flat` and the threshold; it cannot express "$2 per unit", because that
# depends on the cart.
FLAT, PER_ITEM = "flat", "per_item"
PRICING_KINDS = (FLAT, PER_ITEM)

# Stripe's tax code for shipping. Classifying the line is a FACT about what it is, not a pricing decision, so
# it is defaulted -- it is what lets shipping participate properly in Stripe Tax instead of arriving as an
# unclassified extra amount. `tax_behavior` (inclusive/exclusive) IS a tenant decision and is never defaulted
# here: guessing it would silently decide whether the buyer's tax is added on top of the postage or taken out
# of it. Stripe Tax is not enabled in this app yet (no `automatic_tax` anywhere in src/), so both fields are
# carried through in readiness rather than in use.
SHIPPING_TAX_CODE = "txcd_92010001"
TAX_BEHAVIOURS = ("inclusive", "exclusive", "unspecified")

# Stripe hosted Checkout accepts no more than 5 `shipping_options` on a session. Ground / 2-day / overnight
# fits with room; a tenant who configures more must have them truncated rather than have the whole session
# rejected, because a refused session is a lost sale and a missing sixth option is not.
MAX_OPTIONS = 5


def _whole(value: Any) -> int:
    """Cents, tolerating the `Decimal` a stored document hands back.

    `isinstance(x, int)` is False for `Decimal`, which has already 404'd published pages once in this repo
    (`feedback_decimal_from_dynamo`).
    """
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, (int, float, Decimal)):
        return int(value)
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def _text(value: Any) -> str:
    return str(value or "").strip()


def normalize_option(option: Any) -> dict[str, Any] | None:
    """One buyer-facing service level, or None when it cannot be offered.

    A nameless or negative option is dropped rather than corrected: an option with no label is a blank radio
    button on a checkout page, and a negative amount would pay the buyer to receive goods.
    """
    if not isinstance(option, dict):
        return None
    label = _text(option.get("label"))
    if not label:
        return None
    amount = _whole(option.get("amount"))
    if amount < 0:
        return None
    kind = _text(option.get("kind")).lower() or FLAT
    if kind not in PRICING_KINDS:
        kind = FLAT
    out: dict[str, Any] = {"label": label, "amount": amount, "kind": kind}
    if option.get("first_item_amount") is not None:
        first = _whole(option.get("first_item_amount"))
        if first >= 0:
            out["first_item_amount"] = first
    for field in ("service_token", "carrier", "tax_behavior", "tax_code"):
        if _text(option.get(field)):
            out[field] = _text(option.get(field))
    for field in ("transit_days_min", "transit_days_max"):
        if option.get(field) is not None:
            out[field] = _whole(option.get(field))
    return out


def resolve_amount(option: dict[str, Any], *, item_count: int = 1) -> int:
    """The rule worked out against this cart. What Stripe is eventually told.

    `per_item` exists because Stripe's Shipping Rate cannot express it: a rate is a fixed amount, so "$2 a
    unit" has to become "$6" here before the session is created. `first_item_amount` covers the common real
    shape -- $7.95 for the first, $2 for each after -- which is neither flat nor purely per-unit.
    """
    amount = int(option.get("amount") or 0)
    if _text(option.get("kind")) != PER_ITEM:
        return amount
    units = max(1, int(item_count or 1))
    first = option.get("first_item_amount")
    if first is None:
        return amount * units
    return int(first) + amount * (units - 1)


def options_for(offer: dict[str, Any] | None, *, merchandise_amount: Any = 0,
                item_count: int = 1) -> list[dict[str, Any]]:
    """The shipping options to present, cheapest first, with every rule resolved to a number.

    `free_above_amount` frees the BASELINE only. A threshold that also freed overnight would give away the
    premium the buyer was already willing to pay for, and no merchant means that by "free shipping over $50".
    """
    shipping = (offer or {}).get("shipping")
    if not isinstance(shipping, dict):
        return []
    normalized = [opt for opt in (normalize_option(o) for o in shipping.get("options") or []) if opt]
    if not normalized:
        return []
    # Resolve every rule BEFORE sorting: with per-item pricing the cheapest option depends on the cart, so a
    # sort on the stored amount would put them in the wrong order for a basket of six.
    for option in normalized:
        option["amount"] = resolve_amount(option, item_count=item_count)
    normalized.sort(key=lambda opt: opt["amount"])

    threshold = _whole(shipping.get("free_above_amount"))
    if threshold > 0 and _whole(merchandise_amount) >= threshold:
        # Only the cheapest becomes free. Mutating a copy, because a pure function that edits the offer it was
        # handed would make the second call disagree with the first.
        normalized = [dict(opt) for opt in normalized]
        normalized[0]["amount"] = 0
        normalized[0]["free_reason"] = "order_total"

    return normalized[:MAX_OPTIONS]


def mode_for(offer: dict[str, Any] | None, *, merchandise_amount: Any = 0,
             item_count: int = 1) -> str:
    """`free` when nothing on offer costs the buyer anything, else `charged`.

    DERIVED, never trusted from storage. `mode` is a summary of the options, and a stored summary is a second
    place for the same fact to be wrong -- which is the failure this plan's sibling (REFUND_POLICY.md) exists
    to fix. An offer with no options at all is `free`: nothing is being charged.
    """
    options = options_for(offer, merchandise_amount=merchandise_amount, item_count=item_count)
    return CHARGED if any(opt["amount"] > 0 for opt in options) else FREE


def baseline_option(offer: dict[str, Any] | None, *, merchandise_amount: Any = 0,
                    item_count: int = 1) -> dict[str, Any] | None:
    """The cheapest option -- the one the Smart Pricing invariant is about."""
    options = options_for(offer, merchandise_amount=merchandise_amount, item_count=item_count)
    return options[0] if options else None


def smart_pricing_conflict(offer: dict[str, Any] | None, cost_profile: dict[str, Any] | None, *,
                           merchandise_amount: Any = 0) -> str:
    """The forbidden combination: the buyer pays for shipping AND the price recovers it. `""` when clean.

    The invariant, stated once (plans/SHIPPING_CHARGES.md):

        The BASELINE option's cost may sit in the Smart Pricing cost profile only when that option is FREE to
        the buyer. Every option the buyer pays for is buyer-paid revenue and must never be a cost line.

    A validator rather than a comment, because the tenant would be paid twice for the same postage and no
    tenant would ever notice from the numbers -- the price looks right and the shipping line looks right.

    Deliberately checks the BASELINE rather than the mode: "free ground, paid overnight" is an ordinary offer
    where the tenant absorbs the baseline and may price it in, while the upgrade is pure buyer-paid.
    """
    baseline = baseline_option(offer, merchandise_amount=merchandise_amount)
    if baseline is None or baseline["amount"] <= 0:
        return ""
    for line in (cost_profile or {}).get("lines") or []:
        if not isinstance(line, dict):
            continue
        if _text(line.get("kind")) != "fixed":
            continue
        label = _text(line.get("label")).lower()
        # Matched on the label because SMART_PRICING models cost lines as free text rather than an enum. It is
        # a heuristic and it is deliberately narrow: a false positive blocks a save the tenant meant, so only
        # an outbound-shipping-shaped label counts, and inbound freight must NOT (that is acquisition cost,
        # plans/INVENTORY_COST_BASIS.md, and is never charged to a buyer).
        if "inbound" in label or "freight" in label:
            continue
        if "ship" in label or "postage" in label or "delivery" in label:
            return (f"This offer charges the buyer {baseline['amount']} for its cheapest shipping option AND "
                    f"carries \"{_text(line.get('label'))}\" as a cost line, so the same shipping is recovered "
                    f"twice. Remove the cost line, or make the cheapest option free.")
    return ""


def stripe_shipping_options(offer: dict[str, Any] | None, *, currency: str = "usd",
                            merchandise_amount: Any = 0,
                            item_count: int = 1) -> list[dict[str, Any]]:
    """The options as Stripe's Checkout Session wants them.

    **Inline `shipping_rate_data`, not a persisted Shipping Rate object.** Both are the same thing to Stripe
    and both accept `tax_behavior` and `tax_code`, so the tax participation is identical -- but a resolved
    amount depends on the cart (`per_item`, the free-above threshold), and creating a durable Shipping Rate per
    cart would litter the tenant's Stripe account with thousands of near-identical objects nobody can read. A
    persisted rate is the right shape for a genuinely fixed price a tenant wants to manage in the Stripe
    Dashboard; it is the wrong shape for a computed one.

    Shape only -- `handlers/checkout` does the form encoding. Kept here so the 5-option cap, the ordering and
    the tax classification are decided in the same place as everything else about shipping.
    """
    return stripe_option_payload(
        options_for(offer, merchandise_amount=merchandise_amount, item_count=item_count), currency=currency)


def stripe_option_payload(options: list[dict[str, Any]] | None, *, currency: str = "usd") -> list[dict[str, Any]]:
    """Already-resolved options in Stripe's shape. The wire format, separated from WHICH options to send.

    Two callers need the same encoding from different decisions: an offer's explicit table
    (`stripe_shipping_options`) and a zone resolution (`checkout_shipping`). One encoder, so the 5-option cap
    and the tax classification cannot drift apart.
    """
    payload: list[dict[str, Any]] = []
    for option in (options or [])[:MAX_OPTIONS]:
        rate: dict[str, Any] = {
            "type": "fixed_amount",
            "fixed_amount": {"amount": option["amount"], "currency": str(currency or "usd").lower()},
            "display_name": option["label"],
            # Classifying the line is a fact about what it is, so it is always sent. Without it shipping
            # reaches Stripe Tax as an unclassified amount rather than as shipping.
            "tax_code": _text(option.get("tax_code")) or SHIPPING_TAX_CODE,
        }
        # Never defaulted: whether tax is added on top of the postage or taken out of it is the tenant's
        # decision, and Stripe's own default is "unspecified".
        if _text(option.get("tax_behavior")) in TAX_BEHAVIOURS:
            rate["tax_behavior"] = _text(option.get("tax_behavior"))
        entry: dict[str, Any] = {"shipping_rate_data": rate}
        minimum, maximum = option.get("transit_days_min"), option.get("transit_days_max")
        if minimum is not None or maximum is not None:
            estimate: dict[str, Any] = {}
            if minimum is not None:
                estimate["minimum"] = {"unit": "business_day", "value": int(minimum)}
            if maximum is not None:
                estimate["maximum"] = {"unit": "business_day", "value": int(maximum)}
            rate["delivery_estimate"] = estimate
        payload.append(entry)
    return payload


def with_additional_shipping(options: list[dict[str, Any]] | None, additional: Any) -> list[dict[str, Any]]:
    """The options a buyer chooses from, each raised by the sale's ADDITIONAL shipping.

    plans/SHIPPING_MANAGEMENT.md §6: a one-time checkout shows ONE Shipping charge. Additional shipping is
    what the sale owes on top of the method's own rate -- today an add-on's own shipping charge where the
    method does not already account for the add-on. It is the same amount whichever method the buyer picks,
    so every option rises by it and the chosen method stays identifiable by its name.

    - Nothing additional: the options come back untouched.
    - No option at all (nothing is charged for the base): one option, "Shipping", for the additional amount.
    - A free method: its label would read "Free shipping  $3.00", so it is called "Shipping" instead. Free
      shipping waives the base rate, not an add-on's own charge (decided 2026-12-10).

    Each returned option keeps `base_amount`, the method's own rate, so the two figures stay separable.
    """
    extra = max(0, _whole(additional))
    options = [dict(option) for option in options or []]
    if not extra:
        return options
    if not options:
        return [dict(normalize_option({"label": "Shipping", "amount": extra}), base_amount=0)]
    out = []
    for option in options:
        base = _whole(option.get("amount"))
        raised = dict(option, amount=base + extra, base_amount=base)
        if not base:
            raised["label"] = "Shipping"
        out.append(raised)
    return out


def buyer_paid_shipping(source: dict[str, Any] | None) -> dict[str, Any]:
    """What the buyer ACTUALLY paid for shipping, read off a Stripe Checkout Session or Invoice.

    The other half of this module. `options_for` decides what to OFFER; this records what was CHOSEN -- and it
    is a read rather than a calculation because **we cannot know the amount at session-creation time.** The
    buyer picks the service level, so the figure only exists once Stripe reports it (plans/SHIPPING_CHARGES.md).

    Both shapes carry the same `shipping_cost` object, which is why one function serves the checkout path and
    the renewal path: a subscription's shipping arrives on each invoice, not on a session.

    Returns only what is KNOWN. An absent key means "Stripe reported nothing", never zero -- a digital order
    has no shipping and a stored `shipping_amount: 0` would claim the buyer was offered shipping and declined
    to pay for it. `order.shipping_cost` (the carrier's charge) is deliberately NOT here: nobody knows it until
    a label is bought, which may be days later and may never happen.
    """
    if not isinstance(source, dict):
        return {}
    block = source.get("shipping_cost")
    block = block if isinstance(block, dict) else {}

    amount = block.get("amount_total")
    if amount is None:
        # `total_details.amount_shipping` is the same figure in a different place. Read as a fallback rather
        # than as the primary, because it is absent on invoices while `shipping_cost` appears on both.
        totals = source.get("total_details")
        if isinstance(totals, dict):
            amount = totals.get("amount_shipping")
    if amount is None:
        return {}

    out: dict[str, Any] = {"shipping_amount": _whole(amount)}
    if block.get("amount_tax") is not None:
        # Kept separate from the order's other tax because the fee base excludes shipping while tax may
        # include it -- two independent rules over the same money (domain/fees.FEE_APPLIES_TO_SHIPPING).
        out["shipping_tax"] = _whole(block.get("amount_tax"))
    rate = block.get("shipping_rate")
    if isinstance(rate, str) and rate.strip():
        # WHICH service the buyer bought. Operationally this is the important one: a buyer who paid for
        # overnight must not be posted second class. It is an id (`shr_...`) for an inline rate, so resolving
        # it to a service level needs expansion at read time or a match against the offer's own options --
        # noted rather than guessed at, because guessing the service level is how the wrong parcel ships.
        out["shipping_rate_id"] = rate.strip()
    elif isinstance(rate, dict) and rate.get("id"):
        out["shipping_rate_id"] = str(rate["id"])
        if rate.get("display_name"):
            out["shipping_service"] = str(rate["display_name"])
    return out


# ---------------------------------------------------------------------------------------------------
# TENANT ZONES -> OFFER OVERRIDE -> the options a buyer sees.
#
# plans/SHIPPING_ELEMENT.md phase 2. Before this, `offer.shipping.options[]` was the only place buyer-facing
# shipping lived, so a tenant with forty offers configured it forty times. Now the tenant says it once in their
# zones and an offer only DEPARTS from that -- the same default-then-override shape `domain/refund_policy.py`
# uses, and for the same reason: two places holding the same fact is how they come to disagree.

ELIGIBILITY_NONE = "none"
# What `needs` says when a sale holds externally shipped products, the destination's method prices a parcel,
# and the zone has not said what to charge for them. The buyer cannot fix it; the merchant can.
EXTERNAL_FALLBACK_NEEDED = "external_fallback"
# What `needs` says when a product Junior Bay packs has no measurements and the destination's method prices
# a parcel. Incomplete configuration, never free shipping (plans/SHIPPING_MANAGEMENT.md §9.12).
MEASUREMENTS_NEEDED = "measurements"
OVERRIDE_NONE, OVERRIDE_FREE, OVERRIDE_FLAT, OVERRIDE_CALCULATED = "none", "free", "flat", "calculated"


def ships_at_all(offer: dict[str, Any] | None) -> bool:
    """Whether this offer offers shipping. An explicit `none` wins over anything the tenant's zones say."""
    shipping = (offer or {}).get("shipping")
    shipping = shipping if isinstance(shipping, dict) else {}
    return _text(shipping.get("eligibility")).lower() != ELIGIBILITY_NONE


def offer_override(offer: dict[str, Any] | None) -> dict[str, Any]:
    """The offer's departure from the tenant's zones, or `{}` when it defers to them."""
    shipping = (offer or {}).get("shipping")
    shipping = shipping if isinstance(shipping, dict) else {}
    override = shipping.get("override")
    if not isinstance(override, dict):
        return {}
    kind = _text(override.get("type")).lower()
    if kind in (OVERRIDE_FREE, OVERRIDE_FLAT, OVERRIDE_CALCULATED):
        return dict(override, type=kind)
    return {}


def resolve_options(offer: dict[str, Any] | None, tenant_config: dict[str, Any] | None, *,
                    country: Any, merchandise_amount: Any = 0, item_count: int = 1,
                    box_amount: int | None = None,
                    live_options: list[dict[str, Any]] | None = None,
                    external_units: int = 0, has_parcel: bool = True,
                    unmeasured_units: int = 0) -> dict[str, Any]:
    """What this buyer, at this destination, may choose from — and whether we can price it yet.

    Returns `{options, mode, source, needs}`:

    - `options` — priced and ready to present, cheapest first.
    - `mode` — `free` or `charged`, derived from the options as always, or **`""` when no shipping is being
      offered at all** (the offer does not ship, or no zone serves this destination). Empty rather than `free`
      on purpose: a caller switching on `mode` alone would read "free" as "charge nothing and ship it", which
      for an unserved country means posting a parcel somewhere the tenant never agreed to send one. `""`
      matches no branch and forces the caller to look.
    - `source` — which layer decided: `offer_options`, `offer_override`, `zone`, or `unserved`. A tenant asking
      why a buyer saw a price needs to know WHICH of the three layers answered, exactly as
      `refund_policy.resolve` reports its source.
    - `needs` — what is missing before a price exists: `carrier` (a live zone with no rate yet),
      `services` (a live zone where rates came back but the tenant has enabled none of them) or `box_price`
      (a by-box zone whose packed box has no price for this country). **Empty options with a `needs` is not
      "free shipping"** — it is "not answerable yet", and a caller that renders it as free ships for nothing.

    **WHO SHIPS IT (plans/SHIPPING_MANAGEMENT.md §4, Stage 3).** `item_count` is every physical unit in the
    sale, whoever ships it, and free, flat and per-item methods price from it alone: the method the tenant
    chose applies to all of them and nothing is added. Only a method that prices a PARCEL -- by box or by
    carrier -- cannot price a product Junior Bay never packs. For those, `external_units` is how many such
    units the sale holds, and the zone's external fallback is worked out for them and ADDED to every option,
    so the buyer still sees one Shipping charge. `box_amount` and `live_options` describe the platform
    parcel only. Three outcomes are particular to it:

    - the zone has no fallback: `needs: external_fallback`. Unset is never free; the caller refuses the sale.
    - `has_parcel` is False (nothing of Junior Bay's is being packed -- every unit is external, or the
      platform units are unmeasured and keep their P0a answer): one option, "Shipping", for the fallback.
    - otherwise each option carries `external_amount`, the part of its amount that is the fallback.

    `live_options` is how a caller SATISFIES a live zone: already-rated, already-summed services from
    `shipping_rating.rate_parcels`. Passing none leaves the live branch exactly as it was — `needs: carrier`
    — which is what a caller with no carrier connected, or no postal code yet, should still get.

    **UNMEASURED (§9.12, Stage 5).** `unmeasured_units` is how many units Junior Bay would pack and cannot,
    because their product has no measurements (`shipping_scope.unmeasured_units`). Free, flat and per-item
    methods ignore it: they never needed a size. A method that prices a parcel answers
    `needs: measurements` -- for the whole sale, even when other products in it were measured, because a
    parcel worked out without one of its items is the wrong parcel. The caller refuses the sale.

    Precedence, strongest first:

        offer.shipping.options[]   an explicit per-offer table (the shipped shape; still honoured)
        offer.shipping.override    free / flat / calculated, for every destination
        tenant zone for `country`  the normal path
    """
    if not ships_at_all(offer):
        # Not free shipping -- NO shipping. See `mode` in the docstring.
        return {"options": [], "mode": "", "source": ELIGIBILITY_NONE, "needs": ""}

    # 1. An explicit table on the offer still wins. It is what `stripe_shipping_options` already reads, it is
    #    deployed, and a tenant who hand-built one meant it.
    explicit = options_for(offer, merchandise_amount=merchandise_amount, item_count=item_count)
    if explicit:
        return {"options": explicit, "mode": mode_for(offer, merchandise_amount=merchandise_amount,
                                                      item_count=item_count),
                "source": "offer_options", "needs": ""}

    from stripe_link.domain.shipping_zones import (
        FLAT as ZONE_FLAT,
        FLAT_RATE_BOX,
        FREE as ZONE_FREE,
        LIVE,
        PER_ITEM as ZONE_PER_ITEM,
        external_fallback,
        external_fallback_amount,
        is_catch_all,
        rule_for,
        services_for,
        zone_for,
    )

    override = offer_override(offer)
    rule = rule_for(tenant_config, country)
    services = services_for(tenant_config, country)

    # 2. The offer's override replaces the zone's RULE but never its services: which speeds a tenant can
    #    actually ship is a capability, and an offer cannot grant one the tenant does not have.
    if override:
        if override["type"] == OVERRIDE_FREE:
            rule = {"type": ZONE_FREE}
        elif override["type"] == OVERRIDE_FLAT:
            rule = {"type": ZONE_FLAT, "amount": _whole(override.get("amount"))}
        else:  # calculated: force rating even where the zone says a flat price
            rule = {"type": FLAT_RATE_BOX if box_amount is not None else LIVE}
        source = "offer_override"
    else:
        source = "zone" if rule else "unserved"

    if not rule:
        # No zone claims this country and the tenant set no catch-all. Not served, and NOT free.
        return {"options": [], "mode": "", "source": "unserved", "needs": "zone"}

    kind = rule.get("type")
    amount: int | None
    needs = ""

    # THE EXTERNAL PART, for the two methods that price a parcel. Worked out before the parcel is, because
    # a missing fallback refuses the sale whatever the parcel would have cost, and a sale with no platform
    # parcel needs no box price and no carrier at all.
    if _whole(unmeasured_units) > 0 and kind in (FLAT_RATE_BOX, LIVE):
        return {"options": [], "mode": CHARGED, "source": source, "needs": MEASUREMENTS_NEEDED}

    external = 0
    external_units = max(0, _whole(external_units))
    if external_units and kind in (FLAT_RATE_BOX, LIVE):
        charged = external_fallback_amount(external_fallback(zone_for(tenant_config, country)), external_units)
        if charged is None:
            return {"options": [], "mode": CHARGED, "source": source, "needs": EXTERNAL_FALLBACK_NEEDED}
        external = charged
        if not has_parcel:
            only = dict(normalize_option({"label": "Shipping", "amount": external}), external_amount=external)
            return {"options": [only], "mode": CHARGED if external else FREE, "source": source, "needs": ""}

    def with_external(option: dict[str, Any]) -> dict[str, Any]:
        if not external_units or kind not in (FLAT_RATE_BOX, LIVE):
            return option
        return dict(option, amount=_whole(option.get("amount")) + external, external_amount=external)

    if kind == ZONE_FREE:
        amount = 0
    elif kind == ZONE_FLAT:
        amount = _whole(rule.get("amount"))
    elif kind == ZONE_PER_ITEM:
        # The same amount for every physical unit in the sale, whoever ships it. No first-item rate and
        # no cap: a zone that wants those is a per-offer table (`resolve_amount`).
        amount = _whole(rule.get("amount")) * max(1, _whole(item_count))
    elif kind == FLAT_RATE_BOX:
        # Worked out by the CALLER from the boxes this cart packs into (`packed_box_price`), so this stays
        # pure and knows nothing about packing. None means it could not be priced, never that it is free.
        amount = box_amount
        if amount is None:
            needs = "box_price"
    else:  # live
        # The one branch whose price is PER SERVICE rather than one amount shared across every service, so
        # it returns here instead of falling through to the shared-amount builder below. Narrowing stays
        # the zone's job either way: `services` is the same list the flat path uses, applied as a filter.
        if live_options:
            from stripe_link.domain.shipping_rating import apply_tenant_services, carrier_menu

            offered = [normalize_option(opt) for opt in apply_tenant_services(live_options, services)]
            offered = [opt for opt in offered if opt]
            # NOTHING SURVIVED, AND THE ZONE IS THE CATCH-ALL. The tenant adopted no service the carrier
            # offers here, which for a catch-all is near-certain rather than exceptional: adopted services
            # come from the Shipping screen's rate preview, a tenant previews where they mainly ship, and
            # an international quote returns entirely different service tokens. Narrowing by a list they
            # were never given the chance to populate is not their rule being honoured, it is their zone
            # being ignored -- so offer what the carrier offers (author's call, 2026-10-04).
            #
            # A NAMED zone still gets `needs: services`. There the tenant chose the countries and had every
            # chance to adopt services for them, so an empty result is a real settings gap with a real
            # answer in the Shipping screen, and quietly widening it would be the overnight-shipping
            # problem the narrowing rule exists to stop.
            if not offered and is_catch_all(zone_for(tenant_config, country)):
                offered = [opt for opt in (normalize_option(o) for o in carrier_menu(live_options)) if opt]
            if offered:
                offered = [with_external(option) for option in offered]
                offered.sort(key=lambda option: int(option.get("amount") or 0))
                return {"options": offered[:MAX_OPTIONS],
                        "mode": CHARGED if any(o["amount"] for o in offered) else FREE,
                        "source": source, "needs": ""}
            # Rates came back and NONE survived the tenant's own service list. Distinct from `carrier`,
            # which means nobody was asked: this one is fixed in the Shipping screen rather than by
            # connecting a carrier, so answering "carrier" would send the tenant to the wrong setting.
            return {"options": [], "mode": CHARGED, "source": source, "needs": "services"}
        amount = None
        needs = "carrier"

    if amount is None:
        # Deliberately no options rather than a zero-priced one. The caller must ask a carrier, or say it
        # cannot quote -- never present "free" for a price nobody has worked out.
        return {"options": [], "mode": CHARGED, "source": source, "needs": needs}

    # One option per service the tenant offers here, all at the zone's price. Differential pricing per speed
    # is what `live` and `flat_rate_box` are for; a flat zone charges the same whatever the buyer picks.
    options = [normalize_option({
        "label": _text(service.get("label")) or _text(service.get("service_token")),
        "amount": amount,
        "service_token": _text(service.get("service_token")),
        "carrier": _text(service.get("carrier")),
        "transit_days_min": service.get("transit_days_min"),
        "transit_days_max": service.get("transit_days_max"),
    }) for service in services]
    options = [opt for opt in options if opt]
    if not options:
        # A priced zone with no services still charges: the buyer is simply not offered a choice of speed.
        options = [normalize_option({"label": "Shipping", "amount": amount})]
        options = [opt for opt in options if opt]
    options = [with_external(option) for option in options]
    amount += external if kind == FLAT_RATE_BOX else 0

    return {"options": options[:MAX_OPTIONS],
            "mode": CHARGED if amount > 0 else FREE,
            "source": source, "needs": ""}


# ---------------------------------------------------------------------------------------------------------
# An add-on's own shipping charge: whether it applies. THE ONE PLACE THIS IS DECIDED
# (plans/SHIPPING_MANAGEMENT.md §4.4, decided 2026-12-10). Checkout charges by it and the pages show by it;
# before Stage 3 the rule existed twice, and checkout's copy compared amounts.
# ---------------------------------------------------------------------------------------------------------

METHOD_NONE = ""


def pricing_method(offer: dict[str, Any] | None, tenant_config: dict[str, Any] | None, country: Any = "",
                   *, zone: dict[str, Any] | None = None) -> str:
    """HOW this sale's shipping is priced for a destination: `free`, `flat`, `per_item`, `flat_rate_box`,
    `live`, or `""` when nothing prices it (the offer does not ship, or no zone serves the country).

    The same precedence `resolve_options` applies -- the offer's own table, then its override, then the
    zone -- answered as a METHOD rather than a number, because whether a method accounts for an add-on is a
    property of the method. An offer table is `per_item` only when every option in it is: the buyer may pick
    any of them, and one flat option is one that does not count the add-on. Pass `zone` to ask about a zone
    directly, for a caller walking the tenant's zones rather than a buyer's country.
    """
    from stripe_link.domain.shipping_zones import LIVE, RULE_TYPES, SIZE_PRICED, rule_for

    if not ships_at_all(offer):
        return METHOD_NONE
    shipping = (offer or {}).get("shipping")
    table = [opt for opt in (normalize_option(o) for o in (shipping or {}).get("options") or []) if opt] \
        if isinstance(shipping, dict) else []
    if table:
        return PER_ITEM if all(opt["kind"] == PER_ITEM for opt in table) else FLAT
    rule = (zone or {}).get("rule") if zone is not None else rule_for(tenant_config, country)
    kind = _text((rule or {}).get("type")).lower()
    override = offer_override(offer)
    if override:
        if override["type"] in (OVERRIDE_FREE, OVERRIDE_FLAT):
            return override["type"]
        return kind if kind in SIZE_PRICED else LIVE
    return kind if kind in RULE_TYPES else METHOD_NONE


def add_on_shipping(*, method: str, management: str = "platform", in_parcel: bool = True,
                    fallback_kind: str = "", priced: bool = True) -> dict[str, Any]:
    """Whether ONE add-on's own shipping charge applies: `{applies, reason}`.

    It applies unless the method pricing the sale already accounts for the add-on. Decided from the METHOD,
    never from whether the number went up: a carrier quote that stays the same because the add-on fits the
    parcel already going has still accounted for it.

        free, or nothing charged            no    applied   (free shipping waives the base rate, not this)
        flat per order                      no    applied
        per item                            yes   skipped   (its units are in the count)
        box or carrier, platform add-on     yes   skipped   when it is IN the parcel that was priced
        box or carrier, external add-on     fallback per item: yes, skipped.  free or flat: no, applied

    - `in_parcel` is a fact the caller supplies, not an assumption: an unmeasured add-on the packer left out
      was not priced, so its own charge stands.
    - `priced` is False when the method produced no charge at all for this sale (nothing measured, so it
      shipped free under P0a). A method that charged nothing accounted for nothing.
    """
    from stripe_link.domain.shipping_zones import FLAT_RATE_BOX, LIVE

    method = _text(method).lower()
    if method in (METHOD_NONE, FREE):
        return {"applies": True, "reason": "free_shipping" if method == FREE else "no_shipping_method"}
    if method == FLAT:
        return {"applies": True, "reason": "flat_rate_per_order"}
    if not priced:
        return {"applies": True, "reason": "shipping_not_priced"}
    if method == PER_ITEM:
        return {"applies": False, "reason": "priced_per_item"}
    if method not in (FLAT_RATE_BOX, LIVE):
        return {"applies": True, "reason": "no_shipping_method"}
    if _text(management).lower() == "external":
        if _text(fallback_kind).lower() == PER_ITEM:
            return {"applies": False, "reason": "external_fallback_per_item"}
        return {"applies": True, "reason": f"external_fallback_{_text(fallback_kind).lower() or 'unset'}"}
    if in_parcel:
        return {"applies": False, "reason": "in_parcel"}
    return {"applies": True, "reason": "not_in_parcel"}


def add_on_shipping_across(offer: dict[str, Any] | None, tenant_config: dict[str, Any] | None, *,
                           countries: list[str] | None, management: str = "platform",
                           in_parcel: bool = True, priced: bool = True) -> dict[str, Any]:
    """`add_on_shipping` for a session that may accept several destinations.

    Stripe is given ONE price for the add-on before the buyer names a country, so its own charge is skipped
    only when EVERY destination the session accepts accounts for it. The first destination that does not
    decides, and its reason is the one returned.
    """
    from stripe_link.domain.shipping_zones import external_fallback, zone_for

    skipped = None
    for country in [c for c in countries or [] if c] or [""]:
        fallback = external_fallback(zone_for(tenant_config, country)) if country else None
        decision = add_on_shipping(method=pricing_method(offer, tenant_config, country),
                                   management=management, in_parcel=in_parcel, priced=priced,
                                   fallback_kind=(fallback or {}).get("kind", ""))
        if decision["applies"]:
            return decision
        skipped = decision
    return skipped or {"applies": True, "reason": "no_shipping_method"}


def checkout_shipping(offer: dict[str, Any] | None, tenant_config: dict[str, Any] | None, *,
                      merchandise_amount: Any = 0, item_count: int = 1,
                      items: list[dict[str, Any]] | None = None,
                      products_by_id: dict[str, Any] | None = None,
                      countries: list[str] | None = None) -> dict[str, Any]:
    """What a hosted Checkout Session may charge for shipping when NO page element asked the buyer anything.

    plans/SHIPPING_ELEMENT.md phase 3 — the author's "offer B": physical goods, shipping handled
    automatically, the buyer never presented with a choice.

    **The constraint that shapes this: Stripe presents ONE shipping list to every buyer, whatever address they
    type.** `shipping_options` is fixed when the session is created and Stripe never asks us again. So
    zone-derived pricing is only safe here when every destination the tenant allows agrees on the price:

        US $7.00, CA $12.99   ->  no single option is right for both. Charge nothing, say why.
        US $7.00, CA $7.00    ->  one option, correct for everyone who can reach checkout.

    Returns `{options, countries, reason}`. A `reason` with no options is the honest outcome, not a failure:
    it names what stopped us so a tenant can see why their zones are not being charged, rather than
    discovering it as silently free shipping. Per-destination pricing needs the buyer's country BEFORE the
    session, which is what the Shipping Element exists to collect.
    """
    if not ships_at_all(offer):
        return {"options": [], "countries": [], "reason": "this offer does not ship", "needs": ""}

    # An explicit per-offer table is destination-independent by construction -- the tenant typed the numbers --
    # so it needs none of the agreement checking below.
    explicit = options_for(offer, merchandise_amount=merchandise_amount, item_count=item_count)
    if explicit:
        return {"options": explicit, "countries": [], "reason": "", "needs": ""}

    from stripe_link.domain.shipping_zones import allowed_countries

    destinations = [c for c in (countries or allowed_countries(tenant_config)) if c]
    if not destinations:
        return {"options": [], "countries": [], "needs": "",
                "reason": "no shipping zones are configured, so nothing is charged"}

    from stripe_link.domain import shipping_scope

    external_units = shipping_scope.unit_split(items, products_by_id)[shipping_scope.EXTERNAL]
    unmeasured = shipping_scope.unmeasured_units(items, products_by_id)
    resolved: dict[str, dict[str, Any]] = {}
    for country in destinations:
        # Priced per country, because a flat-rate box costs a different amount in each one.
        priced = packed_box_price(items, products_by_id, tenant_config, country)
        result = resolve_options(offer, tenant_config, country=country,
                                 merchandise_amount=merchandise_amount, item_count=item_count,
                                 box_amount=priced["amount"], external_units=external_units,
                                 has_parcel=priced["reason"] != "no_dimensions",
                                 unmeasured_units=unmeasured)
        if result["needs"]:
            # One unpriceable destination poisons the whole session, because the buyer picks the country
            # AFTER these options are fixed. Better to charge nothing than to quote a price that is only
            # right for some of the people who can reach the page.
            # `needs` beside the sentence: the caller decides from it whether this is a missing QUOTE
            # (refuse the checkout) or an unserved destination (plans/SHIPPING_MANAGEMENT.md Stage 1).
            return {"options": [], "countries": destinations, "needs": result["needs"],
                    "reason": (f"shipping to {country} needs {result['needs'].replace('_', ' ')}, "
                               f"and Stripe cannot ask again once checkout opens")}
        resolved[country] = result

    # "Agree" means the same priced services, not merely the same total: a buyer offered Ground-only in one
    # country and Ground-plus-Overnight in another is being shown a list that is wrong for one of them.
    def signature(result: dict[str, Any]) -> tuple:
        return tuple((opt["label"], opt["amount"]) for opt in result["options"])

    signatures = {country: signature(result) for country, result in resolved.items()}
    distinct = set(signatures.values())
    if len(distinct) > 1:
        disagreeing = ", ".join(
            f"{country} {[amount for _, amount in sig] or 'nothing'}"
            for country, sig in sorted(signatures.items()))
        # `needs: destination` -- the price exists, and which one applies depends on a country nobody has
        # named. The caller refuses the checkout rather than open it with no shipping charge
        # (plans/SHIPPING_MANAGEMENT.md Stage 2). It was "nothing is charged" until then.
        return {"options": [], "countries": destinations, "needs": "destination",
                "reason": (f"shipping costs differ by destination ({disagreeing}) and Stripe shows one list "
                           f"to every buyer, so the buyer's country is needed first. The shipping element "
                           f"on the page asks for it.")}

    return {"options": resolved[destinations[0]]["options"], "countries": destinations, "reason": "",
            "needs": ""}


def packed_box_price(items: list[dict[str, Any]] | None, products_by_id: dict[str, Any] | None,
                     tenant_config: dict[str, Any] | None, country: Any) -> dict[str, Any]:
    """What this cart costs to post, from the BOXES it actually packs into. No carrier call, no postcode.

    plans/SHIPPING_ELEMENT.md phase 4, tier 2. The author's insight: a flat-rate service is
    destination-independent domestically, so its price is a function of the box and the weight tier rather
    than of where it is going. That makes a real price showable with **only the country** — which is a
    dropdown, not a form.

    Returns `{amount, boxes, reason}`. `amount` is None when it cannot be worked out, and `reason` says why:
    `no_dimensions` (nothing to pack — the products have no sizes), `no_box` (the cart fits no box the tenant
    listed), or `no_price` (it fits, but that box has no price for this country).

    **This tier only reaches carts that fit ONE listed box, and that is the packer's design rather than a
    gap here.** `shipping_packing` has two strategies -- everything in one shared box, or *"one parcel per
    thing... the honest fallback"* when anything does not fit -- and the per-item fallback assigns no box at
    all. So a cart needing two boxes comes back with parcels that have no box, and there is no flat rate for
    a box that does not exist.

    I first wrote this as "multi-parcel prices naturally by summing, two boxes is two flat rates". That is
    true of how carriers bill and false of this packer, which never allocates a second named box. Anything
    larger than one box needs tier 3 (a live quote) or a tenant-set flat amount.
    """
    from stripe_link.domain.shipping import packable_items
    from stripe_link.domain.shipping_packing import pack
    from stripe_link.domain.shipping_zones import flat_rate_for_box

    boxes = (tenant_config or {}).get("boxes")
    boxes = [b for b in boxes if isinstance(b, dict)] if isinstance(boxes, list) else []
    packable = packable_items(items or [], products_by_id or {})
    if not packable:
        return {"amount": None, "boxes": [], "reason": "no_dimensions"}

    parcels = pack(packable, boxes)
    if not parcels:
        # The packer returns nothing rather than inventing a parcel: a made-up box buys postage at the wrong
        # price. Its restraint is the right behaviour and it means we cannot quote.
        return {"amount": None, "boxes": [], "reason": "no_dimensions"}

    by_name = {_text(box.get("name")): box for box in boxes if _text(box.get("name"))}
    total = 0
    used: list[str] = []
    for parcel in parcels:
        name = _text(parcel.get("box"))
        if not name:
            # The packer's per-item fallback, used whenever the cart does not fit a single listed box. There
            # is no flat rate for a box that does not exist, so this is the CEILING on what tier 2 can
            # price -- a boundary, not an error.
            return {"amount": None, "boxes": used, "reason": "no_box"}
        price = flat_rate_for_box(by_name.get(name), country)
        if price is None:
            return {"amount": None, "boxes": used + [name], "reason": "no_price"}
        total += price
        used.append(name)
    return {"amount": total, "boxes": used, "reason": ""}
