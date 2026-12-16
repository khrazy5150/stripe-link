"""A page flash sale's price is sold only while the sale is on, by the server's clock
(plans/WEBINAR_SALES.md §6.2, decision §12.1-2; P2 acceptance).

Before this the deadline was kept by the page's script alone: the flash price id worked at checkout
before the sale, after it, and for an offer whose page never ran one.
"""
import json
import unittest
from unittest import mock
from urllib.parse import parse_qs

from handlers.checkout import handler
from stripe_link.domain.fees import clear_config_cache
from stripe_link.domain.funnels import page_flash_sale_refusal, page_view_price_refusal
from test_checkout_handler import (FakeCipher, FakeRepository, FakeResponse, FakeStripeKeysRepository,
                                   load_fixture)

NOW = 1_800_000_000
_RETURN_HOSTS = mock.patch("stripe_link.return_url_policy.allowed_hosts", return_value={"pages.example.com"})


def setUpModule():
    _RETURN_HOSTS.start()


def tearDownModule():
    _RETURN_HOSTS.stop()


def _page(**flash):
    page = {"tenant_id": "tenant_demo", "page_id": "page_1", "status": "published", "offer_id": "offer_simple_coffee"}
    if flash:
        page["flash_sale"] = flash
    return page


class TheRuleTests(unittest.TestCase):
    def test_open_only_inside_the_pages_own_window(self):
        page = _page(enabled=True, starts_on=NOW - 100, ends_at=NOW + 100)
        self.assertEqual(page_flash_sale_refusal(page, offer_id="offer_simple_coffee", now=NOW), "")
        self.assertEqual(page_flash_sale_refusal(page, offer_id="offer_simple_coffee", now=NOW + 99), "")
        self.assertEqual(page_flash_sale_refusal(page, offer_id="offer_simple_coffee", now=NOW + 100),
                         "This offer has ended.")
        self.assertEqual(page_flash_sale_refusal(page, offer_id="offer_simple_coffee", now=NOW - 101),
                         "This offer has not started yet.")

    def test_everything_that_is_not_an_open_sale_on_this_offers_page_refuses(self):
        open_sale = dict(enabled=True, ends_at=NOW + 100)
        cases = {
            "no page": None,
            "a page with no sale": _page(),
            "a sale switched off": _page(enabled=False, ends_at=NOW + 100),
            "a sale with no end": _page(enabled=True),
            "another offer's page": {**_page(**open_sale), "offer_id": "offer_other"},
            "a page with no offer": {**_page(**open_sale), "offer_id": ""},
            "a window that is not a number": _page(enabled=True, ends_at="soon"),
        }
        for name, page in cases.items():
            with self.subTest(name):
                self.assertTrue(page_flash_sale_refusal(page, offer_id="offer_simple_coffee", now=NOW))
        self.assertTrue(page_flash_sale_refusal(_page(**open_sale), offer_id="", now=NOW))


class _Pages:
    def __init__(self, page):
        self.page = page

    def get(self, tenant_id, page_id):
        return self.page if self.page and self.page["page_id"] == page_id else None


