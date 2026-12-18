"""Shipping Management, Stage 5 (plans/SHIPPING_MANAGEMENT.md §9.12, §9.14): the merchant's choice, and
measurements that are required where the price comes from the parcel.

1. THE CHOICE. `external` is a merchant's explicit selection; a product that says nothing is platform-managed.
2. MEASUREMENTS. A product Junior Bay packs needs them when the destination is priced by carrier or by box.
   Missing ones refuse the sale -- at the quote, at checkout, in a cart and on a follow-on purchase -- and
   never price it at zero. Free, flat and per-item rates never needed a size and still do not.
3. THE MERCHANT HEARS FIRST. The product editor, the page builder and the Shipping screen say what is
   incomplete and what it stops. Saving an incomplete product is always allowed.
4. THE EDITOR. Choosing "managed externally" hides the measurement fields and deletes nothing.
"""
import json
import re
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import handlers.page_render as page_render
from handlers.products import handler as products_handler
from stripe_link.domain import shipping as shipping_domain
from stripe_link.domain import shipping_scope as scope
from stripe_link.domain.shipping_charges import checkout_shipping, resolve_options
from stripe_link.domain.shipping_quotes import (ExternalShippingFallbackRequired, ShippingMeasurementsRequired,
                                                ShippingQuoteRequired, quote_requirement, refusal)

from tests.fakes import FakeDocumentRepository
from tests.test_order_bumps import FLAT_ZONE, LIVE_ZONE, Cipher, Store, offer, products, resolved
from tests.test_product_handler import load_fixture
from tests.test_shipping_stage1 import FREE_ZONE, checkout, quote
from tests.test_shipping_stage3 import PER_ITEM_FALLBACK, box, external_products, lines, live, zone

ROOT = Path(__file__).resolve().parent.parent
FIELD = (ROOT / "dashboard/src/components/products/ProductVariantsField.vue").read_text(encoding="utf-8")
SCREEN = (ROOT / "dashboard/src/components/products/ProductWizard.vue").read_text(encoding="utf-8")
STORE = (ROOT / "dashboard/src/stores/products.js").read_text(encoding="utf-8")

SIZE = {"length_in": 4, "width_in": 3, "height_in": 2}
PER_ITEM_ZONE = {"zones": [zone({"type": "per_item", "amount": 299})]}


def physical(name="Mug", **fulfillment):
    return {"product_id": name.lower(), "name": name, "product_type": "physical",
            "fulfillment": {"requires_shipping": True, **fulfillment}}


def unmeasured(prods, *keys):
    for key in keys:
        prods[key]["fulfillment"] = {"requires_shipping": True}
    return prods


