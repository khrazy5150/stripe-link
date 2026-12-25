"""The paid offer shown the instant a FREE registration succeeds (plans/POST_REGISTRATION_OFFER.md P1).

The whole feature rests on one guarantee: a `post_registration` price can never reach the one-click charge.
That stage exists for a buyer whose card is already attached to a PaymentIntent. A registrant has handed
over an email address and nothing else, so one-clicking them produces a failed charge, not a sale.

Two independent allowlists already enforce it — `post_purchase_plan` selects on `upsell`/`downsell`, and
`process_upsell` refuses anything outside `allowed_price_contexts`. Neither was written with this context in
mind, which is exactly why both are asserted here: a guarantee that holds by coincidence is one nobody
notices breaking. The listicle test covers the opposite failure, a DENYlist that lets a new context through
because it has never heard of it.
"""
import pathlib
import unittest

from stripe_link.domain.funnels import (
    POST_REGISTRATION_CONTEXT,
    post_purchase_plan,
    post_registration_offer,
)
from stripe_link.domain.opportunities import (
    STAGE_POST_REGISTRATION,
    opportunities_from_offer,
    stage_opportunities,
)
from stripe_link.domain.pricing import _LISTICLE_EXCLUDED_CONTEXTS


def _product(product_id, prices):
    return {"product_id": product_id, "name": product_id, "prices": prices}


PREP_KIT = _product("prod_kit", [
    {"price_id": "price_kit_reg", "context": "post_registration", "unit_amount": 2700, "currency": "usd"},
    {"price_id": "price_kit_std", "context": "standard", "unit_amount": 14700, "currency": "usd"},
])


class WhatRegistrationOffers(unittest.TestCase):
    def setUp(self):
        self.products = {"prod_kit": PREP_KIT}
        # A webinar offer: the registration itself is free, so the only opportunity is the paid add-on.
        self.offer = {"purchase_opportunities": [
            {"stage": STAGE_POST_REGISTRATION, "product_id": "prod_kit", "price_id": "price_kit_reg",
             "quantity": 1, "placement": {"surface": "upsell"}},
        ]}

    def test_the_post_registration_price_is_what_gets_offered(self):
        found = post_registration_offer(self.offer, self.products)
        self.assertEqual((found["product_id"], found["price_id"]), ("prod_kit", "price_kit_reg"))

    def test_the_offer_is_the_27_dollar_price_not_the_147_dollar_one(self):
        # The product carries both; the context picks which one the button may quote.
        self.assertEqual(post_registration_offer(self.offer, self.products)["price"]["unit_amount"], 2700)

    def test_a_product_without_that_context_is_not_an_offer(self):
        plain = {"prod_kit": _product("prod_kit", [
            {"price_id": "price_kit_std", "context": "standard", "unit_amount": 14700, "currency": "usd"},
        ])}
        self.assertIsNone(post_registration_offer(self.offer, plain))

    def test_deleting_the_price_retires_the_offer_with_no_offer_re_save(self):
        # Why this is derived from pricing rather than stored on the offer: the offer document below still
        # names the opportunity, and it must stop resolving the moment the price goes.
        gone = {"prod_kit": _product("prod_kit", [
            {"price_id": "price_kit_std", "context": "standard", "unit_amount": 14700, "currency": "usd"},
        ])}
        self.assertIsNone(post_registration_offer(self.offer, gone))
        self.assertEqual(len(stage_opportunities(self.offer, STAGE_POST_REGISTRATION)), 1)

    def test_an_offer_with_nothing_to_sell_offers_nothing(self):
        self.assertIsNone(post_registration_offer({}, self.products))


