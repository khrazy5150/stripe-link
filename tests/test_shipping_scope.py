"""Which lines of a sale are a parcel, and how many things each one is
(plans/SHIPPING_MANAGEMENT.md Stage 0).

Stage 0 changed no behaviour. These tests pin three things so the later stages have something to stand on:

1. the four "does it ship" questions, each answering exactly as its inline original did;
2. where those four DISAGREE, so unifying them later is a decision and not an accident;
3. how checkout counts units. Stage 0 pinned a KNOWN DEFECT there (a price that includes several units was
   charged and packed as one); the author approved the correction for Stage 1 on 2026-12-10, and that class
   now holds the corrected figures.
"""
import unittest

from handlers.checkout import _quote_parcels, apply_order_bumps, collect_shipping_for
from stripe_link.domain import fulfilment, order_bumps, returns
from stripe_link.domain import shipping as shipping_domain
from stripe_link.domain import shipping_scope as scope

from tests.test_order_bumps import build, offer, products, resolved, shipping_amounts


def product(product_type="physical", **fulfillment):
    doc = {"product_id": "p", "name": "Thing", "product_type": product_type}
    if fulfillment.pop("no_block", False):
        return doc
    doc["fulfillment"] = fulfillment
    return doc


def answers(doc):
    return (scope.never_ships(doc), scope.requires_shipping(doc), scope.is_physical(doc), scope.ships(doc))


class TheFourQuestions(unittest.TestCase):
    def test_a_physical_product_that_ships_is_yes_to_all(self):
        self.assertEqual(answers(product(requires_shipping=True)), (False, True, True, True))

    def test_a_download_is_no_to_all(self):
        self.assertEqual(answers(product("digital", requires_shipping=False)), (True, False, False, False))

    def test_every_dashboard_written_product_is_one_of_those_two(self):
        """The dashboard derives `requires_shipping` from the type, so for its products the four agree --
        with ONE exception it also writes: a physical lead-capture product (next class)."""
        for doc in (product(requires_shipping=True), product("digital", requires_shipping=False),
                    product("service", requires_shipping=False)):
            verdict = answers(doc)
            self.assertIn(verdict, ((False, True, True, True), (True, False, False, False)))

    def test_nothing_and_none_are_tolerated(self):
        for doc in (None, {}, {"fulfillment": None}, {"fulfillment": "x"}):
            self.assertEqual(answers(doc), (False, False, False, False), doc)


class WhereTheFourUsedToDisagree(unittest.TestCase):
    """Three product shapes were read differently by different parts of the system until Stage 3. They now
    have ONE answer each, by the approved precedence (plans/SHIPPING_MANAGEMENT.md §9.5): the type decides
    whether a product can ship, an explicit "no" wins within physical, and absent is not "no"."""

    def test_typed_physical_but_says_it_does_not_ship(self):
        """What the dashboard writes for a physical LEAD-CAPTURE product. Checkout used to collect an
        address for it; now nothing does."""
        doc = product(requires_shipping=False)
        self.assertEqual(answers(doc), (True, False, False, False))
        self.assertEqual(scope.classify(doc), scope.NONE)

    def test_says_it_ships_but_is_not_typed_physical(self):
        """A download has nothing to post, whatever its flag says. The packer and labels used to include it."""
        doc = product("digital", requires_shipping=True)
        self.assertEqual(answers(doc), (True, False, False, False))
        self.assertEqual(scope.classify(doc), scope.NONE)

    def test_typed_physical_with_no_answer_at_all(self):
        """Absent is not "no": it ships. The page composer used not to count it."""
        for doc in (product(no_block=True), product(), product(requires_shipping=None)):
            self.assertEqual(answers(doc), (False, True, True, True), doc)
            self.assertEqual(scope.classify(doc), scope.PLATFORM)

    def test_untyped_with_no_answer_is_still_packed(self):
        doc = {"product_id": "p"}
        self.assertFalse(scope.never_ships(doc), "the packer over-packs rather than leave it out")
        self.assertFalse(scope.ships(doc))


