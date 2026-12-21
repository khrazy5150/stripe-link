"""What a webinar's engagement figures mean (plans/WEBINAR_SALES.md §26.42).

Eight things are kept apart: registration, admission, live attendance, time present in the room, the
recording actually played during the session, explicitly entering the replay, a watched replay, and the
replay actually played. These tests hold the last four, the two after-session stages, and how a session's
figures are labelled when they were not all collected this way.
"""
from __future__ import annotations

import json
import unittest

from stripe_link.domain import leads as leads_domain
from stripe_link.domain import webinar_performance as perf
from stripe_link.domain import webinar_sales as ws
from stripe_link.domain.leads import LIVE_PLAYBACK, REPLAY_PLAYBACK, fold_playback, playback_seconds, playback_summary
from stripe_link.runtime import html as page_html

from tests import test_webinar_cancelled_link as cl
from tests.test_registrant_checkout import START as BUY_START
from tests.test_registrant_checkout import TENANT as BUY_TENANT
from tests.test_registrant_checkout import RegistrantCheckoutCase
from tests.test_webinar_room_state import START, TENANT, World

END = START + 3600          # the World's session is an hour long, with a one-day replay
NEW = {"rt": ws.RUNTIME_VERSION, "visit": "v1"}


def setUpModule():
    from tests import test_registrant_checkout as rc
    rc._RETURN_HOSTS.start()


def tearDownModule():
    from tests import test_registrant_checkout as rc
    rc._RETURN_HOSTS.stop()


def fold(record, visit, played, now, bound=10_000, **more):
    return fold_playback(record, visit=visit, played=played, now=now, bound=bound, **more)


class FoldingPlaybackTests(unittest.TestCase):
    def play(self, record, visit, start, seconds, bound=10_000):
        """A visit first heard at `start`, then reporting `seconds` played `seconds` later."""
        record = fold(record, visit, 0, start, bound) or record
        return fold(record, visit, seconds, start + seconds, bound) or record

    def test_a_visit_reports_a_running_count_and_the_highest_is_kept(self):
        record = fold(None, "a", 0, 100)
        record = fold(record, "a", 30, 130)
        self.assertEqual(record["played_seconds"], 30)
        self.assertIsNone(fold(record, "a", 30, 131), "a duplicate changes nothing")
        self.assertIsNone(fold(record, "a", 12, 140), "nor does one that arrives out of order")
        self.assertEqual(fold(record, "a", 60, 160)["played_seconds"], 60)

    def test_visits_add_up(self):
        record = self.play(None, "a", 100, 40)
        record = self.play(record, "b", 500, 25)
        self.assertEqual(record["played_seconds"], 65)

    def test_a_visit_cannot_have_played_longer_than_it_has_existed(self):
        record = fold(None, "a", 5000, 100)
        self.assertEqual(record["played_seconds"], leads_domain.PLAYBACK_VISIT_SLACK_SECONDS)
        record = fold(record, "a", 5000, 160)
        self.assertEqual(record["played_seconds"], 60 + leads_domain.PLAYBACK_VISIT_SLACK_SECONDS)

    def test_eight_visits_are_kept_and_the_total_never_falls_when_one_is_folded_away(self):
        record, totals = None, []
        for index in range(12):
            record = self.play(record, f"v{index}", 1000 * index, 20)
            totals.append(record["played_seconds"])
            self.assertLessEqual(len(record["visits"]), leads_domain.PLAYBACK_VISITS_KEPT)
        self.assertEqual(totals, sorted(totals))
        self.assertEqual(record["played_seconds"], 240)
        self.assertEqual(record["base"], 80)
        self.assertEqual(record["consolidated"], ["v0", "v1", "v2", "v3"])

    def test_a_late_beacon_from_a_visit_already_folded_away_is_not_counted_again(self):
        record = None
        for index in range(10):
            record = self.play(record, f"v{index}", 1000 * index, 20)
        self.assertIn("v0", record["consolidated"])
        self.assertIsNone(fold(record, "v0", 900, 20_000))

    def test_two_tabs_at_once_cannot_take_the_total_past_the_aggregate_bound(self):
        record = fold(None, "a", 0, 100, bound=10)
        record = fold(record, "b", 0, 100, bound=10)
        record = fold(record, "a", 300, 400, bound=310)
        record = fold(record, "b", 300, 400, bound=310)
        self.assertEqual(record["played_seconds"], 310, "600 reported; no more than the time there was")

    def test_the_total_does_not_fall_when_a_later_bound_is_tighter(self):
        record = fold(fold(None, "a", 0, 100), "a", 200, 300, bound=500)
        again = fold(record, "a", 210, 310, bound=50)
        self.assertEqual(again["played_seconds"], 200)

    def test_no_visit_id_is_no_measurement(self):
        for visit in ("", None, "has space", "x" * 40, "a-b"):
            with self.subTest(visit=visit):
                self.assertIsNone(fold(None, visit, 30, 100))

    def test_every_change_moves_the_revision(self):
        first = fold(None, "a", 0, 100)
        self.assertEqual((first["rev"], fold(first, "a", 9, 110)["rev"]), (1, 2))

    def test_unmeasured_is_not_zero(self):
        self.assertIsNone(playback_seconds({}, LIVE_PLAYBACK))
        self.assertIsNone(playback_seconds({"attendance": {"watched_seconds": 900}}, LIVE_PLAYBACK))
        self.assertEqual(playback_seconds({LIVE_PLAYBACK: fold(None, "a", 0, 100)}, LIVE_PLAYBACK), 0)

    def test_an_average_is_over_those_measured_and_absent_when_nobody_was(self):
        measured = {LIVE_PLAYBACK: fold(fold(None, "a", 0, 100), "a", 90, 190)}
        self.assertEqual(playback_summary([measured, {}, {}], LIVE_PLAYBACK),
                         {"measured": 1, "of": 3, "total_seconds": 90, "average_seconds": 90})
        self.assertEqual(playback_summary([{}, {}], REPLAY_PLAYBACK),
                         {"measured": 0, "of": 2, "total_seconds": None, "average_seconds": None})


class TheScheduledSessionTests(World):
    def lead(self):
        return self.leads.get(TENANT, "lead_1")

    def sitting(self):
        return self.store.get(TENANT, self.key) or {}

    def test_playback_is_recorded_beside_presence_and_presence_keeps_its_meaning(self):
        self.beacon(position=5, played=5, **NEW)
        self.now = START + 60
        self.beacon(position=20, played=12, **NEW)     # in the room 30 s; the recording moved 12 s
        lead = self.lead()
        self.assertEqual(lead["attendance"]["watched_seconds"], 30, "time present, as it always was")
        self.assertEqual(lead[LIVE_PLAYBACK]["played_seconds"], 12)
        self.assertEqual(lead[LIVE_PLAYBACK]["furthest_position"], 20)

    def test_a_request_that_only_asks_what_to_show_measures_nothing(self):
        self.beacon(action="room", played=40, **NEW)
        self.assertNotIn(LIVE_PLAYBACK, self.lead())

    def test_live_playback_cannot_exceed_the_time_since_admission(self):
        self.beacon(position=5, played=0, **NEW)                  # let in at +30
        self.beacon(position=5, played=0, rt=2, visit="v2")
        self.now = START + 90
        self.beacon(position=60, played=60, **NEW)
        self.beacon(position=60, played=60, rt=2, visit="v2")
        self.assertEqual(self.lead()[LIVE_PLAYBACK]["played_seconds"],
                         60 + leads_domain.PLAYBACK_VISIT_SLACK_SECONDS, "two tabs, one stretch of time")

    def test_an_older_page_is_still_attendance_but_is_not_measured_and_is_marked_once(self):
        self.beacon(position=5, played=5)
        self.beacon(position=35, played=35)
        lead, sitting = self.lead(), self.sitting()
        self.assertNotIn(LIVE_PLAYBACK, lead)
        self.assertEqual((sitting["n_live_attended"], sitting["n_older_runtime"]), (1, 1))
        self.assertEqual(ws.metrics_quality(sitting), ws.METRICS_MIXED)

    def test_a_current_page_marks_nothing(self):
        self.beacon(position=5, played=5, **NEW)
        self.assertNotIn("n_older_runtime", self.sitting())
        self.assertEqual(ws.metrics_quality(self.sitting()), ws.METRICS_CURRENT)

    def test_measuring_does_not_put_back_what_another_writer_wrote(self):
        self.beacon(position=5, played=5, **NEW)
        stored = self.leads.documents[(TENANT, "lead_1")]
        stored["purchases"] = [{"product_id": "prod_course"}]
        admitted = stored[ws.ADMITTED_AT]
        self.now = START + 60
        self.beacon(position=30, played=30, **NEW)
        lead = self.lead()
        self.assertEqual(lead["purchases"], [{"product_id": "prod_course"}])
        self.assertEqual(lead[ws.ADMITTED_AT], admitted)
        self.assertEqual(lead[LIVE_PLAYBACK]["played_seconds"], 30)

    def test_a_measurement_that_fails_does_not_cost_the_viewer_the_room(self):
        self.beacon(position=5, played=5, **NEW)
        self.now = START + 60
        original = ws.record_playback
        ws.record_playback = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("store down"))
        try:
            room = self.beacon(position=30, played=30, **NEW)["room"]
        finally:
            ws.record_playback = original
        self.assertEqual(room["phase"], "live")
        self.assertIn("recording", room)


