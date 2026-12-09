import io
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

from handlers.upsell import handler
from stripe_link.domain.fees import clear_config_cache


ROOT = Path(__file__).resolve().parents[1]


def load_fixture(name):
    with (ROOT / "schemas" / "examples" / name).open("r", encoding="utf-8") as handle:
        return json.load(handle)


class FakeRepository:
    def __init__(self, id_field, documents):
        self.id_field = id_field
        self.documents = {
            (document["tenant_id"], document[id_field]): document
            for document in documents
        }

    def get(self, tenant_id, document_id):
        return self.documents.get((tenant_id, document_id))

    def put(self, document):
        key = (document["tenant_id"], document[self.id_field])
        self.documents[key] = dict(document)
        return self.documents[key]


class FakeStripeKeysRepository:
    def __init__(self, connect_account_id=None):
        self.connect_account_id = connect_account_id

    def get(self, tenant_id, mode="test"):
        keys = {"tenant_id": tenant_id, "mode": mode}
        if self.connect_account_id:
            keys["connect_account_id"] = self.connect_account_id
        else:
            keys["secret_key_ref"] = "sk_test_demo"
        return keys


class FakeCipher:
    def decrypt(self, secret_ref, *, tenant_id, mode, field):
        return secret_ref


class FakeHTTPResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


class FakeStripeOpener:
    def __init__(self, responses):
        # responses: {(method, path): payload_dict_or_HTTPError}
        self.responses = responses
        self.requests = []

    def __call__(self, request, timeout=20):
        self.requests.append(request)
        parsed = urlparse(request.full_url)
        key = (request.get_method(), parsed.path)
        entry = self.responses.get(key)
        if entry is None:
            raise AssertionError(f"Unexpected request {key}")
        if isinstance(entry, HTTPError):
            raise entry
        return FakeHTTPResponse(entry)


def http_error(status, error_payload):
    body = json.dumps({"error": error_payload}).encode("utf-8")
    return HTTPError("https://api.stripe.com/v1/payment_intents", status, "error", {}, io.BytesIO(body))


class UpsellSessionTests(unittest.TestCase):
    def test_get_upsell_session_returns_customer_and_payment_details(self):
        opener = FakeStripeOpener({
            ("GET", "/v1/checkout/sessions/cs_test_123"): {
                "id": "cs_test_123",
                "customer": {"id": "cus_123"},
                "customer_email": "ada@example.com",
                "payment_intent": {
                    "id": "pi_123",
                    "payment_method": {"id": "pm_123"},
                },
                "customer_details": {"name": "Ada Buyer", "email": "ada@example.com", "phone": "+15555550123"},
                "shipping_details": {"address": {"line1": "1 Main St", "city": "Austin", "country": "US"}},
            },
            ("GET", "/v1/customers/cus_123"): {"id": "cus_123", "invoice_settings": {"default_payment_method": {
                "id": "pm_123", "type": "card", "card": {"brand": "visa", "last4": "4242"}}}},
        })

        response = handler(
            {
                "httpMethod": "GET",
                "queryStringParameters": {"clientID": "tenant_demo", "session_id": "cs_test_123"},
            },
            None,
            stripe_repo=FakeStripeKeysRepository(),
            secret_cipher=FakeCipher(),
            opener=opener,
        )

        body = json.loads(response["body"])
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(body["session"]["customer_id"], "cus_123")
        self.assertEqual(body["session"]["payment_intent_id"], "pi_123")
        self.assertEqual(body["session"]["payment_method_id"], "pm_123")
        self.assertEqual(body["session"]["customer_email"], "ada@example.com")
        self.assertEqual(body["session"]["shipping_address"]["city"], "Austin")
        # How an accept will be paid, said under the button before the click.
        self.assertEqual(body["payment"], {"path": "one_click", "label": "Visa \u2022\u2022\u2022\u2022 4242"})

    def test_get_upsell_session_says_checkout_when_nothing_was_saved(self):
        opener = FakeStripeOpener({
            ("GET", "/v1/checkout/sessions/cs_test_123"): {"id": "cs_test_123", "customer": {"id": "cus_123"}},
            ("GET", "/v1/customers/cus_123"): {"id": "cus_123", "invoice_settings": {}},
            ("GET", "/v1/payment_methods"): {"data": []},
        })
        response = handler(
            {"httpMethod": "GET", "queryStringParameters": {"clientID": "tenant_demo", "session_id": "cs_test_123"}},
            None, stripe_repo=FakeStripeKeysRepository(), secret_cipher=FakeCipher(), opener=opener)
        self.assertEqual(json.loads(response["body"])["payment"], {"path": "checkout"})



