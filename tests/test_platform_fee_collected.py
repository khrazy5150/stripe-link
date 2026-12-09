"""The platform fee recorded is the one Stripe COLLECTED (plans/TODO.md, order bumps, 2026-12-09).

Checkout fixes `application_fee_amount` when the session is created; an order bump is ticked afterwards, so
Stripe collects the fee on the base items only while our pricing expects it on the bump as well. The order,
the ledger and the payout must follow Stripe, with the expected figure and the discrepancy kept beside it,
and an unanswered question must never be recorded as a zero fee.
"""
import unittest

from stripe_link.domain.fee_reconciliation import (fees_from_balance_transaction, platform_fee_discrepancy_line,
                                                   true_up)
from stripe_link.domain.ledger import sale_entry_from_order
from stripe_link.domain.reconciliation import audit
from tests.test_payment_confirmation_gate import T, World, session


def bt(stripe_fee, platform_fee=None, *, net=None):
    """A settled balance transaction, itemized as Stripe itemizes it."""
    details = [{"type": "stripe_fee", "amount": stripe_fee}]
    if platform_fee is not None:
        details.append({"type": "application_fee", "amount": platform_fee, "application": "ca_test"})
    return {"object": "balance_transaction", "fee_details": details, "net": net or 0}


EXPECTED = {"tenant_keyed_amount": 6820, "stripe_fee": 228, "platform_fee": 306, "net_payout": 6286}


class TrueUpTests(unittest.TestCase):
    def test_a_bump_order_records_what_stripe_collected_and_keeps_the_expected_fee(self):
        got = true_up(EXPECTED, fees_from_balance_transaction(bt(228, 147)))
        self.assertEqual(got["platform_fee"], 147)
        self.assertEqual(got["platform_fee_expected"], 306)
        self.assertEqual(got["platform_fee_discrepancy"], 159)
        self.assertEqual(got["net_payout"], 6820 - 228 - 147)
        self.assertEqual((got["fees_source"], got["platform_fee_source"]), ("balance_transaction", "balance_transaction"))

    def test_an_order_without_bumps_has_no_discrepancy(self):
        got = true_up({"tenant_keyed_amount": 2381, "stripe_fee": 99, "platform_fee": 84, "net_payout": 2198},
                      fees_from_balance_transaction(bt(99, 84)))
        self.assertEqual((got["platform_fee"], got["platform_fee_discrepancy"], got["net_payout"]), (84, 0, 2198))

    def test_an_unsettled_charge_keeps_the_expected_fee_and_says_so(self):
        for actual in ({}, None, fees_from_balance_transaction(None), fees_from_balance_transaction("txn_1")):
            got = true_up(EXPECTED, actual)
            self.assertEqual(got["platform_fee"], 306)
            self.assertEqual(got["platform_fee_source"], "expected")
            self.assertEqual(got["fees_source"], "estimate")
            self.assertNotIn("platform_fee_discrepancy", got)

    def test_stripe_fee_without_a_platform_answer_is_not_a_zero(self):
        got = true_up(EXPECTED, {"stripe_fee": 228, "net": 6445})
        self.assertEqual(got["platform_fee"], 306)
        self.assertEqual(got["platform_fee_source"], "expected")
        self.assertNotIn("platform_fee_discrepancy", got)

    def test_a_settled_transaction_with_no_application_fee_is_a_confirmed_zero(self):
        actual = fees_from_balance_transaction(bt(228))
        self.assertEqual(actual["platform_fee"], 0)
        got = true_up(EXPECTED, actual)
        self.assertEqual((got["platform_fee"], got["platform_fee_discrepancy"]), (0, 306))

    def test_it_is_idempotent_and_never_overwrites_the_expected_figure(self):
        actual = fees_from_balance_transaction(bt(228, 147))
        once = true_up(EXPECTED, actual)
        self.assertEqual(true_up(once, actual), once)
        self.assertEqual(true_up(once, {})["platform_fee_expected"], 306)
        self.assertEqual(true_up(once, {})["platform_fee"], 147)   # a later silence does not undo an answer

    def test_the_input_is_not_mutated(self):
        before = dict(EXPECTED)
        true_up(EXPECTED, fees_from_balance_transaction(bt(228, 147)))
        self.assertEqual(EXPECTED, before)


