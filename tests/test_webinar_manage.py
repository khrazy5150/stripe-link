"""The webinar's management screen (plans/WEBINAR_SALES.md §9.1, §15.3; P6).

Two halves. The screen's logic is pure JavaScript and is RUN, in Node, on the report the server really
produces for the scripted run of test_webinar_performance.py: so what is asserted is the number a tenant
would read, not a number a test made up. The components are then held to being presentation: one
publish panel, one session list, and no figure computed in a template.
"""
import json
import pathlib
import shutil
import subprocess
import unittest

from stripe_link.domain import webinar_performance as wp
from tests.test_webinar_performance import KEY, TENANT, scripted_run

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "dashboard" / "src"
NODE = shutil.which("node")
read = lambda path: (SRC / path).read_text(encoding="utf-8")   # noqa: E731

MANAGE = read("components/events/WebinarManage.vue")
LIST = read("components/events/SessionList.vue")
FIGURES = read("components/events/PerformanceFigures.vue")
PANEL = read("components/events/builder/PublishPanel.vue")
BUILDER = read("components/events/WebinarBuilder.vue")
EVENTS = read("components/Events.vue")
PERFORMANCE = read("components/events/PerformancePanel.vue")
LOGIC = read("composables/webinarManage.js")
WORDS = read("composables/eventSessions.js")
NOW = 1_800_000_000


def run(**payload):
    done = subprocess.run([NODE, str(ROOT / "tests" / "webinar_manage_harness.mjs")], input=json.dumps(payload),
                          capture_output=True, text=True, cwd=str(ROOT), timeout=60)
    if done.returncode != 0:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


def session(occurrence_id, starts, **extra):
    return {"occurrence_id": occurrence_id, "starts_at": starts, "ends_at": starts + 3600, "timezone": "UTC",
            "status": "scheduled", "registration": "open", "phase": "upcoming", "on_schedule": True,
            "hand_added": False, "registered": 0, "seat_limit": 0, "booked": False, "frozen": False, "buyers": 0,
            "reminders": [], "notices": [], "checkouts": {}, "performance": None, **extra}


@unittest.skipIf(NODE is None, "node is not installed; cannot run the dashboard's JavaScript")
class TheScreenShowsTheServersNumbers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = wp.session_performance(scripted_run().get(TENANT, KEY))
        cls.shown = run(performance=cls.report)

    def test_the_summary_is_four_of_the_servers_lines(self):
        cards = {card["key"]: card for card in self.shown["cards"]}
        self.assertEqual([card["key"] for card in self.shown["cards"]], ["registered", "attended", "reached", "bought"])
        self.assertEqual(cards["registered"]["value"], "4")
        self.assertEqual((cards["attended"]["label"], cards["attended"]["value"], cards["attended"]["detail"]),
                         ("Attended scheduled session", "2", "50% of registered"))
        self.assertEqual((cards["reached"]["value"], cards["reached"]["detail"]), ("1", "50% of those who attended"))
        self.assertEqual(cards["bought"]["value"], "1")
        self.assertTrue(cards["bought"]["detail"].startswith("50% of those who attended · "))
        self.assertIn("298.00", cards["bought"]["detail"])      # 99.00 + 199.00, sold in the session
        self.assertTrue(cards["bought"]["detail"].endswith("298.00 net collected"))

    def test_every_stage_count_is_the_servers(self):
        served = {row["key"]: row["count"] for group in self.report["groups"] for row in group["stages"]}
        for group in self.shown["groups"]:
            for row in group["stages"]:
                self.assertEqual(row["count"], served[row["key"]], row["key"])

    def test_session_and_replay_conversion_keep_their_own_denominators_on_screen(self):
        stages = {row["key"]: row for group in self.shown["groups"] for row in group["stages"]}
        self.assertEqual(stages["live_bought"]["detail"], "50% of those who attended")
        self.assertEqual(stages["replay_bought"]["detail"], "100% of those who watched the replay")
        self.assertEqual(stages["post_registration_bought"]["detail"], "25% of registered")
        self.assertEqual(stages["replay_opened"]["detail"], "")

    def test_purchases_and_buyers_sit_side_by_side(self):
        room = next(row for row in self.shown["sales"] if row["key"] == "webinar_room")
        self.assertEqual((room["purchases"], room["buyers"]), (2, 1))
        self.assertEqual(len(room["prices"]), 2, "the two prices are shown apart when both sold")

    def test_a_refund_is_shown_beside_the_sale_not_instead_of_it(self):
        replay = next(row for row in self.shown["sales"] if row["key"] == "webinar_replay")
        self.assertEqual((replay["purchases"], replay["buyers"]), (1, 1))
        self.assertIn("1 refunded", replay["refunded"])
        self.assertIn("199.00", replay["paid"])
        self.assertIn("0.00", replay["net"])

    def test_a_webinar_with_no_replay_is_not_shown_a_column_of_zeros(self):
        empty = run(performance=wp.performance({}, registered=3))
        self.assertEqual([group["key"] for group in empty["groups"]], ["scheduled"])
        self.assertEqual(empty["sales"], [])
        self.assertEqual([card["detail"] for card in empty["cards"]], ["", "0% of registered", "", ""])

    def test_nobody_registered_is_not_zero_percent(self):
        empty = run(performance=wp.performance({}, registered=0))
        self.assertEqual([card["detail"] for card in empty["cards"]], ["", "", "", ""])

    def test_money_falls_back_to_the_products_currency_and_then_dollars(self):
        report = {**self.report, "currency": ""}
        self.assertIn("€", run(performance=report, fallback="eur")["sales"][0]["paid"])
        self.assertIn("$", run(performance=report)["sales"][0]["paid"])

    def test_a_rate_is_written_as_a_whole_percentage(self):
        self.assertEqual(run(rates=[0.5, 1, 0, None, 0.004, 0.6249])["percent"], ["50%", "100%", "0%", "", "<1%", "62%"])

    def test_page_visits_are_a_count_and_never_a_rate(self):
        self.assertEqual(run(views=[0, 1, 248, None, -1])["visits"],
                         ["0 page visits, all time", "1 page visit, all time", "248 page visits, all time",
                          "0 page visits, all time", ""])
        self.assertNotIn("%", LOGIC[LOGIC.index("export function visitsText"):])


