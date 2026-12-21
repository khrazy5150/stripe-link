"""POST /checkout/registrant: who may buy from a webinar, and what they are charged
(plans/WEBINAR_SALES.md P1 acceptance).

The handler is exercised whole, down to the form body that would be sent to Stripe, with the Stripe call
and every table replaced. What is asserted is what the plan promises: the server's price, verified ids on
the order, and a refusal -- with nothing sent to Stripe -- for everything else.
"""
import contextlib
import io
import json
import logging
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import parse_qs

from fakes import FakeDocumentRepository
from handlers.checkout import handler as checkout_handler
from handlers.registrant_checkout import registrant_checkout
from sitting_fakes import InMemorySittingStore
from stripe_link.domain import webinar_sales as ws
from stripe_link.domain.fees import clear_config_cache

START = 1_800_000_000
TENANT = "tenant_demo"
TOKEN = "tok_Zq7registrantSecret"

_RETURN_HOSTS = mock.patch("stripe_link.return_url_policy.allowed_hosts", return_value={"pages.example.com"})


def setUpModule():
    _RETURN_HOSTS.start()


def tearDownModule():
    _RETURN_HOSTS.stop()


class _Keys:
    def get(self, tenant_id, mode="test"):
        return {"tenant_id": tenant_id, "mode": mode, "secret_key_ref": "sk_test_demo"}


class _Cipher:
    def decrypt(self, secret_ref, *, tenant_id, mode, field):
        return secret_ref


class _Ok:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return json.dumps({"id": "cs_test_1", "url": "https://checkout.stripe.com/c/pay/cs_test_1"}).encode()


def _product(**overrides):
    product = {"tenant_id": TENANT, "product_id": "prod_course", "name": "The Course", "status": "active",
               "product_type": "digital", "stripe_mode": "test", "default_price_id": "price_std",
               "prices": [{"price_id": "price_std", "context": "standard", "unit_amount": 49700,
                           "currency": "usd", "pricing_model": "one_time", "stripe_price_id": "price_STRIPE_STD"},
                          {"price_id": "price_pr", "context": "post_registration", "unit_amount": 2700,
                           "currency": "usd", "pricing_model": "one_time", "stripe_price_id": "price_STRIPE_PR"}]}
    product.update(overrides)
    return product


def _offer(offer_id, **overrides):
    offer = {"tenant_id": TENANT, "offer_id": offer_id, "status": "active", "context": "standard",
             "stripe_mode": "test", "items": [{"product_id": "prod_course", "price_id": "price_std", "quantity": 1}]}
    offer.update(overrides)
    return offer


class RegistrantCheckoutCase(unittest.TestCase):
    def setUp(self):
        clear_config_cache()
        self.event = {"tenant_id": TENANT, "event_id": "evt_1", "title": "Selling with AI", "delivery": "auto",
                      "video_url": "https://media.example.com/r.mp4", "duration_minutes": 60, "replay_days": 2,
                      "room_offer": {"offer_id": "off_room", "appears_at_seconds": 1200},
                      "occurrences": [{"occurrence_id": "occ_1", "starts_at": START},
                                      {"occurrence_id": "occ_2", "starts_at": START + 86_400}]}
        self.lead = {"tenant_id": TENANT, "lead_id": "lead_1", "offer_id": "off_reg", "page_id": "page_1",
                     "event_id": "evt_1", "occurrence_id": "occ_1", "attend_token": TOKEN,
                     "stripe_mode": "test", "status": "new",
                     # Let in to occ_1 before its cut-off (§26.39): the room's offer is for those admitted.
                     "admitted_at": START, "admitted_occurrence_id": "occ_1"}
        self.leads = FakeDocumentRepository("lead_id")
        self.leads.put(self.lead)
        self.events = FakeDocumentRepository("event_id")
        self.events.put(self.event)
        self.offers = FakeDocumentRepository("offer_id")
        self.offers.put(_offer("off_room"))
        self.offers.put(_offer("off_reg"))
        self.products = FakeDocumentRepository("product_id")
        self.products.put(_product())
        self.tenants = FakeDocumentRepository("tenant_id")
        self.tenants.put({"tenant_id": TENANT})
        self.sittings = InMemorySittingStore([self.lead])
        self.requests = []
        self.stripe_answers = []
        self.now = START + 1300

    def tearDown(self):
        clear_config_cache()

    def opener(self, request, timeout=20):
        self.requests.append(request)
        if self.stripe_answers:
            answer = self.stripe_answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
        return _Ok()

    def body(self, **overrides):
        body = {"tenant_id": TENANT, "lead_id": "lead_1", "attend_token": TOKEN, "source": "room",
                "offer_id": "off_room", "return_url": "https://pages.example.com/webinar"}
        body.update(overrides)
        return body

    def buy(self, **overrides):
        return registrant_checkout(
            {"httpMethod": "POST", "resource": "/checkout/registrant", "body": json.dumps(self.body(**overrides))},
            stripe_repo=_Keys(), tenant_repo=self.tenants, secret_cipher=_Cipher(), opener=self.opener,
            leads_repo=self.leads, events_repo=self.events, offers_repo=self.offers,
            products_repo=self.products, sittings=self.sittings, now_fn=lambda: self.now)

    def sent(self, index=-1):
        return {key: values[0] for key, values in parse_qs(self.requests[index].data.decode()).items()}

    def refused(self, response, code):
        self.assertEqual(json.loads(response["body"])["error"], code, response["body"])
        self.assertEqual(self.requests, [], "a refused request must send nothing to Stripe")


