"""No measurements, no price -- and, since Shipping Management Stage 5, no sale either.

The packer half of this file is unchanged. The buyer half used to assert that an unmeasured product on a
carrier-rated or box-priced zone ships FREE (P0a); the author replaced that on 2026-12-10: missing
measurements are incomplete configuration, not intentional free shipping (plans/SHIPPING_MANAGEMENT.md
§9.12). The quote now says so and holds Buy; checkout refuses.

plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P0a. The calculator did not invent a parcel from nothing -- which
was worse, because the result looked legitimate. `shipping_packing`'s `declared` strategy fired as a SILENT
fallback whenever item dimensions were missing, reading `fulfillment.dimensions` even with `ships_alone`
unchecked. Dev data carried the identical 10x8x4 @ 1 lb on a paint set, a shaker bottle and whey protein,
and a real buyer was quoted and charged $6.57 rated from it.
"""
import json
import unittest

import handlers.checkout as checkout_module
from handlers.checkout import shipping_quote
from stripe_link.domain.shipping import packable_items
from stripe_link.domain.shipping_packing import pack

BOXES = [{"name": "Small", "length": 6, "width": 4, "height": 4, "empty_weight": 0.15}]
DECLARED = {"length_in": 10.0, "width_in": 8.0, "height_in": 4.0}


def product(**fulfillment):
    return {"product_id": "p1", "name": "Thing", "product_type": "physical",
            "fulfillment": {"requires_shipping": True, **fulfillment},
            "prices": [{"price_id": "pr1", "unit_amount": 2000, "currency": "usd"}]}


def parcels_for(prod):
    return pack(packable_items([{"product_id": "p1", "quantity": 1}], {"p1": prod}), BOXES)


class ThePackerRefusesToGuessTests(unittest.TestCase):
    def test_a_leftover_declared_box_no_longer_becomes_a_priced_parcel(self):
        self.assertEqual(parcels_for(product(weight_lb=1.0, dimensions=DECLARED)), [])

    def test_a_declared_box_still_works_when_the_tenant_SAID_ships_alone(self):
        parcels = parcels_for(product(weight_lb=1.0, dimensions=DECLARED, ships_alone=True))
        self.assertEqual(parcels[0]["strategy"], "declared")

    def test_a_measured_item_still_packs(self):
        parcels = parcels_for(product(
            weight_lb=1.0, item_dimensions={"length_in": 3.3, "width_in": 5, "height_in": 1.8,
                                            "weight_lb": 2.5}))
        self.assertEqual(parcels[0]["strategy"], "packed")

    def test_the_items_own_size_beats_a_declared_box_when_both_exist(self):
        # The inversion, in the only direction that is correct.
        parcels = parcels_for(product(
            weight_lb=1.0, dimensions={"length_in": 24, "width_in": 24, "height_in": 24},
            item_dimensions={"length_in": 3.3, "width_in": 5, "height_in": 1.8, "weight_lb": 2.5}))
        self.assertLess(parcels[0]["length"], 24)

    def test_nothing_at_all_yields_nothing(self):
        self.assertEqual(parcels_for(product()), [])


class Repo:
    def __init__(self, docs):
        self.docs = docs

    def get(self, tenant, doc_id=None):
        return self.docs.get(doc_id or tenant)


class Cipher:
    def decrypt(self, ref, **_kwargs):
        return "mock_key"


OFFER = {"offer_id": "o1", "tenant_id": "t1", "items": [{"product_id": "p1", "price_id": "pr1"}]}
LIVE_CONFIG = {
    "boxes": BOXES,
    "ship_from_address": {"postal_code": "80301", "country": "US", "city": "Denver", "state": "CO"},
    "provider": {"name": "mock", "api_key_ref": "ref_1"},
    "enabled_services": [{"service_token": "usps_ground", "label": "Ground"}],
    "zones": [{"destinations": [{"country": "US"}], "rule": {"type": "live"}}],
}
BY_BOX_CONFIG = dict(LIVE_CONFIG, zones=[
    {"destinations": [{"country": "US"}], "rule": {"type": "flat_rate_box"}}])