def _pi_create(opener):
    """The POST that created the PaymentIntent, out of every Stripe call the handler made."""
    for request in reversed(opener.requests):
        if request.full_url.endswith("/payment_intents") and request.data:
            return request
    raise AssertionError("no PaymentIntent create in " + repr([r.full_url for r in opener.requests]))

class ProcessUpsellTests(unittest.TestCase):
    def setUp(self):
        self.offer = load_fixture("offer-creatine-upsell.json")
        self.product = load_fixture("product-creatine-gummies.json")
        self.tenant_repo = FakeRepository("tenant_id", [{"tenant_id": "tenant_demo"}])
        self.customers_repo = FakeRepository("customer_id", [{
            "tenant_id": "tenant_demo",
            "customer_id": "cus_123",
            "schema_version": "2026-05-29",
            "document_type": "customer",
            "contact": {"name": "Ada Buyer", "email": "ada@example.com"},
            "summary": {"total_orders": 1, "total_spent": 3709},
            "transaction_history": [{"transaction_id": "order_cs_test_123", "type": "order", "created_at": 1781230000}],
        }])
        self.orders_repo = FakeRepository("order_id", [])
        clear_config_cache()

    def tearDown(self):
        clear_config_cache()

    def base_event(self, **overrides):
        body = {
            "tenant_id": "tenant_demo",
            "session_id": "cs_test_123",
            "offer_id": "offer_creatine_upsell",
            "customer_id": "cus_123",
            "customer": {"name": "Ada Buyer", "email": "ada@example.com"},
        }
        body.update(overrides)
        return {"httpMethod": "POST", "body": json.dumps(body)}

    def handle(self, event, opener, stripe_repo=None):
        return handler(
            event,
            None,
            offers_repo=FakeRepository("offer_id", [self.offer]),
            products_repo=FakeRepository("product_id", [self.product]),
            stripe_repo=stripe_repo or FakeStripeKeysRepository(),
            tenant_repo=self.tenant_repo,
            orders_repo=self.orders_repo,
            customers_repo=self.customers_repo,
            secret_cipher=FakeCipher(),
            opener=opener,
        )

    def test_process_upsell_blocks_tenant_with_suspended_billing_status(self):
        suspended_tenant_repo = FakeRepository("tenant_id", [{"tenant_id": "tenant_demo", "billing_status": "suspended"}])

        response = handler(
            self.base_event(),
            None,
            offers_repo=FakeRepository("offer_id", [self.offer]),
            products_repo=FakeRepository("product_id", [self.product]),
            stripe_repo=FakeStripeKeysRepository(),
            tenant_repo=suspended_tenant_repo,
            orders_repo=self.orders_repo,
            customers_repo=self.customers_repo,
            secret_cipher=FakeCipher(),
            opener=FakeStripeOpener({}),
        )

        self.assertEqual(response["statusCode"], 402)
        self.assertEqual(json.loads(response["body"])["error"], "tenant_billing_hold")

    def test_process_upsell_charges_saved_payment_method_and_records_order(self):
        opener = FakeStripeOpener({
            ("GET", "/v1/customers/cus_123"): {
                "id": "cus_123",
                "invoice_settings": {"default_payment_method": {
                    "id": "pm_123", "type": "card", "card": {"brand": "visa", "last4": "4242"}}},
            },
            ("POST", "/v1/payment_intents"): {"id": "pi_456", "status": "succeeded"},
        })

        response = self.handle(self.base_event(), opener)
        body = json.loads(response["body"])

        self.assertEqual(response["statusCode"], 201)
        self.assertEqual(body["upsell"]["payment_intent_id"], "pi_456")
        self.assertEqual(body["upsell"]["status"], "succeeded")

        order = self.orders_repo.get("tenant_demo", "order_cs_test_123_upsell_1")
        self.assertIsNotNone(order)
        self.assertEqual(order["line_item_type"], "upsell")
        self.assertEqual(order["amount_total"], 2700)
        # The saved method it charged, so the receipt can say "Visa •••• 4242" (no extra Stripe call).
        self.assertEqual(order["payment_method"], {"type": "card", "brand": "visa", "last4": "4242"})
        # physical/basic: stripe_fee = ceil(2700*2.9%)+30 = 109, platform_fee = round(2700*5%) = 135
        # (physical free-tier rate per the 2026-08-26 pricing pivot)
        self.assertEqual(order["fees"], {
            "tenant_keyed_amount": 2700,
            "stripe_fee": 109,
            "platform_fee": 135,
            "net_payout": 2456,
            # The fake Stripe returns no balance transaction, so the estimate stands -- and now says so.
            "fees_source": "estimate",
            "platform_fee_expected": 135,
            "platform_fee_source": "expected",
        })

        # The PI CREATE, found by what it is rather than by being last: the upsell now makes a
        # further GET afterwards to true its Stripe fee against the charge's balance transaction.
        pi_request = _pi_create(opener)
        pi_payload = parse_qs(pi_request.data.decode("utf-8"))
        self.assertEqual(pi_payload["payment_method"], ["pm_123"])
        self.assertEqual(pi_payload["off_session"], ["true"])
        self.assertNotIn("application_fee_amount", pi_payload)
        self.assertEqual(pi_request.headers.get("Idempotency-key"), "upsell:tenant_demo:cs_test_123:offer_creatine_upsell:1")
        # Stripe can print the description on its own receipt and the buyer's statement: the product's
        # name, never the merchant's word "upsell".
        self.assertEqual(pi_payload["description"], [order["product"]["name"]])
        self.assertNotIn("upsell", order["product"]["name"].lower())

        customer = self.customers_repo.get("tenant_demo", "cus_123")
        self.assertEqual(customer["summary"]["total_orders"], 2)
        self.assertEqual(customer["summary"]["total_spent"], 3709 + 2700)
        self.assertEqual(len(customer["transaction_history"]), 2)

    def test_charges_named_upsell_product_standalone_even_when_not_a_landing_item(self):
        # A real funnel offer: its landing item is a DIFFERENT product (not even loaded here). The upsell is
        # named on the request, so process_upsell charges that product@price standalone (P3.2c).
        funnel_offer = {
            "offer_id": "offer_funnel", "tenant_id": "tenant_demo", "status": "active",
            "product_intent": "transaction",
            "items": [{"product_id": "prod_landing", "price_id": "price_landing", "quantity": 1}],
            "funnel": {"upsells": [{"product_id": "prod_creatine_gummies", "price_id": "price_upsell_1bottle"}]},
            "eligibility": {"allowed_price_contexts": ["standard"]}, "discount": {"mode": "none"},
        }
        opener = FakeStripeOpener({
            ("GET", "/v1/customers/cus_123"): {"id": "cus_123", "invoice_settings": {"default_payment_method": {"id": "pm_123"}}},
            ("POST", "/v1/payment_intents"): {"id": "pi_up", "status": "succeeded"},
        })
        response = handler(
            self.base_event(offer_id="offer_funnel", product_id="prod_creatine_gummies", price_id="price_upsell_1bottle", sequence=2),
            None,
            offers_repo=FakeRepository("offer_id", [funnel_offer]),
            products_repo=FakeRepository("product_id", [self.product]),  # only the upsell product; prod_landing absent
            stripe_repo=FakeStripeKeysRepository(), tenant_repo=self.tenant_repo,
            orders_repo=self.orders_repo, customers_repo=self.customers_repo,
            secret_cipher=FakeCipher(), opener=opener,
        )
        self.assertEqual(response["statusCode"], 201)
        order = self.orders_repo.get("tenant_demo", "order_cs_test_123_upsell_2")
        self.assertEqual(order["amount_total"], 2700)  # the UPSELL price, not the landing product
        self.assertEqual(order["product"]["product_id"], "prod_creatine_gummies")
        self.assertEqual(order["metadata"]["upsell_sequence"], "2")
        # Idempotency is keyed on the real offer_id + the sequence (distinct slots don't collide).
        # Found by what it IS, not by being last: the handler now also reads the original session (for
        # the shipping address), so "the last request" is no longer the charge.
        charge = next(r for r in opener.requests if str(r.full_url).endswith("/payment_intents"))
        self.assertEqual(charge.headers.get("Idempotency-key"), "upsell:tenant_demo:cs_test_123:offer_funnel:2")

    def test_charges_a_downsell_price(self):
        # The in-place downsell swap charges the SAME product at its downsell price; process_upsell must accept
        # the downsell context (a rejection here surfaces on the funnel screen as a misleading "card declined").
        self.product["prices"].append({"price_id": "price_down", "context": "downsell", "unit_amount": 1200, "currency": "usd", "quantity": 1})
        offer = {
            "offer_id": "offer_funnel", "tenant_id": "tenant_demo", "status": "active", "product_intent": "transaction",
            "items": [{"product_id": "prod_landing", "price_id": "price_landing", "quantity": 1}],
            "funnel": {
                "upsells": [{"product_id": "prod_creatine_gummies", "price_id": "price_upsell_1bottle"}],
                "downsells": [{"product_id": "prod_creatine_gummies", "price_id": "price_down"}],
            },
            "eligibility": {"allowed_price_contexts": ["standard"]}, "discount": {"mode": "none"},
        }
        opener = FakeStripeOpener({
            ("GET", "/v1/customers/cus_123"): {"id": "cus_123", "invoice_settings": {"default_payment_method": {"id": "pm_123"}}},
            ("POST", "/v1/payment_intents"): {"id": "pi_ds", "status": "succeeded"},
        })
        response = handler(
            self.base_event(offer_id="offer_funnel", product_id="prod_creatine_gummies", price_id="price_down", sequence=1),
            None,
            offers_repo=FakeRepository("offer_id", [offer]),
            products_repo=FakeRepository("product_id", [self.product]),
            stripe_repo=FakeStripeKeysRepository(), tenant_repo=self.tenant_repo,
            orders_repo=self.orders_repo, customers_repo=self.customers_repo,
            secret_cipher=FakeCipher(), opener=opener,
        )
        self.assertEqual(response["statusCode"], 201)
        order = self.orders_repo.get("tenant_demo", "order_cs_test_123_upsell_1")
        self.assertEqual(order["amount_total"], 1200)  # the DOWNSELL price, resolved without a context rejection
        self.assertEqual(order["product"]["price_id"], "price_down")

    def test_process_upsell_adds_application_fee_amount_for_connect_direct_charge(self):
        opener = FakeStripeOpener({
            ("GET", "/v1/customers/cus_123"): {
                "id": "cus_123",
                "invoice_settings": {"default_payment_method": {"id": "pm_123"}},
            },
            ("POST", "/v1/payment_intents"): {"id": "pi_789", "status": "succeeded"},
        })

        with patch.dict(os.environ, {"STRIPE_SECRET_KEY": "sk_live_platform"}, clear=False):
            response = self.handle(self.base_event(), opener, stripe_repo=FakeStripeKeysRepository(connect_account_id="acct_connected_123"))
        self.assertEqual(response["statusCode"], 201)

        # The PI CREATE, found by what it is rather than by being last: the upsell now makes a
        # further GET afterwards to true its Stripe fee against the charge's balance transaction.
        pi_request = _pi_create(opener)
        pi_payload = parse_qs(pi_request.data.decode("utf-8"))
        self.assertEqual(pi_payload["application_fee_amount"], ["135"])
        self.assertEqual(pi_request.headers.get("Stripe-account"), "acct_connected_123")

    def test_process_upsell_falls_back_to_first_attached_card(self):
        opener = FakeStripeOpener({
            ("GET", "/v1/customers/cus_123"): {"id": "cus_123", "invoice_settings": {}},
            ("GET", "/v1/payment_methods"): {"data": [{"id": "pm_fallback"}]},
            ("POST", "/v1/payment_intents"): {"id": "pi_999", "status": "succeeded"},
        })

        response = self.handle(self.base_event(), opener)
        self.assertEqual(response["statusCode"], 201)
        # The PI CREATE, found by what it is rather than by being last: the upsell now makes a
        # further GET afterwards to true its Stripe fee against the charge's balance transaction.
        pi_request = _pi_create(opener)
        pi_payload = parse_qs(pi_request.data.decode("utf-8"))
        self.assertEqual(pi_payload["payment_method"], ["pm_fallback"])

    def test_process_upsell_charges_a_link_wallet_when_no_card_is_attached(self):
        """A buyer who paid through Stripe Link has a `link` method and NO card.

        This is the real failure of 2026-10-05: the lookup asked Stripe for `type=card`, got nothing back
        for such a customer, and the page announced "Card declined" for a customer who was chargeable.
        The method itself was fine -- a 50c off-session probe against that exact `pm_` succeeded.
        """
        opener = FakeStripeOpener({
            ("GET", "/v1/customers/cus_123"): {"id": "cus_123", "invoice_settings": {}},
            ("GET", "/v1/payment_methods"): {"data": [{"id": "pm_link_1", "type": "link"}]},
            ("POST", "/v1/payment_intents"): {"id": "pi_link", "status": "succeeded"},
        })

        response = self.handle(self.base_event(), opener)
        self.assertEqual(response["statusCode"], 201)
        pi_payload = parse_qs(_pi_create(opener).data.decode("utf-8"))
        self.assertEqual(pi_payload["payment_method"], ["pm_link_1"])

    def test_process_upsell_does_not_narrow_the_payment_method_listing_to_cards(self):
        """The listing must be unfiltered, because that is what hid the Link wallet.

        Asserted on the REQUEST rather than the outcome: a double that happens to answer every query with
        the same list would let a `type=card` filter pass the test above while still failing in Stripe.
        """
        opener = FakeStripeOpener({
            ("GET", "/v1/customers/cus_123"): {"id": "cus_123", "invoice_settings": {}},
            ("GET", "/v1/payment_methods"): {"data": [{"id": "pm_link_1", "type": "link"}]},
            ("POST", "/v1/payment_intents"): {"id": "pi_link", "status": "succeeded"},
        })

        self.handle(self.base_event(), opener)
        listings = [r for r in opener.requests if "/payment_methods" in r.full_url]
        self.assertTrue(listings, "the handler never listed the customer's payment methods")
        for request in listings:
            self.assertNotIn("type=", request.full_url)

    def test_process_upsell_prefers_a_card_over_a_wallet(self):
        """Widening the listing must not change which method a card-holding customer is charged on."""
        opener = FakeStripeOpener({
            ("GET", "/v1/customers/cus_123"): {"id": "cus_123", "invoice_settings": {}},
            ("GET", "/v1/payment_methods"): {"data": [
                {"id": "pm_link_1", "type": "link"},
                {"id": "pm_card_1", "type": "card"},
            ]},
            ("POST", "/v1/payment_intents"): {"id": "pi_card", "status": "succeeded"},
        })

        response = self.handle(self.base_event(), opener)
        self.assertEqual(response["statusCode"], 201)
        pi_payload = parse_qs(_pi_create(opener).data.decode("utf-8"))
        self.assertEqual(pi_payload["payment_method"], ["pm_card_1"])

    def test_process_upsell_returns_409_when_no_payment_method_available(self):
        opener = FakeStripeOpener({
            ("GET", "/v1/customers/cus_123"): {"id": "cus_123", "invoice_settings": {}},
            ("GET", "/v1/payment_methods"): {"data": []},
        })

        response = self.handle(self.base_event(), opener)
        self.assertEqual(response["statusCode"], 409)

    def test_process_upsell_surfaces_card_decline_error(self):
        opener = FakeStripeOpener({
            ("GET", "/v1/customers/cus_123"): {
                "id": "cus_123",
                "invoice_settings": {"default_payment_method": {"id": "pm_123"}},
            },
            ("POST", "/v1/payment_intents"): http_error(402, {"message": "Your card was declined.", "code": "card_declined"}),
        })

        response = self.handle(self.base_event(), opener)
        body = json.loads(response["body"])
        self.assertEqual(response["statusCode"], 402)
        self.assertEqual(body["error"], "card_declined")
        self.assertIn("declined", body["message"])
        self.assertIsNone(self.orders_repo.get("tenant_demo", "order_cs_test_123_upsell_1"))

    def test_process_upsell_rejects_inactive_offer(self):
        archived_offer = dict(self.offer, status="archived")
        response = handler(
            self.base_event(),
            None,
            offers_repo=FakeRepository("offer_id", [archived_offer]),
            products_repo=FakeRepository("product_id", [self.product]),
            stripe_repo=FakeStripeKeysRepository(),
            tenant_repo=self.tenant_repo,
            orders_repo=self.orders_repo,
            customers_repo=self.customers_repo,
            secret_cipher=FakeCipher(),
            opener=FakeStripeOpener({}),
        )
        self.assertEqual(response["statusCode"], 400)


