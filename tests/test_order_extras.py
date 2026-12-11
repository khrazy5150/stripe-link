"""The Extras step between Buy Now and Stripe Checkout (plans/ORDER_BUMP_PLATFORM_FEE.md B1.15).

An offer with add-ons gets a generated page of its own: the landing page stays about the main product, Buy Now
goes through a router that picks the host and lists the add-ons still for sale, and the page forwards the
buyer's order to /checkout with the add-ons they chose. These tests pin the five safeguards approved
2026-12-09: stale pages cannot sell removed add-ons, forwarded parameters are never trusted, the buyer's
choice survives a cancelled checkout, postage and totals follow the checkout rule, and the page is noindex.
"""
import copy
import json
import pathlib
import re
import unittest
import unittest.mock
from urllib.parse import parse_qs, urlparse

from handlers import post_checkout
from handlers.custom_domains_resolve import _funnel_artifact_page_id
from handlers.post_checkout import EXTRAS_FORWARD, handler
from stripe_link.domain import order_bumps
from stripe_link.domain.documents import DocumentValidationError, validate_site
from stripe_link.domain.funnels import is_reserved_slug
from stripe_link.domain.tips import offer_is_tip_jar
from stripe_link.runtime import html as html_runtime
from stripe_link.runtime.artifacts import artifact_paths
from stripe_link.runtime.html import EXTRAS_FORWARD_PARAMS, render_order_extras, render_page
from stripe_link.runtime.publishing import attach_funnel_slugs, publish_page_document
from stripe_link.runtime.upsell_pages import synthesize_extras_page
from tests.fakes import FakeDocumentRepository

ROOT = pathlib.Path(__file__).resolve().parents[1]
API = "https://api.test/dev"
CHECKOUT = f"{API}/checkout"


def load_fixture(name):
    return json.loads((ROOT / "schemas" / "examples" / name).read_text("utf-8"))


def _product(product_id, name, product_type, description, images, price):
    """A valid product document (the coffee example, re-labelled), so publish does not skip it."""
    product = load_fixture("product-simple-coffee.json")
    product.update({"product_id": product_id, "default_price_id": price["price_id"], "name": name,
                    "product_type": product_type, "description": description, "images": images,
                    "status": "active", "stripe_mode": "test", "prices": [dict(product["prices"][0], **price)]})
    if product_type != "physical":
        product["fulfillment"] = {"requires_shipping": False}
    return product


def bowl(**price):
    return _product("prod_bowl", "Puppy Dog Bowl", "physical", "Non-slip stainless bowl.",
                    ["https://img.example.com/bowl/1080.webp"],
                    {"price_id": "pr_bowl", "unit_amount": 1554, "currency": "usd", "context": "order_bump",
                     "compare_at_unit_amount": 1999, "shipping_surcharge": 300, **price})


def treats():
    return _product("prod_treats", "Training Treats", "digital", "A printable guide.", [],
                    {"price_id": "pr_treats", "unit_amount": 999, "currency": "usd", "context": "order_bump"})


def coffee_offer(bumps=(("prod_bowl", "pr_bowl"),)):
    offer = load_fixture("offer-simple-coffee.json")
    offer["funnel"] = {"order_bumps": [{"product_id": p, "price_id": pr} for p, pr in bumps]}
    return offer


def coffee_products(**bowl_price):
    return {"prod_simple_coffee": load_fixture("product-simple-coffee.json"), "prod_bowl": bowl(**bowl_price),
            "prod_treats": treats()}


def coffee_page(**extra):
    page = load_fixture("page-simple-coffee.json")
    page.update(extra)
    return page


def zone(countries, rule_type, **rule):
    return {"destinations": [{"country": c} for c in countries], "rule": {"type": rule_type, **rule}}


# --------------------------------------------------------------------------------------------- domain --