@unittest.skipIf(NODE is None, "node is not installed; cannot run the dashboard's JavaScript")
class TheSessionsList(unittest.TestCase):
    ROWS = [
        session("next", NOW + 7200, registered=12),
        session("soon", NOW + 1200, registered=38, frozen=True, booked=True, seat_limit=50),
        session("running", NOW - 600, registered=5, frozen=True, phase="live"),
        session("yesterday", NOW - 86_400, registered=25, frozen=True, phase="ended", buyers=3),
        session("last_week", NOW - 7 * 86_400, registered=9, phase="ended"),
        session("kept", NOW + 90_000, registered=4, on_schedule=False, registration="closed"),
        session("called_off", NOW + 50_000, registered=2, status="cancelled"),
        session("empty", NOW + 200_000),
    ]

    @classmethod
    def setUpClass(cls):
        cls.shown = run(rows=cls.ROWS, now=NOW)

    def test_upcoming_and_completed_are_apart_and_each_in_time_order(self):
        """§15.3-5. A session that is on now is upcoming; completed runs most recent first."""
        self.assertEqual(self.shown["upcoming"], ["running", "soon", "next", "called_off", "kept", "empty"])
        self.assertEqual(self.shown["completed"], ["yesterday", "last_week"])

    def test_locked_is_the_stored_state_and_promises_no_minutes(self):
        """§15.1: shown from the session's record, never from a countdown; no "30 minutes"."""
        self.assertEqual(self.shown["rows"]["soon"]["tags"], ["Locked"])
        self.assertEqual(self.shown["rows"]["next"]["tags"], [])
        self.assertIn("can no longer change", self.shown["rows"]["soon"]["note"])
        self.assertNotRegex(LOGIC + LIST, r"30 minutes|starts in")
        self.assertIn("else if (row.frozen) tags.push", LOGIC)
        self.assertNotIn("FREEZE", LOGIC)

    def test_a_session_kept_from_an_earlier_schedule_says_so(self):
        row = self.shown["rows"]["kept"]
        self.assertEqual(row["tags"], ["Earlier schedule"])
        self.assertIn("takes no new registrations", row["note"])

    def test_a_cancelled_session_is_marked_and_explains_nothing_else(self):
        self.assertEqual((self.shown["rows"]["called_off"]["tags"], self.shown["rows"]["called_off"]["note"]), (["Cancelled"], ""))

    def test_registered_reads_as_in_the_mock_up(self):
        self.assertEqual(self.shown["rows"]["soon"]["registered"], "38 registered of 50")
        self.assertEqual(self.shown["rows"]["next"]["registered"], "12 registered")
        self.assertEqual(self.shown["rows"]["empty"]["registered"], "No one registered yet")

    def test_cancelling_still_asks_and_says_who_is_told(self):
        """§15.3-6: explicit confirmation kept. The words are the ones the Events editor always asked."""
        self.assertIn("The 38 people registered will be emailed and their calendar entry removed.",
                      self.shown["rows"]["soon"]["question"])
        self.assertIn("A cancelled session cannot be reopened.", self.shown["rows"]["empty"]["question"])
        self.assertIn("if (!again && !(await asking.ask(cancelDialog(row)))) return;", LIST)
        self.assertNotIn("globalThis.confirm", LIST)

    def test_view_registrants_opens_the_leads_screens_own_filter(self):
        self.assertEqual(self.shown["intent"], {"session": "ev_1::occ_9"})
        self.assertIn("navigateTo('leads', registrantsIntent(eventId, row.occurrence_id))", LIST)
        leads = read("components/Leads.vue")
        self.assertIn("store.filterSession = String(intent.session);", leads)
        self.assertIn('const [eventId, occurrenceId] = String(state.filterSession).split("::");', read("stores/leads.js"))

    def test_a_recount_is_reported_in_words_and_changes_nothing(self):
        said = run(recounts=[{"matches": True, "differences": []},
                             {"matches": False, "differences": [{"name": "n_live_attended", "stored": 9, "computed": 2}]}])["recounts"]
        self.assertEqual(said[0], "Checked: these figures match this session's registrations and orders.")
        self.assertIn("1 figure for this session does not match", said[1])
        self.assertIn("Nothing has been changed.", said[1])
        self.assertIn("store.loadSessions(props.eventId, { recount: row.occurrence_id })", LIST)


