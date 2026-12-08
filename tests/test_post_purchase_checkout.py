"""plans/POST_PURCHASE_PAYMENT_PATHS.md Phase 2: one funnel engine, two payment paths.

A buyer with nothing reusable saved (Klarna, Affirm...) is sent to Stripe's own page for the SAME offer, and
the paid session settles onto the ORIGINAL order -- same attempt, same order id, same receipt group.
"""
import json
import unittest
from urllib.parse import parse_qs

from handlers.stripe_webhook import settle_post_purchase_checkout
from handlers.upsell import CHECKOUT_WINDOW, NO_ONE_CLICK_MESSAGE, handler
from receipt_fakes import InMemoryReceiptStore
from stripe_link.domain.receipting.service import Deps
from stripe_link.receipt_gateways import checkout_session_outcome
from test_upsell_handler import (FakeCipher, FakeRepository, FakeStripeKeysRepository, FakeStripeOpener,
                                 ProcessUpsellTests, http_error)

NOW = 1_781_230_000
PARENT = "order_cs_test_123"
ORDER = "order_cs_test_123_upsell_1"
SUCCESS = "https://api.example.com/pages/page_1/post-checkout/next?outcome=accept&step_id=1"
CANCEL = "https://shop.example.com/page_1__upsell_1/index.html?session_id=cs_test_123"


def nothing_saved(more=None):
    return FakeStripeOpener({
        ("GET", "/v1/customers/cus_123"): {"id": "cus_123", "invoice_settings": {}},
        ("GET", "/v1/payment_methods"): {"data": []},
        # The original checkout, as Stripe's account defaults resolved it.
        ("GET", "/v1/checkout/sessions/cs_test_123"): {"id": "cs_test_123",
                                                        "payment_method_types": ["card", "klarna", "link", "cashapp"]},
        ("POST", "/v1/checkout/sessions"): {"id": "cs_test_up1", "url": "https://checkout.stripe.com/c/pay/cs_test_up1",
                                            "expires_at": NOW + CHECKOUT_WINDOW},
        **(more or {}),
    })


def sessions_created(opener):
    return [parse_qs(r.data.decode()) for r in opener.requests
            if r.full_url.endswith("/v1/checkout/sessions") and r.data]