class WritingPlaybackTests(World):
    def record(self, lead, played, now, visit="v1"):
        return ws.record_playback(self.store, lead, LIVE_PLAYBACK, visit=visit, played=played, now=now, bound=10_000,
                                  reread=self.leads.get)

    def test_a_write_that_loses_is_read_again_and_made_once_more(self):
        lead = self.record(self.leads.get(TENANT, "lead_1"), 0, 100)
        stale = dict(lead)
        self.record(lead, 0, 100, visit="v2")                       # another tab wrote in between
        after = self.record(stale, 40, 140)
        stored = self.leads.get(TENANT, "lead_1")
        self.assertEqual(sorted(stored[LIVE_PLAYBACK]["visits"]), ["v1", "v2"], "neither tab's visit is lost")
        self.assertEqual(stored[LIVE_PLAYBACK]["played_seconds"], 40)
        self.assertEqual(after[LIVE_PLAYBACK], stored[LIVE_PLAYBACK])

    def test_losing_twice_drops_the_write_and_the_next_beacon_carries_it(self):
        lead = self.record(self.leads.get(TENANT, "lead_1"), 0, 100)
        calls = {"n": 0}
        real = self.store.transact

        def lose(writes):
            calls["n"] += 1
            raise ws.Conflict("lost")
        self.store.transact = lose
        self.record(lead, 40, 140)
        self.store.transact = real
        self.assertEqual(calls["n"], 2)
        self.assertEqual(self.leads.get(TENANT, "lead_1")[LIVE_PLAYBACK]["played_seconds"], 0)
        self.record(self.leads.get(TENANT, "lead_1"), 70, 170)     # cumulative: nothing was lost for good
        self.assertEqual(self.leads.get(TENANT, "lead_1")[LIVE_PLAYBACK]["played_seconds"], 70)

    def test_nothing_is_written_for_a_duplicate(self):
        lead = self.record(self.leads.get(TENANT, "lead_1"), 0, 100)
        lead = self.record(lead, 30, 130)
        before = self.store.transactions
        self.record(lead, 30, 131)
        self.assertEqual(self.store.transactions, before)


class AfterTheSessionTests(World):
    def setUp(self):
        super().setUp()
        self.beacon(position=5, played=5, **NEW)        # attended, and the session is frozen by this code
        self.now = END + 120

    def sitting(self):
        return self.store.get(TENANT, self.key)

    def replay_counters(self):
        return {key: value for key, value in self.sitting().items() if key.startswith("n_replay")}

    def test_staying_on_the_page_after_the_session_is_not_the_replay(self):
        """The defect (DEV, 2026-12-20): a tab left open counted as replay opened, watched and offer seen."""
        for _ in range(3):
            self.beacon(action="room", screen="ended", played=1800, position=1700, offer_seen=True, **NEW)
            self.now += 30
        self.assertEqual(self.replay_counters(), {})
        self.assertNotIn(REPLAY_PLAYBACK, self.leads.get(TENANT, "lead_1"))
        self.assertEqual(self.sitting()["n_after_session_offer_seen"], 1, "its own stage, counted once")

    def test_the_seconds_played_during_the_session_are_not_seconds_of_replay(self):
        self.beacon(action="room", played=1800, replay=True, replay_played=0, **NEW)
        self.assertEqual(self.replay_counters(), {"n_replay_opened": 1})

    def test_entering_the_replay_then_playing_it_is_a_watched_replay(self):
        entered = {"action": "room", "replay": True, **NEW}
        self.beacon(**entered, replay_played=0)
        self.now += 20
        self.beacon(**entered, replay_played=18, position=18)
        self.now += 700
        self.beacon(**entered, replay_played=640, position=640, offer_seen=True)
        self.beacon(**entered, replay_played=640, position=640, offer_seen=True)
        self.assertEqual(self.replay_counters(), {"n_replay_opened": 1, "n_replay_watched": 1, "n_replay_pitch": 1,
                                                  "n_replay_offer_seen": 1})
        self.assertNotIn("n_after_session_offer_seen", self.sitting(), "seen IN the replay is not seen outside it")
        self.assertEqual(self.leads.get(TENANT, "lead_1")[REPLAY_PLAYBACK]["played_seconds"], 640)

    def test_replay_playback_cannot_exceed_the_time_since_the_replay_was_entered(self):
        entered = {"action": "room", "replay": True, **NEW}
        self.beacon(**entered, replay_played=0)
        self.now += 100
        self.beacon(**entered, replay_played=9000)
        self.assertEqual(self.leads.get(TENANT, "lead_1")[REPLAY_PLAYBACK]["played_seconds"],
                         100 + leads_domain.PLAYBACK_VISIT_SLACK_SECONDS)

    def test_replay_playback_may_run_longer_than_the_recording(self):
        """A duration, not coverage: watching the opening three times is three times the seconds."""
        entered = {"action": "room", "replay": True, **NEW}
        self.beacon(**entered, replay_played=0)
        self.now += 5000                                  # the recording is 3600 s long
        self.beacon(**entered, replay_played=4800, position=300)
        self.assertEqual(self.leads.get(TENANT, "lead_1")[REPLAY_PLAYBACK]["played_seconds"], 4800)

    def test_an_older_page_cannot_claim_the_replay_and_is_marked(self):
        self.beacon(action="room", played=400, position=700, offer_seen=True)
        self.beacon(action="room", played=400, position=700, offer_seen=True, replay=True, replay_played=400)
        sitting = self.sitting()
        self.assertEqual(self.replay_counters(), {})
        self.assertNotIn("n_after_session_offer_seen", sitting)
        self.assertEqual(sitting["n_older_runtime"], 1)
        self.assertEqual(ws.metrics_quality(sitting), ws.METRICS_MIXED)

    def test_nothing_is_counted_once_the_replay_has_closed(self):
        self.now = END + 86_400 + 1
        self.beacon(action="room", replay=True, replay_played=900, offer_seen=True, **NEW)
        self.assertEqual(self.replay_counters(), {})
        self.assertNotIn("n_after_session_offer_seen", self.sitting())


class StageRulesTests(unittest.TestCase):
    def test_every_stage_has_a_label_and_the_new_ones_are_not_replay_stages(self):
        self.assertEqual(set(ws.FLAGS), set(ws.FLAG_LABELS))
        for flag in ("after_session_offer_seen", "after_session_clicked", "older_runtime"):
            self.assertIn(flag, ws.FLAGS)
            self.assertNotIn("replay", flag)

    def test_where_a_checkout_was_started(self):
        self.assertEqual(ws.click_flags(ws.SOURCE_ROOM), ["live_clicked"])
        self.assertEqual(ws.click_flags(ws.SOURCE_POST_REGISTRATION), ["post_registration_clicked"])
        self.assertEqual(ws.click_flags(ws.SOURCE_REPLAY, engagement="replay"), ["replay_clicked"])
        self.assertEqual(ws.click_flags(ws.SOURCE_REPLAY), ["after_session_clicked"])
        self.assertEqual(ws.click_flags(ws.SOURCE_REPLAY, engagement="live"), ["after_session_clicked"])

    def test_an_older_pages_click_after_the_session_is_neither(self):
        self.assertEqual(ws.click_flags(ws.SOURCE_REPLAY, engagement="replay", runtime=0), ["older_runtime"])
        self.assertEqual(ws.click_flags(ws.SOURCE_ROOM, runtime=0), ["live_clicked", "older_runtime"])

    def test_the_page_says_the_runtime_the_server_expects(self):
        island = "\n".join(cl._island_lines())
        self.assertIn(f"const roomRuntime = {ws.RUNTIME_VERSION};", island)
        self.assertIn("rt: roomRuntime, visit: roomVisit", island)


