"""Sent to Landing Pages FOR a page, the tenant arrives in that page's editor.

Author, signed in on DEV, 2026-12-21 (plans/WEBINAR_SALES.md §26.95): the webinar builder's "Open the Landing
Page editor" opened the Landing Pages LIST, and the page had to be found by hand. The builder had always sent
`{ pageId }`; the Landing Pages screen never read it. Nor did it for the webinar overview's "Open editor" or
the product screen's hand-off after "Build with AI" makes a page.

The reading is dashboard/src/composables/pageHandoff.js, run here in Node against the shell's own
`navigateTo` / `takeViewIntent`, cut from App.vue. The wiring is pinned by source, as Collections' is.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
DASHBOARD = ROOT / "dashboard" / "src"
APP = (DASHBOARD / "App.vue").read_text(encoding="utf-8")
LANDING = (DASHBOARD / "components/LandingPages.vue").read_text(encoding="utf-8")
HANDOFF = (DASHBOARD / "composables/pageHandoff.js").read_text(encoding="utf-8")
BUILDER = (DASHBOARD / "components/events/WebinarBuilder.vue").read_text(encoding="utf-8")
STEP_PAGE = (DASHBOARD / "components/events/builder/StepPage.vue").read_text(encoding="utf-8")
MANAGE = (DASHBOARD / "components/events/WebinarManage.vue").read_text(encoding="utf-8")
PRODUCTS = (DASHBOARD / "components/Products.vue").read_text(encoding="utf-8")
PAGES_HANDLER = (ROOT / "src/handlers/pages.py").read_text(encoding="utf-8")
DOCUMENTS = (ROOT / "src/stripe_link/repositories/documents.py").read_text(encoding="utf-8")

SHELL = {
    "navigateTo": re.search(r'provide\("navigateTo", (.+)\);\n', APP).group(1),
    "takeViewIntent": re.search(r'provide\("takeViewIntent", (.+)\);\n', APP).group(1),
}
MOUNTED = LANDING.split("onMounted(() => {\n  const listed = loadPages();", 1)[1].split("\n});", 1)[0]
LOAD_PAGES = LANDING.split("async function loadPages() {", 1)[1].split("\n}\n", 1)[0]

WEBINAR_PAGE = {"page_id": "page_webinar", "name": "Webinar", "status": "draft"}
PAGES = [{"page_id": "page_one", "name": "One"}, WEBINAR_PAGE, {"page_id": "page_three", "name": "Three"}]
SENT = {"navigate": ["landingPages", {"pageId": "page_webinar"}]}


def visits(steps):
    done = subprocess.run([NODE, str(ROOT / "tests/page_handoff_harness.mjs")],
                          input=json.dumps({"shell": SHELL, "steps": steps}),
                          capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


def visit(**how):
    return {"visit": {"load": True, "pages": PAGES, **how}}


@unittest.skipUnless(NODE, "node is not installed")
class ArrivingForAPageTests(unittest.TestCase):
    def test_the_page_asked_for_is_the_page_opened(self):
        [seen] = visits([SENT, visit()])
        self.assertEqual((seen["outcome"], seen["opened"], seen["said"]), ("opened", "page_webinar", ""))

    def test_it_opens_only_once_the_list_is_in(self):
        """The editor fills itself from the loaded page; opening before that has nothing to open."""
        [seen] = visits([SENT, visit()])
        self.assertEqual(seen["order"], ["take", "load:start", "load:end", "pages", "open"])

    def test_every_page_is_looked_through_wherever_it_sits(self):
        many = [{"page_id": f"page_{n}"} for n in range(600)] + [WEBINAR_PAGE]
        [seen] = visits([SENT, visit(pages=many)])
        self.assertEqual(seen["opened"], "page_webinar")

    def test_an_id_matches_whole_not_in_part(self):
        near = [{"page_id": "page_webinar_2"}, {"page_id": "xpage_webinar"}, {"page_id": "PAGE_WEBINAR"}]
        [seen] = visits([SENT, visit(pages=near)])
        self.assertEqual((seen["outcome"], seen["opened"]), ("not_found", None))


@unittest.skipUnless(NODE, "node is not installed")
class WhenItCannotBeOpenedTests(unittest.TestCase):
    def test_a_page_that_is_not_in_the_list_opens_nothing_and_says_so(self):
        [seen] = visits([{"navigate": ["landingPages", {"pageId": "page_gone"}]}, visit()])
        self.assertEqual((seen["outcome"], seen["opened"]), ("not_found", None))
        self.assertIn("could not be found in Test mode", seen["said"])

    def test_the_mode_named_is_the_mode_looked_in(self):
        [seen] = visits([{"navigate": ["landingPages", {"pageId": "page_gone"}]}, visit(mode="live")])
        self.assertIn("could not be found in Live mode", seen["said"])
        self.assertIn("the other mode", seen["said"])

    def test_a_list_that_did_not_load_is_not_a_page_that_does_not_exist(self):
        """`pages` is empty after a failed request. Saying "not found" then would be a guess."""
        for failure in (False, "throws"):
            with self.subTest(load=failure):
                [seen] = visits([SENT, visit(load=failure, pages=[])])
                self.assertEqual((seen["outcome"], seen["opened"]), ("load_failed", None))
                self.assertIn("could not all be loaded", seen["said"])
                self.assertNotIn("could not be found", seen["said"])
                self.assertNotIn("pages", seen["order"])

    def test_a_failed_load_does_not_open_a_page_left_from_before(self):
        [seen] = visits([SENT, visit(load=False, pages=PAGES)])
        self.assertEqual((seen["outcome"], seen["opened"]), ("load_failed", None))

    def test_the_two_failures_are_told_apart_in_words(self):
        [missing] = visits([{"navigate": ["landingPages", {"pageId": "page_gone"}]}, visit()])
        [failed] = visits([SENT, visit(load=False)])
        self.assertNotEqual(missing["said"], failed["said"])
        self.assertIn("Load Pages", failed["said"])

    def test_it_does_not_take_over_from_what_the_tenant_started_meanwhile(self):
        """The list takes a moment. A tenant who pressed "+ Create New Page" in it, or left, is not
        pulled into an editor."""
        [seen] = visits([SENT, visit(busyAfterLoad=True)])
        self.assertEqual((seen["outcome"], seen["opened"], seen["said"]), ("superseded", None, ""))


@unittest.skipUnless(NODE, "node is not installed")
class TheIntentIsSpentOnceTests(unittest.TestCase):
    def test_it_is_taken_before_anything_is_waited_for(self):
        [seen] = visits([SENT, visit()])
        self.assertEqual((seen["takes"], seen["takenAtOnce"], seen["leftBehind"]), (1, 1, None))

    def test_coming_back_later_opens_the_list(self):
        first, later = visits([SENT, visit(), {"menu": "products"}, {"menu": "landingPages"}, visit()])
        self.assertEqual(first["outcome"], "opened")
        self.assertEqual((later["outcome"], later["opened"], later["said"]), ("not_asked", None, ""))

    def test_a_remount_for_the_other_mode_opens_the_list(self):
        """The screen is keyed on the mode, so the toggle mounts it again. Nothing is left to act on."""
        _, again = visits([SENT, visit(), visit(mode="live")])
        self.assertEqual((again["outcome"], again["opened"]), ("not_asked", None))

    def test_a_failed_arrival_is_spent_too(self):
        for how in (dict(load=False), dict(pages=[]), dict(busyAfterLoad=True)):
            with self.subTest(how=how):
                _, later = visits([SENT, visit(**how), visit()])
                self.assertEqual((later["outcome"], later["opened"]), ("not_asked", None))

    def test_the_menu_opens_the_list(self):
        [seen] = visits([{"menu": "landingPages"}, visit()])
        self.assertEqual((seen["outcome"], seen["opened"], seen["said"]), ("not_asked", None, ""))
        self.assertEqual(seen["order"], ["take"])

    def test_a_hand_off_with_no_reason_opens_the_list(self):
        [seen] = visits([{"navigate": ["landingPages"]}, visit()])
        self.assertEqual(seen["outcome"], "not_asked")

    def test_a_page_step_with_no_page_yet_opens_the_list(self):
        """`state.resources.page?.id` is undefined before the webinar's page exists."""
        for intent in ({}, {"pageId": None}, {"pageId": ""}, {"pageId": "  "}, {"pageId": 7}):
            with self.subTest(intent=intent):
                [seen] = visits([{"navigate": ["landingPages", intent]}, visit()])
                self.assertEqual((seen["outcome"], seen["opened"], seen["said"]), ("not_asked", None, ""))

    def test_another_screens_reason_is_not_a_page(self):
        """Left behind by a destination that never mounted, `{ edit }` must not open anything here --
        and is cleared, so it does not open a product later either."""
        [seen] = visits([{"navigate": ["products", {"edit": "page_webinar"}]}, {"menu": "landingPages"}, visit()])
        self.assertEqual((seen["outcome"], seen["opened"], seen["leftBehind"]), ("not_asked", None, None))

    def test_a_newer_hand_off_replaces_an_older_one(self):
        [seen] = visits([{"navigate": ["landingPages", {"pageId": "page_one"}]}, SENT, visit()])
        self.assertEqual(seen["opened"], "page_webinar")

    def test_a_page_hand_off_never_collected_does_not_survive_another_screen(self):
        """The shell clears an intent when ANY destination reads it; Products reads on mount."""
        self.assertIn("const intent = takeViewIntent?.();", PRODUCTS)
        self.assertIn("viewIntent.value = null; return intent;", SHELL["takeViewIntent"])


