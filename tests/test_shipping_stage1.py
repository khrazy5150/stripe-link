"""Shipping Management, Stage 1 (plans/SHIPPING_MANAGEMENT.md): the things to post are counted once, the
same way everywhere, and a sale that needs a quote is not opened without one.

Two corrections, approved 2026-12-10:

1. PHYSICAL QUANTITY. What ships is the buyer's quantity times the units the selected price includes,
   multiplied once from our own offer and price records -- at the quote, at checkout, in the parcel and at
   the label. Stripe's line quantities, merchandise amounts, the add-on's own shipping charge and the
   ledger's unit count do not move.
2. THE QUOTE IS REQUIRED WHERE IT IS REQUIRED. A carrier-rated or box-priced sale with a parcel and no
   usable quote is refused (409) instead of opening with no shipping charge. Free, flat and
   nothing-measured sales behave exactly as before.

The single-rule tests for the count itself are in `test_shipping_scope.py`.
"""
import json
import time
import unittest
from unittest.mock import patch

from handlers.checkout import (_physical_lines, _quote_parcels, apply_order_bumps, shipping_quote,
                               shipping_quote_required_response)
from handlers.shipping import destination_review_status
from handlers.shipping import handler as shipping_handler
from handlers.stripe_webhook import order_record_from_session
from stripe_link.domain import fulfilment
from stripe_link.domain import shipping_scope as scope
from stripe_link.domain.ledger import sale_lines
from stripe_link.domain.pricing import price_units
from stripe_link.domain.shipping_quotes import (ShippingQuoteRequired, agreed_shipping, destination_changed,
                                                destination_review, quote_requirement)
from stripe_link.runtime import html as runtime_html

from tests.test_label_purchase import CONFIG as LABEL_CONFIG
from tests.test_label_purchase import ORDER as LABEL_ORDER
from tests.test_label_purchase import PARCEL, _buy
from tests.test_order_bumps import (B1_LINES, FLAT_ZONE, LIVE_ZONE, TO, Cipher, Repo, Store, b1_session, build,
                                    offer, products, resolved, shipping_amounts)

PER_ITEM = {"options": [{"label": "Standard", "amount": 299, "kind": "per_item"}]}
FREE_ZONE = {"zones": [{"destinations": [{"country": "US"}], "rule": {"type": "free"}}]}
BOX_ZONE_UNPRICED = {
    "boxes": [{"name": "Medium", "length": 12, "width": 10, "height": 8, "empty_weight": 0.35}],
    "zones": [{"destinations": [{"country": "US"}], "rule": {"type": "flat_rate_box"}}],
}
TIERS = [{"price_id": "pr_main", "quantity": 1}, {"price_id": "pr_three", "quantity": 3}]


def tiered_products(pack=1):
    prods = products()
    prods["main"]["prices"].append({"price_id": "pr_three", "unit_amount": 5000, "currency": "usd"})
    prods["bump"]["prices"][0]["quantity"] = pack
    return prods


def tiered_offer(**kw):
    out = offer(**kw)
    out["items"][0]["selectable_prices"] = [dict(tier) for tier in TIERS]
    return out


def line(quantity=1, includes=None, price_id="pr_main", amount=2000):
    out = resolved()
    out["items"][0].update(quantity=quantity, price_id=price_id, line_amount=amount * quantity,
                           unit_amount=amount)
    out["subtotal"] = amount * quantity
    if includes:
        out["items"][0]["price_quantity"] = includes
    return out


def quote(the_offer, prods, *, price_id="pr_main", quantity="1", bumps=None, config=FLAT_ZONE, store=None,
          postal_code=TO["postal_code"]):
    with patch("handlers.checkout._tenant_shipping_config", return_value=config):
        response = shipping_quote(
            tenant_id="t1", offer_id="o1", product_id="main", price_id=price_id, quantity=quantity,
            country="US", postal_code=postal_code, region=TO["region"], mode="test", bumps=bumps,
            offers_repo=Repo({"o1": the_offer}), products_repo=Repo(prods),
            quotes_repo=store if store is not None else Store(), secret_cipher=Cipher())
    return response["statusCode"], json.loads(response["body"])


