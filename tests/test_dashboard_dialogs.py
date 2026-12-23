"""Questions and notices in the dashboard are Junior Bay's own, never the browser's (author, 2026-12-20;
CLAUDE.md "Dashboard dialogs"; plans/WEBINAR_SALES.md §25.22).

Three things are held here. The helper that makes the application's dialog awaitable is RUN, in Node:
one question at a time, answered once. The webinar's screens ask through it. And a ratchet over the whole
dashboard: the native dialogs that remain are counted, by file, so a new one fails the build.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "dashboard" / "src"
NODE = shutil.which("node")
read = lambda path: (SRC / path).read_text(encoding="utf-8")   # noqa: E731

# A CALL to the browser's own dialog, however it is reached. Comments are stripped first.
NATIVE = re.compile(r"(?<![\w.$])(?:(?:window|globalThis|self)\s*\.\s*)?(alert|confirm|prompt)\s*\(")
# What was already there outside the webinar work when the rule was made. NOT a list to add to: each is
# a line to remove when its screen is next changed. Adding a file here is the author's decision.
STILL_NATIVE = {"components/Orders.vue": 1, "components/shared/AiImagePicker.vue": 1}
# Every dashboard file the webinar work (P1 to P6) created or changed.
WEBINAR = [
    "components/Events.vue", "components/Leads.vue", "components/events/EventTypeChooser.vue",
    "components/events/PerformanceFigures.vue", "components/events/PerformancePanel.vue",
    "components/events/RoomOfferEditor.vue", "components/events/ScheduleEditor.vue",
    "components/events/SessionList.vue", "components/events/WebinarBuilder.vue", "components/events/WebinarManage.vue",
    "components/events/builder/PublishPanel.vue", "components/events/builder/StepDetails.vue",
    "components/events/builder/StepPage.vue", "components/events/builder/StepRecording.vue",
    "components/events/builder/StepRegistration.vue", "components/events/builder/StepReview.vue",
    "components/events/builder/StepSales.vue", "components/products/ProductWizard.vue",
    "components/shared/VideoUploadField.vue", "composables/eventForm.js", "composables/eventSessions.js",
    "composables/recording.js", "composables/webinarBuilder.js", "composables/webinarManage.js",
    "composables/confirmation.js", "stores/events.js",
]


def code(text):
    """The file without its comments: a rule that says "never confirm()" is not a call to it."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(re.sub(r"(^|\s)//.*$", "", line) for line in text.split("\n"))


def native_calls(text):
    return [match.group(0) for match in NATIVE.finditer(code(text))
            if not re.search(r"(async\s+|function\s+)$", code(text)[:match.start()][-12:])]


def node(script):
    done = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, cwd=str(ROOT), timeout=60)
    if done.returncode != 0:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


class NoNativeDialogs(unittest.TestCase):
    def test_the_webinar_screens_call_none(self):
        for path in WEBINAR:
            self.assertEqual(native_calls(read(path)), [], path)

    def test_the_rest_of_the_dashboard_has_no_more_than_it_had(self):
        found = {}
        for file in sorted(SRC.rglob("*")):
            if file.suffix in (".vue", ".js") and "node_modules" not in file.parts:
                calls = native_calls(file.read_text(encoding="utf-8"))
                if calls:
                    found[str(file.relative_to(SRC))] = len(calls)
        self.assertEqual(found, STILL_NATIVE,
                         "A browser dialog was added (or one was removed: then take it off STILL_NATIVE). "
                         "Use components/shared/ConfirmDialog.vue with composables/confirmation.js, or a toast.")

    def test_the_scan_sees_what_it_is_looking_for(self):
        self.assertEqual(len(native_calls("if (!globalThis.confirm(q)) return;\nwindow.alert('x'); prompt('y')")), 3)
        self.assertEqual(native_calls("// never confirm()\n<!-- alert() -->\nasync confirm() {}\nasking.confirm(x); store.confirm()"), [])

    def test_the_rule_is_in_the_project_instructions(self):
        text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("## Dashboard dialogs", text)
        for needed in ("alert()", "confirm()", "prompt()", "components/shared/ConfirmDialog.vue",
                       "composables/confirmation.js", "tests/test_dashboard_dialogs.py"):
            self.assertIn(needed, text, needed)


