"""Shipping domain — pure, no I/O.

Starts with the destination address, because nothing else in shipping can happen without one. Checkout has
been collecting a shipping address from buyers of physical goods all along (`shipping_address_collection`
in handlers/checkout.py), and the order record never read it: every order ever placed here knows who bought
and not where it goes. A label cannot be bought, a rate cannot be quoted, and an integration has nothing to
hand a provider.
"""
from typing import Any

from stripe_link.domain import shipping_scope

# The address shape used everywhere in shipping. Deliberately identical to ShippingConfig's `$defs/address`
# (ship-from and return-to), so a provider call takes an origin and a destination that look the same and
# nothing has to translate between two dialects of "address".
ADDRESS_FIELDS = (
    "name", "company", "street1", "street2", "city", "state", "postal_code", "country",
    "phone", "email", "residential",
)
REQUIRED_ADDRESS_FIELDS = ("name", "street1", "city", "state", "postal_code", "country")


def _clean(value: Any) -> str:
    return str(value or "").strip()


def destination_address_from_session(session: dict[str, Any]) -> dict[str, Any]:
    """The ship-to address a Checkout Session collected, or {} when it collected none.

    Reads BOTH shapes on purpose. `session.shipping_details` is where it has always lived; newer API
    versions move it under `session.collected_information.shipping_details`. We pin Stripe-Version
    2024-06-20 today, so the flat one is what arrives -- but a version bump that silently emptied every
    shipping address would be found by a tenant whose labels stopped working, not by us.

    Returns {} rather than a half-filled address when the required fields are not all present: a partial
    destination buys a label that cannot be delivered, and "no address" is a condition the caller can
    reason about while "an address missing its postcode" is not.
    """
    session = session or {}
    collected = session.get("collected_information")
    details = None
    for candidate in (session.get("shipping_details"),
                      (collected or {}).get("shipping_details") if isinstance(collected, dict) else None):
        if isinstance(candidate, dict) and candidate:
            details = candidate
            break
    if not isinstance(details, dict):
        return {}

    address = details.get("address") if isinstance(details.get("address"), dict) else {}
    customer = session.get("customer_details") if isinstance(session.get("customer_details"), dict) else {}

    destination = {
        # The name on the PARCEL is the shipping name when Stripe collected one; a buyer shipping to someone
        # else typed a different name there and the box has to carry it.
        "name": _clean(details.get("name")) or _clean(customer.get("name")),
        "street1": _clean(address.get("line1")),
        "street2": _clean(address.get("line2")),
        "city": _clean(address.get("city")),
        "state": _clean(address.get("state")),
        "postal_code": _clean(address.get("postal_code")),
        "country": _clean(address.get("country")).upper(),
        # Carriers charge more for a residential delivery and some require a phone number for it. Both come
        # from the customer block -- Stripe does not put them on the shipping address.
        "phone": _clean(customer.get("phone")),
        "email": _clean(customer.get("email")) or _clean(session.get("customer_email")),
    }
    if not all(destination.get(field) for field in REQUIRED_ADDRESS_FIELDS):
        return {}
    return {key: value for key, value in destination.items() if value}


def destination_address_from_invoice(invoice: dict[str, Any]) -> dict[str, Any]:
    """The ship-to address on a subscription's cycle INVOICE, or {} when it carries none.

    A renewal has no Checkout Session of its own, so the address has to come off the invoice. Stripe puts
    it in two places depending on API version -- `shipping_details` and the older `customer_shipping` --
    and both are shaped like a session's shipping_details, so the session parser does the work.

    **`customer_address` is deliberately NOT a fallback.** It is the BILLING address. It is frequently
    populated when the shipping one is not (measured on a real invoice, 2026-09-25: customer_address held
    a St. George UT address while both shipping fields were null), which makes it exactly the kind of
    plausible-looking wrong answer that silently posts a parcel to the wrong place. No address is a state
    the caller can reason about; a confidently wrong one is not.
    """
    invoice = invoice or {}
    for candidate in (invoice.get("shipping_details"), invoice.get("customer_shipping")):
        if isinstance(candidate, dict) and candidate.get("address"):
            return destination_address_from_session({
                "shipping_details": candidate,
                "customer_details": {
                    "name": invoice.get("customer_name") or "",
                    "email": invoice.get("customer_email") or "",
                    "phone": invoice.get("customer_phone") or "",
                },
            })
    return {}


# --- shipments -------------------------------------------------------------------------------------

SHIPMENT_KINDS = ("outbound", "return")
# "shipped" is the MANUAL terminus: the tenant declares the parcel handed over, and no label was ever
# bought here. Calling that "purchased" would be a lie in the one record that says what really happened.
SHIPMENT_STATUSES = ("draft", "purchasing", "purchased", "shipped", "failed", "voided")


class ShipmentError(ValueError):
    """A shipment that cannot be built, or a transition that must not happen."""