class OneImplementationOfEachThing(unittest.TestCase):
    """Nothing the management screen shows is a second copy of something the dashboard already had."""

    def test_the_publish_panel_is_the_review_steps(self):
        self.assertIn("<PublishPanel />", MANAGE)
        self.assertIn("<PublishPanel v-else show-save />", read("components/events/builder/StepReview.vue"))
        for text in (MANAGE, BUILDER):
            self.assertNotIn("readiness.checks", text)
            self.assertNotIn('@click="publish"', text)
        self.assertEqual(PANEL.count('@click="publish"'), 1)

    def test_both_screens_unpublish_through_the_one_protected_function(self):
        """Plan §25.21 (D7). The Review step and the management screen mount the same panel, whose one
        Unpublish button calls the builder's one handler, which calls the composable's one function: the
        one that asks the server before it touches the page. Nothing else takes a webinar's page down."""
        self.assertEqual(PANEL.count('@click="unpublish"'), 1)
        for name, text in (("WebinarManage", MANAGE), ("StepReview", read("components/events/builder/StepReview.vue"))):
            self.assertIn("<PublishPanel", text, name)
            self.assertNotIn("unpublish", text.split("<PublishPanel", 1)[1].split("/>", 1)[1].replace("Unpublish", ""), name)
        self.assertEqual(BUILDER.count("await unpublishWebinar(state, deps);"), 1)
        self.assertIn("unpublish as unpublishWebinar,", BUILDER)
        source = read("composables/webinarBuilder.js")
        body = source[source.index("export async function unpublish(state, deps) {"):source.index("// Reopening: the documents are the truth")]
        ask, page_down = body.index('await saveDraft(state, deps, { status: "draft" });'), body.index('status: "draft", updated_at: deps.now()')
        self.assertLess(ask, page_down, "the server is asked before the page is touched")
        self.assertIn('if (problem.code !== "webinar_page_published") throw problem;', body)
        self.assertEqual(source.count('status: "draft", updated_at: deps.now()'), 1, "one place takes a page down")

    def test_the_session_list_is_the_events_editors(self):
        self.assertIn('<SessionList v-if="isSaved" :key="editing.event_id" :event-id="editing.event_id"\n'
                      '                     :figures="editing.delivery === \'auto\'" @loaded="onSessionsLoaded" @cancelled="onSessionCancelled" />', EVENTS)
        self.assertIn('<SessionList :event-id="state.form.event_id" grouped', MANAGE)
        for text in (EVENTS, MANAGE):
            self.assertNotIn("cancelSession", text)
            self.assertNotIn("event-booked-row", text)

    def test_the_rows_are_the_review_steps_rows(self):
        self.assertIn("reviewRows(state, { products: products.value, sites: sites.value, hostOf })", MANAGE)
        self.assertIn('@click="goTo(row.step)">Edit</button>', MANAGE)
        self.assertIn("leaveFor('landingPages', { pageId: state.resources.page.id })", MANAGE)

    def test_no_figure_is_computed_in_a_component(self):
        """§15.3-8: numbers come from server state. The components divide, add and round nothing."""
        for name, text in (("WebinarManage", MANAGE), ("SessionList", LIST), ("PerformanceFigures", FIGURES),
                           ("PerformancePanel", PERFORMANCE), ("Events", EVENTS)):
            template = text.split("<script setup>")[0]
            self.assertNotRegex(template, r"\{\{[^}]*[/*][^}]*\}\}", name)
            # The one clock read (the list's "now" when the server sends none) is not a figure.
            self.assertNotIn("Math.", text.replace("Math.floor(Date.now() / 1000)", ""), name)
            self.assertNotIn("toFixed", text, name)
        self.assertIn("performance.value = body.performance || null;", MANAGE)

    def test_the_composable_adds_nothing_the_server_reports(self):
        self.assertNotRegex(LOGIC, r"n_(buyers|purchases|live|replay)_")
        self.assertNotIn(".reduce(", LOGIC)

    def test_money_is_called_what_it_is(self):
        """Author, 2026-12-18: total paid is what customers were charged, tax included; net collected is
        after refunds; neither is called revenue or earnings."""
        self.assertIn('>Total paid</span></th>', FIGURES)
        self.assertIn('>Net collected</span></th>', FIGURES)
        self.assertIn("Total paid is what customers were charged, including any tax. Net collected is total paid less refunds.", FIGURES)
        self.assertIn("Neither is your earnings", FIGURES)
        for name, text in (("WebinarManage", MANAGE), ("SessionList", LIST), ("PerformanceFigures", FIGURES)):
            shown = text.split("<script setup>")[0].replace("Neither is your earnings", "")
            self.assertNotRegex(shown, r"(?i)revenue|earnings|profit|net sales|net revenue", name)
        self.assertNotRegex(LOGIC.replace("net_sales", ""), r"(?i)revenue|earn|profit")
        self.assertIn("} net collected`", LOGIC)

    def test_test_and_live_are_said_wherever_a_figure_is(self):
        self.assertIn('Performance <small>({{ mode === "live" ? "live" : "test" }} mode)</small>', PERFORMANCE)
        self.assertIn(':mode="deps.mode"', MANAGE)
        self.assertIn('<small>({{ state.mode === "live" ? "live" : "test" }} mode)</small>', LIST)
        self.assertIn('{{ deps.mode === "live" ? "Live mode" : "Test mode" }}', MANAGE)

    def test_no_word_implies_a_presenter(self):
        for name, text in (("WebinarManage", MANAGE), ("SessionList", LIST), ("PerformanceFigures", FIGURES),
                           ("PerformancePanel", PERFORMANCE), ("logic", LOGIC)):
            shown = "\n".join(line for line in text.split("\n") if "===" not in line and "is-" not in line and "mode" not in line.lower())
            self.assertNotRegex(shown, r"[Aa]ttended live|live session|goes live|Live now", name)