class CheckoutFallbackTests(unittest.TestCase):
    def setUp(self):
        ProcessUpsellTests.setUp(self)
        self.receipts = InMemoryReceiptStore()
        self.clock = NOW

    tearDown = ProcessUpsellTests.tearDown

    def handle(self, opener, **body):
        payload = {"tenant_id": "tenant_demo", "session_id": "cs_test_123", "offer_id": "offer_creatine_upsell",
                   "customer_id": "cus_123", "customer": {"name": "Ada Buyer", "email": "ada@example.com"},
                   "success_url": SUCCESS, "cancel_url": CANCEL, **body}
        return handler(
            {"httpMethod": "POST", "body": json.dumps({k: v for k, v in payload.items() if v is not None})}, None,
            offers_repo=FakeRepository("offer_id", [self.offer]),
            products_repo=FakeRepository("product_id", [self.product]),
            stripe_repo=FakeStripeKeysRepository(), tenant_repo=self.tenant_repo, orders_repo=self.orders_repo,
            customers_repo=self.customers_repo, secret_cipher=FakeCipher(), opener=opener,
            receipts=self.receipts, now_fn=lambda: self.clock)

    def group(self):
        return self.receipts.get("tenant_demo", "test", f"GROUP#{PARENT}")

    def test_nothing_saved_sends_the_buyer_to_checkout_for_the_same_offer(self):
        opener = nothing_saved()
        response = self.handle(opener)
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(json.loads(response["body"])["upsell"], {
            "order_id": ORDER, "status": "checkout_required",
            "checkout_url": "https://checkout.stripe.com/c/pay/cs_test_up1"})
        # Nothing was charged off-session.
        self.assertFalse([r for r in opener.requests if r.full_url.endswith("/payment_intents")])

        (session,) = sessions_created(opener)
        self.assertEqual(session["mode"], ["payment"])
        self.assertEqual(session["customer"], ["cus_123"])
        self.assertEqual(session["success_url"], [SUCCESS])
        self.assertEqual(session["cancel_url"], [CANCEL])
        self.assertEqual(session["line_items[0][price_data][unit_amount]"], ["2700"])
        self.assertNotIn("Upsell", session["line_items[0][price_data][product_data][name]"][0])
        self.assertEqual(session["metadata[post_purchase]"], ["checkout"])
        self.assertEqual(session["metadata[original_session_id]"], ["cs_test_123"])
        # The PaymentIntent carries the order id, as a one-click charge does, for refunds and the fee true-up.
        self.assertEqual(session["payment_intent_data[metadata][order_id]"], [ORDER])
        self.assertEqual(session["payment_method_options[card][setup_future_usage]"], ["off_session"])
        self.assertNotIn("payment_intent_data[setup_future_usage]", session)  # would 400 a BNPL session
        # The choices the first checkout gave (Klarna included), minus Link: a card paid through Link is
        # recorded as "link" with its number hidden, even from the merchant.
        self.assertEqual([session[f"payment_method_types[{i}]"][0] for i in range(3)], ["card", "klarna", "cashapp"])
        self.assertNotIn("payment_method_types[3]", session)
        self.assertNotIn("payment_method_options[link][setup_future_usage]", session)
        self.assertEqual(session["expires_at"], [str(NOW + CHECKOUT_WINDOW)])

        attempt = self.group()["attempt"]
        self.assertEqual(attempt["state"], "open")
        self.assertEqual(attempt["kind"], "checkout")
        self.assertEqual(attempt["checkout_session_id"], "cs_test_up1")
        self.assertGreater(int(attempt["lease_until"]), NOW + CHECKOUT_WINDOW)
        self.assertIsNone(self.receipts.order("tenant_demo", "test", ORDER))  # not paid yet

    def test_a_page_too_old_to_send_return_urls_gets_a_plain_refusal(self):
        response = self.handle(nothing_saved(), success_url=None, cancel_url=None)
        self.assertEqual(response["statusCode"], 409)
        body = json.loads(response["body"])
        self.assertEqual(body["error"], "payment_method_unavailable")
        self.assertEqual(body["message"], NO_ONE_CLICK_MESSAGE)
        self.assertNotIn("saved payment method", body["message"])

    def test_clicking_again_returns_the_same_checkout_not_a_second_one(self):
        self.handle(nothing_saved())
        self.clock += 120
        opener = nothing_saved()
        response = self.handle(opener)
        self.assertEqual(json.loads(response["body"])["upsell"]["checkout_url"],
                         "https://checkout.stripe.com/c/pay/cs_test_up1")
        self.assertEqual(sessions_created(opener), [])

    def test_a_different_offer_expires_the_abandoned_checkout_and_opens_its_own(self):
        self.handle(nothing_saved())
        first_token = self.group()["attempt"]["claim_token"]
        opener = nothing_saved({("POST", "/v1/checkout/sessions/cs_test_up1/expire"): {"status": "expired"}})
        response = self.handle(opener, sequence=2)
        self.assertEqual(json.loads(response["body"])["upsell"]["order_id"], "order_cs_test_123_upsell_2")
        self.assertTrue([r for r in opener.requests if r.full_url.endswith("/cs_test_up1/expire")])
        self.assertEqual(len(sessions_created(opener)), 1)
        self.assertNotEqual(self.group()["attempt"]["claim_token"], first_token)
        self.assertEqual(self.group()["attempt"]["sequence"], 2)

    def test_an_abandoned_checkout_that_was_actually_paid_is_never_closed_under_the_webhook(self):
        self.handle(nothing_saved())
        opener = nothing_saved({("POST", "/v1/checkout/sessions/cs_test_up1/expire"):
                                  http_error(400, {"message": "Only open sessions can be expired."})})
        response = self.handle(opener, sequence=2)
        self.assertEqual(response["statusCode"], 409)
        self.assertEqual(json.loads(response["body"])["error"], "payment_in_progress")
        self.assertEqual(self.group()["attempt"]["state"], "open")
        self.assertEqual(sessions_created(opener), [])

    def test_a_session_stripe_refuses_closes_the_attempt(self):
        opener = nothing_saved({("POST", "/v1/checkout/sessions"): http_error(400, {"message": "no"})})
        response = self.handle(opener)
        self.assertEqual(response["statusCode"], 502)
        self.assertEqual(self.group()["attempt"]["state"], "closed")

    # ---- the webhook settles it ------------------------------------------------------------------------

    def settle(self, payment_status="paid", session_id="cs_test_up1", method=None):
        self.recorded, self.notices = [], []
        deps = Deps(after_upsell_recorded=self.recorded.append,
                    notify=lambda t, m, record: self.notices.append(record))
        session = {"id": session_id, "payment_status": payment_status, "payment_intent": "pi_klarna",
                   "metadata": {"post_purchase": "checkout", "original_session_id": "cs_test_123",
                                "order_id": ORDER}}
        return settle_post_purchase_checkout(
            session, tenant_id="tenant_demo", mode="test",
            actual_fees={"payment_method": method or {"type": "klarna"}, "stripe_fee": 99},
            receipts=self.receipts, deps=deps, now_fn=lambda: NOW + 300)

    def test_a_paid_session_records_the_offer_on_the_original_order(self):
        self.handle(nothing_saved())
        self.assertEqual(self.settle()["post_purchase"], "recorded")
        order = self.receipts.order("tenant_demo", "test", ORDER)
        self.assertEqual(order["status"], "paid")
        self.assertEqual(order["payment_intent_id"], "pi_klarna")
        self.assertEqual(order["payment_method"], {"type": "klarna"})
        self.assertEqual(int(order["amount_total"]), 2700)
        group = self.group()
        self.assertEqual(list(group["payments"]), ["pi_klarna"])
        self.assertEqual(group["attempt"]["state"], "resolved")
        self.assertEqual([o["order_id"] for o in self.recorded], [ORDER])  # ledger + customer history

    def test_a_redelivered_event_records_once(self):
        self.handle(nothing_saved())
        self.settle()
        self.assertEqual(self.settle()["post_purchase"], "duplicate")
        self.assertEqual(self.recorded, [])

    def test_an_unpaid_completion_waits_for_the_money(self):
        self.handle(nothing_saved())
        self.assertEqual(self.settle(payment_status="unpaid")["post_purchase"], "awaiting_payment")
        self.assertIsNone(self.receipts.order("tenant_demo", "test", ORDER))
        self.assertEqual(self.group()["attempt"]["state"], "open")

    def test_a_paid_session_nobody_can_match_raises_the_alarm(self):
        self.handle(nothing_saved())
        self.assertEqual(self.settle(session_id="cs_test_stranger")["post_purchase"], "unknown_session")
        self.assertEqual([n["kind"] for n in self.notices], ["unconfirmed_upsell_payment"])
        self.assertIsNone(self.receipts.order("tenant_demo", "test", ORDER))