class CheckoutStagesTests(RegistrantCheckoutCase):
    def setUp(self):
        super().setUp()
        self.now = BUY_START + 3600 + 600                # after the session, inside the replay window
        self.key = ws.sitting_key("test", "evt_1", "occ_1")

    def counters(self):
        return {k: v for k, v in (self.sittings.get(BUY_TENANT, self.key) or {}).items() if k.endswith("clicked")
                or k == "n_older_runtime"}

    def test_a_click_on_the_ended_screen_is_not_a_replay_click(self):
        self.assertEqual(self.buy(rt=2)["statusCode"], 200)
        self.assertEqual(self.counters(), {"n_after_session_clicked": 1})
        self.assertEqual(self.sent()["metadata[offer_source]"], "webinar_replay", "the purchase's source is unchanged")

    def test_a_click_in_the_replay_is(self):
        self.assertEqual(self.buy(rt=2, engagement="replay")["statusCode"], 200)
        self.assertEqual(self.counters(), {"n_replay_clicked": 1})

    def test_each_is_counted_once(self):
        self.buy(rt=2)
        self.buy(rt=2)
        self.buy(rt=2, engagement="replay")
        self.buy(rt=2, engagement="replay")
        self.assertEqual(self.counters(), {"n_after_session_clicked": 1, "n_replay_clicked": 1})

    def test_an_older_page_gets_its_checkout_and_no_replay_click(self):
        self.assertEqual(self.buy()["statusCode"], 200)
        self.assertEqual(self.counters(), {"n_older_runtime": 1})

    def test_during_the_session_it_is_the_sessions_click_whatever_the_page_says(self):
        self.now = BUY_START + 1300
        self.buy(rt=2, engagement="replay")
        self.assertEqual(self.counters(), {"n_live_clicked": 1})

    def test_only_the_engagement_context_is_sent_to_stripe_never_the_pages_raw_words(self):
        self.buy(rt=2, engagement="replay")
        self.assertEqual([key for key in self.sent() if "engagement" in key or key.endswith("[rt]")],
                         ["metadata[engagement_context]"])


class HowTheFiguresWereCollectedTests(World):
    def test_a_session_frozen_by_this_code_is_stamped_and_one_frozen_before_never_is(self):
        self.beacon(position=5, played=5, **NEW)
        self.assertEqual(self.store.get(TENANT, self.key)["metrics_version"], ws.METRICS_VERSION)

    def test_a_session_frozen_before_stays_legacy_whatever_is_counted_on_it_later(self):
        self.beacon(position=5, played=5, **NEW)
        self.store.items[(TENANT, self.key)].pop("metrics_version")      # as the earlier code froze it
        self.now = END + 120
        self.beacon(action="room", replay=True, replay_played=60, **NEW)
        sitting = self.store.get(TENANT, self.key)
        self.assertNotIn("metrics_version", sitting)
        self.assertEqual(ws.metrics_quality(sitting), ws.METRICS_LEGACY)
        figures = perf.session_performance(sitting)
        self.assertEqual(figures["metrics"]["quality"], "legacy")
        replay = next(group for group in figures["groups"] if group["key"] == "replay")
        self.assertEqual(replay["note"], perf.LEGACY_NOTE)
        self.assertEqual(replay["stages"][1]["count"], 1, "and its figures are still shown")

    def test_quality_in_words(self):
        self.assertEqual(ws.metrics_quality({}), "legacy")
        self.assertEqual(ws.metrics_quality({"metrics_version": 2}), "current")
        self.assertEqual(ws.metrics_quality({"metrics_version": 2, "n_older_runtime": 1}), "mixed")
        self.assertEqual(ws.metrics_quality({"n_older_runtime": 3}), "legacy")
        self.assertEqual(perf.session_performance({"metrics_version": 2, "occurrence_id": "o"})["groups"][1]["note"], "")

    def test_an_event_is_only_current_when_every_session_is(self):
        new = {"occurrence_id": "a", "metrics_version": 2, "starts_at": 300}
        mixed = {"occurrence_id": "b", "metrics_version": 2, "n_older_runtime": 2, "starts_at": 200}
        old = {"occurrence_id": "c", "n_replay_watched": 3, "n_older_runtime": 1, "starts_at": 100}
        self.assertEqual(perf.event_performance([new])["metrics"]["quality"], "current")
        self.assertEqual(perf.event_performance([old])["metrics"]["note"], perf.LEGACY_NOTE)
        both = perf.event_performance([new, mixed])["metrics"]
        self.assertEqual((both["quality"], both["note"]), ("mixed", perf.MIXED_NOTE))
        every = perf.event_performance([new, mixed, old])["metrics"]
        self.assertEqual((every["quality"], every["note"]), ("mixed", perf.INCLUDES_LEGACY_NOTE))
        self.assertEqual(every["sessions"], {"current": 1, "mixed": 1, "legacy": 1})
        # History stays; what a rollout watches is the newest session that had any.
        self.assertEqual(every["older_runtime"], {"registrations": 3, "sessions": 2, "latest_session_starts_at": 200})

    def test_the_after_session_stages_are_their_own_group_with_no_rate(self):
        figures = perf.session_performance({"occurrence_id": "o", "metrics_version": 2, "registered": 10,
                                            "n_replay_watched": 2, "n_after_session_offer_seen": 5,
                                            "n_after_session_clicked": 1})
        groups = {group["key"]: group for group in figures["groups"]}
        self.assertEqual([(s["key"], s["count"]) for s in groups["after_session"]["stages"]],
                         [("after_session_offer_seen", 5), ("after_session_clicked", 1)])
        for stage in groups["after_session"]["stages"]:
            self.assertNotIn("rate", stage)
        self.assertEqual({s["of"] for s in groups["replay"]["stages"] if "of" in s}, {2},
                         "the replay's rates are over those who watched the replay, nobody else")

    def test_the_recount_reports_playback_as_unavailable_not_zero(self):
        self.beacon(position=5, played=5)                # an older page: attended, not measured
        report = perf.recount_report(self.store, [self.leads.get(TENANT, "lead_1")], tenant_id=TENANT, mode="test",
                                     event_id="ev_1", occurrence_id="o1")
        self.assertTrue(report["matches"], report["differences"])
        self.assertEqual(report["playback"]["live"], {"measured": 0, "of": 1, "total_seconds": None,
                                                      "average_seconds": None})
        self.assertEqual(report["playback"]["meaning"], "playback_duration")
        self.assertNotIn("completion", json.dumps(report))
        self.assertNotIn("coverage", json.dumps(report))