class ItCanNeverBeOneClickCharged(unittest.TestCase):
    """The load-bearing guarantee. Both allowlists, asserted separately."""

    def setUp(self):
        self.products = {"prod_kit": PREP_KIT}
        self.offer = {"purchase_opportunities": [
            {"stage": STAGE_POST_REGISTRATION, "product_id": "prod_kit", "price_id": "price_kit_reg",
             "quantity": 1, "placement": {"surface": "upsell"}},
        ]}

    def test_the_post_purchase_plan_does_not_see_it(self):
        # post_purchase_plan feeds the one-click charge. It selects on upsell/downsell contexts, and
        # `offer_product_ids` hands it EVERY product the offer touches -- including this one -- so the
        # context is the only thing keeping it out.
        plan = post_purchase_plan(self.offer, self.products)
        self.assertEqual(plan["upsells"], [])

    def test_the_one_click_handler_refuses_the_context(self):
        # process_upsell builds its charge with allowed_price_contexts; anything outside is rejected by
        # resolve_offer_item before a card is touched.
        import inspect

        from handlers import upsell

        source = inspect.getsource(upsell.process_upsell)
        self.assertIn('"allowed_price_contexts": ["upsell", "downsell"]', source)
        self.assertNotIn(POST_REGISTRATION_CONTEXT, source)

    def test_a_product_that_is_both_still_upsells_normally(self):
        # Selling the same product in two places is legitimate. The post-purchase upsell must keep working,
        # and must quote its OWN price rather than the registration one.
        both = {"prod_kit": _product("prod_kit", [
            {"price_id": "price_kit_reg", "context": "post_registration", "unit_amount": 2700, "currency": "usd"},
            {"price_id": "price_kit_up", "context": "upsell", "unit_amount": 4700, "currency": "usd"},
        ])}
        plan = post_purchase_plan(self.offer, both)
        self.assertEqual([u["price_id"] for u in plan["upsells"]], ["price_kit_up"])
        self.assertEqual(post_registration_offer(self.offer, both)["price_id"], "price_kit_reg")


class ItNeverLeaksOntoThePage(unittest.TestCase):
    def test_the_listicle_denylist_knows_about_it(self):
        # The one place a new context leaks rather than being refused: landing resolution allowlists
        # standard/sale/flash_sale, but listicle slides are chosen by EXCLUSION. A context missing from that
        # set becomes a buyable slide on the registration page itself -- the offer shown before the
        # registration it is supposed to follow.
        self.assertIn(POST_REGISTRATION_CONTEXT, _LISTICLE_EXCLUDED_CONTEXTS)

    def test_the_stage_is_not_a_landing_opportunity(self):
        offer = {"purchase_opportunities": [
            {"stage": STAGE_POST_REGISTRATION, "product_id": "prod_kit", "price_id": "price_kit_reg",
             "quantity": 1},
        ]}
        self.assertEqual(stage_opportunities(offer, "landing"), [])
        self.assertEqual(len(opportunities_from_offer(offer)), 1)

