"""A Stripe create whose answer is lost must not leave a second product or a second price
(plans/WEBINAR_SALES.md §8.2, §14.9, §15.1 "sync commits need the lease").

`StripeAccount` below keeps what Stripe would keep and refuses what Stripe refuses, as probed on the
pinned version (plans/evidence/webinar_p0_stripe_probe.md, plans/evidence/webinar_p5/): a second create
with the same product id, a second price with the same `lookup_key` (archived or not), and a reused
idempotency key with different parameters.
"""
import json
import unittest

from handlers.product_sync import SYNC_LEASE, handler, run_product_sync
from stripe_link.domain.stripe_products import price_create_key, stripe_product_id_for
from stripe_link.stripe_client import StripeApiError
from tests.fakes import FakeDocumentRepository


def product_doc(**overrides):
    doc = {
        "schema_version": "2026-05-29", "document_type": "product", "tenant_id": "tenant_demo",
        "product_id": "local_abc123", "stripe_product_id": None, "stripe_mode": "test", "status": "active",
        "name": "Masterclass", "default_price_id": "price_a",
        "prices": [
            {"price_id": "price_a", "stripe_price_id": None, "currency": "usd", "unit_amount": 19900},
            {"price_id": "price_f", "stripe_price_id": None, "currency": "usd", "unit_amount": 9900,
             "context": "flash_sale"},
        ],
        "sync": {"status": "pending", "last_synced_at": None, "error": None},
    }
    doc.update(overrides)
    return doc


class StripeAccount:
    """Enough of Stripe to be wrong in the ways Stripe is strict about."""

    def __init__(self):
        self.products, self.prices, self.replays, self.calls = {}, {}, {}, []
        self.lose_answer_to = None           # (method, path): do it, then raise as a timeout would
        self._n = 0

    def __call__(self, method, path, *, api_key, stripe_account="", data=None, params=None, idempotency_key=None):
        self.calls.append((method, path))
        answer = self._do(method, path, dict(data or {}), dict(params or {}), idempotency_key)
        if self.lose_answer_to == (method, path):
            self.lose_answer_to = None
            raise TimeoutError("timed out")
        return answer

    def _do(self, method, path, data, params, key):
        if key:
            if key in self.replays:
                sent, answer = self.replays[key]
                if sent != data:
                    raise StripeApiError(400, "Keys for idempotent requests can only be used with the same "
                                              "parameters they were first used with.")
                return dict(answer)
        answer = self._act(method, path, data, params)
        if key:
            self.replays[key] = (data, dict(answer))
        return answer

    def _act(self, method, path, data, params):
        if method == "POST" and path == "/products":
            chosen = data.pop("id", None)
            if chosen and chosen in self.products:
                raise StripeApiError(400, "Product already exists.")
            self._n += 1
            product_id = chosen or f"prod_minted{self._n}"
            self.products[product_id] = {"id": product_id, "active": True, **data}
            return dict(self.products[product_id])
        if path.startswith("/products/"):
            product_id = path.split("/")[2]
            if product_id not in self.products:
                raise StripeApiError(404, f"No such product: '{product_id}'", "resource_missing")
            if method == "POST":
                self.products[product_id].update(data)
            return dict(self.products[product_id])
        if method == "POST" and path == "/prices":
            lookup = data.get("lookup_key")
            holder = next((row for row in self.prices.values() if lookup and row.get("lookup_key") == lookup), None)
            if holder:
                raise StripeApiError(400, f"Price {holder['id']} already uses this `lookup_key`.")
            self._n += 1
            price_id = f"price_minted{self._n}"
            self.prices[price_id] = {"id": price_id, "active": True, **data}
            return dict(self.prices[price_id])
        if method == "GET" and path == "/prices":
            if "lookup_keys[]" in params:
                return {"data": [dict(row) for row in self.prices.values()
                                 if row.get("lookup_key") == params["lookup_keys[]"]]}
            return {"data": [dict(row) for row in self.prices.values() if row.get("product") == params.get("product")]}
        if method == "POST" and path.startswith("/prices/"):
            row = self.prices[path.split("/")[2]]
            row.update({key: (value if not isinstance(value, str) else value == "true") if key == "active" else value
                        for key, value in data.items()})
            return dict(row)
        raise AssertionError(f"unexpected Stripe call {method} {path}")

    def active_prices(self):
        return [row for row in self.prices.values() if row["active"]]


