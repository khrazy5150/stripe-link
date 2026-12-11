"""Shipping Management, Stage 3 (plans/SHIPPING_MANAGEMENT.md §3-§5.1): who ships a product, and what that
costs the buyer.

1. ONE CLASSIFICATION. `none`, `platform` or `external`, by the approved precedence; refused shapes are
   refused on a SAVE only, never on a stored record.
2. NOT YET A MERCHANT'S CHOICE. The products API refuses `external` until Stage 5; the domain accepts it.
3. PER-ITEM ZONES. The amount times every physical unit, whoever ships it.
4. THE EXTERNAL FALLBACK. One answer per zone (free, flat, per item), used only where the method prices a
   parcel. Unset is never free: an affected sale is refused, a platform-only sale never is.
5. MIXED SALES. Platform parcel plus external fallback, one Shipping charge.
6. ADD-ONS. One function decides whether an add-on's own shipping charge applies, from the METHOD.
7. THE SNAPSHOT. Every physical order line records who ships it; a line without one behaves as it always did.
"""
import json
import unittest
from unittest.mock import patch

from handlers.checkout import (_add_on_shipping, _quote_parcels, apply_order_bumps,
                               shipping_quote_required_response)
from handlers.products import handler as products_handler
from handlers.stripe_webhook import (order_line_items_from_invoice, order_line_items_from_stripe,
                                     order_record_from_session)
from stripe_link.domain import fulfilment, order_bumps
from stripe_link.domain import shipping as shipping_domain
from stripe_link.domain import shipping_scope as scope
from stripe_link.domain.documents import (DocumentValidationError, validate_product_document,
                                          validate_product_shipping_class, validate_shipping_zones)
from stripe_link.domain.shipping_charges import (add_on_shipping, add_on_shipping_across, checkout_shipping,
                                                 pricing_method, resolve_options)
from stripe_link.domain.shipping_quotes import (ExternalShippingFallbackRequired, ShippingQuoteRequired,
                                                quote_requirement, refusal)
from stripe_link.domain.shipping_zones import external_fallback, external_fallback_amount

from tests.fakes import FakeDocumentRepository
from tests.test_order_bumps import (B1_LINES, FLAT_ZONE, LIVE_ZONE, Cipher, Store, b1_session, offer, products,
                                    resolved, shipping_amounts)
from tests.test_product_handler import load_fixture
from tests.test_shipping_stage1 import checkout, quote


def zone(rule, fallback=None, countries=("US",), name=""):
    out = {"destinations": [{"country": c} for c in countries], "rule": rule}
    if fallback is not None:
        out["external_shipping_fallback"] = fallback
    if name:
        out["name"] = name
    return out


PER_ITEM_FALLBACK = {"kind": "per_item", "amount": 299}
FLAT_FALLBACK = {"kind": "flat", "amount": 500}
BOXES = [{"name": "Medium", "length": 12, "width": 10, "height": 8, "empty_weight": 0.35,
          "flat_rate": {"US": 825}}]
PER_ITEM_ZONE = {"zones": [zone({"type": "per_item", "amount": 299})]}


def live(fallback=None):
    return dict(LIVE_ZONE, zones=[zone({"type": "live"}, fallback)])


def box(fallback=None):
    return {"boxes": BOXES, "zones": [zone({"type": "flat_rate_box"}, fallback)]}


def external_products(which=("bump",)):
    """The usual catalogue with some products shipped outside Junior Bay -- and NO dimensions, because an
    external product must never need them."""
    prods = products()
    for product_id in which:
        prods[product_id]["fulfillment"] = {"requires_shipping": True, "shipping_management": "external"}
    return prods


def lines(*pairs):
    return [{"product_id": product_id, "price_id": f"pr_{product_id}", "quantity": quantity}
            for product_id, quantity in pairs]


def physical(**fulfillment):
    return {"product_id": "p", "product_type": "physical", "fulfillment": fulfillment}


# ------------------------------------------------------------------------------------ classification --

class OneClassification(unittest.TestCase):
    def test_the_three_classes(self):
        self.assertEqual(scope.classify(physical(requires_shipping=True)), scope.PLATFORM)
        self.assertEqual(scope.classify(physical(requires_shipping=True, shipping_management="platform")),
                         scope.PLATFORM)
        self.assertEqual(scope.classify(physical(requires_shipping=True, shipping_management="external")),
                         scope.EXTERNAL)
        self.assertEqual(scope.classify({"product_type": "digital", "fulfillment": {}}), scope.NONE)

    def test_the_type_outranks_everything(self):
        """Rule 1: only a physical product can ship, whatever else it says."""
        for kind in ("digital", "service"):
            doc = {"product_type": kind,
                   "fulfillment": {"requires_shipping": True, "shipping_management": "external"}}
            self.assertEqual(scope.classify(doc), scope.NONE, kind)

    def test_an_explicit_no_wins_within_physical(self):
        """Rule 2 -- and `shipping_management` is not even read (rule 3)."""
        self.assertEqual(scope.classify(physical(requires_shipping=False, shipping_management="external")),
                         scope.NONE)

    def test_absent_is_not_no(self):
        self.assertEqual(scope.classify(physical()), scope.PLATFORM)
        self.assertEqual(scope.classify({"product_type": "physical"}), scope.PLATFORM)

    def test_absent_management_is_platform_so_nothing_needs_migrating(self):
        self.assertTrue(scope.is_platform(physical(requires_shipping=True)))
        self.assertFalse(scope.is_external(physical(requires_shipping=True)))

    def test_an_unknown_management_value_is_platform(self):
        self.assertEqual(scope.classify(physical(shipping_management="dropship")), scope.PLATFORM)

    def test_nothing_to_classify(self):
        for doc in (None, {}, {"fulfillment": None}):
            self.assertEqual(scope.classify(doc), scope.UNKNOWN, doc)

    def test_an_older_untyped_record_follows_its_flag(self):
        self.assertEqual(scope.classify({"fulfillment": {"requires_shipping": True}}), scope.PLATFORM)
        self.assertEqual(scope.classify({"fulfillment": {"requires_shipping": False}}), scope.NONE)

    def test_units_are_split_by_who_ships_them(self):
        prods = external_products()
        split = scope.unit_split(lines(("main", 2), ("bump", 3), ("ebook", 1)), prods)
        self.assertEqual(split, {"platform": 2, "external": 3})

    def test_a_multi_unit_price_counts_every_unit(self):
        split = scope.unit_split([{"product_id": "bump", "quantity": 3, "price_quantity": 2}],
                                 external_products())
        self.assertEqual(split["external"], 6)


