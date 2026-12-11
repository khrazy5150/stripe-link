"""Order bumps chosen on our page, before the Checkout Session (plans/ORDER_BUMP_PLATFORM_FEE.md B1).

Until B1 a bump was a Stripe `optional_items` entry, ticked on Stripe's page after `application_fee_amount`
was fixed, so the platform fee was never collected on it and its parcel never reached the shipping quote.
These tests pin the replacement: the page sends OUR price ids, the server resolves them into ordinary lines,
and everything downstream -- fee, shipping, surcharge, COGS, the webhook, the upsell box -- sees them once.
"""
import json
import time
import unittest
from unittest.mock import patch

from handlers.checkout import (
    _quote_parcels,
    apply_order_bumps,
    build_checkout_payload,
    shipping_quote,
)
from handlers.stripe_webhook import fee_breakdown_from_session, order_record_from_session
from handlers.upsell import box_so_far
from stripe_link.domain import order_bumps
from stripe_link.domain.order_bumps import BumpUnavailable
from stripe_link.domain.receipting.model import is_confirmed_checkout
from stripe_link.domain.shipping_quotes import build_quote, cache_id
from stripe_link.domain.shipping_quotes import fingerprint as quote_fingerprint

DIMS = {"requires_shipping": True,
        "item_dimensions": {"length_in": 6, "width_in": 4, "height_in": 3, "weight_lb": 1.0}}


def products():
    return {
        "main": {"product_id": "main", "name": "Dog Bed", "product_type": "physical", "status": "active",
                 "stripe_mode": "test", "fulfillment": DIMS, "unit_cost": 700,
                 "prices": [{"price_id": "pr_main", "unit_amount": 2000, "currency": "usd"}]},
        "bump": {"product_id": "bump", "name": "Puppy Dog Bowl", "description": "Non-slip steel bowl",
                 "product_type": "physical", "status": "active", "stripe_mode": "test", "fulfillment": DIMS,
                 "unit_cost": 300,
                 "prices": [{"price_id": "pr_bump", "unit_amount": 953, "currency": "usd",
                             "context": "order_bump", "shipping_surcharge": 49,
                             "stripe_price_id": "price_synced_bump"}]},
        "ebook": {"product_id": "ebook", "name": "Training Guide", "product_type": "digital",
                  "status": "active", "stripe_mode": "test",
                  "prices": [{"price_id": "pr_ebook", "unit_amount": 1000, "currency": "usd"}]},
    }


def offer(*, main="main", main_price="pr_main", shipping=None, bumps=(("bump", "pr_bump"),)):
    out = {"offer_id": "o1", "stripe_mode": "test", "checkout": {"mode": "payment"},
           "items": [{"product_id": main, "price_id": main_price, "quantity": 1}],
           "funnel": {"order_bumps": [{"product_id": p, "price_id": pr} for p, pr in bumps]}}
    if shipping:
        out["shipping"] = shipping
    return out


def resolved(main="main", amount=2000, recurring=None):
    line = {"product_id": main, "price_id": f"pr_{main}", "quantity": 1, "unit_amount": amount,
            "line_amount": amount, "currency": "usd"}
    if recurring:
        line["recurring"] = recurring
    return {"items": [line], "subtotal": amount, "currency": "usd"}


FLAT_ZONE = {"zones": [{"destinations": [{"country": "US"}], "rule": {"type": "flat", "amount": 700}}]}


def build(the_offer, the_resolved, *, config=FLAT_ZONE, **kw):
    return build_checkout_payload(tenant_id="t1", offer=the_offer, products_by_id=products(),
                                  resolved=the_resolved, success_url="https://x/s", cancel_url="https://x/c",
                                  shipping_config=config, **kw)


def with_bump(the_offer=None, the_resolved=None, raw="pr_bump"):
    return apply_order_bumps(the_offer or offer(), products(), the_resolved or resolved(), raw)


def shipping_amounts(built):
    return [v for k, v in sorted(built.items()) if k.endswith("[fixed_amount][amount]")]


# --- the domain module -------------------------------------------------------------------------------