def sync(product, stripe, now=1_800_000_000):
    return run_product_sync(product, api_key="sk_test_x", stripe_account="acct_1", caller=stripe, now=now)


class KeysTests(unittest.TestCase):
    def test_a_new_product_is_created_under_an_id_derived_from_ours(self):
        self.assertEqual(stripe_product_id_for({"product_id": "local_abc123"}), "jb_local_abc123")

    def test_an_id_stripe_could_not_carry_is_left_to_stripe(self):
        self.assertEqual(stripe_product_id_for({"product_id": "has space"}), "")
        self.assertEqual(stripe_product_id_for({"product_id": "x" * 80}), "")
        self.assertEqual(stripe_product_id_for({}), "")

    def test_the_price_key_follows_the_price_and_what_is_charged(self):
        base = {"product": "p", "currency": "usd", "unit_amount": 1000, "metadata": {"price_id": "price_a"}}
        key = price_create_key({"price_id": "price_a"}, base)
        self.assertEqual(key, price_create_key({"price_id": "price_a"}, dict(base)))
        self.assertNotEqual(key, price_create_key({"price_id": "price_a"}, {**base, "unit_amount": 2000}))
        self.assertNotEqual(key, price_create_key({"price_id": "price_b"}, base))
        self.assertNotEqual(key, price_create_key({"price_id": "price_a"}, {**base, "recurring": {"interval": "month"}}))
        # A label is not part of what is charged, and Stripe lets it change on the price it has.
        self.assertEqual(key, price_create_key({"price_id": "price_a"}, {**base, "nickname": "Popular"}))
        self.assertEqual(price_create_key({}, base), "")


class LostAnswerTests(unittest.TestCase):
    """The acceptance line: a Stripe call made to time out after succeeding, then retried, leaves one
    Stripe product and one price per price."""

    def _retry_after_losing(self, method, path):
        stripe = StripeAccount()
        stripe.lose_answer_to = (method, path)
        first, result = sync(product_doc(), stripe)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(first["sync"]["status"], "failed")
        # What the failed attempt learned is on the document it returned; a worker that died instead
        # would have stored nothing, so both retries are run.
        for start in (first, product_doc()):
            again, result = sync(start, stripe)
            self.assertEqual(result["status"], "success", result)
            self.assertEqual(list(stripe.products), ["jb_local_abc123"])
            self.assertEqual(len(stripe.prices), 2)
            self.assertEqual(len(stripe.active_prices()), 2)
            self.assertEqual(again["stripe_product_id"], "jb_local_abc123")
            self.assertEqual({row["stripe_price_id"] for row in again["prices"]}, set(stripe.prices))
        return stripe

    def test_the_product_create_is_lost(self):
        self._retry_after_losing("POST", "/products")

    def test_a_price_create_is_lost(self):
        self._retry_after_losing("POST", "/prices")

    def test_no_answer_is_a_failed_sync_and_not_a_crash(self):
        stripe = StripeAccount()
        stripe.lose_answer_to = ("POST", "/products")
        synced, result = sync(product_doc(), stripe)
        self.assertEqual(result["status"], "failed")
        self.assertIn("did not answer", synced["sync"]["error"])

    def test_the_retry_a_day_later_still_finds_the_price(self):
        """An idempotency key lives a day. After it has gone the lookup key still refuses the duplicate."""
        stripe = StripeAccount()
        stripe.lose_answer_to = ("POST", "/prices")
        sync(product_doc(), stripe)
        stripe.replays.clear()
        again, result = sync(product_doc(), stripe)
        self.assertEqual(result["status"], "success", result)
        self.assertEqual(len(stripe.prices), 2)

    def test_two_first_syncs_one_after_the_other_make_one_product(self):
        stripe = StripeAccount()
        a, _ = sync(product_doc(), stripe)
        b, _ = sync(product_doc(), stripe)          # the second worker read the product before the first wrote
        self.assertEqual(list(stripe.products), ["jb_local_abc123"])
        self.assertEqual(len(stripe.prices), 2)
        self.assertEqual([row["stripe_price_id"] for row in a["prices"]], [row["stripe_price_id"] for row in b["prices"]])