class ThePageTests(cl.RoomScript):
    FOUR, T0 = cl.FOUR, cl.T0
    SESSION = [cl._page_session("occ_4", cl.FOUR, replay_until=cl.FOUR + 1200 + 86_400)]
    OFFER = {"offer_id": "off_room", "name": "Course", "amount": 500, "currency": "usd"}

    def replay(self, **more):
        return cl._told(phase="replay", recording={"src": "https://m/r.mp4"}, **more)

    def test_every_request_says_which_page_and_which_visit(self):
        out = self.run_room([{"server": cl._told()}, {"ticks": 3}], sessions=self.SESSION)
        self.assertTrue(out["sent"])
        self.assertEqual({s["rt"] for s in out["sent"]}, {ws.RUNTIME_VERSION})
        visits = {s["visit"] for s in out["sent"]}
        self.assertEqual(len(visits), 1)
        self.assertTrue(leads_domain.playback_visit_id(visits.pop()))

    def test_a_tab_left_open_after_the_session_never_says_it_is_in_the_replay(self):
        at = self.FOUR - self.T0 + 1300
        out = self.run_room([{"server": cl._told()}, {"at": at, "server": self.replay(offer=self.OFFER)},
                             {"at": at + 2, "ticks": 70}], sessions=self.SESSION)
        after = [s for s in out["sent"] if s["at"] >= at]
        self.assertTrue(after)
        self.assertFalse([s for s in after if s["replay"]])
        self.assertTrue(any(s["offer_seen"] for s in after), "the card on the ended screen is seen there")
        # ...and the page SAYS it is the ended screen (§26.53), on every request that says the card was seen.
        self.assertTrue([s for s in after if s["offer_seen"]])
        self.assertEqual({s["screen"] for s in after if s["offer_seen"]}, {"ended"})
        self.assertEqual({s["action"] for s in after if s["screen"]}, {"room"})
        self.assertFalse([s for s in out["sent"] if s["screen"] and s["at"] < at], "never before the session is over")

    def test_the_live_and_waiting_screens_never_say_they_are_the_ended_screen(self):
        live = cl._told(phase="live", recording={"src": "https://m/r.mp4"}, offer=self.OFFER)
        waiting = self.run_room([{"server": cl._told()}, {"ticks": 90}], sessions=self.SESSION)
        running = self.run_room([{"server": cl._told()}, {"at": self.FOUR - self.T0 + 2, "server": live},
                                 {"playLive": True, "ticks": 70}, {"hide": True, "ticks": 2}, {"pagehide": True}],
                                sessions=self.SESSION)
        for out in (waiting, running):
            self.assertTrue(out["sent"])
            self.assertEqual({s["screen"] for s in out["sent"]}, {""})

    def test_the_replay_screen_never_says_it_is_the_ended_screen(self):
        at = self.FOUR - self.T0 + 1300
        out = self.run_room([{"server": cl._told()}, {"at": at, "server": self.replay(offer=self.OFFER)},
                             {"at": at + 2, "ticks": 2}, {"click": "replay", "ticks": 2}, {"play": True, "ticks": 40}],
                            sessions=self.SESSION)
        entered = [s for s in out["sent"] if s["replay"]]
        self.assertTrue(entered)
        self.assertEqual({s["screen"] for s in entered}, {""})

    def test_a_hidden_tab_does_not_say_the_card_was_seen(self):
        at = self.FOUR - self.T0 + 1300
        out = self.run_room([{"server": cl._told(), "hidden": True}, {"at": at, "server": self.replay(offer=self.OFFER)},
                             {"at": at + 2, "ticks": 70}], sessions=self.SESSION)
        self.assertFalse([s for s in out["sent"] if s["offer_seen"]])
        self.assertFalse([s for s in out["sent"] if s["screen"]], "a screen nobody is looking at is not said either")

    def test_pressing_watch_the_replay_enters_it_and_its_seconds_start_at_zero(self):
        at = self.FOUR - self.T0 + 1300
        out = self.run_room([{"server": cl._told()}, {"at": at, "server": self.replay()}, {"at": at + 2, "ticks": 2},
                             {"click": "replay", "ticks": 2}, {"play": True, "ticks": 40}], sessions=self.SESSION)
        entered = [s for s in out["sent"] if s["replay"]]
        self.assertTrue(entered)
        self.assertEqual(entered[0]["replay_played"], 0)
        self.assertGreaterEqual(entered[-1]["replay_played"], 30)
        self.assertEqual({s["action"] for s in entered}, {"room"}, "never the scheduled session's watch beacon")

    def test_the_buy_button_says_where_it_was_pressed(self):
        at = self.FOUR - self.T0 + 1300
        steps = [{"server": cl._told()}, {"at": at, "server": self.replay(offer=self.OFFER)}, {"at": at + 2, "ticks": 2}]
        ended = self.run_room(steps + [{"click": "buy"}], sessions=self.SESSION)
        buy = [s for s in ended["sent"] if s["action"] == "buy"]
        self.assertEqual([(s["engagement"], s["rt"]) for s in buy], [("after_session", ws.RUNTIME_VERSION)])
        inside = self.run_room(steps + [{"click": "replay", "ticks": 2}, {"click": "buy"}], sessions=self.SESSION)
        buy = [s for s in inside["sent"] if s["action"] == "buy"]
        self.assertEqual([s["engagement"] for s in buy], ["replay"])


GRACE = ws.PLAYBACK_REPORT_GRACE_SECONDS
CLOSE = END + 86_400        # the World's replay closes a day after the session


class TheLastSecondsOfASessionTests(World):
    """§26.48: the seconds played just before the end arrive on the next request, a little late."""

    def setUp(self):
        super().setUp()
        self.beacon(position=5, played=5, **NEW)            # let in at +30, attended
        self.now = END - 20
        self.beacon(position=3550, played=3540, **NEW)

    def live(self):
        return self.leads.get(TENANT, "lead_1").get(LIVE_PLAYBACK)

    def test_the_count_sent_just_after_the_end_is_taken(self):
        self.now = END + 5
        self.beacon(action="room", played=3559, **NEW)
        self.assertEqual(self.live()["played_seconds"], 3559)

    def test_a_higher_count_is_taken_even_after_an_earlier_final_one(self):
        self.now = END + 5
        self.beacon(action="room", played=3550, **NEW)
        self.now = END + 40
        self.beacon(action="room", played=3559, **NEW)
        self.assertEqual(self.live()["played_seconds"], 3559)

    def test_final_reports_out_of_order_keep_the_highest_and_a_repeat_writes_nothing(self):
        self.now = END + 5
        self.beacon(action="room", played=3559, **NEW)
        before = self.store.transactions
        self.beacon(action="room", played=3550, **NEW)
        self.beacon(action="room", played=3559, **NEW)
        self.assertEqual(self.live()["played_seconds"], 3559)
        self.assertEqual(self.store.transactions, before)

    def test_it_is_still_bounded_by_the_session_and_by_the_time_since_admission(self):
        self.now = END + 30
        self.beacon(action="room", played=9000, **NEW)
        # Let in at +30: no more than the 3570 seconds there were, give or take the allowance.
        self.assertEqual(self.live()["played_seconds"], 3570 + leads_domain.PLAYBACK_VISIT_SLACK_SECONDS)

    def test_after_the_grace_it_is_not(self):
        self.now = END + GRACE + 1
        self.beacon(action="room", played=3559, **NEW)
        self.assertEqual(self.live()["played_seconds"], 3540)
        self.now = END + GRACE
        self.beacon(action="room", played=3559, **NEW)
        self.assertEqual(self.live()["played_seconds"], 3559, "the last second of the grace still counts")

    def test_not_from_an_older_page_and_not_without_a_count(self):
        self.now = END + 5
        self.beacon(action="room", played=3559)
        self.beacon(action="room", played=0, rt=2, visit="v9")
        self.assertEqual(self.live()["played_seconds"], 3540)
        self.assertEqual(sorted(self.live()["visits"]), ["v1"], "a visit that played nothing is not recorded")

    def test_no_stage_comes_from_a_late_count(self):
        stages = lambda: sorted(k for k in self.leads.get(TENANT, "lead_1") if k.startswith("funnel_"))   # noqa: E731
        before, counters = stages(), ws.counters(self.store.get(TENANT, self.key))
        self.now = END + 5
        self.beacon(action="room", played=3559, position=3559, **NEW)
        self.assertEqual(stages(), before)
        self.assertEqual(ws.counters(self.store.get(TENANT, self.key)), counters)

    def test_the_recount_still_matches(self):
        self.now = END + 5
        self.beacon(action="room", played=3559, **NEW)
        report = perf.recount_report(self.store, [self.leads.get(TENANT, "lead_1")], tenant_id=TENANT, mode="test",
                                     event_id="ev_1", occurrence_id="o1")
        self.assertTrue(report["matches"], report["differences"])
        self.assertEqual(report["playback"]["live"]["total_seconds"], 3559)


class ARegistrationNeverLetInGetsNothingFromTheGraceTests(World):
    def test_a_late_count_from_someone_never_admitted_is_not_taken(self):
        self.now = END + 5                                    # first request ever: the session is over
        self.beacon(action="room", played=600, **NEW)
        lead = self.leads.get(TENANT, "lead_1")
        self.assertNotIn(LIVE_PLAYBACK, lead)
        self.assertNotIn(ws.ADMITTED_AT, lead)
        self.assertIsNone(playback_seconds(lead, LIVE_PLAYBACK), "unavailable, not zero")


