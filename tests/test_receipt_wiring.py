"""The receipts domain wired into its four functions (plans/CUSTOMER_RECEIPTS.md Phase 1), and the DynamoDB
store's rendering of the write vocabulary."""
import json
import time
import unittest
from urllib.parse import urlparse

from receipt_fakes import InMemoryReceiptStore
from stripe_link.domain.receipting import model
from stripe_link.domain.receipting.service import Deps, record_upsell_payment
from stripe_link.domain.receipting.writes import ABSENT, ORDERS, RECEIPTS, Check, Put, TransactionCancelled

T = "tenant_demo"


class Mail:
    def __init__(self):
        self.sent = []

    def __call__(self, **kwargs):
        self.sent.append(kwargs)
        return {"MessageId": f"ses-{len(self.sent)}"}


def deps(mail):
    return Deps(mailer=mail, email_context=lambda *a, **k: {"business_name": "Acme", "support_email": "h@acme.test"})


class _Table:
    """A raw orders table for the unconfirmed path, which still claims the order the old way."""

    def __init__(self):
        self.items = []

    def put_item(self, Item=None, **kwargs):
        self.items.append(Item)


def session_event(payment_status="paid", session_id="cs_test_wire"):
    return {"livemode": False, "data": {"object": {
        "id": session_id, "amount_total": 3935, "currency": "usd", "payment_status": payment_status,
        "payment_intent": "pi_wire", "customer_details": {"email": "jane@example.com", "name": "Jane"},
        "total_details": {"amount_shipping": 699}, "shipping_cost": {"amount_total": 699},
        "metadata": {"product_name": "Dog Treats", "order_bump_ids": "price_bowl"}}}}


LINES = [{"description": "Dog Treats", "amount_subtotal": 1682, "amount_total": 1682, "quantity": 1,
          "price": {"id": "price_treats"}},
         {"description": "Puppy Dog Bowl", "amount_subtotal": 1554, "amount_total": 1554, "quantity": 1,
          "price": {"id": "price_bowl"}}]


class CheckoutWebhookTests(unittest.TestCase):
    def persist(self, store, mail, event=None, orders_table=None):
        from handlers.stripe_webhook import persist_checkout_session_completed

        return persist_checkout_session_completed(
            event or session_event(), tenant_id=T, mode="test", checkout_sessions_table=_Table(),
            orders_table=orders_table or _Table(), line_items=LINES, receipts=store, receipt_deps=deps(mail),
            now_fn=lambda: 1_765_000_000)

    def test_a_paid_checkout_writes_order_and_receipt_together_and_sends_it(self):
        store, mail = InMemoryReceiptStore(), Mail()
        result = self.persist(store, mail)
        self.assertEqual(result["status"], "stored")
        self.assertEqual(result["receipt"], {"status": "submitted"})
        self.assertIsNotNone(store.order(T, "test", "order_cs_test_wire"))
        self.assertEqual(len(mail.sent), 1)
        self.assertIn("Puppy Dog Bowl: USD 15.54", mail.sent[0]["text"])
        self.assertIn("Total paid: USD 39.35", mail.sent[0]["text"])
        self.assertIn("Shipping: USD 6.99", mail.sent[0]["text"])
        self.assertEqual(mail.sent[0]["tags"]["mode"], "test")

    def test_the_receipt_says_when_it_was_paid_not_when_checkout_opened(self):
        # Found on the first dev checkout: the receipt showed the session's creation, 8 minutes early.
        store, mail = InMemoryReceiptStore(), Mail()
        event = session_event()
        event["created"] = 1_765_000_500
        event["data"]["object"]["created"] = 1_765_000_000
        self.persist(store, mail, event)
        receipt = store.get(T, "test", "RECEIPT#order_cs_test_wire#CHECKOUT")
        self.assertEqual(receipt["snapshot"]["payments"][0]["paid_at"], 1_765_000_500)

    def test_a_redelivered_event_is_a_duplicate_with_no_second_receipt(self):
        store, mail = InMemoryReceiptStore(), Mail()
        self.persist(store, mail)
        self.assertEqual(self.persist(store, mail)["status"], "duplicate")
        self.assertEqual(len(mail.sent), 1)
        self.assertEqual(len(store.of_type("receipt")), 1)

    def test_an_unpaid_completion_records_its_order_and_gets_no_paid_receipt(self):
        store, mail, orders = InMemoryReceiptStore(), Mail(), _Table()
        result = self.persist(store, mail, session_event("unpaid"), orders_table=orders)
        self.assertEqual(result["receipt"], {"status": "skipped", "reason": "payment_not_confirmed"})
        self.assertEqual([i["order_id"] for i in orders.items], ["order_cs_test_wire"])
        self.assertEqual(store.of_type("receipt"), [])
        self.assertEqual(mail.sent, [])


