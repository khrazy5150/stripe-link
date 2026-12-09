"""The payment-confirmation gate (plans/PAYMENT_METHOD_SETTINGS.md §8a, Phase 1).

A Checkout Session can complete before its money arrives -- a delayed method that slipped past the platform
block. Its order is recorded, but nothing that means "this was paid" happens, and the tenant is alerted.
One predicate decides it (`is_confirmed_checkout`, and `is_confirmed_order` for a stored order read later).

The paid side of every test is here too, for each way a buyer actually pays today (card, Link, Klarna, Affirm,
free), so the gate cannot be satisfied by withholding everything.
"""
import contextlib
import io
import json
import unittest

from botocore.exceptions import ClientError

from receipt_fakes import InMemoryReceiptStore
from stripe_link.domain.fulfilment import PAYMENT_NOT_CONFIRMED, order_fulfilment_state, order_gate
from stripe_link.domain.receipting.model import (
    CONFIRMED_CHECKOUT_STATUSES, is_confirmed_checkout, is_confirmed_order)
from stripe_link.domain.receipting.service import Deps
from tests.fakes import FakeDocumentRepository
from tests.test_label_purchase import ORDER, _buy

T = "tenant_gate"
NOW = 1_765_000_000
ALERT = ("Jane completed checkout for USD 39.35, but the payment hasn't been confirmed. "
         "Don't ship or deliver until it is.")


class Mail:
    def __init__(self):
        self.sent = []

    def __call__(self, **kwargs):
        self.sent.append(kwargs)
        return {"MessageId": f"ses-{len(self.sent)}"}


class Ledger:
    def __init__(self):
        self.entries = []

    def append(self, entry):
        self.entries.append(entry)


class ConditionalTable:
    """The raw orders table, with the real `attribute_not_exists(PK)` claim, so a redelivery loses."""

    def __init__(self):
        self.items = {}

    def put_item(self, Item=None, ConditionExpression=None, **kwargs):
        if ConditionExpression and Item["PK"] + Item.get("SK", "") in self.items:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem")
        self.items[Item["PK"] + Item.get("SK", "")] = Item


class Sink:
    def put_item(self, **kwargs):
        pass


def session(payment_status="paid", *, session_id="cs_test_gate", amount=3935, metadata=None):
    return {"livemode": False, "created": NOW, "data": {"object": {
        "id": session_id, "amount_total": amount, "currency": "usd", "payment_status": payment_status,
        "payment_intent": "pi_gate" if amount else None,
        "customer_details": {"email": "jane@example.com", "name": "Jane"},
        "metadata": {"product_name": "Dog Treats", "product_id": "prod_treats", **(metadata or {})}}}}


class World:
    def __init__(self):
        self.store, self.mail, self.orders = InMemoryReceiptStore(), Mail(), ConditionalTable()
        self.ledger = Ledger()
        self.notifications = FakeDocumentRepository("notification_id")
        self.invites = FakeDocumentRepository("invite_id")
        self.products = FakeDocumentRepository("product_id")
        self.products.put({"tenant_id": T, "product_id": "prod_treats", "name": "Dog Treats",
                           "reviews": {"enabled": True}})

    def persist(self, event, *, line_items=None, payment_method=None):
        from handlers.stripe_webhook import persist_checkout_session_completed

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = persist_checkout_session_completed(
                event, tenant_id=T, mode="test", checkout_sessions_table=Sink(), orders_table=self.orders,
                notifications_repo=self.notifications, ledger_repo=self.ledger, invites_repo=self.invites,
                products_repo=self.products, line_items=line_items, receipts=self.store,
                receipt_deps=Deps(mailer=self.mail, email_context=lambda *a, **k: {"business_name": "Acme"}),
                actual_fees={"payment_method": payment_method} if payment_method else None,
                now_fn=lambda: NOW)
        result["log"] = out.getvalue()
        return result

    def notification(self, session_id="cs_test_gate"):
        return self.notifications.get(T, f"notif_{session_id}")


class ThePredicateTests(unittest.TestCase):
    def test_a_checkout_is_confirmed_only_when_stripe_says_paid_or_nothing_was_owed(self):
        self.assertEqual(CONFIRMED_CHECKOUT_STATUSES, ("paid", "no_payment_required"))
        for status in ("paid", "no_payment_required"):
            self.assertTrue(is_confirmed_checkout(status), status)
        for status in ("unpaid", "", None, "processing", "PAID"):
            self.assertFalse(is_confirmed_checkout(status), status)

    def test_a_stored_order_stays_confirmed_after_a_refund_or_dispute_moved_its_status(self):
        for status in ("paid", "no_payment_required", "completed", "partially_refunded", "refunded",
                       "disputed", "cancelled"):
            self.assertTrue(is_confirmed_order({"status": status}), status)
        # payment_status outranks status, as the refund aggregates write it.
        self.assertTrue(is_confirmed_order({"status": "paid", "payment_status": "partially_refunded"}))

    def test_a_stored_order_is_refused_on_an_unlisted_status_not_passed(self):
        """An allowlist: an absent or unknown status is not proof of payment."""
        for order in ({"status": "unpaid"}, {"status": "payment_failed"}, {"status": "requires_action"},
                      {"status": "processing"}, {}, None):
            self.assertFalse(is_confirmed_order(order), order)