class WhatASaveRefuses(unittest.TestCase):
    """plans/SHIPPING_MANAGEMENT.md §9.5, the right-hand column."""

    def ok(self, doc):
        validate_product_shipping_class(doc)

    def refused(self, doc, words):
        with self.assertRaises(DocumentValidationError) as raised:
            validate_product_shipping_class(doc)
        self.assertIn(words, str(raised.exception))

    def test_the_ordinary_shapes_are_allowed(self):
        self.ok(physical(requires_shipping=True))
        self.ok(physical(requires_shipping=True, shipping_management="external"))
        self.ok({"product_type": "digital", "fulfillment": {"requires_shipping": False}})
        self.ok({"product_type": "service"})

    def test_a_physical_product_that_is_not_shipped_is_allowed(self):
        """The dashboard writes it for a physical lead-capture product."""
        self.ok(physical(requires_shipping=False))

    def test_but_it_cannot_say_who_ships_it(self):
        self.refused(physical(requires_shipping=False, shipping_management="external"), "applies only")

    def test_a_download_cannot_require_shipping(self):
        self.refused({"product_type": "digital", "fulfillment": {"requires_shipping": True}},
                     "cannot require shipping")

    def test_a_download_cannot_be_externally_shipped(self):
        self.refused({"product_type": "digital", "fulfillment": {"shipping_management": "external"}},
                     "applies only")

    def test_a_type_is_required(self):
        self.refused({"fulfillment": {"requires_shipping": True}}, "product_type")

    def test_the_value_is_an_enum(self):
        self.refused(physical(requires_shipping=True, shipping_management="dropship"), "platform, external")

    def test_an_unanswered_physical_product_is_saved_as_shipping(self):
        doc = physical()
        scope.normalize_product(doc)
        self.assertIs(doc["fulfillment"]["requires_shipping"], True)

    def test_an_explicit_no_is_left_alone(self):
        doc = physical(requires_shipping=False)
        scope.normalize_product(doc)
        self.assertIs(doc["fulfillment"]["requires_shipping"], False)

    def test_a_download_is_left_alone(self):
        doc = {"product_type": "digital", "fulfillment": {}}
        scope.normalize_product(doc)
        self.assertNotIn("requires_shipping", doc["fulfillment"])


class StoredRecordsAreNotRejudged(unittest.TestCase):
    """The publish path validates STORED products with `validate_product_document`. The new rule is not in
    it, so a record written before Stage 3 -- or a fixture -- keeps publishing."""

    def test_the_shared_validator_does_not_apply_the_class_rule(self):
        product = load_fixture("product-creatine-gummies.json")
        product.pop("product_type", None)
        validate_product_document(product)          # would raise if the rule had been put here

    def test_an_external_product_validates_as_a_document(self):
        product = load_fixture("product-creatine-gummies.json")
        product["fulfillment"]["shipping_management"] = "external"
        validate_product_document(product)
        validate_product_shipping_class(product)


class AMerchantsChoiceSinceStageFive(unittest.TestCase):
    """The products API refused `external` until Stage 5. The switch stays, so it can be withdrawn."""

    def post(self, product):
        repository = FakeDocumentRepository("product_id")
        response = products_handler({"httpMethod": "POST", "body": json.dumps(product)}, None,
                                    repository=repository)
        return response, repository

    def test_the_flag_is_on(self):
        self.assertIs(scope.EXTERNAL_SELECTABLE, True)

    def test_with_the_switch_off_the_api_refuses_external_and_stores_nothing(self):
        product = load_fixture("product-creatine-gummies.json")
        product["fulfillment"]["shipping_management"] = "external"
        with patch.object(scope, "EXTERNAL_SELECTABLE", False):
            response, repository = self.post(product)
        self.assertEqual(response["statusCode"], 400)
        self.assertEqual(json.loads(response["body"])["error"], "shipping_management_unavailable")
        self.assertIsNone(repository.get(product["tenant_id"], product["product_id"]))

    def test_platform_stated_outright_is_accepted(self):
        product = load_fixture("product-creatine-gummies.json")
        product["fulfillment"]["shipping_management"] = "platform"
        response, _ = self.post(product)
        self.assertEqual(response["statusCode"], 201)

    def test_an_ordinary_product_still_saves(self):
        response, _ = self.post(load_fixture("product-creatine-gummies.json"))
        self.assertEqual(response["statusCode"], 201)

    def test_a_save_states_that_an_unanswered_physical_product_ships(self):
        product = load_fixture("product-creatine-gummies.json")
        product["fulfillment"].pop("requires_shipping", None)
        response, repository = self.post(product)
        self.assertEqual(response["statusCode"], 201)
        stored = repository.get(product["tenant_id"], product["product_id"])
        self.assertIs(stored["fulfillment"]["requires_shipping"], True)

    def test_a_download_that_requires_shipping_is_refused_on_save(self):
        product = load_fixture("product-creatine-gummies.json")
        product["product_type"] = "digital"
        response, _ = self.post(product)
        self.assertEqual(response["statusCode"], 400)
        self.assertIn("cannot require shipping", json.loads(response["body"])["message"])

    def test_an_external_product_saves_and_needs_no_measurements(self):
        product = load_fixture("product-creatine-gummies.json")
        # Every measurement blank, as the editor writes them for a product nobody measured.
        product["fulfillment"] = {**{key: None for key in product["fulfillment"]},
                                  "requires_shipping": True, "shipping_management": "external",
                                  "compressible": False, "ships_alone": False}
        response, repository = self.post(product)
        self.assertEqual(response["statusCode"], 201)
        stored = repository.get(product["tenant_id"], product["product_id"])
        self.assertEqual(stored["fulfillment"]["shipping_management"], "external")


# --------------------------------------------------------------------------------------------- zones --

class ZoneValidation(unittest.TestCase):
    def refused(self, zones, words):
        with self.assertRaises(DocumentValidationError) as raised:
            validate_shipping_zones(zones)
        self.assertIn(words, str(raised.exception))

    def test_per_item_is_a_method(self):
        validate_shipping_zones([zone({"type": "per_item", "amount": 299})])
        validate_shipping_zones([zone({"type": "per_item", "amount": 0})])

    def test_per_item_needs_an_amount(self):
        self.refused([zone({"type": "per_item"})], "amount")

    def test_the_three_fallbacks_are_accepted(self):
        for fallback in ({"kind": "free"}, {"kind": "free", "amount": 0}, FLAT_FALLBACK, PER_ITEM_FALLBACK,
                         {"kind": "flat", "amount": 0}):
            validate_shipping_zones([zone({"type": "live"}, fallback)])

    def test_it_may_be_absent(self):
        """Saves are never refused for a missing fallback (§4.5)."""
        validate_shipping_zones([zone({"type": "live"})])

    def test_it_is_stored_on_any_method(self):
        """So switching a zone's method and back does not lose it."""
        validate_shipping_zones([zone({"type": "flat", "amount": 700}, PER_ITEM_FALLBACK)])

    def test_one_answer_only(self):
        self.refused([zone({"type": "live"}, {"kind": "both"})], "must be one of")
        self.refused([zone({"type": "live"}, {"kind": "flat", "amount": 500, "per_item": 299})], "per_item")
        self.refused([zone({"type": "live"}, "free")], "object")

    def test_a_charged_fallback_needs_an_amount(self):
        self.refused([zone({"type": "live"}, {"kind": "flat"})], "amount")
        self.refused([zone({"type": "live"}, {"kind": "per_item", "amount": -1})], "amount")

    def test_free_cannot_carry_a_charge(self):
        self.refused([zone({"type": "live"}, {"kind": "free", "amount": 299})], "free")


