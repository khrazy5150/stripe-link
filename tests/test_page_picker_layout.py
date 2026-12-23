"""The "Choose a page to promote" picker shows whole, readable cards however many pages there are.

Author, signed in on DEV, 2026-12-22 (plans/WEBINAR_SALES.md §26.106): the picker's cards were squeezed to
fit the dialog -- pictures were strips and titles were cut off. Measured with the real stylesheet: 35
published pages made each card 48px tall, and 4px on a phone. The grid had a fixed ceiling and rows of no
stated height, and a card is a button that hides its overflow, which lets a grid row shrink it to nothing.

Two kinds of test. By SOURCE, always: the picker's structure and what it still does. By LAYOUT, in headless
Chrome against the dashboard's real stylesheet (tests/page_picker_layout.html), skipped where Chrome is not
installed, as the Node tests are where Node is not.

Also here, because it is the same card: which pages show the STORE'S MARK. A page with an offer and a hero
of its own showed the house, because it also listed products.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard" / "src"
LANDING = (DASHBOARD / "components/LandingPages.vue").read_text(encoding="utf-8")
CARD = (DASHBOARD / "components/SelectorCard.vue").read_text(encoding="utf-8")
OFFERS = (DASHBOARD / "components/Offers.vue").read_text(encoding="utf-8")
STYLES = (DASHBOARD / "styles.css").read_text(encoding="utf-8")
MEDIA = (DASHBOARD / "composables/heroMedia.js").read_text(encoding="utf-8")
COMPOSER = (DASHBOARD / "composables/pageComposer.js").read_text(encoding="utf-8")
PAGE = ROOT / "tests/page_picker_layout.html"
NODE = shutil.which("node")
CHROME = next((path for path in (
    os.environ.get("CHROME_BIN", ""), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    shutil.which("google-chrome") or "", shutil.which("chromium") or "", shutil.which("chromium-browser") or "",
) if path and pathlib.Path(path).exists()), "")

PICKER = LANDING.split('<div v-if="ribbonPicker.element"', 1)[1].split('<div v-if="wizardOpen"', 1)[0]
PICKER_STYLES = STYLES.split("/* THE PAGE PICKER", 1)[1].split("/* The chosen page sits beside the picker button", 1)[0]

WINDOWS = {"a large desktop": (1440, 900), "a short laptop window": (1280, 600), "a tablet": (800, 700),
           "a phone": (390, 844), "a small phone": (320, 568)}
COLUMNS = {"a large desktop": 3, "a short laptop window": 3, "a tablet": 2, "a phone": 1, "a small phone": 1}
COUNTS = (1, 3, 35, 200)
_seen = {}


FRAME = """<!doctype html><meta charset="utf-8"><body style="margin:0">
<iframe src="{src}" style="width:{width}px;height:{height}px;border:0;display:block"></iframe>
<pre id="out" hidden></pre>
<script>addEventListener("message", function (e) {{ document.getElementById("out").textContent = e.data; }});</script>"""


def drawn(count, window):
    """What Chrome lays out for `count` cards in `window`, measured by the page itself.

    The page is drawn in a FRAME of the window's size inside a larger window. Headless Chrome will not open
    a window narrower than 500px, so asking it for 390 or 320 quietly measured 500; a frame is exactly as
    wide as it is told to be, and media queries answer to the frame.
    """
    key = (count, window)
    if key not in _seen:
        width, height = WINDOWS[window]
        with tempfile.TemporaryDirectory() as folder:
            frame = pathlib.Path(folder) / "frame.html"
            frame.write_text(FRAME.format(src=f"{PAGE.as_uri()}?n={count}", width=width, height=height), encoding="utf-8")
            done = subprocess.run(
                [CHROME, "--headless=new", "--disable-gpu", "--allow-file-access-from-files", "--hide-scrollbars",
                 "--window-size=1600,1200", "--virtual-time-budget=4000", "--dump-dom", frame.as_uri()],
                capture_output=True, text=True, timeout=120)
        found = re.search(r'<pre id="out"[^>]*>([^<]*)</pre>', done.stdout)
        if not found or not found.group(1):
            raise AssertionError(f"no measurement: {done.stderr[-400:]}")
        _seen[key] = json.loads(found.group(1).replace("&quot;", '"').replace("&amp;", "&").replace("&gt;", ">"))
        if "error" in _seen[key]:
            raise AssertionError(_seen[key]["error"])
        if (_seen[key]["windowWidth"], _seen[key]["windowHeight"]) != (width, height):
            raise AssertionError(f"drawn at {_seen[key]['windowWidth']} x {_seen[key]['windowHeight']}, not {width} x {height}")
    return _seen[key]


def every_case():
    return [(count, window) for count in COUNTS for window in WINDOWS]


@unittest.skipUnless(CHROME, "Chrome is not installed")
class TheCardsAreNeverSqueezedTests(unittest.TestCase):
    def test_a_card_is_as_tall_with_two_hundred_pages_as_with_one(self):
        for window in WINDOWS:
            with self.subTest(window=window):
                heights = {count: (drawn(count, window)["minHeight"], drawn(count, window)["maxHeight"]) for count in COUNTS}
                # 170, not more: at a true 320px a card is 182px tall, a 16:9 picture as wide as the phone allows.
                # Squeezed, it was 48px.
                self.assertGreaterEqual(min(low for low, _ in heights.values()), 170, heights)
                # A row is as tall as its tallest card; a one-line title is the only thing that varies.
                self.assertLessEqual(max(high for _, high in heights.values()) - min(low for low, _ in heights.values()), 24, heights)
                self.assertEqual(heights[35], heights[200])

    def test_the_picture_is_sixteen_by_nine_whatever_is_in_it(self):
        """Portrait, landscape and no picture at all share one shape of box."""
        for count, window in every_case():
            with self.subTest(count=count, window=window):
                seen = drawn(count, window)
                self.assertAlmostEqual(seen["minRatio"], 16 / 9, delta=0.02)
                self.assertAlmostEqual(seen["maxRatio"], 16 / 9, delta=0.02)

    def test_a_picture_is_shown_whole_and_never_stretched(self):
        seen = drawn(35, "a large desktop")
        self.assertEqual(seen["fits"], ["contain"])
        portrait = next(one for one in seen["drawn"] if one["kind"] == "portrait")
        landscape = next(one for one in seen["drawn"] if one["kind"] == "landscape")
        self.assertAlmostEqual(portrait["natural"], 1066 / 1600, delta=0.01)
        self.assertLess(portrait["drawnWidth"], portrait["boxWidth"] * 0.5, "letterboxed, not spread across the box")
        self.assertAlmostEqual(landscape["drawnWidth"], landscape["boxWidth"], delta=2)
        self.assertTrue(portrait["fillsBox"] and landscape["fillsBox"])

    def test_three_columns_then_two_then_one(self):
        for window, columns in COLUMNS.items():
            with self.subTest(window=window):
                self.assertEqual(drawn(35, window)["columns"], columns)
                self.assertEqual(drawn(200, window)["columns"], columns)

    def test_a_single_result_does_not_stretch_across_the_dialog(self):
        self.assertEqual(drawn(1, "a large desktop")["columns"], 1)
        self.assertAlmostEqual(drawn(1, "a large desktop")["minHeight"], drawn(35, "a large desktop")["minHeight"], delta=24)

    def test_the_title_and_the_address_are_under_the_picture(self):
        for count, window in every_case():
            with self.subTest(count=count, window=window):
                seen = drawn(count, window)
                self.assertTrue(seen["textBelowPicture"])
                self.assertTrue(seen["slugOnOneLine"])

    def test_a_long_title_takes_two_lines_and_no_more(self):
        for window in WINDOWS:
            with self.subTest(window=window):
                self.assertEqual(drawn(35, window)["maxTitleLines"], 2)


@unittest.skipUnless(CHROME, "Chrome is not installed")
class OnlyTheCardsScrollTests(unittest.TestCase):
    def test_many_results_scroll_inside_the_grid(self):
        for window in WINDOWS:
            for count in (35, 200):
                with self.subTest(count=count, window=window):
                    seen = drawn(count, window)
                    self.assertTrue(seen["gridScrolls"])
                    self.assertEqual(seen["gridCanScroll"], "auto")

    def test_a_long_list_uses_the_height_the_window_has(self):
        """The shared grid stops at 54rem. The picker's does not: on a tall window the dialog fills the room."""
        seen = drawn(200, "a large desktop")
        self.assertGreater(seen["gridHeight"], 540)
        self.assertGreaterEqual(seen["modalHeight"], seen["windowHeight"] - 50)

    def test_the_dialog_and_the_page_never_scroll(self):
        for count, window in every_case():
            with self.subTest(count=count, window=window):
                seen = drawn(count, window)
                self.assertFalse(seen["modalScrolls"])
                self.assertFalse(seen["pageScrolls"])

    def test_the_heading_the_search_and_the_footer_stay_in_view(self):
        for count, window in every_case():
            with self.subTest(count=count, window=window):
                seen = drawn(count, window)
                self.assertTrue(seen["headerInView"])
                self.assertTrue(seen["searchInView"])
                self.assertTrue(seen["footerInView"])

    def test_on_the_smallest_phone_everything_is_still_reachable_by_scrolling(self):
        """Accepted by the author: at 320 x 568 one card is taller than the room for it. It scrolls."""
        seen = drawn(3, "a small phone")
        self.assertTrue(seen["gridScrolls"])
        self.assertTrue(seen["lastReachable"])
        self.assertTrue(seen["footerInView"])


