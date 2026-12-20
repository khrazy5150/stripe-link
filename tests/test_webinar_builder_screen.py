"""The Webinar Builder's screens (plans/WEBINAR_SALES.md §8.1, §8.3, §8.4, §15.3).

What the screens decide is in `composables/webinarBuilder.js` and is run by
tests/test_webinar_builder_flow.py. This file pins the part that is structure: that the builder is built
from the existing primitives' own components rather than from copies of them, and that the screens hold
no logic of their own.
"""

from __future__ import annotations

import pathlib
import re
import unittest

DASHBOARD = pathlib.Path(__file__).resolve().parents[1] / "dashboard/src"


def read(path: str) -> str:
    return (DASHBOARD / path).read_text(encoding="utf-8")


EVENTS = read("components/Events.vue")
CHOOSER = read("components/events/EventTypeChooser.vue")
BUILDER = read("components/events/WebinarBuilder.vue")
STEPS = {name: read(f"components/events/builder/Step{name}.vue")
         for name in ("Details", "Recording", "Registration", "Sales", "Page", "Review")}
LOGIC = read("composables/webinarBuilder.js")
# The checklist and Publish: lifted out of the Review step for P6 so the management screen shows the
# same panel (plans/WEBINAR_SALES.md §26). What the Review step promised is now held on the panel, and
# on the Review step mounting it.
PANEL = read("components/events/builder/PublishPanel.vue")


class ChooserTests(unittest.TestCase):
    def test_create_event_opens_the_chooser_with_its_three_choices(self):
        self.assertIn('@click="choosing = true">+ Create Event</button>', EVENTS)
        for title in ("Live Event", "Automated Webinar", "Advanced Setup"):
            self.assertIn(f'title: "{title}"', CHOOSER)

    def test_live_and_advanced_are_todays_editor(self):
        chosen = EVENTS[EVENTS.index("function chosen(kind)"):EVENTS.index("function openBuilder")]
        self.assertIn("startNew();", chosen)
        self.assertIn('if (kind === "live") editing.value.delivery = "live";', chosen)

    def test_the_editor_itself_is_still_there_for_a_builder_made_webinar(self):
        self.assertIn('{{ item.builder ? "Advanced" : "Edit" }}', EVENTS)
        self.assertIn('@click="startEdit(item)"', EVENTS)


class ReuseTests(unittest.TestCase):
    """One wizard, one schedule editor, one room-offer editor, one upload: never a webinar-only copy."""

    def test_six_steps_in_the_approved_order(self):
        self.assertIn('export const STEPS = ["Details", "Recording & schedule", "Registration", "Sales", '
                      '"Landing page", "Review"];', LOGIC)
        order = [BUILDER.index(f"<Step{name}") for name in ("Details", "Recording", "Registration", "Sales", "Page", "Review")]
        self.assertEqual(order, sorted(order))
        self.assertIn('<WizardSteps :steps="STEPS" :current="state.step"', BUILDER)

    def test_the_product_wizard_is_the_products_screens_own(self):
        self.assertIn('import ProductWizard from "../products/ProductWizard.vue";', BUILDER)
        self.assertIn('<ProductWizard starting-purpose="transaction" skip-purpose save-label="Save and return to webinar"', BUILDER)
        self.assertIn('import ProductWizard from "./products/ProductWizard.vue";', read("components/Products.vue"))

    def test_the_schedule_and_the_recording_are_the_events_editors_own(self):
        self.assertIn('<ScheduleEditor :form="state.form" :registration-fields="false"', STEPS["Recording"])
        self.assertIn("<VideoUploadField v-model=\"state.form.video_url\"", STEPS["Recording"])
        self.assertIn("<ScheduleEditor", EVENTS)
        self.assertIn("<VideoUploadField", EVENTS)

    def test_the_room_offers_timing_is_the_events_editors_own(self):
        self.assertIn('<RoomOfferEditor :offer="answers.room"', STEPS["Sales"])
        self.assertIn("<RoomOfferEditor", EVENTS)

    def test_images_go_through_the_shared_image_field(self):
        for name in ("Details", "Sales"):
            self.assertIn("<ImageUploadField", STEPS[name])
            self.assertIn("imageRatios.asset.product", STEPS[name])

    def test_the_site_step_uses_the_shared_store_address_field_and_preset_list(self):
        self.assertIn("<StoreAddressField", STEPS["Page"])
        self.assertIn('from "../../../composables/pagePresets"', STEPS["Page"])
        self.assertIn('from "../composables/pagePresets"', read("components/LandingPages.vue"))
        self.assertNotIn("const universalBundlePresets = [", read("components/LandingPages.vue"))

    def test_the_page_document_is_the_landing_page_editors_own(self):
        self.assertIn('import { buildPageDocument, cleanObject, slugify, webinarPageSections } from "./pageDocument.js";', LOGIC)
        self.assertIn('from "../composables/pageDocument"', read("components/LandingPages.vue"))

    def test_everything_is_saved_through_the_existing_endpoints(self):
        written = set(re.findall(r'deps\.api\((?:`|")(/[a-z]+)', LOGIC))
        self.assertEqual(written, {"/events", "/offers", "/pages", "/sites", "/products"})
        self.assertIn("createProduct: (form) => productsStore.createProduct(form)", BUILDER)

    def test_the_logic_is_plain_javascript_with_no_vue_and_no_store(self):
        imports = re.findall(r'^import .* from "([^"]+)";', LOGIC, flags=re.M)
        self.assertEqual(sorted(imports), ["./eventForm.js", "./pageDocument.js", "./recording.js"])
        # And recording.js itself is as plain: it imports nothing at all.
        self.assertEqual(re.findall(r'^import ', read("composables/recording.js"), flags=re.M), [])

    def test_the_step_screens_reach_nothing_but_the_builders_state(self):
        for name, source in STEPS.items():
            with self.subTest(name):
                self.assertIn('inject("webinarBuilder")', source)
                self.assertNotIn("apiRequest", source)
                self.assertNotIn("defineProps", source)


