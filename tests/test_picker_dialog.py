"""One dialog for "choose from a grid of cards", used by the page picker and by the Offers item picker.

Author, signed in on DEV, 2026-12-22 (plans/WEBINAR_SALES.md §26.106, §26.115): first the page picker and
then the Offers item picker squeezed their cards to fit the dialog -- 46 items made every picture a strip
and cut the titles off. The two dialogs were the same grid written twice, and correcting one left the other
squeezing. They are one component now (dashboard/src/components/shared/PickerDialog.vue).

What is tested here is the REAL screens. tests/picker_harness.py builds dashboard/test-harness, which
mounts Offers.vue and LandingPages.vue as they ship against a local stand-in for the API, and headless
Chrome walks through them by clicking what is on the screen, in a frame of the stated size (a headless
window will not go narrower than 500px). A script that reads the same is not a screen that behaves the
same, so what a tenant can select, search, apply and cancel is exercised, not read.

Skipped where Chrome or the dashboard's node_modules are missing, as the Node tests are where Node is.
"""
import pathlib
import unittest

import picker_harness as harness

ROOT = pathlib.Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard" / "src"
DIALOG = (DASHBOARD / "components/shared/PickerDialog.vue").read_text(encoding="utf-8")
CARD = (DASHBOARD / "components/SelectorCard.vue").read_text(encoding="utf-8")
LANDING = (DASHBOARD / "components/LandingPages.vue").read_text(encoding="utf-8")
OFFERS = (DASHBOARD / "components/Offers.vue").read_text(encoding="utf-8")
STYLES = (DASHBOARD / "styles.css").read_text(encoding="utf-8")
DIALOG_SCRIPT = DIALOG.split("<script setup>", 1)[1]

WINDOWS = {"a large desktop": (1440, 900), "a small laptop": (1024, 700), "a tablet": (800, 700),
           "a phone": (390, 844), "a small phone": (320, 568)}
# Only where a long list is what matters: a short window and a tall one.
LONG_LIST_WINDOWS = {"a short laptop window": (1280, 600), "a tall desktop": (1440, 1200)}
COUNTS = (1, 3, 46, 200)
# The widest step differs (items four across, pages three); every narrower step is the same rule.
COLUMNS = {"offers": {"a large desktop": 4, "a small laptop": 3, "a tablet": 2, "a phone": 1, "a small phone": 1,
                      "a short laptop window": 4, "a tall desktop": 4},
           "pages": {"a large desktop": 3, "a small laptop": 3, "a tablet": 2, "a phone": 1, "a small phone": 1,
                     "a short laptop window": 3, "a tall desktop": 3}}
RATIO = {"offers": 1.0, "pages": 1.78}
# No card may be squeezed below this. The squeezed cards were 48px, and 4px on a phone; the smallest whole
# card (a 16:9 picture on a 320px phone, one line of title and its address) is 182px.
FLOOR = 170
ALL_SIZES = {**WINDOWS, **LONG_LIST_WINDOWS}
SCREENS = ("offers", "pages")


def layout_cases():
    cases = [(screen, count, window) for screen in SCREENS for count in COUNTS for window in WINDOWS]
    return cases + [(screen, 46, window) for screen in SCREENS for window in LONG_LIST_WINDOWS]


def drawn(screen, count, window):
    return harness.run(screen, f"{screen}-layout", f"n{count}", ALL_SIZES[window])


def tearDownModule():
    harness.close()