class TheFallbackItself(unittest.TestCase):
    def test_unset_is_none_not_free(self):
        self.assertIsNone(external_fallback(zone({"type": "live"})))
        self.assertIsNone(external_fallback(zone({"type": "live"}, {"kind": "nonsense"})))
        self.assertIsNone(external_fallback_amount(None, 3))

    def test_free_and_zero_are_answers(self):
        self.assertEqual(external_fallback(zone({"type": "live"}, {"kind": "free"})),
                         {"kind": "free", "amount": 0})
        self.assertEqual(external_fallback_amount({"kind": "free", "amount": 0}, 3), 0)
        self.assertEqual(external_fallback_amount({"kind": "flat", "amount": 0}, 3), 0)

    def test_flat_is_once_per_order(self):
        self.assertEqual(external_fallback_amount(FLAT_FALLBACK, 1), 500)
        self.assertEqual(external_fallback_amount(FLAT_FALLBACK, 7), 500)

    def test_per_item_is_per_unit(self):
        self.assertEqual([external_fallback_amount(PER_ITEM_FALLBACK, n) for n in (1, 2, 3, 5)],
                         [299, 598, 897, 1495])

    def test_no_external_units_cost_nothing_whatever_is_configured(self):
        for fallback in (None, FLAT_FALLBACK, PER_ITEM_FALLBACK):
            self.assertEqual(external_fallback_amount(fallback, 0), 0)


class PerItemZones(unittest.TestCase):
    def amounts(self, config, **kw):
        return [o["amount"] for o in resolve_options({}, config, country="US", **kw)["options"]]

    def test_the_amount_times_the_units(self):
        """The preview the Shipping screen shows: 1, 2, 3 and 5 items."""
        self.assertEqual([self.amounts(PER_ITEM_ZONE, item_count=n) for n in (1, 2, 3, 5)],
                         [[299], [598], [897], [1495]])

    def test_it_counts_every_physical_unit_whoever_ships_it(self):
        """No fallback is added on a per-item zone, even where one is stored."""
        config = {"zones": [zone({"type": "per_item", "amount": 299}, FLAT_FALLBACK)]}
        self.assertEqual(self.amounts(config, item_count=4, external_units=3), [1196])

    def test_an_external_only_sale_needs_no_fallback_here(self):
        result = resolve_options({}, PER_ITEM_ZONE, country="US", item_count=3, external_units=3,
                                 has_parcel=False)
        self.assertEqual((result["needs"], [o["amount"] for o in result["options"]]), ("", [897]))

    def test_checkout_charges_it(self):
        the_resolved = resolved()
        the_resolved["items"][0].update(quantity=3, line_amount=6000)
        the_resolved["subtotal"] = 6000
        built = checkout(offer(bumps=()), products(), the_resolved, config=PER_ITEM_ZONE)
        self.assertEqual(shipping_amounts(built), ["897"])

    def test_a_three_pack_is_three_items(self):
        the_resolved = resolved()
        the_resolved["items"][0]["price_quantity"] = 3
        built = checkout(offer(bumps=()), products(), the_resolved, config=PER_ITEM_ZONE)
        self.assertEqual(shipping_amounts(built), ["897"])

    def test_the_page_is_quoted_the_same(self):
        status, body = quote(offer(bumps=()), products(), quantity="3", config=PER_ITEM_ZONE)
        self.assertEqual((status, [o["amount"] for o in body["options"]]), (200, [897]))


class OrdinaryMethodsIgnoreWhoShips(unittest.TestCase):
    """Free, flat per order and flat per item price every physical product alike; no fallback is added."""

    def test_free_and_flat_add_nothing_for_external_units(self):
        for rule, expected in (({"type": "free"}, [0]), ({"type": "flat", "amount": 700}, [700])):
            config = {"zones": [zone(rule, PER_ITEM_FALLBACK)]}
            result = resolve_options({}, config, country="US", item_count=4, external_units=3)
            self.assertEqual([o["amount"] for o in result["options"]], expected, rule)
            self.assertNotIn("external_amount", result["options"][0])

    def test_they_never_need_a_fallback(self):
        for rule in ({"type": "free"}, {"type": "flat", "amount": 700}, {"type": "per_item", "amount": 299}):
            result = resolve_options({}, {"zones": [zone(rule)]}, country="US", item_count=2,
                                     external_units=2, has_parcel=False)
            self.assertEqual(result["needs"], "", rule)

    def test_an_offers_own_table_is_priced_alone(self):
        the_offer = {"shipping": {"options": [{"label": "Standard", "amount": 500}]}}
        result = resolve_options(the_offer, live(), country="US", item_count=2, external_units=2)
        self.assertEqual((result["needs"], [o["amount"] for o in result["options"]]), ("", [500]))