class WhatMeasuredMeans(unittest.TestCase):
    def test_a_size_and_a_weight_of_its_own(self):
        self.assertTrue(scope.is_measured(physical(item_dimensions={**SIZE, "weight_lb": 1})))
        self.assertTrue(scope.is_measured(physical(item_dimensions=SIZE, weight_lb=1)))

    def test_or_a_declared_box_it_always_ships_alone_in(self):
        self.assertTrue(scope.is_measured(physical(ships_alone=True, dimensions=SIZE, weight_lb=2)))
        self.assertFalse(scope.is_measured(physical(ships_alone=False, dimensions=SIZE, weight_lb=2)),
                         "a box nobody opted into is not a measurement")

    def test_anything_less_is_not(self):
        for fulfillment in ({}, {"item_dimensions": SIZE}, {"weight_lb": 1},
                            {"item_dimensions": {**SIZE, "height_in": 0, "weight_lb": 1}},
                            {"item_dimensions": {"length_in": 4, "width_in": 3, "weight_lb": 1}},
                            {"ships_alone": True, "dimensions": SIZE}):
            self.assertFalse(scope.is_measured(physical(**fulfillment)), fulfillment)

    def test_numbers_read_back_from_the_table_count(self):
        stored = {key: Decimal(str(value)) for key, value in {**SIZE, "weight_lb": 0.4}.items()}
        self.assertTrue(scope.is_measured(physical(item_dimensions=stored)))

    def test_the_product_notice_and_the_checkout_rule_share_it(self):
        for product in (physical(), physical(item_dimensions={**SIZE, "weight_lb": 1}),
                        physical(ships_alone=True, dimensions=SIZE, weight_lb=2)):
            self.assertEqual(shipping_domain.product_is_measured(product), scope.is_measured(product))

    def test_only_what_junior_bay_packs_is_ever_counted(self):
        catalogue = {"mug": physical(), "gadget": physical("Gadget", shipping_management="external"),
                     "ebook": {"product_id": "ebook", "product_type": "digital", "fulfillment": {}},
                     "flask": physical("Flask", item_dimensions={**SIZE, "weight_lb": 1})}
        sale = [{"product_id": key, "quantity": 2} for key in ("mug", "gadget", "ebook", "flask", "gone")]
        self.assertEqual(scope.unmeasured_platform(sale, catalogue),
                         [{"product_id": "mug", "name": "Mug", "units": 2}])
        self.assertEqual(scope.unmeasured_units(sale, catalogue), 2)

    def test_units_are_things_not_lines(self):
        sale = [{"product_id": "mug", "quantity": 2, "price_quantity": 3}]
        self.assertEqual(scope.unmeasured_units(sale, {"mug": physical()}), 6)

    def test_an_order_line_keeps_the_answer_it_was_sold_with(self):
        sold_external = [{"product_id": "mug", "quantity": 1, "shipping_management": "external"}]
        self.assertEqual(scope.unmeasured_units(sold_external, {"mug": physical()}), 0)


class TheResolverRefusesOnlyWhereTheParcelIsThePrice(unittest.TestCase):
    def needs(self, config, the_offer=None, **kw):
        kw.setdefault("has_parcel", False)
        return resolve_options(the_offer or {"shipping": {"eligible": True}}, config, country="US",
                               unmeasured_units=1, **kw)["needs"]

    def test_carrier_rated_and_box_priced(self):
        self.assertEqual(self.needs(LIVE_ZONE), "measurements")
        self.assertEqual(self.needs(box()), "measurements")
        self.assertEqual(self.needs(box(), box_amount=825), "measurements", "even with a box price in hand")
        rated = [{"service_token": "usps_ground", "amount": 650, "label": "Ground"}]
        self.assertEqual(self.needs(LIVE_ZONE, live_options=rated, has_parcel=True), "measurements",
                         "even when the measured items were rated: the parcel is missing one of its items")

    def test_free_flat_and_per_item_never_look(self):
        for config in (FREE_ZONE, FLAT_ZONE, PER_ITEM_ZONE):
            out = resolve_options({"shipping": {"eligible": True}}, config, country="US", unmeasured_units=3)
            self.assertEqual((out["needs"], bool(out["options"])), ("", True), config)

    def test_the_EFFECTIVE_method_decides_not_the_zone_s(self):
        free = {"shipping": {"eligible": True, "override": {"type": "free"}}}
        flat = {"shipping": {"eligible": True, "override": {"type": "flat", "amount": 500}}}
        calculated = {"shipping": {"eligible": True, "override": {"type": "calculated"}}}
        self.assertEqual(self.needs(LIVE_ZONE, free), "")
        self.assertEqual(self.needs(LIVE_ZONE, flat), "")
        self.assertEqual(self.needs(FLAT_ZONE, calculated), "measurements")

    def test_it_outranks_a_missing_fallback_and_a_missing_carrier(self):
        self.assertEqual(self.needs(live(), external_units=2), "measurements")

    def test_nothing_unmeasured_changes_nothing(self):
        out = resolve_options({"shipping": {"eligible": True}}, LIVE_ZONE, country="US")
        self.assertEqual(out["needs"], "carrier")

    def test_the_predicate_and_the_exception(self):
        self.assertEqual(quote_requirement(needs="measurements", has_parcel=False), "measurements")
        self.assertEqual(quote_requirement(needs="measurements", has_parcel=True), "measurements")
        exc = refusal("measurements")
        self.assertIsInstance(exc, ShippingMeasurementsRequired)
        self.assertIsInstance(exc, ShippingQuoteRequired, "every existing handler already catches it")
        self.assertEqual(exc.code, "shipping_measurements_required")
        self.assertEqual(exc.buyer_message, ExternalShippingFallbackRequired.buyer_message)
        for word in ("measure", "dimension", "weight", "postal"):
            self.assertNotIn(word, exc.buyer_message.lower(), "the buyer cannot fix it and is not asked to")