def shipment_id_for(order_id: str, kind: str = "outbound", sequence: int = 1) -> str:
    """The id IS the idempotency key, and it is derived rather than random.

    The first outbound label for an order is always `shp_<order_id>_outbound_1`. A double-clicked Buy Label
    therefore tries to claim a row that already exists and loses the conditional write, so it returns the
    first shipment instead of buying a second label. A random id would have made the two clicks two labels,
    and a label is money that cannot be un-spent by refreshing the page.

    A deliberate split shipment asks for sequence=2. An accident cannot produce one, because it would have
    to ask.
    """
    order = str(order_id or "").strip()
    if not order:
        raise ShipmentError("A shipment needs the order it ships.")
    if kind not in SHIPMENT_KINDS:
        raise ShipmentError(f"Shipment kind must be one of: {', '.join(SHIPMENT_KINDS)}.")
    try:
        index = int(sequence)
    except (TypeError, ValueError):
        raise ShipmentError("Shipment sequence must be a whole number.") from None
    if index < 1:
        raise ShipmentError("Shipment sequence starts at 1.")
    return f"shp_{order}_{kind}_{index}"


def build_shipment(
    *,
    order: dict[str, Any],
    from_address: dict[str, Any],
    parcel: dict[str, Any],
    kind: str = "outbound",
    sequence: int = 1,
    packed_from: list[str] | None = None,
    estimated_cost: int | None = None,
    now: int = 0,
) -> dict[str, Any]:
    """A shipment claimed BEFORE any provider is called.

    Status starts at `purchasing`, not `purchased`: the row is written first, then the money is spent. A
    crash between the two leaves a row saying "we were buying this" with the provider idempotency key
    needed to find out whether it happened -- which is recoverable. The other order (spend, then record)
    loses the label silently and bills the tenant for it.

    Addresses and parcel are SNAPSHOTS. An order whose address is corrected next week must not change what
    was printed on a label last week.
    """
    order = order or {}
    order_id = str(order.get("order_id") or "").strip()
    to_address = order.get("shipping_address") if isinstance(order.get("shipping_address"), dict) else {}
    if not to_address:
        # The gap P0 exists to close: for most of this codebase's life the order had nowhere to ship to.
        raise ShipmentError(f"Order '{order_id or '?'}' has no shipping address to ship to.")
    for field in REQUIRED_ADDRESS_FIELDS:
        if not str(to_address.get(field) or "").strip():
            raise ShipmentError(f"Destination address is missing {field}.")
        if not str((from_address or {}).get(field) or "").strip():
            raise ShipmentError(f"Ship-from address is missing {field}.")
    if not parcel:
        raise ShipmentError("A shipment needs a parcel.")

    shipment = {
        "schema_version": "2026-05-29",
        "document_type": "shipment",
        "tenant_id": str(order.get("tenant_id") or ""),
        "shipment_id": shipment_id_for(order_id, kind, sequence),
        "order_id": order_id,
        "sequence": int(sequence),
        "kind": kind,
        "status": "purchasing",
        # One prod endpoint serves both modes, so a shipment has to say which one it belongs to or a
        # sandbox label shows up in a live list (see the mode-isolation work of 2026-09-20).
        "stripe_mode": "live" if str(order.get("stripe_mode") or "test") == "live" else "test",
        "to_address": {key: value for key, value in to_address.items() if key in ADDRESS_FIELDS and value},
        "from_address": {key: value for key, value in (from_address or {}).items()
                         if key in ADDRESS_FIELDS and value},
        "parcel": dict(parcel),
        "created_at": int(now),
        "updated_at": int(now),
    }
    if packed_from:
        shipment["packed_from"] = [str(item) for item in packed_from if item]
    if estimated_cost is not None:
        # Recorded from the FIRST label so estimate-vs-actual can be measured later. It cannot be
        # backfilled, which is why it is written before anything reads it.
        shipment["estimated_cost"] = int(estimated_cost)
    return shipment


def mark_purchased(shipment: dict[str, Any], *, purchase: dict[str, Any], now: int = 0) -> dict[str, Any]:
    """Record what the provider actually sold us. Only a shipment we claimed can become purchased."""
    if str((shipment or {}).get("status") or "") != "purchasing":
        raise ShipmentError("Only a shipment that was claimed for purchase can be marked purchased.")
    cost = purchase.get("cost") or {}
    updated = {
        **shipment,
        "status": "purchased",
        "purchased_at": int(now),
        "updated_at": int(now),
        "provider": {**(shipment.get("provider") or {}), **(purchase.get("provider") or {})},
    }
    for field in ("carrier", "service", "tracking_number", "tracking_url", "label_url", "label_format"):
        if purchase.get(field):
            updated[field] = str(purchase[field])
    if cost.get("amount") is not None:
        updated["cost"] = {"amount": int(cost["amount"]), "currency": str(cost.get("currency") or "usd").lower()}
    return updated


def mark_failed(shipment: dict[str, Any], message: str, *, now: int = 0) -> dict[str, Any]:
    """A purchase that did not happen. Kept rather than deleted: the row is the evidence that the attempt
    was made, and the provider's idempotency key lives on it."""
    return {
        **(shipment or {}),
        "status": "failed",
        "updated_at": int(now),
        "error": {"message": str(message or "")[:500], "at": int(now)},
    }