def checkout(the_offer, prods, the_resolved, *, raw=None, config=FLAT_ZONE, **kw):
    from handlers.checkout import build_checkout_payload

    if raw:
        the_resolved, _ = apply_order_bumps(the_offer, prods, the_resolved, raw)
    return build_checkout_payload(tenant_id="t1", offer=the_offer, products_by_id=prods,
                                  resolved=the_resolved, success_url="https://x/s",
                                  cancel_url="https://x/c", shipping_config=config, **kw)


class WhatAPriceIncludes(unittest.TestCase):
    """`price_units`: the lookup for a caller that has not resolved the offer (the quote endpoint)."""

    def test_one_unless_something_says_otherwise(self):
        self.assertEqual(price_units(offer(), products()["main"], "pr_main"), 1)
        self.assertEqual(price_units(None, None, ""), 1)
        self.assertEqual(price_units({}, {"product_id": "x"}, "nope"), 1)

    def test_the_offers_tier_decides(self):
        self.assertEqual(price_units(tiered_offer(), tiered_products()["main"], "pr_three"), 3)
        self.assertEqual(price_units(tiered_offer(), tiered_products()["main"], "pr_main"), 1)

    def test_then_the_price_itself(self):
        self.assertEqual(price_units(offer(), tiered_products(2)["bump"], "pr_bump"), 2)

    def test_the_offers_tier_outranks_the_price(self):
        prods = tiered_products()
        prods["main"]["prices"][1]["quantity"] = 5
        self.assertEqual(price_units(tiered_offer(), prods["main"], "pr_three"), 3)

    def test_a_stored_decimal_counts(self):
        from decimal import Decimal

        prods = tiered_products()
        prods["bump"]["prices"][0]["quantity"] = Decimal("2")
        self.assertEqual(price_units(offer(), prods["bump"], "pr_bump"), 2)


class ThingsToPost(unittest.TestCase):
    """`shipping_lines`: the one conversion every shipping consumer shares."""

    def test_the_quantity_becomes_the_things_and_the_marker_is_dropped(self):
        [out] = scope.shipping_lines([{"product_id": "p", "quantity": 2, "price_quantity": 3}])
        self.assertEqual(out, {"product_id": "p", "quantity": 6})

    def test_doing_it_twice_changes_nothing(self):
        once = scope.shipping_lines([{"product_id": "p", "quantity": 2, "unit_quantity": 3}])
        self.assertEqual(scope.shipping_lines(once), once)
        self.assertEqual(once[0]["quantity"], 6)

    def test_the_callers_lines_are_not_touched(self):
        lines = [{"product_id": "p", "quantity": 2, "price_quantity": 3}]
        scope.shipping_lines(lines)
        self.assertEqual(lines, [{"product_id": "p", "quantity": 2, "price_quantity": 3}])

    def test_a_single_unit_line_is_unchanged(self):
        self.assertEqual(scope.shipping_lines([{"product_id": "p", "quantity": 4}]),
                         [{"product_id": "p", "quantity": 4}])

    def test_the_quote_looks_the_units_up_itself(self):
        """A line from a page's query string says nothing about what the price includes -- and must not be
        believed if it did. The server's records answer."""
        lines = [{"product_id": "main", "price_id": "pr_three", "quantity": 2},
                 {"product_id": "bump", "price_id": "pr_bump", "quantity": 3}]
        shipped = _physical_lines(tiered_offer(), tiered_products(2), lines)
        self.assertEqual([(l["product_id"], l["quantity"]) for l in shipped], [("main", 6), ("bump", 6)])