class AtTheQuoteAndAtCheckout(unittest.TestCase):
    def test_no_destination_named_refuses_too(self):
        """Without a country every zone is checked, and one that needs a size refuses the session."""
        prods = unmeasured(products(), "main")
        out = checkout_shipping(offer(bumps=()), LIVE_ZONE, items=lines(("main", 1)), products_by_id=prods)
        self.assertEqual((out["needs"], out["options"]), ("measurements", []))
        with self.assertRaises(ShippingMeasurementsRequired):
            checkout(offer(bumps=()), prods, resolved(), config=LIVE_ZONE)

    def test_a_box_priced_zone(self):
        prods = unmeasured(products(), "main")
        _, body = quote(offer(bumps=()), prods, config=box(), store=Store())
        self.assertEqual((body["needs"], body["quote_required"]), ("measurements", True))
        with self.assertRaises(ShippingMeasurementsRequired):
            checkout(offer(bumps=()), prods, resolved(), config=box(), ship_to_country="US")

    def test_free_flat_and_per_item_sell_exactly_as_before(self):
        prods = unmeasured(products(), "main", "bump")
        for config in (FREE_ZONE, FLAT_ZONE, PER_ITEM_ZONE):
            _, body = quote(offer(bumps=()), prods, config=config, store=Store())
            self.assertEqual(body["needs"], "", config)
            self.assertFalse(body.get("quote_required"), config)
            checkout(offer(bumps=()), prods, resolved(), config=config, ship_to_country="US")

    def test_an_offer_that_ships_free_sells_on_a_carrier_zone(self):
        prods = unmeasured(products(), "main")
        free = offer(bumps=())
        free["shipping"] = {**(free.get("shipping") or {}), "eligible": True, "override": {"type": "free"}}
        _, body = quote(free, prods, config=LIVE_ZONE, store=Store())
        self.assertEqual(body["needs"], "")
        checkout(free, prods, resolved(), config=LIVE_ZONE, ship_to_country="US")

    def test_an_external_product_is_never_asked_for_a_size(self):
        prods = external_products(("main",))
        self.assertNotIn("item_dimensions", prods["main"]["fulfillment"])
        _, body = quote(offer(bumps=()), prods, config=live(PER_ITEM_FALLBACK), store=Store(), postal_code="")
        self.assertEqual((body["needs"], [o["amount"] for o in body["options"]]), ("", [299]))
        checkout(offer(bumps=()), prods, resolved(), config=live(PER_ITEM_FALLBACK), ship_to_country="US")

    def test_a_subscription_keeps_its_answer_because_its_checkout_charges_no_shipping_option(self):
        """Found on DEV: holding Buy on a subscription page would stop a sale checkout itself accepts.
        A subscription collects an address and charges no zone shipping, so no method prices its parcel."""
        prods = unmeasured(products(), "main")
        for price in prods["main"]["prices"]:
            if price["price_id"] == "pr_main":
                price.update(pricing_model="recurring", recurring={"interval": "month", "interval_count": 1})
        _, body = quote(offer(bumps=()), prods, config=LIVE_ZONE, store=Store())
        self.assertNotEqual(body["needs"], "measurements")
        self.assertFalse(body.get("quote_required"))

    def test_a_measured_sale_is_untouched(self):
        _, body = quote(offer(bumps=()), products(), config=LIVE_ZONE, store=Store())
        self.assertEqual(body["needs"], "")
        self.assertGreater(body["options"][0]["amount"], 0)
        self.assertNotIn("unmeasured", body)

    def test_no_carrier_is_called_for_a_parcel_missing_an_item(self):
        prods = unmeasured(products(), "bump")
        with patch("handlers.shipping.live_rates_for") as rated:
            _, body = quote(offer(), prods, bumps="pr_bump", config=LIVE_ZONE, store=Store())
        self.assertEqual(body["needs"], "measurements")
        rated.assert_not_called()

    def test_the_cart_checkout_refuses_through_the_same_door(self):
        from handlers import cart_checkout
        from handlers.checkout import shipping_quote_required_response

        self.assertTrue(issubclass(ShippingMeasurementsRequired, cart_checkout.ShippingQuoteRequired))
        page = shipping_quote_required_response(refusal("measurements"), "GET")
        api = json.loads(shipping_quote_required_response(refusal("measurements"), "POST")["body"])
        self.assertEqual((page["statusCode"], api["error"]), (409, "shipping_measurements_required"))
        self.assertIn("contact the seller", page["body"])

    def test_the_published_page_has_words_for_it(self):
        from stripe_link.runtime import html

        source = Path(html.__file__).read_text(encoding="utf-8")
        self.assertIn("measurements: 'Shipping is not available for this order yet.'", source)