class WhichOffersGetTheStep(unittest.TestCase):
    def test_an_offer_with_add_ons_gets_it(self):
        entries = order_bumps.extras_offered(coffee_offer(), coffee_products())
        self.assertEqual([e["price_id"] for e in entries], ["pr_bowl"])

    def test_an_offer_without_add_ons_does_not(self):
        self.assertEqual(order_bumps.extras_offered(coffee_offer(bumps=()), coffee_products()), [])

    def test_a_listicle_shops_through_the_cart_drawer_instead(self):
        offer = coffee_offer()
        offer["offer_type"] = "listicle"
        self.assertEqual(order_bumps.extras_offered(offer, coffee_products()), [])

    def test_a_tip_jar_is_skipped(self):
        """Approved 2026-12-09: a supporter choosing an amount is not shown products to buy."""
        products = coffee_products()
        products["prod_simple_coffee"]["prices"][0].update({"pricing_model": "customer_chooses"})
        offer = coffee_offer()
        offer["items"][0]["price_id"] = "price_simple_coffee"
        self.assertTrue(offer_is_tip_jar(offer, products))
        self.assertEqual(order_bumps.extras_offered(offer, products), [])

    def test_it_offers_exactly_what_checkout_accepts(self):
        for price in ({"context": "standard"}, {"active": False}, {"pricing_model": "recurring"}):
            with self.subTest(price=price):
                self.assertEqual(order_bumps.extras_offered(coffee_offer(), coffee_products(**price)), [])


class PostageFollowsTheCheckoutRule(unittest.TestCase):
    """Safeguard 4: the shipping shown is what checkout will charge -- both read `add_on_shipping`."""

    def test_flat_and_free_zones_add_the_postage_charge(self):
        rule = order_bumps.postage_rule(coffee_offer(), {"zones": [zone(["US"], "flat", amount=500),
                                                                   zone(["*"], "free")]})
        self.assertEqual(order_bumps.postage_for(rule, "US"), order_bumps.POSTAGE_ADDED)
        self.assertEqual(order_bumps.postage_for(rule, "FR"), order_bumps.POSTAGE_ADDED)
        self.assertEqual(order_bumps.postage_for(rule), order_bumps.POSTAGE_ADDED)

    def test_a_box_zone_prices_the_parcel_instead(self):
        rule = order_bumps.postage_rule(coffee_offer(), {"zones": [zone(["US"], "flat_rate_box")]})
        self.assertEqual(order_bumps.postage_for(rule, "US"), order_bumps.POSTAGE_AT_CHECKOUT)
        self.assertEqual(order_bumps.postage_for(rule), order_bumps.POSTAGE_AT_CHECKOUT)

    def test_a_carrier_zone_prices_it_only_from_a_quote(self):
        """Without a postcode quote Stripe charges no shipping, and checkout keeps the add-on's own charge."""
        rule = order_bumps.postage_rule(coffee_offer(), {"zones": [zone(["US"], "live")]})
        self.assertEqual(order_bumps.postage_for(rule, "US", quoted=True), order_bumps.POSTAGE_AT_CHECKOUT)
        self.assertEqual(order_bumps.postage_for(rule, "US"), order_bumps.POSTAGE_ADDED)
        self.assertEqual(order_bumps.postage_for(rule), order_bumps.POSTAGE_ADDED)

    def test_the_page_rule_agrees_with_checkout_for_a_carrier_zone(self):
        """The 2026-12-09 cart: carrier zone, no quote -- checkout kept the surcharge, so the page must say so."""
        from handlers.checkout import _add_on_shipping
        config = {"zones": [zone(["US"], "live")]}
        offer = coffee_offer()
        products = coffee_products(shipping_surcharge=150)
        bump = {"product_id": "prod_bowl", "price_id": "pr_bowl", "order_bump": True, "quantity": 1,
                "line_amount": 1554, "unit_amount": 1554}
        main = {"product_id": "prod_simple_coffee", "quantity": 1, "line_amount": 2000, "unit_amount": 2000}
        # No quote, and nothing measured: the carrier priced nothing, so nothing accounted for the add-on.
        decisions = _add_on_shipping(offer, config, [main, bump], products, [(1, bump, products["prod_bowl"])],
                                     countries=["US"], priced=False)
        self.assertEqual(decisions[1], {"applies": True, "reason": "shipping_not_priced"})
        self.assertEqual(order_bumps.postage_for(order_bumps.postage_rule(offer, config), "US"),
                         order_bumps.POSTAGE_ADDED)

    def test_mixed_zones_decide_by_destination(self):
        rule = order_bumps.postage_rule(coffee_offer(), {"zones": [zone(["US"], "flat_rate_box"), zone(["*"], "flat", amount=900)]})
        self.assertEqual(order_bumps.postage_for(rule, "US"), order_bumps.POSTAGE_AT_CHECKOUT)
        self.assertEqual(order_bumps.postage_for(rule, "GB"), order_bumps.POSTAGE_ADDED)
        self.assertEqual(order_bumps.postage_for(rule), order_bumps.POSTAGE_ADDED)

    def test_the_first_zone_listing_a_country_wins(self):
        rule = order_bumps.postage_rule(coffee_offer(), {"zones": [zone(["US"], "flat", amount=1), zone(["US"], "live")]})
        self.assertEqual(order_bumps.postage_for(rule, "US"), order_bumps.POSTAGE_ADDED)

    def test_per_item_offer_shipping_rises_with_the_add_on(self):
        offer = coffee_offer()
        offer["shipping"] = {"options": [{"label": "Standard", "kind": "per_item", "amount": 200}]}
        rule = order_bumps.postage_rule(offer, {"zones": [zone(["US"], "flat", amount=500)]})
        self.assertEqual(order_bumps.postage_for(rule, "US"), order_bumps.POSTAGE_AT_CHECKOUT)

    def test_flat_offer_shipping_keeps_the_postage_charge(self):
        offer = coffee_offer()
        offer["shipping"] = {"options": [{"label": "Standard", "amount": 500}]}
        rule = order_bumps.postage_rule(offer, {"zones": [zone(["US"], "live")]})
        self.assertEqual(order_bumps.postage_for(rule, "US"), order_bumps.POSTAGE_ADDED)

    def test_no_shipping_at_all_adds_it(self):
        self.assertEqual(order_bumps.postage_for(order_bumps.postage_rule(coffee_offer(), None)),
                         order_bumps.POSTAGE_ADDED)