class WhatTheRequestNames(unittest.TestCase):
    def test_accepts_a_comma_list_or_a_list(self):
        self.assertEqual(order_bumps.requested_ids("a,b"), ["a", "b"])
        self.assertEqual(order_bumps.requested_ids(["a", "b"]), ["a", "b"])

    def test_nothing_requested_is_no_add_ons(self):
        for raw in (None, "", ",", []):
            self.assertEqual(order_bumps.requested_ids(raw), [], raw)

    def test_a_repeat_collapses_to_one(self):
        """B1.8: a double-submitted or tampered request buys the add-on once."""
        self.assertEqual(order_bumps.requested_ids("a,a,b,a"), ["a", "b"])

    def test_a_malformed_id_is_refused_not_dropped(self):
        with self.assertRaises(BumpUnavailable):
            order_bumps.requested_ids("good,<script>")

    def test_a_flood_is_refused(self):
        with self.assertRaises(BumpUnavailable):
            order_bumps.requested_ids(",".join(f"p{i}" for i in range(order_bumps.MAX_BUMPS + 1)))


class WhatTheOfferSells(unittest.TestCase):
    def offered(self, mutate=None, the_offer=None):
        prods = products()
        if mutate:
            mutate(prods)
        return [e["price_id"] for e in order_bumps.offered(the_offer or offer(), prods, key_mode="test")]

    def test_a_configured_bump_is_offered(self):
        self.assertEqual(self.offered(), ["pr_bump"])

    def test_refusals(self):
        cases = {
            "archived product": lambda p: p["bump"].update(status="archived"),
            "inactive price": lambda p: p["bump"]["prices"][0].update(active=False),
            "not an order_bump price": lambda p: p["bump"]["prices"][0].update(context="standard"),
            "recurring price": lambda p: p["bump"]["prices"][0].update(pricing_model="recurring"),
            "other mode": lambda p: p["bump"].update(stripe_mode="live"),
            "no amount": lambda p: p["bump"]["prices"][0].update(unit_amount=0),
            "product gone": lambda p: p.pop("bump"),
        }
        for name, mutate in cases.items():
            with self.subTest(name):
                self.assertEqual(self.offered(mutate), [])

    def test_two_entries_for_one_product_show_once(self):
        def second_price(p):
            p["bump"]["prices"].append(dict(p["bump"]["prices"][0], price_id="pr_bump2"))
        the_offer = offer(bumps=(("bump", "pr_bump"), ("bump", "pr_bump2")))
        self.assertEqual(self.offered(second_price, the_offer), ["pr_bump"])

    def test_a_bump_for_the_landing_product_is_kept(self):
        """The dashboard supports "standard + order_bump" on one product deliberately (B1.8)."""
        def bump_price_on_main(p):
            p["main"]["prices"].append({"price_id": "pr_main_bump", "unit_amount": 1500, "currency": "usd",
                                        "context": "order_bump"})
        the_offer = offer(bumps=(("main", "pr_main_bump"),))
        self.assertEqual(self.offered(bump_price_on_main, the_offer), ["pr_main_bump"])


class ResolvingTheChoice(unittest.TestCase):
    def test_an_id_the_offer_does_not_sell_is_refused(self):
        for raw in (["pr_main"], ["pr_nope"]):
            with self.subTest(raw=raw), self.assertRaises(BumpUnavailable):
                order_bumps.resolve(offer(), products(), raw, key_mode="test", currency="usd")

    def test_a_currency_mismatch_is_refused(self):
        with self.assertRaises(BumpUnavailable):
            order_bumps.resolve(offer(), products(), ["pr_bump"], key_mode="test", currency="gbp")

    def test_the_line_is_priced_from_our_records(self):
        [line] = order_bumps.resolve(offer(), products(), ["pr_bump"], key_mode="test", currency="usd")
        self.assertEqual((line["unit_amount"], line["line_amount"], line["quantity"]), (953, 953, 1))
        self.assertTrue(line["order_bump"])
        self.assertEqual(line["shipping_surcharge"], 49)

    def test_the_subtotal_grows_by_merchandise_not_postage(self):
        grown, _fee = with_bump()
        self.assertEqual(grown["subtotal"], 2953)
        self.assertEqual(len(grown["items"]), 2)

    def test_the_buyer_message_never_names_the_mechanism(self):
        self.assertNotIn("bump", BumpUnavailable.buyer_message.lower())