class DiscrepancyLineTests(unittest.TestCase):
    """One wording for both writers, named by direction: a rounded subscription percent can over-collect."""

    def test_under_collection(self):
        got = true_up(EXPECTED, fees_from_balance_transaction(bt(228, 147)))
        self.assertEqual(platform_fee_discrepancy_line("order_x", got),
                         "PLATFORM FEE DISCREPANCY order=order_x direction=under cents=159 expected=306 collected=147")

    def test_a_rounded_cent_over_is_not_called_a_shortfall(self):
        # Auto-Ship $14.74 + Puppy Dog Bowl $15.54 at 5%: expected 151, Stripe's 5.02% collects 152.
        got = true_up({"tenant_keyed_amount": 3028, "stripe_fee": 118, "platform_fee": 151, "net_payout": 2759},
                      fees_from_balance_transaction(bt(118, 152)))
        self.assertIn("direction=over cents=1 ", platform_fee_discrepancy_line("order_s", got))

    def test_silent_when_agreed_or_not_yet_answered(self):
        agreed = true_up(EXPECTED, fees_from_balance_transaction(bt(228, 306)))
        self.assertIsNone(platform_fee_discrepancy_line("order_x", agreed))
        self.assertIsNone(platform_fee_discrepancy_line("order_x", true_up(EXPECTED, {})))
        self.assertIsNone(platform_fee_discrepancy_line("order_x", None))


BUMP_LINES = [
    {"price": {"id": "price_main"}, "description": "Treats", "quantity": 1, "amount_total": 2931},
    {"price": {"id": "price_bowl"}, "description": "Bowl", "quantity": 1, "amount_total": 1554},
    {"price": {"id": "price_ball"}, "description": "Ball", "quantity": 1, "amount_total": 1636},
]


class CheckoutWebhookTests(unittest.TestCase):
    """End to end through `persist_checkout_session_completed`: order, ledger entry and audit agree with
    Stripe for card, Link and Klarna, with and without bumps."""

    METHODS = {"card": {"type": "card", "brand": "visa", "last4": "4242"}, "link": {"type": "link"},
               "klarna": {"type": "klarna"}}

    def run_checkout(self, method, *, bumps):
        from handlers.stripe_webhook import fee_breakdown_from_session, persist_checkout_session_completed
        import contextlib, io
        from receipt_fakes import InMemoryReceiptStore  # noqa: F401  (World uses it)
        from stripe_link.domain.receipting.service import Deps

        amount = 6820 if bumps else 2931
        meta = {"order_bump_ids": "price_bowl,price_ball"} if bumps else {}
        event = session("paid", amount=amount, metadata=meta)
        expected = fee_breakdown_from_session(event["data"]["object"])["platform_fee"]
        bump_share = round(expected * (1554 + 1636) / amount) if bumps else 0
        collected = expected - bump_share           # what Stripe applies: the base items only
        stripe_fee = 228 if method["type"] != "klarna" else 439
        world = World()
        self.printed = io.StringIO()
        with contextlib.redirect_stdout(self.printed):
            persist_checkout_session_completed(
                event, tenant_id=T, mode="test", checkout_sessions_table=type("S", (), {"put_item": lambda *a, **k: None})(),
                orders_table=world.orders, notifications_repo=world.notifications, ledger_repo=world.ledger,
                invites_repo=world.invites, products_repo=world.products,
                line_items=BUMP_LINES if bumps else BUMP_LINES[:1], receipts=world.store,
                receipt_deps=Deps(mailer=world.mail, email_context=lambda *a, **k: {"business_name": "Acme"}),
                actual_fees={**fees_from_balance_transaction(bt(stripe_fee, collected)), "payment_method": method},
                now_fn=lambda: 1_765_000_000)
        order = world.store.order(T, "test", "order_cs_test_gate")
        return order, world.ledger.entries[0], expected, collected, stripe_fee, amount

    def test_order_ledger_and_audit_follow_stripe(self):
        for name, method in self.METHODS.items():
            for bumps in (False, True):
                with self.subTest(method=name, bumps=bumps):
                    order, entry, expected, collected, stripe_fee, amount = self.run_checkout(method, bumps=bumps)
                    fees = order["fees"]
                    self.assertEqual(int(fees["platform_fee"]), collected)
                    self.assertEqual(int(fees["platform_fee_expected"]), expected)
                    self.assertEqual(int(fees["platform_fee_discrepancy"]), expected - collected)
                    self.assertEqual(int(fees["net_payout"]), amount - stripe_fee - collected)
                    self.assertEqual(fees["platform_fee_source"], "balance_transaction")
                    # The checkout path is where the bump gap happens, so the webhook itself reports it.
                    reported = "PLATFORM FEE DISCREPANCY order=order_cs_test_gate direction=under" in self.printed.getvalue()
                    if not bumps:
                        self.assertEqual(int(fees["platform_fee_discrepancy"]), 0)
                        self.assertFalse(reported)
                    else:
                        self.assertGreater(int(fees["platform_fee_discrepancy"]), 0)
                        self.assertTrue(reported)
                    # The ledger carries the collected fee, so it and the order tell one story.
                    self.assertEqual(abs(int(entry["amounts"]["platform_fee"])), collected)
                    self.assertEqual(abs(int(entry["amounts"]["stripe_fee"])), stripe_fee)
                    # And the five-minute audit, which raised the original alarm, now agrees.
                    charge = {"id": "ch_x", "object": "charge", "status": "succeeded", "paid": True,
                              "captured": True, "amount_captured": amount, "amount_refunded": 0,
                              "payment_intent": "pi_gate", "livemode": False,
                              "metadata": {"silo": "production"},
                              "balance_transaction": bt(stripe_fee, collected)}
                    result = audit([charge], mode="test", this_silo="production",
                                   entry_for_id=lambda eid: entry if eid == entry["entry_id"] else None)
                    self.assertEqual((result["matched"], result["findings"]), (1, []))


