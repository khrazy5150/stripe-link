import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

from handlers.checkout import handler
from stripe_link.domain.fees import clear_config_cache



# These tests are about checkout, not about where it may return: the return-URL allow-list has its own tests
# (tests/test_return_urls.py). Their fixtures stand for the pages CDN and the API host, so allow those.
from unittest import mock as _return_url_mock  # noqa: E402

_RETURN_HOSTS = _return_url_mock.patch(
    "stripe_link.return_url_policy.allowed_hosts",
    return_value={"pages.example.com", "p.example.com", "p", "api.example.com"},
)


def setUpModule():
    _RETURN_HOSTS.start()


def tearDownModule():
    _RETURN_HOSTS.stop()

def order_bump_fixtures():
    product = {
        "schema_version": "2026-05-29",
        "document_type": "product",
        "tenant_id": "tenant_demo",
        "product_id": "prod_insulated_thermos",
        "name": "Insulated Thermos",
        "product_type": "physical",
        "status": "active",
        "stripe_mode": "test",
        "prices": [
            {
                "price_id": "price_bump_thermos",
                "stripe_price_id": "price_stripe_bump",
                "currency": "usd",
                "unit_amount": 500,
                "quantity": 1,
                "context": "order_bump",
            }
        ],
    }
    offer = {
        "schema_version": "2026-05-29",
        "document_type": "offer",
        "tenant_id": "tenant_demo",
        "offer_id": "offer_bump_thermos",
        "slug": "insulated-thermos-bump",
        "name": "Insulated Thermos Add-On",
        "status": "active",
        "product_intent": "transaction",
        "stripe_mode": "test",
        "items": [{"product_id": "prod_insulated_thermos", "price_id": "price_bump_thermos", "quantity": 1}],
        "discount": {"mode": "none"},
        "eligibility": {"allowed_price_contexts": ["order_bump"]},
        "sync": {"status": "pending", "last_synced_at": None, "error": None},
        "created_at": 1780092000,
        "updated_at": 1780092000,
    }
    return offer, product


ROOT = Path(__file__).resolve().parents[1]


def load_fixture(name: str):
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


class FakePublishedPagesRepository:
    """Every page_id resolves to a published page — the checkout publish-guard's happy path."""

    def get(self, tenant_id, page_id):
        return {"tenant_id": tenant_id, "page_id": page_id, "status": "published"}


class FakeStripeKeysRepository:
    def get(self, tenant_id, mode="test"):
        return {
            "tenant_id": tenant_id,
            "mode": mode,
            "secret_key_ref": "sk_test_demo",
        }


class FakeConnectStripeKeysRepository:
    def get(self, tenant_id, mode="test"):
        return {
            "tenant_id": tenant_id,
            "mode": mode,
            "connect_account_id": "acct_connected_123",
        }


class FakeCipher:
    def decrypt(self, secret_ref, *, tenant_id, mode, field):
        return secret_ref


class FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self):
        return json.dumps({"url": "https://checkout.stripe.com/c/pay/session"}).encode("utf-8")