@unittest.skipIf(NODE is None, "node is not installed; cannot run the dashboard's JavaScript")
class TheAdvancedEditorShowsTheSameAnalytics(unittest.TestCase):
    """The author's P6 refinement (2026-12-20, plan §26.14): the two ways into an automated webinar show
    the same figures, from the same answer, through the same components."""

    @classmethod
    def setUpClass(cls):
        store = scripted_run()
        cls.report = wp.with_unique_buyers(wp.session_performance(store.get(TENANT, KEY)),
                                           wp.unique_buyers(store.query(TENANT, "SITTINGBUYER#test#evt_1#"))["occ_1"])
        cls.shown = run(performance=cls.report)

    # -- one panel, two screens ---------------------------------------------------------------------
    def test_the_panel_is_one_component_mounted_by_both(self):
        self.assertIn("<PerformancePanel :performance=\"performance\" :mode=\"deps.mode\"", MANAGE)
        self.assertIn("<PerformancePanel v-if=\"isSaved && editing.delivery === 'auto'\"", EVENTS)
        self.assertEqual(PERFORMANCE.count("<PerformanceFigures "), 1)
        for name, text in (("WebinarManage", MANAGE), ("Events", EVENTS)):
            self.assertNotIn("<PerformanceFigures", text, name)
            self.assertNotIn("summaryCards", text, name)
            self.assertNotIn("salesRows", text, name)

    def test_in_the_editor_it_sits_immediately_above_the_sessions(self):
        panel, sessions = EVENTS.index("<PerformancePanel"), EVENTS.index("<SessionList")
        self.assertLess(panel, sessions)
        between = EVENTS[EVENTS.index("/>", panel) + 2:sessions]
        self.assertEqual(between.strip(), "", "nothing between the panel and the list")
        self.assertLess(EVENTS.index("<ScheduleEditor"), panel, "the configuration is where it was, above")

    def test_it_uses_the_answer_the_list_already_loaded(self):
        """One request, one calculation: the editor fetches nothing for the figures."""
        script = EVENTS.split("<script setup>")[1]
        self.assertIn("performance: body?.performance || null", script)
        self.assertNotIn("/sessions", script)
        self.assertNotIn("loadSessions", script)
        self.assertNotIn("/sessions", PERFORMANCE.split("<script setup>")[1])
        self.assertEqual(read("stores/events.js").count("/sessions`"), 1, "one place asks for the sessions answer")

    def test_another_events_figures_are_never_shown(self):
        script = EVENTS.split("<script setup>")[1]
        self.assertIn("sessionAnswer.value.eventId === editing.value?.event_id ? sessionAnswer.value.performance : null", script)

    def test_it_does_not_depend_on_the_builder_or_on_readiness(self):
        mount = EVENTS[EVENTS.index("<PerformancePanel"):EVENTS.index("/>", EVENTS.index("<PerformancePanel"))]
        for word in ("status", "readiness", "builder", "published"):
            self.assertNotIn(word, mount, word)
        self.assertIn(":figures=\"editing.delivery === 'auto'\"", EVENTS)

    def test_the_mode_is_the_answers_own(self):
        self.assertIn('sessionMode.value = body?.mode === "live" ? "live" : "test";', EVENTS)
        self.assertIn(':mode="sessionMode"', EVENTS)

    # -- the editor's list keeps what it had and gains figures, registrants and history -------------
    def test_the_flat_list_keeps_its_heading_its_rows_and_its_cancel_button(self):
        self.assertIn('{{ grouped ? "Sessions" : "Booked and upcoming sessions" }}', LIST)
        self.assertIn('if (!props.grouped) {', LIST)
        self.assertIn('{ key: "all", label: "", rows: state.rows }', LIST)
        self.assertIn(":class=\"grouped ? 'link-action session-cancel' : 'danger-action secondary-action compact'\"", LIST)
        self.assertIn("<template v-else>{{ row.registered }} registered{{ row.seat_limit ? ` of ${row.seat_limit}` : \"\" }}</template>", LIST)

    def test_figures_and_registrants_are_offered_in_both_arrangements(self):
        self.assertIn("const detailed = computed(() => props.grouped || props.figures);", LIST)
        self.assertIn('<button v-if="detailed && row.performance" type="button" class="link-action"', LIST)
        self.assertIn('<button v-if="detailed && row.registered && navigateTo" type="button" class="link-action"', LIST)
        self.assertIn("navigateTo('leads', registrantsIntent(eventId, row.occurrence_id))", LIST)

    def test_an_event_that_is_not_an_automated_webinar_gets_the_list_exactly_as_before(self):
        self.assertIn("const earlier = props.figures ? withHistory([], state.history) : [];", LIST)
        self.assertIn("figures: { type: Boolean, default: false },", LIST)

    def test_earlier_sessions_follow_without_repeating_one(self):
        done = [session("occ_b", NOW - 7200), session("occ_a", NOW - 90_000)]
        history = {"sessions": [session("occ_a", NOW - 90_000), session("occ_old", NOW - 900_000)], "more": 3}
        shown = run(history=history, completed=done)
        self.assertEqual(shown["withHistory"], ["occ_b", "occ_a", "occ_old"])
        self.assertEqual(shown["more"], "3 earlier sessions are not listed. Their sales are in the totals above.")
        self.assertEqual(run(history={"sessions": [], "more": 1})["more"], "1 earlier session is not listed. Their sales are in the totals above.")
        self.assertEqual(run(history={"sessions": [], "more": 0})["more"], "")

    # -- the totals row -----------------------------------------------------------------------------
    def test_the_total_row_is_the_servers_totals(self):
        totals, served = self.shown["totals"], self.report["totals"]
        self.assertEqual(totals["purchases"], served["purchases"])
        self.assertEqual(totals["purchases"], 4)
        self.assertIn("524.00", totals["paid"])                  # 99 + 199 + 199 + 27
        self.assertIn("325.00", totals["net"])                   # less the refunded 199
        self.assertIn("1 refunded", totals["refunded"])

    def test_buyers_in_the_total_are_people_not_the_rows_added_up(self):
        store = scripted_run()
        from tests.test_webinar_performance import _buy
        from stripe_link.domain import webinar_sales as ws
        _buy(store, "ord_5", "lead_1", ws.SOURCE_POST_REGISTRATION, ws.BASIS_REGULAR, 2700)
        report = wp.with_unique_buyers(wp.session_performance(store.get(TENANT, KEY)),
                                       wp.unique_buyers(store.query(TENANT, ws.event_buyers_prefix("test", "evt_1")))["occ_1"])
        shown = run(performance=report)
        self.assertEqual(sum(row["buyers"] for row in shown["sales"]), 4)
        self.assertEqual(shown["totals"]["buyers"], "3")

    def test_without_the_servers_count_the_cell_is_empty_never_a_sum(self):
        report = wp.session_performance(scripted_run().get(TENANT, KEY))
        self.assertNotIn("buyers", report["totals"])
        self.assertEqual(run(performance=report)["totals"]["buyers"], "")
        body = LOGIC[LOGIC.index("export function salesTotals"):LOGIC.index("export const COLUMN_HELP")]
        self.assertNotIn("sources", body)
        self.assertNotIn("+", body.replace("`${", ""))

    def test_no_sales_no_total_row(self):
        self.assertIsNone(run(performance=wp.performance({}, registered=3))["totals"])
        self.assertIn('<tfoot v-if="totals">', FIGURES)
        self.assertIn('<th scope="row">Total</th>', FIGURES)

    # -- what the columns mean ----------------------------------------------------------------------
    def test_net_collected_says_whether_fees_are_deducted(self):
        text = self.shown["help"]["net"]
        self.assertIn("Total paid less refunds.", text)
        self.assertIn("Processing fees and platform fees are NOT deducted", text)
        self.assertIn(':title="help.net"', FIGURES)
        self.assertIn(":aria-label=\"`Net collected. ${help.net}`\"", FIGURES)
        self.assertIn('tabindex="0"', FIGURES)
        self.assertNotRegex(" ".join(self.shown["help"].values()), r"(?i)revenue|earn|profit")

    def test_buyers_says_exactly_what_is_counted(self):
        text = self.shown["help"]["buyers"]
        self.assertIn("Registrations that bought, not purchases.", text)
        self.assertIn("Someone registered for two sessions counts once for each registration.", text)

    def test_the_sentence_under_the_table_still_says_it_without_a_pointer(self):
        """A tooltip is not reachable on a phone: the same fact stays written under the table."""
        self.assertIn("processing fees and platform fees are not deducted here.", FIGURES)

    # -- contrast -----------------------------------------------------------------------------------
    def test_secondary_analytics_text_is_the_readable_grey(self):
        """`--text-muted` (#9ca3af) is 2.5:1 on white; `--muted` (#6b7280) is 4.8:1."""
        for name, text in (("PerformanceFigures", FIGURES), ("PerformancePanel", PERFORMANCE)):
            self.assertNotIn("var(--text-muted)", text.split("<style scoped>")[1], name)
        style = LIST.split("<style scoped>")[1]
        self.assertNotIn("var(--text-muted)", style)
        styles = read("styles.css")
        self.assertIn("--muted: #6b7280;", styles)
        self.assertIn("--text-muted: #9ca3af;", styles)