class TheQuoteAndCheckoutCountTheSameThings(unittest.TestCase):
    """The page is told a price by one function and charged by another. Per-item, on every shape asked for:
    single-unit, a multi-unit tier, several of a tier, a multi-unit add-on, and all of them together."""

    CASES = [
        # (label, price, buyer quantity, units the price includes, add-ons, pack size, things)
        ("single unit", "pr_main", 1, 1, None, 1, 1),
        ("three single units", "pr_main", 3, 1, None, 1, 3),
        ("one three-item tier", "pr_three", 1, 3, None, 1, 3),
        ("two three-item tiers", "pr_three", 2, 3, None, 1, 6),
        ("a single add-on", "pr_main", 1, 1, "pr_bump", 1, 2),
        ("a two-pack add-on", "pr_main", 1, 1, "pr_bump", 2, 3),
        ("three two-pack add-ons", "pr_main", 1, 1, "pr_bump:3", 2, 7),
        ("two tiers and three two-packs", "pr_three", 2, 3, "pr_bump:3", 2, 12),
    ]

    def test_per_item_is_charged_per_thing_by_both(self):
        for label, price_id, quantity, includes, bumps, pack, things in self.CASES:
            with self.subTest(label):
                the_offer, prods = tiered_offer(shipping=PER_ITEM), tiered_products(pack)
                _, body = quote(the_offer, prods, price_id=price_id, quantity=str(quantity), bumps=bumps)
                self.assertEqual([o["amount"] for o in body["options"]], [299 * things])
                built = checkout(the_offer, prods, line(quantity, includes if includes > 1 else None, price_id),
                                 raw=bumps)
                self.assertEqual(shipping_amounts(built), [str(299 * things)])

    def test_the_parcel_holds_the_same_things_for_both(self):
        """No box catalogue, so the packer answers one parcel per thing: the count IS the unit count."""
        for label, price_id, quantity, includes, bumps, pack, things in self.CASES:
            with self.subTest(label):
                the_offer, prods = tiered_offer(), tiered_products(pack)
                grown = line(quantity, includes if includes > 1 else None, price_id)
                if bumps:
                    grown, _ = apply_order_bumps(the_offer, prods, grown, bumps)
                at_checkout = _quote_parcels(scope.shipping_lines(grown["items"]), prods, {})
                raw = [{"product_id": i["product_id"], "price_id": i["price_id"], "quantity": i["quantity"]}
                       for i in grown["items"]]
                at_quote = _quote_parcels(_physical_lines(the_offer, prods, raw), prods, {})
                self.assertEqual(len(at_checkout), things)
                self.assertEqual(at_quote, at_checkout)

    def test_a_carrier_quote_for_a_tier_is_the_one_checkout_charges(self):
        """Same lines, same parcels, same fingerprint -- or the buyer's chosen rate is thrown away at Pay."""
        for label, price_id, quantity, includes, bumps, pack, _things in self.CASES:
            with self.subTest(label):
                the_offer, prods, store = tiered_offer(), tiered_products(pack), Store()
                status, body = quote(the_offer, prods, price_id=price_id, quantity=str(quantity),
                                     bumps=bumps, config=LIVE_ZONE, store=store)
                self.assertEqual(status, 200)
                self.assertTrue(body.get("quote_id"), body)
                self.assertFalse(body["quote_required"])
                built = checkout(the_offer, prods, line(quantity, includes if includes > 1 else None, price_id),
                                 raw=bumps, config=LIVE_ZONE, shipping_quote_id=body["quote_id"],
                                 shipping_service=body["options"][0]["service_token"], quotes_repo=store,
                                 ship_to_country="US", secret_cipher=Cipher())
                self.assertEqual(built["metadata[shipping_quote_id]"], body["quote_id"])
                self.assertEqual(shipping_amounts(built), [str(body["options"][0]["amount"])])

    def test_a_bigger_tier_is_a_different_quote(self):
        store = Store()
        _, one = quote(tiered_offer(), tiered_products(), config=LIVE_ZONE, store=store)
        _, three = quote(tiered_offer(), tiered_products(), price_id="pr_three", config=LIVE_ZONE, store=store)
        self.assertNotEqual(one["quote_id"], three["quote_id"])

    def test_a_flat_quote_charges_what_the_page_showed(self):
        """A flat quote names no service, so checkout prices it from the zone again -- the same number."""
        store = Store()
        _, body = quote(offer(), products(), store=store)
        built = checkout(offer(), products(), line(), shipping_quote_id=body["quote_id"], quotes_repo=store,
                         ship_to_country="US")
        self.assertEqual(shipping_amounts(built), [str(body["options"][0]["amount"])])