class TheLastSecondsOfAReplayTests(World):
    def setUp(self):
        super().setUp()
        self.entered = {"action": "room", "replay": True, **NEW}
        self.now = CLOSE - 100
        self.beacon(**self.entered, replay_played=0)          # entered the replay 100 s before it closes
        self.now = CLOSE - 20
        self.beacon(**self.entered, replay_played=70, position=70)

    def replay(self):
        return self.leads.get(TENANT, "lead_1").get(REPLAY_PLAYBACK)

    def test_the_count_sent_just_after_the_close_is_taken_and_bounded_by_the_close(self):
        self.now = CLOSE + 10
        room = self.beacon(**self.entered, replay_played=89)["room"]
        self.assertEqual(self.replay()["played_seconds"], 89)
        self.beacon(**self.entered, replay_played=500)
        self.assertEqual(self.replay()["played_seconds"], 100 + leads_domain.PLAYBACK_VISIT_SLACK_SECONDS,
                         "no more than the time between entering and the close")
        # THE GRACE IS FOR A NUMBER. The replay itself closed when it closed.
        self.assertEqual(room["phase"], "closed")
        self.assertNotIn("recording", room)
        self.assertNotIn("offer", room)

    def test_after_the_grace_it_is_not(self):
        self.now = CLOSE + GRACE + 1
        self.beacon(**self.entered, replay_played=89)
        self.assertEqual(self.replay()["played_seconds"], 70)

    def test_someone_who_never_entered_cannot_start_in_the_grace(self):
        self.leads.documents[(TENANT, "lead_1")].pop(REPLAY_PLAYBACK)
        self.leads.documents[(TENANT, "lead_1")].pop(f"{REPLAY_PLAYBACK}_rev", None)
        self.now = CLOSE + 10
        self.beacon(**self.entered, replay_played=89)
        self.assertNotIn(REPLAY_PLAYBACK, self.leads.get(TENANT, "lead_1"))

    def test_no_stage_is_counted_after_the_close(self):
        before = ws.counters(self.store.get(TENANT, self.key))
        self.now = CLOSE + 10
        self.beacon(**self.entered, replay_played=89, position=700, offer_seen=True)
        self.assertEqual(ws.counters(self.store.get(TENANT, self.key)), before)

    def test_a_late_replay_report_is_a_number_and_no_stage_or_presence(self):
        lead = lambda: self.leads.get(TENANT, "lead_1")                                             # noqa: E731
        stages = sorted(k for k in lead() if k.startswith("funnel_"))
        before, presence = ws.counters(self.store.get(TENANT, self.key)), lead().get("attendance")
        self.now = CLOSE + 10
        self.beacon(**self.entered, replay_played=89, position=700, offer_seen=True)
        self.beacon(replay=True, replay_played=90, position=700, offer_seen=True, **NEW)      # shaped as a live report
        self.assertEqual(self.replay()["played_seconds"], 90)
        self.assertEqual(sorted(k for k in lead() if k.startswith("funnel_")), stages)
        self.assertEqual(ws.counters(self.store.get(TENANT, self.key)), before)
        self.assertEqual(lead().get("attendance"), presence)

    def test_live_and_replay_counts_stay_apart(self):
        self.now = CLOSE - 10
        self.beacon(**self.entered, played=3000, replay_played=80)
        lead = self.leads.get(TENANT, "lead_1")
        self.assertEqual(lead[REPLAY_PLAYBACK]["played_seconds"], 80)
        self.assertNotIn(LIVE_PLAYBACK, lead)


class ALateLiveReportIsANumberOnlyTests(World):
    """§26.52. The defect found on DEV (2026-12-21, criterion 11): a live report that arrived eight seconds
    after the session's end, carrying "offer seen", gave somebody who had left long before the stage of
    having seen the offer on the ENDED screen. The grace recovers seconds; it says nothing about stages."""

    def setUp(self):
        super().setUp()
        self.beacon(position=5, played=5, **NEW)            # let in, attended
        self.now = START + 300
        self.beacon(position=280, played=270, **NEW)        # ...and left before the offer (it appears at 600)

    def lead(self):
        return self.leads.get(TENANT, "lead_1")

    def stages(self):
        return sorted(key for key in self.lead() if key.startswith("funnel_"))

    def counters(self):
        return ws.counters(self.store.get(TENANT, self.key))

    def test_the_exact_failure_a_late_live_report_with_offer_seen_counts_seconds_and_no_stage(self):
        stages, counters = self.stages(), self.counters()
        self.now = END + 8
        self.beacon(position=200, played=272, offer_seen=True, **NEW)       # no action: the live report's shape
        self.assertEqual(self.lead()[LIVE_PLAYBACK]["played_seconds"], 272, "the higher count is still taken")
        self.assertEqual(self.lead()[LIVE_PLAYBACK]["furthest_position"], 280, "and no position with it")
        self.assertEqual(self.stages(), stages)
        self.assertEqual(self.counters(), counters)
        self.assertNotIn("n_after_session_offer_seen", self.store.get(TENANT, self.key))

    def test_repeated_and_again_after_the_grace_it_still_counts_no_stage(self):
        stages, counters = self.stages(), self.counters()
        for at in (END + 8, END + 8, END + GRACE + 30, END + 3600):
            self.now = at
            self.beacon(position=200, played=272, offer_seen=True, **NEW)
        self.assertEqual(self.stages(), stages)
        self.assertEqual(self.counters(), counters)

    def test_the_ended_screen_itself_still_counts_the_offer_seen_once(self):
        self.now = END + 8
        for _ in range(2):
            self.beacon(action="room", screen="ended", played=270, offer_seen=True, **NEW)
        self.assertEqual(self.store.get(TENANT, self.key)["n_after_session_offer_seen"], 1)
        self.assertIn("funnel_after_session_offer_seen", self.lead())

    def test_a_late_live_report_does_not_stop_the_ended_screen_being_counted_afterwards(self):
        self.now = END + 8
        self.beacon(position=200, played=272, offer_seen=True, **NEW)
        self.now = END + 40
        self.beacon(action="room", screen="ended", played=272, offer_seen=True, **NEW)
        self.assertEqual(self.store.get(TENANT, self.key)["n_after_session_offer_seen"], 1)

    def test_the_replay_is_still_entered_and_watched(self):
        self.now = END + 8
        self.beacon(position=200, played=272, offer_seen=True, **NEW)
        entered = {"action": "room", "replay": True, **NEW}
        self.beacon(**entered, replay_played=0)
        self.now += 700
        self.beacon(**entered, replay_played=640, position=640, offer_seen=True)
        sitting = self.store.get(TENANT, self.key)
        self.assertEqual({k: v for k, v in sitting.items() if k.startswith("n_replay")},
                         {"n_replay_opened": 1, "n_replay_watched": 1, "n_replay_pitch": 1, "n_replay_offer_seen": 1})
        self.assertNotIn("n_after_session_offer_seen", sitting)

    def test_an_older_page_is_still_marked_as_older_and_counts_nothing_else(self):
        self.now = END + 8
        self.beacon(position=200, played=272, offer_seen=True)              # says no runtime: an older page
        self.assertIn("funnel_older_runtime", self.lead())
        self.assertNotIn("funnel_after_session_offer_seen", self.lead())
        self.assertEqual(self.lead()[LIVE_PLAYBACK]["played_seconds"], 270, "and it is not measured")

    def test_the_recount_still_matches(self):
        self.now = END + 8
        self.beacon(position=200, played=272, offer_seen=True, **NEW)
        self.beacon(action="room", screen="ended", played=272, offer_seen=True, **NEW)
        report = perf.recount_report(self.store, [self.lead()], tenant_id=TENANT, mode="test",
                                     event_id="ev_1", occurrence_id="o1")
        self.assertTrue(report["matches"], report["differences"])
        self.assertEqual(report["playback"]["live"]["total_seconds"], 272)