class TheBuyerSeesFreeNotAnErrorTests(unittest.TestCase):
    """A buyer cannot act on a measurement they have never heard of. Showing them an error over it costs
    the tenant the sale for no possible benefit."""

    def setUp(self):
        self._real = checkout_module._tenant_shipping_config
        self.config = dict(LIVE_CONFIG)
        checkout_module._tenant_shipping_config = lambda tenant_id: self.config
        self.product = product(weight_lb=1.0, dimensions=DECLARED)

    def tearDown(self):
        checkout_module._tenant_shipping_config = self._real

    def quote(self, postal_code="80202"):
        return json.loads(shipping_quote(
            tenant_id="t1", offer_id="o1", product_id="p1", price_id="pr1", quantity="1",
            country="US", postal_code=postal_code, region="CO", mode="test",
            offers_repo=Repo({"o1": OFFER}), products_repo=Repo({"p1": self.product}),
            quotes_repo=None, secret_cipher=Cipher())["body"])

    def test_a_live_zone_with_unmeasured_goods_is_not_priced_and_not_free(self):
        body = self.quote()
        self.assertEqual((body["needs"], body["options"], body["mode"]), ("measurements", [], "charged"))
        self.assertTrue(body["quote_required"], "the page holds Buy")
        self.assertTrue(body["unmeasured"])

    def test_no_carrier_is_blamed_for_it(self):
        # Not `needs: carrier` + `rate_error`: that draws a retry button for something retrying cannot fix.
        body = self.quote()
        self.assertNotIn("rate_error", body)
        self.assertNotIn("quote_id", body)

    def test_a_by_box_zone_behaves_the_same_way(self):
        self.config = dict(BY_BOX_CONFIG)
        body = self.quote()
        self.assertEqual((body["needs"], body["options"]), ("measurements", []))

    def test_a_missing_postcode_changes_nothing_because_no_postcode_would_help(self):
        self.assertEqual(self.quote(postal_code="")["needs"], "measurements")

    def test_free_and_flat_zones_never_needed_a_size_and_still_do_not(self):
        for rule, amount in (({"type": "free"}, 0), ({"type": "flat", "amount": 700}, 700),
                             ({"type": "per_item", "amount": 299}, 299)):
            self.config = dict(LIVE_CONFIG, zones=[{"destinations": [{"country": "US"}], "rule": rule}])
            body = self.quote()
            self.assertEqual((body["needs"], body["options"][0]["amount"]), ("", amount), rule)
            self.assertFalse(body.get("quote_required"), rule)

    def test_a_measured_product_is_still_charged(self):
        self.product = product(weight_lb=1.0,
                               item_dimensions={"length_in": 3.3, "width_in": 5, "height_in": 1.8,
                                                "weight_lb": 2.5})
        body = self.quote()
        self.assertEqual(body["mode"], "charged")
        self.assertGreater(body["options"][0]["amount"], 0)
        self.assertNotIn("unmeasured", body)

    def test_an_unconnected_carrier_goes_quiet_rather_than_loud(self):
        # The distinction that makes P0a a refinement rather than a reversal: ours and transient stays
        # loud; theirs and structural goes quiet.
        #
        # This test stated that principle and then contradicted it: `no_provider` is theirs and
        # structural -- a carrier nobody connected -- yet it asserted the loud answer. It now asserts the
        # quiet one (2026-10-06). `mode` is still never "free": the page hides the section and posts for
        # nothing, but nowhere does it PROMISE free shipping, which is a different claim.
        self.product = product(weight_lb=1.0,
                               item_dimensions={"length_in": 3.3, "width_in": 5, "height_in": 1.8,
                                                "weight_lb": 2.5})
        self.config = dict(LIVE_CONFIG, provider={"name": "mock", "api_key_ref": ""})
        body = self.quote()
        self.assertEqual(body["needs"], "setup")
        self.assertEqual(body["rate_error"], "no_provider")
        self.assertNotEqual(body["mode"], "free")

    def test_a_missing_postcode_is_still_a_question_not_free_shipping(self):
        self.product = product(weight_lb=1.0, item_dimensions={"length_in": 3.3, "width_in": 5,
                                                               "height_in": 1.8, "weight_lb": 2.5})
        body = self.quote(postal_code="")
        self.assertEqual(body["needs"], "postal_code")
        self.assertNotEqual(body["mode"], "free")
