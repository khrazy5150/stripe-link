"""Which Landing Pages cards show the STORE'S MARK instead of a picture of the page.

Author, signed in on DEV, 2026-12-22 (plans/WEBINAR_SALES.md §26.106): a page with an offer and a hero of
its own ("Amazing Gifts Ideas") showed the store's house on its card, because it also listed products.

This file also held the page picker's layout tests. The picker is the shared dialog now, and its layout and
behaviour are tested on the real screens in tests/test_picker_dialog.py (which also draws this very case).
"""
import json
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard" / "src"
LANDING = (DASHBOARD / "components/LandingPages.vue").read_text(encoding="utf-8")
MEDIA = (DASHBOARD / "composables/heroMedia.js").read_text(encoding="utf-8")
COMPOSER = (DASHBOARD / "composables/pageComposer.js").read_text(encoding="utf-8")
NODE = shutil.which("node")


class WhichPagesShowTheStoresMarkTests(unittest.TestCase):
    """No stored field says what kind of page a page is. The rule that exists, on the server and in the
    dashboard alike, is that THE OFFER WINS (domain/composition.py `page_composition_key`,
    pageComposer.js `pageCompositionKey`). The card now follows it."""

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_rule(self):
        script = """
import { showsStoreMark } from "./dashboard/src/composables/heroMedia.js";
const cases = JSON.parse(process.argv[1]);
process.stdout.write(JSON.stringify(cases.map(([page, shape]) => showsStoreMark(page, shape))));
"""
        cases = [
            ({"page_id": "store"}, "storefront"),                           # a true storefront: no offer
            ({"page_id": "about"}, "store_profile"),                        # a store profile: no offer
            ({"page_id": "gifts", "offer_id": "offer_1"}, "storefront"),    # an offer page that lists products
            ({"page_id": "bio", "offer_id": "offer_2"}, "store_profile"),   # a link page with a profile block
            ({"page_id": "plain", "offer_id": "offer_3"}, ""),              # an ordinary landing page
            ({"page_id": "bare"}, ""),                                      # no offer, and not an offer-less shape
            ({"page_id": "blank", "offer_id": ""}, "storefront"),
            (None, "storefront"),
        ]
        done = subprocess.run([NODE, "--input-type=module", "-e", script, json.dumps(cases)],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)
        if done.returncode:
            raise AssertionError(done.stderr)
        self.assertEqual(json.loads(done.stdout), [True, True, False, False, False, False, True, False])

    def test_the_card_asks_the_composers_question_not_its_own(self):
        self.assertIn("return showsStoreMark(page, offerlessComposition(page));", LANDING)
        self.assertIn('<div v-if="isStoreMarkPage(page)" class="landing-page-mark">', LANDING)
        image = LANDING.split("function pageImage(page) {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("if (isStoreMarkPage(page)) {", image)
        self.assertIn('find((s) => s && s.type === "brand_hero")?.logo_url || "";', image)
        self.assertIn("return pageCardImage(page, offerImage(offer));", image)

    def test_the_offer_less_shapes_are_the_composers(self):
        for marker in ('["store_profile", "seller_profile"]', '["storefront", "catalog_grid"]', '["storefront", "brand_hero"]'):
            self.assertIn(marker, COMPOSER)

    def test_everything_else_that_asks_about_storefronts_is_as_it_was(self):
        """`isStorefrontPage` still decides the "Products & layout" action, the storefront wizard and what
        the editor takes as an inherited social image. Only the card's picture changed."""
        body = LANDING.split("function isStorefrontPage(page) {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("if (!page.offer_id) return true;", body)
        self.assertIn('s.type === "catalog_grid" || s.type === "seller_profile" || s.type === "brand_hero"', body)
        self.assertIn('<button v-if="isStorefrontPage(page)" type="button" role="menuitem" @click="editOfferlessPage(page)">', LANDING)
        inherited = LANDING.split("function inheritedSocialImage(page) {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("if (isStorefrontPage(page)) {", inherited)

    def test_nothing_is_stored(self):
        self.assertNotIn("apiRequest", MEDIA)
        mark = LANDING.split("function isStoreMarkPage(page) {", 1)[1].split("\n}\n", 1)[0]
        self.assertEqual(mark.strip(), "return showsStoreMark(page, offerlessComposition(page));")


if __name__ == "__main__":
    unittest.main()