class UpsellShipsSomewhereTests(ProcessUpsellTests):
    """An upsell of a PHYSICAL product has to know where the parcel goes.

    Found 2026-09-25 from three real upsells of Beta Alanine: every one was recorded with no
    shipping_address, so every shipping gate downstream read them as digital sales and the Orders screen
    said "Not a shippable product" about a tub of powder someone had paid for.

    The cause is structural rather than a slip. An upsell is charged OFF-SESSION against the card the buyer
    already used, so there is no second Checkout Session to collect an address -- and the builder simply had
    no shipping_address key at all.
    """

    SESSION = {
        "id": "cs_test_123",
        "shipping_details": {"name": "Ada Buyer",
                             "address": {"line1": "1493 Osage St", "line2": "Apt 542-A", "city": "Denver",
                                         "state": "CO", "postal_code": "80204", "country": "US"}},
        "customer_details": {"name": "Ada Buyer", "email": "ada@example.com", "phone": "+13035551212"},
    }

    def _opener(self, session=None):
        responses = {
            ("GET", "/v1/customers/cus_123"): {
                "id": "cus_123",
                "invoice_settings": {"default_payment_method": {"id": "pm_123"}},
            },
            ("POST", "/v1/payment_intents"): {"id": "pi_456", "status": "succeeded"},
        }
        if session is not None:
            responses[("GET", "/v1/checkout/sessions/cs_test_123")] = session
        return FakeStripeOpener(responses)

    def test_the_upsell_ships_where_the_original_purchase_shipped(self):
        self.handle(self.base_event(), self._opener(self.SESSION))

        order = self.orders_repo.get("tenant_demo", "order_cs_test_123_upsell_1")
        self.assertEqual(order["shipping_address"]["city"], "Denver")
        self.assertEqual(order["shipping_address"]["postal_code"], "80204")
        self.assertEqual(order["shipping_address"]["street2"], "Apt 542-A")

    def test_the_address_comes_from_STRIPE_not_from_the_request_body(self):
        """get_upsell_session already hands the browser this address, so accepting it back would be one
        line -- and would let anyone with the funnel page redirect someone else's parcel."""
        event = self.base_event(shipping_address={"city": "Nowhere", "street1": "1 Evil St",
                                                  "state": "XX", "postal_code": "00000",
                                                  "country": "US", "name": "Attacker"})

        self.handle(event, self._opener(self.SESSION))

        order = self.orders_repo.get("tenant_demo", "order_cs_test_123_upsell_1")
        self.assertEqual(order["shipping_address"]["city"], "Denver")

    def test_it_is_looked_up_BEFORE_the_charge(self):
        """Doing a network call between "the money moved" and "the order is written" widens the window in
        which a tenant has been paid and nothing records it."""
        opener = self._opener(self.SESSION)
        self.handle(self.base_event(), opener)

        paths = [str(r.full_url) for r in opener.requests]
        session_at = next(i for i, p in enumerate(paths) if "checkout/sessions" in p)
        charge_at = next(i for i, p in enumerate(paths) if p.endswith("/payment_intents"))
        self.assertLess(session_at, charge_at)

    def test_a_session_that_collected_NO_address_records_none(self):
        """A digital upsell is not a failure -- it simply has nowhere to ship, and a half-filled address
        would buy a label that cannot be delivered."""
        self.handle(self.base_event(), self._opener({"id": "cs_test_123", "customer_details": {}}))

        order = self.orders_repo.get("tenant_demo", "order_cs_test_123_upsell_1")
        self.assertNotIn("shipping_address", order)

    def test_a_FAILED_lookup_never_costs_the_tenant_the_order(self):
        """The money has already moved by the time the order is written. An unreachable Stripe must cost
        an address, never the record of a sale."""
        response = self.handle(self.base_event(), self._opener(session=None))

        self.assertEqual(response["statusCode"], 201)
        order = self.orders_repo.get("tenant_demo", "order_cs_test_123_upsell_1")
        self.assertIsNotNone(order)
        self.assertNotIn("shipping_address", order)