class WhatDoesNotChange(unittest.TestCase):
    def test_a_flat_rate_is_the_same_for_any_number_of_things(self):
        for the_line in (line(), line(3), line(2, 3, "pr_three", 5000)):
            self.assertEqual(shipping_amounts(checkout(tiered_offer(), tiered_products(), the_line)), ["700"])

    def test_free_shipping_stays_free(self):
        built = checkout(tiered_offer(), tiered_products(), line(2, 3, "pr_three", 5000), config=FREE_ZONE)
        self.assertEqual(shipping_amounts(built), ["0"])

    def test_a_download_is_never_counted(self):
        the_offer = offer(main="ebook", main_price="pr_ebook", bumps=())
        the_resolved = resolved("ebook", 1000)
        the_resolved["items"][0]["price_quantity"] = 3
        built = checkout(the_offer, products(), the_resolved)
        self.assertEqual(shipping_amounts(built), [])
        self.assertNotIn("shipping_address_collection[allowed_countries][0]", built)

    def test_stripe_is_sold_the_buyers_quantities_at_the_prices_own_amounts(self):
        built = checkout(tiered_offer(shipping=PER_ITEM), tiered_products(2), line(2, 3, "pr_three", 5000),
                         raw="pr_bump:3")
        self.assertEqual(built["line_items[0][quantity]"], "2")
        self.assertEqual(built["line_items[1][quantity]"], "3")
        self.assertEqual(built["line_items[1][price_data][unit_amount]"], "953")

    def test_the_add_ons_own_shipping_charge_counts_what_was_taken(self):
        """Three 2-packs at 49 each is 147, not 294: the merchant set the charge on the price."""
        built = checkout(tiered_offer(), tiered_products(2), line(), raw="pr_bump:3")
        self.assertEqual(built["metadata[bump_postage_total]"], str(49 * 3))
        self.assertEqual(built["metadata[bump_postage]"], "pr_bump:49")

    def test_the_fee_base_is_unmoved_by_what_a_price_includes(self):
        plain = checkout(tiered_offer(), tiered_products(1), line(), raw="pr_bump")
        packed = checkout(tiered_offer(), tiered_products(2), line(), raw="pr_bump")
        for key in ("payment_intent_data[application_fee_amount]", "metadata[bump_postage_total]",
                    "metadata[bump_postage]", "metadata[cogs]"):
            self.assertEqual(plain.get(key), packed.get(key), key)

    def test_nothing_is_stamped_for_single_unit_prices(self):
        self.assertNotIn("metadata[physical_units]", checkout(offer(), products(), line(3), raw="pr_bump"))