class ARegistrantBuysFromTheRoomTests(RegistrantCheckoutCase):
    def test_the_order_will_carry_the_room_the_regular_price_and_verified_ids(self):
        response = self.buy()
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(json.loads(response["body"]), {"checkout_url": "https://checkout.stripe.com/c/pay/cs_test_1"})
        sent = self.sent()
        self.assertEqual(sent["line_items[0][price]"], "price_STRIPE_STD")
        self.assertEqual(sent["metadata[offer_source]"], "webinar_room")
        self.assertEqual(sent["metadata[price_basis]"], "regular")
        self.assertEqual((sent["metadata[lead_id]"], sent["metadata[event_id]"], sent["metadata[occurrence_id]"]),
                         ("lead_1", "evt_1", "occ_1"))
        self.assertEqual(sent["metadata[offer_id]"], "off_room")
        self.assertEqual(sent["mode"], "payment")
        # A state of its own on the page's address, the order named by Stripe's own placeholder (left
        # unencoded so Stripe fills it in), and nothing that identifies the registrant.
        self.assertEqual(sent["success_url"], "https://pages.example.com/webinar?purchase=done&via=room"
                                              "&session_id={CHECKOUT_SESSION_ID}")
        self.assertEqual(sent["cancel_url"], "https://pages.example.com/webinar?purchase=cancelled&via=room")

    def test_the_session_is_frozen_by_the_request_if_nothing_froze_it_first(self):
        self.assertIsNone(self.sittings.get(TENANT, ws.sitting_key("test", "evt_1", "occ_1")))
        self.buy()
        self.assertTrue(ws.is_frozen(self.sittings.get(TENANT, ws.sitting_key("test", "evt_1", "occ_1"))))

    def test_the_click_is_recorded_on_the_registration_and_counted_once(self):
        self.buy()
        self.buy()
        lead = self.sittings.lead(TENANT, "lead_1")
        self.assertEqual([c["id"] for c in lead["checkout_sessions"]], ["cs_test_1", "cs_test_1"])
        self.assertEqual(lead["checkout_sessions"][0]["source"], "webinar_room")
        self.assertEqual(self.sittings.get(TENANT, ws.sitting_key("test", "evt_1", "occ_1"))["n_live_clicked"], 1)

    def test_after_the_session_it_is_a_replay_purchase(self):
        self.now = START + 3700
        self.buy()
        self.assertEqual(self.sent()["metadata[offer_source]"], "webinar_replay")

    def test_a_price_id_from_the_browser_is_not_read(self):
        self.buy(price_id="price_pr", product_id="prod_other", unit_amount=1)
        self.assertEqual(self.sent()["line_items[0][price]"], "price_STRIPE_STD")

    def test_it_is_reached_through_the_checkout_function(self):
        with mock.patch("handlers.registrant_checkout.leads_repository", return_value=self.leads), \
                mock.patch("handlers.registrant_checkout.events_repository", return_value=self.events), \
                mock.patch("stripe_link.repositories.sittings.sitting_store", return_value=self.sittings), \
                mock.patch("handlers.registrant_checkout.time.time", return_value=self.now):
            response = checkout_handler(
                {"httpMethod": "POST", "resource": "/checkout/registrant", "body": json.dumps(self.body())}, None,
                offers_repo=self.offers, products_repo=self.products, stripe_repo=_Keys(),
                tenant_repo=self.tenants, secret_cipher=_Cipher(), opener=self.opener)
        self.assertEqual(response["statusCode"], 200, response["body"])
        get = checkout_handler({"httpMethod": "GET", "resource": "/checkout/registrant"}, None)
        self.assertEqual(get["statusCode"], 405)


