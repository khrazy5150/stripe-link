"""Suggested Search ad copy: `operation: "ads_copy"` on POST /ai/generate.

The gates and the ledger are `generate_copy`'s and are tested there; these cover what is new: the offer
grounds the prompt, Google's limits are enforced on the answer rather than trusted, and an answer that cannot
fill Google's minimums gives the tenant their generation back.
"""

import json
import unittest

from handlers.ai_generate import handler
from stripe_link.domain import ads_copy
from test_generate_copy_operation import Config, Jobs, Tenants, Usage, body_of

TENANT = "t1"
OFFER = {"offer_id": "o1", "tenant_id": TENANT, "name": "Deep Tissue Massage",
         "purchase_opportunities": [{"stage": "landing", "product_id": "p1"}]}
PRODUCT = {"product_id": "p1", "name": "Deep Tissue Massage", "description": "A 60-minute deep tissue massage."}
ANSWER = {
    "headlines": ["Deep Tissue Massage", "Massage in St. George", "Book a 60-Minute Session",
                  "THIS HEADLINE IS FAR TOO LONG FOR GOOGLE ADS", "Deep tissue massage"],
    "descriptions": ["A 60-minute deep tissue massage in St. George.", "Book online in minutes."],
    "keywords": ["Deep Tissue Massage St George", "massage st george"],
    "phrase_keywords": ["deep tissue massage", "massage st george"],
    "negative_keywords": ["free", "jobs", "massage st george"],
}


class Offers:
    def __init__(self, offer=OFFER):
        self.offer = offer

    def get(self, _tenant, _offer_id):
        return dict(self.offer) if self.offer else None


class Products:
    def get(self, _tenant, product_id):
        return dict(PRODUCT) if product_id == "p1" else None


def run(*, answer=ANSWER, offers=None, usage=None, captured=None, **body):
    usage = usage or Usage()

    def generator(**kwargs):
        if captured is not None:
            captured.update(kwargs)
        return {"value": answer}

    response = handler(
        {"httpMethod": "POST", "queryStringParameters": {"tenant_id": TENANT},
         "body": json.dumps({"operation": "ads_copy", "offer_id": "o1", "place": "St. George, Utah",
                             "objective": "leads", "mode": "test", **body})},
        None, config_repo=Config(), usage_repo=usage, jobs_repo=Jobs(), tenant_repo=Tenants(),
        offers_repo=offers or Offers(), products_repo=Products(), generator=generator, now_fn=lambda: 1_793_000_000,
    )
    return response, usage


class SuggestedAdCopy(unittest.TestCase):
    def test_the_suggestion_fits_googles_limits(self):
        response, usage = run()
        suggestion = body_of(response)["suggestion"]
        # Too long is dropped (not cut mid-word); a case-only repeat is dropped.
        self.assertEqual(suggestion["headlines"], ["Deep Tissue Massage", "Massage in St. George", "Book a 60-Minute Session"])
        self.assertEqual(suggestion["keywords"], ["deep tissue massage st george", "massage st george"])
        # A phrase keyword already exact, and a negative that would block a keyword, are both removed.
        self.assertEqual(suggestion["phrase_keywords"], ["deep tissue massage"])
        self.assertEqual(suggestion["negative_keywords"], ["free", "jobs"])
        self.assertEqual((usage.taken, usage.released), (1, 0))

    def test_the_offer_and_place_ground_the_prompt_and_it_is_buyer_facing(self):
        captured = {}
        run(captured=captured)
        self.assertIn("Deep Tissue Massage", captured["prompt"])
        self.assertIn("A 60-minute deep tissue massage.", captured["prompt"])
        self.assertIn("St. George, Utah", captured["prompt"])
        self.assertIn("enquiries", captured["prompt"])
        self.assertTrue(captured["for_page"])
        self.assertNotIn("maxItems", json.dumps(captured["json_schema"]))

    def test_an_answer_short_of_googles_minimums_is_refunded(self):
        response, usage = run(answer={**ANSWER, "headlines": ["Only one"]})
        self.assertFalse(body_of(response)["generated"])
        self.assertEqual((usage.taken, usage.released), (1, 1))

    def test_a_model_with_nothing_to_be_about_is_not_usable(self):
        """The handler declines these before touching the counter."""
        for model in (None, {}, {"facts": {"entities": {"primary": {"name": "  "}}}}):
            self.assertFalse(ads_copy.usable(model))

    def test_a_missing_offer_is_not_found(self):
        response, usage = run(offers=Offers(None))
        self.assertEqual(response["statusCode"], 404)
        self.assertEqual(usage.taken, 0)