if __name__ == "__main__":
    unittest.main()


class UpsellPaymentAttemptTests(unittest.TestCase):
    """plans/CUSTOMER_RECEIPTS.md §4: the attempt is written before Stripe is called, and only a succeeded
    PaymentIntent records an order."""

    PARENT = "order_cs_test_123"

    def setUp(self):
        from receipt_fakes import InMemoryReceiptStore

        ProcessUpsellTests.setUp(self)
        self.receipts = InMemoryReceiptStore()

    tearDown = ProcessUpsellTests.tearDown
    base_event = ProcessUpsellTests.base_event

    def handle(self, opener):
        return handler(
            self.base_event(), None,
            offers_repo=FakeRepository("offer_id", [self.offer]),
            products_repo=FakeRepository("product_id", [self.product]),
            stripe_repo=FakeStripeKeysRepository(), tenant_repo=self.tenant_repo, orders_repo=self.orders_repo,
            customers_repo=self.customers_repo, secret_cipher=FakeCipher(), opener=opener, receipts=self.receipts)

    def opener(self, pi):
        return FakeStripeOpener({
            ("GET", "/v1/customers/cus_123"): {"id": "cus_123", "invoice_settings": {"default_payment_method": {"id": "pm_123"}}},
            ("POST", "/v1/payment_intents"): pi,
        })

    def group(self):
        return self.receipts.get("tenant_demo", "test", f"GROUP#{self.PARENT}")

    def test_a_succeeded_charge_records_the_order_and_the_payment_once(self):
        response = self.handle(self.opener({"id": "pi_456", "status": "succeeded"}))
        self.assertEqual(response["statusCode"], 201)
        order = self.receipts.order("tenant_demo", "test", "order_cs_test_123_upsell_1")
        self.assertEqual(order["payment_intent_id"], "pi_456")
        group = self.group()
        self.assertEqual(list(group["payments"]), ["pi_456"])
        self.assertEqual(group["attempt"]["state"], "resolved")
        self.assertIsNone(self.orders_repo.get("tenant_demo", "order_cs_test_123_upsell_1"))  # via the transaction
        self.assertEqual(self.customers_repo.get("tenant_demo", "cus_123")["summary"]["total_orders"], 2)

    def test_a_decline_closes_the_attempt_and_records_nothing(self):
        response = self.handle(self.opener(http_error(402, {"code": "card_declined", "message": "Declined"})))
        self.assertEqual(response["statusCode"], 402)
        self.assertEqual(self.group()["attempt"]["state"], "closed")
        self.assertIsNone(self.receipts.order("tenant_demo", "test", "order_cs_test_123_upsell_1"))

    def test_a_stripe_5xx_leaves_the_attempt_open_for_recovery(self):
        response = self.handle(self.opener(http_error(500, {"message": "Stripe is down"})))
        self.assertEqual(response["statusCode"], 502)
        self.assertEqual(self.group()["attempt"]["state"], "open")

    def test_processing_leaves_the_attempt_open_and_writes_no_order(self):
        self.handle(self.opener({"id": "pi_p", "status": "processing"}))
        group = self.group()
        self.assertEqual(group["attempt"]["state"], "open")
        self.assertEqual(group["attempt"]["payment_intent_id"], "pi_p")  # recovery retrieves it directly
        self.assertIsNone(self.receipts.order("tenant_demo", "test", "order_cs_test_123_upsell_1"))

    def test_a_non_succeeded_status_writes_no_order(self):
        self.handle(self.opener({"id": "pi_r", "status": "requires_action"}))
        self.assertEqual(self.group()["attempt"]["state"], "closed")
        self.assertIsNone(self.receipts.order("tenant_demo", "test", "order_cs_test_123_upsell_1"))

    def test_a_second_upsell_while_the_first_is_unconfirmed_is_refused_without_charging(self):
        self.handle(self.opener({"id": "pi_p", "status": "processing"}))
        opener = self.opener({"id": "pi_2", "status": "succeeded"})
        response = self.handle(opener)
        self.assertEqual(response["statusCode"], 409)
        self.assertEqual(json.loads(response["body"])["error"], "payment_in_progress")
        self.assertFalse([r for r in opener.requests if r.full_url.endswith("/payment_intents")])

    def test_a_funnel_that_predates_receipts_seeds_from_the_checkout_order(self):
        self.orders_repo.put({"tenant_id": "tenant_demo", "order_id": self.PARENT, "amount_total": 3709,
                              "currency": "usd", "payment_intent_id": "pi_ck", "created_at": "1781230000",
                              "customer": {"email": "ada@example.com"}})
        self.handle(self.opener({"id": "pi_456", "status": "succeeded"}))
        group = self.group()
        self.assertEqual(sorted(group["payments"]), ["pi_456", "pi_ck"])
        self.assertEqual(group["receipted_keys"], ["pi_ck"])