class AfterRegistrationImageTests(unittest.TestCase):
    def test_the_card_has_the_agreed_fields(self):
        sales = STEPS["Sales"]
        for text in ("Offer image <small>(Optional)</small>", 'label="Select or upload an image"',
                     "Use existing product image", "Leave empty to display a text-only offer."):
            self.assertIn(text, sales)

    def test_the_products_image_is_offered_only_when_the_product_has_one(self):
        self.assertIn('<button v-if="postImage && answers.post.image !== \'product\'"', STEPS["Sales"])

    def test_the_slot_maps_onto_the_offers_one_setting(self):
        sales = STEPS["Sales"]
        self.assertIn('answers.post.image = url ? "custom" : "none";', sales)
        self.assertIn('answers.post.image = "product";', sales)
        self.assertIn('post: { ...emptySale(), image: "none"', LOGIC)


class ReviewTests(unittest.TestCase):
    def test_continue_and_save_and_close_are_the_composables_and_ask_nothing_themselves(self):
        """Which step may be left, and what a draft needs, are decided in one place that the flow tests
        run (plan §25.12): the modal must not keep a second copy of either rule."""
        script = BUILDER[BUILDER.index("<script setup>"):]
        self.assertIn("await save(advance);", script)
        self.assertIn("if (await save(saveForLater)) emit(\"close\");", script)
        self.assertNotIn("stepProblem", script)
        self.assertNotIn("form.title", script)
        create = script[script.index("async function create()"):script.index("async function refreshReadiness")]
        self.assertLess(create.index("firstGap(state)"), create.index("runCreation(state, deps)"))

    def test_both_editors_mount_the_one_recording_field_and_give_it_the_length(self):
        """The upload wait, the card, the retry and the length are corrected once, for both (§25.13)."""
        self.assertIn('<VideoUploadField v-model="state.form.video_url" :form="state.form"', STEPS["Recording"])
        self.assertIn('<VideoUploadField v-model="editing.video_url" :form="editing" />', EVENTS)
        # Neither host asks for a recorded webinar's length itself any more.
        self.assertNotIn("duration_minutes", STEPS["Recording"])
        self.assertIn('<label v-if="editing.delivery === \'live\'" class="offer-field">\n            <span>How long', EVENTS)

    def test_the_player_is_only_ever_given_an_address_the_service_has_called_complete(self):
        field = read("components/shared/VideoUploadField.vue")
        self.assertIn(':src="playerUrl"', field)
        self.assertNotIn(':src="modelValue"', field)
        self.assertIn('const playerUrl = computed(() => (rec.processing === "done" ? rec.url : ""));', field)
        # And the decisions are the composable's, which the tests run.
        for name in ("recordingRows", "recordingStatus", "retryKind", "applyDetectedLength", "dropStaleLength"):
            self.assertIn(name, field)
        uploads = read("api/uploads.js")
        self.assertIn("pollVideo(uploadId", uploads)
        self.assertNotIn("pollVideoUrl", uploads)
        self.assertNotIn("body.urls?.original;\n    if (original) return", uploads)

    def test_ready_to_play_is_not_called_verified_playback(self):
        field = read("components/shared/VideoUploadField.vue")
        self.assertNotIn("verified", field.lower())
        self.assertIn("The whole recording has not been played through.", field)

    def test_the_review_step_holds_publish_on_an_external_recording_that_did_not_load(self):
        self.assertIn('<PublishPanel v-else show-save />', STEPS["Review"])
        self.assertIn(':disabled="busy || !readiness?.ready || Boolean(hold)"', PANEL)
        self.assertIn("publishHold(state, readiness.value, browserCheck.value)", PANEL)
        self.assertIn("check.ok && check.warning", PANEL)

    def test_an_unfinished_schedule_is_not_sent_to_the_preview(self):
        editor = read("components/events/ScheduleEditor.vue")
        self.assertIn("recurring.value && !scheduleGap(props.form) ?", editor)

    def test_creation_is_a_button_and_publishing_is_another(self):
        review = STEPS["Review"]
        self.assertIn('"Create as draft"', review)
        self.assertIn("Nothing is published yet.", review)
        self.assertIn('<PublishPanel v-else show-save />', review)
        self.assertIn(':disabled="busy || !readiness?.ready || Boolean(hold)" @click="publish"', PANEL)
        # "Save changes" belongs to the Review step, which is where changes are made.
        self.assertIn('<button v-if="showSave" class="secondary-action" type="button" :disabled="busy" @click="create">', PANEL)

    def test_a_failed_line_offers_to_carry_on(self):
        review = STEPS["Review"]
        self.assertIn('state.failed ? "Try again"', review)
        self.assertIn("Nothing already made is made twice.", review)

    def test_readiness_and_published_come_from_the_server(self):
        self.assertIn("/readiness`", BUILDER)
        self.assertIn("Boolean(readiness.value?.published)", PANEL)
        self.assertIn('deps.mode === "live" ? "live" : "test"', PANEL)

    def test_the_recording_step_says_a_draft_can_go_on_while_it_processes(self):
        self.assertIn("Publishing waits until it is ready.", STEPS["Recording"])