def postage_line(built):
    """(name, amount) of the add-ons' separate postage line, or None."""
    for key, value in built.items():
        if key.endswith("[price_data][product_data][metadata][bump_postage]") and value == "1":
            prefix = key[: key.index("]") + 1]
            assert built[f"{prefix}[price_data][product_data][tax_code]"] == "txcd_92010001"
            assert built[f"{prefix}[quantity]"] == "1"
            return built[f"{prefix}[price_data][product_data][name]"], built[f"{prefix}[price_data][unit_amount]"]
    return None


# --- the fee --------------------------------------------------------------------------------------------


class TheFeeBase(unittest.TestCase):
    def test_payment_mode_fees_the_add_on(self):
        grown, fee_base = with_bump()
        self.assertIs(fee_base, grown)
        self.assertEqual(fee_base["subtotal"], 2953)

    def test_subscription_mode_keeps_the_recurring_percent_base(self):
        """B1.10: the percent is computed from the recurring line alone, so renewals stay exact."""
        base = resolved(recurring={"interval": "month"})
        grown, fee_base = with_bump(the_resolved=base)
        self.assertEqual(fee_base["subtotal"], 2000)
        self.assertEqual(grown["subtotal"], 2953)

    def test_a_subscription_add_on_is_a_one_time_first_invoice_line(self):
        grown, _ = with_bump(the_resolved=resolved(recurring={"interval": "month"}))
        built = build(offer(), grown)
        self.assertEqual(built["mode"], "subscription")
        self.assertEqual(built["line_items[1][price_data][unit_amount]"], "953")
        self.assertFalse([k for k in built if k.startswith("line_items[1]") and "[recurring]" in k])
        # Its postage is a separate ONE-TIME line, so it bills on the first invoice only.
        self.assertEqual(postage_line(built), ("One-time shipping", "49"))
        self.assertEqual(built["metadata[bump_postage_line]"], "1")
        self.assertNotIn("metadata[bump_postage_in_shipping]", built)
        self.assertFalse([k for k in built if k.startswith("line_items[2]") and "[recurring]" in k])

    def test_the_postage_line_comes_after_a_paid_trial_line(self):
        base = resolved(recurring={"interval": "month"})
        base["items"][0].update(trial_period_days=7, trial_price=100)
        grown, _ = with_bump(the_resolved=base)
        built = build(offer(), grown)
        self.assertEqual(built["line_items[2][price_data][unit_amount]"], "100")
        self.assertEqual(built["line_items[3][price_data][product_data][name]"], "One-time shipping")
        self.assertEqual(built["line_items[3][price_data][unit_amount]"], "49")

    def test_a_paid_trial_line_does_not_overwrite_the_add_on(self):
        base = resolved(recurring={"interval": "month"})
        base["items"][0].update(trial_period_days=7, trial_price=100)
        grown, _ = with_bump(the_resolved=base)
        built = build(offer(), grown)
        self.assertEqual(built["line_items[1][price_data][product_data][name]"], "Puppy Dog Bowl")
        self.assertEqual(built["line_items[2][price_data][unit_amount]"], "100")


# --- the payload --------------------------------------------------------------------------------------


class ThePayload(unittest.TestCase):
    def test_never_optional_items(self):
        grown, _ = with_bump()
        self.assertFalse([k for k in build(offer(), grown) if k.startswith("optional_items")])

    def test_the_line_carries_what_the_page_showed(self):
        grown, _ = with_bump()
        built = build(offer(), grown)
        self.assertEqual(built["line_items[1][price_data][product_data][name]"], "Puppy Dog Bowl")
        self.assertEqual(built["line_items[1][price_data][product_data][description]"], "Non-slip steel bowl")
        self.assertNotIn("line_items[1][price]", built, "inline, never the synced price with postage baked in")

    def test_cogs_counts_the_add_on_once(self):
        grown, _ = with_bump()
        built = build(offer(), grown)
        self.assertEqual(built["metadata[cogs]"], "1000")  # 700 + 300
        self.assertNotIn("metadata[bump_cogs]", built)

    def test_a_physical_add_on_on_a_digital_item_collects_an_address(self):
        the_offer = offer(main="ebook", main_price="pr_ebook")
        plain = build(the_offer, resolved(main="ebook", amount=1000))
        self.assertNotIn("shipping_address_collection[allowed_countries][0]", plain)
        grown, _ = with_bump(the_offer, resolved(main="ebook", amount=1000))
        built = build(the_offer, grown)
        self.assertEqual(built["shipping_address_collection[allowed_countries][0]"], "US")
        self.assertEqual(built["phone_number_collection[enabled]"], "true")


