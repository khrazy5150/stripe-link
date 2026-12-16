"""What a sale or flash sale view shows is what every path out of it charges (plans/WEBINAR_SALES.md §20).

P2 made the price card's own click charge the price it showed. Three ways around the card were left:
the page's static link (a visitor with no JavaScript), the listicle cart, and the "ended" page with no
way forward. These are those.
"""
import json
import re
import unittest
from html import unescape
from unittest import mock
from urllib.parse import parse_qs, urlparse

from handlers import cart as cart_handler
from handlers.cart_checkout import handler as cart_checkout
from stripe_link.domain.cart import (CartPriceEnded, has_flash_line, line_offer, reprice_ended_lines,
                                     resolve_cart_line, resolved_items_for_checkout)
from stripe_link.domain.fees import clear_config_cache
from stripe_link.domain.pricing import offer_in_price_context, resolve_offer
from stripe_link.runtime.html import render_page
from test_cart_checkout import FakeCipher, FakeRepo, FakeResponse, FakeStripeKeysRepository
from test_sales_funnel_p1 import _product_with_sales, load

NOW = 1_800_000_000
_RETURN_HOSTS = mock.patch("stripe_link.return_url_policy.allowed_hosts", return_value={"p.example.com"})


def setUpModule():
    _RETURN_HOSTS.start()


def tearDownModule():
    _RETURN_HOSTS.stop()


def _cta(html):
    tag = re.search(r'<a class="sl-cta" href="([^"]+)"([^>]*)>([^<]*)</a>', html)
    href, attrs, text = unescape(tag.group(1)), tag.group(2), tag.group(3)
    data = dict(re.findall(r'data-([a-z-]+)="([^"]*)"', attrs))
    return {"query": {k: v[0] for k, v in parse_qs(urlparse(href).query).items()}, "data": data, "text": unescape(text)}


class TheStaticLinkTests(unittest.TestCase):
    """No script has run: the markup alone must agree with itself."""

    def setUp(self):
        self.offer = load("offer-creatine-standard.json")
        self.page = load("page-creatine-standard.json")
        self.product = _product_with_sales(sale_qtys=(1, 2, 6))     # 2 is the offer's default tier
        for q in (1, 2, 6):
            std = next(p for p in self.product["prices"] if int(p.get("quantity") or 1) == q
                       and str(p.get("context") or "standard") == "standard")
            self.product["prices"].append({**std, "price_id": f"price_flash_sale_{q}",
                                           "unit_amount": int(std["unit_amount"] * 0.5), "context": "flash_sale"})

    def _render(self, context):
        return render_page(self.page, self.offer, {self.product["product_id"]: self.product},
                           checkout_url="https://api.x/checkout", api_base_url="https://api.x",
                           canonical_url="https://x/p", price_context=context)

    def _amount(self, price_id):
        return next(int(p["unit_amount"]) for p in self.product["prices"] if p["price_id"] == price_id)

    def test_the_standard_view_is_unchanged(self):
        cta = _cta(self._render("standard"))
        self.assertNotIn("sale", cta["query"]["price_id"])
        self.assertEqual(cta["query"]["price_id"], cta["data"]["checkout-price-id"])
        self.assertNotIn("checkout-standard-price-id", cta["data"])

    def test_each_view_links_to_the_price_its_checked_card_shows(self):
        standard = _cta(self._render("standard"))
        for context in ("sale", "flash_sale"):
            with self.subTest(context):
                html = self._render(context)
                cta = _cta(html)
                checked = re.search(r'data-price-id="([^"]+)"[^>]*data-default="true"', html) \
                    or re.search(r'data-default="true"[^>]*data-price-id="([^"]+)"', html)
                self.assertTrue(cta["query"]["price_id"].startswith(f"price_{context}_"))
                if checked:
                    self.assertEqual(cta["query"]["price_id"], checked.group(1))
                # the link, the attribute the script reads, the amount and the words all say the same thing
                self.assertEqual(cta["data"]["checkout-price-id"], cta["query"]["price_id"])
                self.assertEqual(int(cta["data"]["cta-amount"]), self._amount(cta["query"]["price_id"]))
                self.assertIn(f"{self._amount(cta['query']['price_id']) / 100:.2f}", cta["text"])
                # and it remembers where to go back to
                self.assertEqual(cta["data"]["checkout-standard-price-id"], standard["query"]["price_id"])
                self.assertEqual(cta["data"]["checkout-standard-amount"], standard["data"]["cta-amount"])

    def test_a_view_with_no_price_in_that_context_is_the_standard_page(self):
        self.product["prices"] = [p for p in self.product["prices"] if p.get("context", "standard") != "flash_sale"]
        self.assertEqual(_cta(self._render("flash_sale"))["query"], _cta(self._render("standard"))["query"])

    def test_the_button_goes_back_by_itself_when_the_window_closes(self):
        html = self._render("sale")
        self.assertIn("a.sl-cta[data-checkout-standard-price-id]", html)
        self.assertIn("applyCta(useStandard);", html)
        self.assertNotIn("applyCta", self._render("standard"))

    def test_the_pairing_is_the_one_checkout_uses(self):
        products = {self.product["product_id"]: self.product}
        offer, selected = offer_in_price_context(self.offer, products, {}, "sale")
        self.assertIsNot(offer, self.offer)
        resolved = resolve_offer(offer, products, selected)
        self.assertTrue(all(line["context"] == "sale" for line in resolved["items"]))
        same, untouched = offer_in_price_context(self.offer, products, {"x": "y"}, "upsell")
        self.assertIs(same, self.offer)
        self.assertEqual(untouched, {"x": "y"})