class UnconfirmedCheckoutTests(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.result = self.world.persist(session("unpaid"))

    def test_the_order_and_its_payment_reference_are_preserved_with_stripes_status(self):
        self.assertEqual(self.result["status"], "stored")
        (order,) = self.world.orders.items.values()
        self.assertEqual(order["order_id"], "order_cs_test_gate")
        self.assertEqual(order["status"], "unpaid")
        self.assertEqual(order["session_id"], "cs_test_gate")
        self.assertEqual(order["payment_intent_id"], "pi_gate")
        self.assertEqual(order["amount_total"], 3935)

    def test_the_order_says_nothing_was_paid_and_nothing_is_refundable(self):
        """It used to be stamped `payment_status: "paid"` beside `status: "unpaid"`, and every reader that
        checks payment_status first believed it."""
        (order,) = self.world.orders.items.values()
        self.assertEqual(order["payment_status"], "unpaid")
        self.assertEqual((order["amount_paid"], order["refundable_amount"]), (0, 0))
        self.assertFalse(is_confirmed_order(order))

    def test_the_download_endpoint_refuses_it(self):
        from unittest import mock

        from handlers.downloads import serve_handler

        (order,) = self.world.orders.items.values()
        orders = FakeDocumentRepository("order_id")
        orders.put({**order, "product": {"product_id": "prod_treats"}})
        with mock.patch.dict("os.environ", {"MEDIA_BUCKET": "bucket"}), \
                mock.patch("handlers.downloads._media_bucket", return_value="bucket"):
            result = serve_handler({"httpMethod": "GET", "queryStringParameters": {
                "tenant_id": T, "session_id": "cs_test_gate", "product_id": "prod_treats"}},
                None, orders_repo=orders, products_repo=self.world.products, s3_client=object())
        self.assertEqual(result["statusCode"], 403)
        self.assertEqual(json.loads(result["body"])["error"], "not_purchased")

    def test_no_paid_receipt_is_written_or_sent(self):
        self.assertEqual(self.result["receipt"], {"status": "skipped", "reason": "payment_not_confirmed"})
        self.assertEqual(self.world.store.of_type("receipt"), [])
        self.assertEqual(self.world.mail.sent, [])

    def test_the_books_do_not_count_it(self):
        self.assertEqual(self.world.ledger.entries, [])
        self.assertNotIn("ledger_entry", self.result["written"])

    def test_no_review_invite_is_planned(self):
        self.assertEqual(self.world.invites.documents, {})

    def test_the_tenant_gets_the_alert_instead_of_new_sale(self):
        note = self.world.notification()
        self.assertEqual(note["type"], "payment_unconfirmed")
        self.assertEqual(note["title"], "Payment not confirmed")
        self.assertEqual(note["message"], ALERT)
        self.assertEqual(note["severity"], "warning")
        self.assertEqual(note["related"]["order_id"], "order_cs_test_gate")

    def test_operators_get_one_searchable_line_without_buyer_details(self):
        self.assertIn("[webhook] payment_unconfirmed tenant=tenant_gate session=cs_test_gate status=unpaid",
                      self.result["log"])
        self.assertNotIn("jane@example.com", self.result["log"])

    def test_a_redelivery_is_a_duplicate_and_alerts_once(self):
        again = self.world.persist(session("unpaid"))
        self.assertEqual(again["status"], "duplicate")
        self.assertNotIn("payment_unconfirmed", again["log"])
        self.assertEqual(len(self.world.orders.items), 1)
        self.assertEqual(len(self.world.notifications.documents), 1)
        self.assertEqual(self.world.ledger.entries, [])

    def test_the_label_button_and_the_label_endpoint_both_refuse_it(self):
        (order,) = self.world.orders.items.values()
        self.assertIn(PAYMENT_NOT_CONFIRMED, order_gate(order))
        self.assertFalse(order_fulfilment_state(order)["eligible"])
        result, shipments, sent = _buy(orders=[{**ORDER, "payment_status": "", "status": "unpaid"}])
        self.assertEqual(result["statusCode"], 409)
        body = json.loads(result["body"])
        self.assertEqual(body["error"], "payment_not_confirmed")
        self.assertEqual(body["message"], "This order's payment hasn't been confirmed. Don't ship it yet.")
        self.assertEqual(shipments.rows, [])  # nothing claimed, nothing bought
        self.assertEqual(sent, [])


class ConfirmedCheckoutTests(unittest.TestCase):
    """Every way a buyer pays today still gets the whole paid path."""

    METHODS = {
        "card": {"type": "card", "brand": "visa", "last4": "4242"},
        "link": {"type": "link"},
        "link_card": {"type": "card", "brand": "visa", "last4": "4242", "wallet": "link"},
        "klarna": {"type": "klarna"},
        "affirm": {"type": "affirm"},
    }

    def test_each_payment_method_gets_receipt_ledger_invite_and_new_sale(self):
        for name, method in self.METHODS.items():
            with self.subTest(name):
                world = World()
                result = world.persist(session("paid"), payment_method=method)
                self.assertEqual(result["receipt"], {"status": "submitted"})
                self.assertEqual(len(world.mail.sent), 1)
                self.assertEqual(len(world.ledger.entries), 1)
                self.assertEqual(world.ledger.entries[0]["stripe"]["payment_intent_id"], "pi_gate")
                self.assertEqual(len(world.invites.documents), 1)
                self.assertEqual(world.notification()["title"], "New sale")
                self.assertNotIn("payment_unconfirmed", result["log"])
                self.assertEqual(world.store.order(T, "test", "order_cs_test_gate")["payment_method"], method)

    def test_an_order_bump_is_itemized_and_counted_in_full(self):
        world = World()
        lines = [{"description": "Dog Treats", "amount_subtotal": 2381, "amount_total": 2381, "quantity": 1,
                  "price": {"id": "price_treats"}},
                 {"description": "Puppy Dog Bowl", "amount_subtotal": 1554, "amount_total": 1554, "quantity": 1,
                  "price": {"id": "price_bowl"}}]
        world.persist(session("paid", metadata={"order_bump_ids": "price_bowl"}), line_items=lines)
        self.assertIn("Puppy Dog Bowl", world.mail.sent[0]["text"])
        self.assertEqual(len(world.ledger.entries), 1)

    def test_an_unpaid_order_bump_checkout_is_gated_like_any_other(self):
        world = World()
        world.persist(session("unpaid", metadata={"order_bump_ids": "price_bowl"}))
        self.assertEqual((world.ledger.entries, world.mail.sent), ([], []))
        self.assertEqual(world.notification()["type"], "payment_unconfirmed")

    def test_a_free_checkout_is_confirmed_and_gets_its_receipt(self):
        """`no_payment_required` is how a free download's link reaches the buyer."""
        world = World()
        result = world.persist(session("no_payment_required", amount=0))
        self.assertEqual(result["receipt"], {"status": "submitted"})
        self.assertEqual(world.notification()["title"], "New sale")
        self.assertNotIn("payment_unconfirmed", result["log"])
        self.assertTrue(is_confirmed_order(world.store.order(T, "test", "order_cs_test_gate")))

    def test_a_redelivered_paid_event_writes_nothing_twice(self):
        world = World()
        world.persist(session("paid"))
        self.assertEqual(world.persist(session("paid"))["status"], "duplicate")
        self.assertEqual((len(world.mail.sent), len(world.ledger.entries)), (1, 1))

    def test_a_paid_order_can_have_a_label_bought(self):
        result, _, _ = _buy()
        self.assertEqual(result["statusCode"], 201)

    def test_a_partially_refunded_order_can_still_have_a_label_bought(self):
        result, _, _ = _buy(orders=[{**ORDER, "payment_status": "partially_refunded"}])
        self.assertEqual(result["statusCode"], 201)


class PostPurchaseTests(unittest.TestCase):
    """Upsells and downsells share one settlement path; its own gate predates this one and is kept."""

    def test_an_unpaid_post_purchase_checkout_is_left_awaiting_payment(self):
        from handlers.stripe_webhook import settle_post_purchase_checkout

        for offer_kind in ("upsell", "downsell"):
            with self.subTest(offer_kind):
                store = InMemoryReceiptStore()
                outcome = settle_post_purchase_checkout(
                    {"id": "cs_pp", "payment_status": "unpaid",
                     "metadata": {"post_purchase": "checkout", "original_session_id": "cs_orig",
                                  "offer_kind": offer_kind}},
                    tenant_id=T, mode="test", receipts=store)
                self.assertEqual(outcome["post_purchase"], "awaiting_payment")
                self.assertEqual(store.of_type("receipt"), [])

    def test_the_off_session_charge_records_a_succeeded_payment_as_paid_and_nothing_else(self):
        import inspect

        from handlers import upsell

        source = inspect.getsource(upsell)
        self.assertIn('"status": "paid" if payment_intent.get("status") == "succeeded" else', source)


def _service_event(payment_status, *, appointment_id=""):
    metadata = {"service_id": "svc_1", "booking_flow": "pay_then_book",
                "service_lines": json.dumps([{"service_id": "svc_1", "service_name": "Tax Prep",
                                              "unit_amount": 15000, "booking_flow": "pay_then_book",
                                              "fulfillment_mode": "scheduled", "duration_minutes": 60}])}
    if appointment_id:
        metadata = {"appointment_id": appointment_id}
    return {"type": "checkout.session.completed", "data": {"object": {
        "id": "cs_svc", "payment_intent": "pi_svc", "payment_status": payment_status, "amount_total": 15000,
        "currency": "usd", "customer_details": {"name": "Casey", "email": "c@example.com"},
        "metadata": metadata}}}


class ServicePurchaseTests(unittest.TestCase):
    def test_an_unpaid_service_purchase_creates_no_appointment_and_no_credits(self):
        from handlers.stripe_webhook import persist_service_purchase

        appointments, credits = FakeDocumentRepository("appointment_id"), FakeDocumentRepository("credit_id")
        result = persist_service_purchase(_service_event("unpaid"), tenant_id=T, mode="test",
                                          appointments_repo=appointments, credits_repo=credits,
                                          invoices_repo=FakeDocumentRepository("invoice_id"), now_fn=lambda: NOW)
        self.assertEqual(result, {"status": "skipped", "reason": "payment_not_confirmed"})
        self.assertEqual((appointments.documents, credits.documents), ({}, {}))

    def test_a_paid_service_purchase_still_creates_its_appointment(self):
        from handlers.stripe_webhook import persist_service_purchase

        appointments = FakeDocumentRepository("appointment_id")
        result = persist_service_purchase(_service_event("paid"), tenant_id=T, mode="test",
                                          appointments_repo=appointments,
                                          invoices_repo=FakeDocumentRepository("invoice_id"), now_fn=lambda: NOW)
        self.assertEqual(result["status"], "awaiting_schedule")
        self.assertEqual(len(appointments.documents), 1)


class AppointmentCheckoutTests(unittest.TestCase):
    def setUp(self):
        self.appointments = FakeDocumentRepository("appointment_id")
        self.held = {"tenant_id": T, "appointment_id": "appt_1", "status": "reserved", "payment_status": "unpaid",
                     "hold_expires_at": NOW + 600, "customer": {"email": "c@example.com"},
                     "services": [{"service_id": "svc_1", "service_name": "Tax Prep"}]}
        self.appointments.put(self.held)
        self.notifications = FakeDocumentRepository("notification_id")
        self.ledger = Ledger()

    def run_it(self, payment_status):
        from handlers.stripe_webhook import persist_appointment_paid

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = persist_appointment_paid(
                _service_event(payment_status, appointment_id="appt_1"), tenant_id=T, appointment_id="appt_1",
                mode="test", appointments_repo=self.appointments, ledger_repo=self.ledger,
                notifications_repo=self.notifications, services_repo=FakeDocumentRepository("service_id"),
                fulfillers_repo=FakeDocumentRepository("fulfiller_id"),
                connections_repo=FakeDocumentRepository("connection_id"),
                tenant_repo=FakeDocumentRepository("tenant_id"), mailer_send=lambda **k: None,
                now_fn=lambda: NOW)
        return result, out.getvalue()

    def test_an_unpaid_appointment_checkout_leaves_the_appointment_as_it_was(self):
        result, log = self.run_it("unpaid")
        self.assertEqual(result["reason"], "payment_not_confirmed")
        self.assertEqual(self.appointments.get(T, "appt_1"), self.held)
        self.assertEqual(self.ledger.entries, [])
        (note,) = self.notifications.documents.values()
        self.assertEqual(note["type"], "payment_unconfirmed")
        self.assertEqual(note["related"]["appointment_id"], "appt_1")
        self.assertIn("payment_unconfirmed tenant=tenant_gate session=cs_svc status=unpaid", log)
        self.assertNotIn("c@example.com", log)

    def test_a_paid_appointment_checkout_is_still_booked_paid_and_counted(self):
        result, _ = self.run_it("paid")
        self.assertEqual(result["status"], "booked")
        self.assertEqual(self.appointments.get(T, "appt_1")["payment_status"], "paid")
        self.assertEqual(len(self.ledger.entries), 1)


if __name__ == "__main__":
    unittest.main()
