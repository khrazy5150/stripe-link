"""The public page of a recurring event (plans/WEBINAR_SALES.md §7.1-§7.3, §22.9): its sessions written
out some way ahead with each mode's own seat count, renewed before they run out, and counted when the
renewal does not happen."""
import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from zoneinfo import ZoneInfo

from handlers import event_reminders
from stripe_link.domain import event_pages as ep
from stripe_link.domain import webinar_sales as ws
from stripe_link.domain.event_schedule import session_id
from stripe_link.runtime import html
from stripe_link.runtime.publishing import _load_events_for_products
from tests.fakes import FakeDocumentRepository
from tests.sitting_fakes import InMemorySittingStore
from tests.test_event_pages import TENANT, world

NY = ZoneInfo("America/New_York")
at = lambda text: int(datetime.fromisoformat(text).replace(tzinfo=NY).timestamp())   # noqa: E731
NOW = at("2027-01-04T09:00")                                   # a Monday
DAILY = {"kind": "every_n_hours", "timezone": "America/New_York", "hours": 2, "first": "08:00", "last": "12:00"}
MONTHLY_ISH = {"kind": "weekly_times", "timezone": "America/New_York", "days": [0], "times": ["10:00"]}   # Mondays


def event(schedule=None, **extra):
    return {"tenant_id": TENANT, "event_id": "ev_1", "title": "Weekly training", "duration_minutes": 60,
            "delivery": "auto", "video_url": "https://media.example.com/r.mp4", "replay_days": 2,
            "schedule": dict(schedule or DAILY), **extra}


def record(mode, start, registered, **extra):
    return {"tenant_id": TENANT, "event_id": "ev_1", "stripe_mode": mode, "occurrence_id": session_id(start),
            "starts_at": start, "timezone": "America/New_York", "status": "scheduled", "registered": registered, **extra}


