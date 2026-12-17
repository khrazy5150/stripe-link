"""Reminders are recoverable delivery attempts with bounded retries and visible failures
(plans/WEBINAR_SALES.md §5.6, §14.5), per mode, for hand-added and recurring sessions alike."""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from handlers import event_reminders
from stripe_link.domain import webinar_sales as ws
from stripe_link.domain.event_schedule import session_id
from tests.fakes import FakeDocumentRepository
from tests.registration_fixtures import store_over

NY = ZoneInfo("America/New_York")
at = lambda text: int(datetime.fromisoformat(text).replace(tzinfo=NY).timestamp())   # noqa: E731
START = at("2027-01-04T10:00")
OCC = session_id(START)
RULE = {"kind": "every_n_hours", "timezone": "America/New_York", "hours": 2, "first": "08:00", "last": "12:00"}


class Killed(BaseException):
    """The function dying mid-sweep: nothing in the handler catches it, as nothing catches a timeout."""


class Events(FakeDocumentRepository):
    def scan_type(self):
        return [dict(d) for d in self.documents.values()]


class Sweeps(unittest.TestCase):
    def setUp(self):
        self.events = Events("event_id")
        self.events.put({"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1", "event_id": "ev_1",
                         "title": "Weekly training", "duration_minutes": 60, "delivery": "live", "schedule": dict(RULE)})
        self.leads = FakeDocumentRepository("lead_id")
        self.store = store_over(self.leads, self.events)
        self.sent, self.refuse, self.die_after, self.die_before = [], set(), None, None
        for n, mode in ((1, "test"), (2, "test"), (3, "test"), (4, "live")):
            self.registrant(n, mode)

    def registrant(self, n, mode, *, start=START, registered=START - 3 * 86_400, **extra):
        lead = {"tenant_id": "t1", "lead_id": f"lead_{n}", "event_id": "ev_1", "occurrence_id": session_id(start),
                "fields": {"email": f"p{n}@x.co"}, "email_normalized": f"p{n}@x.co", "stripe_mode": mode,
                "status": "new", "created_at": registered, "attend_token": "tok", "page_url": "https://shop.example/w", **extra}
        outcome, _ = ws.register(self.store, tenant_id="t1", mode=mode, event=self.events.get("t1", "ev_1"),
                                 occurrence={"occurrence_id": session_id(start), "starts_at": start, "timezone": "America/New_York"},
                                 lead=lead, now=registered)
        self.assertEqual(outcome, ws.REGISTERED)

    def send(self, record, occurrence, who, lead_minutes, tenant_id):
        if who["email"] in self.refuse:
            raise RuntimeError("MessageRejected")
        if self.die_before is not None and len(self.sent) >= self.die_before:
            self.die_before = None
            raise Killed()
        self.sent.append((who["email"], lead_minutes))
        if self.die_after is not None and len(self.sent) >= self.die_after:
            self.die_after = None
            raise Killed()

    def sweep(self, now, owner="sweep-1"):
        context = type("Context", (), {"aws_request_id": owner})()
        return event_reminders.handler({}, context, events_repo=self.events, leads_repo=self.leads, sittings=self.store,
                                       now_fn=lambda: now, send_fn=self.send, catalog_for=None,
                                       recording_check=lambda url: True, confirm_fn=self.confirm, renew_fn=lambda *a, **k: None)

    def confirm(self, record, occurrence, who, tenant_id):
        self.sent.append((who["email"], "confirmation"))

    def state(self, lead_minutes=60, mode="test"):
        return ws.reminder_view(self.store.get("t1", ws.sitting_key(mode, "ev_1", OCC)), lead_minutes)

    def marked(self, lead_minutes=60):
        return sorted(lead["lead_id"] for lead in self.leads.documents.values() if lead.get(ws.reminded_field(lead_minutes)))