class CheckoutHandlerTests(unittest.TestCase):
    def setUp(self):
        self.offer = load_fixture("offer-simple-coffee.json")
        self.product = load_fixture("product-simple-coffee.json")
        self.requests = []
        clear_config_cache()

    def tearDown(self):
        clear_config_cache()

    def opener(self, request, timeout=20):
        self.requests.append(request)
        return FakeResponse()

    def test_checkout_blocks_tenant_with_suspended_billing_status(self):
        response = handler(
            {
                "httpMethod": "GET",
                "queryStringParameters": {
                    "clientID": "tenant_demo",
                    "offer": "offer_simple_coffee",
                    "product_id": "prod_simple_coffee",
                    "price_id": "price_simple_coffee",
                    "success_url": "https://pages.example.com/thanks",
                    "cancel_url": "https://pages.example.com/buy",
                },
            },
            None,
            offers_repo=FakeRepository("offer_id", [self.offer]),
            products_repo=FakeRepository("product_id", [self.product]),
            stripe_repo=FakeStripeKeysRepository(),
            tenant_repo=FakeRepository("tenant_id", [{"tenant_id": "tenant_demo", "billing_status": "suspended"}]),
            pages_repo=FakePublishedPagesRepository(),
            secret_cipher=FakeCipher(),
            opener=self.opener,
        )

        self.assertEqual(response["statusCode"], 402)
        self.assertEqual(json.loads(response["body"])["error"], "tenant_billing_hold")
        self.assertEqual(self.requests, [])

    def test_checkout_redirects_to_stripe_session_for_local_offer_price(self):
        response = handler(
            {
                "httpMethod": "GET",
                "queryStringParameters": {
                    "clientID": "tenant_demo",
                    "offer": "offer_simple_coffee",
                    "page_id": "page_simple_coffee",
                    "product_id": "prod_simple_coffee",
                    "price_id": "price_simple_coffee",
                    "success_url": "https://pages.example.com/thanks",
                    "cancel_url": "https://pages.example.com/buy",
                },
            },
            None,
            offers_repo=FakeRepository("offer_id", [self.offer]),
            products_repo=FakeRepository("product_id", [self.product]),
            stripe_repo=FakeStripeKeysRepository(),
            tenant_repo=FakeRepository("tenant_id", [{"tenant_id": "tenant_demo"}]),
            pages_repo=FakePublishedPagesRepository(),
            secret_cipher=FakeCipher(),
            opener=self.opener,
        )

        self.assertEqual(response["statusCode"], 303)
        self.assertEqual(response["headers"]["Location"], "https://checkout.stripe.com/c/pay/session")
        payload = parse_qs(self.requests[0].data.decode("utf-8"))
        self.assertEqual(payload["mode"], ["payment"])
        self.assertEqual(payload["success_url"], ["https://pages.example.com/thanks"])
        self.assertEqual(payload["line_items[0][price_data][product_data][name]"], ["Simple Coffee"])
        self.assertEqual(payload["line_items[0][price_data][unit_amount]"], ["1800"])
        self.assertEqual(payload["line_items[0][quantity]"], ["1"])
        self.assertEqual(payload["metadata[clientID]"], ["tenant_demo"])
        self.assertEqual(payload["metadata[page_id]"], ["page_simple_coffee"])
        self.assertEqual(payload["metadata[offer_id]"], ["offer_simple_coffee"])
        self.assertEqual(payload["metadata[product_id]"], ["prod_simple_coffee"])
        self.assertEqual(payload["metadata[price_id]"], ["price_simple_coffee"])
        self.assertEqual(payload["metadata[product_type]"], ["physical"])
        self.assertEqual(payload["metadata[tenant_plan]"], ["free"])
        self.assertNotIn("payment_intent_data[application_fee_amount]", payload)

    def _checkout_with_pages_repo(self, pages_repo):
        return handler(
            {"httpMethod": "GET", "queryStringParameters": {
                "clientID": "tenant_demo", "offer": "offer_simple_coffee", "page_id": "page_simple_coffee",
                "product_id": "prod_simple_coffee", "price_id": "price_simple_coffee",
                "success_url": "https://pages.example.com/thanks", "cancel_url": "https://pages.example.com/buy",
            }},
            None,
            offers_repo=FakeRepository("offer_id", [self.offer]),
            products_repo=FakeRepository("product_id", [self.product]),
            stripe_repo=FakeStripeKeysRepository(),
            tenant_repo=FakeRepository("tenant_id", [{"tenant_id": "tenant_demo"}]),
            pages_repo=pages_repo,
            secret_cipher=FakeCipher(),
            opener=self.opener,
        )

    def test_checkout_blocked_when_page_is_a_draft(self):
        # The publish guard: a transaction from an unpublished page is refused server-side, no Stripe call made.
        # GET is the browser-facing CTA href, so it gets the branded HTML page (not JSON).
        draft_repo = FakeRepository("page_id", [{"tenant_id": "tenant_demo", "page_id": "page_simple_coffee", "status": "draft"}])
        response = self._checkout_with_pages_repo(draft_repo)
        self.assertEqual(response["statusCode"], 403)
        self.assertEqual(response["headers"]["Content-Type"], "text/html; charset=utf-8")
        self.assertIn("not been published", response["body"])
        self.assertEqual(self.requests, [])

    def test_checkout_blocked_when_page_is_missing(self):
        missing_repo = FakeRepository("page_id", [])  # page_id supplied but no such page
        response = self._checkout_with_pages_repo(missing_repo)
        self.assertEqual(response["statusCode"], 403)
        self.assertIn("not been published", response["body"])
        self.assertEqual(self.requests, [])

    def test_checkout_post_blocked_from_draft_returns_json(self):
        # POST is the fetch/API path, so the guard returns a JSON error the caller can parse.
        draft_repo = FakeRepository("page_id", [{"tenant_id": "tenant_demo", "page_id": "page_simple_coffee", "status": "draft"}])
        response = handler(
            {"httpMethod": "POST", "queryStringParameters": {
                "clientID": "tenant_demo", "offer": "offer_simple_coffee", "page_id": "page_simple_coffee",
                "product_id": "prod_simple_coffee", "price_id": "price_simple_coffee",
                "success_url": "https://pages.example.com/thanks", "cancel_url": "https://pages.example.com/buy",
            }},
            None,
            offers_repo=FakeRepository("offer_id", [self.offer]),
            products_repo=FakeRepository("product_id", [self.product]),
            stripe_repo=FakeStripeKeysRepository(),
            tenant_repo=FakeRepository("tenant_id", [{"tenant_id": "tenant_demo"}]),
            pages_repo=draft_repo,
            secret_cipher=FakeCipher(),
            opener=self.opener,
        )
        self.assertEqual(response["statusCode"], 403)
        self.assertEqual(json.loads(response["body"])["error"], "page_not_published")
        self.assertEqual(self.requests, [])

    def _run_simple_checkout(self, offer, product):
        return handler(
            {"httpMethod": "GET", "queryStringParameters": {
                "clientID": "tenant_demo", "offer": offer["offer_id"], "page_id": "page_x",
                "product_id": product["product_id"], "price_id": product["prices"][0]["price_id"],
                "success_url": "https://pages.example.com/thanks", "cancel_url": "https://pages.example.com/buy"}},
            None,
            offers_repo=FakeRepository("offer_id", [offer]),
            products_repo=FakeRepository("product_id", [product]),
            stripe_repo=FakeStripeKeysRepository(),
            tenant_repo=FakeRepository("tenant_id", [{"tenant_id": "tenant_demo"}]),
            pages_repo=FakePublishedPagesRepository(),
            secret_cipher=FakeCipher(), opener=self.opener)

    def test_matching_mode_uses_stored_stripe_price_id(self):
        offer = {**self.offer, "stripe_mode": "test"}
        product = json.loads(json.dumps(self.product))
        product["stripe_mode"] = "test"
        product["prices"][0]["stripe_price_id"] = "price_test_curated"
        self._run_simple_checkout(offer, product)
        payload = parse_qs(self.requests[0].data.decode("utf-8"))
        self.assertEqual(payload["line_items[0][price]"], ["price_test_curated"])
        self.assertNotIn("line_items[0][price_data][unit_amount]", payload)

    def test_cross_mode_stripe_price_id_is_ignored_and_priced_inline(self):
        # A live price id lingering on a product sold through a test offer must never be sent to the test key —
        # it self-heals to an inline price built from the stored amount.
        offer = {**self.offer, "stripe_mode": "test"}
        product = json.loads(json.dumps(self.product))
        product["stripe_mode"] = "live"
        product["prices"][0]["stripe_price_id"] = "price_live_curated"
        self._run_simple_checkout(offer, product)
        payload = parse_qs(self.requests[0].data.decode("utf-8"))
        self.assertNotIn("line_items[0][price]", payload)
        self.assertIn("line_items[0][price_data][unit_amount]", payload)

    def test_checkout_adds_application_fee_amount_for_connect_direct_charge(self):
        with patch.dict(os.environ, {"STRIPE_SECRET_KEY": "sk_live_platform"}, clear=False):
            handler(
                {
                    "httpMethod": "GET",
                    "queryStringParameters": {
                        "clientID": "tenant_demo",
                        "offer": "offer_simple_coffee",
                        "page_id": "page_simple_coffee",
                        "product_id": "prod_simple_coffee",
                        "price_id": "price_simple_coffee",
                        "success_url": "https://pages.example.com/thanks",
                        "cancel_url": "https://pages.example.com/buy",
                    },
                },
                None,
                offers_repo=FakeRepository("offer_id", [self.offer]),
                products_repo=FakeRepository("product_id", [self.product]),
                stripe_repo=FakeConnectStripeKeysRepository(),
                tenant_repo=FakeRepository("tenant_id", [{"tenant_id": "tenant_demo"}]),
                pages_repo=FakePublishedPagesRepository(),
                secret_cipher=FakeCipher(),
                opener=self.opener,
            )

        payload = parse_qs(self.requests[0].data.decode("utf-8"))
        # 1800 cents at the "basic" tier physical rate (10%) rounds to a 180 cent platform fee.
        self.assertEqual(payload["payment_intent_data[application_fee_amount]"], ["90"])
        self.assertEqual(payload["metadata[product_type]"], ["physical"])
        self.assertEqual(payload["metadata[tenant_plan]"], ["free"])

    def _offer_with_bump(self):
        offer = dict(self.offer)
        offer["funnel"] = {"order_bumps": [{"product_id": "prod_insulated_thermos", "price_id": "price_bump_thermos"}]}
        return offer

    def _checkout_with_bump(self, offer, bump_product, *, stripe_repo=None, bumps=None):
        return handler(
            {
                "httpMethod": "GET",
                "queryStringParameters": {
                    "clientID": "tenant_demo",
                    "offer": "offer_simple_coffee",
                    "product_id": "prod_simple_coffee",
                    "price_id": "price_simple_coffee",
                    "success_url": "https://pages.example.com/thanks",
                    "cancel_url": "https://pages.example.com/buy",
                    **({"bumps": bumps} if bumps is not None else {}),
                },
            },
            None,
            offers_repo=FakeRepository("offer_id", [offer]),
            products_repo=FakeRepository("product_id", [self.product, bump_product]),
            stripe_repo=stripe_repo or FakeStripeKeysRepository(),
            tenant_repo=FakeRepository("tenant_id", [{"tenant_id": "tenant_demo"}]),
            pages_repo=FakePublishedPagesRepository(),
            secret_cipher=FakeCipher(),
            opener=self.opener,
        )

    def test_checkout_saves_customer_and_pm_when_offer_has_post_purchase_upsell(self):
        # One-click upsells charge off-session, so a payment-mode checkout with a post-purchase opportunity must
        # create a customer + save the payment method for reuse (plans/OFFER_MODEL_REDESIGN.md §6, P3.2c).
        offer = dict(self.offer)
        offer["funnel"] = {"upsells": [{"product_id": "prod_simple_coffee", "price_id": "price_upsell_coffee"}]}
        self._checkout_with_bump(offer, self.product)
        payload = parse_qs(self.requests[0].data.decode("utf-8"))
        self.assertEqual(payload["mode"], ["payment"])
        self.assertEqual(payload["customer_creation"], ["always"])
        # Scoped to card/link (NOT the top-level payment_intent_data flag, which BNPL methods reject and which
        # would 400 the whole session when installments are offered).
        self.assertEqual(payload["payment_method_options[card][setup_future_usage]"], ["off_session"])
        self.assertEqual(payload["payment_method_options[link][setup_future_usage]"], ["off_session"])
        self.assertNotIn("payment_intent_data[setup_future_usage]", payload)

    def test_checkout_without_upsell_does_not_save_payment_method(self):
        self._checkout_with_bump(dict(self.offer), self.product)
        payload = parse_qs(self.requests[0].data.decode("utf-8"))
        self.assertNotIn("customer_creation", payload)
        self.assertNotIn("payment_method_options[card][setup_future_usage]", payload)
        self.assertNotIn("payment_intent_data[setup_future_usage]", payload)

    # plans/ORDER_BUMP_PLATFORM_FEE.md B1: the add-on is ticked on OUR page and arrives as `bumps=<our price
    # id>`. These replace the optional_items tests, which pinned the defect (no fee on the add-on).
    def test_checkout_prices_a_chosen_add_on_as_an_inline_line(self):
        _bump_offer, bump_product = order_bump_fixtures()
        self._checkout_with_bump(self._offer_with_bump(), bump_product, bumps="price_bump_thermos")

        payload = parse_qs(self.requests[0].data.decode("utf-8"))
        self.assertFalse([k for k in payload if k.startswith("optional_items")], "never optional_items")
        self.assertEqual(payload["line_items[1][price_data][unit_amount]"], ["500"])
        self.assertEqual(payload["line_items[1][price_data][product_data][name]"], ["Insulated Thermos"])
        self.assertEqual(payload["line_items[1][price_data][product_data][metadata][order_bump]"], ["1"])
        self.assertEqual(payload["line_items[1][price_data][product_data][metadata][price_id]"],
                         ["price_bump_thermos"])
        self.assertEqual(payload["line_items[1][quantity]"], ["1"])
        self.assertEqual(payload["metadata[order_bump_price_ids]"], ["price_bump_thermos"])  # OUR id
        self.assertNotIn("metadata[order_bump_ids]", payload)
        self.assertEqual(payload["metadata[product_id]"], ["prod_simple_coffee"])

    def test_an_unsynced_add_on_is_still_sold(self):
        """Inline pricing: an add-on no longer needs a Stripe sync to be offered."""
        _bump_offer, bump_product = order_bump_fixtures()
        bump_product["prices"][0]["stripe_price_id"] = None
        response = self._checkout_with_bump(self._offer_with_bump(), bump_product, bumps="price_bump_thermos")

        payload = parse_qs(self.requests[0].data.decode("utf-8"))
        self.assertEqual(response["statusCode"], 303)
        self.assertEqual(payload["line_items[1][price_data][unit_amount]"], ["500"])

    def test_no_add_on_is_charged_unless_the_buyer_chose_it(self):
        _bump_offer, bump_product = order_bump_fixtures()
        self._checkout_with_bump(self._offer_with_bump(), bump_product)

        payload = parse_qs(self.requests[0].data.decode("utf-8"))
        self.assertNotIn("line_items[1][quantity]", payload)
        self.assertFalse([k for k in payload if k.startswith("optional_items")])
        self.assertNotIn("metadata[order_bump_price_ids]", payload)

    def test_checkout_fee_includes_the_chosen_add_on(self):
        """The acceptance test for B1: 1800 + 500 at the free-tier physical 5% is 115, not the 90 it was."""
        _bump_offer, bump_product = order_bump_fixtures()
        with patch.dict(os.environ, {"STRIPE_SECRET_KEY": "sk_live_platform"}, clear=False):
            self._checkout_with_bump(self._offer_with_bump(), bump_product,
                                     stripe_repo=FakeConnectStripeKeysRepository(), bumps="price_bump_thermos")

        payload = parse_qs(self.requests[0].data.decode("utf-8"))
        self.assertEqual(payload["payment_intent_data[application_fee_amount]"], ["115"])

    def test_checkout_fee_without_an_add_on_is_unchanged(self):
        _bump_offer, bump_product = order_bump_fixtures()
        with patch.dict(os.environ, {"STRIPE_SECRET_KEY": "sk_live_platform"}, clear=False):
            self._checkout_with_bump(self._offer_with_bump(), bump_product, stripe_repo=FakeConnectStripeKeysRepository())

        payload = parse_qs(self.requests[0].data.decode("utf-8"))
        self.assertEqual(payload["payment_intent_data[application_fee_amount]"], ["90"])

    def test_a_repeated_add_on_is_bought_once(self):
        _bump_offer, bump_product = order_bump_fixtures()
        self._checkout_with_bump(self._offer_with_bump(), bump_product,
                                 bumps="price_bump_thermos,price_bump_thermos")

        payload = parse_qs(self.requests[0].data.decode("utf-8"))
        self.assertEqual(payload["line_items[1][quantity]"], ["1"])
        self.assertNotIn("line_items[2][quantity]", payload)

    def test_an_add_on_the_offer_does_not_sell_is_refused_before_stripe(self):
        _bump_offer, bump_product = order_bump_fixtures()
        for bumps in ("price_simple_coffee", "price_unknown", "bad id!"):
            with self.subTest(bumps=bumps):
                self.requests.clear()
                response = self._checkout_with_bump(self._offer_with_bump(), bump_product, bumps=bumps)
                self.assertEqual(response["statusCode"], 409)
                self.assertIn("no longer available", response["body"])
                self.assertNotIn("order bump", response["body"].lower())
                self.assertEqual(self.requests, [], "nothing reaches Stripe")

    def test_an_archived_add_on_is_refused(self):
        _bump_offer, bump_product = order_bump_fixtures()
        bump_product["status"] = "archived"
        response = self._checkout_with_bump(self._offer_with_bump(), bump_product, bumps="price_bump_thermos")
        self.assertEqual(response["statusCode"], 409)
        self.assertEqual(self.requests, [])

    def test_checkout_uses_selected_price_for_selectable_offer(self):
        offer = load_fixture("offer-creatine-standard.json")
        product = load_fixture("product-creatine-gummies.json")

        handler(
            {
                "httpMethod": "GET",
                "queryStringParameters": {
                    "tenant_id": "tenant_demo",
                    "offer": "offer_creatine_standard",
                    "product_id": "prod_creatine_gummies",
                    "price_id": "price_6bottle",
                    "success_url": "https://pages.example.com/thanks",
                    "cancel_url": "https://pages.example.com/buy",
                },
            },
            None,
            offers_repo=FakeRepository("offer_id", [offer]),
            products_repo=FakeRepository("product_id", [product]),
            stripe_repo=FakeStripeKeysRepository(),
            tenant_repo=FakeRepository("tenant_id", [{"tenant_id": "tenant_demo"}]),
            pages_repo=FakePublishedPagesRepository(),
            secret_cipher=FakeCipher(),
            opener=self.opener,
        )

        payload = parse_qs(self.requests[0].data.decode("utf-8"))
        self.assertEqual(payload["line_items[0][price_data][unit_amount]"], ["14900"])
        self.assertEqual(payload["line_items[0][quantity]"], ["1"])


