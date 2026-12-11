"""More than one of an add-on (2026-12-10).

A buyer of three water bottles may want three clips. The merchant decides per order_bump price
(`allow_multiple`, on unless set false): a loss leader is sold one per order, a matching accessory several.
The page reveals a quantity stepper only after the add-on is ticked and only where several are allowed; the
request names `price_id:quantity`; the server re-validates both against our records.
"""
import copy
import json
import re
import unittest
from pathlib import Path

from handlers.checkout import apply_order_bumps
from stripe_link.domain import order_bumps
from stripe_link.domain.documents import DocumentValidationError, validate_product_document
from stripe_link.domain.order_bumps import BumpUnavailable
from stripe_link.runtime import html as html_runtime
from stripe_link.runtime.html import render_minicart, render_order_addons, render_order_addons_script
from stripe_link.runtime.upsell_pages import synthesize_extras_page

from tests.test_order_bumps import build, offer, postage_line, products, resolved

ROOT = Path(__file__).resolve().parents[1]


def products_with(**price):
    prods = products()
    prods["bump"]["prices"][0].update(price)
    return prods


class TheRequest(unittest.TestCase):
    def test_a_quantity_rides_on_the_id(self):
        self.assertEqual(order_bumps.requested("a:3,b"), [("a", 3), ("b", 1)])
        self.assertEqual(order_bumps.requested(["a:2"]), [("a", 2)])

    def test_a_bare_id_is_one_as_every_older_page_sends(self):
        self.assertEqual(order_bumps.requested("a"), [("a", 1)])
        self.assertEqual(order_bumps.requested_ids("a:3,b"), ["a", "b"])

    def test_a_repeat_keeps_the_first(self):
        self.assertEqual(order_bumps.requested("a:2,a:5"), [("a", 2)])

    def test_a_bad_quantity_is_refused_not_rounded(self):
        for raw in ("a:0", "a:-1", "a:x", "a:", f"a:{order_bumps.MAX_BUMP_QUANTITY + 1}", "a:1.5"):
            with self.subTest(raw=raw), self.assertRaises(BumpUnavailable):
                order_bumps.requested(raw)


class Resolving(unittest.TestCase):
    def test_several_are_priced_as_several(self):
        grown, fee_base = apply_order_bumps(offer(), products(), resolved(), "pr_bump:3")
        bump = grown["items"][-1]
        self.assertEqual((bump["quantity"], bump["line_amount"]), (3, 953 * 3))
        self.assertEqual(fee_base["subtotal"], 2000 + 953 * 3, "the platform fee covers every unit")

    def test_the_prices_own_quantity_is_not_the_buyers(self):
        """TWO DIFFERENT NUMBERS. A price's `quantity` is how many units that price INCLUDES (a 2-pack);
        the buyer's quantity is how many of that price they take. Three 2-packs are three lines of the
        pack's price, and neither number rewrites the other."""
        grown, _ = apply_order_bumps(offer(), products_with(quantity=2), resolved(), "pr_bump:3")
        bump = grown["items"][-1]
        self.assertEqual((bump["quantity"], bump["price_quantity"]), (3, 2))
        self.assertEqual(bump["line_amount"], 953 * 3, "the pack price is charged per pack taken")
        one, _ = apply_order_bumps(offer(), products_with(quantity=2), resolved(), "pr_bump")
        self.assertEqual((one["items"][-1]["quantity"], one["items"][-1]["price_quantity"]), (1, 2))

    def test_allowed_unless_the_merchant_turned_it_off(self):
        self.assertTrue(order_bumps.allows_multiple({}))
        self.assertTrue(order_bumps.allows_multiple({"allow_multiple": True}))
        self.assertFalse(order_bumps.allows_multiple({"allow_multiple": False}))

    def test_one_per_order_refuses_more_than_one(self):
        with self.assertRaises(BumpUnavailable):
            apply_order_bumps(offer(), products_with(allow_multiple=False), resolved(), "pr_bump:2")
        grown, _ = apply_order_bumps(offer(), products_with(allow_multiple=False), resolved(), "pr_bump")
        self.assertEqual(grown["items"][-1]["quantity"], 1)


