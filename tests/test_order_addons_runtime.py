"""The add-on panel on our page (plans/ORDER_BUMP_PLATFORM_FEE.md B1.1, B1.2, B1.9).

Since B1.15 the panel lives in the cart drawer only; a single offer's add-ons are on the Extras step
(tests/test_order_extras.py).

The server stage made checkout accept `bumps=<our price ids>`. These tests pin the page that sends them: a
promotional panel built only from what the merchant already configured, never pre-ticked, never naming the
mechanism to the buyer, and a script that carries exactly what is ticked to checkout, to the shipping quote
and to the cart -- re-read on `pageshow` so a restored page cannot send a stale selection.
"""
import json
import pathlib
import re
import unittest

from stripe_link.runtime.html import (
    CHECKOUT_RUNTIME_VERSION,
    render_minicart,
    render_offer_price_selector,
    render_order_addons,
    render_order_addons_script,
    render_page,
    render_shipping_selector,
    render_shipping_selector_script,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
API = "https://api.test/dev"


def load_fixture(name):
    return json.loads((ROOT / "schemas" / "examples" / name).read_text("utf-8"))


def bowl(**price):
    return {
        "schema_version": "2026-05-29", "document_type": "product", "tenant_id": "tenant_demo",
        "product_id": "prod_bowl", "name": "Puppy Dog Bowl", "product_type": "physical", "status": "active",
        "stripe_mode": "test", "images": ["https://img.example.com/bowl/1080.webp"],
        "description": "Non-slip stainless bowl, sized for puppies up to 20 lb. " * 6,
        "prices": [{"price_id": "pr_bowl", "unit_amount": 1554, "currency": "usd", "context": "order_bump",
                    "compare_at_unit_amount": 1999, **price}],
    }


def coffee_offer(bumps=(("prod_bowl", "pr_bowl"),)):
    offer = load_fixture("offer-simple-coffee.json")
    offer["funnel"] = {"order_bumps": [{"product_id": p, "price_id": pr} for p, pr in bumps]}
    return offer


def coffee_products(**bowl_price):
    return {"prod_simple_coffee": load_fixture("product-simple-coffee.json"), "prod_bowl": bowl(**bowl_price)}


class ThePanel(unittest.TestCase):
    def setUp(self):
        self.html = render_order_addons(coffee_offer(), coffee_products())

    def test_it_says_yes_add_the_product(self):
        self.assertIn("Yes, add Puppy Dog Bowl", self.html)

    def test_it_shows_the_price_and_the_struck_regular_price(self):
        self.assertIn("$15.54", self.html)
        self.assertIn("<s class=\"sl-regular-price\">$19.99</s>", self.html)

    def test_no_postage_note_without_a_postage_charge(self):
        self.assertNotIn("shipping)", self.html)

    def test_its_postage_is_said_beside_the_price_never_added_into_it(self):
        html = render_order_addons(coffee_offer(), coffee_products(shipping_surcharge=150))
        self.assertIn("<span class=\"sl-addon-amount\">$15.54</span>", html)
        self.assertIn(">(plus $1.50 shipping)</span>", html)
        self.assertNotIn("data-addon-postage hidden", html)

    def test_the_note_is_hidden_where_a_carrier_rate_prices_the_parcel(self):
        from stripe_link.runtime import html as html_runtime
        html_runtime._RENDER_ADDONS["postage_rule"] = {
            "default": "at_checkout", "countries": {"US": "at_checkout"}, "elsewhere": "at_checkout",
            "unpacked": {"default": "added", "countries": {"US": "added"}, "elsewhere": "added"}}
        measured = coffee_products(shipping_surcharge=150)
        measured["prod_bowl"].setdefault("fulfillment", {}).update(
            {"weight_lb": 1, "item_dimensions": {"length_in": 6, "width_in": 6, "height_in": 3, "weight_lb": 1}})
        try:
            html = render_order_addons(coffee_offer(), measured)
            unmeasured = render_order_addons(coffee_offer(), coffee_products(shipping_surcharge=150))
        finally:
            html_runtime._RENDER_ADDONS.clear()
        self.assertIn("data-addon-postage hidden>(plus $1.50 shipping)", html)
        # ...but only an add-on the packer can put IN that parcel. One with no size was never priced by
        # the carrier, so its own charge stands and the page says so (plans/SHIPPING_MANAGEMENT.md §4.4).
        self.assertIn("data-addon-ship=\"unpacked\"", unmeasured)
        self.assertNotIn("data-addon-postage hidden", unmeasured)

    def test_a_carrier_zone_shows_the_note_until_a_quote_covers_it(self):
        """No postcode quote means no shipping charge, so checkout adds the add-on's postage: say so."""
        from stripe_link.runtime import html as html_runtime
        html_runtime._RENDER_ADDONS["postage_rule"] = {"default": "added", "countries": {"US": "unless_quoted"},
                                                       "elsewhere": "added"}
        try:
            html = render_order_addons(coffee_offer(), coffee_products(shipping_surcharge=150))
        finally:
            html_runtime._RENDER_ADDONS.clear()
        self.assertIn("data-addon-postage>(plus $1.50 shipping)", html)
        render_order_addons(coffee_offer(), coffee_products(shipping_surcharge=150))
        self.assertIn("mode = window.__jbShipQuote ? 'at_checkout' : 'added'", render_order_addons_script())

    def test_no_strike_without_a_compare_at_price(self):
        html = render_order_addons(coffee_offer(), coffee_products(compare_at_unit_amount=None))
        self.assertNotIn("<s ", html)

    def test_it_uses_the_product_image_and_trimmed_description(self):
        self.assertIn("img.example.com/bowl", self.html)
        copy = re.search(r'sl-addon-description">([^<]*)<', self.html).group(1)
        self.assertLessEqual(len(copy), 141)
        self.assertTrue(copy.endswith("…"))

    def test_it_is_never_pre_ticked(self):
        box = re.search(r"<input class=\"sl-addon-input\"[^>]*>", self.html).group(0)
        self.assertNotIn("checked", box)
        self.assertIn('type="checkbox"', box)
        self.assertIn('autocomplete="off"', box)

    def test_the_buyer_never_reads_the_mechanism(self):
        visible = re.sub(r"<[^>]+>", " ", self.html).lower()
        for word in ("order bump", "bump", "upsell", "downsell", "funnel"):
            self.assertNotIn(word, visible)

    def test_it_carries_our_price_id_never_stripes(self):
        self.assertIn('value="pr_bowl"', self.html)
        self.assertNotIn("price_stripe", self.html)

    def test_nothing_checkout_would_refuse_is_offered(self):
        for price in ({"context": "standard"}, {"active": False}, {"pricing_model": "recurring"}):
            with self.subTest(price=price):
                self.assertEqual(render_order_addons(coffee_offer(), coffee_products(**price)), "")

    def test_an_offer_without_add_ons_renders_nothing(self):
        self.assertEqual(render_order_addons(coffee_offer(bumps=()), coffee_products()), "")

    def test_an_add_on_for_the_landing_product_is_kept(self):
        """Intentional repeat-product offers are the merchant's call (B1.8)."""
        products = coffee_products()
        products["prod_simple_coffee"]["prices"].append(
            {"price_id": "pr_coffee_bump", "unit_amount": 900, "currency": "usd", "context": "order_bump"})
        html = render_order_addons(coffee_offer(bumps=(("prod_simple_coffee", "pr_coffee_bump"),)), products)
        self.assertIn('value="pr_coffee_bump"', html)


class WhereItAppears(unittest.TestCase):
    def test_never_on_a_single_offers_landing_page(self):
        """The landing page stays about the main product; its add-ons get their own step (B1.15)."""
        html = render_offer_price_selector(coffee_offer(), coffee_products())
        self.assertNotIn("sl-addons", html)

    def test_above_the_checkout_button_in_the_cart_drawer(self):
        html = render_minicart(coffee_offer(), coffee_products())
        self.assertLess(html.index("sl-addons"), html.index("data-minicart-checkout"))

    def test_a_cart_page_shows_it_once_in_the_drawer(self):
        offer = coffee_offer()
        offer["offer_type"] = "listicle"
        self.assertNotIn("sl-addons", render_offer_price_selector(offer, coffee_products()))

    def test_a_physical_add_on_on_a_digital_item_gets_the_shipping_element(self):
        products = coffee_products()
        products["prod_simple_coffee"]["product_type"] = "digital"
        products["prod_simple_coffee"]["fulfillment"] = {"requires_shipping": False}
        self.assertNotEqual(render_shipping_selector({"id": "s"}, coffee_offer(), products, API), "")
        self.assertEqual(render_shipping_selector({"id": "s"}, coffee_offer(bumps=()), products, API), "")


class TheWholePage(unittest.TestCase):
    def setUp(self):
        page = load_fixture("page-simple-coffee.json")
        self.html = render_page(page, coffee_offer(), coffee_products(), api_base_url=API,
                                checkout_url=f"{API}/checkout")

    def test_it_carries_the_runtime_marker(self):
        self.assertIn(f'data-jb-checkout-runtime="{CHECKOUT_RUNTIME_VERSION}"', self.html)
        self.assertEqual(CHECKOUT_RUNTIME_VERSION, "2")

    def test_it_carries_no_panel_and_sends_buy_now_to_the_extras_step(self):
        self.assertNotIn("Yes, add Puppy Dog Bowl", self.html)
        self.assertNotIn("window.__jbAddonIds =", self.html)
        self.assertIn(f'data-checkout-extras-url="{API}/pages/page_simple_coffee/extras"', self.html)

    def test_the_cta_sends_the_ticked_add_ons(self):
        self.assertIn("params.set('bumps', addonIds.join(','))", self.html)
        self.assertIn("params.set('bumps_ui', '2')", self.html)

    def test_the_cta_total_includes_the_add_ons(self):
        self.assertIn("window.__jbAddonTotal()", self.html)
        self.assertIn("sl:addons-changed", self.html)

    def test_a_page_without_add_ons_carries_no_add_on_script(self):
        page = load_fixture("page-simple-coffee.json")
        html = render_page(page, coffee_offer(bumps=()), coffee_products(), api_base_url=API,
                           checkout_url=f"{API}/checkout")
        self.assertNotIn("window.__jbAddonIds =", html)
        self.assertIn('data-jb-checkout-runtime="2"', html)


class TheScript(unittest.TestCase):
    def setUp(self):
        render_order_addons(coffee_offer(), coffee_products())
        self.js = render_order_addons_script()

    def test_it_re_reads_the_boxes_on_pageshow(self):
        self.assertIn("addEventListener('pageshow', changed)", self.js)

    def test_it_publishes_ids_totals_and_a_change_event(self):
        for name in ("__jbAddonIds", "__jbAddonTotal", "__jbAddonPhysical", "sl:addons-changed"):
            self.assertIn(name, self.js)

    def test_it_never_ticks_anything_itself(self):
        self.assertNotIn(".checked = true", self.js)

    def test_the_shipping_quote_carries_them_and_requotes_physical_ones(self):
        render_shipping_selector({"id": "s"}, coffee_offer(), coffee_products(), API)
        js = render_shipping_selector_script()
        self.assertIn("'&bumps=' + encodeURIComponent(window.__jbAddonIds().join(','))", js)
        self.assertIn("window.__jbShipPending = true; run();", js)
        self.assertIn("window.__jbShipPending = false;", js)


if __name__ == "__main__":
    unittest.main()