class EveryReadinessFailureNamesItsFix(unittest.TestCase):
    """P6's first acceptance line. The rows of §9.2 are tested one by one where they were built
    (test_webinar_builder_backend.py: ReadinessTests, RecordingReadinessTests and the publish refusals);
    this holds the whole function to it, so a failing line added later cannot arrive without a fix."""

    def test_no_failing_line_is_written_without_a_fix_and_a_step(self):
        import ast
        source = (ROOT / "src" / "stripe_link" / "domain" / "webinar_readiness.py").read_text(encoding="utf-8")
        failing = [node for node in ast.walk(ast.parse(source))
                   if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_line"
                   and len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and node.args[1].value is False]
        self.assertGreaterEqual(len(failing), 15)
        for call in failing:
            named = {keyword.arg for keyword in call.keywords}
            self.assertLessEqual({"fix", "step"}, named, f"webinar_readiness.py line {call.lineno}")

    def test_the_screen_shows_the_fix_and_opens_its_step(self):
        self.assertIn('<small v-if="!check.ok && check.fix"> {{ check.fix }}</small>', PANEL)
        self.assertIn('@click="goTo(check.step)">Fix</button>', PANEL)

    def test_one_failing_line_is_enough_to_refuse(self):
        from stripe_link.domain.webinar_readiness import refusal_text
        result = {"ready": False, "checks": [{"key": "page", "ok": False, "text": "The landing page is not on a Site.",
                                              "fix": "Choose a Site.", "step": 5}]}
        self.assertEqual(refusal_text(result),
                         "This webinar is not ready to publish. The landing page is not on a Site. Choose a Site.")