class WhatIsRefusedTests(RegistrantCheckoutCase):
    def test_a_wrong_token(self):
        self.refused(self.buy(attend_token="tok_wrong"), "not_registered")

    def test_a_registration_that_does_not_exist(self):
        self.refused(self.buy(lead_id="lead_nobody"), "not_registered")

    def test_another_session(self):
        self.refused(self.buy(occurrence_id="occ_2"), "not_registered")

    def test_another_event(self):
        self.refused(self.buy(event_id="evt_other"), "not_registered")

    def test_the_other_mode(self):
        self.refused(self.buy(mode="live"), "wrong_mode")

    def test_a_registration_in_another_tenant(self):
        self.refused(self.buy(tenant_id="tenant_other"), "not_registered")

    def test_an_offer_that_is_not_in_the_sessions_terms(self):
        # Another offer of the same tenant, and one that belongs to nobody here: both are simply "not
        # this session's offer", because the frozen terms are the only thing consulted.
        self.offers.put(_offer("off_elsewhere"))
        self.refused(self.buy(offer_id="off_elsewhere"), "offer_unavailable")
        self.refused(self.buy(offer_id="off_of_another_tenant"), "offer_unavailable")

    def test_before_the_offer_is_revealed(self):
        self.now = START + 60
        self.refused(self.buy(), "not_available_yet")

    def test_a_seat_that_was_given_back(self):
        self.leads.put({**self.lead, "status": "archived"})
        self.refused(self.buy(), "not_registered")

    def test_a_product_the_room_cannot_sell(self):
        self.products.put(_product(product_type="physical"))
        self.refused(self.buy(), "offer_unavailable")

    def test_a_return_address_that_is_not_the_tenants(self):
        self.refused(self.buy(return_url="https://evil.example.net/x"), "invalid_redirect_url")

    def test_a_tenant_that_cannot_take_orders(self):
        self.tenants.put({"tenant_id": TENANT, "billing_status": "suspended"})
        self.refused(self.buy(), "tenant_billing_hold")

    def test_an_incomplete_request(self):
        for missing in ("tenant_id", "lead_id", "attend_token", "offer_id", "return_url"):
            with self.subTest(missing):
                self.refused(self.buy(**{missing: ""}), "invalid_request")
        self.refused(self.buy(source="somewhere_else"), "invalid_request")


class EditsDuringASessionChangeNothingTests(RegistrantCheckoutCase):
    def setUp(self):
        super().setUp()
        self.buy()                      # freezes the session at 49700 on price_STRIPE_STD
        self.requests.clear()

    def test_a_new_price_an_archived_product_and_an_edited_offer(self):
        edited = _product(status="archived")
        edited["prices"][0].update(unit_amount=99900, stripe_price_id="price_STRIPE_NEW")
        self.products.put(edited)
        self.offers.put(_offer("off_room", status="archived"))
        self.events.put({**self.event, "room_offer": {"offer_id": "off_other", "appears_at_seconds": 5}})
        response = self.buy()
        self.assertEqual(response["statusCode"], 200, response["body"])
        self.assertEqual(self.sent()["line_items[0][price]"], "price_STRIPE_STD")
        self.assertEqual(self.sent()["metadata[offer_id]"], "off_room")

    def test_a_frozen_price_stripe_has_archived_is_charged_as_the_same_amount(self):
        rejection = HTTPError("https://api.stripe.com", 400, "Bad Request", None, io.BytesIO(json.dumps(
            {"error": {"message": "The price specified is inactive. This field only accepts active prices."}}
        ).encode()))
        self.stripe_answers = [rejection]
        with self.assertLogs("handlers.checkout", level="ERROR"):
            response = self.buy()
        self.assertEqual(response["statusCode"], 200, response["body"])
        sent = self.sent()
        self.assertNotIn("line_items[0][price]", sent)
        self.assertEqual(sent["line_items[0][price_data][unit_amount]"], "49700")
        self.assertEqual(sent["line_items[0][price_data][product_data][name]"], "The Course")
        self.assertEqual(sent["line_items[0][price_data][product_data][metadata][product_id]"], "prod_course")


