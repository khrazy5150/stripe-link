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

    def test_no_payment_intent_anywhere_is_not_a_match(self):
        verdict = verdicts(order={**ORDER, "payment_intent_id": None}, session={**SESSION, "payment_intent": None},
                           pi={"_error": "session has no payment_intent"})
        self.assertFalse(verdict["Order"])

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


class _Fakes:
    """boto3 + Stripe stand-ins, so main() runs its real flow without AWS or a key."""

    def __init__(self, order):
        from boto3.dynamodb.types import TypeSerializer

        ser = TypeSerializer()
        self.items = {"jb-orders-dev": {k: ser.serialize(v) for k, v in order.items()},
                      "jb-stripe-keys-v2-dev": {k: ser.serialize(v) for k, v in KEYS.items()}}
        self.writes = []

    def client(self, name, **kwargs):
        fakes = self

        class C:
            def get_item(self, TableName, Key):
                return {"Item": fakes.items[TableName]}

            def get_parameter(self, **kwargs):
                return {"Parameter": {"Value": json.dumps({"sk_test": "sk_test_fake"})}}

            def __getattr__(self, attr):  # any write would land here
                fakes.writes.append(attr)
                raise AssertionError(f"the script must not call {attr}")
        return C()


def run_main(order, *extra):
    import contextlib
    import io
    from unittest import mock

    fakes = _Fakes(order)
    stripe = lambda path, **kw: SESSION if path.startswith("/checkout") else PI  # noqa: E731
    out = io.StringIO()
    with mock.patch.object(mod, "boto3", fakes), mock.patch.object(mod, "_stripe", side_effect=stripe), \
            contextlib.redirect_stdout(out):
        code = mod.main(["--env", "dev", "--tenant", "t", "--mode", "test", "--order", "order_cs_1", "--by", "ops",
                         *extra])
    return code, out.getvalue(), fakes.writes


class FlowTests(unittest.TestCase):
    def test_the_effects_come_before_the_release_command_and_nothing_is_written(self):
        code, out, writes = run_main(ORDER)
        self.assertEqual((code, writes), (0, []))
        self.assertLess(out.index("STEP 2 FIRST"), out.index("Customer totals"))
        self.assertLess(out.index("Customer totals"), out.index("STEP 3"))
        self.assertLess(out.index("STEP 3"), out.index("aws dynamodb update-item"))
        self.assertIn("STEP 4", out)

    def test_an_order_needing_escalation_gets_no_release_command(self):
        code, out, _ = run_main({**ORDER, "metadata": {"service_id": "svc_1"}})
        self.assertEqual(code, 1)
        self.assertIn("ESCALATE", out)
        self.assertNotIn("update-item", out)

    def test_the_release_command_needs_the_escalation_acknowledged(self):
        code, out, _ = run_main({**ORDER, "metadata": {"service_id": "svc_1"}}, "--escalations-resolved")
        self.assertEqual(code, 0)
        self.assertIn("update-item", out)

    def test_an_already_released_order_is_refused(self):
        code, out, _ = run_main({**ORDER, "status": "paid"})
        self.assertEqual(code, 1)
        self.assertNotIn("update-item", out)


if __name__ == "__main__":
    unittest.main()