class TheEndedScreenSaysSoTests(World):
    """§26.53. The offer counts as seen after the session only when the page SAYS it is showing the ended
    screen, and this server's clock agrees the session is over and the room is still open. A question
    asked from the live screen that lands after the end is the same request in every other way."""

    ENDED = {"action": "room", "screen": "ended", **NEW}
    FROM_LIVE = {"action": "room", **NEW}                     # what the live screen asks: no statement

    def setUp(self):
        super().setUp()
        self.beacon(position=5, played=5, **NEW)            # let in, attended; the session is frozen
        self.now = END - 30
        self.beacon(position=3560, played=3500, offer_seen=True, **NEW)

    def lead(self):
        return self.leads.get(TENANT, "lead_1")

    def sitting(self):
        return self.store.get(TENANT, self.key)

    def after(self):
        return self.sitting().get("n_after_session_offer_seen", 0)

    def live(self):
        return self.lead()[LIVE_PLAYBACK]["played_seconds"]

    def test_the_request_at_the_end_with_new_seconds_gives_the_seconds_and_no_stage(self):
        self.now = END + 1
        self.beacon(**self.FROM_LIVE, played=3529, offer_seen=True)
        self.assertEqual(self.live(), 3529)
        self.assertEqual(self.after(), 0)

    def test_the_request_at_the_end_with_no_new_seconds_gives_no_stage_either(self):
        self.now = END + 1
        self.beacon(**self.FROM_LIVE, played=3500, offer_seen=True)
        self.assertEqual(self.live(), 3500)
        self.assertEqual(self.after(), 0, "whether a count rose decides nothing")

    def test_retried_after_a_lost_answer_it_is_still_no_stage(self):
        self.now = END + 1
        for _ in range(3):
            self.beacon(**self.FROM_LIVE, played=3529, offer_seen=True)
            self.now += 2
        self.assertEqual(self.live(), 3529)
        self.assertEqual(self.after(), 0)
        self.assertNotIn("funnel_after_session_offer_seen", self.lead())

    def test_someone_who_leaves_in_the_transition_never_having_the_ended_screen_is_not_counted(self):
        self.now = END + 1
        self.beacon(position=3589, played=3529, offer_seen=True, **NEW)     # the live report, as the page left
        self.beacon(**self.FROM_LIVE, played=3529, offer_seen=True)       # the live screen's question, late
        self.assertEqual(self.live(), 3529, "the seconds are not lost")
        self.assertEqual(self.after(), 0)

    def test_the_ended_screen_is_counted_and_only_once(self):
        self.now = END + 2
        for _ in range(3):
            self.beacon(**self.ENDED, played=3500, offer_seen=True)
            self.now += 30
        self.assertEqual(self.after(), 1)
        self.assertIn("funnel_after_session_offer_seen", self.lead())

    def test_the_ended_screen_carrying_the_last_seconds_gives_both(self):
        """The page switches to the ended screen and THEN asks: one request, the seconds and the stage,
        each decided on its own."""
        self.now = END + 1
        self.beacon(**self.ENDED, played=3529, offer_seen=True)
        self.assertEqual(self.live(), 3529)
        self.assertEqual(self.after(), 1)

    def test_the_ended_screen_without_the_offer_seen_counts_nothing(self):
        self.now = END + 2
        self.beacon(**self.ENDED, played=3500)
        self.assertEqual(self.after(), 0)

    def test_with_a_replay_marker_it_is_the_replay_and_not_the_ended_screen(self):
        self.now = END + 2
        self.beacon(**self.ENDED, replay=True, replay_played=0, offer_seen=True)
        self.assertEqual(self.after(), 0)
        self.assertEqual(self.sitting().get("n_replay_opened"), 1)
        self.assertEqual(self.sitting().get("n_replay_offer_seen"), 1)

    def test_said_while_the_session_is_still_running_it_is_not_after_the_session(self):
        self.now = END - 10
        self.beacon(**self.ENDED, played=3500, offer_seen=True)
        self.assertEqual(self.after(), 0, "the server's clock decides when the session is over")

    def test_said_after_the_room_has_closed_it_counts_nothing(self):
        counters = ws.counters(self.sitting())
        self.now = CLOSE + 10
        room = self.beacon(**self.ENDED, played=3500, offer_seen=True)["room"]
        self.assertEqual(ws.counters(self.sitting()), counters)
        self.assertEqual(room["phase"], "closed")

    def test_shaped_as_a_live_report_it_counts_nothing(self):
        self.now = END + 2
        self.beacon(screen="ended", position=3590, played=3500, offer_seen=True, **NEW)
        self.assertEqual(self.after(), 0)

    def test_a_page_of_this_runtime_that_does_not_say_it_is_not_counted(self):
        """A page rendered before it could say so: an undercount until it is rendered again, never a guess."""
        self.now = END + 2
        for _ in range(2):
            self.beacon(action="room", played=3500, offer_seen=True, **NEW)
            self.now += 30
        self.assertEqual(self.after(), 0)
        self.assertNotIn("funnel_older_runtime", self.lead())

    def test_an_older_page_saying_it_is_still_an_older_page(self):
        self.now = END + 2
        self.beacon(action="room", screen="ended", played=3500, offer_seen=True)        # no runtime
        self.assertEqual(self.after(), 0)
        self.assertIn("funnel_older_runtime", self.lead())

    def test_it_changes_nothing_the_room_is_given(self):
        """A statement about a screen: no recording, offer or price comes or goes with it."""
        for at in (END - 10, END + 2, END + 3000, CLOSE - 5, CLOSE + 10):
            self.now = at
            without = self.beacon(action="room", played=3500, **NEW)["room"]
            said = self.beacon(**self.ENDED, played=3500)["room"]
            self.assertEqual(said, without, f"at {at - END} s from the end")

    def test_the_recount_still_matches(self):
        self.now = END + 1
        self.beacon(**self.FROM_LIVE, played=3529, offer_seen=True)
        self.beacon(**self.ENDED, played=3529, offer_seen=True)
        report = perf.recount_report(self.store, [self.lead()], tenant_id=TENANT, mode="test",
                                     event_id="ev_1", occurrence_id="o1")
        self.assertTrue(report["matches"], report["differences"])
        self.assertEqual(self.after(), 1)


class ASessionWithNoOfferHasNoOfferToSeeTests(World):
    def setUp(self):
        from tests.test_webinar_room_state import _event
        super().setUp()
        self.events.put(_event(room_offer=None))             # before anything freezes the session
        self.beacon(position=5, played=5, **NEW)

    def test_the_ended_screen_of_a_session_frozen_without_an_offer_counts_nothing(self):
        counters = ws.counters(self.store.get(TENANT, self.key))
        self.now = END + 2
        room = self.beacon(action="room", screen="ended", played=5, offer_seen=True, **NEW)["room"]
        self.assertNotIn("offer", room)
        self.assertEqual(ws.counters(self.store.get(TENANT, self.key)), counters)
        self.assertNotIn("funnel_after_session_offer_seen", self.leads.get(TENANT, "lead_1"))


class PresenceStopsAtTheSessionsEndTests(World):
    """§26.52. Time in the room is time in a room that is open. On DEV two reports sent after the end, 68
    seconds apart, were added as 68 seconds of presence, and one moved the position to where nobody was."""

    def setUp(self):
        super().setUp()
        self.beacon(position=5, played=5, **NEW)
        self.now = END - 20
        self.beacon(position=3550, played=3540, **NEW)
        self.before = dict(self.attendance())

    def attendance(self):
        return self.leads.get(TENANT, "lead_1")["attendance"]

    def test_during_the_session_it_is_counted_as_it_always_was(self):
        self.now = END - 5
        self.beacon(position=3565, played=3555, **NEW)
        self.assertEqual(self.attendance()["watched_seconds"], self.before["watched_seconds"] + 15)
        self.assertEqual(self.attendance()["furthest_position"], 3565)
        self.assertEqual(self.attendance()["last_seen_at"], END - 5)

    def test_a_report_after_the_end_adds_the_time_up_to_the_end_and_does_not_move_the_position(self):
        self.now = END + 8
        self.beacon(position=3599, played=3559, **NEW)
        self.assertEqual(self.attendance()["watched_seconds"], self.before["watched_seconds"] + 20)
        self.assertEqual(self.attendance()["furthest_position"], 3550)
        self.assertEqual(self.attendance()["last_seen_at"], END)

    def test_further_reports_after_the_end_add_nothing_however_they_are_spaced(self):
        self.now = END + 8
        self.beacon(position=3599, played=3559, **NEW)
        settled = dict(self.attendance())
        for at in (END + 30, END + 76, END + 144, END + 3600):
            self.now = at
            self.beacon(position=9000, played=3559, **NEW)
        self.assertEqual(self.attendance(), settled)

    def test_a_first_report_after_the_end_starts_no_presence_record(self):
        lead = self.leads.documents[(TENANT, "lead_1")]
        lead.pop("attendance")
        self.now = END + 8
        self.beacon(position=3599, played=3559, **NEW)
        self.assertNotIn("attendance", self.leads.get(TENANT, "lead_1"), "unavailable, not zero")

    def test_the_seconds_played_are_still_taken_in_the_grace(self):
        self.now = END + 8
        self.beacon(position=3599, played=3559, **NEW)
        self.assertEqual(self.leads.get(TENANT, "lead_1")[LIVE_PLAYBACK]["played_seconds"], 3559)


class TheGraceOpensNothingTests(RegistrantCheckoutCase):
    def test_saying_ended_screen_opens_no_checkout_once_the_room_has_closed(self):
        self.now = BUY_START + 3600 + 2 * 86_400 + 10
        self.assertNotEqual(self.buy(rt=2, engagement="after_session", screen="ended")["statusCode"], 200)
        self.assertEqual(self.requests, [])

    def test_no_checkout_in_the_grace_after_the_replay_closes(self):
        self.now = BUY_START + 3600 + 2 * 86_400 + 10
        self.assertNotEqual(self.buy(rt=2, engagement="replay")["statusCode"], 200)
        self.assertEqual(self.requests, [])

    def test_a_checkout_in_the_grace_after_the_session_is_not_a_session_checkout(self):
        self.now = BUY_START + 3600 + 10
        self.assertEqual(self.buy(rt=2, engagement="after_session")["statusCode"], 200)
        sent = self.sent()
        self.assertEqual((sent["metadata[offer_source]"], sent[CONTEXT]), ("webinar_replay", "after_session"))
        self.requests.clear()
        self.assertNotEqual(self.buy(rt=2, price_basis="flash")["statusCode"], 200, "nor is the limited-time price back")
        self.assertEqual(self.requests, [])