class TheSurchargeRule(unittest.TestCase):
    """B1.5: the surcharge applies only where shipping does not already pay for the add-on's parcel."""

    def test_a_flat_rate_keeps_the_surcharge(self):
        grown, _ = with_bump()
        built = build(offer(), grown)
        self.assertEqual(shipping_amounts(built), ["749"], "one Shipping charge: the rate and the add-on's own")
        self.assertEqual(built["line_items[1][price_data][unit_amount]"], "953")
        self.assertIsNone(postage_line(built))
        self.assertEqual(built["metadata[bump_postage]"], "pr_bump:49")
        self.assertEqual(built["metadata[bump_postage_total]"], "49")
        self.assertEqual(built["metadata[bump_postage_in_shipping]"], "1")
        self.assertNotIn("metadata[bump_postage_line]", built)

    def test_no_shipping_charged_keeps_the_surcharge(self):
        grown, _ = with_bump()
        built = build(offer(), grown, config={})
        self.assertEqual(built["line_items[1][price_data][unit_amount]"], "953")
        self.assertIsNone(postage_line(built))
        self.assertEqual(shipping_amounts(built), ["49"])
        self.assertEqual(built["shipping_options[0][shipping_rate_data][display_name]"], "Shipping")

    def test_a_per_item_rate_drops_it(self):
        per_item = {"options": [{"label": "Ground", "kind": "per_item", "amount": 200, "first_item_amount": 795}]}
        grown, _ = with_bump(offer(shipping=per_item))
        built = build(offer(shipping=per_item), grown)
        self.assertEqual(shipping_amounts(built), ["995"], "the rate already counts the add-on")
        self.assertEqual(built["line_items[1][price_data][unit_amount]"], "953")
        self.assertNotIn("metadata[bump_postage]", built)

    def test_crossing_a_free_threshold_keeps_it(self):
        """Free shipping pays for no parcel. The add-on made shipping cheaper, not its own postage paid."""
        free_above = {"options": [{"label": "Ground", "amount": 800}], "free_above_amount": 2500}
        grown, _ = with_bump(offer(shipping=free_above))
        built = build(offer(shipping=free_above), grown)
        self.assertEqual(shipping_amounts(built), ["49"], "free waives the rate, not the add-on's own charge")
        self.assertEqual(built["shipping_options[0][shipping_rate_data][display_name]"], "Shipping")
        self.assertEqual(built["line_items[1][price_data][unit_amount]"], "953")
        self.assertIsNone(postage_line(built))


# --- the quote ------------------------------------------------------------------------------------------


class Store:
    def __init__(self):
        self.rows = {}

    def get(self, tenant_id, quote_id):
        return self.rows.get((tenant_id, quote_id))

    def put(self, record):
        self.rows[(str(record["tenant_id"]), record["quote_id"])] = record


class Repo:
    def __init__(self, docs):
        self.docs = docs

    def get(self, tenant_id, doc_id):
        return self.docs.get(doc_id)


class Cipher:
    def decrypt(self, ref, **_kwargs):
        return "mock_key"


LIVE_ZONE = {
    "enabled_services": [{"service_token": "ups_ground", "label": "UPS Ground"}],
    "boxes": [{"name": "Medium", "length": 12, "width": 10, "height": 8, "empty_weight": 0.35}],
    "ship_from_address": {"postal_code": "80301", "country": "US", "street1": "1 Main", "city": "Denver",
                          "state": "CO"},
    "provider": {"name": "mock", "api_key_ref": "ref_1"},
    "zones": [{"destinations": [{"country": "US"}], "rule": {"type": "live"}}],
}
TO = {"country": "US", "postal_code": "80202", "region": "CO"}


