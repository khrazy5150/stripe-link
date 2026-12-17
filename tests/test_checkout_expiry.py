"""What Stripe says about one checkout of a cancelled session (plans/WEBINAR_SALES.md §23.11): closed,
left alone, or paid while the session was being cancelled. Stripe is a fake that answers by path."""
import unittest

from stripe_link.checkout_expiry import expire_checkout
from stripe_link.stripe_client import StripeApiError

CANCELLED_AT = 1_800_000_000


class Stripe:
    def __init__(self, expire=None, session=None, intent=None):
        self.expire, self.session, self.intent, self.calls = expire, session or {}, intent or {}, []

    def __call__(self, method, path, **kwargs):
        self.calls.append((method, path))
        self.account = kwargs.get("stripe_account")
        if path.endswith("/expire"):
            if self.expire:
                raise self.expire
            return {"status": "expired"}
        if path.startswith("/payment_intents/"):
            if isinstance(self.intent, Exception):
                raise self.intent
            return self.intent
        return self.session


def ask(stripe):
    return expire_checkout("t1", "test", "cs_test_1", CANCELLED_AT, request=stripe,
                           credentials=lambda tenant, mode: ("sk_test_x", "acct_1"))


class ExpiringOneCheckout(unittest.TestCase):
    def test_an_open_one_is_expired_on_the_tenants_account(self):
        stripe = Stripe()
        self.assertEqual(ask(stripe), "expired")
        self.assertEqual(stripe.calls, [("POST", "/checkout/sessions/cs_test_1/expire")])
        self.assertEqual(stripe.account, "acct_1")

    def test_one_that_lapsed_is_left(self):
        stripe = Stripe(StripeApiError(400, "not open"), {"status": "expired", "payment_status": "unpaid"})
        self.assertEqual(ask(stripe), "left")

    def test_one_stripe_does_not_know_is_left(self):
        self.assertEqual(ask(Stripe(StripeApiError(404, "no such session"))), "left")

    def test_one_paid_before_the_cancellation_is_left_and_only_read(self):
        stripe = Stripe(StripeApiError(400, "not open"),
                        {"status": "complete", "payment_status": "paid", "payment_intent": "pi_1", "amount_total": 2700,
                         "currency": "usd"}, {"latest_charge": {"created": CANCELLED_AT - 60}})
        self.assertEqual(ask(stripe), "left")
        self.assertEqual([method for method, _ in stripe.calls], ["POST", "GET", "GET"], "nothing is refunded or altered")

    def test_one_paid_after_the_cancellation_began_is_reported_with_what_identifies_it(self):
        stripe = Stripe(StripeApiError(400, "not open"),
                        {"status": "complete", "payment_status": "paid", "payment_intent": "pi_1", "amount_total": 2700,
                         "currency": "usd"}, {"latest_charge": {"created": CANCELLED_AT + 3}})
        self.assertEqual(ask(stripe), {"amount_total": 2700, "currency": "usd", "paid_at": CANCELLED_AT + 3,
                                       "payment_intent": "pi_1"})
        self.assertEqual([method for method, _ in stripe.calls], ["POST", "GET", "GET"])

    def test_one_paid_at_a_time_stripe_does_not_say_is_reported_too(self):
        stripe = Stripe(StripeApiError(400, "not open"), {"status": "complete", "payment_status": "paid",
                                                          "amount_total": 900, "currency": "usd"})
        self.assertEqual(ask(stripe)["paid_at"], 0)

    def test_stripes_own_trouble_is_raised_so_it_is_asked_again(self):
        for status in (401, 429, 500, 503):
            with self.subTest(status=status), self.assertRaises(StripeApiError):
                ask(Stripe(StripeApiError(status, "try later")))

    def test_failing_to_read_a_closed_one_is_raised_not_answered_left(self):
        with self.assertRaises(StripeApiError):
            ask(Stripe(StripeApiError(400, "not open"), {"status": "complete", "payment_status": "paid",
                                                         "payment_intent": "pi_1"}, StripeApiError(500, "down")))

    def test_a_tenant_with_no_key_is_a_failure_not_a_success(self):
        with self.assertRaises(RuntimeError):
            expire_checkout("t1", "test", "cs_test_1", CANCELLED_AT, request=Stripe(), credentials=lambda *a: ("", ""))


if __name__ == "__main__":
    unittest.main()