class TheDialogKnowsNothingAboutWhatIsChosenTests(unittest.TestCase):
    """By source, always: the component holds mechanics and no rule of either screen."""

    def test_it_reads_no_store_and_calls_no_api(self):
        for word in ("apiRequest", "useProductsStore", "useServicesStore", "pinia", "tenant", "StripeMode", "fetch("):
            self.assertNotIn(word, DIALOG_SCRIPT, word)
        imports = [line for line in DIALOG_SCRIPT.splitlines() if line.startswith("import ")]
        self.assertEqual(imports, ['import { nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";'])

    def test_it_has_no_selection_and_no_filter_of_its_own(self):
        self.assertIn('defineEmits(["close", "update:search"])', DIALOG_SCRIPT)
        for word in ("selected", "filter((", "multiple", "apply", "Set("):
            self.assertNotIn(word, DIALOG_SCRIPT.replace(".filter((el) => !el.disabled && el.getClientRects().length)", ""), word)

    def test_both_screens_use_it_and_neither_keeps_a_grid_of_its_own(self):
        for source in (LANDING, OFFERS):
            self.assertIn('import PickerDialog from "./shared/PickerDialog.vue";', source)
            self.assertEqual(source.count("<PickerDialog"), 1)
            self.assertNotIn('class="selector-grid"', source)
            self.assertNotIn("page-picker-grid", source)
        for gone in ("\n.selector-grid {", ".page-picker-modal", ".page-picker-grid", ".offer-product-selector-modal"):
            self.assertNotIn(gone, STYLES, gone)
        self.assertEqual(STYLES.count("\n.picker-dialog-grid {"), 1)

    def test_rows_cannot_shrink_and_only_the_grid_scrolls(self):
        grid = STYLES.split("\n.picker-dialog-grid {", 1)[1].split("}", 1)[0]
        for rule in ("grid-auto-rows: max-content;", "overflow-y: auto;", "min-height: 0;", "flex: 1 1 auto;"):
            self.assertIn(rule, grid)
        frame = STYLES.split("\n.picker-dialog {", 1)[1].split("}", 1)[0]
        self.assertIn("overflow: hidden;", frame)
        self.assertIn("flex-direction: column;", frame)
        self.assertNotIn("max-height", grid)

    def test_what_each_screen_passes_is_its_own(self):
        page = LANDING.split("<PickerDialog", 1)[1].split("</PickerDialog>", 1)[0]
        self.assertIn('v-model:search="ribbonPicker.search"', page)
        self.assertIn(':empty="!ribbonPickerPages.length"', page)
        self.assertIn('v-for="page in ribbonPickerPages"', page)
        self.assertIn(':image="pageImage(page)"', page)
        self.assertIn(':selected="ribbonPicker.element?.cta?.page_id === page.page_id"', page)
        self.assertIn('@choose="chooseRibbonPage(page)"', page)
        self.assertIn('@close="closeRibbonPagePicker"', page)
        self.assertNotIn("media-ratio", page)       # the default, 16:9
        self.assertNotIn(":columns", page)          # the default, three
        item = OFFERS.split("<PickerDialog", 1)[1].split("</PickerDialog>", 1)[0]
        self.assertIn('v-model:search="productSearch"', item)
        self.assertIn('media-ratio="1 / 1"', item)
        self.assertIn(':columns="4"', item)
        self.assertIn('v-for="product in selectorItems"', item)
        self.assertIn(':selected="draftSelectedProductIds.has(productId(product))"', item)
        self.assertIn(':disabled="isIncompatibleDraftProduct(product)"', item)
        self.assertIn('@choose="toggleDraftProduct(productId(product))"', item)
        self.assertIn('@click="applyProductSelection"', item)
        self.assertIn('@close="closeProductSelector"', item)

    def test_the_rules_of_each_screen_are_where_they_were(self):
        pages = LANDING.split("const ribbonPickerPages = computed(() => {", 1)[1].split("\n});", 1)[0]
        self.assertIn('.filter((p) => p.status === "published" && p.page_id !== builder.page_id)', pages)
        self.assertIn('.filter((p) => !term || (p.name || "").toLowerCase().includes(term));', pages)
        choose = LANDING.split("function chooseRibbonPage(page) {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("element.cta.page_id = page.page_id;", choose)
        self.assertIn("element.cta.target = pageUrl(page);", choose)
        self.assertIn("closeRibbonPagePicker();", choose)
        for name in ("function isIncompatibleDraftProduct(product) {", "function draftJoinProblem(product) {",
                     "function toggleDraftProduct(", "function applyProductSelection(", "async function openProductSelector() {"):
            self.assertIn(name, OFFERS, name)

    def test_the_coupon_picker_is_left_as_it_was(self):
        self.assertIn('<section class="modal-card coupon-selector-modal" role="dialog" aria-modal="true" aria-labelledby="couponSelectorTitle">', OFFERS)
        self.assertIn('<input v-model.trim="couponSearch" class="offer-product-search" type="search" placeholder="Search coupons..." />', OFFERS)
        for rule in ("\n.offer-product-selector-body {", "\n.coupon-selector-modal {", "\n.offer-product-search {"):
            self.assertIn(rule, STYLES, rule)

    def test_the_harness_is_not_in_the_dashboard_that_is_deployed(self):
        package = (ROOT / "dashboard/package.json").read_text(encoding="utf-8")
        self.assertNotIn("test-harness", package)
        self.assertNotIn("test-harness", (ROOT / "dashboard/vite.config.js").read_text(encoding="utf-8"))
        self.assertNotIn("test-harness", (ROOT / "dashboard/index.html").read_text(encoding="utf-8"))
        for source in DASHBOARD.rglob("*"):
            if source.suffix in (".js", ".vue"):
                self.assertNotIn("test-harness", source.read_text(encoding="utf-8"), source.name)


@unittest.skipUnless(harness.READY, harness.WHY_NOT)
class ChoosingItemsForAnOfferTests(unittest.TestCase):
    """The Offers screen itself: several items, a draft that Apply commits and everything else discards."""

    @classmethod
    def setUpClass(cls):
        harness.prewarm([("offers", "offers-select", "n46", size) for size in ((1440, 900), (390, 844))]
                        + [("offers", "offers-states", fixture, (1440, 900)) for fixture in ("slow", "error", "empty")])
        cls.walks = {"desktop": harness.run("offers", "offers-select", "n46", (1440, 900)),
                     "phone": harness.run("offers", "offers-select", "n46", (390, 844))}

    def each(self):
        for name, walk in self.walks.items():
            with self.subTest(window=name):
                self.assertEqual(walk["errors"], [])
                yield walk

    def test_nothing_is_chosen_in_a_new_offer(self):
        for walk in self.each():
            self.assertEqual(walk["pressedAtStart"], [])

    def test_several_items_can_be_chosen_and_the_button_counts_them(self):
        for walk in self.each():
            self.assertEqual(walk["afterTwo"]["pressed"], ["Item 1", "Item 2"])
            self.assertEqual(walk["afterTwo"]["button"], "2 selected")
            self.assertEqual(walk["checks"], {"chosen": True, "other": False})

    def test_a_card_toggles(self):
        for walk in self.each():
            self.assertEqual(walk["afterDeselect"], ["Item 1"])
            self.assertEqual(walk["afterSearch"], ["Item 1", "Item 2"])

    def test_an_item_that_cannot_be_combined_is_shown_unavailable_and_cannot_be_chosen(self):
        """Seven of the 46 are lead-generation products; with a transaction item chosen none can join."""
        for walk in self.each():
            self.assertEqual(walk["afterTwo"]["unavailable"], 7)
            cannot = walk["incompatible"]
            self.assertEqual(cannot["name"], "Item 3")
            self.assertEqual(cannot["badge"], "Lead generation")
            self.assertTrue(cannot["faded"])
            self.assertEqual(cannot["cursor"], "not-allowed")
            self.assertEqual(walk["afterIncompatible"], {"pressed": ["Item 1", "Item 2"], "button": "2 selected"})

    def test_an_unavailable_item_says_why_and_can_still_be_reached(self):
        """`aria-disabled`, not `disabled`: a disabled button is skipped by Tab and announced by nobody."""
        for walk in self.each():
            cannot = walk["incompatible"]
            self.assertFalse(cannot["nativelyDisabled"])
            self.assertTrue(cannot["focusable"])
            self.assertEqual(cannot["says"], "Cannot be combined with the items already selected")
            self.assertEqual(cannot["tooltip"], "Cannot be combined with the items already selected")

    def test_searching_narrows_what_is_shown_and_never_what_is_chosen(self):
        for walk in self.each():
            self.assertEqual(walk["searching"]["shown"], ["Item 5"])
            self.assertEqual(walk["searching"]["pressedShown"], [])        # both chosen cards are hidden
            self.assertEqual(walk["searching"]["button"], "2 selected")    # and both are still chosen
            self.assertEqual(walk["searchingNothing"], {"cards": 0, "empty": "No items found.", "button": "2 selected"})

    def test_a_space_can_be_typed_in_the_search_and_the_screen_gets_it_trimmed(self):
        for walk in self.each():
            self.assertEqual(walk["searchWithSpaces"], {"field": " Item 12 ", "shown": ["Item 12"]})

    def test_apply_keeps_the_items_a_search_was_hiding(self):
        for walk in self.each():
            self.assertEqual(walk["applied"]["chips"], ["Item 1", "Item 2"])

    def test_reopening_starts_from_what_was_applied_with_an_empty_search(self):
        for walk in self.each():
            self.assertEqual(walk["reopened"], {"pressed": ["Item 1", "Item 2"], "search": "", "focus": "Search items..."})

    def test_escape_cancel_and_the_close_button_each_discard_the_draft(self):
        for walk in self.each():
            self.assertEqual(walk["beforeEscape"], ["Item 1", "Item 2", "Item 6"])
            self.assertEqual(walk["afterEscape"]["chips"], ["Item 1", "Item 2"])
            self.assertEqual(walk["reopenedAgain"], ["Item 1", "Item 2"])   # the discarded third is not remembered
            self.assertEqual(walk["afterCancel"]["chips"], ["Item 1", "Item 2"])
            self.assertEqual(walk["afterClose"]["chips"], ["Item 1", "Item 2"])

    def test_escape_closes_the_picker_and_not_the_offer_under_it(self):
        for walk in self.each():
            self.assertTrue(walk["afterEscape"]["offerFormStillOpen"])

    def test_focus_goes_into_the_dialog_and_comes_back_to_the_button_that_opened_it(self):
        for walk in self.each():
            self.assertEqual(walk["focusOnOpen"], "Search items...")
            for step in ("applied", "afterEscape", "afterCancel", "afterClose"):
                self.assertEqual(walk[step]["focus"], "Select Items Visually", step)

    def test_an_offer_can_be_emptied_on_purpose(self):
        for walk in self.each():
            self.assertEqual(walk["emptied"], {"pressed": [], "button": "Apply Selection"})
            self.assertEqual(walk["afterEmptied"], {"chips": [], "none": True})

    def test_nothing_is_saved_by_choosing(self):
        """Apply puts the items on the offer FORM. Nothing is written until the offer is saved."""
        for walk in self.each():
            pass
        # The harness's server is shared by every file that uses it, so this reads the walks made here
        # (their fixture is in the address), not whatever another file's walk sent.
        self.assertEqual(harness.writes("n46"), [])

    def test_every_request_carries_the_tenant_and_the_mode(self):
        """The dialog sends nothing; the screens' own loads are as scoped as they were."""
        own = [call for call in harness.calls() if call[2] in ("products", "services", "offers", "pages")]
        self.assertTrue(own)
        for call in own:
            self.assertIn("tenant_id=tenant_harness", call[3], call)
            self.assertIn("mode=test", call[3], call)

    def test_while_the_catalogue_loads_the_dialog_says_so(self):
        """Even when the services have already arrived: nothing is drawn until the products have."""
        walk = harness.run("offers", "offers-states", "slow", (1440, 900))
        for moment in ("first", "meanwhile"):
            self.assertEqual(walk[moment]["empty"], "Loading products...", moment)
            self.assertEqual(walk[moment]["cards"], 0, moment)
            self.assertEqual(walk[moment]["footerButtons"], ["Cancel", "Apply Selection"])
        self.assertEqual(walk["later"]["cards"], 4)          # three products and the service
        self.assertIsNone(walk["later"]["empty"])
        self.assertEqual(walk["later"]["measured"][3]["name"], "A Service")

    def test_a_catalogue_that_cannot_be_read_says_so_once_and_draws_no_empty_box(self):
        walk = harness.run("offers", "offers-states", "error", (1440, 900))
        self.assertEqual(walk["later"]["status"], "The catalogue could not be read.")
        self.assertTrue(walk["later"]["statusInView"])
        self.assertEqual(walk["later"]["cards"], 0)
        self.assertFalse(walk["later"]["emptyShown"])
        self.assertTrue(walk["later"]["footerInView"])

    def test_an_empty_catalogue_says_there_is_nothing(self):
        walk = harness.run("offers", "offers-states", "empty", (1440, 900))
        self.assertEqual(walk["later"]["empty"], "No items found.")
        self.assertTrue(walk["later"]["emptyShown"])
        self.assertEqual(walk["later"]["status"], "")


MIXED = ("An offer cannot mix transaction items with lead generation items. A registration offer can include a paid "
         "product only when that product has an After registering price.")
WHY = "Cannot be combined with the items already selected"
MIX_WALKS = ("mix-transaction-then-lead", "mix-lead-then-transaction", "mix-exception", "mix-compatible", "mix-stored")


@unittest.skipUnless(harness.READY, harness.WHY_NOT)
class WhatMayShareAnOfferTests(unittest.TestCase):
    """The mixing rule reads EVERYTHING chosen, not only what a search is showing.

    Found while the pickers were being joined (plans/WEBINAR_SALES.md §26.116) and corrected in §26.117:
    with a paid item chosen and then hidden by a search, a registration was offered, accepted and applied
    beside it. The rule: items of one kind; or a registration with paid products that carry an "After
    registering" price. It is asked when a card is drawn, when it is clicked and again on Apply, over the
    complete list each time. The search decides only what is shown.

    The stand-in catalogue: 46 items, of which Item 3, 10, 17, 24, 31, 38 and 45 are lead generation and
    Item 4 is paid with an After registering price; and one service. Desktop and phone.
    """

    @classmethod
    def setUpClass(cls):
        sizes = {"desktop": (1440, 900), "phone": (390, 844)}
        harness.prewarm([("offers", walk, "mix", size) for walk in MIX_WALKS for size in sizes.values()])
        cls.walks = {walk: {name: harness.run("offers", walk, "mix", size) for name, size in sizes.items()} for walk in MIX_WALKS}

    def each(self, walk):
        for name, seen in self.walks[walk].items():
            with self.subTest(window=name):
                self.assertEqual(seen["errors"], [])
                yield seen

    # -- a paid item chosen, then a search for a registration ------------------------------------------

    def test_a_registration_found_by_search_is_still_unavailable_beside_a_hidden_paid_item(self):
        for seen in self.each("mix-transaction-then-lead"):
            self.assertEqual(seen["chosen"], {"pressed": ["Item 1"], "unavailable": 7, "button": "1 selected", "status": ""})
            self.assertEqual(seen["searching"]["shown"][0], "Item 3")
            self.assertEqual(seen["searching"]["pressed"], [])             # Item 1 is hidden by the search
            self.assertFalse(seen["searching"]["item3"])
            self.assertEqual(seen["searching"]["says"], WHY)
            self.assertEqual(seen["searching"]["unavailable"], 3)          # Item 3, 31 and 38, of the eleven shown

    def test_clicking_it_chooses_nothing_and_says_why(self):
        # It used to do nothing at all: the reason was a tooltip, and a tooltip needs a mouse and patience.
        for seen in self.each("mix-transaction-then-lead"):
            self.assertEqual(seen["afterClick"], {"pressed": [], "unavailable": 3, "button": "1 selected", "status": MIXED})

    def test_clearing_the_search_shows_the_same_selection_and_the_same_rule(self):
        for seen in self.each("mix-transaction-then-lead"):
            self.assertEqual({**seen["cleared"], "status": ""}, seen["chosen"])
            self.assertEqual(seen["cleared"]["status"], MIXED)      # what was said stays until something changes

    def test_apply_under_that_search_keeps_only_the_paid_item(self):
        for seen in self.each("mix-transaction-then-lead"):
            self.assertEqual(seen["applied"], ["Item 1"])

    # -- a registration chosen, then a search for a paid item ------------------------------------------

    def test_with_a_registration_chosen_paid_items_and_services_are_unavailable_and_registrations_are_not(self):
        """39 = the 38 paid items without an After registering price, and the service."""
        for seen in self.each("mix-lead-then-transaction"):
            self.assertEqual(seen["chosen"], {"pressed": ["Item 3"], "unavailable": 39, "button": "1 selected", "status": "",
                                              "lead": True, "paid": False, "service": False})

    def test_a_paid_item_found_by_search_is_still_unavailable_beside_a_hidden_registration(self):
        for seen in self.each("mix-lead-then-transaction"):
            self.assertEqual(seen["searching"], {"pressed": [], "unavailable": 1, "button": "1 selected", "status": "", "item5": False})
            self.assertEqual(seen["afterClick"], {"pressed": [], "unavailable": 1, "button": "1 selected", "status": MIXED})

    def test_several_chosen_items_all_hidden_still_decide(self):
        """Item 3 and Item 17 chosen and hidden; the search shows Item 2 and Item 20 to 29."""
        for seen in self.each("mix-lead-then-transaction"):
            self.assertEqual(seen["manyHidden"], {"pressed": [], "unavailable": 10, "button": "2 selected", "status": "",
                                                  "shown": 11, "lead": True})
            # The paid Item 2 is refused; the registration Item 24 joins.
            self.assertEqual(seen["manyHiddenAfter"], {"pressed": ["Item 24"], "unavailable": 10, "button": "3 selected", "status": ""})
            self.assertEqual(seen["cleared"], {"pressed": ["Item 3", "Item 17", "Item 24"], "unavailable": 39, "button": "3 selected", "status": ""})

    def test_taking_the_last_registration_out_makes_paid_items_available_again(self):
        for seen in self.each("mix-lead-then-transaction"):
            self.assertEqual(seen["oneLeft"], {"pressed": [], "unavailable": 9, "button": "1 selected", "status": "", "item1": False})
            self.assertEqual(seen["noneLeft"], {"pressed": [], "unavailable": 0, "button": "Apply Selection", "status": ""})
            self.assertEqual(seen["paidNow"], {"pressed": ["Item 1"], "unavailable": 7, "button": "1 selected", "status": "", "lead": False})

    def test_escape_under_a_search_puts_nothing_on_the_offer(self):
        for seen in self.each("mix-lead-then-transaction"):
            self.assertEqual(seen["afterEscape"], [])
            self.assertEqual(seen["reopened"], {"pressed": [], "unavailable": 0, "button": "Apply Selection", "status": ""})

    # -- the one allowed mixture -------------------------------------------------------------------------

    def test_a_registration_may_take_the_paid_product_that_has_an_after_registering_price(self):
        """Apply always accepted this pair; the cards refused it, so it could only be built through the
        search that hid the rule. The cards ask Apply's question now."""
        for seen in self.each("mix-exception"):
            self.assertEqual(seen["withRegistration"], {"addOn": True, "paid": False})
            self.assertEqual(seen["both"], {"pressed": ["Item 3", "Item 4"], "unavailable": 39, "button": "2 selected", "status": "",
                                            "paid": False, "lead": True, "service": False})

    def test_an_ordinary_paid_item_still_cannot_join_them_hidden_or_not(self):
        for seen in self.each("mix-exception"):
            self.assertEqual(seen["hidden"], {"pressed": [], "unavailable": 1, "button": "2 selected", "status": MIXED, "paid": False})
            self.assertEqual(seen["applied"], ["Item 3", "Item 4"])
            self.assertEqual(seen["reopened"], {"pressed": ["Item 3", "Item 4"], "unavailable": 39, "button": "2 selected", "status": ""})

    def test_alone_that_product_is_an_ordinary_paid_item(self):
        for seen in self.each("mix-exception"):
            self.assertEqual(seen["addOnAlone"], {"pressed": ["Item 4"], "unavailable": 0, "button": "1 selected", "status": "",
                                                  "lead": True, "paid": True})
            # Beside another paid item it is a paid offer, and a registration cannot join ...
            self.assertEqual(seen["withPaid"], {"pressed": ["Item 1", "Item 4"], "unavailable": 7, "button": "2 selected", "status": "", "lead": False})
            # ... and beside a registration it is the registration's add-on, and a paid item cannot.
            self.assertEqual(seen["withLead"], {"pressed": ["Item 4", "Item 17"], "unavailable": 39, "button": "2 selected", "status": "", "paid": False})

    def test_cancel_keeps_what_was_applied(self):
        for seen in self.each("mix-exception"):
            self.assertEqual(seen["afterCancel"], ["Item 3", "Item 4"])

    # -- what was always allowed -------------------------------------------------------------------------

    def test_paid_items_and_a_service_together(self):
        for seen in self.each("mix-compatible"):
            self.assertEqual(seen["paid"], {"pressed": ["Item 1", "Item 2", "Item 4", "A Service"], "unavailable": 7, "button": "4 selected", "status": ""})
            self.assertEqual(seen["paidApplied"], ["Item 1", "Item 2", "Item 4", "A Service"])

    def test_several_registrations_together(self):
        for seen in self.each("mix-compatible"):
            self.assertEqual(seen["emptied"], {"pressed": [], "unavailable": 0, "button": "Apply Selection", "status": ""})
            self.assertEqual(seen["leads"], {"pressed": ["Item 3", "Item 17", "Item 45"], "unavailable": 39, "button": "3 selected", "status": ""})
            self.assertEqual(seen["leadsApplied"], ["Item 3", "Item 17", "Item 45"])

    # -- Apply is the last word --------------------------------------------------------------------------

    def test_apply_refuses_a_stored_mixture_and_says_why(self):
        """An offer that already holds two paid items beside a registration: no card let it in today, and
        Apply does not take the cards' word for it."""
        for seen in self.each("mix-stored"):
            self.assertEqual(seen["opened"], {"pressed": ["Item 1", "Item 2", "Item 3"], "unavailable": 44, "button": "3 selected", "status": ""})
            self.assertTrue(seen["refused"]["open"])
            self.assertEqual(seen["refused"]["status"], MIXED)
            self.assertEqual(seen["refused"]["chips"], ["Item 1", "Item 2", "Item 3"])

    def test_apply_refuses_it_while_a_search_hides_every_chosen_item(self):
        for seen in self.each("mix-stored"):
            self.assertEqual(seen["refusedWhileHidden"], {"open": True, "pressed": [], "unavailable": 1, "button": "3 selected", "status": MIXED})

    def test_the_refusal_stays_while_what_is_left_is_still_a_mixture(self):
        """A notice is withdrawn by its cause going, not by any click."""
        for seen in self.each("mix-stored"):
            self.assertEqual(seen["stillMixed"], {"pressed": ["Item 1", "Item 3"], "unavailable": 45, "button": "2 selected", "status": MIXED})

    def test_taking_the_registration_out_withdraws_the_refusal_and_apply_goes_through(self):
        for seen in self.each("mix-stored"):
            self.assertEqual(seen["repaired"], {"pressed": ["Item 1"], "unavailable": 7, "button": "1 selected", "status": ""})
            self.assertEqual(seen["applied"], ["Item 1"])

    # -- where the rule lives ----------------------------------------------------------------------------

    def test_the_rule_is_the_offers_screens_and_never_reads_the_searched_list(self):
        script = OFFERS.split("<script setup>", 1)[1]
        # The searched list is defined once and drawn once; nothing in the script decides from it.
        self.assertEqual(script.count("selectorItems.value"), 0)
        self.assertEqual(script.count("const selectorItems = computed(() => {\n  const items = allSelectorItems.value;"), 1)
        # The rule itself is a composable, so the server's cases can be run against it
        # (tests/test_offer_compatibility.py); the screen imports it and defines no second one.
        self.assertIn('} from "../composables/offerCompatibility";', script)
        for own in ("function selectionIsCompatible(", "function selectionProblem(", "function joinProblem(",
                    "function isRegistrationAddOn(", "function isUnpricedService(", "function productIntentFor("):
            self.assertNotIn(own, script, own)
        # A card asks of everything chosen plus itself; Apply asks of everything chosen.
        self.assertIn("return joinProblem(draftSelectedItems.value, product);", script)
        self.assertIn("const draftSelectedItems = computed(() => allSelectorItems.value.filter((item) => draftSelectedProductIds.value.has(productId(item))));", script)
        apply = script.split("function applyProductSelection() {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("const problem = selectionProblem(draftSelectedItems.value);", apply)
        self.assertLess(apply.index("if (problem) {"), apply.index("selectedProductIds.value ="))
        for word in ("Intent", "Compatible", "lead_gen", "RegistrationAddOn"):
            self.assertNotIn(word, DIALOG, word)


@unittest.skipUnless(harness.READY, harness.WHY_NOT)
class ChoosingAPageToPromoteTests(unittest.TestCase):
    """The Landing Pages editor itself: one page, chosen at once."""

    @classmethod
    def setUpClass(cls):
        harness.prewarm([("pages", "pages-select", "n46", size) for size in ((1440, 900), (390, 844))]
                        + [("pages", "pages-layout", fixture, (1440, 900)) for fixture in ("marks", "empty")])
        cls.walks = {"desktop": harness.run("pages", "pages-select", "n46", (1440, 900)),
                     "phone": harness.run("pages", "pages-select", "n46", (390, 844))}

    def each(self):
        for name, walk in self.walks.items():
            with self.subTest(window=name):
                self.assertEqual(walk["errors"], [])
                yield walk

    def test_only_published_pages_are_listed_and_never_the_page_being_edited(self):
        """The stand-in API returns 46 published pages, two drafts and the page being edited."""
        for walk in self.each():
            self.assertEqual(walk["listed"], {"count": 46, "drafts": 0, "self": False})
            self.assertEqual(walk["pressedAtStart"], [])

    def test_searching_filters_by_name(self):
        for walk in self.each():
            self.assertEqual(walk["searching"], ["Page 7"])

    def test_escape_chooses_nothing(self):
        for walk in self.each():
            self.assertEqual(walk["afterEscape"], {"chosen": "", "focus": "Choose a page", "openerText": "Choose a page"})

    def test_one_click_chooses_the_page_and_closes_the_dialog(self):
        for walk in self.each():
            self.assertEqual(walk["afterChoice"]["chosen"], "Page 3")

    def test_focus_goes_to_the_search_and_comes_back_to_the_button(self):
        for walk in self.each():
            self.assertEqual(walk["focusOnOpen"], "Search pages")
            self.assertEqual(walk["afterChoice"]["focus"], "Change")    # the same button, relabelled by the choice

    def test_the_chosen_page_carries_the_check_and_cancel_keeps_it(self):
        for walk in self.each():
            self.assertEqual(walk["reopened"], ["Page 3"])
            self.assertEqual(walk["afterCancel"], "Page 3")

    def test_a_page_with_an_offer_shows_its_hero_and_a_storefront_its_logo(self):
        """Amazing Gifts Ideas: an offer page that also lists products showed the store's house."""
        seen = {card["name"]: card for card in harness.run("pages", "pages-layout", "marks", (1440, 900))["measured"]}
        self.assertEqual(seen["Amazing Gifts Ideas"]["picture"], "/img/landscape.svg")
        self.assertEqual(seen["Amazing Gifts Ideas"]["natural"], 1.78)
        self.assertEqual(seen["Amazing Gifts Ideas"]["trailing"], "/amazing-gifts")
        self.assertEqual(seen["The Store"]["picture"], "/img/square.svg")
        self.assertTrue(all(card["drawnInsideBox"] and card["fit"] == "contain" for card in seen.values()))

    def test_with_no_published_page_it_says_so(self):
        walk = harness.run("pages", "pages-layout", "empty", (1440, 900))
        self.assertEqual(walk["cards"], 0)
        self.assertEqual(walk["empty"], "There are no published pages to choose from. Publish another landing page and it will appear here.")
        self.assertEqual(walk["footerButtons"], ["Cancel"])


@unittest.skipUnless(harness.READY, harness.WHY_NOT)
class TheKeyboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.walk = harness.run("offers", "offers-keyboard", "n46", (1440, 900))

    def test_tab_goes_close_search_the_cards_in_order_then_the_footer(self):
        self.assertEqual(self.walk["order"], ["Close item selector", "Search items...", "card", "Cancel", "Apply Selection"])

    def test_tab_from_the_last_control_returns_to_the_first_and_back(self):
        self.assertEqual(self.walk["tabFromLast"], "Close item selector")
        self.assertEqual(self.walk["shiftTabFromFirst"], "Apply Selection")

    def test_in_between_tab_is_the_browsers_own(self):
        self.assertTrue(self.walk["tabInMiddleLeftAlone"])

    def test_a_card_is_a_button_that_says_whether_it_is_chosen(self):
        self.assertTrue(self.walk["cardsAreButtons"])
        self.assertTrue(self.walk["pressedSaid"])
        self.assertIn(""":aria-pressed="selected ? 'true' : 'false'\"""", CARD)
        self.assertIn(""":aria-disabled="disabled ? 'true' : undefined\"""", CARD)
        # A card that cannot be chosen never chooses; a click on it is reported as refused, so the screen
        # can say why.
        self.assertIn('emit(props.disabled ? "refused" : "choose");', CARD)

    def test_focusing_the_last_of_46_cards_brings_it_into_view_with_a_ring(self):
        self.assertTrue(self.walk["lastCardReachable"])
        self.assertEqual(self.walk["focusRing"], "solid")

    def test_escape_from_a_card_discards_what_was_chosen(self):
        self.assertEqual(self.walk["afterEscape"], {"chips": [], "focus": "Select Items Visually"})

    def test_a_click_outside_the_dialog_closes_it_and_keeps_nothing(self):
        self.assertEqual(self.walk["backdrop"], {"closed": True, "chips": []})
        self.assertEqual(self.walk["afterBackdrop"], [])

    def test_the_dialog_is_named_and_modal(self):
        for screen in SCREENS:
            seen = drawn(screen, 3, "a large desktop")
            self.assertTrue(seen["labelledBy"])
            self.assertEqual(seen["modal"], "true")


@unittest.skipUnless(harness.READY, harness.WHY_NOT)
class TheCardsAreNeverSqueezedTests(unittest.TestCase):
    """Both screens, 1, 3, 46 and 200 cards, five window sizes."""

    @classmethod
    def setUpClass(cls):
        harness.prewarm([(screen, f"{screen}-layout", f"n{count}", ALL_SIZES[window]) for screen, count, window in layout_cases()])

    def each(self, cases=None):
        for screen, count, window in cases or layout_cases():
            with self.subTest(screen=screen, cards=count, window=window):
                seen = drawn(screen, count, window)
                self.assertEqual(seen["errors"], [])
                self.assertEqual(seen["cards"], count)
                yield screen, count, window, seen

    def test_no_card_is_shorter_than_a_whole_card(self):
        for _screen, _count, _window, seen in self.each():
            self.assertGreaterEqual(min(card["h"] for card in seen["measured"]), FLOOR)

    def test_a_card_is_as_tall_with_two_hundred_as_with_one(self):
        for screen in SCREENS:
            for window in WINDOWS:
                with self.subTest(screen=screen, window=window):
                    one = drawn(screen, 1, window)["measured"][0]["h"]
                    for count in (46, 200):
                        heights = {card["h"] for card in drawn(screen, count, window)["measured"]}
                        # A row whose title runs to two lines is one line taller; nothing is shorter.
                        self.assertGreaterEqual(min(heights), one)
                        self.assertLessEqual(max(heights), one + 22)

    def test_the_picture_box_is_square_for_items_and_sixteen_by_nine_for_pages(self):
        for screen, _count, _window, seen in self.each():
            self.assertEqual({card["mediaRatio"] for card in seen["measured"]}, {RATIO[screen]})

    def test_a_picture_is_shown_whole_in_its_own_proportions(self):
        """Portrait, landscape and square pictures in every list: none cropped, none stretched."""
        for _screen, count, _window, seen in self.each():
            pictures = [card for card in seen["measured"] if "fit" in card]
            for card in pictures:
                self.assertEqual(card["fit"], "contain")
                self.assertTrue(card["drawnInsideBox"] and card["imgFillsBox"])
            if count >= 46:
                self.assertEqual({card["natural"] for card in pictures}, {0.67, 1.78, 1})

    def test_an_item_without_a_picture_shows_its_placeholder_in_the_same_box(self):
        for _screen, count, _window, seen in self.each():
            if count >= 46:
                blanks = [card for card in seen["measured"] if card["placeholder"]]
                self.assertEqual(len(blanks), count // 4)
                self.assertEqual({card["h"] for card in blanks} - {card["h"] for card in seen["measured"] if not card["placeholder"]}, set())

    def test_the_title_and_its_line_are_whole_under_the_picture(self):
        for _screen, _count, _window, seen in self.each():
            for card in seen["measured"]:
                self.assertTrue(card["titleShown"] and card["titleBelowPicture"] and card["trailingShown"] and card["insideDialog"], card["name"])

    def test_a_long_title_takes_two_lines_and_no_more(self):
        for _screen, count, _window, seen in self.each():
            lines = [card["titleLines"] for card in seen["measured"]]
            self.assertLessEqual(max(lines), 2)
            if count >= 46:
                self.assertEqual(max(lines), 2)

    def test_an_item_shows_its_price_and_its_kind_and_a_page_its_address(self):
        for screen, count, _window, seen in self.each():
            first = seen["measured"][0]
            if screen == "offers":
                self.assertEqual(first["trailing"], "$10.25")
                self.assertEqual(first["badge"], "Transaction")
                if count >= 3:
                    self.assertEqual(seen["measured"][2]["badge"], "Lead generation")
            else:
                self.assertEqual(first["trailing"], "/page-1")
                self.assertEqual(first["badge"], "")

    def test_the_columns(self):
        """Four across for items and three for pages where there is room; then two; then one."""
        for screen, count, window, seen in self.each():
            self.assertEqual(seen["columns"], min(count, COLUMNS[screen][window]))

    def test_a_single_card_does_not_stretch_across_the_dialog(self):
        for screen in SCREENS:
            seen = drawn(screen, 1, "a large desktop")
            self.assertLess(seen["measured"][0]["w"], seen["dialog"]["w"] / 2.5)


@unittest.skipUnless(harness.READY, harness.WHY_NOT)
class OnlyTheCardsScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.prewarm([(screen, f"{screen}-layout", f"n{count}", ALL_SIZES[window]) for screen, count, window in layout_cases()])

    def each(self):
        for screen, count, window in layout_cases():
            with self.subTest(screen=screen, cards=count, window=window):
                yield screen, count, window, drawn(screen, count, window)

    def test_the_heading_the_search_and_the_footer_are_always_in_view(self):
        for _screen, _count, _window, seen in self.each():
            self.assertTrue(seen["headerInView"] and seen["searchInView"] and seen["footerInView"])

    def test_the_dialog_and_the_page_never_scroll(self):
        for _screen, _count, window, seen in self.each():
            self.assertFalse(seen["dialogScrolls"])
            self.assertFalse(seen["pageScrollsSideways"])
            self.assertLessEqual(seen["dialog"]["w"], ALL_SIZES[window][0])
            self.assertLessEqual(seen["dialog"]["h"], ALL_SIZES[window][1])

    def test_a_long_list_scrolls_inside_the_grid(self):
        for _screen, count, _window, seen in self.each():
            self.assertEqual(seen["gridOverflow"], "auto")
            self.assertTrue(seen["gridInsideDialog"])
            if count >= 46:
                self.assertTrue(seen["gridScrolls"])

    def test_a_long_list_uses_the_height_the_window_has(self):
        """No fixed ceiling: the squeezed grid stopped at 54rem however tall the window was."""
        for screen in SCREENS:
            for window in LONG_LIST_WINDOWS:
                with self.subTest(screen=screen, window=window):
                    self.assertEqual(round(drawn(screen, 46, window)["dialog"]["h"]), ALL_SIZES[window][1] - 48)

    def test_a_short_list_is_only_as_tall_as_it_needs(self):
        for screen in SCREENS:
            self.assertLess(drawn(screen, 3, "a large desktop")["dialog"]["h"], 600)
            self.assertFalse(drawn(screen, 3, "a large desktop")["gridScrolls"])


if __name__ == "__main__":
    unittest.main()