class AdoptionTests(unittest.TestCase):
    def test_a_product_under_our_id_that_is_not_ours_is_left_alone(self):
        stripe = StripeAccount()
        stripe.products["jb_local_abc123"] = {"id": "jb_local_abc123", "active": True,
                                              "metadata": {"tenant_id": "someone_else", "product_id": "local_abc123"}}
        synced, result = sync(product_doc(), stripe)
        self.assertEqual(result["status"], "success", result)
        self.assertNotEqual(synced["stripe_product_id"], "jb_local_abc123")
        self.assertEqual(stripe.products["jb_local_abc123"].get("name"), None)

    def test_a_product_that_already_has_a_stripe_id_keeps_it(self):
        stripe = StripeAccount()
        stripe.products["prod_old"] = {"id": "prod_old", "active": True}
        synced, result = sync(product_doc(stripe_product_id="prod_old"), stripe)
        self.assertEqual(result["status"], "success", result)
        self.assertEqual(synced["stripe_product_id"], "prod_old")
        self.assertEqual(list(stripe.products), ["prod_old"])

    def test_a_price_set_back_to_an_earlier_amount_reuses_its_archived_stripe_price(self):
        stripe = StripeAccount()
        first, _ = sync(product_doc(), stripe)
        original = first["prices"][0]["stripe_price_id"]
        first["prices"][0]["unit_amount"] = 24900
        second, result = sync(first, stripe)
        self.assertEqual(result["prices_replaced"], 1)
        self.assertFalse(stripe.prices[original]["active"])
        second["prices"][0]["unit_amount"] = 19900
        for forget_keys in (False, True):
            if forget_keys:
                stripe.replays.clear()
            third, result = sync(second, stripe)
            self.assertEqual(result["status"], "success", result)
            self.assertEqual(third["prices"][0]["stripe_price_id"], original)
            self.assertTrue(stripe.prices[original]["active"])
            self.assertEqual(len(stripe.prices), 3)
            self.assertEqual(len(stripe.active_prices()), 2)


class Context:
    def __init__(self, request_id):
        self.aws_request_id = request_id