# ------------------------------------------------------------------------------------------ the page --

class TheGeneratedPage(unittest.TestCase):
    def setUp(self):
        products = coffee_products()
        offer = coffee_offer(bumps=(("prod_bowl", "pr_bowl"), ("prod_treats", "pr_treats")))
        self.page, self.offer = synthesize_extras_page(
            source_page=coffee_page(), source_offer=offer, products_by_id=products,
            shipping_config={"zones": [zone(["US"], "flat", amount=500)]})
        self.section = self.page["sections"][0]
        self.html = render_page(self.page, self.offer, {}, checkout_url=CHECKOUT, api_base_url=API,
                                robots="noindex,nofollow", page_type="funnel_step")

    def test_it_is_generated_from_the_existing_configuration(self):
        self.assertEqual(self.page["page_id"], "page_simple_coffee__extras")
        self.assertEqual([c["price_id"] for c in self.section["cards"]], ["pr_bowl", "pr_treats"])

    def test_no_page_for_an_offer_without_add_ons(self):
        self.assertIsNone(synthesize_extras_page(source_page=coffee_page(), source_offer=coffee_offer(bumps=()),
                                                 products_by_id=coffee_products(), shipping_config=None))

    def test_it_inherits_the_landing_theme(self):
        self.assertEqual(self.page["theme"].get("template"), coffee_page().get("theme", {}).get("template") or "universal_bundle")

    def test_it_is_noindex(self):
        """Safeguard 5."""
        head = self.html.split("</head>", 1)[0]
        self.assertRegex(head, r'<meta name="robots" content="noindex')

    def test_each_card_is_a_whole_clickable_control_never_pre_ticked(self):
        for box in re.findall(r"<input class=\"sl-extra-input\"[^>]*>", self.html):
            self.assertIn('type="checkbox"', box)
            self.assertNotIn("checked", box)
            self.assertIn('autocomplete="off"', box)
        self.assertEqual(self.html.count('<label class="sl-pp-card sl-extra-card"'), 2)

    def test_it_shows_image_description_promotional_price_and_postage(self):
        self.assertIn("img.example.com/bowl", self.html)
        self.assertIn("Non-slip stainless bowl.", self.html)
        self.assertIn('<s class="sl-regular-price">$19.99</s> $15.54', self.html)
        self.assertIn("+ $3.00 shipping", self.html)
        self.assertNotIn("postage<", self.html.lower())

    def test_the_summary_has_room_for_the_breakdown_and_the_commitment(self):
        self.assertIn("data-extras-lines", self.html)
        self.assertIn("data-extras-recurring hidden", self.html)
        self.assertIn('data-title="Puppy Dog Bowl"', self.html)

    def test_a_digital_add_on_has_no_postage_line(self):
        treats_card = self.html[self.html.index('data-price-id="pr_treats"'):]
        treats_card = treats_card[:treats_card.index("</label>")]
        self.assertNotIn("data-postage-added", treats_card)
        self.assertNotIn("Shipping calculated", treats_card)

    def test_the_buyers_selected_product_is_known_by_its_price_id(self):
        self.assertEqual(self.section["options"]["price_simple_coffee"]["amount"], 1800)
        self.assertIn("Simple Coffee", self.section["options"]["price_simple_coffee"]["title"])

    def test_the_wording_never_names_the_mechanism(self):
        visible = re.sub(r"<(script|style)\b.*?</\1>", " ", self.html, flags=re.S)
        visible = re.sub(r"<[^>]+>", " ", visible).lower()
        for word in ("order bump", "bump", "upsell", "downsell", "funnel"):
            self.assertNotIn(word, visible)
        for text in ("Complete Your Order", "Exclusive add-on offers", "Continue to Checkout",
                     "No thanks, continue with my original order", "Tap any offer to select or deselect it.",
                     "Product selected", "Extras", "Payment"):
            self.assertIn(text, self.html)

    def test_the_checkout_url_is_baked_never_read_from_the_request(self):
        """Safeguard 2: the destination is ours."""
        self.assertIn(f'data-checkout-base-url="{CHECKOUT}"', self.html)
        js = html_runtime.render_order_extras_script()
        self.assertIn("root.dataset.checkoutBaseUrl", js)
        self.assertNotIn("q.get('checkout", js)
        self.assertNotIn("q.get('next", js)