class FromThePaidOrderToTheLabel(unittest.TestCase):
    """Stripe's lines know a quantity and nothing about a 2-pack. Checkout says, the webhook records it,
    the label packs it -- and the ledger's unit count is not touched."""

    def session(self, **meta):
        return b1_session(**meta)

    def test_checkout_stamps_what_each_multi_unit_price_holds(self):
        built = checkout(tiered_offer(), tiered_products(2), line(2, 3, "pr_three", 5000), raw="pr_bump:3")
        self.assertEqual(built["metadata[physical_units]"], "pr_bump:2,pr_three:3")

    def test_the_order_line_records_it_under_its_own_name(self):
        order = order_record_from_session(self.session(physical_units="pr_bump:2"), "t1", 100, {},
                                          line_items=B1_LINES)
        main, bump = order["line_items"]
        self.assertNotIn("shipping_unit_quantity", main)
        self.assertEqual(bump["shipping_unit_quantity"], 2)
        self.assertNotIn("unit_quantity", bump)

    def test_an_order_without_the_stamp_is_what_it_always_was(self):
        order = order_record_from_session(self.session(), "t1", 100, {}, line_items=B1_LINES)
        for item in order["line_items"]:
            self.assertNotIn("shipping_unit_quantity", item)

    def test_a_malformed_stamp_is_ignored(self):
        order = order_record_from_session(self.session(physical_units="pr_bump:x,,:3"), "t1", 100, {},
                                          line_items=B1_LINES)
        self.assertNotIn("shipping_unit_quantity", order["line_items"][1])

    def test_the_label_packs_what_the_buyer_was_quoted_for(self):
        lines = [dict(B1_LINES[0]), dict(B1_LINES[1], quantity=3)]
        order = order_record_from_session(self.session(physical_units="pr_bump:2"), "t1", 100, {},
                                          line_items=lines)
        index = dict(products(), price_main=products()["main"])
        packed = fulfilment.resolve_order_lines(order, index)
        self.assertEqual({l["product_id"]: l["quantity"] for l in packed}, {"main": 1, "bump": 6})

    def test_a_line_carrying_two_names_for_it_is_not_squared(self):
        order = {"line_items": [{"product_id": "main", "quantity": 2, "unit_quantity": 3,
                                 "shipping_unit_quantity": 3}]}
        [packed] = fulfilment.resolve_order_lines(order, products())
        self.assertEqual(packed["quantity"], 6)

    def test_the_ledgers_unit_count_does_not_move(self):
        plain = order_record_from_session(self.session(), "t1", 100, {}, line_items=B1_LINES)
        stamped = order_record_from_session(self.session(physical_units="pr_bump:2"), "t1", 100, {},
                                            line_items=B1_LINES)
        self.assertEqual(self.units(plain), self.units(stamped))

    @staticmethod
    def units(order):
        return [(l.get("price_id"), l.get("units")) for l in sale_lines(order) or []]


class WhenAQuoteIsRequired(unittest.TestCase):
    def test_the_one_predicate(self):
        for needs in ("carrier", "box_price", "services"):
            self.assertEqual(quote_requirement(needs=needs, has_parcel=True), needs)
            self.assertEqual(quote_requirement(needs=needs, has_parcel=False), "", "unmeasured ships free")
        for needs in ("", "zone", None, "anything"):
            self.assertEqual(quote_requirement(needs=needs, has_parcel=True), "")

    def test_a_carrier_rated_sale_without_a_quote_is_refused(self):
        with self.assertRaises(ShippingQuoteRequired) as caught:
            checkout(offer(), products(), line(), config=LIVE_ZONE, ship_to_country="US")
        self.assertEqual(caught.exception.reason, "carrier")

    def test_so_is_one_whose_add_on_was_not_in_the_quote_and_cannot_be_re_rated(self):
        store = Store()
        _, body = quote(offer(), products(), config=LIVE_ZONE, store=store)
        broken = dict(LIVE_ZONE, provider={"name": "mock", "api_key_ref": ""})
        with self.assertRaises(ShippingQuoteRequired):
            checkout(offer(), products(), line(), raw="pr_bump", config=broken,
                     shipping_quote_id=body["quote_id"], shipping_service="ups_ground", quotes_repo=store,
                     ship_to_country="US", secret_cipher=None)

    def test_a_box_priced_sale_with_no_price_for_the_box_is_refused(self):
        with self.assertRaises(ShippingQuoteRequired) as caught:
            checkout(offer(), products(), line(), config=BOX_ZONE_UNPRICED, ship_to_country="US")
        self.assertEqual(caught.exception.reason, "box_price")

    def test_goods_nobody_measured_are_refused_where_the_price_comes_from_the_parcel(self):
        """Was "still ship free" (P0a) until Stage 5. Missing measurements are incomplete configuration,
        not free shipping (plans/SHIPPING_MANAGEMENT.md §9.12)."""
        from stripe_link.domain.shipping_quotes import ShippingMeasurementsRequired

        prods = products()
        for doc in (prods["main"], prods["bump"]):
            doc["fulfillment"] = {"requires_shipping": True}
        with self.assertRaises(ShippingMeasurementsRequired) as refused:
            checkout(offer(), prods, line(), config=LIVE_ZONE, ship_to_country="US")
        self.assertEqual(refused.exception.code, "shipping_measurements_required")
        # ...and never where it does not: a flat or free rate needed no size before and needs none now.
        for config in (FLAT_ZONE, FREE_ZONE):
            checkout(offer(), prods, line(), config=config)

    def test_flat_free_and_downloads_never_need_one(self):
        for config in (FLAT_ZONE, FREE_ZONE, {}):
            checkout(offer(), products(), line(), config=config)
        checkout(offer(main="ebook", main_price="pr_ebook", bumps=()), products(), resolved("ebook", 1000),
                 config=LIVE_ZONE)

    def test_the_buyer_is_told_what_to_do_and_nothing_else(self):
        exc = ShippingQuoteRequired("carrier", quote_reason="expired")
        page = shipping_quote_required_response(exc, "GET")
        self.assertEqual(page["statusCode"], 409)
        self.assertIn("text/html", page["headers"]["Content-Type"])
        self.assertIn("postal code", page["body"])
        api = shipping_quote_required_response(exc, "POST")
        self.assertEqual(api["statusCode"], 409)
        self.assertIn("shipping_quote_required", api["body"])
        for text in (page["body"].lower(), api["body"].lower()):
            for word in ("upsell", "downsell", "order bump", "funnel", "postage"):
                self.assertNotIn(word, text)

    def test_the_cart_checkout_answers_the_same_way(self):
        from handlers import cart_checkout

        self.assertIs(cart_checkout.ShippingQuoteRequired, ShippingQuoteRequired)
        self.assertIs(cart_checkout.shipping_quote_required_response, shipping_quote_required_response)


