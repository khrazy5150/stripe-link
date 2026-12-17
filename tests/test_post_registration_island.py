"""The island that carries the post-registration offer (plans/POST_REGISTRATION_OFFER.md P2–P3).

Three things have to hold, and each has a way of failing quietly:

* It must render HIDDEN. A sales pitch painted on load competes with the registration and suppresses the
  thing the page exists for.
* The claim must be an ordinary Checkout href, never the one-click charge. There is no card at this point
  in the funnel, so a one-click button would quote a price and then fail.
* It must disappear entirely when nothing is for sale, so a webinar page with no add-on composes exactly
  as it did before this element existed.
"""
import unittest

from stripe_link.domain.composition import ELEMENTS, element_channel
from stripe_link.domain.documents import DocumentValidationError, validate_offer_document
from stripe_link.runtime.html import SECTION_REGISTRY, render_post_registration_offer

PAGE = {"page_id": "page_webinar", "tenant_id": "ten_1", "stripe_mode": "test"}
OFFER = {
    "offer_id": "off_webinar",
    "tenant_id": "ten_1",
    "stripe_mode": "test",
    "product_intent": "lead_gen",
    "lead_capture_action": "register_event",
    "purchase_opportunities": [
        {"stage": "post_registration", "product_id": "prod_kit", "price_id": "price_kit_reg",
         "quantity": 1, "placement": {"surface": "upsell"}},
    ],
}
PRODUCTS = {"prod_kit": {
    "product_id": "prod_kit", "name": "Prep Kit", "description": "Walk in already prepared.",
    "prices": [
        {"price_id": "price_kit_reg", "context": "post_registration", "unit_amount": 2700,
         "compare_at_unit_amount": 14700, "currency": "usd"},
    ],
}}
CHECKOUT = "https://pay.example.com/checkout"


def render(offer=OFFER, products=PRODUCTS, section=None):
    return render_post_registration_offer(section or {}, PAGE, offer, products, CHECKOUT)


class TheIslandTests(unittest.TestCase):
    def test_it_renders_hidden(self):
        markup = render()
        self.assertIn("data-pr-offer hidden", markup)

    def test_it_names_the_product_and_its_registration_price(self):
        markup = render()
        self.assertIn("Prep Kit", markup)
        self.assertIn("$27.00", markup)

    def test_the_anchor_is_the_products_own_compare_at(self):
        # Struck through only because the product stores it. A number invented for the page is the part of
        # this pattern that draws a card-network complaint.
        self.assertIn("<s>$147.00</s>", render())

    def test_no_anchor_when_there_is_nothing_to_compare(self):
        products = {"prod_kit": {**PRODUCTS["prod_kit"], "prices": [
            {"price_id": "price_kit_reg", "context": "post_registration", "unit_amount": 2700,
             "currency": "usd"},
        ]}}
        self.assertNotIn("<s>", render(products=products))

    def test_nothing_renders_when_nothing_is_for_sale(self):
        products = {"prod_kit": {**PRODUCTS["prod_kit"], "prices": [
            {"price_id": "price_std", "context": "standard", "unit_amount": 14700, "currency": "usd"},
        ]}}
        self.assertEqual(render(products=products), "")

    def test_tenant_copy_overrides_the_defaults(self):
        # The heading goes through render_headline_markup like every other h2, which title-cases it.
        markup = render(section={"headline": "Before you go", "decline_label": "Skip"})
        self.assertIn("Before You Go", markup)
        self.assertIn("Skip", markup)


class TheClaimAsksTheServerTests(unittest.TestCase):
    """It used to be a link to Checkout naming a product and a price. Checkout charged neither: it
    resolved the offer's landing item, the free registration (plans/WEBINAR_SALES.md §14.1)."""

    def test_it_is_a_button_that_posts_to_the_registrant_checkout(self):
        markup = render()
        self.assertIn('<button class="sl-cta sl-pr-claim" type="button" data-pr-claim', markup)
        self.assertIn('data-checkout-url="https://pay.example.com/checkout/registrant"', markup)
        self.assertIn('data-offer-id="off_webinar"', markup)

    def test_the_page_names_no_price_id_and_no_mode_for_the_server_to_believe(self):
        # The price is the server's, read off the product; the mode is the registration's own.
        markup = render()
        self.assertNotIn("price_id=", markup)
        self.assertNotIn("mode=", markup)
        self.assertNotIn("href=", markup)

    def test_it_never_posts_to_the_one_click_charge(self):
        markup = render()
        self.assertNotIn("data-pp-add", markup)
        self.assertNotIn("upsell/charge", markup)


class CompositionKnowsAboutItTests(unittest.TestCase):
    def test_the_element_exists_and_paints_markup(self):
        self.assertIn("post_registration_offer", ELEMENTS)
        self.assertEqual(element_channel("post_registration_offer"), "body")

    def test_a_webinar_page_seeds_it(self):
        import json
        import pathlib

        rules = json.loads(
            (pathlib.Path(__file__).resolve().parents[1]
             / "src/stripe_link/composition_rules.json").read_text()
        )
        self.assertIn("post_registration_offer", rules["offer_types"]["lead_event"]["sections"])

    def test_the_renderer_is_registered(self):
        self.assertIn("post_registration_offer", SECTION_REGISTRY)