class SavingIsNeverRefused(unittest.TestCase):
    def post(self, product):
        repository = FakeDocumentRepository("product_id")
        response = products_handler({"httpMethod": "POST", "body": json.dumps(product)}, None,
                                    repository=repository)
        return response, repository.get(product["tenant_id"], product["product_id"])

    def blank(self, **over):
        product = load_fixture("product-creatine-gummies.json")
        product["fulfillment"] = {**{key: None for key in product["fulfillment"]}, "requires_shipping": True,
                                  "compressible": False, "ships_alone": False, **over}
        return product

    def test_an_unmeasured_platform_product_saves(self):
        response, stored = self.post(self.blank())
        self.assertEqual(response["statusCode"], 201)
        self.assertFalse(scope.is_measured(stored))

    def test_a_product_that_says_nothing_is_platform_managed(self):
        _, stored = self.post(self.blank())
        self.assertNotIn("shipping_management", stored["fulfillment"])
        self.assertTrue(scope.is_platform(stored))

    def test_external_is_stored_as_chosen_and_keeps_its_measurements(self):
        """Switching to external hides the fields; what was measured stays on the record."""
        response, stored = self.post(self.blank(shipping_management="external", weight_lb=1.5,
                                                item_dimensions={**SIZE, "weight_lb": 1}))
        self.assertEqual(response["statusCode"], 201)
        self.assertTrue(scope.is_external(stored))
        self.assertEqual(stored["fulfillment"]["item_dimensions"]["length_in"], 4)
        back = dict(stored, fulfillment=dict(stored["fulfillment"], shipping_management="platform"))
        _, again = self.post(back)
        self.assertTrue(scope.is_platform(again) and scope.is_measured(again))

    def test_only_the_two_values_exist(self):
        response, _ = self.post(self.blank(shipping_management="dropship"))
        self.assertEqual(response["statusCode"], 400)