class PostCheckoutSignalTests(unittest.TestCase):
    def setUp(self):
        from tests.test_post_checkout_handler import SequenceRoutingTests

        self.routing = SequenceRoutingTests()
        self.routing.setUp()
        self.store = InMemoryReceiptStore()
        record_upsell_payment(self.store, tenant_id=T, mode="live", parent_order_id="order_cs_live_1",
                              order={"tenant_id": T, "order_id": "order_cs_live_1_upsell_1", "amount_total": 1662,
                                     "currency": "usd", "payment_intent_id": "pi_u1", "created_at": "1765000000",
                                     "customer": {"email": "jane@example.com"}}, now=int(time.time()))

    def call(self, step_id):
        from handlers.post_checkout import handler

        params = {"tenant_id": T, "mode": "live", "outcome": "accept", "step_id": step_id, "session_id": "cs_live_1"}
        return handler({"httpMethod": "GET", "pathParameters": {"page_id": "page_entry"}, "queryStringParameters": params},
                       None, repository=self.routing.pages, pages_domain="pages.example.com",
                       offers_repo=self.routing.offers, products_repo=self.routing.products, receipts=self.store)

    def group(self):
        return self.store.get(T, "live", "GROUP#order_cs_live_1")

    def test_a_mid_funnel_hop_is_activity_not_the_end(self):
        self.call("1")
        self.assertNotIn("funnel_ended_at", self.group())

    def test_the_thank_you_hop_ends_the_funnel_and_redirects_regardless(self):
        response = self.call("2")
        self.assertEqual(urlparse(response["headers"]["Location"]).path, "/page_entry__thank_you/index.html")
        self.assertIn("funnel_ended_at", self.group())
        # No checkout recorded in this fixture, so the update correctly waits for receipt #1.
        self.assertEqual(self.group()["hold_until"], self.group()["updated_at"] + model.AWAITING_CHECKOUT_RECHECK)

    def test_a_receipts_failure_never_breaks_the_redirect(self):
        self.store.fail_with = ["AccessDenied"]
        self.assertEqual(self.call("2")["statusCode"], 303)


class ResendRouteTests(unittest.TestCase):
    def setUp(self):
        from handlers.stripe_webhook import persist_checkout_session_completed

        self.store, self.mail = InMemoryReceiptStore(), Mail()
        persist_checkout_session_completed(
            session_event(), tenant_id=T, mode="test", checkout_sessions_table=_Table(), orders_table=_Table(),
            line_items=LINES, receipts=self.store, receipt_deps=deps(self.mail), now_fn=lambda: 1_765_000_000)

    def call(self, method, tenant=T, body=None, resource="/orders/{order_id}/receipt/resend"):
        from handlers.orders import handler

        event = {"httpMethod": method, "resource": resource, "pathParameters": {"order_id": "order_cs_test_wire"},
                 "queryStringParameters": {"tenant_id": tenant, "mode": "test"},
                 "body": json.dumps(body) if body is not None else None}

        class Orders:
            def get(self, tenant_id, order_id):
                return {"tenant_id": tenant_id, "order_id": order_id, "session_id": "cs_test_wire"} if tenant_id == T else None
        return handler(event, None, repository=Orders(), receipts=self.store, receipt_deps=deps(self.mail),
                       now_fn=lambda: 1_765_000_500)

    def test_resend_to_a_corrected_address_sends_the_same_snapshot(self):
        response = self.call("POST", body={"email": "jane.doe@example.com"})
        self.assertEqual(response["statusCode"], 200)
        body = json.loads(response["body"])
        self.assertEqual([d["reason"] for d in body["receipts"][0]["deliveries"]], ["initial", "corrected_address"])
        self.assertEqual(self.mail.sent[1]["to"], "jane.doe@example.com")
        self.assertEqual(self.mail.sent[0]["text"], self.mail.sent[1]["text"])

    def test_the_order_detail_shows_its_receipts(self):
        body = json.loads(self.call("GET", resource="/orders/{order_id}")["body"])
        self.assertEqual(body["receipts"][0]["revision"], "CHECKOUT")
        self.assertEqual(body["receipts"][0]["deliveries"][0]["state"], "submitted")

    def test_another_tenant_cannot_resend_it(self):
        self.assertEqual(self.call("POST", tenant="someone_else")["statusCode"], 404)
        self.assertEqual(len(self.mail.sent), 1)