class ThePageIsToldBeforeTheBuyerIs(unittest.TestCase):
    def test_no_postal_code_yet_on_a_carrier_zone(self):
        _, body = quote(offer(), products(), config=LIVE_ZONE, postal_code="")
        self.assertTrue(body["quote_required"])
        self.assertEqual(body["options"], [])

    def test_a_quote_in_hand_releases_it(self):
        _, body = quote(offer(), products(), config=LIVE_ZONE)
        self.assertFalse(body["quote_required"])

    def test_a_flat_or_free_zone_never_holds_the_button(self):
        for config in (FLAT_ZONE, FREE_ZONE):
            for postal_code in ("", TO["postal_code"]):
                _, body = quote(offer(), products(), config=config, postal_code=postal_code)
                self.assertFalse(body.get("quote_required"), (config, postal_code))

    def test_an_unpriced_box_holds_it(self):
        _, body = quote(offer(), products(), config=BOX_ZONE_UNPRICED)
        self.assertTrue(body["quote_required"])

    def test_unmeasured_goods_hold_buy_too(self):
        """They used to pass (and ship free). Since Stage 5 the page is told, with or without a postcode."""
        prods = products()
        for doc in (prods["main"], prods["bump"]):
            doc["fulfillment"] = {"requires_shipping": True}
        for postal_code in ("", TO["postal_code"]):
            _, body = quote(offer(), prods, config=LIVE_ZONE, postal_code=postal_code)
            self.assertTrue(body.get("quote_required"), postal_code)
            self.assertEqual((body["needs"], body["options"]), ("measurements", []), postal_code)

    def test_the_page_script_holds_buy_and_says_why(self):
        import inspect

        source = inspect.getsource(runtime_html)
        self.assertIn("window.__jbShipRequired = !!data.quote_required;", source)
        self.assertGreaterEqual(source.count("if (window.__jbShipRequired)"), 2, "both Buy paths")
        self.assertIn("document.addEventListener('sl:ship-required'", source)


# --- a different postcode at Stripe ------------------------------------------------------------------