@unittest.skipUnless(CHROME, "Chrome is not installed")
class KeyboardTests(unittest.TestCase):
    def test_tab_goes_search_then_the_cards_in_order_then_cancel(self):
        self.assertEqual(drawn(35, "a large desktop")["order"], ["modal-close", "offer-product-search", "card", "cancel"])

    def test_focusing_the_last_card_brings_it_into_view(self):
        for window in ("a large desktop", "a short laptop window", "a tablet", "a phone"):
            with self.subTest(window=window):
                self.assertTrue(drawn(200, window)["lastReachable"])

    def test_the_chosen_card_shows_its_check(self):
        self.assertEqual(drawn(3, "a large desktop")["selectedCheckShown"], "block")

    def test_a_card_is_a_button_so_enter_and_space_choose_it(self):
        self.assertIn('<button\n    type="button"\n    class="selector-card"', CARD)
        self.assertIn("@click=\"$emit('choose')\"", CARD)
        self.assertIn('@choose="chooseRibbonPage(page)"', PICKER)

    def test_a_focused_card_has_a_ring(self):
        self.assertIn(".page-picker-grid .selector-card:focus-visible {\n  outline: 3px solid var(--accent);", PICKER_STYLES)


class ThePickerIsBuiltThatWayTests(unittest.TestCase):
    def test_the_page_that_is_measured_is_the_pickers_markup(self):
        page = PAGE.read_text(encoding="utf-8")
        for shared in ('class="modal-card offer-product-selector-modal page-picker-modal"', 'class="modal-card-header"',
                       'class="page-picker-search"', 'class="offer-product-search"', 'class="modal-footer"'):
            self.assertIn(shared, PICKER)
            self.assertIn(shared, page)
        self.assertIn('class="selector-grid page-picker-grid"', PICKER)
        self.assertIn('class="selector-grid page-picker-grid"', page)
        for part in ("selector-card-media", "selector-card-check", "selector-card-body", "selector-card-title",
                     "selector-card-initial"):
            self.assertIn(f'class="{part}"', CARD)
            self.assertIn(f'class="{part}"', page)
        self.assertIn('<link rel="stylesheet" href="../dashboard/src/styles.css">', page)
        self.assertNotIn("<style", page, "the real stylesheet and nothing beside it")

    def test_the_search_and_the_cards_are_the_dialogs_own_children(self):
        """The column only works if the scrolling grid is a direct child of the dialog."""
        order = [PICKER.index(mark) for mark in ('class="modal-card-header"', 'class="page-picker-search"',
                                                 'class="selector-grid page-picker-grid"', 'class="modal-footer"')]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("offer-product-selector-body", PICKER)

    def test_rows_cannot_shrink_and_only_the_grid_scrolls(self):
        self.assertIn(".page-picker-modal {\n  display: flex;\n  flex-direction: column;\n  overflow: hidden;\n}", PICKER_STYLES)
        grid = PICKER_STYLES.split("\n.selector-grid.page-picker-grid {", 1)[1].split("}", 1)[0]
        for rule in ("flex: 1 1 auto;", "min-height: 0;", "max-height: none;", "overflow-y: auto;",
                     "grid-template-columns: repeat(3, minmax(0, 1fr));", "grid-auto-rows: max-content;"):
            self.assertIn(rule, grid)
        self.assertIn(".page-picker-grid .selector-card-media {\n  aspect-ratio: 16 / 9;", PICKER_STYLES)

    def test_its_columns_outrank_the_rule_that_makes_every_selector_grid_one_column(self):
        self.assertIn("@media (max-width: 900px) {\n  .selector-grid.page-picker-grid {\n    grid-template-columns: repeat(2, minmax(0, 1fr));", PICKER_STYLES)
        self.assertIn("@media (max-width: 560px) {\n  .selector-grid.page-picker-grid {\n    grid-template-columns: minmax(0, 1fr);", PICKER_STYLES)

    def test_the_overlay_variant_is_gone_with_its_only_user(self):
        for source in (CARD.split("<template>", 1)[1], STYLES, PICKER, OFFERS):
            self.assertNotIn("has-overlay", source)
        self.assertNotIn("overlay:", CARD)
        self.assertNotRegex(PICKER, r"\n\s+overlay\n")

    def test_the_offers_picker_is_untouched(self):
        self.assertIn('class="selector-grid"', OFFERS)
        self.assertNotIn("page-picker", OFFERS)
        shared = STYLES.split("\n.selector-grid {", 1)[1].split("}", 1)[0]
        self.assertIn("max-height: 54rem;", shared)
        self.assertIn("grid-template-rows: 16rem auto;", STYLES.split("\n.selector-card {", 1)[1].split("}", 1)[0])

    def test_what_the_picker_lists_and_stores_is_unchanged(self):
        pages = LANDING.split("const ribbonPickerPages = computed(() => {", 1)[1].split("\n});", 1)[0]
        self.assertIn("return pages.value", pages)
        self.assertIn('.filter((p) => p.status === "published" && p.page_id !== builder.page_id)', pages)
        self.assertIn('.filter((p) => !term || (p.name || "").toLowerCase().includes(term));', pages)
        choose = LANDING.split("function chooseRibbonPage(page) {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("element.cta.page_id = page.page_id;", choose)
        self.assertIn("element.cta.target = pageUrl(page);", choose)
        self.assertIn("closeRibbonPagePicker();", choose)
        self.assertIn(':image="pageImage(page)"', PICKER)
        self.assertIn(':selected="ribbonPicker.element?.cta?.page_id === page.page_id"', PICKER)
        self.assertIn('v-model.trim="ribbonPicker.search"', PICKER)
        self.assertIn("There are no published pages to choose from.", PICKER)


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