class TheOrdinaryCase(Sweeps):
    def test_a_recurring_session_is_reminded_from_its_record_per_mode(self):
        result = self.sweep(START - 1800)
        self.assertEqual(sorted(self.sent), [(f"p{n}@x.co", 60) for n in (1, 2, 3, 4)])
        self.assertEqual((result["notices"], result["sent"], result["failed"]), (2, 4, 0))
        self.assertEqual([(self.state(60, m)["state"], self.state(60, m)["recipients"]) for m in ("test", "live")],
                         [("sent", 3), ("sent", 1)])
        self.assertEqual(self.state(1440)["state"], "superseded")
        self.assertEqual(self.marked(), ["lead_1", "lead_2", "lead_3", "lead_4"])
        self.sweep(START - 900)
        self.assertEqual(len(self.sent), 4, "settled: never again")

    def test_a_session_nobody_registered_for_has_no_record_and_is_never_read_as_one(self):
        before = dict(self.store.items)
        self.sweep(at("2027-01-04T11:30"))                 # the 12:00 session starts in thirty minutes
        self.assertEqual(self.sent, [])
        self.assertEqual({k: v for k, v in self.store.items.items() if session_id(at("2027-01-04T12:00")) in k[1]}, {})
        self.assertEqual(set(self.store.items), set(before))

    def test_a_session_kept_from_an_earlier_schedule_is_still_reminded(self):
        event = self.events.get("t1", "ev_1")
        self.events.put({**event, "schedule": {**RULE, "first": "09:00", "last": "13:00"}})     # 10:00 is gone
        self.sweep(START - 1800)
        self.assertEqual(len(self.sent), 4)

    def test_somebody_who_gave_the_seat_back_is_not_reminded(self):
        lead = self.leads.get("t1", "lead_2")
        ws.unregister(self.store, tenant_id="t1", mode="test", lead=lead, now=START - 86_400)
        self.sweep(START - 1800)
        self.assertNotIn(("p2@x.co", 60), self.sent)


class ACrashLosesNothing(Sweeps):
    def test_a_sweep_killed_after_claiming_is_completed_by_the_next_one_after_the_lease(self):
        self.die_before = 0
        with self.assertRaises(Killed):
            self.sweep(START - 3000)
        self.assertEqual((self.state()["state"], self.state()["owner"], self.state()["attempts"]), ("sending", "sweep-1", 1))
        self.sweep(START - 2900, owner="sweep-2")
        self.assertEqual(self.sent, [("p4@x.co", 60)], "the lease is still running: test mode is left alone")
        self.sweep(START - 3000 + ws.REMINDER_LEASE_SECONDS, owner="sweep-3")
        self.assertEqual(sorted(e for e, _ in self.sent), ["p1@x.co", "p2@x.co", "p3@x.co", "p4@x.co"])
        self.assertEqual((self.state()["state"], self.state()["attempts"], self.state()["recipients"]), ("sent", 2, 3))

    def test_a_sweep_killed_half_way_through_its_recipients_skips_nobody_and_repeats_nobody_marked(self):
        self.die_after = 2                                   # dies as the second message is accepted
        with self.assertRaises(Killed):
            self.sweep(START - 3000)
        self.assertEqual(self.marked(), ["lead_1"], "the second was accepted and its mark never written")
        self.sweep(START - 3000 + ws.REMINDER_LEASE_SECONDS, owner="sweep-2")
        emails = [e for e, _ in self.sent]
        self.assertEqual(sorted(set(emails)), ["p1@x.co", "p2@x.co", "p3@x.co", "p4@x.co"], "nobody skipped")
        self.assertEqual(emails.count("p1@x.co"), 1, "marked: never twice")
        self.assertEqual(emails.count("p2@x.co"), 2, "the one duplicate a crash can cause: one message, one person")
        self.assertEqual(self.state()["state"], "sent")

    def test_a_second_sweep_arriving_while_the_first_holds_the_lease_does_nothing(self):
        sitting = self.store.get("t1", ws.sitting_key("test", "ev_1", OCC))
        occurrence = {"occurrence_id": OCC, "starts_at": START}
        first = ws.claim_reminder(self.store, tenant_id="t1", mode="test", event_id="ev_1", occurrence=occurrence,
                                  sitting=sitting, lead_minutes=60, owner="first", now=START - 3000)
        self.assertEqual(first["owner"], "first")
        # The second read the record before the first claimed it, and after.
        for stale in (sitting, self.store.get("t1", ws.sitting_key("test", "ev_1", OCC))):
            self.assertIsNone(ws.claim_reminder(self.store, tenant_id="t1", mode="test", event_id="ev_1",
                                                occurrence=occurrence, sitting=stale, lead_minutes=60,
                                                owner="second", now=START - 2990))
        self.assertEqual(self.state()["owner"], "first")

    def test_a_sweep_whose_lease_was_taken_cannot_mark_or_finish(self):
        occurrence = {"occurrence_id": OCC, "starts_at": START}
        key = ws.sitting_key("test", "ev_1", OCC)
        slow = ws.claim_reminder(self.store, tenant_id="t1", mode="test", event_id="ev_1", occurrence=occurrence,
                                 sitting=self.store.get("t1", key), lead_minutes=60, owner="slow", now=START - 3000)
        taker = ws.claim_reminder(self.store, tenant_id="t1", mode="test", event_id="ev_1", occurrence=occurrence,
                                  sitting=self.store.get("t1", key), lead_minutes=60, owner="taker",
                                  now=START - 3000 + ws.REMINDER_LEASE_SECONDS)
        self.assertEqual(taker["attempts"], 2)
        common = dict(tenant_id="t1", mode="test", event_id="ev_1", occurrence=occurrence)
        self.assertFalse(ws.mark_reminded(self.store, lead_id="lead_1", claim=slow, now=START - 2000, **common))
        self.assertEqual(self.marked(), [])
        self.assertEqual(ws.finish_reminder(self.store, claim=slow, recipients=3, missed=0, now=START - 2000, **common), "")
        self.assertEqual((self.state()["state"], self.state()["owner"]), ("sending", "taker"))
        self.assertTrue(ws.mark_reminded(self.store, lead_id="lead_1", claim=taker, now=START - 2000, **common))
        self.assertEqual(ws.finish_reminder(self.store, claim=taker, recipients=3, missed=0, now=START - 2000, **common), "sent")