class MixedSales(unittest.TestCase):
    """Box-priced and carrier-rated zones: the platform parcel and the external fallback, one charge."""

    def test_the_authors_example(self):
        """$8.25 for the parcel plus three external units at $2.99 is $17.22."""
        result = resolve_options({}, box(PER_ITEM_FALLBACK), country="US", item_count=4, box_amount=825,
                                 external_units=3)
        [option] = result["options"]
        self.assertEqual((option["amount"], option["external_amount"]), (1722, 897))
        self.assertEqual(result["mode"], "charged")

    def test_a_flat_fallback_is_added_once(self):
        result = resolve_options({}, box(FLAT_FALLBACK), country="US", box_amount=825, external_units=3)
        self.assertEqual(result["options"][0]["amount"], 1325)

    def test_a_free_fallback_adds_nothing_and_says_so(self):
        result = resolve_options({}, box({"kind": "free"}), country="US", box_amount=825, external_units=3)
        self.assertEqual((result["options"][0]["amount"], result["options"][0]["external_amount"]), (825, 0))

    def test_every_carrier_service_rises_by_the_same_amount(self):
        rated = [{"label": "Ground", "amount": 825, "service_token": "ups_ground"},
                 {"label": "Express", "amount": 2100, "service_token": "ups_express"}]
        config = dict(live(PER_ITEM_FALLBACK), enabled_services=[
            {"service_token": "ups_ground", "label": "Ground"},
            {"service_token": "ups_express", "label": "Express"}])
        result = resolve_options({}, config, country="US", live_options=rated, external_units=3)
        self.assertEqual([(o["label"], o["amount"], o["external_amount"]) for o in result["options"]],
                         [("Ground", 1722, 897), ("Express", 2997, 897)])

    def test_the_parcel_still_has_to_be_priced(self):
        """The fallback does not stand in for a carrier quote the parcel needs."""
        result = resolve_options({}, live(PER_ITEM_FALLBACK), country="US", external_units=3)
        self.assertEqual((result["options"], result["needs"]), ([], "carrier"))

    def test_an_external_only_sale_is_the_fallback_alone(self):
        for config in (live(PER_ITEM_FALLBACK), box(PER_ITEM_FALLBACK)):
            result = resolve_options({}, config, country="US", external_units=2, has_parcel=False)
            [option] = result["options"]
            self.assertEqual((option["label"], option["amount"], result["needs"]), ("Shipping", 598, ""))

    def test_a_platform_only_sale_is_untouched(self):
        with_fallback = resolve_options({}, box(PER_ITEM_FALLBACK), country="US", box_amount=825)
        without = resolve_options({}, box(), country="US", box_amount=825)
        self.assertEqual(with_fallback, without)
        self.assertNotIn("external_amount", without["options"][0])

    def test_the_packer_takes_only_what_junior_bay_ships(self):
        packable = shipping_domain.packable_items(lines(("main", 1), ("bump", 3)), external_products())
        self.assertEqual([item["product_id"] for item in packable], ["main"])

    def test_an_external_product_needs_no_measurements(self):
        prods = external_products()
        self.assertEqual(fulfilment.product_gate(lines(("bump", 1)), prods)["unmeasured"], [])
        self.assertEqual(shipping_domain.unmeasured_products([prods["bump"]]), [])
        self.assertEqual(shipping_domain.product_readiness([prods["bump"]]), [])
        self.assertTrue(shipping_domain.shipping_is_quotable([prods["bump"]], live()))


class TheFallbackIsNotSet(unittest.TestCase):
    def test_an_affected_sale_cannot_be_priced(self):
        for config in (live(), box()):
            result = resolve_options({}, config, country="US", box_amount=825, external_units=1)
            self.assertEqual((result["options"], result["needs"]), ([], "external_fallback"))

    def test_external_only_is_affected_too(self):
        result = resolve_options({}, live(), country="US", external_units=1, has_parcel=False)
        self.assertEqual(result["needs"], "external_fallback")

    def test_a_platform_only_sale_is_never_affected(self):
        result = resolve_options({}, box(), country="US", box_amount=825, external_units=0)
        self.assertEqual((result["needs"], result["options"][0]["amount"]), ("", 825))

    def test_it_refuses_whether_or_not_there_is_a_parcel(self):
        self.assertEqual(quote_requirement(needs="external_fallback", has_parcel=False), "external_fallback")
        self.assertEqual(quote_requirement(needs="external_fallback", has_parcel=True), "external_fallback")

    def test_the_refusal_is_its_own(self):
        exc = refusal("external_fallback")
        self.assertIsInstance(exc, ExternalShippingFallbackRequired)
        self.assertIsInstance(exc, ShippingQuoteRequired, "so every existing handler still catches it")
        self.assertEqual(exc.code, "external_shipping_fallback_required")
        self.assertNotIsInstance(refusal("carrier"), ExternalShippingFallbackRequired)

    def test_the_buyer_is_not_asked_for_a_postcode(self):
        response = shipping_quote_required_response(refusal("external_fallback"))
        body = json.loads(response["body"])
        self.assertEqual((response["statusCode"], body["error"]), (409, "external_shipping_fallback_required"))
        self.assertNotIn("postal", body["message"].lower())
        page = shipping_quote_required_response(refusal("external_fallback"), "GET")
        self.assertEqual(page["statusCode"], 409)
        self.assertNotIn("postal code", page["body"].lower())

    def test_a_missing_quote_still_reads_as_before(self):
        body = json.loads(shipping_quote_required_response(refusal("carrier"))["body"])
        self.assertEqual(body["error"], "shipping_quote_required")
        self.assertIn("postal code", body["message"])

    def test_checkout_refuses_it(self):
        grown, _ = apply_order_bumps(offer(), external_products(), resolved(), "pr_bump")
        with self.assertRaises(ExternalShippingFallbackRequired):
            checkout(offer(), external_products(), grown, config=box())

    def test_checkout_does_not_refuse_a_platform_only_sale(self):
        built = checkout(offer(bumps=()), external_products(), resolved(), config=box())
        self.assertEqual(shipping_amounts(built), ["825"])

    def test_the_page_is_told_and_holds_buy(self):
        status, body = quote(offer(), external_products(), bumps="pr_bump", config=box())
        self.assertEqual((status, body["needs"], body["options"], body["quote_required"]),
                         (200, "external_fallback", [], True))

    def test_the_merchant_is_told_only_when_it_matters(self):
        external = [external_products()["bump"]]
        named = {"zones": [zone({"type": "live"}, name="United States")]}
        [gap] = shipping_domain.external_fallback_gaps(external, named)
        self.assertEqual((gap["zone"], gap["method"]), ("United States", "live"))
        self.assertIn("live carrier rates", gap["message"])
        # No external product: nothing to do, so nothing is said.
        self.assertEqual(shipping_domain.external_fallback_gaps([products()["main"]], named), [])
        # An answer, even a free one, is not a gap; nor is a method that needs none.
        for config in (live({"kind": "free"}), live({"kind": "flat", "amount": 0}), FLAT_ZONE, PER_ITEM_ZONE):
            self.assertEqual(shipping_domain.external_fallback_gaps(external, config), [], config)