class Baking(unittest.TestCase):
    def test_thirty_days_of_sessions_are_written_out_and_the_rule_is_not(self):
        baked = ep.bake(event(), [], now=NOW)
        starts = [row["starts_at"] for row in baked["occurrences"]]
        self.assertNotIn("schedule", baked)
        self.assertTrue(baked["baked_recurring"])
        self.assertEqual(baked["baked_until"], NOW + 30 * 86_400)
        self.assertEqual(starts, sorted(starts))
        self.assertEqual(starts[0], at("2027-01-04T08:00"), "the one running now is there to be joined")
        self.assertEqual(len([s for s in starts if s > NOW]), 2 + 29 * 3 + 0 + (1 if at("2027-02-03T08:00") <= NOW + 30 * 86_400 else 0))
        self.assertTrue(all(row["occurrence_id"] == session_id(row["starts_at"]) for row in baked["occurrences"]))

    def test_a_sparse_schedule_still_shows_the_configured_number_of_sessions(self):
        """Mondays only, five to show: thirty days holds four, so the bake reaches further."""
        baked = ep.bake(event(MONTHLY_ISH, sessions_shown=5), [], now=at("2027-01-04T11:30"))
        ahead = [row for row in baked["occurrences"] if row["starts_at"] > at("2027-01-04T11:30")]
        self.assertGreaterEqual(len(ahead), 5)
        self.assertEqual(baked["baked_until"], at("2027-01-04T11:30") + 60 * 86_400)
        self.assertEqual(len(html.event_open_occurrences(baked, now=at("2027-01-04T11:30"))[:5]), 5)

    def test_it_never_reaches_past_ninety_days(self):
        nothing = {**MONTHLY_ISH, "days": [0], "times": ["10:00"]}
        baked = ep.bake(event(nothing, sessions_shown=5, cancelled_sessions=[
            session_id(at(f"2027-{m:02d}-{d:02d}T10:00")) for m, d in
            ((1, 11), (1, 18), (1, 25), (2, 1), (2, 8), (2, 15), (2, 22), (3, 1), (3, 8), (3, 15), (3, 22), (3, 29))]),
            [], now=at("2027-01-04T11:30"))
        self.assertEqual(baked["baked_until"], at("2027-01-04T11:30") + 90 * 86_400)
        self.assertEqual([row for row in baked["occurrences"] if row["starts_at"] > at("2027-01-04T11:30")], [])

    def test_a_dense_schedule_is_capped_and_says_how_far_it_reached(self):
        hourly = {"kind": "every_n_hours", "timezone": "America/New_York", "hours": 1, "first": "00:00", "last": "23:00"}
        baked = ep.bake(event(hourly, duration_minutes=30), [], now=NOW)
        self.assertEqual(len(baked["occurrences"]), ep.HORIZON_MAX_SESSIONS)
        self.assertEqual(baked["baked_until"], baked["occurrences"][-1]["starts_at"])
        self.assertGreater(baked["baked_until"] - NOW, ep.RENEW_WHEN_DAYS_LEFT * 86_400,
                           "or the sweep would ask for a render every fifteen minutes")

    def test_cancelled_sessions_are_left_out(self):
        gone = session_id(at("2027-01-05T10:00"))
        baked = ep.bake(event(cancelled_sessions=[gone]), [], now=NOW)
        self.assertNotIn(gone, [row["occurrence_id"] for row in baked["occurrences"]])

    def test_each_modes_page_counts_its_own_registrants(self):
        start = at("2027-01-05T10:00")
        test_page = ep.bake(event(seat_limit=10), [record("test", start, 3)], now=NOW)
        live_page = ep.bake(event(seat_limit=10), [record("live", start, 9)], now=NOW)
        seats = lambda baked: next(row for row in baked["occurrences"] if row["starts_at"] == start)   # noqa: E731
        self.assertEqual((seats(test_page)["registered_count"], seats(live_page)["registered_count"]), (3, 9))
        self.assertEqual((html.event_seats_left(seats(test_page)), html.event_seats_left(seats(live_page))), (7, 1))

    def test_a_full_session_stays_in_the_page_for_its_registrants_and_is_not_offered(self):
        start = at("2027-01-05T10:00")
        baked = ep.bake(event(seat_limit=2), [record("test", start, 2)], now=NOW)
        row = next(row for row in baked["occurrences"] if row["starts_at"] == start)
        self.assertEqual(html._session_offer_facts(baked, row), {"open": 0, "left": 0})
        self.assertNotIn(row["occurrence_id"], [r["occurrence_id"] for r in html.event_open_occurrences(baked, now=NOW)])

    def test_a_session_booked_under_an_earlier_rule_is_written_out_closed(self):
        old = at("2027-01-06T15:00")                          # the rule never produces 15:00
        baked = ep.bake(event(), [record("test", old, 4)], now=NOW)
        row = next(row for row in baked["occurrences"] if row["starts_at"] == old)
        self.assertTrue(row["closed"])
        self.assertEqual(html._session_offer_facts(baked, row)["open"], 0)
        self.assertNotIn(row["occurrence_id"], [r["occurrence_id"] for r in html.event_open_occurrences(baked, now=NOW)])

    def test_a_booked_session_that_has_run_stays_while_its_replay_is_open_and_then_goes(self):
        ran = at("2027-01-03T10:00")                          # yesterday; replay_days is 2
        ids = lambda moment: [row["occurrence_id"] for row in ep.bake(event(), [record("test", ran, 4)], now=moment)["occurrences"]]   # noqa: E731
        self.assertIn(session_id(ran), ids(NOW))
        self.assertNotIn(session_id(ran), ids(NOW + 4 * 86_400))
        self.assertNotIn(session_id(at("2027-01-03T12:00")), ids(NOW), "one nobody booked matters to nobody")

    def test_a_hand_added_event_keeps_its_rows_with_the_modes_own_count(self):
        manual = {"tenant_id": TENANT, "event_id": "ev_1", "duration_minutes": 60, "occurrences": [
            {"occurrence_id": "o1", "starts_at": NOW + 86_400, "timezone": "UTC", "capacity": 10, "registered_count": 8}]}
        baked = ep.bake(manual, [{"occurrence_id": "o1", "starts_at": NOW + 86_400, "registered": 2}], now=NOW)
        self.assertEqual(baked["occurrences"][0]["registered_count"], 2)
        self.assertNotIn("baked_recurring", baked)
        self.assertEqual(ep.bake(manual, None, now=NOW)["occurrences"][0]["registered_count"], 8,
                         "records unreadable: the page still renders, with the event's own figure")