class RetriesAreBoundedAndFailuresAreVisible(Sweeps):
    def test_a_refused_address_is_retried_three_times_then_the_reminder_is_failed_with_the_number_missed(self):
        self.refuse = {"p2@x.co"}
        with self.assertLogs(level="WARNING") as logs:
            for n in range(4):
                self.sweep(START - 3000 + n * 60)
        self.assertEqual([e for e, _ in self.sent if e != "p4@x.co"], ["p1@x.co", "p3@x.co"], "the reached are not re-sent")
        view = self.state()
        self.assertEqual((view["state"], view["attempts"], view["missed"], view["recipients"]), ("failed", 3, 1, 2))
        self.assertTrue(any("did not reach 1 registrant(s) after 3 attempts" in line for line in logs.output))
        self.assertNotIn("p2@x.co", " ".join(logs.output), "never the address")
        self.assertEqual(ws.reminder_summary(self.store.get("t1", ws.sitting_key("test", "ev_1", OCC)))[-1]["state"], "failed")

    def test_the_session_starting_ends_the_retries(self):
        self.refuse = {"p2@x.co"}
        with self.assertLogs(level="WARNING"):
            self.sweep(START - 3000)
        self.assertEqual(self.state()["state"], "pending")
        self.sweep(START + 60)
        self.assertEqual(self.state()["state"], "failed")

    def test_one_modes_failure_is_not_the_others(self):
        self.refuse = {"p4@x.co"}
        with self.assertLogs(level="WARNING"):
            self.sweep(START - 3000)
        self.assertEqual((self.state(60, "test")["state"], self.state(60, "live")["state"]), ("sent", "pending"))


class AConfirmationThatNeverWas(Sweeps):
    def test_it_is_sent_again_by_the_sweep_once_and_only_where_it_is_owed(self):
        self.registrant(5, "test", registered=START - 7200, confirmation_pending=True)
        self.registrant(6, "test", registered=START - 7200)                       # confirmed at registration
        self.sweep(START - 7000)                                                  # 200 s on: older than two minutes
        self.assertEqual([s for s in self.sent if s[1] == "confirmation"], [("p5@x.co", "confirmation")])
        lead = self.leads.get("t1", "lead_5")
        self.assertEqual((lead["confirmation_pending"], lead["confirmation_attempts"]), (False, 1))
        self.sweep(START - 6000)
        self.assertEqual(len([s for s in self.sent if s[1] == "confirmation"]), 1)

    def test_it_stops_after_three_attempts(self):
        self.registrant(5, "test", registered=START - 7200, confirmation_pending=True)
        self.confirm = lambda *a: (_ for _ in ()).throw(RuntimeError("MessageRejected"))
        with self.assertLogs(level="WARNING"):
            for n in range(5):
                self.sweep(START - 7000 + n * 60)
        self.assertEqual(self.leads.get("t1", "lead_5")["confirmation_attempts"], 3)


if __name__ == "__main__":
    unittest.main()