class TheScript(unittest.TestCase):
    def setUp(self):
        self.js = html_runtime.render_order_extras_script()

    def test_it_hides_any_card_the_router_did_not_list(self):
        """Safeguard 1: a page published before an add-on was archived cannot offer it."""
        self.assertIn("avail.indexOf(card.dataset.priceId) < 0", self.js)
        self.assertIn("card.hidden = true", self.js)
        self.assertIn("disabled = true", self.js)

    def test_nothing_left_goes_straight_to_checkout(self):
        self.assertIn("if (ready && !live.length) { window.location.replace(href([])); return; }", self.js)

    def test_it_forwards_by_name_the_same_list_as_the_router(self):
        self.assertEqual(tuple(EXTRAS_FORWARD), tuple(EXTRAS_FORWARD_PARAMS))
        self.assertIn(json.dumps(list(EXTRAS_FORWARD_PARAMS)), self.js)
        self.assertNotIn("avail", EXTRAS_FORWARD_PARAMS)
        self.assertNotIn("bumps", EXTRAS_FORWARD_PARAMS)
        for tip in ("tip_amount", "tip_source", "tip_recurring", "cart_id"):
            self.assertNotIn(tip, EXTRAS_FORWARD_PARAMS)

    def test_continue_sends_our_price_ids_and_no_thanks_sends_none(self):
        self.assertIn("params.set('bumps', ids.join(','))", self.js)
        self.assertIn("decline.href = href([]);", self.js)
        self.assertIn("live.forEach(function(card){ card.querySelector('input').checked = false; });", self.js)

    def test_it_never_ticks_anything_itself(self):
        self.assertNotIn(".checked = true", self.js)

    def test_the_total_adds_postage_only_when_checkout_will(self):
        self.assertIn("if (modeOf(card) === 'added') total += (parseInt(card.dataset.postage, 10) || 0) * qtyOf(card);", self.js)
        # A subscription keeps the add-on's own shipping charge regardless of zone, as checkout does.
        self.assertIn("if (recurring) return 'added';", self.js)
        self.assertIn("var table = (kind && rule[kind]) || rule;", self.js)

    def test_a_carrier_zone_adds_postage_unless_a_quote_was_forwarded(self):
        self.assertIn("if (mode === 'unless_quoted') mode = q.get('shipping_quote') ? 'at_checkout' : 'added';",
                      self.js)

    def test_a_subscription_total_is_the_first_payment(self):
        self.assertIn("textContent = recurring ? 'First payment subtotal' : 'Current subtotal';", self.js)

    def test_it_re_reads_the_boxes_on_pageshow(self):
        self.assertIn("window.addEventListener('pageshow', paint);", self.js)

    def test_the_items_are_listed_at_their_own_prices(self):
        self.assertIn("rows.push([(card.dataset.title || '') + (n > 1 ? ' \\u00d7 ' + n : ''), (parseInt(card.dataset.amount, 10) || 0) * n]);", self.js)
        self.assertNotIn("rows.push([recurring ?", self.js, "shipping is not listed among the goods")

    def test_merchandise_additional_shipping_and_the_subtotal_are_three_rows(self):
        """plans/SHIPPING_MANAGEMENT.md §6: the goods, the shipping the extras add, and the two together."""
        generated = TheGeneratedPage(); generated.setUp()
        html = generated.html
        for text in ("<span>Merchandise subtotal</span><span data-extras-merch></span>",
                     "<span data-extras-ship-label>Additional shipping</span><span data-extras-ship></span>",
                     "<span data-extras-total-label>Current subtotal</span><span data-extras-total></span>"):
            self.assertIn(text, html)
        self.assertLess(html.index("data-extras-merch-row"), html.index("data-extras-ship-row"))
        self.assertLess(html.index("data-extras-ship-row"), html.index("data-extras-total-label"))
        self.assertIn("var merch = total - postage;", self.js)
        self.assertIn("shipRow.hidden = !(option && postage);", self.js)
        self.assertIn(".sl-extras-summary div[hidden]{display:none}", html)

    def test_it_says_final_shipping_and_tax_come_at_checkout(self):
        self.assertIn("ships && !recurring ? 'Final shipping and applicable taxes are calculated at checkout.' "
                      ": 'Applicable taxes are calculated at checkout.'", self.js)

    def test_a_subscription_calls_it_one_time_shipping(self):
        self.assertIn("textContent = recurring ? 'One-time shipping' : 'Additional shipping';", self.js)

    def test_no_buyer_reads_postage(self):
        """Attribute and variable names keep the old word; nothing a buyer reads does."""
        import re

        generated = TheGeneratedPage(); generated.setUp()
        section = generated.html[generated.html.index('<section class="sl-extras"'):]
        section = section[:section.index("</section>")]
        text = re.sub(r"<[^>]+>", " ", section)
        self.assertNotIn("ostage", text)
        for old in ("'Postage'", "'One-time postage'", " postage'"):
            self.assertNotIn(old, self.js)

    def test_a_subscription_says_what_repeats_under_the_total(self):
        self.assertIn("'Then ' + money(option.amount * quantity) + (option.every || '') + ', before applicable tax.'",
                      self.js)
        self.assertIn("then.hidden = !(option && recurring);", self.js)

    def test_a_subscriptions_first_payment_is_before_tax_only(self):
        """Its checkout charges no shipping option, so the one-time line is all the shipping there is and
        only tax is still to come."""
        self.assertIn(": 'Applicable taxes are calculated at checkout.'", self.js)