@unittest.skipIf(NODE is None, "node is not installed; cannot run the dashboard's JavaScript")
class OneQuestionAnsweredOnce(unittest.TestCase):
    IMPORT = 'import { createAsk } from "./dashboard/src/composables/confirmation.js";\n'

    def test_it_resolves_with_the_tenants_answer_and_closes(self):
        out = node(self.IMPORT + '''
            const holder = { pending: null }; const asking = createAsk(holder);
            const yes = asking.ask({ title: "T", confirmLabel: "Go" }); const open = { ...holder.pending };
            asking.answer(true); const a = await yes; const closed = holder.pending;
            const no = asking.ask({}); asking.answer(false);
            console.log(JSON.stringify({ a, b: await no, open, closed }));''')
        self.assertEqual((out["a"], out["b"], out["closed"]), (True, False, None))
        self.assertEqual((out["open"]["title"], out["open"]["confirmLabel"], out["open"]["cancelLabel"]), ("T", "Go", "Cancel"))
        self.assertEqual((out["open"]["facts"], out["open"]["lists"], out["open"]["notice"]), ([], [], ""))

    def test_a_second_question_while_one_is_open_is_refused_and_does_not_replace_it(self):
        """A second click on the button that opened the dialog: no second dialog, no second action."""
        out = node(self.IMPORT + '''
            const holder = { pending: null }; const asking = createAsk(holder);
            const first = asking.ask({ title: "first" });
            const second = await asking.ask({ title: "second" });
            const shown = holder.pending.title; asking.answer(true);
            console.log(JSON.stringify({ second, shown, first: await first }));''')
        self.assertEqual(out, {"second": False, "shown": "first", "first": True})

    def test_a_double_click_on_confirm_answers_once(self):
        out = node(self.IMPORT + '''
            const holder = { pending: null }; const asking = createAsk(holder);
            let runs = 0;
            const done = asking.ask({}).then((yes) => { if (yes) runs += 1; });
            asking.answer(true); asking.answer(true); asking.answer(false);
            await done;
            console.log(JSON.stringify({ runs, pending: holder.pending }));''')
        self.assertEqual(out, {"runs": 1, "pending": None})

    def test_an_answer_with_nothing_asked_does_nothing(self):
        out = node(self.IMPORT + '''
            const holder = { pending: null }; const asking = createAsk(holder);
            asking.answer(true); const later = asking.ask({}); const open = Boolean(holder.pending); asking.answer(false);
            console.log(JSON.stringify({ open, later: await later }));''')
        self.assertEqual(out, {"open": True, "later": False})


@unittest.skipIf(NODE is None, "node is not installed; cannot run the dashboard's JavaScript")
class TheWordsOfEachQuestion(unittest.TestCase):
    def test_the_recording_length_question(self):
        out = node('''import { lengthChangeQuestion } from "./dashboard/src/composables/eventForm.js";
            console.log(JSON.stringify([
              lengthChangeQuestion({ counts: { sessions: 2, registrants: 1 }, current: { duration_seconds: 3540 }, proposed: { duration_seconds: 3422 } }),
              lengthChangeQuestion({ counts: { sessions: 1, registrants: 4 }, current: { duration_minutes: 60 }, proposed: { duration_seconds: 3725 } }),
              lengthChangeQuestion({})]));''')
        one, many, empty = out
        self.assertEqual([row["value"] for row in one["facts"]], ["00:59:00", "00:57:02", "2", "1"])
        self.assertEqual(one["notice"], "The registrant will be sent a calendar update.")
        self.assertEqual([row["value"] for row in many["facts"]], ["01:00:00", "01:02:05", "1", "4"])
        self.assertEqual(many["notice"], "Each registrant will be sent a calendar update.")
        self.assertEqual([row["label"] for row in one["facts"]],
                         ["Current length", "New length", "Booked sessions affected", "Registrants affected"])
        self.assertEqual((one["cancelLabel"], one["confirmLabel"]), ("Cancel", "Confirm change"))
        self.assertEqual([row["value"] for row in empty["facts"]], ["00:00:00", "00:00:00", "0", "0"])

    def test_the_counts_are_the_servers_and_only_passed_on(self):
        logic = read("composables/eventForm.js")
        self.assertIn("if (!(await ask(error.message, error.payload || {}))) {", logic)
        body = logic[logic.index("export function lengthChangeQuestion"):logic.index("export function eventDocument")]
        self.assertIn("Number(counts.sessions)", body)
        self.assertIn("Number(counts.registrants)", body)

    def test_cancelling_a_session_keeps_its_words_and_offers_a_way_out_that_is_not_cancel(self):
        out = node('''import { cancelDialog, cancelQuestion } from "./dashboard/src/composables/eventSessions.js";
            const row = { starts_at: 1800000000, timezone: "UTC", registered: 38 };
            console.log(JSON.stringify({ booked: cancelDialog(row), empty: cancelDialog({ ...row, registered: 0 }), said: cancelQuestion(row) }));''')
        booked, empty = out["booked"], out["empty"]
        self.assertEqual(f'{booked["message"]}\n\n{booked["notice"]}', out["said"], "the same sentences as before, in two places")
        self.assertIn("The 38 people registered will be emailed and their calendar entry removed.", booked["notice"])
        self.assertIn("A cancelled session cannot be reopened.", empty["message"])
        self.assertEqual((booked["confirmLabel"], booked["cancelLabel"], booked["danger"]), ("Cancel session", "Keep session", True))

    def test_deleting_says_who_is_registered_what_goes_and_what_stays(self):
        out = node('''import { deletionQuestion } from "./dashboard/src/composables/webinarBuilder.js";
            const item = { title: "Class", occurrences: [{ registered_count: 2 }, { registered_count: 1 }] };
            const plan = { remove: [{ label: "Landing page" }], keep: [{ label: "Course", why: "also sold elsewhere" }] };
            console.log(JSON.stringify([deletionQuestion(item, plan), deletionQuestion({ title: "Solo", occurrences: [] })]));''')
        built, plain = out
        self.assertEqual(built["title"], 'Delete "Class"?')
        self.assertEqual(built["message"], "It has 3 registrations. Delete it anyway?")
        self.assertEqual(built["lists"], [
            {"label": "Also removed, because this webinar made them and nothing else uses them:", "items": ["Landing page"]},
            {"label": "Kept:", "items": ["Course (also sold elsewhere)"]}])
        self.assertEqual((built["confirmLabel"], built["danger"]), ("Delete", True))
        self.assertEqual((plain["message"], plain["lists"]), ("This cannot be undone.", []))


