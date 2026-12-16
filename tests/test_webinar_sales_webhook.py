"""A webinar's sale reaches the order, the registration and the session's counters -- once
(plans/WEBINAR_SALES.md P1: "a redelivered payment webhook and a redelivered refund webhook leave counters
unchanged").

Driven through the real webhook handler with the payloads Stripe really sent, plus the metadata the
registrant checkout stamps. "Redelivered" here means what Stripe means: the same event arriving again,
with the handler's own event-level dedup NOT available to hide behind (no webhook-events table is given),
so what is proven is the counting's own idempotence.
"""
import copy
import json
import unittest

from sitting_fakes import InMemorySittingStore
from stripe_link.domain import webinar_sales as ws
from test_webhook_real_payloads_end_to_end import FIXTURES, OrdersTable, RecordingRepo, deliver

WEBINAR = {"offer_source": "webinar_room", "price_basis": "regular", "lead_id": "lead_1",
           "event_id": "evt_1", "occurrence_id": "occ_1"}


def _checkout(**metadata):
    payload = json.loads((FIXTURES / "checkout_session_completed.json").read_text())
    payload["data"]["object"]["metadata"].update(metadata)
    return payload


def _tenant(payload):
    return payload["data"]["object"]["metadata"]["tenant_id"]


def _mode(payload):
    return "live" if payload.get("livemode") else "test"


class APaidWebinarOrderTests(unittest.TestCase):
    def setUp(self):
        self.payload = _checkout(**WEBINAR)
        self.tenant = "t_fixture"       # what the harness's key lookup resolves the connected account to
        self.mode = _mode(self.payload)
        self.store = InMemorySittingStore([{"tenant_id": self.tenant, "lead_id": "lead_1"}])
        self.table = OrdersTable()
        self.key = ws.sitting_key(self.mode, "evt_1", "occ_1")

    def _deliver(self, payload=None):
        response = deliver(payload or self.payload, repos={
            "orders_table": self.table, "ledger_repo": RecordingRepo("entry_id"),
            "customers_repo": RecordingRepo("customer_id"), "sittings": self.store})
        self.assertLess(response["statusCode"], 300, response.get("body"))
        return response

    def test_the_order_says_which_moment_sold_it_and_at_which_price(self):
        self._deliver()
        order = next(iter(self.table.items.values()))
        self.assertEqual(order["attribution"]["offer_source"], "webinar_room")
        self.assertEqual(order["attribution"]["price_basis"], "regular")
        self.assertEqual((order["attribution"]["lead_id"], order["attribution"]["event_id"],
                          order["attribution"]["occurrence_id"]), ("lead_1", "evt_1", "occ_1"))

    def test_it_is_counted_on_the_session_and_recorded_on_the_registration(self):
        self._deliver()
        sitting = self.store.get(self.tenant, self.key)
        self.assertEqual(sitting["n_purchases_webinar_room"], 1)
        self.assertEqual(sitting["n_buyers_webinar_room"], 1)
        self.assertEqual(sitting["paid_webinar_room_regular"], 145)
        purchases = self.store.lead(self.tenant, "lead_1")["purchases"]
        self.assertEqual(len(purchases), 1)
        self.assertEqual(purchases[0]["product_id"], self.payload["data"]["object"]["metadata"]["product_id"])
        self.assertTrue(ws.has_bought(self.store.lead(self.tenant, "lead_1"), purchases[0]["product_id"]))

    def test_a_redelivered_payment_leaves_the_counters_unchanged(self):
        self._deliver()
        before = copy.deepcopy(self.store.get(self.tenant, self.key))
        self._deliver()
        self._deliver()
        self.assertEqual(self.store.get(self.tenant, self.key), before)
        self.assertEqual(len(self.store.lead(self.tenant, "lead_1")["purchases"]), 1)

    def test_an_ordinary_sale_is_not_a_webinars(self):
        self._deliver(_checkout())
        self.assertEqual(self.store.items, {})
        order = next(iter(self.table.items.values()))
        self.assertNotIn("offer_source", order["attribution"])

    def test_ids_copied_off_a_url_do_not_make_an_order_a_webinars(self):
        # GET /checkout still copies lead_id, event_id and occurrence_id from its query string, unverified.
        # Without `offer_source`, which only the server sets, they count for nothing.
        self._deliver(_checkout(lead_id="lead_1", event_id="evt_1", occurrence_id="occ_1"))
        self.assertEqual(self.store.items, {})

    def test_an_unpaid_session_is_not_counted(self):
        payload = _checkout(**WEBINAR)
        payload["data"]["object"]["payment_status"] = "unpaid"
        self._deliver(payload)
        self.assertIsNone(self.store.get(self.tenant, self.key))


class ARefundedWebinarOrderTests(unittest.TestCase):
    def setUp(self):
        self.payload = json.loads((FIXTURES / "charge_refunded.json").read_text())
        self.charge = self.payload["data"]["object"]
        self.tenant = "t_fixture"
        self.mode = _mode(self.payload)
        self.store = InMemorySittingStore([{"tenant_id": self.tenant, "lead_id": "lead_1"}])
        self.key = ws.sitting_key(self.mode, "evt_1", "occ_1")
        self.at = dict(tenant_id=self.tenant, mode=self.mode, event_id="evt_1", occurrence_id="occ_1")
        ws.record_purchase(self.store, **self.at, lead_id="lead_1", order_id="ord_1", source="webinar_room",
                           basis="regular", amount=1000, currency="usd", product_id="p", offer_id="o", now=1)
        order = {"tenant_id": self.tenant, "order_id": "ord_1", "currency": "usd",
                 "payment_intent_id": self.charge["payment_intent"], "attribution": dict(WEBINAR)}

        class Orders(RecordingRepo):
            def find_by_payment_intent(self, _pi):
                return dict(order)

            def get(self, *_a, **_k):
                return dict(order)

        self.orders = Orders("order_id")

    def _deliver(self):
        response = deliver(self.payload, repos={
            "orders_repo": self.orders, "refunds_repo": RecordingRepo("refund_id"),
            "ledger_repo": RecordingRepo("entry_id"), "sittings": self.store,
            "refunds_fetcher": lambda _charge_id: [{"id": "re_1", "amount": self.charge["amount_refunded"]}]})
        self.assertLess(response["statusCode"], 300, response.get("body"))

    def test_the_refund_reaches_the_session(self):
        self._deliver()
        self.assertEqual(self.store.get(self.tenant, self.key)["refunded_webinar_room_regular"],
                         self.charge["amount_refunded"])

    def test_a_redelivered_refund_leaves_the_counters_unchanged(self):
        self._deliver()
        before = copy.deepcopy(self.store.get(self.tenant, self.key))
        self._deliver()
        self._deliver()
        self.assertEqual(self.store.get(self.tenant, self.key), before)

    def test_a_recount_matches_after_payment_and_refund(self):
        self._deliver()
        result = ws.recount(self.store, [self.store.lead(self.tenant, "lead_1")], **self.at)
        self.assertTrue(result["matches"], result["differences"])


if __name__ == "__main__":
    unittest.main()