# -------------------------------------------------------------------------------------- the landing --

class TheLandingPage(unittest.TestCase):
    def render(self, offer, products=None):
        return render_page(coffee_page(), offer, products or coffee_products(), api_base_url=API,
                           checkout_url=CHECKOUT)

    def test_buy_now_routes_through_the_extras_step(self):
        html = self.render(coffee_offer())
        self.assertIn(f'data-checkout-extras-url="{API}/pages/page_simple_coffee/extras"', html)
        self.assertIn("if (cta.dataset.checkoutExtrasUrl && !card?.dataset.tipSource && !isFunnelStep) {", html)

    def test_an_offer_without_add_ons_goes_straight_to_checkout(self):
        self.assertNotIn("data-checkout-extras-url", self.render(coffee_offer(bumps=())))

    def test_the_landing_page_shows_no_add_ons(self):
        html = self.render(coffee_offer())
        self.assertNotIn("Puppy Dog Bowl", html)

    def test_cancel_returns_to_the_chosen_price_option(self):
        """Safeguard 3."""
        html = self.render(coffee_offer())
        self.assertIn("`${current}?jb_price=${encodeURIComponent(priceId)}`", html)
        self.assertIn("get('jb_price')", html)
        self.assertIn("selectCard(cards.find((card) => card.dataset.priceId === restoreId", html)