class DynamoRenderingTests(unittest.TestCase):
    class Client:
        def __init__(self, error=None):
            self.calls, self.error = [], error

        def transact_write_items(self, **kwargs):
            self.calls.append(kwargs)
            if self.error:
                raise self.error

    def store(self, client):
        from stripe_link.repositories.receipts import DynamoReceiptStore

        return DynamoReceiptStore(receipts_table="jb-stripe-link-receipts-dev", orders_table="jb-stripe-link-orders-dev",
                                  client=client)

    def test_each_write_is_keyed_by_tenant_and_mode_and_carries_its_expectation(self):
        client = self.Client()
        self.store(client).transact([
            Put(ORDERS, T, "live", "order_x", {"tenant_id": T, "order_id": "order_x", "payment_intent_id": ""}, ABSENT),
            Put(RECEIPTS, T, "live", "GROUP#order_x", {"rev": 3}, expect=2),
            Check(RECEIPTS, T, "live", "DELIVERY#a#1", expect=5)])
        order, group, check = client.calls[0]["TransactItems"]
        self.assertEqual(order["Put"]["TableName"], "jb-stripe-link-orders-dev")
        self.assertEqual(order["Put"]["Item"]["PK"], {"S": f"TENANT#{T}#live"})
        self.assertNotIn("payment_intent_id", order["Put"]["Item"])  # an empty GSI key fails the transaction
        self.assertEqual(order["Put"]["ConditionExpression"], "attribute_not_exists(#pk)")
        self.assertEqual(group["Put"]["ConditionExpression"], "#rev = :rev")
        self.assertEqual(group["Put"]["ExpressionAttributeValues"], {":rev": {"N": "2"}})
        self.assertEqual(check["ConditionCheck"]["Key"]["SK"], {"S": "DELIVERY#a#1"})

    def test_a_cancelled_transaction_reports_a_reason_per_operation(self):
        from botocore.exceptions import ClientError

        error = ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "no"},
                             "CancellationReasons": [{"Code": "None"}, {"Code": "ConditionalCheckFailed"}]},
                            "TransactWriteItems")
        with self.assertRaises(TransactionCancelled) as caught:
            self.store(self.Client(error)).transact([Put(RECEIPTS, T, "test", "a", {}), Put(RECEIPTS, T, "test", "b", {})])
        self.assertEqual(caught.exception.reasons, ["None", "ConditionalCheckFailed"])

    def test_a_store_that_never_writes_orders_refuses_an_order_write(self):
        from stripe_link.repositories.receipts import DynamoReceiptStore

        store = DynamoReceiptStore(receipts_table="jb-stripe-link-receipts-dev", client=self.Client())
        with self.assertRaises(ValueError):
            store.transact([Put(ORDERS, T, "test", "order_x", {})])

    def test_a_write_without_a_mode_is_refused(self):
        with self.assertRaises(ValueError):
            self.store(self.Client()).transact([Put(RECEIPTS, T, "", "GROUP#x", {})])