class FallbackPayloadTests(unittest.TestCase):
    """What Stripe's page shows and records for the fallback (found in the 2026-12-08 dev test)."""

    ADDRESS = {"name": "Ada Buyer", "phone": "+15555550123", "street1": "1493 Osage St", "street2": "Apt 542-A",
               "city": "Denver", "state": "CO", "postal_code": "80204", "country": "US"}

    def payload(self, **kw):
        from handlers.upsell import checkout_fallback_payload

        return checkout_fallback_payload(
            {"description": "Creatine Gummies", "metadata[order_id]": ORDER}, customer_id="cus_1", currency="usd",
            product_name="Creatine Gummies", subtotal=2531, shipping_amount=0, sequence=1, success_url=SUCCESS,
            cancel_url=CANCEL, **kw)

    def test_a_physical_offer_says_where_it_ships_and_gives_stripe_the_address(self):
        payload = self.payload(ships_to=self.ADDRESS)
        self.assertEqual(payload["line_items[0][price_data][product_data][description]"],
                         "Ships to 1493 Osage St, Apt 542-A, Denver, CO 80204")
        self.assertEqual(payload["payment_intent_data[shipping][name]"], "Ada Buyer")
        self.assertEqual(payload["payment_intent_data[shipping][address][postal_code]"], "80204")
        self.assertNotIn("shipping_address_collection[allowed_countries][0]", payload)  # never asked again

    def test_a_digital_offer_says_nothing_about_shipping(self):
        payload = self.payload(ships_to=None)
        self.assertNotIn("line_items[0][price_data][product_data][description]", payload)
        self.assertFalse([k for k in payload if k.startswith("payment_intent_data[shipping]")])

    def test_installments_stay_but_link_never_rides_in(self):
        payload = self.payload(bnpl_types=["klarna", "link", "affirm"])
        types = [v for k, v in sorted(payload.items()) if k.startswith("payment_method_types[")]
        self.assertEqual(types, ["card", "klarna", "affirm"])

    def test_a_refused_method_list_retries_with_card_alone_not_the_account_defaults(self):
        from handlers.upsell import _create_fallback_session

        opener = FakeStripeOpener({("POST", "/v1/checkout/sessions"): http_error(400, {"message": "klarna off"})})
        calls = []

        def flaky(request, timeout=20):
            calls.append(parse_qs(request.data.decode()))
            if len(calls) == 1:
                return opener(request, timeout)
            return FakeStripeOpener({("POST", "/v1/checkout/sessions"): {"id": "cs_ok"}})(request, timeout)

        session = _create_fallback_session(self.payload(bnpl_types=["klarna"]), api_key="sk_test", stripe_account="",
                                           opener=flaky)
        self.assertEqual(session["id"], "cs_ok")
        retry = calls[1]
        self.assertEqual([v[0] for k, v in retry.items() if k.startswith("payment_method_types[")], ["card"])