class OneClickSweepTests(unittest.TestCase):
    """The one-click purchase records an estimate and the sweep trues it up: unchanged when Stripe applied
    the expected fee, and the order and its ledger entry corrected together when it did not."""

    def sweep(self, collected):
        from handlers.fee_reconciliation import reconcile_order

        order = {"tenant_id": T, "order_id": "order_up_1", "payment_intent_id": "pi_up", "created_at": 1,
                 "amount_total": 3725, "amount_paid": 3725, "currency": "usd", "stripe_mode": "test",
                 "fees": true_up({"tenant_keyed_amount": 3725, "stripe_fee": 139, "platform_fee": 186,
                                  "net_payout": 3400}, {})}
        saved, ledger = {}, {}

        class Orders:
            def put(self, doc):
                saved.update(doc)

        class Ledger:
            def get(self, tenant_id, entry_id):
                return ledger.get(entry_id)

            def append(self, entry):
                ledger[entry["entry_id"]] = entry

        reconcile_order(order, api_key="sk", stripe_account="acct", now=2, orders_repo=Orders(),
                        ledger_repo=Ledger(),
                        fetch_fees=lambda pi, **k: fees_from_balance_transaction(bt(138, collected)))
        return saved["fees"], ledger["le_sale_pi_up"]

    def test_the_expected_fee_collected_leaves_no_discrepancy(self):
        fees, entry = self.sweep(186)
        self.assertEqual((fees["platform_fee"], fees["platform_fee_discrepancy"], fees["net_payout"]), (186, 0, 3401))
        self.assertEqual(abs(int(entry["amounts"]["platform_fee"])), 186)

    def test_a_shortfall_is_recorded_on_the_order_and_the_ledger_together(self):
        fees, entry = self.sweep(100)
        self.assertEqual((fees["platform_fee"], fees["platform_fee_expected"], fees["platform_fee_discrepancy"]),
                         (100, 186, 86))
        self.assertEqual(abs(int(entry["amounts"]["platform_fee"])), 100)
        rebuilt = sale_entry_from_order({"tenant_id": T, "payment_intent_id": "pi_up", "amount_paid": 3725,
                                         "fees": fees}, now_epoch=2)
        self.assertEqual(rebuilt["amounts"]["platform_fee"], entry["amounts"]["platform_fee"])


if __name__ == "__main__":
    unittest.main()