class TheScreenIsWiredToItTests(unittest.TestCase):
    def test_it_reuses_the_shells_hand_off(self):
        self.assertIn('const takeViewIntent = inject("takeViewIntent", null);', LANDING)
        self.assertIn("take: takeViewIntent,", MOUNTED)
        # Declared once (the name appears twice on that line) and read in one place.
        self.assertEqual(LANDING.count("takeViewIntent"), 3)

    def test_it_opens_through_the_lists_own_edit(self):
        self.assertIn("open: editPage,", MOUNTED)
        self.assertIn('@click="editPage(page)"', LANDING)

    def test_it_is_started_when_the_screen_mounts_and_nowhere_else(self):
        self.assertIn("openRequestedPage({", MOUNTED)
        self.assertEqual(LANDING.count("openRequestedPage("), 1)

    def test_it_looks_in_every_loaded_page_not_the_filtered_ones(self):
        """The search box and the Site filter narrow `filteredPages`, which is what is SHOWN."""
        self.assertIn("pages: () => pages.value,", MOUNTED)
        self.assertNotIn("filteredPages", MOUNTED)

    def test_it_waits_for_the_pages_and_for_the_catalogue(self):
        """`editPage` fills the builder from the page AND its offer."""
        self.assertIn("load: async () => (await listed) && (await catalogSettled),", MOUNTED)
        self.assertIn("catalogSettled = catalogPromise;", LOAD_PAGES)
        self.assertIn("ensureCatalogLoaded().then(() => true).catch(", LOAD_PAGES)

    def test_the_page_load_says_whether_it_worked(self):
        ok, failed = LOAD_PAGES.split("} catch (err) {", 1)
        self.assertIn("pagesLoaded.value = true;", ok)
        self.assertTrue(ok.rstrip().endswith("return true;"))
        self.assertIn("return false;", failed)

    def test_the_mount_still_loads_the_list_for_everyone(self):
        """`loadPages()` runs before, and whether or not, anything was asked for."""
        whole = LANDING.split("onMounted(() => {\n", 1)[1].split("\n});", 1)[0]
        self.assertLess(whole.index("const listed = loadPages();"), whole.index("openRequestedPage({"))
        for loader in ("loadTenantPageDefaults();", "loadTenantFonts();", "loadShippingConfig();"):
            self.assertIn(loader, whole)

    def test_it_stands_down_for_an_open_builder_an_open_wizard_or_a_screen_that_was_left(self):
        self.assertIn("busy: () => screenLeft || builderOpen.value || wizardOpen.value,", MOUNTED)
        self.assertIn("onBeforeUnmount(() => { screenLeft = true; });", LANDING)

    def test_its_words_reach_the_lists_own_banner(self):
        self.assertIn("say: (text) => { error.value = text; },", MOUNTED)
        self.assertIn('<div v-if="error" class="keys-status-banner error">{{ error }}</div>', LANDING)

    def test_no_native_dialog_and_no_new_request(self):
        for banned in ("alert(", "confirm(", "prompt(", "apiRequest", "fetch("):
            self.assertNotIn(banned, HANDOFF)
        self.assertNotIn("apiRequest", MOUNTED)