if __name__ == "__main__":
    unittest.main()


class SabbathClosureTests(CheckoutHandlerTests):
    """The tenant's OWN closure (plans/TODO.md "Sabbath mode"), at the checkout gate."""

    ST_GEORGE_ORG = {"geo": {"latitude": 37.0965, "longitude": -113.5684}, "timezone": "America/Denver"}

    def _checkout(self, tenant, *, organization, now=None, settings=None):
        """Two patches, two different jobs.

        `sabbath_gate.site_organization_for` is looked up as a module global INSIDE `assert_store_open`,
        so patching it there works. `checkout.assert_store_open` is bound by name at import, so a clock
        has to be injected by wrapping the handler's own reference -- patching the gate module's
        attribute would rebind nothing the handler reads, and the test would pass while asserting
        nothing (the trap from test_lead_download).
        """
        from unittest.mock import patch
        from handlers import checkout as checkout_handler
        from stripe_link import sabbath_gate
        real = sabbath_gate.assert_store_open
        with patch.object(sabbath_gate, "site_organization_for", return_value=organization), \
             patch.object(checkout_handler, "assert_store_open",
                          lambda p, **kw: real(p, **{**kw, "now": now, "settings": settings or {}})):
            return handler(
                {"httpMethod": "GET", "queryStringParameters": {
                    "clientID": "tenant_demo", "offer": "offer_simple_coffee",
                    "product_id": "prod_simple_coffee", "price_id": "price_simple_coffee",
                    "success_url": "https://pages.example.com/thanks",
                    "cancel_url": "https://pages.example.com/buy"}},
                None,
                offers_repo=FakeRepository("offer_id", [self.offer]),
                products_repo=FakeRepository("product_id", [self.product]),
                stripe_repo=FakeStripeKeysRepository(),
                tenant_repo=FakeRepository("tenant_id", [tenant]),
                pages_repo=FakePublishedPagesRepository(),
                secret_cipher=FakeCipher(),
                opener=self.opener,
            )

    def test_a_tenant_who_never_enabled_it_checks_out_normally(self):
        response = self._checkout({"tenant_id": "tenant_demo"}, organization=self.ST_GEORGE_ORG)
        self.assertNotEqual(response["statusCode"], 503)

    def test_it_refuses_with_503_and_says_WHEN_it_reopens(self):
        """503, not 403: this is temporary and the shopper SHOULD come back. "Closed" without "until
        when" is the difference between a pause and a dead link."""
        import datetime, json
        from zoneinfo import ZoneInfo
        friday_evening = datetime.datetime(2026, 11, 6, 20, tzinfo=ZoneInfo("America/Denver"))
        response = self._checkout(
            {"tenant_id": "tenant_demo"}, organization=self.ST_GEORGE_ORG, now=friday_evening,
            settings={"sabbath": {"enabled": True, "before_minutes": 18, "after_minutes": 40}})
        self.assertEqual(response["statusCode"], 503)
        body = json.loads(response["body"])
        self.assertEqual(body["error"], "store_closed_sabbath")
        self.assertIn("resume_at", body)
        self.assertEqual(body["timezone"], "America/Denver")

    def test_a_SUSPENSION_is_not_masked_by_the_friendlier_message(self):
        """The platform's own refusals run first. A suspended store must not be reported as merely
        observing the Sabbath -- that would tell a shopper to come back on Sunday to a shop we closed."""
        import json
        response = self._checkout({"tenant_id": "tenant_demo", "billing_status": "suspended"},
                                  organization=self.ST_GEORGE_ORG,
                                  settings={"sabbath": {"enabled": True}})
        self.assertNotEqual(json.loads(response["body"]).get("error"), "store_closed_sabbath")

    def test_no_coordinates_leaves_the_store_OPEN(self):
        response = self._checkout({"tenant_id": "tenant_demo"}, organization={},
                                  settings={"sabbath": {"enabled": True}})
        self.assertNotEqual(response["statusCode"], 503)