class TheQuoteHoldsTheAddOns(unittest.TestCase):
    def quote_endpoint(self, bumps=None, store=None, config=FLAT_ZONE):
        with patch("handlers.checkout._tenant_shipping_config", return_value=config):
            response = shipping_quote(
                tenant_id="t1", offer_id="o1", product_id="main", price_id="pr_main", quantity="1",
                country="US", postal_code=TO["postal_code"], region=TO["region"], mode="test", bumps=bumps,
                offers_repo=Repo({"o1": offer()}), products_repo=Repo(products()),
                quotes_repo=store if store is not None else Store(), secret_cipher=Cipher())
        return response

    def test_the_endpoint_quotes_the_parcel_being_bought(self):
        store = Store()
        body = json.loads(self.quote_endpoint("pr_bump", store)["body"])
        [row] = store.rows.values()
        self.assertEqual(sorted(i["product_id"] for i in row["items"]), ["bump", "main"])
        self.assertEqual(body["quote_id"], row["quote_id"])

    def test_checkout_agrees_with_the_carrier_quote_it_was_given(self):
        """The fingerprints must match, or the buyer's chosen rate is thrown away at the pay button."""
        store = Store()
        body = json.loads(self.quote_endpoint("pr_bump", store, config=LIVE_ZONE)["body"])
        self.assertTrue(body.get("quote_id"), body)
        grown, _ = with_bump()
        built = build(offer(), grown, config=LIVE_ZONE, shipping_quote_id=body["quote_id"],
                      shipping_service=body["options"][0]["service_token"], quotes_repo=store,
                      ship_to_country="US", secret_cipher=Cipher())
        self.assertEqual(built["metadata[shipping_quote_id]"], body["quote_id"])
        self.assertEqual(built["metadata[bumps_in_quote]"], "1")
        self.assertEqual(built["line_items[1][price_data][unit_amount]"], "953", "no double postage")
        self.assertIsNone(postage_line(built))

    def test_a_flat_quote_keeps_the_surcharge(self):
        store = Store()
        quote_id = json.loads(self.quote_endpoint("pr_bump", store)["body"])["quote_id"]
        grown, _ = with_bump()
        built = build(offer(), grown, shipping_quote_id=quote_id, quotes_repo=store, ship_to_country="US")
        self.assertEqual(shipping_amounts(built), ["749"])
        self.assertEqual(built["line_items[1][price_data][unit_amount]"], "953")
        self.assertIsNone(postage_line(built))

    def test_a_quote_without_the_add_on_does_not_price_a_checkout_with_it(self):
        store = Store()
        stale = json.loads(self.quote_endpoint(None, store, config=LIVE_ZONE)["body"])["quote_id"]
        grown, _ = with_bump()
        built = build(offer(), grown, config=LIVE_ZONE, shipping_quote_id=stale, quotes_repo=store,
                      ship_to_country="US", secret_cipher=Cipher())
        self.assertNotEqual(built.get("metadata[shipping_quote_id]"), stale)

    def test_an_unknown_add_on_is_refused_by_the_endpoint(self):
        response = self.quote_endpoint("pr_main")
        self.assertEqual(response["statusCode"], 409)

    def test_a_carrier_quote_with_the_add_on_drops_the_surcharge(self):
        grown, _ = with_bump()
        lines = [{"product_id": i["product_id"], "price_id": i["price_id"], "quantity": 1} for i in grown["items"]]
        parcels = _quote_parcels(grown["items"], products(), LIVE_ZONE)
        from handlers.checkout import _quote_pricing
        pricing = _quote_pricing(offer(), LIVE_ZONE, lines, products())
        fp = quote_fingerprint(offer_id="o1", items=lines, parcels=parcels, destination=TO, pricing=pricing)
        quote = build_quote(pricing=pricing, quote_id=cache_id(tenant_id="t1", mode="test", cart_fingerprint=fp), tenant_id="t1",
                            mode="test", offer_id="o1", destination=TO, parcels=parcels, items=lines,
                            options=[{"service_token": "ups_ground", "carrier": "ups", "label": "UPS Ground",
                                      "amount": 845}], source="zone", now=int(time.time()))
        store = Store()
        store.put(quote)
        built = build(offer(), grown, config=LIVE_ZONE, shipping_quote_id=quote["quote_id"],
                      shipping_service="ups_ground", quotes_repo=store, ship_to_country="US",
                      secret_cipher=Cipher())
        self.assertEqual(shipping_amounts(built), ["845"])
        self.assertEqual(built["line_items[1][price_data][unit_amount]"], "953", "no double postage")
        self.assertIsNone(postage_line(built))
        self.assertEqual(built["metadata[bumps_in_quote]"], "1")


