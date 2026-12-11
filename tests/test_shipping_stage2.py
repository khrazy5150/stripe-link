"""Shipping Management, Stage 2 (plans/SHIPPING_MANAGEMENT.md §6): one Shipping charge.

1. ONE-TIME CHECKOUT. The add-ons' own shipping charge joins the shipping option the buyer chooses, so they
   read one "Shipping" figure. Internally the two amounts stay apart: the order records the method's own rate
   (`shipping_amount`) and the additional part (`bump_shipping_amount`) exactly as before.
2. SUBSCRIPTION CHECKOUT. No shipping option exists to join, so it stays a one-time line: "One-time shipping".
3. THE FEE. Shipping is outside the platform fee. Now that Stripe's shipping amount already holds the
   additional part, the expected fee must not subtract it twice.
4. DESTINATION-DEPENDENT RATES. When the tenant's rates differ by country and no country is known, the sale
   is refused rather than opened with no shipping charge. Explicit free shipping and rates that are the same
   everywhere are untouched.
"""
import unittest

from handlers.checkout import apply_order_bumps, shipping_quote_required_response
from handlers.stripe_webhook import (additional_shipping_in_rate, additional_shipping_total,
                                     fee_breakdown_from_session, order_record_from_session)
from stripe_link.domain.ledger import sale_entry_from_order, sale_lines
from stripe_link.domain.receipting.model import checkout_payment
from stripe_link.domain.shipping_charges import checkout_shipping, with_additional_shipping
from stripe_link.domain.shipping_quotes import ShippingQuoteRequired, quote_requirement

from tests.test_order_bumps import (B1_LINES, FLAT_ZONE, ITEMIZED_LINES, LIVE_ZONE, Cipher, Store, b1_session,
                                    build, offer, postage_line, products, resolved, shipping_amounts, with_bump)
from tests.test_shipping_stage1 import quote, tiered_offer, tiered_products

TWO_METHODS = {"options": [{"label": "Ground", "amount": 500}, {"label": "Express", "amount": 1500}]}
FREE_ZONE = {"zones": [{"destinations": [{"country": "US"}], "rule": {"type": "free"}}]}
US_CA_DIFFER = {"zones": [{"destinations": [{"country": "US"}], "rule": {"type": "flat", "amount": 700}},
                          {"destinations": [{"country": "CA"}], "rule": {"type": "flat", "amount": 1299}}]}
US_CA_AGREE = {"zones": [{"destinations": [{"country": "US"}], "rule": {"type": "flat", "amount": 700}},
                         {"destinations": [{"country": "CA"}], "rule": {"type": "flat", "amount": 700}}]}
US_FLAT_CA_FREE = {"zones": [{"destinations": [{"country": "US"}], "rule": {"type": "flat", "amount": 700}},
                             {"destinations": [{"country": "CA"}], "rule": {"type": "free"}}]}


def names(built):
    return [v for k, v in sorted(built.items()) if k.endswith("[shipping_rate_data][display_name]")]


def line_names(built):
    return [v for k, v in sorted(built.items()) if k.endswith("[price_data][product_data][name]")]


class TheOptionsRiseTogether(unittest.TestCase):
    """`with_additional_shipping`: pure, and the only place the two amounts are joined."""

    def test_nothing_additional_changes_nothing(self):
        options = [{"label": "Ground", "amount": 500}]
        self.assertEqual(with_additional_shipping(options, 0), options)
        self.assertEqual(with_additional_shipping(options, None), options)
        self.assertEqual(with_additional_shipping([], 0), [])

    def test_every_option_rises_by_the_same_amount_and_keeps_its_name(self):
        out = with_additional_shipping([{"label": "Ground", "amount": 500}, {"label": "Express", "amount": 1500}], 299)
        self.assertEqual([(o["label"], o["amount"], o["base_amount"]) for o in out],
                         [("Ground", 799, 500), ("Express", 1799, 1500)])

    def test_the_callers_options_are_not_touched(self):
        options = [{"label": "Ground", "amount": 500}]
        with_additional_shipping(options, 299)
        self.assertEqual(options, [{"label": "Ground", "amount": 500}])

    def test_a_free_method_is_no_longer_called_free(self):
        [out] = with_additional_shipping([{"label": "Free shipping", "amount": 0}], 300)
        self.assertEqual((out["label"], out["amount"], out["base_amount"]), ("Shipping", 300, 0))

    def test_with_no_method_at_all_the_additional_is_the_shipping(self):
        [out] = with_additional_shipping([], 300)
        self.assertEqual((out["label"], out["amount"], out["base_amount"]), ("Shipping", 300, 0))

    def test_a_negative_or_unreadable_amount_adds_nothing(self):
        options = [{"label": "Ground", "amount": 500}]
        self.assertEqual(with_additional_shipping(options, -5), options)
        self.assertEqual(with_additional_shipping(options, "x"), options)