# -------------------------------------------------------------------------------------- the router --

class TheRouter(unittest.TestCase):
    def setUp(self):
        self.pages = FakeDocumentRepository("page_id")
        self.pages.put({"tenant_id": "tenant_demo", "page_id": "page_entry", "offer_id": "offer_coffee",
                        "status": "published"})
        self.offers = FakeDocumentRepository("offer_id")
        offer = coffee_offer(bumps=(("prod_bowl", "pr_bowl"), ("prod_treats", "pr_treats")))
        offer.update({"tenant_id": "tenant_demo", "offer_id": "offer_coffee"})
        self.offers.put(offer)
        self.products = FakeDocumentRepository("product_id")
        for product in coffee_products().values():
            self.products.put(dict(product, tenant_id="tenant_demo"))
        self.sites = None

    def call(self, **params):
        query = {"clientID": "tenant_demo", "mode": "test", "offer": "offer_coffee", "page_id": "page_entry",
                 "price_id": "price_simple_coffee", "quantity": "1", "success_url": "https://s.example/ok",
                 "cancel_url": "https://s.example/p", **params}
        return handler({"httpMethod": "GET", "resource": "/pages/{page_id}/extras",
                        "pathParameters": {"page_id": "page_entry"}, "queryStringParameters": query},
                       None, repository=self.pages, pages_domain="pages.example.com", sites_repo=self.sites,
                       offers_repo=self.offers, products_repo=self.products)

    def location(self, response):
        self.assertEqual(response["statusCode"], 303)
        return urlparse(response["headers"]["Location"])

    def test_it_sends_the_buyer_to_the_extras_step_with_what_is_still_for_sale(self):
        where = self.location(self.call())
        self.assertEqual(where.path, "/" + artifact_paths("tenant_demo", "page_entry__extras", mode="test")["published"])
        query = parse_qs(where.query)
        self.assertEqual(query["avail"], ["pr_bowl,pr_treats"])
        self.assertEqual(query["funnel_page"], ["page_entry"])
        self.assertEqual(query["price_id"], ["price_simple_coffee"])

    def test_an_add_on_archived_since_publish_is_not_listed(self):
        """Safeguard 1."""
        treats_doc = self.products.get("tenant_demo", "prod_treats")
        treats_doc["status"] = "archived"
        self.products.put(treats_doc)
        self.assertEqual(parse_qs(self.location(self.call()).query)["avail"], ["pr_bowl"])

    def test_with_nothing_left_it_goes_straight_to_checkout(self):
        offer = self.offers.get("tenant_demo", "offer_coffee")
        offer["funnel"] = {"order_bumps": []}
        self.offers.put(offer)
        with unittest.mock.patch.dict("os.environ", {"PUBLIC_CHECKOUT_BASE_URL": "https://api.example/checkout"}):
            where = self.location(self.call())
        self.assertEqual(f"{where.scheme}://{where.netloc}{where.path}", "https://api.example/checkout")
        query = parse_qs(where.query)
        self.assertEqual(query["price_id"], ["price_simple_coffee"])
        self.assertNotIn("avail", query)

    def test_only_named_parameters_are_forwarded(self):
        """Safeguard 2: a stray parameter does not ride along; /checkout re-validates the rest."""
        query = parse_qs(self.location(self.call(evil="1", bumps="pr_bowl", tip_amount="5", next="https://x")).query)
        for key in ("evil", "bumps", "tip_amount", "next"):
            self.assertNotIn(key, query)
        for key in ("clientID", "offer", "page_id", "mode", "price_id", "quantity", "success_url", "cancel_url"):
            self.assertIn(key, query)

    def test_a_forged_origin_cannot_move_the_buyer_off_site(self):
        site = {"tenant_id": "tenant_demo", "site_id": "site_1",
                "hosting": {"custom_domain": "shop.example.com", "domain_status": "verified"},
                "pages": {"/": {"page_id": "page_entry"},
                          "/extras": {"page_id": "page_entry", "funnel_role": "extras"}}}
        with unittest.mock.patch.object(post_checkout, "find_site_for_page", return_value=site), \
                unittest.mock.patch.object(post_checkout, "site_domain_verified", return_value=True):
            where = self.location(self.call(origin="https://evil.example"))
            self.assertEqual((where.netloc, where.path), ("shop.example.com", "/extras"))
            where = self.location(self.call(origin="https://shop.example.com"))
            self.assertEqual((where.netloc, where.path), ("shop.example.com", "/extras"))

    def test_an_unknown_page_is_a_404(self):
        response = handler({"httpMethod": "GET", "resource": "/pages/{page_id}/extras",
                            "pathParameters": {"page_id": "page_missing"},
                            "queryStringParameters": {"clientID": "tenant_demo"}},
                           None, repository=self.pages, pages_domain="p", offers_repo=self.offers,
                           products_repo=self.products)
        self.assertEqual(response["statusCode"], 404)

    def test_the_post_purchase_route_is_unchanged(self):
        response = handler({"httpMethod": "GET", "resource": "/pages/{page_id}/post-checkout/next",
                            "pathParameters": {"page_id": "page_entry"},
                            "queryStringParameters": {"tenant_id": "tenant_demo", "outcome": "accept"}},
                           None, repository=self.pages, pages_domain="pages.example.com",
                           offers_repo=self.offers, products_repo=self.products)
        self.assertNotIn("__extras", response["headers"].get("Location", ""))


