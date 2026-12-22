"""Back to overview, from every step of a webinar that has one (plans/WEBINAR_SALES.md §26.31).

The finding (author, signed-in P6 walkthrough, 2026-12-20): "Edit" beside Registration on the management
overview opened step 3 with everything intact, and there was no way back. "Back to overview" existed on
the Review step only, so looking at one step meant walking through the rest.

What is held here: the button is on all six steps of a created webinar and on none of a webinar still
being created; with nothing changed it returns at once and writes nothing; with something changed the
tenant is asked, and the three answers do what they say (save through the Review step's own save, behind
every step's own rule; discard back to what is stored; stay); a refused or failed save leaves the tenant
on the step with what they typed; and the question is Junior Bay's own dialog with a third button.

The logic is composables/webinarBuilder.js, run in Node against the stand-in endpoints of
tests/webinar_builder_harness.mjs, as tests/test_webinar_builder_flow.py does.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import unittest

from tests.test_webinar_builder_flow import EVENT, NODE, POST, ROOM, created, run

ROOT = pathlib.Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard/src"
BUILDER = (DASHBOARD / "components/events/WebinarBuilder.vue").read_text(encoding="utf-8")
DIALOG = (DASHBOARD / "components/shared/ConfirmDialog.vue").read_text(encoding="utf-8")

QUESTION = {"title": "Save your changes?", "message": "You changed this webinar's settings and have not saved them.",
            "confirmLabel": "Save and return", "otherLabel": "Discard changes", "cancelLabel": "Keep editing"}

# One change a tenant can make on each step. The Review step has nothing to type into.
CHANGE = {
    1: {"form.title": "Build a better newsletter"},
    2: {"form.late_join_minutes": 5},
    3: {"answers.button_label": "Save my seat"},
    4: {"answers.room.minutes": 30},
    5: {"answers.page.preset": "midnight"},
}
SAVE, DISCARD, KEEP = True, "other", False


def existing(step, *, change=None, touched=True, answer=KEEP, before=(), after=()):
    """A created webinar reopened (its documents read), a step entered from the overview, and the button."""
    moves = [{"do": "touch", "set": change or {}}] if touched else ([{"do": "set", "set": change}] if change else [])
    return run(created(POST, ROOM, extra=[
        *before, {"do": "open", "inspect": True}, {"do": "snapshot", "as": "stored"}, {"do": "enter", "step": step},
        *moves, {"do": "overview", "answer": answer}, *after]))


def stored(out):
    return out["results"]["stored"]["state"]


@unittest.skipUnless(NODE, "node is not installed")
class NothingChangedTests(unittest.TestCase):
    def test_on_every_step_it_returns_at_once_asks_nothing_and_writes_nothing(self):
        for step in range(1, 7):
            with self.subTest(step=step):
                out = existing(step, touched=False)
                done = out["results"]["overview"]
                self.assertEqual((done["left"], done["how"]), (True, "clean"))
                self.assertEqual(done["asked"], [])
                self.assertEqual(done["writes"], [])
                self.assertEqual(out["errors"], [])

    def test_clicking_about_without_changing_anything_is_not_a_change(self):
        """Opening a card, pressing play: the tenant touched the step and it holds what it held."""
        for step in range(1, 7):
            with self.subTest(step=step):
                done = existing(step, touched=True)["results"]["overview"]
                self.assertEqual((done["how"], done["asked"], done["writes"]), ("clean", [], []))

    def test_a_change_the_tenant_did_not_make_is_not_asked_about(self):
        """A step may set something by itself as it loads (a recording's length is read from the file).
        Nobody is asked whether to save what they did not do."""
        done = existing(2, change={"form.duration_seconds": 3422}, touched=False)["results"]["overview"]
        self.assertEqual((done["how"], done["asked"], done["writes"]), ("clean", [], []))


@unittest.skipUnless(NODE, "node is not installed")
class SomethingChangedTests(unittest.TestCase):
    def test_on_every_step_the_tenant_is_asked_the_same_question_with_three_answers(self):
        for step, change in CHANGE.items():
            with self.subTest(step=step):
                done = existing(step, change=change)["results"]["overview"]
                self.assertEqual(done["asked"], [QUESTION])

    def test_keep_editing_stays_on_the_step_with_what_was_typed_and_writes_nothing(self):
        for step, change in CHANGE.items():
            with self.subTest(step=step):
                out = existing(step, change=change, answer=KEEP)
                done = out["results"]["overview"]
                self.assertEqual((done["left"], done["how"], done["step"]), (False, "kept", step))
                self.assertEqual(done["writes"], [])
                self.assertTrue(done["dirty"], "the change is still there, and still unsaved")
                self.assertEqual(out["world"]["events"], out["results"]["stored"]["world"]["events"])

    def test_discard_returns_with_what_is_stored_and_writes_nothing(self):
        for step, change in CHANGE.items():
            with self.subTest(step=step):
                out = existing(step, change=change, answer=DISCARD)
                done = out["results"]["overview"]
                self.assertEqual((done["left"], done["how"]), (True, "discarded"))
                self.assertEqual(done["writes"], [])
                state = out["states"]["a"]
                for part in ("form", "answers", "goal"):
                    self.assertEqual(state[part], stored(out)[part], part)
                for kind in ("events", "offers", "pages", "products"):
                    self.assertEqual(out["world"][kind], out["results"]["stored"]["world"][kind], kind)

    def test_save_and_return_stores_the_change_and_returns(self):
        for step, change in CHANGE.items():
            with self.subTest(step=step):
                out = existing(step, change=change, answer=SAVE)
                done = out["results"]["overview"]
                self.assertEqual(out["errors"], [])
                self.assertEqual((done["left"], done["how"]), (True, "saved"))
                self.assertTrue(done["writes"], "something was sent")
                self.assertFalse(any(line.startswith("DELETE") for line in done["writes"]))

    def test_what_was_saved_is_what_a_reload_reads_back(self):
        out = existing(3, change=CHANGE[3], answer=SAVE, after=[{"do": "open", "inspect": True, "as": "again"}])
        self.assertEqual(out["results"]["again"]["answers"]["button_label"], "Save my seat")
        self.assertEqual(out["results"]["again"]["problems"], [])
        out = existing(1, change=CHANGE[1], answer=SAVE)
        self.assertEqual(out["world"]["events"][EVENT]["title"], "Build a better newsletter")
        out = existing(4, change=CHANGE[4], answer=SAVE)
        self.assertEqual(out["world"]["events"][EVENT]["room_offer"]["appears_at_seconds"], 30 * 60)

    def test_it_is_the_review_steps_own_save(self):
        """The same requests, in the same order, as "Save changes" on the Review step."""
        returned = existing(3, change=CHANGE[3], answer=SAVE)["results"]["overview"]["writes"]
        review = run(created(POST, ROOM, extra=[{"do": "open", "inspect": True}, {"do": "snapshot", "as": "before"},
                                                {"do": "set", "set": CHANGE[3]}, {"do": "apply"}]))
        writes = [line for line in review["world"]["calls"][len(review["results"]["before"]["world"]["calls"]):]
                  if not line.startswith("GET")]
        self.assertEqual(returned, writes)

    def test_nothing_is_made_twice_by_saving(self):
        out = existing(3, change=CHANGE[3], answer=SAVE)
        for kind in ("events", "offers", "pages", "products"):
            self.assertEqual(sorted(out["world"][kind]), sorted(out["results"]["stored"]["world"][kind]), kind)

    def test_after_a_continue_discard_puts_back_the_earlier_step_too(self):
        """Continue saves nothing on a webinar that exists (§26.82; it used to save the event alone, and this
        test used to say the new title stayed). Discarding puts back every step, not only the one on screen."""
        out = run(created(POST, ROOM, extra=[
            {"do": "open", "inspect": True}, {"do": "enter", "step": 1}, {"do": "touch", "set": CHANGE[1]}, {"do": "next"},
            {"do": "touch", "set": CHANGE[3]}, {"do": "overview", "answer": DISCARD}]))
        self.assertEqual(out["errors"], [])
        done = out["results"]["overview"]
        self.assertEqual((done["how"], done["writes"]), ("discarded", []))
        self.assertEqual(done["title"], "Build a newsletter", "step 1's change is discarded with step 3's")
        self.assertEqual(out["world"]["events"][EVENT]["title"], "Build a newsletter", "and it was never stored")
        self.assertFalse(done["dirty"])
        self.assertNotEqual(done["answers"]["button_label"], "Save my seat", "this was never saved, and is gone")


@unittest.skipUnless(NODE, "node is not installed")
class ASaveThatDoesNotHappenTests(unittest.TestCase):
    def refused(self, out):
        done = out["results"]["overview"]
        self.assertEqual((done["left"], done["how"]), (False, "refused"))
        return done

    def test_a_step_that_still_needs_something_is_said_and_nothing_is_sent(self):
        out = existing(3, change={"answers.button_label": ""}, answer=SAVE)
        done = self.refused(out)
        self.assertEqual((done["code"], done["at"]), ("step_incomplete", 3))
        self.assertEqual(done["message"], "The registration button needs a label.")
        self.assertEqual(done["writes"], [])
        self.assertEqual(done["answers"]["button_label"], "", "what they typed is still there")
        self.assertTrue(done["dirty"])

    def test_the_rule_is_every_steps_not_only_the_one_on_screen(self):
        out = existing(1, change={"form.title": "New title", "answers.room.minutes": 999}, answer=SAVE)
        done = self.refused(out)
        self.assertEqual((done["code"], done["at"], done["writes"]), ("step_incomplete", 4, []))

    def test_a_published_page_that_would_have_to_change_refuses_before_anything_is_written(self):
        """The platform's rule for every page, said exactly as the Review step says it."""
        out = existing(3, change=CHANGE[3], answer=SAVE, before=[{"do": "publish"}])
        done = self.refused(out)
        self.assertEqual(done["code"], "page_published")
        self.assertIn("Nothing was saved.", done["message"])
        self.assertEqual(done["writes"], [])
        self.assertEqual(done["answers"]["button_label"], "Save my seat")

    def test_a_request_that_fails_leaves_them_on_the_step_and_a_second_try_finishes(self):
        for match in ("POST /events", "POST /offers", "POST /pages"):
            with self.subTest(fails=match):
                out = run(created(POST, ROOM, extra=[
                    {"do": "open", "inspect": True}, {"do": "enter", "step": 3}, {"do": "touch", "set": CHANGE[3]},
                    {"do": "fault", "faults": [{"match": match, "times": 1}]},
                    {"do": "overview", "answer": SAVE, "as": "first"},
                    {"do": "overview", "answer": SAVE, "as": "second"},
                    {"do": "open", "inspect": True, "as": "again"}]))
                first, second = out["results"]["first"], out["results"]["second"]
                self.assertEqual((first["left"], first["how"], first["step"]), (False, "refused", 3))
                self.assertEqual(first["answers"]["button_label"], "Save my seat")
                self.assertTrue(first["dirty"], "still unsaved, so still asked about")
                self.assertEqual((second["left"], second["how"]), (True, "saved"))
                self.assertEqual(out["results"]["again"]["answers"]["button_label"], "Save my seat")
                self.assertEqual(out["results"]["again"]["problems"], [])

    def test_a_webinar_changed_somewhere_else_is_refused_as_stale(self):
        out = existing(1, change=CHANGE[1], answer=SAVE,
                       before=[{"do": "open", "inspect": True, "tab": "b"}, {"do": "set", "tab": "b", "set": {"form.title": "Theirs"}},
                               {"do": "save", "tab": "b"}])
        # Tab a was opened after tab b's save here, so make it stale the other way round.
        out = run(created(POST, ROOM, extra=[
            {"do": "open", "inspect": True}, {"do": "enter", "step": 1}, {"do": "touch", "set": CHANGE[1]},
            {"do": "open", "inspect": True, "tab": "b"}, {"do": "set", "tab": "b", "set": {"form.title": "Theirs"}},
            {"do": "save", "tab": "b"}, {"do": "overview", "answer": SAVE}]))
        done = self.refused(out)
        self.assertEqual(done["code"], "event_changed")
        self.assertEqual(out["world"]["events"][EVENT]["title"], "Theirs", "the other tab's save was not overwritten")

    def test_discarding_after_a_failed_save_clears_the_failure_too(self):
        out = run(created(POST, ROOM, extra=[
            {"do": "open", "inspect": True}, {"do": "enter", "step": 3}, {"do": "touch", "set": CHANGE[3]},
            {"do": "fault", "faults": [{"match": "POST /offers", "times": 1}]},
            {"do": "overview", "answer": SAVE, "as": "first"}, {"do": "overview", "answer": DISCARD, "as": "second"}]))
        self.assertEqual(out["results"]["second"]["how"], "discarded")
        self.assertNotIn("failed", out["states"]["a"])


@unittest.skipUnless(NODE, "node is not installed")
class AWebinarStillBeingCreatedTests(unittest.TestCase):
    def test_it_has_no_overview_to_go_back_to_on_any_step(self):
        for step in range(1, 7):
            with self.subTest(step=step):
                out = run([{"do": "new", "set": {"form.title": "Draft"}}, {"do": "enter", "step": step},
                           {"do": "touch", "set": {"form.title": "Draft two"}}, {"do": "overview", "answer": SAVE}])
                done = out["results"]["overview"]
                self.assertEqual((done["left"], done["code"], done["asked"], done["writes"]), (False, "no_overview", [], []))

    def test_the_button_is_drawn_only_for_a_created_webinar(self):
        footer = BUILDER[BUILDER.index('<footer v-else class="product-modal-footer webinar-builder-footer">'):]
        footer = footer[:footer.index("</footer>")]
        self.assertEqual(footer.count("Back to overview"), 1)
        self.assertIn('<button v-if="state.created" class="secondary-action webinar-overview" type="button"', footer)
        self.assertNotIn("state.step === 6\" class=\"secondary-action webinar-overview", footer)

    def test_a_webinar_made_in_this_sitting_gets_it_once_it_exists(self):
        out = run(created(POST, extra=[{"do": "snapshot", "as": "made"}]))
        self.assertTrue(out["results"]["made"]["state"]["created"])


class TheScreenTests(unittest.TestCase):
    def footer(self):
        footer = BUILDER[BUILDER.index('<footer v-else class="product-modal-footer webinar-builder-footer">'):]
        return footer[:footer.index("</footer>")]

    def test_back_continue_and_save_and_close_are_as_they_were(self):
        footer = self.footer()
        self.assertIn('<button v-if="state.step > 1" class="secondary-action webinar-back" type="button" :disabled="busy" @click="back">Back</button>', footer)
        self.assertIn('<button v-if="state.step < 6" class="secondary-action" type="button" :disabled="busy || loading || uploading" @click="saveAndClose">', footer)
        self.assertIn('<button v-if="state.step < 6" class="primary-action" type="button" :disabled="busy || loading || uploading" @click="next">', footer)
        self.assertIn('<button v-if="state.step === 6" class="secondary-action" type="button" :disabled="busy" @click="close">Close</button>', footer)
        # "Save & close" is the draft's save while a webinar is being created, and the whole save once it
        # exists; the X asks first on one that exists (§26.82).
        for name, body in (("next", "await save(advance);"), ("saveAndClose", 'if (await save(saveForLater)) emit("close");'),
                           ("saveAndClose", 'if (await leaveSteps(saveAndCloseSteps)) emit("close");'),
                           ("close", 'if (await leaveSteps(closeBuilder)) emit("close");'),
                           ("close", 'if (!state.created || managing.value) {\n    emit("close");')):
            start = BUILDER.index(f"async function {name}() {{")
            self.assertIn(body, BUILDER[start:BUILDER.index("\n}\n", start)])

    def test_the_order_is_overview_on_the_left_and_the_others_on_the_right(self):
        footer = self.footer()
        self.assertLess(footer.index("webinar-overview"), footer.index("webinar-back"))
        self.assertLess(footer.index("webinar-back"), footer.index("saveAndClose"))
        self.assertLess(footer.index("saveAndClose"), footer.index('@click="next"'))
        self.assertIn(".webinar-overview { margin-right: auto; }", BUILDER)
        self.assertIn(".webinar-overview + .webinar-back { margin-right: 0; }", BUILDER)

    def test_the_header_and_footer_still_stay_put(self):
        self.assertIn(".webinar-builder { width: min(100%, 76rem); display: flex; flex-direction: column; overflow: hidden; }", BUILDER)
        self.assertIn(".webinar-builder > .modal-card-header, .webinar-builder-steps, .webinar-builder-footer { flex: 0 0 auto; }", BUILDER)
        self.assertIn(".webinar-builder-body { flex: 1 1 auto; min-height: 0; overflow-y: auto; }", BUILDER)
        body = BUILDER[BUILDER.index('<div class="product-create-body webinar-builder-body"'):BUILDER.index('<footer v-if="managing"')]
        self.assertNotIn("Back to overview</button>", body.replace("\n", ""), "the button is in the footer, not in what scrolls")

    def test_it_cannot_be_pressed_during_a_save_or_an_upload(self):
        self.assertIn(':disabled="busy || loading || uploading" @click="overview">', self.footer())
        self.assertIn("if (await leaveSteps(returnToOverview)) await manage();", BUILDER)
        start = BUILDER.index("async function leaveSteps(door) {")
        self.assertIn('if (busy.value) return "";', BUILDER[start:start + 80])

    def test_changed_since_starts_when_the_steps_are_entered_from_the_overview(self):
        go = BUILDER[BUILDER.index("function goTo(step) {"):BUILDER.index("// WHAT THE STEPS HELD")]
        self.assertIn('const entering = view.value !== "wizard";', go)
        self.assertIn("if (entering) startEdit();", go)
        self.assertIn('@input.capture="touch" @change.capture="touch" @click.capture="touch"', BUILDER)

    def test_a_save_or_a_reload_leaves_nothing_to_ask_about(self):
        for name in ("create", "reload"):
            start = BUILDER.index(f"async function {name}() {{")
            self.assertIn("startEdit();", BUILDER[start:BUILDER.index("\n}\n", start)], name)

    def test_after_saving_the_overview_is_read_again(self):
        start = BUILDER.index("async function leaveSteps(door) {")
        body = BUILDER[start:BUILDER.index("\n}\n", start)]
        saved = body[body.index('if (done.how === "saved") {'):body.index("return done.how;")]
        self.assertIn("eventsStore.upsert(state.event);", saved)
        self.assertIn("await readDocuments();", saved)
        self.assertIn("startEdit();", saved)
        manage = BUILDER[BUILDER.index("async function manage() {"):BUILDER.index("// LEAVING THE STEPS OF A WEBINAR THAT EXISTS")]
        self.assertIn("await refreshReadiness();", manage)
        self.assertIn('<WebinarManage v-if="managing" />', BUILDER, "mounted afresh, so its sessions and figures are read again")

    def test_a_refusal_is_said_on_the_step_and_moves_to_the_step_that_needs_it(self):
        start = BUILDER.index("async function leaveSteps(door) {")
        body = BUILDER[start:BUILDER.index("\n}\n", start)]
        self.assertIn('if (problem?.code === "step_incomplete" && problem.step) state.step = problem.step;', body)
        self.assertIn('fail(problem, "Could not save the webinar.");', body)
        refused = body[body.index("} catch (problem) {"):]
        self.assertIn('return "";', refused)            # ...which every door reads as "do not leave"
        self.assertNotIn("emit(", body)
        self.assertNotIn("manage()", body)

    def test_no_browser_dialog_and_no_new_modal(self):
        for native in ("confirm(", "alert(", "prompt("):
            self.assertNotIn(f"window.{native}", BUILDER)
            self.assertNotIn(f"globalThis.{native}", BUILDER)
        self.assertEqual(BUILDER.count("<ConfirmDialog "), 1, "the one dialog this screen already had")
        self.assertIn(':other-label="question.pending?.otherLabel"', BUILDER)
        self.assertIn('@other="asking.other()"', BUILDER)


@unittest.skipUnless(NODE, "node is not installed")
class TheThirdAnswerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        done = subprocess.run([NODE, "--input-type=module", "-e", '''
            import { createAsk } from "./dashboard/src/composables/confirmation.js";
            const out = {};
            let a = createAsk(); let p = a.ask({ otherLabel: "Discard changes" });
            out.shown = a.holder.pending.otherLabel; a.other(); out.other = await p; out.closed = a.holder.pending;
            a = createAsk(); p = a.ask({ otherLabel: "Discard changes" }); a.answer(true); a.other(); out.confirm = await p;
            a = createAsk(); p = a.ask({ otherLabel: "Discard changes" }); a.answer(false); out.cancel = await p;
            a = createAsk(); p = a.ask({ title: "Cancel this session?" });
            out.plain = a.holder.pending.otherLabel; a.other(); out.stillOpen = Boolean(a.holder.pending); a.answer(true); out.two = await p;
            a = createAsk(); p = a.ask({ otherLabel: "x" }); out.second = await a.ask({}); a.other(); out.first = await p;
            console.log(JSON.stringify(out));'''], cwd=ROOT, capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        cls.out = json.loads(done.stdout)

    def test_a_question_with_a_third_answer_resolves_it(self):
        self.assertEqual((self.out["shown"], self.out["other"], self.out["closed"]), ("Discard changes", "other", None))
        self.assertIs(self.out["confirm"], True)
        self.assertIs(self.out["cancel"], False)

    def test_every_other_question_is_exactly_as_before(self):
        self.assertEqual(self.out["plain"], "")
        self.assertTrue(self.out["stillOpen"], "a question with two answers cannot be given a third")
        self.assertIs(self.out["two"], True)

    def test_one_question_at_a_time_still(self):
        self.assertIs(self.out["second"], False)
        self.assertEqual(self.out["first"], "other")

    def test_the_dialog_draws_the_third_button_only_when_asked(self):
        self.assertIn('<button v-if="otherLabel" type="button" class="secondary-action" :disabled="busy" @click="$emit(\'other\')">{{ otherLabel }}</button>', DIALOG)
        self.assertIn('otherLabel: { type: String, default: "" }', DIALOG)
        actions = DIALOG[DIALOG.index('<div class="confirm-actions">'):DIALOG.index("</div>", DIALOG.index('<div class="confirm-actions">'))]
        self.assertLess(actions.index("cancelLabel"), actions.index("otherLabel"))
        self.assertLess(actions.index("otherLabel"), actions.index("confirmLabel"))


if __name__ == "__main__":
    unittest.main()