class MixedSalesAtCheckout(unittest.TestCase):
    """The same figures through the quote endpoint and `build_checkout_payload`."""

    def setUp(self):
        self.prods = external_products()
        self.grown, _ = apply_order_bumps(offer(), self.prods, resolved(), "pr_bump:3")

    def test_a_box_zone_charges_parcel_plus_fallback_as_one_figure(self):
        built = checkout(offer(), self.prods, self.grown, config=box(PER_ITEM_FALLBACK))
        # $8.25 parcel + 3 x $2.99; the add-on's own $0.49 is skipped because the fallback priced its units.
        self.assertEqual(shipping_amounts(built), ["1722"])
        self.assertEqual(built["metadata[shipping_external_amount]"], "897")
        self.assertNotIn("metadata[bump_postage]", built)

    def test_a_platform_only_sale_carries_no_external_stamp(self):
        built = checkout(offer(bumps=()), self.prods, resolved(), config=box(PER_ITEM_FALLBACK))
        self.assertEqual(shipping_amounts(built), ["825"])
        self.assertNotIn("metadata[shipping_external_amount]", built)

    def test_an_explicit_free_fallback_is_stamped_as_zero(self):
        built = checkout(offer(), self.prods, self.grown, config=box({"kind": "free"}))
        self.assertEqual(built["metadata[shipping_external_amount]"], "0")

    def test_the_quote_and_the_charge_agree_on_a_carrier_zone(self):
        store = Store()
        _, platform_only = quote(offer(bumps=()), products(), config=live(PER_ITEM_FALLBACK), store=Store())
        carrier = platform_only["options"][0]["amount"]
        status, body = quote(offer(), self.prods, bumps="pr_bump:3", config=live(PER_ITEM_FALLBACK), store=store)
        self.assertEqual(status, 200)
        self.assertEqual(body["options"][0]["amount"], carrier + 897, "the parcel is the main product alone")
        built = checkout(offer(), self.prods, self.grown, config=live(PER_ITEM_FALLBACK),
                         shipping_quote_id=body["quote_id"],
                         shipping_service=body["options"][0]["service_token"], quotes_repo=store,
                         ship_to_country="US", secret_cipher=Cipher())
        self.assertEqual(shipping_amounts(built), [str(carrier + 897)])
        self.assertEqual(built["metadata[shipping_external_amount]"], "897")

    def test_asking_twice_does_not_add_the_fallback_twice(self):
        """The second answer is read from the stored quote, which already holds the fallback."""
        store = Store()
        _, first = quote(offer(), self.prods, bumps="pr_bump:3", config=live(PER_ITEM_FALLBACK), store=store)
        _, second = quote(offer(), self.prods, bumps="pr_bump:3", config=live(PER_ITEM_FALLBACK), store=store)
        self.assertEqual(first["options"][0]["amount"], second["options"][0]["amount"])
        self.assertEqual(first["quote_id"], second["quote_id"])

    def test_an_external_only_sale_needs_no_postcode_and_no_carrier(self):
        prods = external_products(("main", "bump"))
        status, body = quote(offer(bumps=()), prods, quantity="2", config=live(PER_ITEM_FALLBACK),
                             postal_code="")
        self.assertEqual((status, body["needs"], [o["amount"] for o in body["options"]]), (200, "", [598]))
        self.assertFalse(body["quote_required"])
        the_resolved = resolved()
        the_resolved["items"][0].update(quantity=2, line_amount=4000)
        the_resolved["subtotal"] = 4000
        built = checkout(offer(bumps=()), prods, the_resolved, config=live(PER_ITEM_FALLBACK),
                         ship_to_country="US")
        self.assertEqual(shipping_amounts(built), ["598"])

    def test_unmeasured_platform_goods_refuse_the_sale_even_beside_external_ones(self):
        """Stage 5: the fallback prices the external part; it is not a price for a parcel nobody can
        work out. Until then the unmeasured part shipped free beside it."""
        from stripe_link.domain.shipping_quotes import ShippingMeasurementsRequired

        prods = external_products()
        prods["main"]["fulfillment"] = {"requires_shipping": True}
        with self.assertRaises(ShippingMeasurementsRequired):
            checkout(offer(), prods, self.grown, config=live(PER_ITEM_FALLBACK), ship_to_country="US")


# ------------------------------------------------------------------------------------------- add-ons --

class TheAddOnRule(unittest.TestCase):
    """plans/SHIPPING_MANAGEMENT.md §4.4, row by row."""

    def applies(self, **kw):
        return add_on_shipping(**kw)["applies"]

    def test_free_shipping_does_not_waive_it(self):
        self.assertEqual(add_on_shipping(method="free"), {"applies": True, "reason": "free_shipping"})

    def test_a_flat_rate_per_order_does_not_account_for_it(self):
        self.assertEqual(add_on_shipping(method="flat"), {"applies": True, "reason": "flat_rate_per_order"})

    def test_a_per_item_rate_does(self):
        self.assertEqual(add_on_shipping(method="per_item"), {"applies": False, "reason": "priced_per_item"})
        self.assertFalse(self.applies(method="per_item", management="external"))

    def test_a_parcel_price_accounts_for_a_platform_add_on_that_is_in_the_parcel(self):
        for method in ("flat_rate_box", "live"):
            self.assertEqual(add_on_shipping(method=method), {"applies": False, "reason": "in_parcel"})

    def test_but_not_one_the_packer_left_out(self):
        self.assertEqual(add_on_shipping(method="live", in_parcel=False),
                         {"applies": True, "reason": "not_in_parcel"})

    def test_an_external_add_on_follows_the_fallback(self):
        for method in ("flat_rate_box", "live"):
            self.assertTrue(self.applies(method=method, management="external", fallback_kind="free"))
            self.assertTrue(self.applies(method=method, management="external", fallback_kind="flat"))
            self.assertFalse(self.applies(method=method, management="external", fallback_kind="per_item"))
            self.assertTrue(self.applies(method=method, management="external", fallback_kind=""))

    def test_a_method_that_charged_nothing_accounted_for_nothing(self):
        for method in ("per_item", "flat_rate_box", "live"):
            self.assertEqual(add_on_shipping(method=method, priced=False),
                             {"applies": True, "reason": "shipping_not_priced"})

    def test_no_method_at_all(self):
        self.assertTrue(self.applies(method=""))

    def test_it_is_decided_from_the_method_never_the_amount(self):
        """A carrier quote that does not move when the add-on is added has still accounted for it -- the
        function is not given an amount to compare."""
        import inspect
        self.assertNotIn("amount", inspect.signature(add_on_shipping).parameters)

    def test_the_method_follows_the_same_precedence_as_the_price(self):
        self.assertEqual(pricing_method({}, PER_ITEM_ZONE, "US"), "per_item")
        self.assertEqual(pricing_method({}, live(), "US"), "live")
        self.assertEqual(pricing_method({}, live(), "FR"), "", "no zone serves it")
        table = {"shipping": {"options": [{"label": "S", "amount": 299, "kind": "per_item"}]}}
        self.assertEqual(pricing_method(table, live(), "US"), "per_item")
        mixed = {"shipping": {"options": [{"label": "S", "amount": 299, "kind": "per_item"},
                                          {"label": "Flat", "amount": 900}]}}
        self.assertEqual(pricing_method(mixed, live(), "US"), "flat", "one flat option counts nothing")
        self.assertEqual(pricing_method({"shipping": {"override": {"type": "free"}}}, live(), "US"), "free")
        self.assertEqual(pricing_method({"shipping": {"override": {"type": "calculated"}}}, FLAT_ZONE, "US"),
                         "live")
        self.assertEqual(pricing_method({"shipping": {"eligibility": "none"}}, live(), "US"), "")

    def test_every_destination_has_to_account_for_it(self):
        two = {"zones": [zone({"type": "per_item", "amount": 299}),
                         zone({"type": "flat", "amount": 299}, countries=("CA",))]}
        self.assertFalse(add_on_shipping_across({}, two, countries=["US"])["applies"])
        self.assertEqual(add_on_shipping_across({}, two, countries=["US", "CA"]),
                         {"applies": True, "reason": "flat_rate_per_order"})