class TheMerchantHearsFirst(unittest.TestCase):
    MUG = physical()
    GADGET = physical("Gadget", shipping_management="external")
    FLASK = physical("Flask", item_dimensions={**SIZE, "weight_lb": 1})

    def test_an_unmeasured_product_on_a_parcel_priced_zone(self):
        [warning] = shipping_domain.shipping_configuration_warnings([self.MUG, self.FLASK], LIVE_ZONE)
        self.assertIn("Mug", warning)
        self.assertIn("live carrier rates", warning)
        self.assertIn("cannot order it until its measurements are added", warning)
        self.assertIn("box-priced", shipping_domain.shipping_configuration_warnings([self.MUG], box())[0])

    def test_an_external_product_with_no_fallback(self):
        [warning] = shipping_domain.shipping_configuration_warnings([self.GADGET], live())
        self.assertIn("externally managed products", warning)
        self.assertEqual(shipping_domain.shipping_configuration_warnings([self.GADGET],
                                                                         live(PER_ITEM_FALLBACK)), [])

    def test_nothing_is_said_when_nothing_is_wrong(self):
        """A notice needs an action the tenant must take."""
        for config in (FREE_ZONE, FLAT_ZONE, PER_ITEM_ZONE, {}, None):
            self.assertEqual(shipping_domain.shipping_configuration_warnings(
                [self.MUG, self.GADGET, self.FLASK], config), [], config)
        self.assertEqual(shipping_domain.shipping_configuration_warnings([self.FLASK], LIVE_ZONE), [])
        self.assertEqual(shipping_domain.shipping_configuration_warnings([], live()), [])

    def test_the_editor_is_told_which_zones_lack_a_fallback_before_any_external_product_exists(self):
        self.assertEqual(shipping_domain.external_fallback_gaps([self.MUG], live()), [])
        self.assertEqual(shipping_domain.external_fallback_missing(live()), ["US"])
        self.assertEqual(shipping_domain.external_fallback_missing(live(PER_ITEM_FALLBACK)), [])
        self.assertEqual(shipping_domain.external_fallback_missing(live({"kind": "free"})), [],
                         "explicitly free is an answer")
        self.assertEqual(shipping_domain.external_fallback_missing(FLAT_ZONE), [])

    def test_the_product_notice_no_longer_promises_free_shipping(self):
        for config in (LIVE_ZONE, box()):
            notice = shipping_domain.dimensions_consequence(config)
            self.assertEqual(notice["severity"], "warning")
            self.assertIn("will not be able to order it", notice["message"])
            self.assertNotIn("ship free", notice["message"])
        self.assertEqual(shipping_domain.dimensions_consequence(FLAT_ZONE)["severity"], "info")

    def test_the_page_builder_lists_it_with_the_page_s_other_warnings(self):
        class Config:
            @staticmethod
            def get(_tenant_id):
                return LIVE_ZONE

        with patch.dict("os.environ", {"SHIPPING_CONFIG_TABLE": "jb-test-shipping"}), \
                patch.object(page_render, "shipping_config_repository", return_value=Config()):
            found = page_render._shipping_warnings("t1", {"mug": self.MUG, "flask": self.FLASK})
        self.assertEqual(len(found), 1)
        self.assertIn("Mug", found[0])

    def test_a_config_that_will_not_read_costs_the_warning_never_the_preview(self):
        with patch.dict("os.environ", {"SHIPPING_CONFIG_TABLE": "jb-test-shipping"}), \
                patch.object(page_render, "shipping_config_repository", side_effect=RuntimeError("down")):
            self.assertEqual(page_render._shipping_warnings("t1", {"mug": self.MUG}), [])
        self.assertEqual(page_render._shipping_warnings("", {"mug": self.MUG}), [])

    def test_the_shipping_screen_hands_the_editor_what_it_needs(self):
        import inspect

        import handlers.shipping as shipping_handler_module

        source = inspect.getsource(shipping_handler_module)
        self.assertIn('"external_fallback_missing": external_fallback_missing(config)', source)