class OneAtATimeTests(unittest.TestCase):
    def setUp(self):
        self.repo = FakeDocumentRepository("product_id")
        self.repo.put(product_doc())
        self.stripe = StripeAccount()

    def call(self, *, internal=False, request_id="req-1", now=1_800_000_000, repository=None):
        event = ({"internal_sync": True, "tenant_id": "tenant_demo", "product_id": "local_abc123", "mode": "test"}
                 if internal else
                 {"httpMethod": "POST", "pathParameters": {"product_id": "local_abc123"},
                  "queryStringParameters": {"tenant_id": "tenant_demo"},
                  "requestContext": {"authorizer": {"claims": {"custom:tenant_id": "tenant_demo"}}}})
        return handler(event, Context(request_id), repository=repository or self.repo,
                       stripe_repo=type("Keys", (), {"get": lambda self, tenant, mode="test": {}})(),
                       secret_cipher=object(), caller=self.stripe,
                       credentials_fn=lambda *args: ("sk_test_x", "acct_1"), now_fn=lambda: now,
                       sleep_fn=lambda seconds: None)

    def stored(self):
        return self.repo.get("tenant_demo", "local_abc123")

    def test_a_sync_gives_the_lease_back_and_stores_no_trace_of_it(self):
        response = self.call()
        self.assertEqual(response["statusCode"], 200)
        self.assertNotIn(SYNC_LEASE, self.stored())
        self.assertNotIn(SYNC_LEASE, json.loads(response["body"])["product"])
        self.assertEqual(self.stored()["stripe_product_id"], "jb_local_abc123")

    def test_a_second_sync_while_one_runs_does_not_call_stripe(self):
        self.repo.take_lease("tenant_demo", "local_abc123", field=SYNC_LEASE, owner="other", now=1_800_000_000,
                             until=1_800_000_060)
        self.assertEqual(self.call(internal=True), {"skipped": "sync_in_progress"})
        response = self.call()
        self.assertEqual(self.stripe.calls, [])
        body = json.loads(response["body"])
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(body["sync"], {"status": "in_progress"})
        self.assertNotIn(SYNC_LEASE, body["product"])

    def test_the_second_sync_reports_what_the_first_stored(self):
        """The dashboard asks for a sync right after a save that already started one: it is answered
        with the product the other sync wrote, so its status display is what it always was."""
        repo = self.repo
        repo.take_lease("tenant_demo", "local_abc123", field=SYNC_LEASE, owner="other", now=1_800_000_000,
                        until=1_800_000_060)

        class FinishesWhileWaiting:
            looks = 0

            def __getattr__(self, name):
                return getattr(repo, name)

            def get(self, tenant_id, document_id):
                FinishesWhileWaiting.looks += 1
                if FinishesWhileWaiting.looks == 3:
                    repo.put_if_lease({**product_doc(stripe_product_id="jb_local_abc123"),
                                       "sync": {"status": "success", "last_synced_at": 1, "error": None}},
                                      field=SYNC_LEASE, owner="other")
                return repo.get(tenant_id, document_id)

        response = self.call(repository=FinishesWhileWaiting())
        body = json.loads(response["body"])
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(body["sync"]["status"], "success")
        self.assertEqual(body["product"]["stripe_product_id"], "jb_local_abc123")
        self.assertEqual(self.stripe.calls, [])

    def test_a_lease_left_by_a_worker_that_died_clears_itself(self):
        self.repo.take_lease("tenant_demo", "local_abc123", field=SYNC_LEASE, owner="dead", now=1_800_000_000,
                             until=1_800_000_060)
        response = self.call(now=1_800_000_061)
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(self.stored()["sync"]["status"], "success")

    def test_a_result_is_not_written_over_a_product_saved_meanwhile(self):
        """The lease is the condition of the write. A save during the sync removes it, so the sync's
        older copy is dropped; what it made in Stripe is found by the next sync."""
        repo, stripe = self.repo, self.stripe
        original = stripe._act

        def save_during_the_sync(method, path, data, params):
            if (method, path) == ("POST", "/prices") and not getattr(self, "_saved", False):
                self._saved = True
                repo.put(product_doc(name="Renamed while syncing"))       # an editor's save: no lease
            return original(method, path, data, params)

        stripe._act = save_during_the_sync
        self.assertEqual(self.call(internal=True), {"skipped": "superseded"})
        self.assertEqual(self.stored()["name"], "Renamed while syncing")
        self.assertIsNone(self.stored()["stripe_product_id"])
        # The sync that save started:
        self.call(internal=True, request_id="req-2")
        self.assertEqual(self.stored()["stripe_product_id"], "jb_local_abc123")
        self.assertEqual(list(stripe.products), ["jb_local_abc123"])
        self.assertEqual(len(stripe.prices), 2)
        self.assertEqual(stripe.products["jb_local_abc123"]["name"], "Renamed while syncing")

    def test_a_save_never_stores_the_sync_s_mark(self):
        from handlers.products import handler as products_handler
        source = open(products_handler.__code__.co_filename, encoding="utf-8").read()
        self.assertIn('document.pop("sync_lease", None)', source)


if __name__ == "__main__":
    unittest.main()