class IsolationTests(unittest.TestCase):
    """The page is found in the list or not at all, so the list's isolation is the hand-off's."""

    def test_the_mode_named_in_the_note_is_the_active_one(self):
        self.assertIn("mode: getStripeMode,", MOUNTED)

    def test_the_screen_is_mounted_afresh_for_each_mode_and_each_signed_in_tenant(self):
        self.assertIn(':key="`landing-pages-${activeEnvironment}-${auth.session?.client_id || \'\'}`"', APP)

    def test_the_list_is_the_tenants_own_in_the_requests_mode(self):
        listing = PAGES_HANDLER.split("def list_pages(", 1)[1].split("\ndef ", 1)[0]
        self.assertIn("pages = repository.list_for_tenant(tenant_id)", listing)
        self.assertIn("pages_repository(mode=resolve_stripe_mode(event))", PAGES_HANDLER)
        pages_repo = DOCUMENTS.split("def pages_repository(", 1)[1].split("\ndef ", 1)[0]
        self.assertIn("mode_scoped=True", pages_repo)

    def test_the_list_is_whole(self):
        """Not one DynamoDB page of it: the query follows LastEvaluatedKey to the end, and the handler
        asks for no limit. If GET /pages is ever paged, the hand-off needs to know."""
        listing = PAGES_HANDLER.split("def list_pages(", 1)[1].split("\ndef ", 1)[0]
        self.assertNotIn("list_page_for_tenant", listing)
        self.assertNotIn("limit", listing.lower())
        query_all = DOCUMENTS.split("def _query_all_pages(", 1)[1].split("\ndef ", 1)[0]
        self.assertIn('request["ExclusiveStartKey"] = last_evaluated_key', query_all)
        self.assertEqual(LOAD_PAGES.count('apiRequest("/pages")'), 1)