class TheRendererReadsItsOwnModesRecords(unittest.TestCase):
    def test_the_event_a_page_is_given_is_baked_in_the_pages_mode(self):
        events = FakeDocumentRepository("event_id")
        events.put({**event(seat_limit=10), "schema_version": "1.0.0", "document_type": "event"})
        store = InMemorySittingStore(events_repo=events)
        start = at("2027-01-05T10:00")
        for mode, seats in (("test", 3), ("live", 9)):
            store.transact([ws.materialize_write(TENANT, mode, "ev_1", {"occurrence_id": session_id(start), "starts_at": start}, seats=seats)])
        products = {"p": {"lead_capture": {"event_id": "ev_1"}}}
        count = lambda mode: next(   # noqa: E731
            row["registered_count"] for row in _load_events_for_products(TENANT, products, events, mode=mode, sittings=store, now=NOW)["ev_1"]["occurrences"]
            if row["starts_at"] == start)
        self.assertEqual((count("test"), count("live")), (3, 9))


class ThePageOfARecurringEvent(unittest.TestCase):
    def setUp(self):
        self.baked = ep.bake(event(seat_limit=25, sessions_shown=3), [record("test", at("2027-01-04T10:00"), 20)], now=NOW)

    def test_the_picker_is_a_group_the_script_keeps_current_showing_only_the_configured_number(self):
        rows = html.event_open_occurrences(self.baked, now=NOW)
        markup = html.render_occurrence_picker(rows[:3], shown=3)
        self.assertIn('data-picker-shown="3"', markup)
        self.assertEqual(markup.count('type="radio"'), 3)
        self.assertIn("5 left", markup)
        one = html.render_occurrence_picker(rows[:1], shown=1)
        self.assertIn("<fieldset", one, "never a hidden field: the session on offer changes as time passes")

    def test_one_calendar_file_serves_every_session(self):
        template = html._ics_template(self.baked)
        self.assertEqual((template.count("__ID__"), template.count("__START__"), template.count("__END__")), (1, 2, 1))
        self.assertIn("UID:__ID__@juniorbay", template)
        self.assertIn("DTSTART:__START__", template)
        self.assertIn("DTEND:__END__", template)
        row = self.baked["occurrences"][0]
        self.assertNotIn("ics", html._session_offer_facts(self.baked, row))
        # The row itself carries none: three hundred sessions each with a file was a 450 KB page (DEV).
        self.assertEqual(html._room_session_facts(self.baked, row)["ics"], "")
        manual = {"event_id": "ev_m", "title": "T", "duration_minutes": 60}
        self.assertIn("BEGIN:VCALENDAR", html._room_session_facts(manual, {"occurrence_id": "o1", "starts_at": NOW + 3600})["ics"])

    def test_the_script_offers_join_now_and_goes_straight_to_the_room(self):
        """The behaviour itself is verified in a browser on DEV; this holds the pieces in place."""
        import pathlib

        script = pathlib.Path(html.__file__).read_text(encoding="utf-8")
        for needle in ("row.dataset.joinNow = ''", "Join now — this session is in progress", "s.open !== 0",
                       "pickerEl.dataset.pickerShown", "'?r=' + encodeURIComponent(body.lead_id)"):
            self.assertIn(needle, script)