class OneShippingChargeAtCheckout(unittest.TestCase):
    def test_a_flat_rate_and_the_add_ons_own_charge_are_one_figure(self):
        grown, _ = with_bump()
        built = build(offer(), grown)
        self.assertEqual(shipping_amounts(built), ["749"])
        self.assertEqual(names(built), ["Shipping"])
        self.assertIsNone(postage_line(built))
        self.assertEqual(line_names(built), ["Dog Bed", "Puppy Dog Bowl"])

    def test_quantities_multiply_the_additional_part(self):
        grown, _ = apply_order_bumps(offer(), products(), resolved(), "pr_bump:3")
        built = build(offer(), grown)
        self.assertEqual(shipping_amounts(built), [str(700 + 49 * 3)])
        self.assertEqual(built["metadata[bump_postage_total]"], str(49 * 3))

    def test_several_methods_each_rise_by_it(self):
        the_offer = offer(shipping=TWO_METHODS)
        grown, _ = with_bump(the_offer)
        built = build(the_offer, grown)
        self.assertEqual(shipping_amounts(built), ["549", "1549"])
        self.assertEqual(names(built), ["Ground", "Express"])

    def test_free_shipping_does_not_waive_the_add_ons_own_charge(self):
        grown, _ = with_bump()
        built = build(offer(), grown, config=FREE_ZONE)
        self.assertEqual(shipping_amounts(built), ["49"])
        self.assertEqual(names(built), ["Shipping"])

    def test_free_shipping_without_an_add_on_is_still_free(self):
        built = build(offer(), resolved(), config=FREE_ZONE)
        self.assertEqual(shipping_amounts(built), ["0"])
        self.assertNotIn("metadata[bump_postage_total]", built)

    def test_a_sale_without_add_ons_is_untouched(self):
        built = build(offer(), resolved())
        self.assertEqual(shipping_amounts(built), ["700"])
        for key in ("metadata[bump_postage]", "metadata[bump_postage_total]", "metadata[bump_postage_in_shipping]",
                    "metadata[bump_postage_line]"):
            self.assertNotIn(key, built)

    def test_a_method_that_already_accounts_for_the_add_on_gets_nothing_added(self):
        """A carrier quote that held the add-on: the rate IS the shipping, and nothing is stamped."""
        store = Store()
        _, body = quote(offer(), products(), bumps="pr_bump", config=LIVE_ZONE, store=store)
        grown, _ = with_bump()
        built = build(offer(), grown, config=LIVE_ZONE, shipping_quote_id=body["quote_id"],
                      shipping_service=body["options"][0]["service_token"], quotes_repo=store,
                      ship_to_country="US", secret_cipher=Cipher())
        self.assertEqual(shipping_amounts(built), [str(body["options"][0]["amount"])])
        self.assertIsNone(postage_line(built))
        self.assertNotIn("metadata[bump_postage_total]", built)

    def test_the_two_amounts_stay_apart_in_what_is_stamped(self):
        grown, _ = with_bump()
        built = build(offer(), grown)
        self.assertEqual(built["metadata[bump_postage]"], "pr_bump:49")
        self.assertEqual(built["metadata[bump_postage_total]"], "49")
        self.assertEqual(built["metadata[bump_postage_in_shipping]"], "1")
        self.assertNotIn("metadata[bump_postage_line]", built)

    def test_it_is_classified_as_shipping_for_tax(self):
        grown, _ = with_bump()
        built = build(offer(), grown, config={})
        self.assertEqual(built["shipping_options[0][shipping_rate_data][tax_code]"], "txcd_92010001")

    def test_stripe_is_sold_the_same_goods_at_the_same_prices(self):
        grown, _ = with_bump()
        built = build(offer(), grown)
        self.assertEqual(built["line_items[0][price_data][unit_amount]"]
                         if "line_items[0][price_data][unit_amount]" in built else "2000", "2000")
        self.assertEqual(built["line_items[1][price_data][unit_amount]"], "953")
        self.assertEqual(built["line_items[1][quantity]"], "1")

    def test_the_platform_fee_is_the_same_wherever_the_shipping_is_shown(self):
        """The fee is on merchandise. A subscription keeps the line and a one-time sale folds it in; the
        one-time fee must be what it was with no add-on shipping at all."""
        prods = products()
        prods["bump"]["prices"][0]["shipping_surcharge"] = 0
        from handlers.checkout import build_checkout_payload

        grown, fee_base = with_bump()
        with_charge = build(offer(), grown, fee_resolved=fee_base) if False else build(offer(), grown)
        plain_grown, _ = apply_order_bumps(offer(), prods, resolved(), "pr_bump")
        without_charge = build_checkout_payload(
            tenant_id="t1", offer=offer(), products_by_id=prods, resolved=plain_grown,
            success_url="https://x/s", cancel_url="https://x/c", shipping_config=FLAT_ZONE)
        self.assertEqual(with_charge.get("payment_intent_data[application_fee_amount]"),
                         without_charge.get("payment_intent_data[application_fee_amount]"))

    def test_multi_unit_prices_still_count_things(self):
        """Stage 1 is intact under the folded charge: per-item counts things, the add-on's own charge counts
        prices taken, and here the per-item rate already accounts for the add-on so nothing is added."""
        per_item = {"options": [{"label": "Standard", "amount": 299, "kind": "per_item"}]}
        the_offer, prods = tiered_offer(shipping=per_item), tiered_products(2)
        base = resolved()
        base["items"][0].update(price_id="pr_three", price_quantity=3, unit_amount=5000, line_amount=5000)
        base["subtotal"] = 5000
        grown, _ = apply_order_bumps(the_offer, prods, base, "pr_bump:3")
        from handlers.checkout import build_checkout_payload

        built = build_checkout_payload(tenant_id="t1", offer=the_offer, products_by_id=prods, resolved=grown,
                                       success_url="https://x/s", cancel_url="https://x/c",
                                       shipping_config=FLAT_ZONE)
        self.assertEqual(shipping_amounts(built), [str(299 * 9)])
        self.assertNotIn("metadata[bump_postage_total]", built)
        self.assertEqual(built["metadata[physical_units]"], "pr_bump:2,pr_three:3")