# --- the webhook ----------------------------------------------------------------------------------------


def b1_session(**meta):
    return {"id": "cs_test_b1", "amount_total": 3702, "currency": "usd", "payment_status": "paid",
            "livemode": False, "shipping_cost": {"amount_total": 700},
            "metadata": {"product_id": "main", "price_id": "pr_main", "order_bump_price_ids": "pr_bump",
                         "bump_postage": "pr_bump:49", "cogs": "1000", **meta}}


B1_LINES = [
    {"description": "Dog Bed", "amount_subtotal": 2000, "amount_total": 2000, "quantity": 1, "currency": "usd",
     "price": {"id": "price_main", "metadata": {"price_id": "pr_main"}}},
    {"description": "Puppy Dog Bowl", "amount_subtotal": 1002, "amount_total": 1002, "quantity": 1,
     "currency": "usd",
     "price": {"id": "price_adhoc_1", "metadata": {},
               "product": {"id": "prod_adhoc", "metadata": {"order_bump": "1", "price_id": "pr_bump",
                                                            "product_id": "bump"}}}},
]


# Since 2026-12-09: the add-on at its own price and the postage on a line of its own.
ITEMIZED_LINES = [
    B1_LINES[0],
    {**B1_LINES[1], "amount_subtotal": 953, "amount_total": 953},
    {"description": "Postage", "amount_subtotal": 49, "amount_total": 49, "quantity": 1, "currency": "usd",
     "price": {"id": "price_adhoc_2", "metadata": {},
               "product": {"id": "prod_adhoc2", "metadata": {"bump_postage": "1"}}}},
]


class ItemizedPostage(unittest.TestCase):
    def order(self):
        return order_record_from_session(b1_session(bump_postage_line="1"), "t1", 100, {}, line_items=ITEMIZED_LINES)

    def test_the_postage_line_is_shipping_not_an_item(self):
        order = self.order()
        self.assertEqual([l["name"] for l in order["line_items"]], ["Dog Bed", "Puppy Dog Bowl"])
        self.assertEqual(order["bump_shipping_amount"], 49)
        self.assertTrue(order["bump_postage_itemized"])
        self.assertNotIn("shipping_amount", order["line_items"][1], "the add-on line holds no postage")

    def test_the_fee_estimate_still_leaves_it_out(self):
        self.assertEqual(fee_breakdown_from_session(b1_session(bump_postage_line="1"))["platform_fee"],
                         fee_breakdown_from_session(b1_session())["platform_fee"])

    def test_the_receipt_shows_it_as_shipping_and_balances(self):
        from stripe_link.domain.receipting.model import checkout_payment
        order = {**self.order(), "shipping_amount": 700, "amount_total": 3702}
        payment = checkout_payment(order)
        self.assertEqual([l["amount"] for l in payment["lines"]], [2000, 953])
        self.assertEqual(payment["shipping"], 749)
        self.assertEqual(payment["adjustment"], 0)

    def test_a_product_report_counts_the_add_on_at_its_own_price(self):
        from stripe_link.domain.ledger import sale_lines
        self.assertEqual([l["gross"] for l in sale_lines(self.order())], [2000, 953])

    def test_a_legacy_folded_order_still_subtracts_its_postage(self):
        from stripe_link.domain.ledger import sale_lines
        legacy = order_record_from_session(b1_session(), "t1", 100, {}, line_items=B1_LINES)
        self.assertNotIn("bump_postage_itemized", legacy)
        self.assertEqual([l["gross"] for l in sale_lines(legacy)], [2000, 953])