def paid_order(*, rated_by="carrier", quoted="80202", actual="10001", amount=642):
    meta = {"shipping_quote_id": "shq_1", "shipping_service": "usps_ground_advantage",
            "shipping_postal_code": quoted, "shipping_quoted_amount": str(amount)}
    if rated_by:
        meta["shipping_rated_by"] = rated_by
    return dict(LABEL_ORDER, shipping_address=dict(LABEL_ORDER["shipping_address"], postal_code=actual),
                **agreed_shipping(meta, {"postal_code": actual, "country": "US"}))


class ADifferentPostcodeAtStripe(unittest.TestCase):
    def test_only_a_carrier_quote_can_have_moved(self):
        self.assertTrue(destination_changed(paid_order()))
        self.assertEqual(destination_changed(paid_order(rated_by="")), {}, "flat, box, or an older order")
        self.assertEqual(destination_changed(paid_order(actual="80202")), {})
        self.assertEqual(destination_changed({}), {})
        self.assertEqual(destination_changed(None), {})

    def test_within_tolerance_is_recorded_and_not_held(self):
        review = destination_review(paid_order()["shipping_quote"], rerated_amount=642, now=5)
        self.assertFalse(review["review_required"])
        self.assertEqual(review["requote"]["difference"], 0)
        self.assertEqual(review["requote"]["rated_at"], 5)

    def test_cheaper_is_not_held(self):
        self.assertFalse(destination_review(paid_order()["shipping_quote"], rerated_amount=100)["review_required"])

    def test_dearer_than_the_tolerance_is_held(self):
        review = destination_review(paid_order()["shipping_quote"], rerated_amount=5000)
        self.assertTrue(review["review_required"])
        self.assertEqual(review["requote"]["difference"], 5000 - 642)

    def test_not_knowing_is_held(self):
        review = destination_review(paid_order()["shipping_quote"], error="carrier_error")
        self.assertTrue(review["review_required"])
        self.assertEqual(review["requote"]["failed"], "carrier_error")

    def test_nothing_changed_is_nothing_recorded(self):
        self.assertEqual(destination_review(paid_order(actual="80202")["shipping_quote"], rerated_amount=9999), {})

    def test_the_label_screen_is_given_the_number(self):
        rates = [{"service_token": "usps_ground_advantage", "amount": 5000}]
        status = destination_review_status(paid_order(), rates, parcel_count=1, now=7)
        self.assertTrue(status["shipping_review"]["review_required"])
        self.assertEqual(status["shipping_review"]["requote"]["amount"], 5000)
        self.assertEqual(destination_review_status(paid_order(actual="80202"), rates, parcel_count=1), {})

    def test_a_service_the_carrier_no_longer_offers_or_several_parcels_is_held(self):
        for rates, count, why in (([], 1, "service_unavailable"),
                                  ([{"service_token": "usps_ground_advantage", "amount": 1}], 2,
                                   "several_parcels")):
            status = destination_review_status(paid_order(), rates, parcel_count=count)
            self.assertTrue(status["shipping_review"]["review_required"])
            self.assertEqual(status["shipping_review"]["requote"]["failed"], why)

    def test_the_orders_screen_is_told(self):
        state = fulfilment.order_fulfilment_state(paid_order())
        self.assertEqual(state["destination_changed"]["quoted_postal_code"], "80202")
        self.assertNotIn("destination_changed", fulfilment.order_fulfilment_state(paid_order(actual="80202")))