class TheAddOnRuleAtCheckout(unittest.TestCase):
    def built(self, prods, config, raw="pr_bump", **kw):
        grown, _ = apply_order_bumps(offer(), prods, resolved(), raw)
        return checkout(offer(), prods, grown, config=config, **kw)

    def test_a_flat_zone_adds_it(self):
        built = self.built(products(), FLAT_ZONE)
        self.assertEqual(shipping_amounts(built), ["749"])
        self.assertEqual(built["metadata[bump_postage]"], "pr_bump:49")

    def test_a_per_item_zone_counts_the_add_on_and_skips_its_charge(self):
        built = self.built(products(), PER_ITEM_ZONE, raw="pr_bump:2")
        self.assertEqual(shipping_amounts(built), ["897"], "three physical units at $2.99")
        self.assertNotIn("metadata[bump_postage]", built)

    def test_a_box_zone_prices_it_in_the_parcel(self):
        built = self.built(products(), box())
        self.assertEqual(shipping_amounts(built), ["825"])
        self.assertNotIn("metadata[bump_postage]", built)

    def test_an_unmeasured_add_on_is_not_silently_left_out_of_a_carrier_rated_parcel(self):
        """Stage 5. The packer leaves it out, and until now the carrier priced the parcel without it and the
        add-on's own charge stood in. A parcel missing one of its items is the wrong parcel: no price is
        shown, Buy is held, and checkout refuses."""
        from stripe_link.domain.shipping_quotes import ShippingMeasurementsRequired

        prods = products()
        prods["bump"]["fulfillment"] = {"requires_shipping": True}
        parcels = _quote_parcels(lines(("main", 1), ("bump", 1)), prods, LIVE_ZONE)
        self.assertEqual([parcel["packed_from"] for parcel in parcels], [["main"]], "the add-on is not in it")
        _, body = quote(offer(), prods, bumps="pr_bump", config=LIVE_ZONE, store=Store())
        self.assertEqual((body["needs"], body["options"], body["quote_required"]), ("measurements", [], True))
        self.assertNotIn("quote_id", body)
        with self.assertRaises(ShippingMeasurementsRequired):
            self.built(prods, LIVE_ZONE, ship_to_country="US", secret_cipher=Cipher())
        # Without the add-on the same page prices and sells as before.
        _, alone = quote(offer(), prods, config=LIVE_ZONE, store=Store())
        self.assertEqual(alone["needs"], "")

    def test_a_measured_add_on_on_the_same_zone_does_not(self):
        store = Store()
        _, body = quote(offer(), products(), bumps="pr_bump", config=LIVE_ZONE, store=store)
        built = self.built(products(), LIVE_ZONE, shipping_quote_id=body["quote_id"],
                           shipping_service=body["options"][0]["service_token"], quotes_repo=store,
                           ship_to_country="US", secret_cipher=Cipher())
        self.assertEqual(shipping_amounts(built), [str(body["options"][0]["amount"])])
        self.assertNotIn("metadata[bump_postage]", built)

    def test_an_external_add_on_with_a_flat_fallback_keeps_its_charge(self):
        built = self.built(external_products(), box(FLAT_FALLBACK))
        self.assertEqual(shipping_amounts(built), ["1374"], "$8.25 + $5.00 fallback + $0.49 of its own")
        self.assertEqual(built["metadata[bump_postage]"], "pr_bump:49")
        self.assertEqual(built["metadata[shipping_external_amount]"], "500")

    def test_an_external_add_on_with_a_free_fallback_keeps_its_charge(self):
        built = self.built(external_products(), box({"kind": "free"}))
        self.assertEqual(shipping_amounts(built), ["874"])

    def test_an_external_add_on_with_a_per_item_fallback_does_not(self):
        built = self.built(external_products(), box(PER_ITEM_FALLBACK))
        self.assertEqual(shipping_amounts(built), ["1124"], "$8.25 + $2.99")
        self.assertNotIn("metadata[bump_postage]", built)

    def test_the_decisions_name_their_reasons(self):
        prods = external_products()
        grown, _ = apply_order_bumps(offer(), prods, resolved(), "pr_bump")
        bump = grown["items"][1]
        decisions = _add_on_shipping(offer(), box(FLAT_FALLBACK), grown["items"], prods,
                                     [(1, bump, prods["bump"])], countries=["US"], priced=True)
        self.assertEqual(decisions, {1: {"applies": True, "reason": "external_fallback_flat"}})

    def test_a_digital_add_on_has_nothing_to_decide(self):
        prods = products()
        item = {"product_id": "ebook", "price_id": "pr_ebook", "quantity": 1}
        self.assertEqual(_add_on_shipping(offer(), FLAT_ZONE, [item], prods, [(1, item, prods["ebook"])],
                                          countries=["US"], priced=True), {})