class ListTests(unittest.TestCase):
    def test_a_draft_is_marked_and_an_old_one_flagged_but_never_removed(self):
        self.assertIn("<span v-if=\"item.status === 'draft'\" class=\"composition-tag is-optional\">Draft</span>", EVENTS)
        self.assertIn("const STALE_DRAFT_SECONDS = 30 * 24 * 3600;", EVENTS)
        self.assertIn("Delete it if you no longer need it.", EVENTS)

    def test_deleting_a_built_webinar_says_what_goes_and_what_stays_first(self):
        removal = EVENTS[EVENTS.index("async function removeBuilt"):]
        ask = "if (!(await asking.ask(deletionQuestion(item, plan)))) return;"
        self.assertLess(removal.index("deletionPlan("), removal.index(ask))
        self.assertLess(removal.index(ask), removal.index("removeWebinar("))


class WordingTests(unittest.TestCase):
    def test_no_screen_implies_a_live_presenter_or_uses_merchant_jargon_for_what_buyers_see(self):
        for name, source in STEPS.items():
            template = source[:source.index("<script setup>")]
            text = re.sub(r"<!--.*?-->", "", template, flags=re.S)
            with self.subTest(name):
                for word in ("attended live", "upsell", "downsell", "order bump", "postage"):
                    self.assertNotIn(word, text.lower())


if __name__ == "__main__":
    unittest.main()