class EveryCallerAsksTheSharedModule(unittest.TestCase):
    """One behaviour per original call site, on the product that separates the four."""

    lead_capture = product(requires_shipping=False)                       # physical, does not ship
    untyped = {"product_id": "p", "name": "Thing",
               "fulfillment": {"requires_shipping": True,
                               "item_dimensions": {"length_in": 2, "width_in": 2, "height_in": 2,
                                                   "weight_lb": 1}}}

    def test_the_packer_skips_only_an_outright_no(self):
        lines = [{"product_id": "p", "quantity": 1}]
        self.assertEqual(shipping_domain.packable_items(lines, {"p": self.lead_capture}), [])
        self.assertEqual(len(shipping_domain.packable_items(lines, {"p": product(no_block=True)})), 1)
        self.assertEqual(len(shipping_domain.packable_items(lines, {"p": self.untyped})), 1)

    def test_the_label_gate_skips_only_an_outright_no(self):
        lines = [{"product_id": "p", "quantity": 1}]
        self.assertEqual(fulfilment.product_gate(lines, {"p": self.lead_capture})["unmeasured"], [])
        self.assertEqual(len(fulfilment.product_gate(lines, {"p": product()})["unmeasured"]), 1)

    def test_readiness_skips_only_an_outright_no(self):
        self.assertEqual(shipping_domain.unmeasured_products([self.lead_capture]),
                         shipping_domain.unmeasured_products([]))
        self.assertNotEqual(shipping_domain.unmeasured_products([product()]),
                            shipping_domain.unmeasured_products([]))

    def test_quotability_counts_every_product_that_ships(self):
        sized = {"zones": [{"destinations": [{"country": "US"}], "rule": {"type": "live"}}]}
        for doc in (product(), product(requires_shipping=True)):
            self.assertFalse(shipping_domain.shipping_is_quotable([doc], sized),
                             "an unmeasured shippable product on a size-priced zone cannot be quoted")
        self.assertTrue(shipping_domain.shipping_is_quotable([self.lead_capture], sized),
                        "nothing here ships, so there is nothing to fail to quote")

    def test_the_config_read_and_the_add_on_test_follow_the_classification(self):
        the_offer = {"items": [{"product_id": "p"}]}
        self.assertTrue(collect_shipping_for(the_offer, {"p": self.untyped}))
        self.assertTrue(order_bumps.ships_physical(self.untyped))
        for doc in (self.lead_capture, product("digital", requires_shipping=False),
                    product("digital", requires_shipping=True)):
            self.assertFalse(collect_shipping_for(the_offer, {"p": doc}), doc)
            self.assertFalse(order_bumps.ships_physical(doc), doc)

    def test_returns_ask_for_the_goods_unless_it_said_no(self):
        self.assertTrue(scope.never_ships(self.lead_capture))
        self.assertTrue(hasattr(returns, "shipping_scope"), "returns reads the shared module")


class PhysicalUnits(unittest.TestCase):
    def test_one_by_default(self):
        for line in (None, {}, {"quantity": None}, {"quantity": 0}, {"quantity": "x"}):
            self.assertEqual(scope.physical_units(line), 1, line)

    def test_the_buyers_quantity(self):
        self.assertEqual(scope.physical_units({"quantity": 3}), 3)

    def test_the_units_a_price_includes_on_an_order_line(self):
        self.assertEqual(scope.physical_units({"quantity": 1, "unit_quantity": 3}), 3)

    def test_the_units_a_price_includes_on_a_checkout_line(self):
        self.assertEqual(scope.physical_units({"quantity": 1, "price_quantity": 2}), 2)

    def test_both_multiply_once(self):
        """Two of the "3 Items" tier is six; three 2-packs is six."""
        self.assertEqual(scope.physical_units({"quantity": 2, "unit_quantity": 3}), 6)
        self.assertEqual(scope.physical_units({"quantity": 3, "price_quantity": 2}), 6)

    def test_a_line_carrying_both_names_for_it_is_not_squared(self):
        self.assertEqual(scope.physical_units({"quantity": 2, "unit_quantity": 3, "price_quantity": 3}), 6)

    def test_a_stored_decimal_counts(self):
        from decimal import Decimal

        self.assertEqual(scope.physical_units({"quantity": Decimal("2"), "unit_quantity": Decimal("3")}), 6)

    def test_the_label_side_already_counts_this_way(self):
        order = {"line_items": [{"product_id": "main", "quantity": 2, "unit_quantity": 3}]}
        lines = fulfilment.resolve_order_lines(order, {"main": products()["main"]})
        self.assertEqual(lines[0]["quantity"], 6)

    def test_a_single_unit_order_line_is_left_alone(self):
        order = {"line_items": [{"product_id": "main", "quantity": 4}]}
        lines = fulfilment.resolve_order_lines(order, {"main": products()["main"]})
        self.assertEqual(lines[0]["quantity"], 4)