class ASubscriptionKeepsALine(unittest.TestCase):
    def built(self):
        grown, _ = with_bump(the_resolved=resolved(recurring={"interval": "month"}))
        return build(offer(), grown)

    def test_it_is_a_one_time_line_called_shipping(self):
        built = self.built()
        self.assertEqual(built["mode"], "subscription")
        self.assertEqual(postage_line(built), ("One-time shipping", "49"))
        self.assertEqual(shipping_amounts(built), [], "a subscription checkout charges no shipping option")

    def test_it_is_stamped_as_a_line(self):
        built = self.built()
        self.assertEqual(built["metadata[bump_postage_line]"], "1")
        self.assertEqual(built["metadata[bump_postage_total]"], "49")
        self.assertNotIn("metadata[bump_postage_in_shipping]", built)

    def test_no_buyer_reads_postage_on_either_checkout(self):
        grown, _ = with_bump()
        for built in (self.built(), build(offer(), grown), build(offer(), grown, config={})):
            for key, value in built.items():
                if key.endswith("[name]") or key.endswith("[display_name]") or key.startswith("custom_text"):
                    self.assertNotIn("ostage", str(value), key)


# --- what the webhook makes of it --------------------------------------------------------------------


def folded_session(shipping=749, additional=49, total=3702, **meta):
    """A Stage 2 one-time session: Stripe reports ONE shipping amount, the stamp says how much is additional."""
    return b1_session(bump_postage_total=str(additional), bump_postage_in_shipping="1", **meta) | {
        "amount_total": total, "shipping_cost": {"amount_total": shipping}}


FOLDED_LINES = [B1_LINES[0], {**B1_LINES[1], "amount_subtotal": 953, "amount_total": 953}]