class TheProductEditor(unittest.TestCase):
    """Read from the source: the control exists, defaults to platform, and hides without deleting."""

    def test_one_choice_with_two_answers(self):
        self.assertIn("<legend>Shipping Management</legend>", FIELD)
        self.assertIn("Choose how this physical product will be shipped.", FIELD)
        # The choice is EMITTED and the form's owner writes it: the component does not mutate its prop.
        self.assertEqual(len(re.findall(r'<input type="radio" :name="managementName"', FIELD)), 2)
        for value in ("platform", "external"):
            self.assertIn(f"emit('update:management', '{value}')", FIELD)
        self.assertNotIn('v-model="form.shipping_management"', FIELD)
        for text in ("Managed by Junior Bay", "Calculate shipping rates, pack orders and purchase shipping labels.",
                     "Managed externally", "You, your supplier or another fulfillment provider handles shipping."):
            self.assertIn(text, FIELD)
        self.assertEqual(sorted(re.findall(r'type="radio" :name="managementName" value="(\w+)"', FIELD)),
                         ["external", "platform"], "no third classification")

    def test_platform_is_the_default_for_new_and_for_existing_products(self):
        shape = (ROOT / "dashboard/src/composables/productForm.js").read_text(encoding="utf-8")
        self.assertIn('shipping_management: "platform",', shape)
        self.assertIn('shipping_management: fulfillment.shipping_management === "external" ? "external" : "platform"',
                      shape)

    def test_external_hides_the_measurements_and_says_they_are_not_required(self):
        external_at = FIELD.index('<div v-if="external"')
        measurements_at = FIELD.index("<template v-else>")
        self.assertLess(external_at, measurements_at)
        hidden = FIELD[measurements_at:]
        for field in ("form.item_length_in", "form.item_weight_lb", "form.ships_alone", "form.compressible"):
            self.assertIn(field, hidden, f"{field} sits inside the platform-only block")
            self.assertNotIn(field, FIELD[:measurements_at])
        self.assertIn("Product measurements are not required.", FIELD)
        self.assertIn("Shipping charges are determined by your Shipping settings.", FIELD)

    def test_hiding_is_not_deleting(self):
        """Nothing watches the choice and nothing clears a field because of it, so switching back shows
        what was there. (The one watcher in the file is on `ships_alone`, and predates this.)"""
        self.assertEqual(re.findall(r"watch\(\(\) => props\.form\.(\w+)", FIELD), ["ships_alone"])
        self.assertNotIn("form.shipping_management = ", FIELD)
        # ...and the saved document carries the measurements whatever the choice is.
        dims_at = STORE.index("item_dimensions: itemDimensions(form, isPhysical && !isLeadGen)")
        choice_at = STORE.index('shipping_management: form.shipping_management === "external"')
        self.assertLess(dims_at, choice_at)
        self.assertNotIn("shipping_management", STORE[STORE.index("function itemDimensions"):][:600])

    def test_the_choice_is_written_only_for_a_product_that_ships(self):
        self.assertIn('''...(isPhysical && !isLeadGen
        ? { shipping_management: form.shipping_management === "external" ? "external" : "platform" }
        : {}),''', STORE)

    def test_it_says_when_measurements_are_required(self):
        self.assertIn("Measurements are required when using carrier-rated or", FIELD)
        self.assertIn("box-priced shipping", FIELD)

    def test_an_external_product_is_warned_about_a_missing_fallback_in_the_editor(self):
        self.assertIn('v-if="fallbackMissing.length"', FIELD)
        self.assertIn("no shipping rate for externally managed", FIELD)
        self.assertEqual(SCREEN.count(':fallback-missing="externalFallbackMissing"'), 2, "wizard and edit form")
        self.assertIn("body?.external_fallback_missing", SCREEN)


# ------------------------------------------- a product with no synced Stripe price (found in paid test 3) --