class ThePagesShowTheSameAnswer(unittest.TestCase):
    """`postage_rule` is a view of `add_on_shipping`, laid out by destination."""

    def test_a_per_item_zone_is_at_checkout(self):
        rule = order_bumps.postage_rule(offer(), PER_ITEM_ZONE)
        self.assertEqual(order_bumps.postage_for(rule, "US"), order_bumps.POSTAGE_AT_CHECKOUT)
        self.assertEqual(order_bumps.postage_for(rule), order_bumps.POSTAGE_AT_CHECKOUT)

    def test_the_external_table_is_only_there_when_asked_for(self):
        self.assertEqual(set(order_bumps.postage_rule(offer(), live(PER_ITEM_FALLBACK))),
                         {"default", "countries", "elsewhere"})
        rule = order_bumps.postage_rule(offer(), live(PER_ITEM_FALLBACK), kinds={"external", "unpacked"})
        self.assertIn("external", rule)
        self.assertIn("unpacked", rule)
        self.assertEqual(order_bumps.postage_kinds(external_products().values()), {"external"})
        self.assertEqual(order_bumps.postage_kinds(products().values()), set())

    def test_an_external_add_on_follows_the_fallback(self):
        for fallback, expected in ((PER_ITEM_FALLBACK, order_bumps.POSTAGE_AT_CHECKOUT),
                                   (FLAT_FALLBACK, order_bumps.POSTAGE_ADDED),
                                   ({"kind": "free"}, order_bumps.POSTAGE_ADDED),
                                   (None, order_bumps.POSTAGE_ADDED)):
            rule = order_bumps.postage_rule(offer(), live(fallback), kinds={"external"})
            self.assertEqual(order_bumps.postage_for(rule["external"], "US"), expected, fallback)
            # ...while one Junior Bay packs still waits on the carrier's quote.
            self.assertEqual(order_bumps.postage_for(rule, "US", quoted=True), order_bumps.POSTAGE_AT_CHECKOUT)
            self.assertEqual(order_bumps.postage_for(rule, "US"), order_bumps.POSTAGE_ADDED)

    def test_a_per_item_fallback_does_not_wait_for_a_quote(self):
        rule = order_bumps.postage_rule(offer(), live(PER_ITEM_FALLBACK), kinds={"external"})
        self.assertEqual(rule["external"]["countries"]["US"], order_bumps.POSTAGE_AT_CHECKOUT)

    def test_an_unpacked_add_on_is_never_covered_by_a_parcel_price_but_is_by_a_per_item_rate(self):
        rule = order_bumps.postage_rule(offer(), live(), kinds={"unpacked"})
        self.assertEqual(order_bumps.postage_for(rule["unpacked"], "US", quoted=True), order_bumps.POSTAGE_ADDED)
        rule = order_bumps.postage_rule(offer(), PER_ITEM_ZONE, kinds={"unpacked"})
        self.assertEqual(order_bumps.postage_for(rule["unpacked"], "US"), order_bumps.POSTAGE_AT_CHECKOUT)

    def test_an_offer_override_decides_for_every_destination(self):
        free = dict(offer(), shipping={"override": {"type": "free"}})
        self.assertEqual(order_bumps.postage_for(order_bumps.postage_rule(free, live()), "US", quoted=True),
                         order_bumps.POSTAGE_ADDED)

    def test_which_table_an_add_on_reads(self):
        prods = external_products()
        self.assertEqual(order_bumps.postage_kind(prods["bump"]), order_bumps.POSTAGE_KIND_EXTERNAL)
        self.assertEqual(order_bumps.postage_kind(products()["bump"]), order_bumps.POSTAGE_KIND_PLATFORM)
        unmeasured = dict(products()["bump"], fulfillment={"requires_shipping": True})
        self.assertEqual(order_bumps.postage_kind(unmeasured), order_bumps.POSTAGE_KIND_UNPACKED)

    def test_the_page_and_checkout_agree_for_every_shape(self):
        """Safeguard 4, exhaustively: for each zone and each kind of add-on, what the page would show is
        what checkout charges."""
        measured, unmeasured, external = (products(), products(), external_products())
        unmeasured["bump"]["fulfillment"] = {"requires_shipping": True}
        zones = (FLAT_ZONE, PER_ITEM_ZONE, {"zones": [zone({"type": "free"})]}, box(), box(FLAT_FALLBACK),
                 box(PER_ITEM_FALLBACK), box({"kind": "free"}))
        for config in zones:
            for prods in (measured, unmeasured, external):
                kind = order_bumps.postage_kind(prods["bump"])
                rule = order_bumps.postage_rule(offer(), config, kinds={"external", "unpacked"})
                shown = order_bumps.postage_for(rule.get(kind) or rule, "US") == order_bumps.POSTAGE_ADDED
                grown, _ = apply_order_bumps(offer(), prods, resolved(), "pr_bump")
                try:
                    built = checkout(offer(), prods, grown, config=config)
                except ShippingQuoteRequired:
                    continue             # refused outright: nothing is charged, so nothing can disagree
                charged = "metadata[bump_postage]" in built
                self.assertEqual(shown, charged, (config["zones"][0], kind))


# ------------------------------------------------------------------------------------------ snapshot --

class TheSnapshot(unittest.TestCase):
    def test_it_records_physical_lines_only(self):
        meta = scope.snapshot_metadata(lines(("main", 1), ("bump", 2), ("ebook", 1)), external_products())
        self.assertEqual(meta, {"ship_mgmt": "pr_main:p,pr_bump:e"})
        self.assertEqual(scope.snapshot_from_metadata(meta), {"pr_main": "platform", "pr_bump": "external"})

    def test_nothing_physical_records_nothing(self):
        self.assertEqual(scope.snapshot_metadata(lines(("ebook", 1)), products()), {})

    def test_an_older_session_reads_as_empty(self):
        for metadata in (None, {}, {"ship_mgmt": ""}, {"ship_mgmt": "garbage"}, {"ship_mgmt": "pr_x:z"}):
            self.assertEqual(scope.snapshot_from_metadata(metadata), {}, metadata)

    def test_a_long_cart_continues_in_the_next_key(self):
        prods = {f"p{i}": physical(requires_shipping=True) for i in range(60)}
        cart = [{"product_id": f"p{i}", "price_id": f"price_{i:020d}", "quantity": 1} for i in range(60)]
        meta = scope.snapshot_metadata(cart, prods)
        self.assertGreater(len(meta), 1)
        self.assertTrue(all(len(value) <= 500 for value in meta.values()))
        self.assertTrue(set(meta) <= set(scope.SNAPSHOT_KEYS))
        self.assertEqual(len(scope.snapshot_from_metadata(meta)), 60)

    def test_a_cart_longer_than_every_key_leaves_the_rest_unrecorded(self):
        prods = {f"p{i}": physical(requires_shipping=True) for i in range(200)}
        cart = [{"product_id": f"p{i}", "price_id": f"price_{i:020d}", "quantity": 1} for i in range(200)]
        meta = scope.snapshot_metadata(cart, prods)
        self.assertEqual(set(meta), set(scope.SNAPSHOT_KEYS))
        self.assertLess(len(scope.snapshot_from_metadata(meta)), 200)

    def test_checkout_stamps_it(self):
        prods = external_products()
        grown, _ = apply_order_bumps(offer(), prods, resolved(), "pr_bump")
        built = checkout(offer(), prods, grown, config=box(PER_ITEM_FALLBACK))
        self.assertEqual(built["metadata[ship_mgmt]"], "pr_main:p,pr_bump:e")

    def test_a_digital_sale_is_not_stamped(self):
        built = checkout(offer(main="ebook", main_price="pr_ebook", bumps=()), products(),
                         resolved("ebook", 1000), config=FLAT_ZONE)
        self.assertNotIn("metadata[ship_mgmt]", built)

    def test_a_subscription_carries_it_to_its_renewals(self):
        built = checkout(offer(bumps=()), products(), resolved(recurring={"interval": "month"}),
                         config=FLAT_ZONE)
        self.assertEqual(built["mode"], "subscription")
        self.assertEqual(built["subscription_data[metadata][ship_mgmt]"], "pr_main:p")

    def test_the_order_lines_record_it(self):
        order = order_record_from_session(b1_session(ship_mgmt="pr_main:p,pr_bump:e"), "t1", 100, {},
                                          line_items=B1_LINES)
        self.assertEqual([line.get("shipping_management") for line in order["line_items"]],
                         ["platform", "external"])

    def test_an_order_from_before_stage_3_has_none(self):
        order = order_record_from_session(b1_session(), "t1", 100, {}, line_items=B1_LINES)
        self.assertTrue(all("shipping_management" not in line for line in order["line_items"]))

    def test_a_line_the_session_did_not_name_has_none(self):
        [line, _] = order_line_items_from_stripe(B1_LINES, set(), "usd", shipping_management={"pr_bump": "external"})
        self.assertNotIn("shipping_management", line)

    def test_a_renewal_records_it_from_the_subscription(self):
        invoice = {"currency": "usd", "lines": {"data": [{"amount": 2000, "quantity": 1,
                                                          "price": {"id": "price_1", "product": "prod_1"}}]}}
        [line] = order_line_items_from_invoice(invoice, {}, {"price_id": "pr_main", "ship_mgmt": "pr_main:e"})
        self.assertEqual(line["shipping_management"], "external")

    def test_a_renewal_with_nothing_to_match_records_nothing(self):
        two = {"currency": "usd", "lines": {"data": [
            {"amount": 2000, "quantity": 1, "price": {"id": "price_1", "product": "prod_1"}},
            {"amount": 500, "quantity": 1, "price": {"id": "price_2", "product": "prod_2"}}]}}
        for invoice, metadata in ((two, {"price_id": "pr_main", "ship_mgmt": "pr_main:e"}),
                                  ({"currency": "usd", "lines": {"data": two["lines"]["data"][:1]}}, {})):
            for line in order_line_items_from_invoice(invoice, {}, metadata):
                self.assertNotIn("shipping_management", line)

    def test_a_one_click_purchase_is_read_from_its_product_block(self):
        order = {"product": {"product_id": "bump", "name": "Bowl", "shipping_management": "external"}}
        [line] = fulfilment.resolve_order_lines(order, {})
        self.assertEqual(line["shipping_management"], "external")
        self.assertEqual(shipping_domain.packable_items([line], products()), [],
                         "sold as external, so it is not packed even though the product is now platform")