class RemindersWithheldFromNamedRegistrations(Sweeps):
    """Two historical registrations are not sent reminders (§23.12). It is written on their mode's record
    of the session, and nothing about the registration itself changes."""

    def withhold(self, lead_id, mode):
        key = ws.sitting_key(mode, "ev_1", OCC)
        held = ws.reminders_withheld(self.store.get("t1", key))
        self.store.transact([ws.Write(ws.SITTINGS, "t1", key, expect_exists=True,
                                      set={ws.WITHHELD: {**held, lead_id: {"reason": "historical", "at": 1}}})])

    def test_the_only_registrant_of_a_mode_is_not_mailed_and_nothing_says_sent(self):
        before = dict(self.leads.get("t1", "lead_4"))
        self.withhold("lead_4", "live")
        totals = self.sweep(START - 1800)
        self.assertEqual(sorted(self.sent), [(f"p{n}@x.co", 60) for n in (1, 2, 3)], "the test mode is untouched")
        self.assertEqual(totals["withheld"], 1)
        self.assertEqual(self.state(mode="live")["state"], ws.R_WITHHELD)
        self.assertEqual(self.state(mode="live")["recipients"], 0)
        self.assertEqual(self.state(mode="test")["state"], ws.R_SENT)
        self.assertEqual(self.leads.get("t1", "lead_4"), before, "the registration is as it was: not marked reminded")
        self.sent.clear()
        self.assertEqual(self.sweep(START - 900)["withheld"], 0, "settled: not looked at again")
        self.assertEqual(self.sent, [])

    def test_the_day_before_reminder_is_withheld_too(self):
        self.withhold("lead_4", "live")
        self.sweep(START - 86_400 + 60)
        self.assertNotIn(("p4@x.co", 1440), self.sent)
        self.assertEqual(self.state(1440, "live")["state"], ws.R_WITHHELD)

    def test_others_in_the_same_session_and_mode_are_still_reminded(self):
        self.withhold("lead_2", "test")
        self.sweep(START - 1800)
        self.assertEqual(sorted(self.sent), [("p1@x.co", 60), ("p3@x.co", 60), ("p4@x.co", 60)])
        view = self.state()
        self.assertEqual((view["state"], view["recipients"]), (ws.R_SENT, 2), "it counts who it reached, and no more")
        self.assertEqual(self.marked(), ["lead_1", "lead_3", "lead_4"])

    def test_it_names_a_registration_in_one_session_of_one_mode_and_nothing_wider(self):
        self.registrant(5, "live", start=START + 7200)      # a registration of ANOTHER session
        self.withhold("lead_5", "live")                     # named on this session's record, where it is not
        self.sweep(START + 7200 - 1800)
        self.assertIn(("p5@x.co", 60), self.sent)


class SeatsShownOnThePage(Sweeps):
    """A published page shows the seats left as of its last render. The sweep asks a mode's pages to
    render again when a limited session's count has moved (plans/WEBINAR_SALES.md §7.2)."""

    def setUp(self):
        super().setUp()
        self.asked = []

    def refresh(self, now=START - 86_400 * 2):
        record = self.events.get("t1", "ev_1")
        booked = event_reminders._Booked(record, self.store, self.leads)
        return event_reminders.refresh_seat_counts(
            record, booked, self.store, now=now,
            republish=lambda tenant, event_id, now, modes: self.asked.append(modes) or [f"{modes[0]}:pg_1"])

    def limited(self, seats=10):
        self.events.put({**self.events.get("t1", "ev_1"), "seat_limit": seats})

    def test_each_mode_whose_count_moved_is_asked_once_and_then_left_alone(self):
        self.limited()
        self.assertEqual(self.refresh(), 2)
        self.assertEqual(sorted(self.asked), [("live",), ("test",)])
        self.assertEqual([self.store.get("t1", ws.sitting_key(mode, "ev_1", OCC))[event_reminders.PAGE_SEATS]
                          for mode in ("test", "live")], [3, 1])
        self.assertEqual((self.refresh(), len(self.asked)), (0, 2), "nothing moved: nothing asked")

    def test_only_the_mode_that_changed_is_rendered_again(self):
        self.limited()
        self.refresh()
        self.registrant(5, "test")
        self.assertEqual(self.refresh(), 1)
        self.assertEqual(self.asked[-1], ("test",))

    def test_a_session_without_a_seat_limit_shows_no_count_and_asks_for_nothing(self):
        self.assertEqual((self.refresh(), self.asked), (0, []))

    def test_a_session_that_has_started_is_not_refreshed(self):
        self.limited()
        self.assertEqual(self.refresh(now=START + 60), 0)

    def test_the_sweep_runs_it_and_survives_its_failure(self):
        self.limited()

        def broken(*a, **k):
            raise RuntimeError("pages table unreachable")

        context = type("Context", (), {"aws_request_id": "s"})()
        out = event_reminders.handler({}, context, events_repo=self.events, leads_repo=self.leads, sittings=self.store,
                                      now_fn=lambda: START - 86_400 * 2, send_fn=self.send, catalog_for=None,
                                      recording_check=lambda url: True, confirm_fn=self.confirm,
                                      renew_fn=lambda *a, **k: None, seats_fn=broken)
        self.assertEqual(out["pages"], 0)