class CheckoutKeepsTheDeadlineTests(unittest.TestCase):
    def setUp(self):
        clear_config_cache()
        self.offer = load_fixture("offer-simple-coffee.json")
        self.product = load_fixture("product-simple-coffee.json")
        standard = self.product["prices"][0]
        self.product["prices"].append({**standard, "price_id": "price_flash", "stripe_price_id": "price_stripe_flash",
                                       "unit_amount": int(standard["unit_amount"]) // 2, "context": "flash_sale"})
        self.requests = []

    def tearDown(self):
        clear_config_cache()

    def opener(self, request, timeout=20):
        self.requests.append(request)
        return FakeResponse()

    def _checkout(self, page, *, price_id="price_flash", now=NOW, method="GET", page_id="page_1",
                  product_id="prod_simple_coffee"):
        params = {"clientID": "tenant_demo", "offer": "offer_simple_coffee", "product_id": product_id,
                  "price_id": price_id, "success_url": "https://pages.example.com/thanks",
                  "cancel_url": "https://pages.example.com/buy"}
        if page_id:
            params["page_id"] = page_id
        with mock.patch("handlers.checkout.time.time", return_value=now):
            return handler({"httpMethod": method, "queryStringParameters": params}, None,
                           offers_repo=FakeRepository("offer_id", [self.offer]),
                           products_repo=FakeRepository("product_id", [self.product]),
                           stripe_repo=FakeStripeKeysRepository(),
                           tenant_repo=FakeRepository("tenant_id", [{"tenant_id": "tenant_demo"}]),
                           pages_repo=_Pages(page), secret_cipher=FakeCipher(), opener=self.opener)

    def _sent(self):
        return {key: values[0] for key, values in parse_qs(self.requests[-1].data.decode()).items()}

    def test_inside_the_window_the_flash_price_is_charged(self):
        response = self._checkout(_page(enabled=True, starts_on=NOW - 60, ends_at=NOW + 60))
        self.assertIn(response["statusCode"], (302, 303), response.get("body"))
        self.assertEqual(self._sent()["line_items[0][price]"], "price_stripe_flash")

    def test_an_offer_with_one_fixed_price_charges_the_flash_price_it_showed(self):
        """It used to charge the standard price for what the page showed cheaper: the id was ignored."""
        self.offer["items"] = [{"product_id": "prod_simple_coffee", "price_id": "price_simple_coffee", "quantity": 1}]
        self.offer["eligibility"] = {"allowed_price_contexts": ["standard"]}
        response = self._checkout(_page(enabled=True, ends_at=NOW + 60))
        self.assertIn(response["statusCode"], (302, 303), response.get("body"))
        self.assertEqual(self._sent()["line_items[0][price]"], "price_stripe_flash")
        self.requests.clear()
        self.assertEqual(self._checkout(_page(enabled=True, ends_at=NOW - 60))["statusCode"], 409)
        self.assertEqual(self.requests, [])

    def test_a_flash_price_that_is_not_paired_to_anything_the_offer_sells_is_not_charged(self):
        flash = next(price for price in self.product["prices"] if price["price_id"] == "price_flash")
        flash["quantity"] = 6                               # a flash price for a tier this offer does not sell
        response = self._checkout(_page(enabled=True, ends_at=NOW + 60))
        self.assertEqual(response["statusCode"], 400)
        self.assertEqual(self.requests, [])

    def test_after_it_the_answer_is_ended_and_nothing_is_charged_or_substituted(self):
        response = self._checkout(_page(enabled=True, ends_at=NOW - 1))
        self.assertEqual(response["statusCode"], 409)
        self.assertIn("This offer has ended.", response["body"])
        self.assertEqual(self.requests, [])

    def test_one_second_either_side_of_the_end(self):
        page = _page(enabled=True, ends_at=NOW)
        self.assertIn(self._checkout(page, now=NOW - 1)["statusCode"], (302, 303))
        self.assertEqual(self._checkout(page, now=NOW)["statusCode"], 409)

    def test_before_it_starts(self):
        response = self._checkout(_page(enabled=True, starts_on=NOW + 10, ends_at=NOW + 100))
        self.assertEqual(response["statusCode"], 409)
        self.assertIn("has not started yet", response["body"])
        self.assertEqual(self.requests, [])

    def test_a_flash_price_id_with_no_page_or_no_sale_behind_it_is_refused(self):
        """Which is also how a webinar's limited-time price would be reached without its room."""
        for name, response in (("no page named", self._checkout(_page(), page_id="")),
                               ("a page that runs no sale", self._checkout(_page())),
                               ("another offer's sale", self._checkout({**_page(enabled=True, ends_at=NOW + 60),
                                                                        "offer_id": "offer_other"}))):
            with self.subTest(name):
                self.assertEqual(response["statusCode"], 409)
        self.assertEqual(self.requests, [])

    def test_the_api_path_is_told_in_json(self):
        response = self._checkout(_page(enabled=True, ends_at=NOW - 1), method="POST")
        self.assertEqual(response["statusCode"], 409)
        self.assertEqual(json.loads(response["body"])["error"], "offer_ended")

    def test_the_standard_price_is_untouched_by_all_of_this(self):
        for page in (_page(), _page(enabled=True, ends_at=NOW - 1), _page(enabled=True, ends_at=NOW + 60)):
            self.requests.clear()
            response = self._checkout(page, price_id="price_simple_coffee")
            self.assertIn(response["statusCode"], (302, 303), response.get("body"))
            self.assertEqual(self._sent()["line_items[0][price_data][unit_amount]"], "1800")


class TheSaleViewChargesWhatItShowsTests(CheckoutKeepsTheDeadlineTests):
    """The plain /sale view had the same defect and gets the same rule (author, 2026-12-15): its own
    switch on the page, an optional end, and nothing a buyer can ask for that the page is not showing."""

    def setUp(self):
        super().setUp()
        standard = self.product["prices"][0]
        self.product["prices"].append({**standard, "price_id": "price_sale", "stripe_price_id": "price_stripe_sale",
                                       "unit_amount": 1200, "context": "sale"})

    def _sale_page(self, **sale):
        page = _page()
        page["sale"] = sale
        return page

    def test_the_rule(self):
        ask = lambda page, now=NOW: page_view_price_refusal(page, offer_id="offer_simple_coffee", context="sale", now=now)
        self.assertEqual(ask(self._sale_page(enabled=True)), "")                       # no end = on until switched off
        self.assertEqual(ask(self._sale_page(enabled=True, ends_at=str(NOW + 5))), "")  # stored as text by DynamoDB
        for name, page in {"ended": self._sale_page(enabled=True, ends_at=NOW), "off": self._sale_page(enabled=False),
                           "none": _page(), "no page": None,
                           "another offer's": {**self._sale_page(enabled=True), "offer_id": "x"}}.items():
            with self.subTest(name):
                self.assertTrue(ask(page))
        self.assertTrue(page_view_price_refusal(self._sale_page(enabled=True), offer_id="offer_simple_coffee",
                                                context="upsell", now=NOW))

    def test_a_tier_chooser_charges_the_sale_price_while_the_sale_is_on(self):
        response = self._checkout(self._sale_page(enabled=True), price_id="price_sale")
        self.assertIn(response["statusCode"], (302, 303), response.get("body"))
        self.assertEqual(self._sent()["line_items[0][price]"], "price_stripe_sale")

    def test_a_fixed_price_offer_charges_the_sale_price_while_the_sale_is_on(self):
        self.offer["items"] = [{"product_id": "prod_simple_coffee", "price_id": "price_simple_coffee", "quantity": 1}]
        self.offer["eligibility"] = {"allowed_price_contexts": ["standard"]}
        response = self._checkout(self._sale_page(enabled=True, ends_at=NOW + 60), price_id="price_sale")
        self.assertIn(response["statusCode"], (302, 303), response.get("body"))
        self.assertEqual(self._sent()["line_items[0][price]"], "price_stripe_sale")

    def test_the_sale_price_cannot_be_asked_for_when_the_page_is_not_showing_it(self):
        cases = {"sale switched off": self._sale_page(enabled=False), "sale over": self._sale_page(enabled=True, ends_at=NOW - 1),
                 "page runs no sale": _page(), "another offer's sale": {**self._sale_page(enabled=True), "offer_id": "x"},
                 "only a flash sale is on": _page(enabled=True, ends_at=NOW + 60)}
        for name, page in cases.items():
            with self.subTest(name):
                response = self._checkout(page, price_id="price_sale")
                self.assertEqual(response["statusCode"], 409)
        self.assertEqual(self._checkout(self._sale_page(enabled=True), price_id="price_sale", page_id="")["statusCode"], 409)
        self.assertEqual(self.requests, [])

    def test_each_tier_is_paired_to_its_own_sale_price_and_no_other(self):
        standard = self.product["prices"][0]
        self.product["prices"] += [
            {**standard, "price_id": "price_six", "stripe_price_id": "price_stripe_six", "quantity": 6, "unit_amount": 9000},
            {**standard, "price_id": "price_six_sale", "stripe_price_id": "price_stripe_six_sale", "quantity": 6,
             "unit_amount": 6000, "context": "sale"},
            {**standard, "price_id": "price_twelve_sale", "stripe_price_id": "price_stripe_twelve_sale", "quantity": 12,
             "unit_amount": 100, "context": "sale"},
        ]
        self.offer["items"][0]["selectable_prices"].append({"price_id": "price_six", "quantity": 6, "label": "Six Bags"})
        page = self._sale_page(enabled=True)
        self.assertIn(self._checkout(page, price_id="price_six_sale")["statusCode"], (302, 303))
        self.assertEqual(self._sent()["line_items[0][price]"], "price_stripe_six_sale")
        self.requests.clear()
        # A sale price for a tier this offer does not sell, and a price from another context, admit nothing.
        self.assertEqual(self._checkout(page, price_id="price_twelve_sale")["statusCode"], 400)
        self.product["prices"].append({**standard, "price_id": "price_up", "unit_amount": 1, "context": "upsell"})
        self.assertEqual(self._checkout(page, price_id="price_up")["statusCode"], 400)
        self.assertEqual(self.requests, [])

    # -- §20.1: a sale price listed by hand ---------------------------------------------------------------
    def _list_sale_by_hand(self):
        self.offer["items"][0]["selectable_prices"].append({"price_id": "price_sale", "quantity": 1, "label": "Sale"})
        self.offer["eligibility"] = {"allowed_price_contexts": ["standard", "sale"]}

    def test_a_sale_price_listed_beside_the_standard_price_it_discounts_needs_the_sale_to_be_on(self):
        """Beside its twin it is a promotion, not a tier: no page shows it as a card outside a sale view,
        so until this it was a price a buyer could ask for by id at any time (author, 2026-12-16)."""
        self._list_sale_by_hand()
        for name, page in {"no sale on the page": _page(), "sale switched off": self._sale_page(enabled=False),
                           "sale over": self._sale_page(enabled=True, ends_at=NOW - 1)}.items():
            with self.subTest(name):
                self.assertEqual(self._checkout(page, price_id="price_sale")["statusCode"], 409)
        self.assertEqual(self._checkout(self._sale_page(enabled=True), price_id="price_sale", page_id="")["statusCode"], 409)
        self.assertEqual(self.requests, [])
        self.assertIn(self._checkout(self._sale_page(enabled=True), price_id="price_sale")["statusCode"], (302, 303))
        self.assertEqual(self._sent()["line_items[0][price]"], "price_stripe_sale")

    def test_a_sale_context_price_that_stands_alone_is_a_tier_of_its_own_and_is_sold_as_before(self):
        """The offer does not sell the standard price it would discount, so it discounts nothing here: it
        is what the tenant charges for that tier every day, with no window and none imposed."""
        standard = self.product["prices"][0]
        self.product["prices"].append({**standard, "price_id": "price_club", "stripe_price_id": "price_stripe_club",
                                       "quantity": 6, "unit_amount": 7000, "context": "sale"})
        self.offer["items"][0]["selectable_prices"].append({"price_id": "price_club", "quantity": 6, "label": "Club"})
        self.offer["eligibility"] = {"allowed_price_contexts": ["standard", "sale"]}
        self.assertIn(self._checkout(_page(), price_id="price_club")["statusCode"], (302, 303))
        self.assertEqual(self._sent()["line_items[0][price]"], "price_stripe_club")
        # ...and the only price of a fixed-price offer is the same case.
        self.requests.clear()
        self.offer["items"] = [{"product_id": "prod_simple_coffee", "price_id": "price_sale", "quantity": 1}]
        self.assertIn(self._checkout(_page(), price_id="price_sale")["statusCode"], (302, 303))
        self.assertEqual(self._sent()["line_items[0][price]"], "price_stripe_sale")

    def test_the_rule_for_what_counts_as_a_promotion(self):
        from stripe_link.domain.pricing import promotional_context
        products = {"prod_simple_coffee": self.product}
        ask = lambda price_id: promotional_context(self.offer, products, product_id="prod_simple_coffee", price_id=price_id)
        self.assertEqual(ask("price_simple_coffee"), "")
        self.assertEqual(ask("price_sale"), "sale")            # its standard twin is one of the offer's tiers
        self.assertEqual(ask("price_missing"), "")
        self.offer["items"] = [{"product_id": "prod_simple_coffee", "price_id": "price_sale", "quantity": 1}]
        self.assertEqual(ask("price_sale"), "")                # nothing beside it to discount
        self.product["prices"].append({**self.product["prices"][0], "price_id": "price_flash2", "context": "flash_sale"})
        self.assertEqual(ask("price_flash2"), "flash_sale")    # a flash price always has a deadline

    # -- §20.2: the lock --------------------------------------------------------------------------------
    def test_a_page_flash_sale_checkout_is_payable_for_thirty_one_minutes(self):
        self.product["prices"].append({**self.product["prices"][0], "price_id": "price_flash",
                                       "stripe_price_id": "price_stripe_flash", "unit_amount": 900,
                                       "context": "flash_sale"}) if not any(
            p["price_id"] == "price_flash" for p in self.product["prices"]) else None
        self._checkout(_page(enabled=True, ends_at=NOW + 5), price_id="price_flash")
        self.assertEqual(self._sent()["expires_at"], str(NOW + 1800 + 60))

    def test_a_flash_price_listed_by_hand_is_locked_too(self):
        self.offer["items"][0]["selectable_prices"].append({"price_id": "price_flash", "quantity": 1, "label": "Flash"})
        self.offer["eligibility"] = {"allowed_price_contexts": ["standard", "flash_sale"]}
        self._checkout(_page(enabled=True, ends_at=NOW + 5), price_id="price_flash")
        self.assertEqual(self._sent()["expires_at"], str(NOW + 1860))

    def test_sale_and_standard_checkouts_keep_stripes_own_expiry(self):
        self._checkout(self._sale_page(enabled=True), price_id="price_sale")
        self.assertNotIn("expires_at", self._sent())
        self._checkout(_page(), price_id="price_simple_coffee")
        self.assertNotIn("expires_at", self._sent())

    def test_one_lock_for_the_page_and_the_room(self):
        from stripe_link.domain import pricing, webinar_sales
        self.assertEqual(webinar_sales.FLASH_LOCK_SECONDS, pricing.FLASH_CHECKOUT_LOCK_SECONDS)
        self.assertEqual(pricing.flash_checkout_expires_at(NOW), NOW + webinar_sales.FLASH_LOCK_SECONDS
                         + webinar_sales.FLASH_LOCK_MARGIN_SECONDS)

    # -- §20.3: the way out for a page that could not update itself -------------------------------------
    def test_the_ended_page_offers_the_same_order_at_the_regular_price(self):
        from urllib.parse import parse_qs as qs
        body = self._checkout(self._sale_page(enabled=True, ends_at=NOW - 1), price_id="price_sale")["body"]
        self.assertIn("Continue at the regular price", body)
        href = body.split('class="action" href="')[1].split('"')[0].replace("&amp;", "&")
        sent = {k: v[0] for k, v in qs(href.lstrip("?")).items()}
        self.assertEqual(sent["price_id"], "price_simple_coffee")
        self.assertEqual((sent["offer"], sent["product_id"], sent["page_id"]), ("offer_simple_coffee", "prod_simple_coffee", "page_1"))
        self.assertEqual(self.requests, [])       # nothing was charged to produce it

    def test_another_products_id_cannot_borrow_this_products_price(self):
        self._checkout(self._sale_page(enabled=True), price_id="price_sale", product_id="prod_other")
        # The id names nothing this offer sells, so nothing is paired: the offer's own price is charged.
        self.assertEqual(self._sent()["line_items[0][price_data][unit_amount]"], "1800")


if __name__ == "__main__":
    unittest.main()