class Parse(unittest.TestCase):
    def test_non_objects_produce_nothing(self):
        for answer in (None, [], "text"):
            self.assertEqual(ads_copy.parse(answer), {})


class TheStoreIsNotTheBrand(unittest.TestCase):
    """A legacy offer's `presentation.brand` holds the SELLER's name; it must not become the product's brand."""

    def test_a_legacy_storefront_brand_never_reaches_the_prompt_as_a_brand(self):
        captured = {}
        offer = {**OFFER, "presentation": {"brand": "Poliaxis Nutrition"}}
        run(offers=Offers(offer), captured=captured, seller="Quill")
        self.assertNotIn("Brand:", captured["prompt"])
        self.assertNotIn("Poliaxis", captured["prompt"])
        self.assertIn("Sold by (the store, NOT the product's brand or maker): Quill", captured["prompt"])

    def test_keywords_naming_the_store_are_dropped(self):
        answer = {**ANSWER, "keywords": ["quill deep tissue massage", "deep tissue massage st george"],
                  "phrase_keywords": ["Quill massage", "sports massage"]}
        suggestion = body_of(run(answer=answer, seller="Quill")[0])["suggestion"]
        self.assertEqual(suggestion["keywords"], ["deep tissue massage st george"])
        self.assertEqual(suggestion["phrase_keywords"], ["sports massage"])


class TheBrandIsTheMakers(unittest.TestCase):
    def test_the_products_brand_is_given_as_the_maker_and_the_store_separately(self):
        captured = {}

        class BrandedProducts(Products):
            def get(self, _tenant, product_id):
                return {**PRODUCT, "brand": "Theragun"} if product_id == "p1" else None

        handler({"httpMethod": "POST", "queryStringParameters": {"tenant_id": TENANT},
                 "body": json.dumps({"operation": "ads_copy", "offer_id": "o1", "seller": "Quill", "mode": "test"})},
                None, config_repo=Config(), usage_repo=Usage(), jobs_repo=Jobs(), tenant_repo=Tenants(),
                offers_repo=Offers(), products_repo=BrandedProducts(),
                generator=lambda **kw: captured.update(kw) or {"value": ANSWER}, now_fn=lambda: 1_793_000_000)
        self.assertIn("- Brand (who makes it): Theragun", captured["prompt"])
        self.assertIn("Sold by (the store, NOT the product's brand or maker): Quill", captured["prompt"])

    def test_a_branded_stores_own_name_is_kept_in_keywords(self):
        self.assertEqual(ads_copy.parse({**ANSWER, "keywords": ["quill massage oil"], "phrase_keywords": []},
                                        seller="Quill", brand="Quill")["keywords"], ["quill massage oil"])


class TooLongLines(unittest.TestCase):
    """2026-11-29: Sonnet wrote three descriptions of 99-104 characters against Google's 90, so every one was
    dropped and the tenant was told nothing usable came back."""

    def test_a_long_description_keeps_its_whole_leading_sentences(self):
        long = "Grill meat and vegetables safely in your microwave. A versatile pan for families and dorm use. Shop now."
        out = ads_copy.parse({**ANSWER, "descriptions": [long, "Book online in minutes."]})
        self.assertEqual(out["descriptions"][0], "Grill meat and vegetables safely in your microwave.")

    def test_a_single_long_sentence_is_dropped_never_cut(self):
        long = "Black Ball Microwave Cooking Pan for bacon, frying, grilling, browning, and crisping at home or in a dorm."
        out = ads_copy.parse({**ANSWER, "descriptions": [long, "Book online in minutes.", "Crisp bacon fast."]})
        self.assertEqual(out["descriptions"], ["Book online in minutes.", "Crisp bacon fast."])

    def test_the_log_says_why_an_answer_was_refused(self):
        reason = ads_copy.rejection({**ANSWER, "descriptions": ["x" * 99, "y" * 104]})
        self.assertIn("descriptions 0/2 within 90", reason)
        self.assertNotIn("xxx", reason)