# --- the box catalog -------------------------------------------------------------------------------

# A convenience seed of ordinary corrugated sizes, so a tenant is not staring at an empty table. NOT a
# source of truth, and deliberately NOT carrier packaging: USPS Flat Rate, UPS Express and FedEx Box
# dimensions belong to the carriers and are fetched from the provider as parcel templates. Hand-copying
# them here would go stale the moment a size is retired, and a stale box is a label at the wrong postage.
STARTER_BOXES = (
    {"name": "Small box (6x4x4)", "length": 6, "width": 4, "height": 4, "empty_weight": 0.15},
    {"name": "Medium box (10x8x6)", "length": 10, "width": 8, "height": 6, "empty_weight": 0.35},
    {"name": "Large box (14x11x8)", "length": 14, "width": 11, "height": 8, "empty_weight": 0.6},
    {"name": "Extra large box (18x14x12)", "length": 18, "width": 14, "height": 12, "empty_weight": 1.0},
    {"name": "Padded mailer (9x6x1)", "length": 9, "width": 6, "height": 1, "empty_weight": 0.05,
     "kind": "soft_pack"},
)

# `kind` and `template` are what make a padded mailer behave like one rather than like a one-inch
# carton (plans/SHIPPING_PROVIDERS.md, "Not everything ships in a box").
BOX_FIELDS = ("name", "length", "width", "height", "distance_unit", "empty_weight", "max_weight",
              "mass_unit", "kind", "template")


def starter_boxes() -> list[dict[str, Any]]:
    """A fresh copy, so a caller editing one cannot edit the seed for everybody."""
    return [dict(box) for box in STARTER_BOXES]