class AnInlinePricedLineStillSaysWhatItSold(unittest.TestCase):
    """A product whose price has no Stripe Price of ours behind it is charged inline. That line reached the
    order as a name and an amount, so an externally shipped product read "not in your catalogue" instead of
    "Awaiting shipment" (paid DEV order, 2026-12-11)."""

    GADGET = {"product_id": "gadget", "name": "Supplier Gadget", "product_type": "physical",
              "status": "active", "stripe_mode": "test",
              "fulfillment": {"requires_shipping": True, "shipping_management": "external"},
              "prices": [{"price_id": "pr_gadget", "unit_amount": 1500, "currency": "usd"}]}   # never synced
    OFFER = {"offer_id": "o_ext", "stripe_mode": "test", "checkout": {"mode": "payment"},
             "items": [{"product_id": "gadget", "price_id": "pr_gadget", "quantity": 1}]}
    CONFIG = {"zones": [{"destinations": [{"country": "US"}], "rule": {"type": "flat", "amount": 299}}]}

    def built(self, product=None):
        from handlers.checkout import build_checkout_payload

        product = product or self.GADGET
        return build_checkout_payload(
            tenant_id="t1", offer=self.OFFER, products_by_id={"gadget": product},
            resolved={"items": [{"product_id": "gadget", "price_id": "pr_gadget", "quantity": 1,
                                 "unit_amount": 1500, "line_amount": 1500, "currency": "usd"}],
                      "subtotal": 1500, "currency": "usd"},
            success_url="https://x/s", cancel_url="https://x/c", shipping_config=self.CONFIG,
            ship_to_country="US")

    def order_lines(self, built):
        """The line as Stripe hands it back: an ad-hoc product carrying whatever metadata we sent."""
        from handlers.stripe_webhook import order_line_items_from_stripe
        from stripe_link.domain import shipping_scope

        prefix = "line_items[0][price_data][product_data][metadata]"
        sent = {key[len(prefix) + 1:-1]: value for key, value in built.items() if key.startswith(prefix)}
        metadata = {key[len("metadata["):-1]: value for key, value in built.items() if key.startswith("metadata[")}
        stripe_line = {"description": "Supplier Gadget", "quantity": 1, "amount_subtotal": 1500,
                       "amount_total": 1500, "currency": "usd",
                       "price": {"id": "price_adhoc", "metadata": {},
                                 "product": {"id": "prod_adhoc", "metadata": sent}}}
        return order_line_items_from_stripe(
            [stripe_line], set(), "usd", None, {},
            shipping_management=shipping_scope.snapshot_from_metadata(metadata))

    def test_the_line_names_our_price_and_product(self):
        built = self.built()
        self.assertNotIn("line_items[0][price]", built, "priced inline")
        self.assertEqual(built["line_items[0][price_data][product_data][metadata][price_id]"], "pr_gadget")
        self.assertEqual(built["line_items[0][price_data][product_data][metadata][product_id]"], "gadget")

    def test_it_is_not_mistaken_for_an_add_on(self):
        built = self.built()
        self.assertNotIn("line_items[0][price_data][product_data][metadata][order_bump]", built)
        [line] = self.order_lines(built)
        self.assertFalse(line["is_order_bump"])

    def test_the_order_records_who_ships_it_and_waits_for_the_merchant(self):
        from stripe_link.domain import fulfilment

        [line] = self.order_lines(self.built())
        self.assertEqual((line["price_id"], line["product_id"], line["shipping_management"]),
                         ("pr_gadget", "gadget", "external"))
        order = {"order_id": "order_1", "tenant_id": "t1", "payment_status": "paid", "status": "paid",
                 "shipping_address": {"line1": "1 Main", "city": "Denver", "state": "CO",
                                      "postal_code": "80202", "country": "US"},
                 "line_items": [line]}
        state = fulfilment.order_fulfilment_state(
            order, products_by_id={"gadget": self.GADGET},
            index=fulfilment.product_index([self.GADGET]), shipments=[], group=None)
        self.assertEqual(state["status"], fulfilment.AWAITING_SHIPMENT)
        self.assertEqual(state["outstanding"], ["external"])

    def test_a_synced_price_is_sent_as_before(self):
        synced = dict(self.GADGET, prices=[dict(self.GADGET["prices"][0], stripe_price_id="price_real")])
        built = self.built(synced)
        self.assertEqual(built["line_items[0][price]"], "price_real")
        self.assertFalse([key for key in built if key.startswith("line_items[0][price_data]")])


if __name__ == "__main__":
    unittest.main()