# ----------------------------------------------------------------------------------- site routing --

class SiteRouting(unittest.TestCase):
    def test_the_extras_slug_is_attached_with_its_own_role(self):
        site = {"tenant_id": "tenant_demo", "pages": {"/": {"page_id": "page_entry", "page_type": "landing"}}}
        updated, changed = attach_funnel_slugs(site, {"page_id": "page_entry"}, coffee_offer(), coffee_products())
        self.assertTrue(changed)
        self.assertEqual(updated["pages"]["/extras"]["funnel_role"], "extras")
        self.assertEqual(_funnel_artifact_page_id("page_entry", updated["pages"]["/extras"], ""), "page_entry__extras")

    def test_it_is_retired_when_the_add_ons_go(self):
        site = {"tenant_id": "tenant_demo", "pages": {
            "/": {"page_id": "page_entry", "page_type": "landing"},
            "/extras": {"page_id": "page_entry", "page_type": "funnel_step", "funnel_role": "extras"}}}
        updated, changed = attach_funnel_slugs(site, {"page_id": "page_entry"}, coffee_offer(bumps=()), coffee_products())
        self.assertTrue(changed)
        self.assertNotIn("/extras", updated["pages"])

    def test_a_tenants_own_page_at_extras_is_never_overwritten(self):
        own = {"page_id": "page_about_extras", "page_type": "landing"}
        site = {"tenant_id": "tenant_demo", "pages": {"/": {"page_id": "page_entry", "page_type": "landing"},
                                                      "/extras": own}}
        updated, _ = attach_funnel_slugs(site, {"page_id": "page_entry"}, coffee_offer(), coffee_products())
        self.assertEqual(updated["pages"]["/extras"], own)

    def test_extras_is_reserved_and_a_valid_role(self):
        self.assertTrue(is_reserved_slug("/extras"))
        site = load_fixture("site-basic.json") if (ROOT / "schemas/examples/site-basic.json").exists() else None
        if site:
            site = copy.deepcopy(site)
            site.setdefault("pages", {})["/extras"] = {"page_id": "page_x", "page_type": "funnel_step",
                                                      "funnel_role": "extras", "strategy": "sequence"}
            validate_site(site)