class TheOrderKeepsTheTwoAmountsApart(unittest.TestCase):
    def order(self, **kw):
        return order_record_from_session(folded_session(**kw), "t1", 100, {}, line_items=FOLDED_LINES)

    def test_base_and_additional_are_recorded_separately(self):
        order = self.order()
        self.assertEqual(order["shipping_amount"], 700, "the method's own rate")
        self.assertEqual(order["bump_shipping_amount"], 49, "the additional part")
        self.assertEqual(order["shipping_charged_amount"], 749, "what Stripe showed as Shipping")

    def test_it_is_not_inside_the_add_ons_line(self):
        order = self.order()
        self.assertTrue(order["bump_postage_itemized"])
        self.assertNotIn("shipping_amount", order["line_items"][1])
        self.assertEqual(order["line_items"][1]["amount_total"], 953)

    def test_quantities(self):
        lines = [B1_LINES[0], {**B1_LINES[1], "quantity": 3, "amount_subtotal": 2859, "amount_total": 2859}]
        order = order_record_from_session(folded_session(shipping=847, additional=147, total=5706), "t1", 100, {},
                                          line_items=lines)
        self.assertEqual((order["shipping_amount"], order["bump_shipping_amount"]), (700, 147))

    def test_free_base_shipping(self):
        order = self.order(shipping=49, total=3002)
        self.assertEqual((order["shipping_amount"], order["bump_shipping_amount"]), (0, 49))

    def test_the_additional_part_is_never_more_than_was_charged(self):
        order = self.order(shipping=30)
        self.assertEqual((order["shipping_amount"], order["bump_shipping_amount"]), (0, 30))

    def test_the_ledger_counts_the_shipping_once(self):
        order = self.order()
        entry = sale_entry_from_order(dict(order, payment_intent_id="pi_1"), now_epoch=100)
        self.assertEqual(entry["amounts"]["shipping_revenue"], 749)
        lines = sale_lines(order)
        self.assertEqual(sum(line["gross"] for line in lines), 2953, "merchandise only")

    def test_the_receipt_shows_one_shipping_figure(self):
        payment = checkout_payment(self.order())
        self.assertEqual(payment["shipping"], 749)

    def test_the_ledger_and_receipt_agree_with_a_session_that_itemized_it(self):
        """Same money, shown two ways: a Stage 2 session and one from 2026-12-09 with the separate line."""
        folded = self.order()
        itemized = order_record_from_session(b1_session(bump_postage_line="1", bump_postage_total="49"), "t1",
                                             100, {}, line_items=ITEMIZED_LINES)
        for key in ("shipping_amount", "bump_shipping_amount", "bump_postage_itemized", "amount_total"):
            self.assertEqual(folded[key], itemized[key], key)
        self.assertEqual(checkout_payment(folded)["shipping"], checkout_payment(itemized)["shipping"])
        self.assertEqual([l["gross"] for l in sale_lines(folded)], [l["gross"] for l in sale_lines(itemized)])

    def test_older_sessions_read_as_they_always_did(self):
        legacy = order_record_from_session(b1_session(), "t1", 100, {}, line_items=B1_LINES)
        self.assertEqual((legacy["shipping_amount"], legacy["bump_shipping_amount"]), (700, 49))
        self.assertNotIn("bump_postage_itemized", legacy)
        self.assertNotIn("shipping_charged_amount", legacy)
        self.assertEqual(legacy["line_items"][1]["shipping_amount"], 49)

    def test_a_sale_with_no_add_on_shipping_is_untouched(self):
        session = b1_session(bump_postage="", order_bump_price_ids="")
        order = order_record_from_session(session, "t1", 100, {}, line_items=[B1_LINES[0]])
        self.assertEqual(order["shipping_amount"], 700)
        self.assertNotIn("bump_shipping_amount", order)
        self.assertNotIn("shipping_charged_amount", order)


class TheExpectedFeeCountsShippingOnce(unittest.TestCase):
    """Shipping is outside the fee. Stage 2 moved the additional part INTO Stripe's shipping amount; adding the
    stamp on top again would shrink the fee base and report a discrepancy that is not one."""

    def test_the_stamps(self):
        self.assertTrue(additional_shipping_in_rate({"bump_postage_in_shipping": "1"}))
        self.assertFalse(additional_shipping_in_rate({"bump_postage_line": "1"}))
        self.assertFalse(additional_shipping_in_rate(None))
        self.assertEqual(additional_shipping_total({"bump_postage_total": "147", "bump_postage": "p:49"}), 147)
        self.assertEqual(additional_shipping_total({"bump_postage": "p:49"}), 49)
        self.assertEqual(additional_shipping_total({"bump_postage_total": "x"}), 0)
        self.assertEqual(additional_shipping_total(None), 0)

    def test_folded_and_itemized_sessions_expect_the_same_fee(self):
        folded = fee_breakdown_from_session(folded_session())
        itemized = fee_breakdown_from_session(b1_session(bump_postage_line="1", bump_postage_total="49"))
        legacy = fee_breakdown_from_session(b1_session())
        self.assertEqual(folded["platform_fee"], itemized["platform_fee"])
        self.assertEqual(folded["platform_fee"], legacy["platform_fee"])

    def test_with_quantities(self):
        folded = fee_breakdown_from_session(folded_session(shipping=847, additional=147, total=5706))
        itemized = fee_breakdown_from_session(
            b1_session(bump_postage_line="1", bump_postage_total="147") | {"amount_total": 5706})
        self.assertEqual(folded["platform_fee"], itemized["platform_fee"])

    def test_counting_it_twice_would_have_been_a_different_fee(self):
        """The regression this class exists for, shown rather than assumed."""
        right = fee_breakdown_from_session(folded_session(shipping=847, additional=147, total=5706))
        twice = fee_breakdown_from_session(
            b1_session(bump_postage_total="147") | {"amount_total": 5706, "shipping_cost": {"amount_total": 847}})
        self.assertGreater(right["platform_fee"], twice["platform_fee"])