class TheOrderKeepsWhatItWasSoldWith(unittest.TestCase):
    """Editing a product afterwards must not change what an order needs."""

    def test_a_line_sold_as_platform_is_still_packed_after_the_product_goes_external(self):
        sold = dict(lines(("main", 1))[0], shipping_management="platform")
        now = external_products(("main",))
        now["main"]["fulfillment"].update(products()["main"]["fulfillment"], shipping_management="external")
        self.assertEqual(len(shipping_domain.packable_items([sold], now)), 1)
        self.assertEqual(scope.line_management(sold, now["main"]), "platform")

    def test_a_line_sold_as_external_is_still_not_packed_after_the_product_goes_platform(self):
        sold = dict(lines(("bump", 1))[0], shipping_management="external")
        self.assertEqual(shipping_domain.packable_items([sold], products()), [])
        self.assertEqual(fulfilment.product_gate([sold], products())["unmeasured"], [])

    def test_a_line_sold_as_platform_survives_the_product_being_marked_not_shipped(self):
        sold = dict(lines(("main", 1))[0], shipping_management="platform")
        now = products()
        now["main"]["fulfillment"] = dict(now["main"]["fulfillment"], requires_shipping=False)
        self.assertEqual(len(shipping_domain.packable_items([sold], now)), 1)


class HistoricalOrdersBehaveAsBefore(unittest.TestCase):
    """A line with no record is classified from the product as it is now -- exactly the old behaviour."""

    def test_it_reads_the_live_product(self):
        old = lines(("main", 1))[0]
        self.assertEqual(scope.line_management(old, products()["main"]), "platform")
        self.assertEqual(len(shipping_domain.packable_items([old], products())), 1)

    def test_a_download_line_is_still_skipped(self):
        self.assertEqual(shipping_domain.packable_items(lines(("ebook", 1)), products()), [])

    def test_a_line_whose_product_is_gone_is_still_packed(self):
        """Dropping it would silently shrink the parcel."""
        self.assertEqual(len(shipping_domain.packable_items(lines(("missing", 1)), {})), 1)

    def test_an_unrecognised_record_is_ignored_not_trusted(self):
        line = dict(lines(("ebook", 1))[0], shipping_management="none")
        self.assertEqual(scope.line_management(line, products()["ebook"]), scope.NONE)
        line = dict(lines(("main", 1))[0], shipping_management="dropship")
        self.assertEqual(scope.line_management(line, products()["main"]), "platform")


class StageOneAndTwoStillHold(unittest.TestCase):
    """The corrections this stage was built on top of."""

    def test_a_carrier_zone_with_no_quote_is_still_refused(self):
        with self.assertRaises(ShippingQuoteRequired) as raised:
            checkout(offer(bumps=()), products(), resolved(), config=LIVE_ZONE)
        self.assertNotIsInstance(raised.exception, ExternalShippingFallbackRequired)

    def test_unmeasured_goods_on_a_carrier_zone_no_longer_ship_free(self):
        """The one Stage 1-2 behaviour Stage 5 deliberately replaces (§9.12)."""
        from stripe_link.domain.shipping_quotes import ShippingMeasurementsRequired

        prods = products()
        prods["main"]["fulfillment"] = {"requires_shipping": True}
        with self.assertRaises(ShippingMeasurementsRequired):
            checkout(offer(bumps=()), prods, resolved(), config=LIVE_ZONE)

    def test_one_shipping_charge_with_the_add_ons_own_inside_it(self):
        grown, _ = apply_order_bumps(offer(), products(), resolved(), "pr_bump")
        built = checkout(offer(), products(), grown, config=FLAT_ZONE)
        self.assertEqual(shipping_amounts(built), ["749"])
        self.assertEqual(built["metadata[bump_postage_in_shipping]"], "1")

    def test_rates_that_differ_by_destination_still_refuse(self):
        differ = {"zones": [zone({"type": "flat", "amount": 700}),
                            zone({"type": "flat", "amount": 1299}, countries=("CA",))]}
        self.assertEqual(checkout_shipping(offer(bumps=()), differ, items=lines(("main", 1)),
                                           products_by_id=products())["needs"], "destination")
        named = checkout(offer(bumps=()), products(), resolved(), config=differ, ship_to_country="CA")
        self.assertEqual(shipping_amounts(named), ["1299"])


if __name__ == "__main__":
    unittest.main()