class Renewal(unittest.TestCase):
    def test_when_the_sweep_asks(self):
        week = ep.RENEW_WHEN_DAYS_LEFT * 86_400
        self.assertEqual(ep.renewal_due(NOW + week + 60, 0, now=NOW), "")
        self.assertEqual(ep.renewal_due(NOW + week - 60, 0, now=NOW), "request")
        self.assertEqual(ep.renewal_due(0, 0, now=NOW), "request", "a page that stamped nothing is asked for")
        self.assertEqual(ep.renewal_due(NOW + 60, NOW - 600, now=NOW), "wait")
        self.assertEqual(ep.renewal_due(NOW + 60, NOW - ep.RENEW_WAIT_SECONDS, now=NOW), "retry")
        self.assertEqual(ep.renewal_due(NOW + week + 60, NOW - 10 * 86_400, now=NOW), "",
                         "renewed: an old request is history, not a failure")

    def renew(self, horizon, pages_patch=None):
        """Each mode has its own pages, as it does in the table. Returns the TEST mode's."""
        worlds = {"test": world(), "live": world()}
        for mode in worlds:
            worlds[mode][2].rows["pg_live"].update(pages_patch or {})
        told = []
        result = ep.renew_horizon(event(), now=NOW, repositories_for=worlds.__getitem__,
                                  horizon_of=lambda mode, tenant, page_id: horizon,
                                  report=lambda mode, page_id, reason: told.append((mode, page_id)))
        self.live_pages = worlds["live"][2]
        return result, worlds["test"][2], told

    def test_a_page_running_out_is_asked_for_once_per_mode_without_being_written_back(self):
        result, pages, told = self.renew(NOW + 3 * 86_400)
        self.assertEqual((result, told), ({"requested": 2, "failed": 0}, []))
        self.assertEqual((pages.requests, pages.puts), ([("pg_live", NOW)], []))
        self.assertEqual((self.live_pages.requests, self.live_pages.puts), ([("pg_live", NOW)], []))

    def test_a_page_with_weeks_left_is_left_alone(self):
        result, pages, _ = self.renew(NOW + 20 * 86_400)
        self.assertEqual((result["requested"], pages.requests), (0, []))

    def test_a_request_that_produced_no_render_after_three_sweeps_is_counted_and_made_again(self):
        result, pages, told = self.renew(NOW + 86_400, {"republish_requested_at": NOW - ep.RENEW_WAIT_SECONDS - 1})
        self.assertEqual(result["failed"], 2)
        self.assertEqual(told, [("test", "pg_live"), ("live", "pg_live")])
        self.assertTrue(pages.requests)

    def test_a_page_its_tenant_unpublished_is_never_asked_for(self):
        result, pages, _ = self.renew(0, {"status": "draft"})
        self.assertEqual((result["requested"], pages.requests, pages.puts), (0, [], []))

    def test_a_hand_added_event_has_no_horizon(self):
        products, offers, pages = world()
        result = ep.renew_horizon({"tenant_id": TENANT, "event_id": "ev_1", "occurrences": []}, now=NOW,
                                  repositories_for=lambda mode: (products, offers, pages), horizon_of=lambda *a: 0)
        self.assertEqual((result["requested"], pages.requests), (0, []))


class TheSweepCountsAHorizonItCouldNotRenew(unittest.TestCase):
    def metric_lines(self, renew_fn):
        events = type("E", (FakeDocumentRepository,), {"scan_type": lambda self: [dict(d) for d in self.documents.values()]})("event_id")
        events.put({**event(), "schema_version": "1.0.0", "document_type": "event"})
        out = io.StringIO()
        with redirect_stdout(out), self.assertLogs("handlers.event_reminders", level="ERROR"):
            event_reminders.handler({}, None, events_repo=events, leads_repo=FakeDocumentRepository("lead_id"),
                                    sittings=InMemorySittingStore(events_repo=events), now_fn=lambda: NOW,
                                    send_fn=lambda *a: None, recording_check=lambda url: True, renew_fn=renew_fn)
        return [json.loads(line) for line in out.getvalue().splitlines() if line.startswith('{"_aws"')]

    def test_a_renewal_that_raises_is_counted_and_does_not_fail_the_sweep(self):
        def broken(record, *, now):
            raise RuntimeError("AccessDenied")
        lines = self.metric_lines(broken)
        self.assertEqual([line["HorizonNotRenewed"] for line in lines], [1])
        self.assertEqual(lines[0]["_aws"]["CloudWatchMetrics"][0]["Metrics"][0]["Name"], "HorizonNotRenewed")


if __name__ == "__main__":
    unittest.main()