class ThePayload(unittest.TestCase):
    def test_stripe_gets_the_quantity_and_postage_per_unit(self):
        grown, _ = apply_order_bumps(offer(), products(), resolved(), "pr_bump:3")
        built = build(offer(), grown)
        self.assertEqual(built["line_items[1][quantity]"], "3")
        self.assertEqual(built["line_items[1][price_data][unit_amount]"], "953")
        # One Shipping charge: the flat $7.00 and three add-ons' own shipping, in the option, not beside it.
        self.assertIsNone(postage_line(built))
        self.assertEqual(built["shipping_options[0][shipping_rate_data][fixed_amount][amount]"], str(700 + 49 * 3))
        self.assertEqual(built["metadata[bump_postage]"], "pr_bump:49")
        self.assertEqual(built["metadata[bump_postage_total]"], str(49 * 3))
        self.assertEqual(built["metadata[bump_postage_in_shipping]"], "1")


class TheExpectedFee(unittest.TestCase):
    """The webhook prices the fee it EXPECTED from the session's metadata alone. The per-unit postage stamp
    left two of three clips' postage inside the fee base: expected 405, collected 390 (dev, 2026-12-10)."""

    def breakdown(self, **metadata):
        from handlers.stripe_webhook import fee_breakdown_from_session
        return fee_breakdown_from_session(
            {"amount_total": 8250, "currency": "usd", "mode": "payment",
             "metadata": {"product_type": "physical", "tenant_plan": "free", **metadata}},
            lambda: {})

    def test_every_units_postage_is_outside_the_fee(self):
        three = self.breakdown(bump_postage="pr_bump:150", bump_postage_total="450")
        merchandise_only = self.breakdown()
        self.assertLess(three["platform_fee"], merchandise_only["platform_fee"])
        one = self.breakdown(bump_postage="pr_bump:150", bump_postage_total="150")
        self.assertLess(three["platform_fee"], one["platform_fee"])

    def test_an_older_session_without_the_total_reads_its_single_unit(self):
        self.assertEqual(self.breakdown(bump_postage="pr_bump:150"),
                         self.breakdown(bump_postage="pr_bump:150", bump_postage_total="150"))

    def test_checkout_stamps_the_total(self):
        grown, _ = apply_order_bumps(offer(), products(), resolved(), "pr_bump:3")
        self.assertEqual(build(offer(), grown)["metadata[bump_postage_total]"], str(49 * 3))


class Validation(unittest.TestCase):
    def product(self, **price):
        product = json.loads((ROOT / "schemas" / "examples" / "product-creatine-gummies.json").read_text())
        extra = copy.deepcopy(product["prices"][0])
        extra.update(price_id="price_bump_multi", **price)
        product["prices"].append(extra)
        return product

    def test_a_bump_may_be_sold_singly(self):
        validate_product_document(self.product(context="order_bump", allow_multiple=False))

    def test_only_a_bump_carries_it(self):
        with self.assertRaises(DocumentValidationError):
            validate_product_document(self.product(context="standard", allow_multiple=False))

    def test_it_is_a_boolean(self):
        with self.assertRaises(DocumentValidationError):
            validate_product_document(self.product(context="order_bump", allow_multiple="no"))


def coffee():
    load = lambda name: json.loads((ROOT / "schemas" / "examples" / name).read_text())
    the_offer = load("offer-simple-coffee.json")
    the_offer["funnel"] = {"order_bumps": [{"product_id": "prod_bowl", "price_id": "pr_bowl"}]}
    return the_offer, load("product-simple-coffee.json")


def bowl(**price):
    return {"schema_version": "2026-05-29", "document_type": "product", "tenant_id": "tenant_demo",
            "product_id": "prod_bowl", "name": "Puppy Dog Bowl", "product_type": "physical", "status": "active",
            "stripe_mode": "test", "images": [], "description": "Non-slip bowl.",
            "prices": [{"price_id": "pr_bowl", "unit_amount": 600, "currency": "usd", "context": "order_bump",
                        "compare_at_unit_amount": 900, "shipping_surcharge": 150, **price}]}