class TheWebhookRecordsIt(unittest.TestCase):
    def test_the_add_on_line_is_flagged_and_attributed(self):
        order = order_record_from_session(b1_session(), "t1", 100, {}, line_items=B1_LINES)
        main, bump = order["line_items"]
        self.assertFalse(main["is_order_bump"])
        self.assertTrue(bump["is_order_bump"])
        self.assertEqual((bump["price_id"], bump["product_id"]), ("pr_bump", "bump"))
        self.assertTrue(order["has_order_bumps"])

    def test_postage_inside_the_line_is_shipping_revenue(self):
        order = order_record_from_session(b1_session(), "t1", 100, {}, line_items=B1_LINES)
        self.assertEqual(order["bump_shipping_amount"], 49)
        self.assertEqual(order["line_items"][1]["shipping_amount"], 49)

    def test_cogs_is_the_stamped_total_and_nothing_more(self):
        order = order_record_from_session(b1_session(), "t1", 100, {}, line_items=B1_LINES)
        self.assertEqual(order["costs"], {"cogs": 1000, "unknown_lines": 0, "known": True})

    def test_a_marker_the_session_did_not_name_is_not_a_bump(self):
        order = order_record_from_session(b1_session(order_bump_price_ids=""), "t1", 100, {}, line_items=B1_LINES)
        self.assertFalse(order["line_items"][1]["is_order_bump"])

    def test_a_legacy_optional_items_session_still_parses(self):
        legacy = {"id": "cs_old", "amount_total": 2953, "currency": "usd", "payment_status": "paid",
                  "livemode": False, "metadata": {"order_bump_ids": "price_synced_bump",
                                                  "order_bump_shipping": "price_synced_bump:49",
                                                  "cogs": "700", "bump_cogs": "price_synced_bump:300"}}
        lines = [B1_LINES[0], {"description": "Puppy Dog Bowl", "amount_total": 1002, "quantity": 1,
                               "price": {"id": "price_synced_bump", "metadata": {"price_id": "pr_bump"}}}]
        order = order_record_from_session(legacy, "t1", 100, {}, line_items=lines)
        self.assertTrue(order["line_items"][1]["is_order_bump"])
        self.assertEqual(order["bump_shipping_amount"], 49)
        self.assertEqual(order["costs"]["cogs"], 1000)

    def test_the_fee_estimate_leaves_the_add_on_postage_out(self):
        with_postage = fee_breakdown_from_session(b1_session())
        moved = b1_session(bump_postage="")
        moved["shipping_cost"] = {"amount_total": 749}
        self.assertEqual(with_postage["platform_fee"], fee_breakdown_from_session(moved)["platform_fee"])

    def test_an_unconfirmed_add_on_order_is_not_confirmed(self):
        """B1.7: the payment-confirmation gate is the session's status, add-on or not."""
        order = order_record_from_session(b1_session(), "t1", 100, {}, line_items=B1_LINES)
        self.assertTrue(is_confirmed_checkout("paid"))
        pending = dict(b1_session(), payment_status="unpaid")
        self.assertFalse(is_confirmed_checkout(pending["payment_status"]))
        self.assertEqual(order_record_from_session(pending, "t1", 100, {}, line_items=B1_LINES)["status"], "unpaid")
        self.assertEqual(order["status"], "paid")


# --- one-click purchases afterwards -------------------------------------------------------------------


class TheUpsellBox(unittest.TestCase):
    def baseline(self, in_quote):
        return {"items": [{"product_id": "main", "price_id": "pr_main", "quantity": 1},
                          {"product_id": "bump", "price_id": "pr_bump", "quantity": 1}][: 2 if in_quote else 1],
                "amount": 845, "taken_price_ids": {"price_synced_bump": 1}, "bumps_in_quote": in_quote}

    def test_add_ons_already_in_the_quote_are_not_added_again(self):
        box = box_so_far(self.baseline(True), tenant_id="t1", session_id="cs", offer=offer(),
                         products_repo=Repo(products()))
        self.assertEqual([i["product_id"] for i in box["items"]], ["main", "bump"])

    def test_a_legacy_session_still_adds_the_ticked_bump(self):
        box = box_so_far(self.baseline(False), tenant_id="t1", session_id="cs", offer=offer(),
                         products_repo=Repo(products()))
        self.assertEqual([i["product_id"] for i in box["items"]], ["main", "bump"])


if __name__ == "__main__":
    unittest.main()