class ACreatedWebinarOpensOnItsManagementScreen(unittest.TestCase):
    def test_a_new_or_unfinished_webinar_still_opens_on_the_steps(self):
        self.assertIn('const view = ref(props.event && state.created ? "manage" : "wizard");', BUILDER)
        self.assertIn('const managing = computed(() => view.value === "manage" && state.created && !loading.value);', BUILDER)

    def test_every_way_into_a_step_leaves_the_overview_and_one_button_returns(self):
        go = BUILDER[BUILDER.index("function goTo(step) {"):BUILDER.index("async function manage()")]
        self.assertIn('view.value = "wizard";', go)
        # On every step since plan §26.31 (it was the Review step's only): tests/test_webinar_back_to_overview.py.
        self.assertIn('<button v-if="state.created" class="secondary-action webinar-overview" type="button"', BUILDER)

    def test_the_overview_saves_nothing_by_itself(self):
        """Leaving for another screen from the overview has nothing typed to save."""
        # From its steps a webinar that exists saves everything first, or stays (§26.82).
        self.assertIn("if (!managing.value && !(await leaveSteps(saveAndCloseSteps))) return;", BUILDER)
        self.assertIn("} else if (state.step < 6 && !(await save())) return;", BUILDER)
        manage = BUILDER[BUILDER.index("async function manage()"):BUILDER.index("// LEAVING THE STEPS OF A WEBINAR THAT EXISTS")]
        self.assertNotIn("save(", manage)

    def test_a_cancellation_from_the_overview_keeps_the_builders_revision_current(self):
        adopt = BUILDER[BUILDER.index("adoptEvent: (saved) => {"):]
        adopt = adopt[:adopt.index("},")]
        self.assertIn("if (saved?.event_id !== state.form.event_id) return;", adopt)
        self.assertIn("state.event = saved;", adopt)
        self.assertIn("eventsStore.upsert(saved);", adopt)
        self.assertIn("adoptEvent(body?.event);", MANAGE)

    def test_the_wizard_rail_is_not_shown_over_the_overview(self):
        self.assertIn('<div v-if="!managing" class="webinar-builder-steps">', BUILDER)


class TheWordsMovedWithoutChanging(unittest.TestCase):
    """eventSessions.js is Events.vue's own code, lifted: the strings a tenant already reads."""

    def test_the_session_states(self):
        for text in ('return "cancelled";', 'return "in progress";', 'return "over";',
                     '"kept from an earlier schedule, closed to new sign-ups"', 'return "full";'):
            self.assertIn(text, WORDS)

    def test_the_undelivered_mail_and_checkout_sentences(self):
        for text in ('"The day-before reminder" : "The one-hour reminder"', "could not be sent after ${item.attempts} tries.",
                     '"The cancellation notice" : "The updated calendar entry"', "is still going out.",
                     "Nothing is refunded automatically: review it in your Stripe dashboard."):
            self.assertIn(text, WORDS)

    def test_the_editor_no_longer_carries_a_copy(self):
        for name in ("function sessionLabel", "function sessionProblems", "function formatMoney", "function sessionUnfinished"):
            self.assertNotIn(name, EVENTS)
            self.assertIn("export " + name, WORDS)


if __name__ == "__main__":
    unittest.main()