class TheThreeSendersTests(unittest.TestCase):
    def test_the_builders_page_step(self):
        self.assertIn("@click=\"leaveFor('landingPages', { pageId: state.resources.page?.id })\"", STEP_PAGE)

    def test_the_webinar_overview(self):
        self.assertIn("@click=\"leaveFor('landingPages', { pageId: state.resources.page.id })\"", MANAGE)

    def test_the_page_build_with_ai_made(self):
        self.assertIn('if (page?.page_id && navigateTo) navigateTo("landingPages", { pageId: page.page_id });', PRODUCTS)

    def test_the_builder_passes_on_what_it_was_given_and_only_after_its_own_rules(self):
        """Unchanged by this correction (§26.86): nothing unsaved goes at once; unsaved asks, and a
        refusal or a failed save returns before the screen changes."""
        leave = BUILDER.split("async function leaveFor(screen, params) {", 1)[1].split("\n}\n", 1)[0]
        self.assertEqual([line.strip() for line in leave.strip().splitlines()], [
            "if (state.created) {",
            "if (!managing.value && !(await leaveSteps(leaveForEditor))) return;",
            "} else if (state.step < 6 && !(await save())) return;",
            'emit("close");',
            "navigateTo?.(screen, params);",
        ])


if __name__ == "__main__":
    unittest.main()