def _product(pid, std, sale=None, flash=None):
    prices = [{"price_id": f"{pid}_std", "stripe_price_id": None, "currency": "usd", "unit_amount": std,
               "quantity": 1, "context": "standard"}]
    if sale:
        prices.append({**prices[0], "price_id": f"{pid}_sale", "unit_amount": sale, "context": "sale"})
    if flash:
        prices.append({**prices[0], "price_id": f"{pid}_flash", "unit_amount": flash, "context": "flash_sale"})
    return {"schema_version": "2026-05-29", "document_type": "product", "tenant_id": "t1", "product_id": pid,
            "name": pid.upper(), "product_type": "digital", "status": "active", "default_price_id": f"{pid}_std",
            "prices": prices}


def _offer():
    return {"schema_version": "2026-05-29", "document_type": "offer", "tenant_id": "t1", "offer_id": "off_1",
            "name": "Best Sellers", "offer_type": "listicle", "product_intent": "transaction",
            "stripe_mode": "test", "status": "active", "discount": {"mode": "none"}, "checkout": {"mode": "payment"},
            "items": [{"product_id": "a", "default_price_id": "a_std"}, {"product_id": "b", "default_price_id": "b_std"}]}


def _page(**windows):
    return {"tenant_id": "t1", "page_id": "page_1", "status": "published", "offer_id": "off_1", **windows}


def _line(pid, price_id, amount, qty=1):
    return {"line_id": f"l_{price_id}", "product_id": pid, "service_id": "", "price_id": price_id, "qty": qty,
            "unit_amount": amount, "currency": "usd", "name": pid.upper(), "image": ""}