PER_ITEM = {"options": [{"label": "Standard", "amount": 299, "kind": "per_item"}]}


def main_line(quantity=1, includes=None):
    out = resolved()
    out["items"][0].update(quantity=quantity, line_amount=2000 * quantity)
    out["subtotal"] = 2000 * quantity
    if includes:
        out["items"][0]["price_quantity"] = includes
    return out


def with_pack(size):
    prods = products()
    prods["bump"]["prices"][0]["quantity"] = size
    return prods


class HowCheckoutCountsUnits(unittest.TestCase):
    """Stage 1 (approved 2026-12-10): the things to post are the buyer's quantity TIMES the units the price
    includes, multiplied once. Stage 0 pinned the defect here -- a "3 Items" tier and a 2-pack add-on were
    charged and packed as one thing while the label side packed them all. These are the corrected figures.
    """

    def per_item(self, the_resolved, *, raw=None, prods=None):
        the_offer = offer(shipping=PER_ITEM)
        prods = prods or products()
        if raw:
            the_resolved, _ = apply_order_bumps(the_offer, prods, the_resolved, raw)
        return shipping_amounts(build(the_offer, the_resolved))

    @staticmethod
    def parcels(the_resolved, prods=None):
        """No box catalogue, so the packer answers one parcel per unit: the count IS the unit count."""
        return len(_quote_parcels(scope.shipping_lines(the_resolved["items"]), prods or products(), {}))

    def test_the_buyers_quantity_is_counted(self):
        self.assertEqual(self.per_item(main_line()), ["299"])
        self.assertEqual(self.per_item(main_line(3)), ["897"])

    def test_an_add_ons_quantity_is_counted(self):
        self.assertEqual(self.per_item(main_line(), raw="pr_bump"), ["598"])
        self.assertEqual(self.per_item(main_line(), raw="pr_bump:3"), ["1196"])

    def test_a_three_item_tier_is_three_things(self):
        self.assertEqual(self.per_item(main_line(1, includes=3)), ["897"])

    def test_two_of_a_three_item_tier_is_six_things(self):
        self.assertEqual(self.per_item(main_line(2, includes=3)), ["1794"])

    def test_a_two_pack_add_on_is_two_things(self):
        self.assertEqual(self.per_item(main_line(), raw="pr_bump", prods=with_pack(2)), ["897"])
        self.assertEqual(self.per_item(main_line(), raw="pr_bump:3", prods=with_pack(2)), ["2093"])

    def test_a_tier_and_a_pack_together(self):
        """Two "3 Items" tiers and three 2-packs: six and six."""
        self.assertEqual(
            self.per_item(main_line(2, includes=3), raw="pr_bump:3", prods=with_pack(2)), [str(299 * 12)])

    def test_the_parcel_holds_the_same_things(self):
        self.assertEqual(self.parcels(main_line(3)), 3)
        self.assertEqual(self.parcels(main_line(1, includes=3)), 3)
        self.assertEqual(self.parcels(main_line(2, includes=3)), 6)
        grown, _ = apply_order_bumps(offer(), with_pack(2), main_line(), "pr_bump:3")
        self.assertEqual(self.parcels(grown, with_pack(2)), 7)                  # one bed + six bowls

    def test_an_add_ons_own_shipping_charge_is_per_line_taken_not_per_thing(self):
        """The merchant set the charge on the PRICE, and a 2-pack is one price: three taken is three
        charges, not six. The correction above must not multiply this."""
        the_offer = offer()
        grown, _ = apply_order_bumps(the_offer, with_pack(2), main_line(), "pr_bump:3")
        built = build(the_offer, grown)
        self.assertEqual(built["metadata[bump_postage_total]"], str(49 * 3))

    def test_what_stripe_is_asked_to_sell_does_not_change(self):
        """Shipping-only: the line items still carry the buyer's quantities and the prices' own amounts."""
        the_offer = offer(shipping=PER_ITEM)
        grown, _ = apply_order_bumps(the_offer, with_pack(2), main_line(2, includes=3), "pr_bump:3")
        built = build(the_offer, grown)
        self.assertEqual(built["line_items[0][quantity]"], "2")
        self.assertEqual(built["line_items[1][quantity]"], "3")


if __name__ == "__main__":
    unittest.main()