class TheTenantCanPriceItTests(unittest.TestCase):
    """P4. Without these the feature is author-only: nothing in the dashboard can create the price that
    makes a product the post-registration offer."""

    def setUp(self):
        import pathlib as _p

        root = _p.Path(__file__).resolve().parents[1] / "dashboard" / "src" / "components"
        self.card = (root / "shared" / "PricingCard.vue").read_text(encoding="utf-8")
        self.offers = (root / "Offers.vue").read_text(encoding="utf-8")

    def test_the_context_can_be_chosen_on_a_price(self):
        self.assertIn('["post_registration", "After registering"]', self.card)

    def test_it_is_a_funnel_role_not_a_landing_price(self):
        # The SECOND denylist of this shape. landingPrices takes everything NOT in FUNNEL_CONTEXTS, so a
        # context missing here becomes a buyable card on the landing page -- the add-on appearing before
        # the registration it follows. The server-side twin is pricing._LISTICLE_EXCLUDED_CONTEXTS.
        # The list moved out of Offers.vue into composables/offerRoles.js (2026-12-25), which the editor and
        # the flow diagram both read; tests/test_offer_roles.py runs it. The same guard, at its new home.
        composables = pathlib.Path(__file__).resolve().parents[1] / "dashboard" / "src" / "composables"
        roles = (composables / "offerRoles.js").read_text(encoding="utf-8")
        self.assertIn("AFTER_REGISTERING", roles.split("export const FUNNEL_CONTEXTS")[1].split("]")[0])
        self.assertIn('export const AFTER_REGISTERING = "post_registration";',
                      (composables / "offerCompatibility.js").read_text(encoding="utf-8"))
        self.assertIn("landingPrices", self.offers.split('from "../composables/offerRoles"')[0].rsplit("import", 1)[1])
        self.assertNotIn("const FUNNEL_CONTEXTS", self.offers)

    def test_a_registration_offer_can_hold_the_paid_product_and_saves_it(self):
        """The piece that was missing: the price could be created, but the Offers screen refused the
        offer as "mixed" and, had it not, wrote nothing that made the product part of the offer --
        `funnels.offer_product_ids` reads the offer's opportunities, so the derivation found nothing."""
        # It does not decide the offer's kind, and it is not a landing card.
        self.assertIn("const intents = new Set(offerDefiningProducts.value.map(productIntentFor));", self.offers)
        self.assertIn("const landingProducts = computed(() => offerDefiningProducts.value.filter(", self.offers)
        # It is written, at the stage the validator and the derivation both know.
        written = self.offers.split("function buildPurchaseOpportunities")[1].split("\nfunction ")[0]
        self.assertIn('stage: "post_registration"', written)
        self.assertIn("buildPurchaseOpportunities(items, funnel, registrationAddOns.value[0] || null)", self.offers)
        # And it comes back when the offer is opened again, or a re-save would silently drop it.
        self.assertIn('.filter((entry) => entry.stage === "post_registration").map((entry) => entry.product_id)',
                      self.offers)

    def test_what_the_offers_screen_writes_is_what_the_server_derives_from(self):
        offer = {"offer_id": "o", "product_intent": "lead_gen", "purchase_opportunities": [
            {"opportunity_id": "opp_landing_primary_0", "stage": "landing", "product_id": "prod_free",
             "price_id": "price_free", "quantity": 1,
             "placement": {"surface": "primary", "group": "main_offer", "order": 0, "strategy": ""}},
            {"opportunity_id": "opp_post_registration_upsell_0", "stage": "post_registration",
             "product_id": "prod_kit", "price_id": "price_kit_reg", "quantity": 1,
             "placement": {"surface": "upsell", "group": "upsell", "order": 0, "strategy": "single"}}]}
        products = {
            "prod_free": {"product_id": "prod_free", "prices": [{"price_id": "price_free", "unit_amount": 0}]},
            "prod_kit": {"product_id": "prod_kit", "prices": [
                {"price_id": "price_kit_std", "unit_amount": 4900},
                {"price_id": "price_kit_reg", "context": "post_registration", "unit_amount": 2700}]}}
        found = post_registration_offer(offer, products)
        self.assertEqual((found["product_id"], found["price_id"]), ("prod_kit", "price_kit_reg"))
        # The paid product's STANDARD price never becomes something to buy on the registration page.
        self.assertEqual([o["product_id"] for o in stage_opportunities(offer, "landing")], ["prod_free"])

    def test_services_are_not_offered_it(self):
        # Services pass their own context list; a service sold after a registration is not a thing yet.
        services = (pathlib.Path(__file__).resolve().parents[1] / "dashboard" / "src" / "components"
                    / "Services.vue").read_text(encoding="utf-8")
        self.assertNotIn("post_registration", services)

class TheOrderTracesBackToTheRegistrationTests(unittest.TestCase):
    """P5. Without this an upgrade is indistinguishable from a cold purchase: the registrant list cannot
    say who upgraded, and the offer cannot be told whether it works."""

    def test_the_ids_are_sanitised_before_they_reach_a_document(self):
        from stripe_link.domain.page_views import identifier_slug

        # OUR ids, but they arrive off a static page anyone can POST in place of. Minting them does not
        # make them trustworthy on the way back -- the same reasoning `src` already carries.
        self.assertEqual(identifier_slug("lead_7Fx9kG"), "lead_7Fx9kG")
        self.assertEqual(identifier_slug("lead_7F/../x"), "lead_7Fx")
        self.assertEqual(identifier_slug("<script>"), "script")
        self.assertEqual(identifier_slug(None), "")

    def test_case_survives_because_an_id_lookup_is_case_sensitive(self):
        from stripe_link.domain.page_views import identifier_slug, source_slug

        self.assertEqual(identifier_slug("Occ_AbC"), "Occ_AbC")
        self.assertEqual(source_slug("Occ_AbC"), "occ_abc")

    def test_it_is_length_capped_like_every_other_tenant_supplied_value(self):
        from stripe_link.domain.page_views import MAX_SOURCE_LENGTH, identifier_slug

        self.assertEqual(len(identifier_slug("a" * 500)), MAX_SOURCE_LENGTH)

    def test_checkout_stamps_all_three_onto_the_session(self):
        checkout = (pathlib.Path(__file__).resolve().parents[1] / "src" / "handlers"
                    / "checkout.py").read_text(encoding="utf-8")
        self.assertIn('("lead_id", "event_id", "occurrence_id")', checkout)
        self.assertIn("identifier_slug(value)", checkout)

    def test_the_claim_is_made_by_the_registration_that_was_just_accepted(self):
        # The lead id and its credential do not exist until the POST returns, so the claim is bound
        # then -- and it travels in a request BODY, never a URL (plans/WEBINAR_SALES.md §14.3).
        html_src = (pathlib.Path(__file__).resolve().parents[1] / "src" / "stripe_link" / "runtime"
                    / "html.py").read_text(encoding="utf-8")
        self.assertIn("lead_id: (body && body.lead_id) || ''", html_src)
        self.assertIn("attend_token: (body && body.attend_token) || '', source: 'post_registration'", html_src)
        self.assertNotIn("url.searchParams.set('lead_id'", html_src)