if __name__ == "__main__":
    unittest.main()


class TheOfferImageTests(unittest.TestCase):
    """How the offer is illustrated is the OFFER's choice (presentation.post_registration)."""

    PICTURED = {"prod_kit": {**PRODUCTS["prod_kit"], "images": ["https://cdn.example.com/a/kit/medium.webp"]}}

    def with_setting(self, setting):
        return {**OFFER, "presentation": {"post_registration": setting}}

    def test_an_offer_saved_before_the_setting_shows_the_products_image(self):
        self.assertIn("cdn.example.com/a/kit/", render(products=self.PICTURED))

    def test_the_image_sits_between_the_description_and_the_price(self):
        markup = render(products=self.PICTURED)
        self.assertLess(markup.index("sl-pr-offer-title"), markup.index("sl-pr-offer-desc"))
        self.assertLess(markup.index("sl-pr-offer-desc"), markup.index("<img"))
        self.assertLess(markup.index("<img"), markup.index("sl-pr-offer-price"))

    def test_none_is_text_only_with_no_empty_container(self):
        markup = render(offer=self.with_setting({"image": "none"}), products=self.PICTURED)
        self.assertNotIn("<img", markup)
        self.assertNotIn("<figure", markup)
        self.assertNotIn("sl-pr-offer-media", markup)
        self.assertIn("$27.00", markup)

    def test_a_product_with_no_image_is_text_only(self):
        self.assertNotIn("<img", render())

    def test_custom_shows_the_offers_own_image_not_the_products(self):
        markup = render(offer=self.with_setting(
            {"image": "custom", "image_url": "https://cdn.example.com/a/own/medium.webp"}), products=self.PICTURED)
        self.assertIn("cdn.example.com/a/own/", markup)
        self.assertNotIn("cdn.example.com/a/kit/", markup)

    def test_custom_without_a_url_does_not_fall_back_to_the_product(self):
        markup = render(offer=self.with_setting({"image": "custom"}), products=self.PICTURED)
        self.assertNotIn("<img", markup)

    def test_the_price_image_still_outranks_the_products_first(self):
        products = {"prod_kit": {**self.PICTURED["prod_kit"], "prices": [
            {**PRODUCTS["prod_kit"]["prices"][0], "image_url": "https://cdn.example.com/a/price/medium.webp"}]}}
        self.assertIn("cdn.example.com/a/price/", render(products=products))

    def test_the_image_is_never_cropped_by_the_page(self):
        import stripe_link.runtime.html as html
        source = open(html.__file__, encoding="utf-8").read()
        rule = source[source.index(".sl-pr-offer-card img{"):].split("}")[0]
        self.assertIn("object-fit:contain", rule)
        self.assertIn("height:auto", rule)
        self.assertNotIn("cover", rule)

    def test_the_setting_changes_nothing_about_what_is_bought(self):
        plain = render(products=self.PICTURED)
        text_only = render(offer=self.with_setting({"image": "none"}), products=self.PICTURED)
        for needle in ('data-pr-claim', 'data-checkout-url="https://pay.example.com/checkout/registrant"',
                       'data-offer-id="off_webinar"', "$27.00", "<s>$147.00</s>"):
            self.assertIn(needle, plain)
            self.assertIn(needle, text_only)


class TheStoredSettingTests(unittest.TestCase):
    def offer(self, setting):
        return {
            "schema_version": "2026-05-29", "document_type": "offer", "tenant_id": "t1", "offer_id": "off_1",
            "name": "X", "product_intent": "transaction", "stripe_mode": "test", "status": "active",
            "items": [{"product_id": "p1", "price_id": "pr1", "quantity": 1}],
            "discount": {"mode": "none"}, "checkout": {"mode": "payment"},
            "presentation": {"post_registration": setting},
        }

    def test_each_choice_is_accepted(self):
        for setting in ({"image": "none"}, {"image": "product"}, {},
                        {"image": "custom", "image_url": "https://cdn.example.com/a/own/medium.webp"}):
            with self.subTest(setting=setting):
                validate_offer_document(self.offer(setting))

    def test_an_unknown_source_is_refused(self):
        with self.assertRaises(DocumentValidationError):
            validate_offer_document(self.offer({"image": "stock"}))

    def test_custom_needs_its_image(self):
        with self.assertRaises(DocumentValidationError):
            validate_offer_document(self.offer({"image": "custom"}))

    def test_the_image_must_be_https(self):
        for url in ("javascript:alert(1)", "http://cdn.example.com/x.png"):
            with self.subTest(url=url), self.assertRaises(DocumentValidationError):
                validate_offer_document(self.offer({"image": "custom", "image_url": url}))

    def test_the_setting_must_be_an_object(self):
        with self.assertRaises(DocumentValidationError):
            validate_offer_document(self.offer("product"))
