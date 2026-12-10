"""Part C correction script (scripts/correct_order_bump_fees.py): TEST-only, idempotent, dry run writes nothing."""
import importlib.util
import pathlib
import unittest

_PATH = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "correct_order_bump_fees.py"
_spec = importlib.util.spec_from_file_location("correct_order_bump_fees", _PATH)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

T = "586173f0"
FEES = {"tenant_keyed_amount": 6820, "stripe_fee": 228, "platform_fee": 306, "net_payout": 6286,
        "fees_source": "balance_transaction"}       # a pre-Part-A order: the policy fee, never trued up


def order(oid="order_cs_test_a", *, pk=f"TENANT#{T}#test", fees=None, bump=True):
    return {"PK": pk, "SK": oid, "order_id": oid, "tenant_id": T, "payment_intent_id": f"pi_{oid}",
            "amount_total": 6820, "currency": "usd", "status": "paid",
            "line_items": [{"name": "Treats", "amount_total": 2931},
                           {"name": "Bowl", "amount_total": 1554, "is_order_bump": bump}],
            "fees": dict(FEES if fees is None else fees)}


def pi(platform_fee=147, *, livemode=False):
    return {"livemode": livemode, "latest_charge": {"balance_transaction": {
        "object": "balance_transaction", "net": 6445,
        "fee_details": [{"type": "stripe_fee", "amount": 228},
                        {"type": "application_fee", "amount": platform_fee}]}}}


class PlanTests(unittest.TestCase):
    def test_a_historical_bump_order_is_corrected_to_what_stripe_collected(self):
        got = mod.plan(order(), pi(), mode="test")
        self.assertEqual(got["action"], "correct")
        a = got["after"]
        self.assertEqual((a["platform_fee"], a["platform_fee_expected"], a["platform_fee_discrepancy"], a["net_payout"]),
                         (147, 306, 159, 6445))

    def test_live_is_refused_three_ways(self):
        with self.assertRaises(mod.Refused):
            mod.plan(order(), pi(), mode="live")
        with self.assertRaises(mod.Refused):
            mod.plan(order(pk=f"TENANT#{T}#live"), pi(), mode="test")
        with self.assertRaises(mod.Refused):
            mod.plan(order(), pi(livemode=True), mode="test")

    def test_already_accurate_and_non_bump_orders_are_skipped(self):
        accurate = mod.plan(order(), pi(), mode="test")["after"]
        self.assertEqual(mod.plan(order(fees=accurate), pi(), mode="test")["action"], "skip")
        self.assertEqual(mod.plan(order(bump=False), pi(), mode="test")["action"], "skip")

    def test_silence_is_a_skip_never_a_zero(self):
        self.assertEqual(mod.plan(order(), None, mode="test")["action"], "skip")
        unsettled = {"livemode": False, "latest_charge": {"balance_transaction": "txn_1"}}
        self.assertEqual(mod.plan(order(), unsettled, mode="test")["action"], "skip")


class RunTests(unittest.TestCase):
    def harness(self, orders, *, apply, accept=True, pis=None):
        writes, ledger = [], []
        rows = mod.run(orders, mode="test", read_payment_intent=lambda o: (pis or {}).get(o["order_id"], pi()),
                       apply=apply, write_order=lambda o, b, a: writes.append((o["order_id"], b, a)) or accept,
                       restate_ledger=lambda o: ledger.append(o["order_id"]),
                       read_ledger=lambda o: {"amounts": {"platform_fee": -306}}, now=1_800_000_000)
        return rows, writes, ledger

    def test_a_dry_run_writes_nothing_and_previews_the_ledger(self):
        rows, writes, ledger = self.harness([order()], apply=False)
        self.assertEqual((writes, ledger), ([], []))
        self.assertEqual(rows[0]["ledger_after"]["platform_fee"], -147)
        self.assertFalse(rows[0]["written"])

    def test_apply_writes_the_order_then_its_ledger_and_stamps_it(self):
        rows, writes, ledger = self.harness([order()], apply=True)
        self.assertEqual([w[0] for w in writes], ["order_cs_test_a"])
        self.assertEqual(writes[0][1]["platform_fee"], 306)                 # conditioned on what was read
        self.assertEqual(writes[0][2]["corrected_by"], mod.STAMP)
        self.assertEqual(ledger, ["order_cs_test_a"])
        self.assertTrue(rows[0]["written"])

    def test_an_order_changed_meanwhile_is_left_alone_and_its_ledger_untouched(self):
        rows, writes, ledger = self.harness([order()], apply=True, accept=False)
        self.assertEqual(ledger, [])
        self.assertFalse(rows[0]["written"])

    def test_one_refusal_stops_the_run_before_any_write(self):
        bad = order("order_cs_test_b")
        with self.assertRaises(mod.Refused):
            self.harness([order(), bad], apply=True, pis={"order_cs_test_b": pi(livemode=True)})

    def test_a_second_run_changes_nothing(self):
        first, _, _ = self.harness([order()], apply=True)
        again, writes, ledger = self.harness([order(fees=first[0]["after"])], apply=True)
        self.assertEqual((again[0]["action"], writes, ledger), ("skip", [], []))


class UnconfirmedSubscriptionEstimatesAreReportedNeverWritten(unittest.TestCase):
    """A separate category in the dry-run report (2026-12-10). No historical write is authorized, so the
    function is given nothing it could write with."""

    SIGNUP = {"PK": "TENANT#t1#test", "order_id": "order_cs_test_sub", "tenant_id": "t1",
              "line_item_type": "checkout", "subscription_id": "sub_1", "amount_total": 3300,
              "bump_shipping_amount": 300, "line_items": [{"is_order_bump": True}],
              "fees": {"fees_source": "estimate", "platform_fee": 150, "platform_fee_expected": 150,
                       "stripe_fee": 126, "net_payout": 3024}}

    def rows(self, orders, fees={"stripe_fee": 126, "platform_fee": 165, "net": 3009}):
        return mod.subscription_estimates(orders, read_first_invoice_fees=lambda order: fees)

    def test_it_reports_what_stripe_collected_beside_the_estimate(self):
        row = self.rows([self.SIGNUP])[0]
        self.assertEqual((row["recorded_platform_fee"], row["stripe_collected"]), (150, 165))
        self.assertEqual(row["would_record"]["platform_fee_discrepancy"], -15)
        self.assertEqual((row["has_order_bump"], row["bump_postage"]), (True, 300))
        self.assertFalse(row["names_its_charge"])
        self.assertFalse(row["written"])

    def test_an_unreadable_invoice_is_still_listed(self):
        row = self.rows([self.SIGNUP], fees=None)[0]
        self.assertIsNone(row["stripe_collected"])
        self.assertIsNone(row["would_record"])

    def test_only_sign_ups_still_on_an_estimate_are_in_the_category(self):
        settled = {**self.SIGNUP, "fees": {**self.SIGNUP["fees"], "fees_source": "balance_transaction"}}
        renewal = {**self.SIGNUP, "line_item_type": "subscription_cycle"}
        one_off = {**self.SIGNUP, "subscription_id": ""}
        self.assertEqual(self.rows([settled, renewal, one_off]), [])

    def test_the_bump_correction_does_not_pick_them_up(self):
        """No PaymentIntent, so `plan` skips it: the two categories cannot overlap into a write."""
        decision = mod.plan(self.SIGNUP, None, mode="test")
        self.assertEqual(decision["action"], "skip")


if __name__ == "__main__":
    unittest.main()