class TheLabelWaitsForTheTenant(unittest.TestCase):
    BODY = {"order_id": "order_1", "rate_id": "mock_rate_usps", "parcel": PARCEL, "amount": 750,
            "currency": "usd"}

    def test_it_is_not_bought_until_they_have_seen_the_difference(self):
        result, shipments, sent = _buy(self.BODY, orders=[paid_order()])
        self.assertEqual(result["statusCode"], 409)
        self.assertIn("shipping_review_required", result["body"])
        self.assertEqual([r for r in shipments.rows if r.get("status") == "purchased"], [])
        self.assertEqual(sent, [])

    def test_agreeing_buys_it_and_records_who_agreed_to_what(self):
        result, shipments, _ = _buy(dict(self.BODY, accept_shipping_review=True), orders=[paid_order()])
        self.assertEqual(result["statusCode"], 201)
        [row] = [r for r in shipments.rows if r.get("status") == "purchased"]
        self.assertEqual(row["shipping_review_accepted"]["quoted_postal_code"], "80202")
        self.assertEqual(row["shipping_review_accepted"]["actual_postal_code"], "10001")

    def test_every_other_order_buys_as_it_always_did(self):
        for order in (LABEL_ORDER, paid_order(actual="80202"), paid_order(rated_by="")):
            result, _, _ = _buy(self.BODY, orders=[order])
            self.assertEqual(result["statusCode"], 201, order.get("shipping_quote"))

    def test_marking_shipped_is_not_held(self):
        """Only the label spends money on the difference; the tenant may still ship it another way."""
        state = fulfilment.order_fulfilment_state(paid_order())
        self.assertNotIn("destination_changed", (state.get("blocked") or {}))
        self.assertEqual(LABEL_CONFIG["provider"]["name"], "mock")


class StripeIsToldWhatWasQuoted(unittest.TestCase):
    def carrier_checkout(self):
        store = Store()
        _, body = quote(offer(), products(), config=LIVE_ZONE, store=store)
        return checkout(offer(), products(), line(), config=LIVE_ZONE, shipping_quote_id=body["quote_id"],
                        shipping_service=body["options"][0]["service_token"], quotes_repo=store,
                        ship_to_country="US", secret_cipher=Cipher())

    def test_a_carrier_quote_says_so_beside_the_address(self):
        built = self.carrier_checkout()
        self.assertEqual(built["metadata[shipping_rated_by]"], "carrier")
        self.assertIn(TO["postal_code"], built["custom_text[shipping_address][message]"])

    def test_a_flat_quote_does_not(self):
        store = Store()
        _, body = quote(offer(), products(), store=store)
        built = checkout(offer(), products(), line(), shipping_quote_id=body["quote_id"], quotes_repo=store,
                         ship_to_country="US")
        self.assertEqual(shipping_amounts(built), ["700"])
        self.assertNotIn("metadata[shipping_rated_by]", built)
        self.assertNotIn("custom_text[shipping_address][message]", built)


class AFollowOnPurchaseCountsThingsToo(unittest.TestCase):
    """The one-click purchase after checkout goes through the same conversion, so a multi-unit price is as
    many things there as it was at checkout."""

    def quote(self, items, baseline=None, config=None):
        from handlers.upsell import quote_upsell_shipping

        class Config:
            @staticmethod
            def get(_tenant_id):
                return config

        with patch("stripe_link.repositories.documents.shipping_config_repository", return_value=Config()):
            return quote_upsell_shipping("t1", items, products(), destination={"country": "US"}, mode="test",
                                         baseline=baseline, products_repo=Repo(products()))

    PER_ITEM_ZONE = dict(FLAT_ZONE)

    def test_a_flat_zone_is_unchanged(self):
        out = self.quote([{"product_id": "bump", "price_id": "pr_bump", "quantity": 1, "price_quantity": 2}],
                         config=FLAT_ZONE)
        self.assertEqual((out["amount"], out["reason"]), (700, "standalone"))

    def test_the_parcel_rated_holds_every_thing(self):
        seen = []

        def parcels(lines, pmap, config):
            seen.append([(l["product_id"], l["quantity"]) for l in lines])
            return []

        with patch("handlers.checkout._quote_parcels", side_effect=parcels):
            self.quote([{"product_id": "bump", "price_id": "pr_bump", "quantity": 3, "price_quantity": 2}],
                       baseline={"items": [{"product_id": "main", "quantity": 6}], "amount": 845},
                       config=LIVE_ZONE)
        self.assertEqual(seen[0], [("main", 6), ("bump", 6)])


if __name__ == "__main__":
    unittest.main()
