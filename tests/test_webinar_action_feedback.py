"""Where a webinar's management screen says that an action did not happen (plans/WEBINAR_SALES.md §26.17).

The defect (author, signed-in Test 7, 2026-12-20): Unpublish on a webinar with a booking was correctly
refused, and the refusal was written at the foot of the management screen, below the sessions and the
figures. On screen the button did nothing.

What is held here: a refused Publish or Unpublish is answered by a toast (the application's own) at once
and by the server's sentence directly under the buttons; nothing scrolls; what was said is taken down
when it stops being true; and a session's own failures are said on its row and survive the reload.
"""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard/src"


def read(path: str) -> str:
    return (DASHBOARD / path).read_text(encoding="utf-8")


def node(script: str):
    done = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


BUILDER = read("components/events/WebinarBuilder.vue")
PANEL = read("components/events/builder/PublishPanel.vue")
MANAGE = read("components/events/WebinarManage.vue")
LIST = read("components/events/SessionList.vue")
SERVER = "1 registration on sessions that have not finished. Cancel those sessions first, so the people booked are told."


def function(text: str, name: str) -> str:
    start = text.index(f"function {name}(")
    return text[start:text.index("\n}\n", start)]


class TheWordsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.said = node('''import { publishingFailure, BuilderError } from "./dashboard/src/composables/webinarBuilder.js";
            import { sessionFailure } from "./dashboard/src/composables/eventSessions.js";
            const server = %s;
            console.log(JSON.stringify({
              booked: publishingFailure("unpublish", new BuilderError(server, { code: "webinar_has_registrants" })),
              arrived: publishingFailure("unpublish", new BuilderError(server + " The page is published again; the webinar was not unpublished.", { code: "webinar_has_registrants", step: "event" })),
              network: publishingFailure("unpublish", new Error("Failed to fetch")),
              silent: publishingFailure("unpublish", {}),
              busy: publishingFailure("unpublish", new BuilderError("x", { code: "creation_in_progress" })),
              page: publishingFailure("publish", new BuilderError("No page.", { step: "page" })),
              stale: publishingFailure("publish", new BuilderError("Changed elsewhere.", { step: "page", code: "event_changed" })),
              notReady: publishingFailure("publish", new BuilderError("Not ready.", { code: "webinar_not_ready" })),
              cancel: sessionFailure("cancel", new Error("The session has started.")),
              cancelSilent: sessionFailure("cancel", {}),
              recount: sessionFailure("recount", {}),
            }));''' % json.dumps(SERVER))

    def test_the_toast_for_a_booked_webinar_is_the_authors_wording(self):
        toast = self.said["booked"]["toast"]
        self.assertEqual(f"{toast['title']} {toast['message']}",
                         "Unable to unpublish webinar. Upcoming sessions have existing registrations.")
        self.assertEqual(toast["severity"], "error")

    def test_the_inline_error_is_the_servers_sentence_with_its_count(self):
        self.assertEqual(self.said["booked"]["inline"], SERVER)
        self.assertIn("1 registration", self.said["booked"]["inline"])
        self.assertIn("The page is published again", self.said["arrived"]["inline"])

    def test_the_toast_does_not_claim_bookings_when_that_was_not_the_reason(self):
        for case in ("network", "silent", "busy"):
            toast = self.said[case]["toast"]
            self.assertEqual(toast["title"], "Unable to unpublish webinar.")
            self.assertNotIn("registrations", toast["message"], case)
        self.assertEqual(self.said["network"]["inline"], "Failed to fetch")
        self.assertEqual(self.said["silent"]["inline"], "Could not unpublish the webinar.")
        self.assertIn("another tab", self.said["busy"]["inline"])

    def test_pressing_twice_does_not_stack_two_toasts(self):
        self.assertEqual(self.said["booked"]["toast"]["key"], self.said["network"]["toast"]["key"])
        self.assertNotEqual(self.said["booked"]["toast"]["key"], self.said["page"]["toast"]["key"])
        store = read("stores/toasts.js")
        self.assertIn("if (toast.key && this.items.some((t) => t.key === toast.key)) return null;", store)

    def test_a_failed_publish_keeps_its_own_sentences(self):
        self.assertEqual(self.said["page"]["inline"],
                         "The webinar is ready, but its page was not published: No page. Press Publish to try the page again.")
        self.assertEqual(self.said["stale"]["inline"], "Changed elsewhere.")
        self.assertEqual(self.said["notReady"]["inline"], "Not ready.")
        self.assertEqual(self.said["page"]["toast"]["title"], "Unable to publish webinar.")

    def test_a_sessions_failure_is_worded_once(self):
        self.assertEqual(self.said["cancel"]["inline"], "The session has started.")
        self.assertEqual(self.said["cancel"]["toast"]["title"], "Unable to cancel session.")
        self.assertEqual(self.said["cancelSilent"]["inline"], "Could not cancel the session.")
        self.assertEqual(self.said["recount"], {"inline": "Could not check this session's figures.", "toast": None})