class ThePagesLastReportTests(cl.RoomScript):
    FOUR, T0 = cl.FOUR, cl.T0
    SESSION = [cl._page_session("occ_4", cl.FOUR, replay_until=cl.FOUR + 1200 + 86_400)]
    AT = cl.FOUR - cl.T0 + 1300

    def in_replay(self, *more, **scenario):
        steps = [{"server": cl._told()}, {"at": self.AT, "server": cl._told(phase="replay", recording={"src": "https://m/r.mp4"})},
                 {"at": self.AT + 2, "ticks": 2}, {"click": "replay", "ticks": 2}, {"play": True, "ticks": 21}, *more]
        return self.run_room(steps, sessions=self.SESSION, **scenario)

    def finals(self, out):
        return [s for s in out["sent"] if s["via"] in ("beacon", "keepalive")]

    def acked(self, out):
        return max([s["replay_played"] or 0 for s in out["sent"] if s["via"] == "fetch" and s["replay"]] or [0])

    def test_leaving_sends_what_was_played_since_the_last_report_through_the_browsers_queue(self):
        out = self.in_replay({"hide": True}, beacon="ok")
        finals = self.finals(out)
        self.assertEqual([(s["via"], s["action"], s["replay"]) for s in finals], [("beacon", "room", True)])
        self.assertGreater(finals[0]["replay_played"], self.acked(out))
        self.assertGreaterEqual(finals[0]["replay_played"], 18)

    def test_hidden_and_then_gone_is_one_report_not_two(self):
        out = self.in_replay({"hide": True}, {"pagehide": True}, {"pagehide": True}, beacon="ok")
        self.assertEqual(len(self.finals(out)), 1)

    def test_nothing_unreported_sends_nothing(self):
        steps = [{"server": cl._told()}, {"at": self.AT, "server": cl._told(phase="replay", recording={"src": "https://m/r.mp4"})},
                 {"at": self.AT + 2, "ticks": 3}, {"hide": True}, {"pagehide": True}]
        self.assertEqual(self.finals(self.run_room(steps, sessions=self.SESSION, beacon="ok")), [])

    def test_a_browser_that_refuses_to_queue_gets_the_keepalive_request(self):
        out = self.in_replay({"hide": True}, beacon="refuse")
        self.assertEqual([s["via"] for s in self.finals(out)], ["keepalive"])
        self.assertGreaterEqual(self.finals(out)[0]["replay_played"], 18)

    def test_so_does_a_browser_with_no_queue_at_all(self):
        self.assertEqual([s["via"] for s in self.finals(self.in_replay({"pagehide": True}))], ["keepalive"])

    def test_a_queued_report_is_not_an_acknowledged_one(self):
        """Queued, never delivered, and the viewer comes back: the page's ordinary request, sent at once on
        returning, carries the whole count again and is answered. Then there is nothing left to say."""
        out = self.in_replay({"hide": True}, {"back": True, "ticks": 2}, {"hide": True}, beacon="ok")
        finals = self.finals(out)
        self.assertEqual(len(finals), 1)
        back = [s for s in out["sent"] if s["via"] == "fetch" and s["replay"] and s["replay_played"] >= finals[0]["replay_played"]]
        self.assertTrue(back, "the count that was only queued is sent again by a request that is answered")
        # ...and when that request is NOT answered either, leaving again says it again.
        lost = self.in_replay({"hide": True}, {"server": "fail"}, {"back": True, "ticks": 2}, {"hide": True}, beacon="ok")
        self.assertEqual(len(self.finals(lost)), 2, "queued is not known: it is forgotten on coming back")
        resumed = self.in_replay({"hide": True}, {"back": True, "ticks": 1}, {"play": True, "ticks": 40}, beacon="ok")
        queued = self.finals(resumed)[0]["replay_played"]
        later = [s["replay_played"] for s in resumed["sent"] if s["via"] == "fetch" and s["replay"] and s["at"] > self.AT + 26]
        self.assertTrue(later and max(later) > queued, "what was queued is inside the next count, never beside it")

    def test_pausing_the_replay_says_so_at_once(self):
        out = self.in_replay({"film": "pause", "ticks": 3}, beacon="ok")
        reports = [s for s in out["sent"] if s["via"] == "fetch" and s["replay"]]
        self.assertGreaterEqual(reports[-1]["replay_played"], 18)
        self.assertEqual(self.finals(out), [], "by the ordinary request, which is answered")
        again = self.in_replay({"film": "pause", "ticks": 3}, {"hide": True}, beacon="ok")
        self.assertEqual(self.finals(again), [], "acknowledged, so leaving has nothing more to say")

    def test_so_does_the_recording_reaching_its_end(self):
        out = self.in_replay({"film": "ended", "ticks": 3}, beacon="ok")
        self.assertGreaterEqual([s for s in out["sent"] if s["via"] == "fetch" and s["replay"]][-1]["replay_played"], 18)

    def test_a_paused_replay_adds_nothing_while_it_is_paused(self):
        out = self.in_replay({"film": "pause", "ticks": 3}, {"ticks": 45}, {"hide": True}, beacon="ok")
        counts = [s["replay_played"] for s in out["sent"] if s["replay"]]
        self.assertLessEqual(max(counts), 21)

    def test_leaving_a_running_session_says_where_and_how_much(self):
        at = self.FOUR - self.T0 + 5
        live = cl._told(phase="live", recording={"src": "https://m/r.mp4"})
        out = self.run_room([{"server": cl._told()}, {"at": at, "server": live}, {"playLive": True, "ticks": 21}, {"hide": True},
                             {"pagehide": True}], sessions=self.SESSION, beacon="ok", liveFilm=True)
        finals = self.finals(out)
        self.assertEqual([(s["via"], s["action"]) for s in finals], [("beacon", "watch")])
        self.assertGreaterEqual(finals[0]["played"], 18)
        self.assertGreaterEqual(finals[0]["position"], 18)
        self.assertFalse(finals[0]["replay"])

    def test_the_request_at_the_sessions_end_carries_the_sessions_count(self):
        at = self.FOUR - self.T0 + 5
        live = cl._told(phase="live", recording={"src": "https://m/r.mp4"})
        out = self.run_room([{"server": cl._told()}, {"at": at, "server": live}, {"playLive": True, "ticks": 21},
                             {"at": self.AT, "server": cl._told(phase="replay", recording={"src": "https://m/r.mp4"}), "ticks": 3}],
                            sessions=self.SESSION, beacon="ok", liveFilm=True)
        after = [s for s in out["sent"] if s["at"] >= self.AT]
        self.assertTrue(after)
        self.assertEqual(after[0]["action"], "room")
        self.assertGreaterEqual(after[0]["played"], 18)
        self.assertFalse(after[0]["replay"])


CONTEXT = "metadata[engagement_context]"


class WhereAPurchaseWasStartedTests(unittest.TestCase):
    """The rule itself (§26.43): the server's lifecycle first, the page's word only where it can be true."""

    def test_during_the_session_it_is_live_whatever_the_page_says_and_whichever_page_it_is(self):
        for engagement, runtime in (("", 2), ("replay", 2), ("after_session", 2), ("nonsense", 2), ("", 0),
                                    ("replay", 0), (None, None), (["replay"], "x")):
            with self.subTest(engagement=engagement, runtime=runtime):
                self.assertEqual(ws.engagement_context(ws.SOURCE_ROOM, engagement=engagement, runtime=runtime), "live")

    def test_after_the_session_the_current_page_says_which(self):
        self.assertEqual(ws.engagement_context(ws.SOURCE_REPLAY, engagement="replay", runtime=2), "replay")
        self.assertEqual(ws.engagement_context(ws.SOURCE_REPLAY, engagement="after_session", runtime=2),
                         "after_session")

    def test_anything_else_after_the_session_is_unknown(self):
        for engagement, runtime in (("", 2), (None, 2), ("live", 2), ("REPLAY", 2), ("replay ", 2), ("x", 2),
                                    (["replay"], 2), ({"a": 1}, 2), (True, 2), ("replay", 0), ("replay", 1),
                                    ("after_session", None), ("replay", "abc")):
            with self.subTest(engagement=engagement, runtime=runtime):
                self.assertEqual(ws.engagement_context(ws.SOURCE_REPLAY, engagement=engagement, runtime=runtime), "")

    def test_a_sale_after_registering_is_none_of_the_three(self):
        self.assertEqual(ws.engagement_context(ws.SOURCE_POST_REGISTRATION, engagement="replay", runtime=2), "")

    def test_the_values(self):
        self.assertEqual(ws.ENGAGEMENTS, ("live", "after_session", "replay"))


