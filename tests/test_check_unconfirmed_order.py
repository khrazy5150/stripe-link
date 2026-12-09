"""The §8c runbook's read-only identity check (scripts/check_unconfirmed_order.py): every mismatch is a FAIL."""
import importlib.util
import json
import pathlib
import unittest

_PATH = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "check_unconfirmed_order.py"
_spec = importlib.util.spec_from_file_location("check_unconfirmed_order", _PATH)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

ORDER = {"order_id": "order_cs_1", "status": "unpaid", "session_id": "cs_1", "payment_intent_id": "pi_1",
         "currency": "usd", "amount_total": 3935, "product": {"product_id": "prod_1"},
         "shipping_address": {"country": "US"}, "metadata": {}}
KEYS = {"connect_account_id": "acct_1"}
SESSION = {"id": "cs_1", "payment_intent": "pi_1", "livemode": False}
PI = {"id": "pi_1", "status": "succeeded", "livemode": False, "currency": "usd", "amount_received": 3935,
      "application_fee_amount": 120,
      "latest_charge": {"balance_transaction": {"id": "txn_1"}, "application_fee": {"id": "fee_1"}}}


def verdicts(**over):
    parts = {"order": ORDER, "keys": KEYS, "session": SESSION, "pi": PI, **over}
    rows = mod.checks(parts["order"], parts["keys"], parts["session"], parts["pi"], mode="test", order_id="order_cs_1")
    return {name: ok for name, ok, _ in rows}


class IdentityCheckTests(unittest.TestCase):
    def test_a_matching_succeeded_payment_passes_every_row(self):
        self.assertTrue(all(verdicts().values()), verdicts())

    def test_each_mismatch_fails_its_own_row(self):
        cases = {
            "Tenant": {"keys": {}},
            "Account": {"session": {**SESSION, "livemode": True}},
            "Order": {"order": {**ORDER, "status": "paid"}},
            "Payment": {"pi": {**PI, "status": "processing"}},
            "Currency": {"pi": {**PI, "currency": "eur"}},
            "Amount": {"pi": {**PI, "amount_received": 3934}},
        }
        for row, over in cases.items():
            with self.subTest(row):
                self.assertFalse(verdicts(**over)[row])

    def test_a_different_payment_intent_is_an_order_mismatch(self):
        self.assertFalse(verdicts(session={**SESSION, "payment_intent": "pi_other"})["Order"])

    def test_an_uncollected_application_fee_fails_payment(self):
        pi = {**PI, "latest_charge": {"balance_transaction": {"id": "txn_1"}, "application_fee": None}}
        self.assertFalse(verdicts(pi=pi)["Payment"])

    def test_a_stripe_error_fails_account(self):
        self.assertFalse(verdicts(pi={"_error": "HTTP 404"})["Account"])


class OutputTests(unittest.TestCase):
    def test_the_paid_update_is_conditional_on_the_same_unpaid_order(self):
        cmd = mod.update_command(env="dev", pk="TENANT#t#test", order_id="order_cs_1", session_id="cs_1",
                                 pi_id="pi_1", amount=3935, by="ops", verdict="paid", now=1)
        self.assertIn("#s = :unpaid AND session_id = :cs AND payment_intent_id = :pi", cmd)
        self.assertIn("amount_paid = :amt, refundable_amount = :amt", cmd)
        values = json.loads(cmd.split("--expression-attribute-values '", 1)[1].rstrip("'"))
        self.assertEqual(values[":v"], {"S": "paid"})
        self.assertEqual(values[":mc"]["M"]["by"], {"S": "ops"})

    def test_a_failed_update_marks_nothing_paid(self):
        cmd = mod.update_command(env="dev", pk="TENANT#t#test", order_id="order_cs_1", session_id="cs_1",
                                 pi_id="pi_1", amount=0, by="ops", verdict="payment_failed", now=1)
        self.assertNotIn("amount_paid", cmd)
        self.assertIn('":v": {"S": "payment_failed"}', cmd)

    def test_bookings_are_escalated_not_done_by_hand(self):
        rows = mod.effects({**ORDER, "metadata": {"service_id": "svc_1", "appointment_id": "a"}})
        self.assertEqual(sum(r.startswith("ESCALATE") for r in rows), 2)
        self.assertTrue(any(r.startswith("Buyer receipt: NO tool") for r in rows))
        self.assertTrue(any(r.startswith("Sale ledger entry: NO operator") for r in rows))


if __name__ == "__main__":
    unittest.main()