class TheDrawer(unittest.TestCase):
    def render(self, **price):
        the_offer, coffee_product = coffee()
        return render_minicart(the_offer, {"prod_simple_coffee": coffee_product, "prod_bowl": bowl(**price)})

    def tearDown(self):
        html_runtime._RENDER_ADDONS.clear()

    def test_a_stepper_waits_under_the_add_on_until_it_is_ticked(self):
        html = self.render()
        self.assertIn('class="sl-addon-qty" data-qty-for="pr_bowl" data-qty="1" hidden>', html)
        self.assertIn("Add-on subtotal", html)
        self.assertIn('aria-label="One more Puppy Dog Bowl"', html)

    def test_no_stepper_when_sold_one_per_order(self):
        self.assertNotIn("data-qty-for", self.render(allow_multiple=False))

    def test_the_totals_split_merchandise_from_postage(self):
        html = self.render()
        self.assertIn("Merchandise subtotal", html)
        self.assertIn("Additional shipping", html)

    def test_the_script_sends_quantities_and_counts_every_unit(self):
        self.render()
        js = render_order_addons_script()
        self.assertIn("return n > 1 ? b.value + ':' + n : b.value;", js)
        self.assertIn("(parseInt(row.dataset.addonAmount, 10) || 0) * qtyOf(b)", js)
        self.assertIn("(parseInt(row.dataset.addonPostageAmount, 10) || 0) * qtyOf(b)", js)
        self.assertIn(f"var MAX = {order_bumps.MAX_BUMP_QUANTITY};", js)
        # Unticking resets, so the next tick starts at one.
        self.assertIn("if (!b.checked) q.dataset.qty = '1';", js)

    def test_a_destination_change_never_re_fires_the_add_ons_event(self):
        """`sl:addons-changed` re-quotes shipping, and a quote announces the destination: that would loop."""
        self.render()
        js = render_order_addons_script()
        self.assertIn("document.addEventListener('sl:ship-to-changed', notes);", js)
        self.assertNotIn("document.addEventListener('sl:ship-to-changed', changed);", js)


class TheExtrasStep(unittest.TestCase):
    def page(self, **price):
        the_offer, coffee_product = coffee()
        page = {"page_id": "page_1", "tenant_id": "tenant_demo", "offer_id": the_offer["offer_id"],
                "stripe_mode": "test", "sections": [], "theme": {}}
        extras_page, extras_offer = synthesize_extras_page(
            source_page=page, source_offer=the_offer,
            products_by_id={"prod_simple_coffee": coffee_product, "prod_bowl": bowl(**price)},
            shipping_config={})
        return extras_page["sections"][0]

    def test_the_card_carries_the_merchants_choice(self):
        self.assertTrue(self.page()["cards"][0]["allow_multiple"])
        self.assertFalse(self.page(allow_multiple=False)["cards"][0]["allow_multiple"])

    def test_the_card_gets_a_hidden_stepper_only_when_allowed(self):
        section = self.page()
        html = html_runtime.render_order_extras(section, {"tenant_id": "t"}, "https://x/checkout")
        self.assertIn('class="sl-extra-qty" data-qty-for="pr_bowl" data-qty="1" hidden>', html)
        single = html_runtime.render_order_extras(self.page(allow_multiple=False), {"tenant_id": "t"},
                                                  "https://x/checkout")
        self.assertNotIn("class=\"sl-extra-qty\"", single)

    def test_the_script_sends_and_totals_the_quantity(self):
        js = html_runtime.render_order_extras_script()
        self.assertIn("return n > 1 ? card.dataset.priceId + ':' + n : card.dataset.priceId;", js)
        self.assertIn("total += (parseInt(card.dataset.amount, 10) || 0) * qtyOf(card);", js)
        self.assertIn("(parseInt(card.dataset.postage, 10) || 0) * qtyOf(card)", js)

    def test_the_stepper_never_toggles_the_card(self):
        """The card is a label; a click anywhere in its stepper must not tick or untick it."""
        js = html_runtime.render_order_extras_script()
        self.assertIn("b.addEventListener('click', function(event){ event.preventDefault(); });", js)
        self.assertIn("event.preventDefault(); event.stopPropagation();", js)


class TheDashboard(unittest.TestCase):
    def test_the_option_is_on_by_default_and_only_false_is_stored(self):
        form = (ROOT / "dashboard/src/utils/priceForm.js").read_text()
        store = (ROOT / "dashboard/src/stores/pricing.js").read_text()
        card = (ROOT / "dashboard/src/components/shared/PricingCard.vue").read_text()
        self.assertIn("allow_multiple: true,", form)
        self.assertIn("allow_multiple: price.allow_multiple !== false,", form)
        self.assertRegex(store, r'price\.context === "order_bump" && priceForm\.allow_multiple === false\) '
                                r'price\.allow_multiple = false')
        self.assertIn("Allow multiple quantities", card)
        self.assertRegex(card, re.compile(r'v-if="price\.context === \'order_bump\'"[^>]*>\s*'
                                          r'<input v-model="price\.allow_multiple"'))


if __name__ == "__main__":
    unittest.main()