class UnderTheButtonsTests(unittest.TestCase):
    def test_the_reason_is_directly_beneath_the_publishing_buttons(self):
        actions = PANEL.index('<div class="webinar-review-actions">')
        end = PANEL.index("</div>", PANEL.index("Unpublish</button>"))
        error = PANEL.index('<p v-if="publishError" class="field-error webinar-publish-error" role="alert">{{ publishError }}</p>')
        self.assertLess(actions, end)
        self.assertLess(end, error)
        between = re.sub(r"<!--.*?-->", "", PANEL[end + len("</div>"):error], flags=re.S).strip()
        self.assertEqual(between, "", "nothing stands between the buttons and why they did not work")

    def test_the_panel_is_above_the_sessions_and_the_figures(self):
        self.assertLess(MANAGE.index("<PublishPanel"), MANAGE.index("<SessionList"))
        self.assertLess(MANAGE.index("<SessionList"), MANAGE.index("<PerformancePanel"))

    def test_a_refusal_goes_under_the_buttons_and_to_a_toast_not_to_the_foot_of_the_screen(self):
        refused = function(BUILDER, "refused")
        self.assertIn("publishError.value = said.inline;", refused)
        self.assertIn("toasts.push(said.toast);", refused)
        self.assertNotIn("error.value", refused.replace("publishError.value", ""))
        for name in ("publish", "unpublish"):
            body = function(BUILDER, name)
            self.assertIn(f'refused("{name}", problem);', body)
            self.assertNotIn("fail(problem", body, "the foot of the screen is not where this is said")

    def test_the_toast_is_the_applications_own(self):
        self.assertIn('import { useToastsStore } from "../../stores/toasts";', BUILDER)
        self.assertIn('import { useToastsStore } from "../../stores/toasts";', LIST)
        self.assertIn("<ToastHost", read("App.vue"))
        self.assertEqual(sorted(path.name for path in DASHBOARD.rglob("*oast*")), ["ToastHost.vue", "toasts.js"],
                         "no second notification primitive")

    def test_nothing_scrolls_the_tenant_away(self):
        for name, text in (("WebinarBuilder", BUILDER), ("PublishPanel", PANEL), ("WebinarManage", MANAGE), ("SessionList", LIST)):
            for word in ("scrollIntoView", "scrollTo(", "scrollTop", ".focus("):
                self.assertNotIn(word, text, name)

    def test_the_server_is_still_what_refuses(self):
        """The button is not hidden or disabled for a booked webinar: the screen does not decide."""
        self.assertIn('<button class="secondary-action danger-action" type="button" :disabled="busy" @click="unpublish">Unpublish</button>', PANEL)
        logic = read("composables/webinarBuilder.js")
        failure = logic[logic.index("export function publishingFailure"):logic.index("// Reopening:")]
        for word in ("deps.api", "await ", "state."):
            self.assertNotIn(word, failure)

    def test_one_press_one_request(self):
        for name in ("publish", "unpublish"):
            self.assertIn("if (working.value) return;", function(BUILDER, name))


class NotLeftStandingTests(unittest.TestCase):
    def test_trying_again_takes_the_last_reason_down_first(self):
        for name in ("publish", "unpublish", "create"):
            body = function(BUILDER, name)
            self.assertIn('publishError.value = "";', body, name)
            self.assertLess(body.index('publishError.value = "";'), body.index("try {"), name)

    def test_leaving_the_overview_returning_to_it_and_reloading_clear_it(self):
        for name in ("goTo", "manage", "reload"):
            self.assertIn('publishError.value = "";', function(BUILDER, name), name)

    def test_reopening_starts_with_nothing_said(self):
        self.assertIn('const publishError = ref("");', BUILDER)
        events = read("components/Events.vue")
        self.assertRegex(events, r"<WebinarBuilder v-if=", "closed, the builder is unmounted; reopened, it is new")

    def test_cancelling_the_session_that_was_in_the_way_takes_the_refusal_down(self):
        adopt = BUILDER[BUILDER.index("adoptEvent: (saved) => {"):]
        adopt = adopt[:adopt.index("},")]
        self.assertIn('publishError.value = "";', adopt)


class TheGeneralErrorTests(unittest.TestCase):
    def test_on_the_management_screen_it_is_above_everything(self):
        top = BUILDER.index('<template v-if="managing">')
        screen = BUILDER.index('<WebinarManage v-if="managing" />')
        bottom = BUILDER.index('<template v-if="!managing">')
        self.assertLess(top, screen)
        self.assertLess(screen, bottom)
        for start in (top, bottom):
            block = BUILDER[start:BUILDER.index("</template>", start)]
            self.assertIn('<p v-if="error" class="field-error" role="alert">{{ error }}</p>', block)
            self.assertIn("Reload this webinar", block)


class SessionRowTests(unittest.TestCase):
    def test_a_failed_cancellation_survives_the_reload_that_follows_it(self):
        """`load()` clears `state.error`; the cancellation's failure used to be written there, a moment
        before the reload in `finally`, and so was never seen."""
        load = function(LIST, "load")
        self.assertIn('state.error = "";', load)
        self.assertNotIn("failed.", load)
        cancel = function(LIST, "cancelSession")
        self.assertIn('fail("cancel", row, error);', cancel)
        self.assertNotIn("state.error", cancel)
        self.assertNotIn("state.error", function(LIST, "recount"))

    def test_it_is_said_on_the_sessions_own_row(self):
        row = LIST[LIST.index('<li v-for="row in group.rows"'):LIST.index("</li>")]
        self.assertIn('<span v-if="failed.id === row.occurrence_id" class="event-booked-problem" role="alert">{{ failed.text }}</span>', row)

    def test_a_failed_recount_no_longer_replaces_the_whole_list(self):
        self.assertIn('<p v-if="state.error" class="field-error">{{ state.error }}</p>', LIST)
        self.assertIn('fail("recount", row, error);', function(LIST, "recount"))

    def test_trying_again_clears_it(self):
        self.assertIn('failed.id = "";', function(LIST, "cancelSession"))


if __name__ == "__main__":
    unittest.main()