if __name__ == "__main__":
    unittest.main()


class ThePublisherLoadsItTests(unittest.TestCase):
    """Found on DEV, 2026-12-15, the first time the purchase was walked through: the Offers screen saved
    the product at its own stage, the publisher loaded the landing, checkout and post-purchase products
    and not this one, and the element that sells it rendered nothing. The page showed the form and
    nobody was ever asked."""

    def _bundle(self, *, extra_stage):
        import copy
        import json

        from stripe_link.runtime import publishing
        from tests.fakes import FakeDocumentRepository

        examples = pathlib.Path(__file__).resolve().parents[1] / "schemas" / "examples"
        offer = json.loads((examples / "offer-simple-coffee.json").read_text())
        product = json.loads((examples / "product-simple-coffee.json").read_text())
        workbook = copy.deepcopy(product)
        workbook["product_id"] = "local_workbook"
        workbook["prices"] = [dict(workbook["prices"][0], price_id="price_wb_reg", context="post_registration"),
                              dict(workbook["prices"][0], price_id="price_wb_std", context="standard")]
        workbook["default_price_id"] = "price_wb_std"
        offer.setdefault("purchase_opportunities", [])
        if not offer["purchase_opportunities"]:
            offer["purchase_opportunities"] = [{
                "opportunity_id": "opp_landing_primary_0", "stage": "landing",
                "placement": {"surface": "primary", "group": "main_offer", "order": 0},
                "product_id": product["product_id"], "price_id": product["default_price_id"], "quantity": 1}]
        offer["purchase_opportunities"].append({
            "opportunity_id": "opp_post_registration_upsell_0", "stage": extra_stage,
            "placement": {"surface": "upsell", "group": "upsell", "order": 0, "strategy": "single"},
            "product_id": "local_workbook", "price_id": "price_wb_reg", "quantity": 1})
        offers, products = FakeDocumentRepository("offer_id"), FakeDocumentRepository("product_id")
        offers.put(offer)
        products.put(product)
        products.put(workbook)
        loaded: dict = {}
        saved = publishing._load_offer_bundle(
            offer["tenant_id"], offer["offer_id"], offers_repository=offers, products_repository=products,
            services_repository=None, products_by_id=loaded, services_by_id={})
        return saved, loaded

    def test_the_product_sold_after_registering_reaches_the_page(self):
        offer, loaded = self._bundle(extra_stage=STAGE_POST_REGISTRATION)
        self.assertIn("local_workbook", loaded)
        found = post_registration_offer(offer, loaded)
        self.assertEqual((found["product_id"], found["price_id"]), ("local_workbook", "price_wb_reg"))

    def test_a_form_in_a_dialog_gets_out_of_the_way_of_the_offer(self):
        """A modal dialog makes the page behind it inert. The offer was revealed behind the form that
        had just succeeded, where it could be neither seen nor clicked."""
        source = (pathlib.Path(__file__).resolve().parents[1] / "src/stripe_link/runtime/html.py").read_text()
        reveal = source.index("prOffer.hidden = false;")
        closes = source.index("prDialog.close();", reveal)
        scrolls = source.index("prOffer.scrollIntoView(", reveal)
        self.assertLess(closes, scrolls)
        self.assertIn("held.textContent = 'Your seat is held.';", source[reveal:scrolls])