class ThePostRegistrationPurchaseTests(RegistrantCheckoutCase):
    def setUp(self):
        super().setUp()
        self.now = START - 3600

    def claim(self, **overrides):
        return self.buy(**{"source": "post_registration", "offer_id": "off_reg", **overrides})

    def test_it_completes_at_the_post_registration_price_and_says_where_it_came_from(self):
        response = self.claim()
        self.assertEqual(response["statusCode"], 200, response["body"])
        sent = self.sent()
        self.assertEqual(sent["line_items[0][price]"], "price_STRIPE_PR")
        self.assertEqual(sent["metadata[offer_source]"], "post_registration")
        self.assertEqual(sent["metadata[lead_id]"], "lead_1")
        self.assertEqual(self.sittings.get(TENANT, ws.sitting_key("test", "evt_1", "occ_1"))
                         ["n_post_registration_clicked"], 1)

    def test_it_never_charges_the_standard_price_in_its_place(self):
        # The defect of §14.1: the claim used to resolve to the standard price, 14700 for an advertised 2700.
        self.claim()
        self.assertNotIn("price_STRIPE_STD", self.requests[-1].data.decode())

    def test_only_on_the_offer_the_registration_was_made_on(self):
        self.offers.put(_offer("off_another"))
        self.refused(self.claim(offer_id="off_another"), "offer_unavailable")

    def test_it_ends_when_the_session_starts(self):
        self.now = START
        self.refused(self.claim(), "offer_ended")

    def test_a_wrong_token_buys_nothing(self):
        self.refused(self.claim(attend_token="x"), "not_registered")


class CheckoutStartsWithTheAddressThatRegisteredTests(RegistrantCheckoutCase):
    """The author's decision of 2026-12-17 (plans/WEBINAR_SALES.md §24.8)."""

    def with_email(self, email):
        self.leads.put({**self.lead, "fields": {"name": "Jane", "email": email}})

    def test_from_the_room_and_after_registering(self):
        self.with_email("jane@example.com")
        self.assertEqual(self.buy()["statusCode"], 200)
        self.assertEqual(self.sent()["customer_email"], "jane@example.com")
        self.now = START - 3600
        self.assertEqual(self.buy(source="post_registration", offer_id="off_reg")["statusCode"], 200)
        self.assertEqual(self.sent()["customer_email"], "jane@example.com")

    def test_a_registration_without_an_address_still_buys(self):
        self.assertEqual(self.buy()["statusCode"], 200)
        self.assertNotIn("customer_email", self.sent())

    def test_an_address_stripe_would_refuse_is_left_out_rather_than_lose_the_sale(self):
        for bad in ("jane", "jane@", "jane @example.com", "@example.com", "jane@example"):
            with self.subTest(bad):
                self.requests.clear()
                self.with_email(bad)
                self.assertEqual(self.buy()["statusCode"], 200)
                self.assertNotIn("customer_email", self.sent())

    def test_nothing_else_about_the_registrant_goes_with_it(self):
        self.with_email("jane@example.com")
        self.buy()
        sent = self.sent()
        self.assertNotIn(TOKEN, json.dumps(sent))
        self.assertNotIn("customer", [key for key in sent if key != "customer_email" and key != "customer_creation"])


class TheTokenIsNeverLoggedTests(RegistrantCheckoutCase):
    """§15.1: a request body carrying a registrant's token must not reach a log, on any path."""

    def _everything_written(self, call):
        stream = io.StringIO()
        capture = logging.StreamHandler(stream)
        root = logging.getLogger()
        level = root.level
        root.addHandler(capture)
        root.setLevel(logging.DEBUG)
        try:
            with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                call()
        finally:
            root.removeHandler(capture)
            root.setLevel(level)
        return stream.getvalue()

    def test_not_on_success_refusal_or_failure(self):
        def broken(request, timeout=20):
            raise RuntimeError("stripe is down")

        calls = {
            "a purchase": lambda: self.buy(),
            "a refusal": lambda: self.buy(offer_id="off_nope"),
            "a wrong token": lambda: self.buy(attend_token=TOKEN + "x"),
            "a rejected return address": lambda: self.buy(return_url="https://evil.example.net/x"),
            "stripe failing": lambda: registrant_checkout(
                {"httpMethod": "POST", "body": json.dumps(self.body())},
                stripe_repo=_Keys(), tenant_repo=self.tenants, secret_cipher=_Cipher(), opener=broken,
                leads_repo=self.leads, events_repo=self.events, offers_repo=self.offers,
                products_repo=self.products, sittings=self.sittings, now_fn=lambda: self.now),
            "a body that is not json": lambda: registrant_checkout(
                {"httpMethod": "POST", "body": '{"attend_token": "' + TOKEN + '", '}, leads_repo=self.leads),
        }
        for name, call in calls.items():
            with self.subTest(name):
                self.assertNotIn(TOKEN, self._everything_written(call))

    def test_the_token_is_not_sent_to_stripe_either(self):
        self.buy()
        self.assertNotIn(TOKEN, self.requests[-1].data.decode())
        self.assertNotIn(TOKEN, self.requests[-1].full_url)

    def test_the_gateway_logs_no_request_bodies(self):
        import pathlib
        template = (pathlib.Path(__file__).resolve().parents[1] / "template.yaml").read_text(encoding="utf-8")
        self.assertNotIn("DataTraceEnabled", template)
        self.assertNotIn("LoggingLevel", template)


if __name__ == "__main__":
    unittest.main()