def tenant_boxes(config: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The boxes a tenant packs into. Empty is a real answer -- it means the packer falls back to one
    parcel per item, which over-estimates rather than inventing a box that does not exist."""
    boxes = (config or {}).get("boxes")
    if not isinstance(boxes, list):
        return []
    return [dict(box) for box in boxes if isinstance(box, dict) and box.get("name")]


# What a Site is allowed to state for itself (plans/SHIPPING_PER_SITE.md §2). Everything else is "the
# same facts for the whole account" -- the provider and its credentials above all, because nobody runs
# Shippo for one business and EasyPost for another, and per-Site credentials would multiply the key slots
# while the KMS encryption context stays deliberately unscoped.
SITE_OVERRIDABLE = ("ship_from_address", "return_address", "zones")

# The FLAGS a Site may state, which merge by a different rule: `False` is a DECISION, not an absence.
# Lumping them in with the containers above would read `enabled_opt_out: False` -- "this shop ships even
# though the account turned shipping off" -- as "inherit", which is the same shape as a midnight cutoff
# hour being read as unset (plans/SHIPPING_PER_SITE.md §S5).
#
# **`enabled` is deliberately NOT here, and that is a correction to the plan.** The buyer-facing gate reads
# `enabled_opt_out`, never `enabled`, because the Enable-shipping checkbox was declared, rendered, saved
# and gating nothing until 2026-10-11 -- so every config in existence carries `enabled: false` by
# accident (`shipping_opted_out`). Making that field per-Site would copy a legacy accident into a new
# layer and give a tenant two overlapping ways to say one thing.
SITE_OVERRIDABLE_FLAGS = ("enabled_opt_out",)


def config_for_site(config: dict | None, site_id: str = "") -> dict:
    """The shipping config AS THIS SITE SEES IT: its own overrides laid over the account's.

    Resolved where the config is LOADED rather than at each reader, which is the answer
    `handlers/shipping.config_for_mode` already reached for the carrier key: *"twelve places decrypt
    `provider.api_key_ref`... adding the mode to each would have been twelve chances to miss one"*. The
    returned document is the shape every downstream reader already reads, so none of them change.

    Field-level, and only the fields in `SITE_OVERRIDABLE` / `SITE_OVERRIDABLE_FLAGS`. A Site that states
    a ship-from address but no zones keeps the account's zones.

    **Two merge rules, because the fields are two kinds.** For a container, a value present but EMPTY
    (`{}`, `[]`) is treated as not stated -- an empty override is what a half-filled form produces, and
    silently shipping from nowhere is worse than inheriting. For a FLAG, absent means inherit and both
    `True` and `False` are statements, so a Site can turn shipping off for itself OR keep it on while the
    account has it off.

    `sites` itself is stripped from the result: a reader handed the whole map could resolve a second time
    and reach a different answer, and nothing downstream has any business knowing the other businesses
    exist.
    """
    resolved = {k: v for k, v in dict(config or {}).items() if k != "sites"}
    override = ((config or {}).get("sites") or {}).get(str(site_id or "").strip())
    if not isinstance(override, dict):
        return resolved
    for field in SITE_OVERRIDABLE:
        value = override.get(field)
        if value:                      # absent, None, {} and [] all mean "inherit"
            resolved[field] = value
    for flag in SITE_OVERRIDABLE_FLAGS:
        if isinstance(override.get(flag), bool):   # only an actual boolean is a statement
            resolved[flag] = override[flag]
    return resolved


def sender_address(ship_from: dict, owner_email: str = "", *,
                   organization: dict | None = None) -> dict:
    """The ship-from address with an email on it, because a carrier will not buy a label without one.

    Shippo rejects a purchase with `Attribute "address_from.email" must not be empty` -- and does NOT
    reject a rate request, so a tenant can price a parcel all week and only discover the gap at the moment
    they try to post it (reported 2026-10-05, on a ship-from address saved before the field mattered).

    THREE sources, each of them the seller:

    1. the address's own email -- the one the tenant typed on the warehouse itself;
    2. the **SELLING BUSINESS's verified address** (plans/SHIPPING_PER_SITE.md §S2): a label's sender
       address is for the carrier to reach THEM, and a tenant running two shops had both labels carry the
       account's single address;
    3. the account the tenant signs in with.

    There were four until §P4 deleted the account-level business email; it sat between 2 and 3 and this
    took it as a `business` dict, which is why the parameter is gone rather than ignored -- a parameter
    nothing reads is one a caller keeps supplying in the belief it matters.

    The Site's address must be VERIFIED to be used, for the same reason it must be to carry a Reply-To:
    nobody has proven an unverified one is reachable, and a carrier's "we could not deliver" notice going
    nowhere is worse than one going to the account owner.

    An address that already carries an email is returned untouched.
    """
    address = dict(ship_from or {})
    if _clean(address.get("email")):
        return address
    org = organization if isinstance(organization, dict) else {}
    site_email = _clean(org.get("email")) if org.get("email_verified") else ""
    fallback = site_email or _clean(owner_email)
    if fallback:
        address["email"] = fallback
    return address


def packable_items(lines: list[dict[str, Any]], products_by_id: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Order lines + product documents -> what `pack()` takes.

    One place that knows the difference between a product's OWN size and the BOX a tenant declared for it,
    so the label buyer, the price estimator and the carrier calculator cannot each read it differently and
    quote three different parcels for the same order.

    A line with no shipping requirement is skipped entirely: a download has no parcel, and including it
    would add a zero-sized nothing to the packing maths.

    So is a line shipped OUTSIDE Junior Bay (plans/SHIPPING_MANAGEMENT.md §3.2): it is charged for and never
    packed, rated or labelled, and its dimensions are not asked for. The line's own record decides when it
    has one -- an order keeps the answer it was sold with -- and the product as it is now decides otherwise.
    """
    items = []
    for line in lines or []:
        product = products_by_id.get(str(line.get("product_id") or "")) or {}
        fulfillment = product.get("fulfillment") or {}
        if shipping_scope.line_management(line, product) in (shipping_scope.NONE, shipping_scope.EXTERNAL):
            continue
        own = fulfillment.get("item_dimensions") or {}
        item: dict[str, Any] = {
            "product_id": str(line.get("product_id") or ""),
            "quantity": max(1, int(line.get("quantity") or 1)),
            # PACKED weight -- the thing in its own box, which is what `weight_lb` has always meant.
            "weight": fulfillment.get("weight_lb"),
            # BARE weight, for when several items share one box. Absent on every product stored before
            # this field existed, and the packer over-estimates rather than guessing (safe direction).
            "item_weight": own.get("weight_lb"),
            # A pouch squashes into a padded mailer; a jar does not. Two items of identical dimensions
            # pack differently depending on which they are, and only the tenant knows.
            "compressible": bool(fulfillment.get("compressible")),
            # A declared box is an EXCEPTION, not the default route -- see plans/SHIPPING_PROVIDERS.md,
            # "The item/box inversion". It applies only when the tenant says this thing ships on its own.
            "ships_alone": bool(fulfillment.get("ships_alone")),
        }
        for source, target in (("length_in", "length"), ("width_in", "width"), ("height_in", "height")):
            if own.get(source):
                item[target] = own[source]
        # ONLY when the tenant opted in. The builder wrote a default 10x8x4 package onto every physical
        # product, and the fields that would have shown it are hidden unless "Always ships in its own box"
        # is ticked -- so a box nobody chose, and nobody could see, was dictating parcels. Gated here as
        # well as in the builder because the stale documents already exist, and this makes them inert
        # without waiting for anything to be re-saved.
        declared = (fulfillment.get("dimensions") or {}) if fulfillment.get("ships_alone") else {}
        if all(declared.get(field) for field in ("length_in", "width_in", "height_in")):
            item["package"] = {
                "length": declared["length_in"], "width": declared["width_in"], "height": declared["height_in"],
                "weight": fulfillment.get("weight_lb"),
            }
        items.append(item)
    return items


def return_address(config: dict[str, Any] | None) -> dict[str, Any]:
    """Where returns go: the one configured, or the ship-from address.

    Derived rather than required. Most sellers take returns where they ship from, so asking for it twice
    is typing that exists only to satisfy a validator -- and a duplicate that can drift from the original.
    """
    config = config or {}
    configured = config.get("return_address")
    if isinstance(configured, dict) and configured.get("street1"):
        return dict(configured)
    ship_from = config.get("ship_from_address")
    return dict(ship_from) if isinstance(ship_from, dict) else {}


def unmeasured_products(products: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Every shippable product with no size of its own, and a SUGGESTION where one can be had.

    plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P0d. `product_readiness` already names them in prose; this
    returns them in a shape a screen can edit, because the obstacle was never the warning. Measured
    2026-10-01: 2 of 15 dev and 0 of 4 prod shippable products carry dimensions, and
    `product_readiness` has said so since 2026-09-24.

    **The suggestion is a suggestion, never a pre-fill.** Copying a similar product's measurements into a
    form the tenant then saves without looking would manufacture data that reads as measured and is not --
    which is precisely what P0a exists to stop. It is offered with the name of the product it came from, so
    accepting it is a decision: *"Beta Alanine was 4x3x2, 1 lb -- use those?"*
    """
    shippable, measured = [], {}
    for product in products or []:
        fulfillment = (product or {}).get("fulfillment") or {}
        if shipping_scope.never_ships(product) or shipping_scope.is_external(product):
            continue             # not posted, or not by us: its size is nobody's business here
        if str(product.get("product_type") or "") not in ("physical", ""):
            continue
        complete = shipping_scope.is_measured(product)
        category = str(product.get("category") or "").strip().lower()
        if complete:
            # The most recent measured product per category becomes that category's suggestion.
            measured.setdefault(category, product)
            continue
        shippable.append(product)

    out = []
    for product in shippable:
        category = str(product.get("category") or "").strip().lower()
        like = measured.get(category)
        row = {"product_id": str(product.get("product_id") or ""),
               "name": str(product.get("name") or product.get("product_id") or "a product"),
               "category": str(product.get("category") or "")}
        if like:
            own = (like.get("fulfillment") or {}).get("item_dimensions") or {}
            row["suggestion"] = {
                "from_name": str(like.get("name") or ""),
                "length_in": own.get("length_in"), "width_in": own.get("width_in"),
                "height_in": own.get("height_in"),
                "weight_lb": own.get("weight_lb") or (like.get("fulfillment") or {}).get("weight_lb"),
            }
        out.append(row)
    return out


def _positive(value: Any) -> bool:
    try:
        return float(value or 0) > 0
    except (TypeError, ValueError):
        return False


def dimensions_consequence(config: dict[str, Any] | None) -> dict[str, str]:
    """What leaving a product unmeasured actually COSTS this tenant, given the zones they configured.

    plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P0b. The obvious warning -- *"leaving this blank will prevent
    you from charging shipping"* -- is true for two of the four zone rules and FALSE for the other two:

        free            works with no dimensions
        flat            works with no dimensions -- $7 is $7
        flat_rate_box   needs them: nothing to match to a box
        live            needs them: nothing to rate

    A tenant on flat zones who is told they cannot charge shipping, and then finds that they can, learns
    to ignore every other warning the product shows. This repo has removed four of those already; a fifth
    is not worth the convenience of one sentence that fits every case.

    Returns `{severity, message}`. `severity` is `"warning"` when a real charge is lost and `"info"` when
    only label-buying is, and the message is empty when there is nothing true to say -- a tenant who has
    not configured shipping at all is at step 2 of 5 and has made no decision to warn them about.
    """
    rules = {str((zone or {}).get("rule", {}).get("type") or "")
             for zone in (config or {}).get("zones") or []}
    if not rules:
        # No zones means no shipping decision yet. Silence is the honest answer, not a default warning.
        return {"severity": "", "message": ""}
    if "live" in rules:
        return {"severity": "warning",
                "message": ("You charge live carrier rates. Without a size and weight this product "
                            "cannot be rated, and buyers will not be able to order it until its "
                            "measurements are added.")}
    if "flat_rate_box" in rules:
        return {"severity": "warning",
                "message": ("You price shipping by the box an order fits. Without a size and weight this "
                            "product cannot be matched to a box, and buyers will not be able to order it "
                            "until its measurements are added.")}
    return {"severity": "info",
            "message": ("Your shipping rates do not depend on size, so buyers are still charged. You will "
                        "not be able to buy labels for this product until it has a size and weight.")}


# The two zone rules that cannot price a parcel they have never been given the size of. `free` and `flat`
# are deliberately absent: $7 is $7 whatever the box, and a free zone is free. Same split as
# `dimensions_consequence`, which is the tenant-facing half of this same fact.
DIMENSION_DEPENDENT_RULES = frozenset({"live", "flat_rate_box"})


def rules_need_dimensions(config: dict[str, Any] | None) -> bool:
    """Whether any zone this tenant configured prices by the size of the parcel."""
    return any(str((zone or {}).get("rule", {}).get("type") or "") in DIMENSION_DEPENDENT_RULES
               for zone in (config or {}).get("zones") or [])


def product_is_measured(product: dict[str, Any] | None) -> bool:
    """Whether this product carries a usable size AND weight -- the same completeness test
    `unmeasured_products` applies, so the notice on the product and this cannot disagree."""
    return shipping_scope.is_measured(product)


def shipping_is_quotable(products: list[dict[str, Any]] | None,
                         config: dict[str, Any] | None) -> bool:
    """Can a buyer be shown a shipping price for this offer at all?

    The shipping element is the ONLY thing on a page that collects a postal code, and a quote without one
    returns `needs: postal_code` -- so Stripe gets no shipping option, the buyer pays nothing to post, and
    nobody is told. A real order shipped a Large box for $7.83 having collected $0 that way (2026-10-06).
    Hiding the element is therefore the expensive direction to be wrong in, and everything here is shaped
    to be wrong in the other one.

    TRUE unless we are certain. Two things have to be true together before an element disappears:

      * the tenant's zones price BY SIZE (`live`, `flat_rate_box`). On `free` or `flat` the quote never
        reads a dimension -- measured on all four rules with a product carrying none: free returned one
        option, flat returned one option charging the full $7, and only the other two came back empty.
        A flat-rate store losing its postcode field over an unmeasured product is exactly the 2026-10-06
        failure, and the product screen already tells those tenants the truth (`dimensions_consequence`
        answers "info", not "warning", for them).
      * and NOTHING on the offer is measured. One measured product among several leaves the element in
        place: that order still cannot be packed, but the honest failure is an empty option list the
        tenant can fix, not a parcel posted for free.
    """
    # Only what Junior Bay packs can be unquotable for want of a size. An externally shipped product is
    # priced by the zone's fallback and has no dimensions to be missing.
    shippable = [product for product in products or [] if shipping_scope.is_platform(product)]
    if not shippable:
        return True              # nothing of ours ships; the element is not offered for other reasons anyway
    if not rules_need_dimensions(config):
        return True              # free/flat price it without ever looking at a dimension
    return any(product_is_measured(product) for product in shippable)


def shipping_configuration_warnings(products: list[dict[str, Any]] | None,
                                    config: dict[str, Any] | None) -> list[str]:
    """What stops THESE products being bought, in sentences a merchant can act on. Empty when nothing does.

    plans/SHIPPING_MANAGEMENT.md §9.12. Two gaps, and both refuse the sale at checkout, so both are said
    wherever the merchant is about to rely on these products: the product editor and the page builder.

      * a product Junior Bay packs has no measurements, and a zone prices by box or by carrier;
      * a product ships outside Junior Bay, and such a zone has no external shipping fallback.

    A tenant on free, flat or per-item rates is told nothing: those never needed a size or a fallback.
    """
    from stripe_link.domain.shipping_zones import FLAT_RATE_BOX, SIZE_PRICED, is_catch_all, zone_countries, zones_of

    products = [product for product in products or [] if isinstance(product, dict)]
    warnings: list[str] = []
    sized = []
    for zone in zones_of(config):
        kind = str(((zone or {}).get("rule") or {}).get("type") or "").lower()
        if kind in SIZE_PRICED:
            name = str(zone.get("name") or "").strip() or (
                "Everywhere else" if is_catch_all(zone) else ", ".join(zone_countries(zone)))
            sized.append((name, "box-priced shipping" if kind == FLAT_RATE_BOX else "live carrier rates"))
    if sized:
        where = "; ".join(f"{name} ({method})" for name, method in sized[:3])
        for product in products:
            if shipping_scope.is_platform(product) and not shipping_scope.is_measured(product):
                warnings.append(
                    f"Shipping configuration incomplete. {str(product.get('name') or 'A product')} has no "
                    f"weight and dimensions, and these shipping zones need them: {where}. Buyers shipping "
                    "there cannot order it until its measurements are added on the product.")
    warnings.extend(gap["message"] for gap in external_fallback_gaps(products, config))
    return warnings


def _zones_without_external_fallback(config: dict[str, Any] | None) -> list[tuple[str, str]]:
    """`[(zone name, rule type)]` for every zone priced by box or by carrier with no external fallback."""
    from stripe_link.domain.shipping_zones import SIZE_PRICED, external_fallback, is_catch_all, zone_countries, zones_of

    out = []
    for zone in zones_of(config):
        kind = str(((zone or {}).get("rule") or {}).get("type") or "").lower()
        if kind not in SIZE_PRICED or external_fallback(zone) is not None:
            continue
        out.append((str(zone.get("name") or "").strip() or (
            "Everywhere else" if is_catch_all(zone) else ", ".join(zone_countries(zone))), kind))
    return out


def external_fallback_missing(config: dict[str, Any] | None) -> list[str]:
    """The zones that could not price a product shipped outside Junior Bay, WHETHER OR NOT the catalogue
    holds one yet. For the product editor, which has to say so at the moment "managed externally" is
    chosen -- before there is such a product for `external_fallback_gaps` to find."""
    return [name for name, _ in _zones_without_external_fallback(config)]


def external_fallback_gaps(products: list[dict[str, Any]] | None,
                           config: dict[str, Any] | None) -> list[dict[str, str]]:
    """Zones that cannot price a product shipped outside Junior Bay: `[{zone, method, message}]`.

    plans/SHIPPING_MANAGEMENT.md §4.5. A gap exists only when BOTH are true: the catalogue holds at least
    one externally shipped product, and a zone prices by box or by carrier with no external fallback. A
    tenant with no such product is told nothing -- there is nothing for them to do -- and an explicit
    `free` or zero is an answer, not a gap. Checkout refuses an affected sale
    (`external_shipping_fallback_required`); this is the merchant hearing about it first.
    """
    from stripe_link.domain.shipping_zones import FLAT_RATE_BOX

    if not any(shipping_scope.is_external(product) for product in products or []):
        return []
    gaps = []
    for name, kind in _zones_without_external_fallback(config):
        method = "box-priced shipping" if kind == FLAT_RATE_BOX else "live carrier rates"
        gaps.append({"zone": name, "method": kind, "message": (
            f"Shipping configuration incomplete. Your {name} shipping zone uses {method}, but no shipping "
            f"rate has been configured for externally managed products. Orders containing them cannot be "
            f"placed until one is set.")})
    return gaps


def product_readiness(products: list[dict[str, Any]] | None) -> list[str]:
    """What is still missing on the PRODUCTS before an order can be packed properly. Empty means ready.

    The companion to `label_readiness`, and it exists for the same reason: item dimensions are OPTIONAL to
    create a product — a tenant who walks their parcels to the post office is a first-class tenant and the
    shipping module must never become compulsory by the back door — but they are NECESSARY to pack an
    order into one box. That is a readiness question, not a validation one, and answering it by refusing
    the save is how a tenant ends up unable to list a product until they have found a tape measure.

    It is worth surfacing rather than leaving silent: measured 2026-09-24, 0 of 4 production and 1 of 11
    sandbox shippable products carried item dimensions, so the packer's multi-item branch had never run
    and every bundle quoted one parcel per item. Nothing announced that.
    """
    unmeasured = []
    unweighed = []
    for product in products or []:
        fulfillment = (product or {}).get("fulfillment") or {}
        if shipping_scope.never_ships(product) or shipping_scope.is_external(product):
            continue
        own = fulfillment.get("item_dimensions") or {}
        name = str(product.get("name") or product.get("product_id") or "a product")
        if not all(own.get(field) for field in ("length_in", "width_in", "height_in")):
            unmeasured.append(name)
        elif not own.get("weight_lb"):
            # Dimensions without a bare weight still pack; the weight falls back to the packed figure,
            # which over-estimates. Worth mentioning, not worth blocking on.
            unweighed.append(name)

    missing = []
    if unmeasured:
        one = len(unmeasured) == 1
        missing.append(
            f"{_and_more(unmeasured)} {'has' if one else 'have'} no size of {'its' if one else 'their'} "
            f"own — orders containing {'it' if one else 'them'} ship one parcel per item, which costs more.")
    if unweighed:
        one = len(unweighed) == 1
        missing.append(
            f"{_and_more(unweighed)} {'is' if one else 'are'} measured but not weighed — shared-box "
            "shipping is over-estimated until you add a weight.")
    return missing


def _and_more(names: list[str], shown: int = 3) -> str:
    """Name a few, count the rest. A readiness line listing forty products is not actionable."""
    if len(names) <= shown:
        return ", ".join(names)
    return f"{', '.join(names[:shown])} and {len(names) - shown} more"




def shipping_opted_out(config: dict[str, Any] | None) -> bool:
    """Has the tenant DELIBERATELY turned shipping off?

    Not `enabled is False`, and the difference is a migration that would otherwise have broken every
    tenant on deploy. The "Enable shipping" checkbox was read by nothing until 2026-10-11 -- declared,
    rendered, saved, and gating nothing -- so every config in existence carries `enabled: false` simply
    because nobody ever ticked a box that did nothing. Treating that as a decision would have switched
    shipping off for everyone who had it working.

    So the gate reads the OPT-OUT, which is only ever written when a tenant unticks a box that was
    ticked. Absent means "never decided", which behaves exactly as before.
    """
    return bool((config or {}).get("enabled_opt_out"))


def _has_key_for_mode(provider: dict[str, Any], stripe_mode: str) -> bool:
    """A key this mode can actually use: its own slot, or a pre-split key whose prefix matches.

    The legacy case cannot be decided here -- only a decrypt reveals the prefix, and this function has no
    cipher -- so a config that still carries one is treated as ready and the real answer comes from
    `provider_credentials` at the moment a rate or label is requested. Readiness is a prompt, not a gate;
    being optimistic here costs a clearer error later, while being pessimistic would tell a tenant with a
    working setup to re-enter a key they already have.
    """
    from stripe_link.domain import shipping_keys

    if shipping_keys.key_slot(provider, stripe_mode).get("api_key_ref"):
        return True
    return bool(shipping_keys.legacy_ref(provider))


def label_readiness(config: dict[str, Any] | None, stripe_mode: str = "test") -> list[str]:
    """What is still missing before this tenant can buy a label. Empty means ready.

    Separate from validation on purpose. "Is this document well-formed" and "is this setup complete enough
    to do X" are different questions, and answering the second by refusing to SAVE is how a tenant ends up
    unable to test a key until they have typed two addresses they do not have yet.

    Only actionable items, each naming the thing to go and do.
    """
    config = config or {}
    from stripe_link.domain import shipping_keys

    missing = []
    if shipping_opted_out(config):
        # FIRST, and alone: every other blocker is "finish setting this up", and listing them beside a
        # deliberate off switch would read as a to-do list for something the tenant has already decided
        # against.
        return ["Shipping is turned off. Tick \u201cEnable shipping\u201d to offer rates and buy labels."]
    provider = config.get("provider") or {}
    if not provider.get("name"):
        missing.append("Choose a shipping provider.")
    elif provider.get("name") != "mock" and not _has_key_for_mode(provider, stripe_mode):
        # NAMES THE MODE. Readiness is per mode now, and "Add your provider's API key" to a tenant whose
        # live key is sitting right there would read as the software having lost it
        # (domain/shipping_keys.py).
        missing.append(f"Add your provider's API key for {shipping_keys.normalize_mode(stripe_mode)} mode.")
    elif provider.get("connection_status") != "connected":
        missing.append("Test the connection to confirm the key works.")
    ship_from = config.get("ship_from_address") or {}
    if not all(ship_from.get(field) for field in REQUIRED_ADDRESS_FIELDS):
        missing.append("Add a complete ship-from address.")
    # A parcel can come from a box the items are packed into, or from a product's own declared package.
    # Neither is configured HERE, so an empty box catalog is a hint rather than a blocker.
    if not tenant_boxes(config):
        missing.append("Add at least one box, or set Package Dimensions on each product you ship.")
    return missing


MANUAL_PROVIDER = "manual"


def manual_shipment_id(order_id: str, covers: str = "all") -> str:
    """The id of a shipment the tenant recorded by hand, for one part of an order.

    Its own id, never a label's. "Mark shipped" used to write `shp_<order>_outbound_1` -- the first label's
    id -- so recording a parcel by hand could land on top of a bought label and erase its tracking number
    and its cost (plans/SHIPPING_MANAGEMENT.md D3). Derived, like a label's: a second click for the same
    part finds the first record instead of making another.
    """
    order = str(order_id or "").strip()
    if not order:
        raise ShipmentError("A shipment needs the order it ships.")
    part = str(covers or "all").strip().lower()
    if part not in ("all", "platform", "external"):
        raise ShipmentError("A shipment covers the platform part, the external part, or all of an order.")
    return f"shp_{order}_manual_{part}"


def build_manual_shipment(
    *,
    order: dict[str, Any],
    carrier: str = "",
    service: str = "",
    tracking_number: str = "",
    tracking_url: str = "",
    shipped_at: int = 0,
    kind: str = "outbound",
    sequence: int = 1,
    now: int = 0,
) -> dict[str, Any]:
    """A parcel the tenant posted themselves.

    Deliberately NOT `build_shipment` with the provider bits left blank. That one demands a parcel and a
    validated ship-from address because it is about to spend money at a carrier and a wrong address is a
    wasted label. This one records something that has ALREADY happened, and demanding measurements for a
    box already in the post would block the tenant from telling their customer the truth.

    A tracking number is OPTIONAL. USPS First-Class Mail carries none, and a tenant who posted a padded
    envelope at letter rate has nothing to type (see domain/carriers.py).
    """
    order = order or {}
    order_id = str(order.get("order_id") or "").strip()
    if not order_id:
        raise ShipmentError("A shipment needs the order it ships.")
    stamp = int(now or 0)
    shipment = {
        "schema_version": "2026-05-29",
        "document_type": "shipment",
        "tenant_id": str(order.get("tenant_id") or ""),
        "shipment_id": shipment_id_for(order_id, kind, sequence),
        "order_id": order_id,
        "kind": kind,
        "status": "shipped",
        "stripe_mode": str(order.get("stripe_mode") or order.get("mode") or "test"),
        # An OBJECT, like every other shipment's, because the schema says so -- "manual" is an honest
        # answer to "who provided this label": the tenant, at the post office.
        "provider": {"name": MANUAL_PROVIDER},
        "carrier": str(carrier or "").strip(),
        "service": str(service or "").strip(),
        "tracking_number": str(tracking_number or "").strip(),
        "tracking_url": str(tracking_url or "").strip(),
        "shipped_at": int(shipped_at or stamp),
        "created_at": stamp,
        "updated_at": stamp,
    }
    to_address = order.get("shipping_address")
    if isinstance(to_address, dict) and to_address:
        # A snapshot, for the same reason build_shipment snapshots: an address corrected next week must not
        # rewrite where last week's parcel went.
        shipment["to_address"] = dict(to_address)
    return shipment