class TheLengthChangeQuestionIsOneImplementation(unittest.TestCase):
    """§25.13 R4: the Events editor and the Webinar Builder ask through the same function."""

    DASH = pathlib.Path(__file__).resolve().parents[1] / "dashboard/src"

    def read(self, path):
        return (self.DASH / path).read_text(encoding="utf-8")

    def test_only_the_shared_function_knows_the_servers_question(self):
        self.assertIn("confirm_duration_change", self.read("composables/eventForm.js"))
        for path in ("components/Events.vue", "components/events/WebinarBuilder.vue", "composables/webinarBuilder.js"):
            self.assertNotIn("confirm_duration_change", self.read(path), path)

    def test_both_screens_ask_with_the_same_dialog(self):
        self.assertIn("saveWithLengthConfirmation(", self.read("components/Events.vue"))
        self.assertIn("saveWithLengthConfirmation(", self.read("composables/webinarBuilder.js"))
        # The application's dialog with one wording (tests/test_dashboard_dialogs.py), never the browser's.
        for path in ("components/Events.vue", "components/events/WebinarBuilder.vue"):
            self.assertIn("asking.ask(lengthChangeQuestion(", self.read(path), path)
            self.assertNotIn("globalThis.confirm", self.read(path), path)


class WeekdaysAreShownSundayFirst(unittest.TestCase):
    """§25.14. Presentation only: a day's identifier is still its place in DAY_NAMES (0 = Monday), which is
    what schedules store and what domain/event_schedule.py counts in."""

    DASH = pathlib.Path(__file__).resolve().parents[1] / "dashboard/src"
    FORM = (DASH / "composables/eventForm.js").read_text(encoding="utf-8")
    EDITOR = (DASH / "components/events/ScheduleEditor.vue").read_text(encoding="utf-8")

    def test_the_identifiers_are_untouched_and_the_order_is_a_separate_list(self):
        self.assertIn('export const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];', self.FORM)
        self.assertIn("export const DAY_ORDER = [6, 0, 1, 2, 3, 4, 5];", self.FORM)

    def test_the_one_schedule_editor_both_screens_use_draws_them_in_that_order_with_their_own_values(self):
        self.assertIn('<label v-for="day in DAY_ORDER" :key="day">', self.EDITOR)
        self.assertIn('<input v-model="form.rule.days" type="checkbox" :value="day" /> {{ DAY_NAMES[day] }}', self.EDITOR)
        self.assertEqual(self.EDITOR.count('class="event-days"'), 1, "one set of boxes, for weekly and every-few-hours alike")
        for path in ("components/Events.vue", "components/events/builder/StepRecording.vue"):
            self.assertIn("ScheduleEditor", (self.DASH / path).read_text(encoding="utf-8"), path)

    def test_what_is_saved_is_still_sorted_by_identifier(self):
        self.assertIn("const days = [...new Set(form.rule.days)].sort((a, b) => a - b);", self.FORM)


class TheWizardKeepsItsHeaderAndButtonsInPlace(unittest.TestCase):
    """§25.14: the title, the step rail and the footer do not scroll; the step's form does."""

    VUE = (pathlib.Path(__file__).resolve().parents[1] / "dashboard/src/components/events/WebinarBuilder.vue").read_text(encoding="utf-8")

    def test_the_rail_and_the_footer_are_outside_the_scrolling_body(self):
        section = self.VUE.split('class="modal-card product-create-modal webinar-builder"', 1)[1].split("</section>", 1)[0]
        # (The body's opening tag also carries the listeners of plan §26.31, so it is found by its class.)
        body = section.split('class="product-create-body webinar-builder-body"', 1)[1].split('<footer', 1)[0]
        self.assertNotIn("<WizardSteps", body)
        self.assertLess(section.index("<WizardSteps"), section.index("webinar-builder-body"))
        self.assertTrue(body.rstrip().endswith("</div>"), "the body is closed before the footer")
        self.assertIn("<StepReview", body)

    def test_only_the_body_scrolls(self):
        self.assertIn(".webinar-builder { width: min(100%, 76rem); display: flex; flex-direction: column; overflow: hidden; }", self.VUE)
        self.assertIn(".webinar-builder-body { flex: 1 1 auto; min-height: 0; overflow-y: auto; }", self.VUE)