class CheckoutSessionOutcomeTests(unittest.TestCase):
    """Recovery's reading of a retrieved session (§4d)."""

    def test_paid_is_succeeded_with_the_method(self):
        found = checkout_session_outcome({
            "status": "complete", "payment_status": "paid",
            "payment_intent": {"id": "pi_1", "latest_charge": {"payment_method_details": {
                "type": "card", "card": {"brand": "visa", "last4": "4242"}}}}})
        self.assertEqual(found["status"], "succeeded")
        self.assertEqual(found["payment_intent"]["id"], "pi_1")
        self.assertEqual(found["payment_method"], {"type": "card", "brand": "visa", "last4": "4242"})

    def test_expired_is_failed(self):
        self.assertEqual(checkout_session_outcome({"status": "expired"})["status"], "failed")

    def test_open_or_unsettled_is_processing(self):
        self.assertEqual(checkout_session_outcome({"status": "open"})["status"], "processing")
        self.assertEqual(checkout_session_outcome({"status": "complete", "payment_status": "unpaid"})["status"],
                         "processing")


if __name__ == "__main__":
    unittest.main()


class WebhookRoutingTests(unittest.TestCase):
    """The real handler sends a post-purchase session to the settle path, never to "a new order"."""

    def test_a_post_purchase_session_is_settled_not_written_as_a_new_order(self):
        from test_webhook_real_payloads_end_to_end import OrdersTable, deliver

        notices, orders_table = [], OrdersTable()
        event = {"id": "evt_pp_1", "type": "checkout.session.completed", "account": "acct_pp", "livemode": False,
                 "created": NOW, "data": {"object": {
                     "id": "cs_test_pp", "object": "checkout.session", "payment_status": "paid",
                     "status": "complete", "payment_intent": "pi_pp", "livemode": False,
                     "metadata": {"post_purchase": "checkout", "original_session_id": "cs_test_123",
                                  "order_id": ORDER, "tenant_id": "t_fixture"}}}}
        response = deliver(event, repos={
            "receipts": InMemoryReceiptStore(), "orders_table": orders_table,
            "receipt_deps": Deps(notify=lambda t, m, record: notices.append(record)),
            "actual_fees_fetcher": lambda session: {"payment_method": {"type": "klarna"}}})
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(orders_table.items, {})  # no "order_cs_test_pp" was invented
        # Nothing to match in an empty store: paid money is never dropped silently.
        self.assertEqual([n["kind"] for n in notices], ["unconfirmed_upsell_payment"])