class TheCartTests(unittest.TestCase):
    def setUp(self):
        self.offer = _offer()
        self.products = {"a": _product("a", 2000, sale=1500, flash=1000), "b": _product("b", 3000)}

    def test_a_line_added_from_a_sale_view_is_priced_as_the_view_showed_it(self):
        offer, context = line_offer(self.offer, self.products, product_id="a", price_id="a_sale")
        self.assertEqual(context, "sale")
        line = resolve_cart_line(offer, self.products, {}, product_id="a", price_id="a_sale")
        self.assertEqual((line["price_id"], line["unit_amount"]), ("a_sale", 1500))

    def test_prices_that_are_nobodys_pair_still_fall_back_to_the_everyday_price(self):
        self.products["a"]["prices"].append({**self.products["a"]["prices"][0], "price_id": "a_up",
                                             "unit_amount": 1, "context": "upsell"})
        for asked in ("a_up", "b_sale", "nonsense", ""):
            with self.subTest(asked):
                offer, context = line_offer(self.offer, self.products, product_id="a", price_id=asked)
                self.assertEqual(context, "")
                line = resolve_cart_line(offer, self.products, {}, product_id="a", price_id=asked)
                self.assertEqual(line["unit_amount"], 2000)

    def test_checkout_charges_the_sale_price_only_while_this_page_runs_the_sale(self):
        cart = {"line_items": [_line("a", "a_sale", 1500, 2), _line("b", "b_std", 3000)]}
        items = resolved_items_for_checkout(cart, self.offer, self.products, {},
                                            page=_page(sale={"enabled": True}), now=NOW)
        self.assertEqual([(i["price_id"], i["unit_amount"], i["quantity"], i["context"]) for i in items],
                         [("a_sale", 1500, 2, "sale"), ("b_std", 3000, 1, "")])
        for name, page in {"no page": None, "sale off": _page(sale={"enabled": False}),
                           "sale over": _page(sale={"enabled": True, "ends_at": NOW}),
                           "only a flash sale": _page(flash_sale={"enabled": True, "ends_at": NOW + 9}),
                           "another offer's page": {**_page(sale={"enabled": True}), "offer_id": "x"}}.items():
            with self.subTest(name):
                with self.assertRaises(CartPriceEnded):
                    resolved_items_for_checkout(cart, self.offer, self.products, {}, page=page, now=NOW)

    def test_a_cart_of_everyday_prices_needs_no_page_at_all(self):
        cart = {"line_items": [_line("a", "a_std", 2000), _line("b", "b_std", 3000)]}
        items = resolved_items_for_checkout(cart, self.offer, self.products, {})
        self.assertEqual([i["unit_amount"] for i in items], [2000, 3000])
        self.assertFalse(has_flash_line(items))

    def test_a_flash_line_has_a_deadline_to_the_second(self):
        cart = {"line_items": [_line("a", "a_flash", 1000)]}
        page = _page(flash_sale={"enabled": True, "ends_at": NOW + 1})
        self.assertTrue(has_flash_line(resolved_items_for_checkout(cart, self.offer, self.products, {}, page=page, now=NOW)))
        with self.assertRaises(CartPriceEnded):
            resolved_items_for_checkout(cart, self.offer, self.products, {}, page=page, now=NOW + 1)

    def test_an_ended_line_moves_to_the_same_tier_at_todays_price_and_merges(self):
        cart = {"line_items": [_line("a", "a_sale", 1500, 2), _line("a", "a_std", 2000, 1), _line("b", "b_std", 3000)]}
        cart["line_items"][1]["line_id"] = resolve_cart_line(self.offer, self.products, {}, product_id="a",
                                                             price_id="a_std")["line_id"]
        self.assertTrue(reprice_ended_lines(cart, self.offer, self.products, {}, page=_page(), now=NOW))
        self.assertEqual(sorted((l["price_id"], l["qty"], l["unit_amount"]) for l in cart["line_items"]),
                         [("a_std", 3, 2000), ("b_std", 1, 3000)])
        self.assertEqual((cart["total_amount"], cart["item_count"]), (9000, 4))
        self.assertFalse(reprice_ended_lines(cart, self.offer, self.products, {}, page=_page(), now=NOW))


class _Carts(FakeRepo):
    def __init__(self, documents):
        super().__init__("cart_id", documents)
        self.saved = []

    def put(self, document):
        self.saved.append(json.loads(json.dumps(document)))
        self.documents[(document["tenant_id"], document["cart_id"])] = document