class TheScreensAskThroughTheExistingDialog(unittest.TestCase):
    SCREENS = ("components/Events.vue", "components/events/WebinarBuilder.vue", "components/events/SessionList.vue")

    def test_each_mounts_the_existing_dialog_and_no_other(self):
        for path in self.SCREENS:
            text = read(path)
            self.assertEqual(text.count("<ConfirmDialog "), 1, path)
            self.assertIn('@cancel="asking.answer(false)" @confirm="asking.answer(true)"', text, path)
            self.assertIn("const asking = createAsk(question);", text, path)
            self.assertRegex(text, r'import ConfirmDialog from "\.\.?/(shared/)?(\.\./shared/)?ConfirmDialog\.vue";|import ConfirmDialog from "\.\./shared/ConfirmDialog\.vue";', path)

    def test_there_is_still_one_confirmation_component(self):
        dialogs = sorted(str(file.relative_to(SRC)) for file in SRC.rglob("*.vue")
                         if re.search(r"(Confirm|Alert)[A-Za-z]*\.vue$", file.name))
        self.assertEqual(dialogs, ["components/shared/ConfirmDialog.vue"])
        self.assertNotIn("<template", read("composables/confirmation.js"))

    def test_the_dialog_gained_only_optional_parts(self):
        """Every other screen that mounts it (Sites, Orders, Collections) passes none of these and is
        drawn as before."""
        dialog = read("components/shared/ConfirmDialog.vue")
        for line in ('<dl v-if="facts.length" class="confirm-facts">', '<div v-for="list in lists"', '<p v-if="notice" class="confirm-notice">',
                     "facts: { type: Array, default: () => [] },", "lists: { type: Array, default: () => [] },", 'notice: { type: String, default: "" },'):
            self.assertIn(line, dialog)
        # The confirm button is there for every screen that does not say otherwise. `acknowledge` (a dialog
        # that tells, with one button) is optional like the rest and off unless asked for.
        self.assertIn('<button v-if="!acknowledge" type="button" class="primary-action" :disabled="busy" @click="$emit(\'confirm\')">{{ confirmLabel }}</button>', dialog)
        self.assertIn("acknowledge: { type: Boolean, default: false },", dialog)

    def test_nothing_is_saved_twice(self):
        self.assertIn("if (saving.value) return false;", read("components/events/WebinarBuilder.vue"))
        self.assertIn("if (saving.value) return;", read("components/Events.vue"))
        self.assertIn("if (cancelling.value) return;", read("components/events/SessionList.vue"))
        builder = read("components/events/WebinarBuilder.vue")
        self.assertIn(':disabled="busy || loading || uploading" @click="next"', builder)
        self.assertIn("const busy = computed(() => saving.value || working.value);", builder)

    def test_the_builder_puts_the_question_through_the_one_wording(self):
        self.assertIn("confirm: (_sentence, details) => asking.ask(lengthChangeQuestion(details)),", read("components/events/WebinarBuilder.vue"))
        self.assertIn("? deps.confirm(question, { counts, current: state.event, proposed: document }) : false),", read("composables/webinarBuilder.js"))
        self.assertIn("asking.ask(lengthChangeQuestion({ counts, current: store.byId(document.event_id), proposed: document }))", read("components/Events.vue"))


if __name__ == "__main__":
    unittest.main()
