"""A recurring event: the rule read as the occurrences the rest of the event domain already understands
(plans/WEBINAR_SALES.md §5.1-§5.3)."""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from stripe_link.domain import events
from stripe_link.domain.documents import DocumentValidationError, validate_event
from stripe_link.domain.event_schedule import session_id

NY = ZoneInfo("America/New_York")


def at(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=NY).timestamp())


NOW = at("2027-01-04T07:00")
RULE = {"kind": "every_n_hours", "timezone": "America/New_York", "hours": 2, "first": "08:00", "last": "12:00"}


def event(**extra):
    return {"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1", "event_id": "ev_1",
            "title": "Weekly training", "duration_minutes": 60, "schedule": dict(RULE), **extra}


class ASessionIsItsRule(unittest.TestCase):
    def test_an_id_the_rule_produces_is_this_events_session(self):
        start = at("2027-01-04T10:00")
        row = events.occurrence_by_id(event(seat_limit=25), session_id(start))
        self.assertEqual((row["starts_at"], row["timezone"], row["capacity"], row["status"]),
                         (start, "America/New_York", 25, "scheduled"))

    def test_an_invented_id_a_past_rules_id_and_a_manual_events_id_are_not(self):
        for wrong in (session_id(at("2027-01-04T09:00")), session_id(at("2027-01-04T14:00")), "occ_s123", "occ_made_up"):
            self.assertIsNone(events.occurrence_by_id(event(), wrong))
        manual = event(schedule={"kind": "manual"})
        self.assertIsNone(events.occurrence_by_id(manual, session_id(at("2027-01-04T10:00"))))

    def test_registration_follows_the_same_states(self):
        ok = lambda e, t: events.accepts_registration(e, session_id(at(t)), now=NOW)
        self.assertEqual(ok(event(), "2027-01-04T10:00"), (True, events.OPEN))
        self.assertEqual(ok(event(), "2027-01-03T10:00"), (False, events.PASSED))
        self.assertEqual(ok(event(), "2027-01-04T11:00"), (False, "unknown"))
        cancelled = event(cancelled_sessions=[session_id(at("2027-01-04T10:00"))])
        self.assertEqual(ok(cancelled, "2027-01-04T10:00"), (False, events.CANCELLED))
        self.assertEqual(ok(cancelled, "2027-01-04T12:00"), (True, events.OPEN))

    def test_the_next_sessions_skip_cancelled_ones_and_stay_in_order(self):
        cancelled = event(cancelled_sessions=[session_id(at("2027-01-04T08:00"))])
        got = [row["starts_at"] for row in events.upcoming_rule_occurrences(cancelled, now=NOW, count=3)]
        self.assertEqual(got, [at("2027-01-04T10:00"), at("2027-01-04T12:00"), at("2027-01-05T08:00")])
        self.assertEqual(events.next_occurrence(cancelled, now=NOW)["starts_at"], at("2027-01-04T10:00"))
        self.assertEqual(len(events.open_occurrences(event(), now=NOW)), 5)

    def test_the_session_running_now_is_found_without_a_record(self):
        self.assertIsNone(events.live_occurrence(event(), now=NOW))
        running = events.live_occurrence(event(), now=at("2027-01-04T08:20"))
        self.assertEqual(running["starts_at"], at("2027-01-04T08:00"))
        self.assertIsNone(events.live_occurrence(event(), now=at("2027-01-04T09:00")), "it ended at 9:00")

    def test_a_session_booked_under_an_earlier_rule_is_kept_exactly_and_closed(self):
        start = at("2027-01-04T15:00")                        # not on the current rule
        sitting = {"occurrence_id": session_id(start), "starts_at": start, "timezone": "America/Chicago", "status": "scheduled"}
        row = events.booked_occurrence(event(), sitting)
        self.assertEqual((row["occurrence_id"], row["starts_at"], row["timezone"]), (session_id(start), start, "America/Chicago"))
        self.assertEqual(events.registration_state(row, now=NOW), events.CLOSED)
        self.assertEqual(events.session_state(event(), row, now=start + 60), events.LIVE, "it still runs")
        self.assertEqual(events.booked_occurrence(event(), {**sitting, "status": "cancelled"})["status"], "cancelled")
        for nothing in (None, {}, {"occurrence_id": "x"}):
            self.assertIsNone(events.booked_occurrence(event(), nothing))


class WhatMayBeSaved(unittest.TestCase):
    def refuse(self, document, saying):
        with self.assertRaises(DocumentValidationError) as raised:
            validate_event(document)
        self.assertIn(saying, str(raised.exception))

    def test_a_recurring_event_and_an_event_with_no_schedule_both_save(self):
        validate_event(event(sessions_shown=5, seat_limit=0, cancelled_sessions=[session_id(NOW)]))
        validate_event(event(schedule=None, occurrences=[{"occurrence_id": "o1", "starts_at": NOW}]))

    def test_the_rule_must_run_and_fit_the_recording(self):
        self.refuse(event(duration_minutes=150), "overlap")
        self.refuse(event(schedule={**RULE, "hours": 5}), "every 1, 2, 3, 4, 6, 8 or 12 hours")

    def test_one_schedule_mode_per_event(self):
        self.refuse(event(occurrences=[{"occurrence_id": "o1", "starts_at": NOW}]), "come from its schedule")

    def test_the_new_fields_are_checked(self):
        self.refuse(event(sessions_shown=6), "from 1 to 5")
        self.refuse(event(seat_limit=-1), "seat_limit")
        self.refuse(event(cancelled_sessions=["occ_made_up"]), "cancelled_sessions")


if __name__ == "__main__":
    unittest.main()