class ThePriceIsWordedAsThePageShowsIt(unittest.TestCase):
    """Author, 2026-11-30: "Sale $39" / "Flash Sale $32" when the page shows that, "From $29" for tiers,
    otherwise "Only $49.19". Prices come from the page's resolvers, never the model."""

    def _product(self, *prices):
        return {"product_id": "p1", "name": "Pan", "default_price_id": prices[0]["price_id"], "prices": list(prices)}

    def _price(self, pid, amount, quantity=1, context="standard"):
        return {"price_id": pid, "unit_amount": amount, "currency": "usd", "quantity": quantity, "context": context}

    def _offer(self, *, tiers=(), **extra):
        opp = {"stage": "landing", "product_id": "p1", "price_id": "std1",
               **({"selectable_prices": [{"price_id": t} for t in tiers]} if tiers else {})}
        return {"purchase_opportunities": [opp], "items": [{"product_id": "p1", "price_id": "std1",
                **({"selectable_prices": [{"price_id": t} for t in tiers]} if tiers else {})}], **extra}

    def test_regular_single_price(self):
        products = {"p1": self._product(self._price("std1", 4919))}
        self.assertEqual(ads_copy.price_phrase(self._offer(), products, {}), "Only $49.19")

    def test_sale_and_flash_sale_views_use_their_own_words_and_prices(self):
        products = {"p1": self._product(self._price("std1", 4919), self._price("s1", 3900, context="sale"),
                                        self._price("f1", 3200, context="flash_sale"))}
        self.assertEqual(ads_copy.price_phrase(self._offer(), products, {}, "sale"), "Sale $39")
        self.assertEqual(ads_copy.price_phrase(self._offer(), products, {}, "flash_sale"), "Flash Sale $32")

    def test_a_sale_view_without_a_sale_price_shows_the_regular_price(self):
        products = {"p1": self._product(self._price("std1", 4919))}
        self.assertEqual(ads_copy.price_phrase(self._offer(), products, {}, "sale"), "Only $49.19")

    def test_tiers_say_from_the_lowest(self):
        products = {"p1": self._product(self._price("std1", 2900), self._price("std2", 4900, quantity=2),
                                        self._price("s2", 3900, quantity=2, context="sale"))}
        offer = self._offer(tiers=("std1", "std2"))
        self.assertEqual(ads_copy.price_phrase(offer, products, {}), "From $29")
        # The $29 tier has no sale price, so "Sale from $29" would call a regular price a sale.
        self.assertEqual(ads_copy.price_phrase(offer, products, {}, "sale"), "From $29")
        products["p1"]["prices"].append(self._price("s1", 2500, context="sale"))
        self.assertEqual(ads_copy.price_phrase(offer, products, {}, "sale"), "Sale from $25")

    def test_no_price_when_one_figure_could_mislead(self):
        products = {"p1": self._product(self._price("std1", 4919))}
        sub = {"facts": {"commerce": {"purchase_model": "subscription"}}}
        self.assertEqual(ads_copy.price_phrase(self._offer(discount={"mode": "percent"}), products, {}), "")
        self.assertEqual(ads_copy.price_phrase(self._offer(), products, sub), "")
        eur = {"p1": self._product({**self._price("std1", 4919), "currency": "eur"})}
        self.assertEqual(ads_copy.price_phrase(self._offer(), eur, {}), "")

    def test_the_price_wording_reaches_the_prompt_verbatim(self):
        captured = {}
        run(captured=captured)
        self.assertIn("never use a page or offer label", captured["prompt"].lower())