# --- rates that depend on the destination -------------------------------------------------------------


class WhenTheRateDependsOnTheCountry(unittest.TestCase):
    def test_it_is_named_as_a_missing_destination(self):
        decision = checkout_shipping({}, US_CA_DIFFER)
        self.assertEqual(decision["options"], [])
        self.assertEqual(decision["needs"], "destination")
        self.assertIn("differ by destination", decision["reason"])

    def test_the_predicate_does_not_care_whether_anything_is_measured(self):
        self.assertEqual(quote_requirement(needs="destination", has_parcel=False), "destination")
        self.assertEqual(quote_requirement(needs="destination", has_parcel=True), "destination")

    def test_the_sale_is_refused_not_opened_at_zero(self):
        for config in (US_CA_DIFFER, US_FLAT_CA_FREE):
            with self.assertRaises(ShippingQuoteRequired) as caught:
                build(offer(), resolved(), config=config)
            self.assertEqual(caught.exception.reason, "destination")

    def test_unmeasured_goods_are_refused_too(self):
        prods = products()
        prods["main"]["fulfillment"] = {"requires_shipping": True}
        from handlers.checkout import build_checkout_payload

        with self.assertRaises(ShippingQuoteRequired):
            build_checkout_payload(tenant_id="t1", offer=offer(bumps=()), products_by_id=prods,
                                   resolved=resolved(), success_url="https://x/s", cancel_url="https://x/c",
                                   shipping_config=US_CA_DIFFER)

    def test_naming_the_country_prices_it(self):
        self.assertEqual(shipping_amounts(build(offer(), resolved(), config=US_CA_DIFFER, ship_to_country="US")),
                         ["700"])
        self.assertEqual(shipping_amounts(build(offer(), resolved(), config=US_CA_DIFFER, ship_to_country="CA")),
                         ["1299"])
        self.assertEqual(shipping_amounts(build(offer(), resolved(), config=US_FLAT_CA_FREE, ship_to_country="CA")),
                         ["0"])

    def test_the_same_rate_everywhere_needs_no_country(self):
        self.assertEqual(shipping_amounts(build(offer(), resolved(), config=US_CA_AGREE)), ["700"])
        self.assertEqual(shipping_amounts(build(offer(), resolved())), ["700"])

    def test_free_everywhere_needs_no_country(self):
        self.assertEqual(shipping_amounts(build(offer(), resolved(), config=FREE_ZONE)), ["0"])

    def test_an_offers_own_rate_needs_no_country(self):
        the_offer = offer(shipping={"options": [{"label": "Ground", "amount": 500}]})
        self.assertEqual(shipping_amounts(build(the_offer, resolved(), config=US_CA_DIFFER)), ["500"])

    def test_no_zones_at_all_is_still_no_charge(self):
        """Nothing configured is not a rate that depends on a destination. Unchanged."""
        self.assertEqual(shipping_amounts(build(offer(), resolved(), config={})), [])

    def test_a_download_is_never_asked(self):
        the_offer = offer(main="ebook", main_price="pr_ebook", bumps=())
        build(the_offer, resolved("ebook", 1000), config=US_CA_DIFFER)

    def test_a_subscription_is_not_refused(self):
        """Its checkout charges no shipping option, so there is no rate to get wrong."""
        built = build(offer(), resolved(recurring={"interval": "month"}), config=US_CA_DIFFER)
        self.assertEqual(built["mode"], "subscription")

    def test_the_buyer_is_told_to_choose_a_destination(self):
        page = shipping_quote_required_response(ShippingQuoteRequired("destination"), "GET")
        self.assertEqual(page["statusCode"], 409)
        self.assertIn("shipping destination", page["body"])


if __name__ == "__main__":
    unittest.main()