# ------------------------------------------------------------------------------------------ publish --

class FakeS3:
    def __init__(self):
        self.puts, self.deletes = [], []

    def put_object(self, **kwargs):
        self.puts.append(kwargs)
        return {}

    def delete_object(self, **kwargs):
        self.deletes.append(kwargs)
        return {}


class FakeRepository:
    def __init__(self, key, docs):
        self.docs = {d[key]: d for d in docs}

    def get(self, tenant_id, doc_id):
        return copy.deepcopy(self.docs.get(doc_id))


class Publishing(unittest.TestCase):
    def publish(self, offer):
        page = coffee_page(status="published")
        offer = dict(offer, tenant_id=page["tenant_id"])
        products = [dict(p, tenant_id=page["tenant_id"]) for p in coffee_products().values()]
        s3 = FakeS3()
        publish_page_document(
            page, offers_repository=FakeRepository("offer_id", [offer]),
            products_repository=FakeRepository("product_id", products),
            s3_client=s3, pages_bucket="pages", preview_bucket="preview", environment="dev",
            pages_domain="p", preview_domain="pv", api_base_url=API, checkout_url=CHECKOUT,
        )
        return page, s3

    def test_it_writes_the_extras_artifact_noindex(self):
        page, s3 = self.publish(coffee_offer())
        key = artifact_paths(page["tenant_id"], f"{page['page_id']}__extras", mode="test")["published"]
        body = next(p["Body"] for p in s3.puts if p["Bucket"] == "pages" and p["Key"] == key).decode()
        self.assertIn('data-section-type="order_extras"', body)
        self.assertIn("noindex", body.split("</head>", 1)[0])

    def test_an_offer_without_add_ons_deletes_a_stale_one(self):
        page, s3 = self.publish(coffee_offer(bumps=()))
        key = artifact_paths(page["tenant_id"], f"{page['page_id']}__extras", mode="test")["published"]
        self.assertNotIn(key, [p["Key"] for p in s3.puts])
        self.assertIn(("pages", key), [(d["Bucket"], d["Key"]) for d in s3.deletes])


if __name__ == "__main__":
    unittest.main()