class TheContextIsFrozenAtCheckoutTests(RegistrantCheckoutCase):
    AFTER = BUY_START + 3600 + 600

    def stripe(self, at, **body):
        self.now = at
        self.requests.clear()
        response = self.buy(**body)
        self.assertEqual(response["statusCode"], 200, response["body"])
        return self.sent()

    def test_all_three_contexts_and_the_two_older_contracts_beside_them(self):
        live = self.stripe(BUY_START + 1300, rt=2)
        self.assertEqual((live["metadata[offer_source]"], live["metadata[price_basis]"], live[CONTEXT]),
                         ("webinar_room", "regular", "live"))
        ended = self.stripe(self.AFTER, rt=2, engagement="after_session")
        self.assertEqual((ended["metadata[offer_source]"], ended[CONTEXT]), ("webinar_replay", "after_session"))
        replay = self.stripe(self.AFTER, rt=2, engagement="replay")
        self.assertEqual((replay["metadata[offer_source]"], replay[CONTEXT]), ("webinar_replay", "replay"))

    def test_the_server_says_live_whatever_the_page_claims(self):
        self.assertEqual(self.stripe(BUY_START + 1300, rt=2, engagement="replay")[CONTEXT], "live")
        self.assertEqual(self.stripe(BUY_START + 1300)[CONTEXT], "live", "an older page too: the server knows")

    def test_an_older_page_after_the_session_is_unknown(self):
        self.assertNotIn(CONTEXT, self.stripe(self.AFTER))
        self.assertNotIn(CONTEXT, self.stripe(self.AFTER, engagement="replay"))

    def test_an_invalid_or_contradictory_value_is_unknown_and_the_checkout_still_opens(self):
        for said in ("live", "nonsense", "", ["replay"], {"x": 1}, 7):
            with self.subTest(said=said):
                sent = self.stripe(self.AFTER, rt=2, engagement=said)
                self.assertNotIn(CONTEXT, sent)
                self.assertEqual(sent["metadata[offer_source]"], "webinar_replay")

    def test_it_changes_nothing_else_that_is_sent_to_stripe(self):
        """Not the price, not the lock, not the return address, not who may buy."""
        for at in (BUY_START + 1300, self.AFTER):
            plain = self.stripe(at)
            for body in ({"rt": 2, "engagement": "replay"}, {"rt": 2, "engagement": "after_session"},
                         {"rt": 2, "engagement": "nonsense"}):
                with self.subTest(at=at, body=body):
                    said = self.stripe(at, **body)
                    said.pop(CONTEXT, None)
                    plain_rest = {k: v for k, v in plain.items() if k != CONTEXT}
                    self.assertEqual(said, plain_rest)

    def test_it_cannot_open_what_the_server_refuses(self):
        self.now = BUY_START + 3600 + 2 * 86_400 + 5          # the replay has closed
        self.requests.clear()
        for body in ({"rt": 2, "engagement": "replay"}, {"rt": 2, "engagement": "live"}):
            self.assertNotEqual(self.buy(**body)["statusCode"], 200)
        self.assertEqual(self.requests, [])


class TheContextSurvivesPaymentTests(World):
    """From the Checkout Session's metadata to the order, the session's purchase record and the
    registration -- through the webhook's own functions."""

    def metadata(self, **more):
        return {"offer_source": "webinar_replay", "price_basis": "regular", "lead_id": "lead_1", "event_id": "ev_1",
                "occurrence_id": "o1", "offer_id": "off_room", "product_id": "prod_course", **more}

    def paid(self, metadata, order_id="ord_1"):
        from handlers import stripe_webhook
        stripe_webhook._count_webinar_purchase(
            {"metadata": metadata, "payment_status": "paid", "amount_total": 49700, "currency": "usd"},
            {"order_id": order_id}, tenant_id=TENANT, mode="test", sittings=self.store, now=self.now)

    def records(self, order_id="ord_1"):
        order = self.store.get(TENANT, ws.order_key("test", "ev_1", "o1", order_id))
        return order, self.leads.get(TENANT, "lead_1").get("purchases") or []

    def test_each_context_reaches_the_order_the_purchase_record_and_the_registration(self):
        from handlers import stripe_webhook
        for index, context in enumerate(ws.ENGAGEMENTS):
            with self.subTest(context=context):
                metadata = self.metadata(engagement_context=context,
                                         offer_source="webinar_room" if context == "live" else "webinar_replay")
                attribution = stripe_webhook.attribution_from_metadata(metadata)
                self.assertEqual(attribution["engagement_context"], context)
                self.assertEqual(attribution["offer_source"], metadata["offer_source"])
                self.paid(metadata, order_id=f"ord_{index}")
                order, purchases = self.records(f"ord_{index}")
                self.assertEqual(order["engagement_context"], context)
                self.assertEqual(purchases[-1]["engagement_context"], context)
                self.assertEqual((order["source"], order["basis"]), (metadata["offer_source"], "regular"))

    def test_a_checkout_made_before_the_field_existed_is_paid_exactly_as_before(self):
        from handlers import stripe_webhook
        attribution = stripe_webhook.attribution_from_metadata(self.metadata())
        self.assertNotIn("engagement_context", attribution, "unknown is absent, not empty and not guessed")
        self.paid(self.metadata())
        order, purchases = self.records()
        self.assertNotIn("engagement_context", order)
        self.assertNotIn("engagement_context", purchases[0])
        self.assertEqual(self.store.get(TENANT, self.key)["n_purchases_webinar_replay"], 1)
        self.assertTrue(ws.has_bought(self.leads.get(TENANT, "lead_1"), "prod_course"))

    def test_a_value_that_is_not_one_of_the_three_is_not_carried(self):
        from handlers import stripe_webhook
        for said in ("nonsense", "", "LIVE", 7):
            with self.subTest(said=said):
                self.assertNotIn("engagement_context",
                                 stripe_webhook.attribution_from_metadata(self.metadata(engagement_context=said)))

    def test_a_payment_delivered_twice_is_one_purchase_with_the_context_it_was_frozen_with(self):
        self.paid(self.metadata(engagement_context="replay"))
        self.paid(self.metadata(engagement_context="replay"))
        self.paid(self.metadata(engagement_context="after_session"))      # even a redelivery that disagreed
        order, purchases = self.records()
        self.assertEqual(len(purchases), 1)
        self.assertEqual((order["engagement_context"], purchases[0]["engagement_context"]), ("replay", "replay"))
        sitting = self.store.get(TENANT, self.key)
        self.assertEqual((sitting["n_purchases_webinar_replay"], sitting["n_buyers_webinar_replay"],
                          sitting["paid_webinar_replay_regular"]), (1, 1, 49700))

    def test_an_order_already_recorded_is_left_as_it_is(self):
        self.paid(self.metadata())                                        # historical: no context
        before = json.dumps(self.records(), sort_keys=True, default=str)
        self.paid(self.metadata(engagement_context="replay"))             # nothing backfills it
        self.assertEqual(json.dumps(self.records(), sort_keys=True, default=str), before)

    def test_it_adds_no_counter_and_changes_none(self):
        self.paid(self.metadata(engagement_context="replay"))
        with_context = ws.counters(self.store.get(TENANT, self.key))
        self.setUp()
        self.paid(self.metadata())
        self.assertEqual(ws.counters(self.store.get(TENANT, self.key)), with_context)
        self.assertFalse([name for name in with_context if "engagement" in name or "context" in name])

    def test_the_purchased_state_and_the_refund_do_not_read_it(self):
        self.paid(self.metadata(engagement_context="replay"))
        self.assertTrue(ws.has_bought(self.leads.get(TENANT, "lead_1"), "prod_course"))
        added = ws.record_order_refund(self.store, tenant_id=TENANT, mode="test", refunded_total=49700, order={
            "order_id": "ord_1", "attribution": {**self.metadata(engagement_context="replay")}})
        self.assertEqual(added, 49700)
        self.assertEqual(self.store.get(TENANT, self.key)["refunded_webinar_replay_regular"], 49700)

    def test_the_sales_row_says_what_the_source_really_holds(self):
        self.paid(self.metadata(engagement_context="after_session"))
        figures = perf.session_performance(self.store.get(TENANT, self.key))
        row = next(source for source in figures["sources"] if source["key"] == "webinar_replay")
        self.assertEqual((row["label"], row["purchases"]), ("After-session sales", 1))
        self.assertNotIn("From the replay", json.dumps(figures))


if __name__ == "__main__":
    unittest.main()