class TheCartHandlersTests(unittest.TestCase):
    def setUp(self):
        clear_config_cache()
        self.requests = []
        self.products = [_product("a", 2000, sale=1500, flash=1000), _product("b", 3000)]

    def tearDown(self):
        clear_config_cache()

    def opener(self, request, timeout=20):
        self.requests.append(request)
        return FakeResponse()

    def _cart(self, lines):
        return {"schema_version": 1, "document_type": "cart", "tenant_id": "t1", "cart_id": "cartabc123",
                "offer_id": "off_1", "line_items": lines, "created_at": 1000, "status": "open"}

    def _checkout(self, cart, page, now=NOW):
        self.carts = _Carts([cart])
        with mock.patch("handlers.cart_checkout.time.time", return_value=now):
            return cart_checkout(
                {"httpMethod": "POST", "body": json.dumps({
                    "tenant_id": "t1", "cart_id": "cartabc123", "page_id": "page_1",
                    "success_url": "https://p.example.com/thanks", "cancel_url": "https://p.example.com/buy"})}, None,
                carts_repo=self.carts, offers_repo=FakeRepo("offer_id", [_offer()]),
                products_repo=FakeRepo("product_id", self.products), services_repo=FakeRepo("service_id", []),
                stripe_repo=FakeStripeKeysRepository(),
                tenant_repo=FakeRepo("tenant_id", [{"tenant_id": "t1", "billing_status": "active"}]),
                pages_repo=FakeRepo("page_id", [page]), secret_cipher=FakeCipher(), opener=self.opener)

    def _sent(self):
        return {k: v[0] for k, v in parse_qs(self.requests[-1].data.decode()).items()}

    def test_adding_from_a_sale_view_stores_the_price_the_view_showed(self):
        carts = _Carts([])
        carts.get = lambda tenant_id, cart_id: None
        with mock.patch.object(cart_handler, "validate_cart", lambda cart: None):
            response = cart_handler.add_item(
                {"httpMethod": "POST", "body": json.dumps({"tenant_id": "t1", "offer_id": "off_1", "product_id": "a",
                                                           "price_id": "a_sale", "page_id": "page_1"})},
                carts_repo=carts, offers_repo=FakeRepo("offer_id", [_offer()]),
                products_repo=FakeRepo("product_id", self.products), services_repo=FakeRepo("service_id", []),
                cart_tokens_repo=None, now=NOW)
        self.assertEqual(response["statusCode"], 201, response["body"])
        line = json.loads(response["body"])["cart"]["line_items"][0]
        self.assertEqual((line["price_id"], line["unit_amount"]), ("a_sale", 1500))

    def test_the_sale_price_is_charged_while_the_sale_is_on(self):
        response = self._checkout(self._cart([_line("a", "a_sale", 1500, 2), _line("b", "b_std", 3000)]),
                                  _page(sale={"enabled": True}))
        self.assertEqual(response["statusCode"], 200, response["body"])
        sent = self._sent()
        self.assertEqual((sent["line_items[0][price_data][unit_amount]"], sent["line_items[0][quantity]"]), ("1500", "2"))
        self.assertEqual(sent["line_items[1][price_data][unit_amount]"], "3000")
        self.assertNotIn("expires_at", sent)

    def test_after_the_sale_nothing_is_charged_and_the_cart_is_put_right(self):
        response = self._checkout(self._cart([_line("a", "a_sale", 1500, 2), _line("b", "b_std", 3000)]),
                                  _page(sale={"enabled": True, "ends_at": NOW - 1}))
        self.assertEqual(response["statusCode"], 409)
        body = json.loads(response["body"])
        self.assertEqual(body["error"], "offer_ended")
        self.assertEqual(body["message"], "This offer has ended. Your cart now shows the current prices.")
        self.assertEqual(self.requests, [])                                   # Stripe never heard of it
        self.assertEqual(sorted((l["price_id"], l["unit_amount"], l["qty"]) for l in body["cart"]["line_items"]),
                         [("a_std", 2000, 2), ("b_std", 3000, 1)])
        self.assertEqual(body["cart"]["total_amount"], 7000)
        self.assertEqual(len(self.carts.saved), 1)                            # saved, so the retry pays it
        again = self._checkout(self.carts.saved[0], _page(sale={"enabled": True, "ends_at": NOW - 1}))
        self.assertEqual(again["statusCode"], 200, again["body"])
        self.assertEqual(self._sent()["line_items[0][price_data][unit_amount]"], "2000")

    def test_a_cart_that_could_not_be_saved_is_not_said_to_be_corrected(self):
        """Found on DEV: the function could not write carts, the failure was swallowed, and the buyer was
        told their cart showed current prices while it did not and never would."""
        cart = self._cart([_line("a", "a_sale", 1500, 2)])
        carts = _Carts([cart])
        carts.put = mock.Mock(side_effect=RuntimeError("AccessDenied"))
        with mock.patch("handlers.cart_checkout.time.time", return_value=NOW), self.assertLogs("handlers.cart_checkout", "ERROR"):
            response = cart_checkout(
                {"httpMethod": "POST", "body": json.dumps({
                    "tenant_id": "t1", "cart_id": "cartabc123", "page_id": "page_1",
                    "success_url": "https://p.example.com/thanks", "cancel_url": "https://p.example.com/buy"})}, None,
                carts_repo=carts, offers_repo=FakeRepo("offer_id", [_offer()]),
                products_repo=FakeRepo("product_id", self.products), services_repo=FakeRepo("service_id", []),
                stripe_repo=FakeStripeKeysRepository(),
                tenant_repo=FakeRepo("tenant_id", [{"tenant_id": "t1", "billing_status": "active"}]),
                pages_repo=FakeRepo("page_id", [_page()]), secret_cipher=FakeCipher(), opener=self.opener)
        body = json.loads(response["body"])
        self.assertEqual((response["statusCode"], body["message"]), (409, "This offer has ended."))
        self.assertNotIn("cart", body)
        self.assertEqual(self.requests, [])

    def test_the_function_that_puts_the_cart_right_may_put_a_cart_and_no_more(self):
        """Least privilege: read, plus PutItem on the carts table. Not update, not delete, not CRUD."""
        from pathlib import Path
        template = (Path(__file__).resolve().parents[1] / "template.yaml").read_text()
        block = template[template.index("Handler: handlers.cart_checkout.handler"):]
        block = block[:block.index("Metadata:")]          # this function's own Policies block
        self.assertRegex(block, r"Action: dynamodb:PutItem\s+Resource: !Sub \[\"arn:[^\"]*:table/\$\{CartsTable\}\"")
        self.assertNotIn("DynamoDBCrudPolicy", block)
        for action in ("dynamodb:DeleteItem", "dynamodb:UpdateItem", "dynamodb:*"):
            self.assertNotIn(action, block)

    def test_a_flash_cart_is_locked_for_thirty_one_minutes_and_refused_after_the_end(self):
        page = _page(flash_sale={"enabled": True, "ends_at": NOW + 10})
        self.assertEqual(self._checkout(self._cart([_line("a", "a_flash", 1000)]), page)["statusCode"], 200)
        self.assertEqual(self._sent()["expires_at"], str(NOW + 1860))
        self.assertEqual(self._sent()["line_items[0][price_data][unit_amount]"], "1000")
        self.requests.clear()
        self.assertEqual(self._checkout(self._cart([_line("a", "a_flash", 1000)]), page, now=NOW + 10)["statusCode"], 409)
        self.assertEqual(self.requests, [])

    def test_the_page_script_shows_the_corrected_cart(self):
        from stripe_link.runtime import html
        self.assertIn("if (!ok) { if (d && d.cart) serverCart = d.cart; throw new Error(", open(html.__file__).read())


if __name__ == "__main__":
    unittest.main()
