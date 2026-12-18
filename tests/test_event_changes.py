"""What a change to an event does to the people booked on it (plans/WEBINAR_SALES.md §5.3, §5.4, §5.7, and
the P3 acceptance criteria of §11): a schedule change keeps booked sessions, a stale save is refused, a
recording-length change asks first and updates calendars, and cancelling a session tells everybody,
expires what is still open and touches nothing that is paid."""
import json
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from handlers import event_reminders
from handlers.events import handler
from stripe_link.domain import webinar_sales as ws
from stripe_link.domain.event_schedule import session_id
from stripe_link.domain.ics import invite_for_occurrence
from tests.fakes import FakeDocumentRepository
from tests.registration_fixtures import store_over

NY = ZoneInfo("America/New_York")
at = lambda text: int(datetime.fromisoformat(text).replace(tzinfo=NY).timestamp())   # noqa: E731
NOW = at("2027-01-02T09:00")
START = at("2027-01-04T10:00")
OCC = session_id(START)
RULE = {"kind": "every_n_hours", "timezone": "America/New_York", "hours": 2, "first": "08:00", "last": "12:00"}
MOVED = {**RULE, "first": "09:00", "last": "13:00"}                       # 10:00 is no longer produced


class Killed(BaseException):
    pass


class Events(FakeDocumentRepository):
    def scan_type(self):
        return [dict(d) for d in self.documents.values()]


def _recurring(**extra):
    return {"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1", "event_id": "ev_1",
            "title": "Weekly training", "duration_minutes": 60, "delivery": "live", "schedule": dict(RULE), **extra}


def _manual(*rows, **extra):
    return {"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1", "event_id": "ev_1",
            "title": "Live training", "duration_minutes": 60, "delivery": "live", "occurrences": list(rows), **extra}


def _row(occurrence_id="o1", starts=START, status="scheduled", **extra):
    return {"occurrence_id": occurrence_id, "starts_at": starts, "timezone": "America/New_York", "status": status, **extra}


class Changes(unittest.TestCase):
    EVENT = staticmethod(_recurring)

    def setUp(self):
        self.events = Events("event_id")
        self.leads = FakeDocumentRepository("lead_id")
        self.store = store_over(self.leads, self.events)
        self.told, self.expired, self.republished = [], [], []
        self.refuse, self.die_after, self.open_checkouts = set(), None, set()
        self.stripe_down, self.paid_meanwhile = set(), {}
        self.alerts, self.sns_down = [], False
        self.assertEqual(self.save(self.EVENT())["statusCode"], 201)

    # -- the tenant's actions ----------------------------------------------------------------------
    def call(self, request, now=NOW):
        return handler(request, type("C", (), {"aws_request_id": "req-1"})(), events_repo=self.events,
                       leads_repo=self.leads, sittings=self.store, now_fn=lambda: now, notice_fn=self.notice,
                       republish_fn=lambda tenant, event_id: self.republished.append(event_id),
                       expire_fn=self.expire)

    def save(self, document, now=NOW, confirm=""):
        return self.call({"httpMethod": "POST", "body": json.dumps(document), "resource": "/events",
                          "queryStringParameters": {"confirm": confirm} if confirm else None}, now)

    def edit(self, now=NOW, confirm="", **changes):
        return self.save({**self.stored(), **changes}, now, confirm)

    def cancel(self, occurrence_id=OCC, now=NOW):
        return self.call({"httpMethod": "POST", "resource": "/events/{event_id}/sessions/{occurrence_id}/cancel",
                          "queryStringParameters": {"tenant_id": "t1"},
                          "pathParameters": {"event_id": "ev_1", "occurrence_id": occurrence_id}}, now)

    def sessions(self, mode="test", now=NOW):
        response = self.call({"httpMethod": "GET", "resource": "/events/{event_id}/sessions",
                              "queryStringParameters": {"tenant_id": "t1", "mode": mode},
                              "pathParameters": {"event_id": "ev_1"}}, now)
        return {row["occurrence_id"]: row for row in json.loads(response["body"])["sessions"]}

    def stored(self):
        return self.events.get("t1", "ev_1")

    @staticmethod
    def body(response):
        return json.loads(response["body"])

    # -- the world ---------------------------------------------------------------------------------
    def notice(self, record, session, who, slot, tenant_id, now=None):
        if who["email"] in self.refuse:
            raise RuntimeError("MessageRejected")
        self.told.append((who["email"], slot, session["occurrence_id"], who["stripe_mode"]))
        if self.die_after is not None and len(self.told) >= self.die_after:
            self.die_after = None
            raise Killed()

    def expire(self, tenant_id, mode, checkout_id, cancelled_at=0):
        if checkout_id in self.stripe_down:
            raise RuntimeError("Stripe could not be reached")
        self.expired.append((mode, checkout_id))
        if checkout_id in self.paid_meanwhile:
            return dict(self.paid_meanwhile[checkout_id])
        return "expired" if checkout_id in self.open_checkouts else "left"

    def register(self, n, mode="test", occurrence_id=OCC, start=START, now=NOW - 3600, **extra):
        lead = {"tenant_id": "t1", "lead_id": f"lead_{mode}_{n}", "event_id": "ev_1", "occurrence_id": occurrence_id,
                "fields": {"email": f"{mode}{n}@x.co"}, "email_normalized": f"{mode}{n}@x.co", "stripe_mode": mode,
                "status": "new", "created_at": now, "attend_token": f"tok{n}", "page_url": "https://shop.example/w",
                **extra}
        outcome, _ = ws.register(self.store, tenant_id="t1", mode=mode, event=self.stored(),
                                 occurrence={"occurrence_id": occurrence_id, "starts_at": start,
                                             "timezone": "America/New_York"}, lead=lead, now=now)
        return outcome

    def decision(self, mode="test", occurrence_id=OCC, now=NOW):
        record = self.store.get("t1", ws.sitting_key(mode, "ev_1", occurrence_id))
        return ws.registration_decision(self.stored(), occurrence_id, record, now=now)

    def sweep(self, now):
        return event_reminders.handler(
            {}, type("C", (), {"aws_request_id": "sweep"})(), events_repo=self.events, leads_repo=self.leads,
            sittings=self.store, now_fn=lambda: now, send_fn=lambda *a: self.told.append((a[2]["email"], a[3], a[1]["occurrence_id"], a[2]["stripe_mode"])),
            catalog_for=None, recording_check=lambda url: True, confirm_fn=lambda *a: None,
            renew_fn=lambda *a, **k: None, notice_fn=self.notice, expire_fn=self.expire, alert_fn=self.alert)

    def alert(self, facts):
        if self.sns_down:
            raise RuntimeError("SNS could not be reached")
        self.alerts.append(dict(facts))


class AScheduleChangeKeepsBookedSessions(Changes):
    def test_25_registrants_keep_their_session_links_reminders_and_calendar_entry_and_it_takes_no_new_sign_ups(self):
        for n in range(25):
            self.assertEqual(self.register(n), ws.REGISTERED)
        before_ics = invite_for_occurrence(self.stored(), ws.session_for(self.stored(), OCC, None), now=NOW)
        self.assertEqual(self.edit(schedule=MOVED)["statusCode"], 201)

        record = self.store.get("t1", ws.sitting_key("test", "ev_1", OCC))
        kept = ws.session_for(self.stored(), OCC, record)
        self.assertEqual((kept["occurrence_id"], kept["starts_at"], kept["timezone"]), (OCC, START, "America/New_York"))
        self.assertEqual(record["registered"], 25)
        # The link: each registration still names this session, and its token still opens it.
        for n in range(25):
            lead = self.leads.get("t1", f"lead_test_{n}")
            ws.verify_registrant(lead, f"tok{n}", mode="test", event_id="ev_1", occurrence_id=OCC)
        # The calendar entry: same UID, same times, so nothing in anybody's calendar is orphaned.
        after_ics = invite_for_occurrence(self.stored(), kept, now=NOW)
        self.assertEqual(before_ics, after_ics)
        # No new sign-ups, by the server's own decision and by a real attempt.
        ok, reason, _ = self.decision()
        self.assertEqual((ok, reason), (False, "closed"))
        self.assertNotIn(OCC, {s for s in self.sessions() if self.sessions()[s]["on_schedule"]})
        # The reminders still go, to all 25, from the kept record.
        self.told.clear()
        self.sweep(START - 1800)
        self.assertEqual(sorted(e for e, slot, _, _ in self.told if slot == 60), sorted(f"test{n}@x.co" for n in range(25)))

    def test_an_unbooked_session_simply_follows_the_new_rule(self):
        self.edit(schedule=MOVED)
        ids = set(self.sessions())
        self.assertNotIn(OCC, ids)
        self.assertIn(session_id(at("2027-01-02T11:00")), ids)

    def test_a_registration_made_against_the_old_rule_does_not_commit_after_the_change(self):
        seen = self.stored()                                    # what the visitor's request read
        self.edit(schedule=MOVED)
        outcome, _ = ws.register(
            self.store, tenant_id="t1", mode="test", event=seen,
            occurrence={"occurrence_id": OCC, "starts_at": START, "timezone": "America/New_York"},
            lead={"tenant_id": "t1", "lead_id": "lead_late", "event_id": "ev_1", "occurrence_id": OCC,
                  "fields": {"email": "late@x.co"}, "email_normalized": "late@x.co", "stripe_mode": "test",
                  "status": "new", "created_at": NOW}, now=NOW)
        self.assertEqual(outcome, ws.EVENT_CHANGED)
        self.assertIsNone(self.store.get("t1", ws.sitting_key("test", "ev_1", OCC)))
        self.assertIsNone(self.leads.get("t1", "lead_late"))

    def test_the_seat_limit_cannot_go_below_the_number_registered(self):
        for n in range(3):
            self.register(n)
        refused = self.edit(seat_limit=2)
        self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (409, "seat_limit_below_registered"))
        self.assertEqual(self.edit(seat_limit=3)["statusCode"], 201)

    def test_the_schedule_revision_moves_only_when_the_rule_does(self):
        self.assertEqual(self.stored()["schedule"]["revision"], 1)
        self.edit(title="Renamed")
        self.assertEqual((self.stored()["revision"], self.stored()["schedule"]["revision"]), (2, 1))
        self.edit(schedule=MOVED)
        self.assertEqual((self.stored()["revision"], self.stored()["schedule"]["revision"]), (3, 2))


class AStaleSaveIsRefused(Changes):
    def test_an_editor_holding_an_older_copy_cannot_save_and_no_count_is_lost(self):
        mine = self.stored()                                    # the editor opens the event
        self.register(1)
        self.register(2)
        self.assertEqual(self.cancel(session_id(at("2027-01-04T12:00")))["statusCode"], 200)   # meanwhile
        refused = self.save({**mine, "title": "My edit"})
        self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (409, "event_changed"))
        self.assertEqual(self.stored()["title"], "Weekly training")
        self.assertEqual(self.stored()["cancelled_sessions"], [session_id(at("2027-01-04T12:00"))])
        self.assertEqual(self.store.get("t1", ws.sitting_key("test", "ev_1", OCC))["registered"], 2)
        self.assertEqual(self.republished.count("ev_1"), 2, "the first save and the cancellation, not the refusal")

    def test_a_save_cannot_write_what_only_the_server_writes(self):
        self.cancel(session_id(at("2027-01-04T12:00")))
        self.edit(cancelled_sessions=[], pending_notices=["cancel:occ_s1"])
        self.assertEqual(self.stored()["cancelled_sessions"], [session_id(at("2027-01-04T12:00"))])
        self.assertNotIn("cancel:occ_s1", self.stored().get("pending_notices") or [])

    def test_a_second_event_with_the_same_id_is_refused_not_overwritten(self):
        again = self.save(_recurring(title="Another"))
        self.assertEqual(again["statusCode"], 409)
        self.assertEqual(self.stored()["title"], "Weekly training")


class ARecordingLengthChangeIsNotSilent(Changes):
    def test_it_asks_then_updates_every_booked_registrants_calendar(self):
        for n in range(3):
            self.register(n)
        self.register(9, "live")
        asked = self.edit(duration_minutes=90)
        self.assertEqual((asked["statusCode"], self.body(asked)["error"]), (409, "confirm_duration_change"))
        self.assertEqual((self.body(asked)["sessions"], self.body(asked)["registrants"]), (1, 4))
        self.assertEqual((self.stored()["duration_minutes"], self.told), (60, []))

        self.assertEqual(self.edit(duration_minutes=90, confirm="duration")["statusCode"], 201)
        slot = f"update{self.stored()['revision']}"
        self.assertEqual(sorted(self.told), sorted([(f"test{n}@x.co", slot, OCC, "test") for n in range(3)]
                                                   + [("live9@x.co", slot, OCC, "live")]))
        self.assertFalse(self.stored().get("pending_notices"), "everybody reached: nothing left owed")
        self.edit(title="Renamed")
        self.assertEqual(len(self.told), 4, "an unrelated save announces nothing")

    def test_a_length_detected_to_the_second_is_a_change_of_length_like_any_other(self):
        """The recording turns out to be 57:02, not the 60 minutes typed in (§25.13). Booked people's
        calendars end at a different time, so it is asked and announced exactly as a typed change is --
        including when the whole minutes would not have moved at all."""
        self.register(1)
        asked = self.edit(duration_seconds=3422, duration_minutes=58)
        self.assertEqual(self.body(asked)["error"], "confirm_duration_change")
        self.assertNotIn("duration_seconds", self.stored())
        self.assertEqual(self.edit(duration_seconds=3422, duration_minutes=58, confirm="duration")["statusCode"], 201)
        self.assertEqual((self.stored()["duration_seconds"], len(self.told)), (3422, 1))
        # 58 minutes either way: only the seconds differ, and that is still a different end.
        again = self.edit(duration_seconds=3470, duration_minutes=58)
        self.assertEqual(self.body(again)["error"], "confirm_duration_change")
        # And saving the same length again asks nothing.
        self.assertEqual(self.edit(title="Renamed")["statusCode"], 201)
        self.assertEqual(len(self.told), 1)

    def test_the_update_is_the_same_calendar_entry_with_a_higher_sequence_and_the_new_end(self):
        self.register(1)
        session = ws.session_for(self.stored(), OCC, None)
        first = invite_for_occurrence(self.stored(), session, now=NOW)
        self.edit(duration_minutes=90, confirm="duration")
        update = invite_for_occurrence(self.stored(), session, now=NOW, sequence=self.stored()["revision"])
        uid = [line for line in first.split("\r\n") if line.startswith("UID:")]
        self.assertEqual(uid, [line for line in update.split("\r\n") if line.startswith("UID:")])
        self.assertNotIn("SEQUENCE", first)
        self.assertIn(f"SEQUENCE:{self.stored()['revision']}", update)
        self.assertIn("DTEND:20270104T163000Z", update)
        self.assertIn("METHOD:PUBLISH", update)

    def test_nothing_is_asked_when_nobody_is_booked(self):
        self.assertEqual(self.edit(duration_minutes=90)["statusCode"], 201)

    def test_it_is_refused_outright_while_a_booked_session_is_frozen(self):
        self.register(1)
        self.store.transact([ws.Write(ws.SITTINGS, "t1", ws.sitting_key("test", "ev_1", OCC),
                                      set={"terms": {"offer_id": ""}, "frozen_at": START - 600})])
        refused = self.edit(duration_minutes=90, confirm="duration", now=START - 300)
        self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (409, "session_frozen"))

    def test_an_update_whose_sender_died_is_finished_by_the_sweep_with_nobody_told_twice(self):
        for n in range(3):
            self.register(n)
        self.die_after = 2
        with self.assertRaises(Killed):
            self.edit(duration_minutes=90, confirm="duration")
        self.assertEqual(self.stored()["duration_minutes"], 90, "the save itself stands")
        self.assertTrue(self.stored()["pending_notices"])
        self.sweep(NOW + ws.REMINDER_LEASE_SECONDS)
        emails = [e for e, slot, _, _ in self.told if str(slot).startswith("update")]
        self.assertEqual(sorted(set(emails)), ["test0@x.co", "test1@x.co", "test2@x.co"])
        self.assertLessEqual(len(emails), 4, "at most the one duplicate a crash can cause")
        self.assertEqual(emails.count("test0@x.co"), 1)
        self.assertFalse(self.stored().get("pending_notices"))


class CancellingASession(Changes):
    def setUp(self):
        super().setUp()
        for n in range(3):
            self.register(n)
        self.register(7, "live")
        # One registrant has a checkout still open, one has paid, both recorded on the registration.
        self.store.transact([ws.checkout_note("t1", "lead_test_0", session_id="cs_test_open", source=ws.SOURCE_POST_REGISTRATION,
                                              basis=ws.BASIS_REGULAR, now=NOW),
                             ws.checkout_note("t1", "lead_test_1", session_id="cs_test_paid", source=ws.SOURCE_POST_REGISTRATION,
                                              basis=ws.BASIS_REGULAR, now=NOW)])
        self.open_checkouts = {"cs_test_open"}
        self.order = {"tenant_id": "t1", "order_id": "ord_1", "status": "paid", "checkout_session_id": "cs_test_paid"}
        self.orders = FakeDocumentRepository("order_id")
        self.orders.put(dict(self.order))

    def test_it_tells_everybody_in_their_own_mode_expires_the_open_checkout_and_leaves_the_paid_order(self):
        response = self.cancel()
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(sorted(self.told), sorted([(f"test{n}@x.co", "cancel", OCC, "test") for n in range(3)]
                                                   + [("live7@x.co", "cancel", OCC, "live")]))
        self.assertEqual(self.body(response)["checkouts"], {"expired": 1, "left": 1, "paid": 0, "failed": 0})
        self.assertEqual(sorted(self.expired), [("test", "cs_test_open"), ("test", "cs_test_paid")])
        self.assertEqual(self.orders.get("t1", "ord_1"), self.order, "a completed order is never altered")
        self.assertEqual(self.republished[-1], "ev_1")
        self.assertEqual([self.store.get("t1", ws.sitting_key(m, "ev_1", OCC))["status"] for m in ("test", "live")],
                         ["cancelled", "cancelled"])
        # The checkouts stay owed for one later look: one opened in the instant before the
        # cancellation is recorded on its registration a moment after it.
        self.assertEqual(self.stored().get("pending_notices"), [f"expire:{OCC}"])
        self.sweep(NOW + 900)
        self.assertFalse(self.stored().get("pending_notices"))
        self.assertEqual(sorted(self.expired), [("test", "cs_test_open"), ("test", "cs_test_paid")],
                         "and that look asks Stripe about nothing it has already dealt with")

    def test_the_calendar_file_removes_the_entry(self):
        session = ws.session_for(self.stored(), OCC, None)
        self.cancel()
        gone = invite_for_occurrence(self.stored(), {**session, "status": "cancelled"}, now=NOW, cancelled=True,
                                     sequence=self.stored()["revision"])
        self.assertIn("METHOD:CANCEL", gone)
        self.assertIn("STATUS:CANCELLED", gone)
        self.assertIn(f"UID:{OCC}@juniorbay", gone)
        self.assertIn(f"SEQUENCE:{self.stored()['revision']}", gone)

    def test_registration_and_checkout_refuse_it_from_then_on(self):
        self.cancel()
        self.assertEqual(self.decision()[:2], (False, "cancelled"))
        self.assertEqual(self.register(50), ws.SESSION_CANCELLED)
        lead = self.leads.get("t1", "lead_test_2")
        record = self.store.get("t1", ws.sitting_key("test", "ev_1", OCC))
        session = ws.session_for(self.stored(), OCC, record)
        with self.assertRaises(ws.Refused) as refused:
            ws.authorize_room_purchase(lead, self.stored(), session, record, offer_id="off_1", now=START + 600)
        self.assertEqual(refused.exception.code, "session_cancelled")

    def test_a_registration_racing_the_cancellation_does_not_get_in(self):
        seen = self.stored()
        self.cancel()
        outcome, _ = ws.register(
            self.store, tenant_id="t1", mode="live", event=seen,
            occurrence={"occurrence_id": OCC, "starts_at": START, "timezone": "America/New_York"},
            lead={"tenant_id": "t1", "lead_id": "lead_race", "event_id": "ev_1", "occurrence_id": OCC,
                  "fields": {"email": "race@x.co"}, "email_normalized": "race@x.co", "stripe_mode": "live",
                  "status": "new", "created_at": NOW}, now=NOW)
        self.assertIn(outcome, (ws.EVENT_CHANGED, ws.SESSION_CANCELLED))
        self.assertIsNone(self.leads.get("t1", "lead_race"))

    def test_cancelling_twice_tells_nobody_twice(self):
        self.cancel()
        again = self.cancel()
        self.assertEqual(again["statusCode"], 200)
        self.assertEqual(len(self.told), 4)

    def test_a_cancellation_that_died_half_way_is_finished_by_pressing_cancel_again_or_by_the_sweep(self):
        self.die_after = 2
        with self.assertRaises(Killed):
            self.cancel()
        self.assertEqual(self.decision()[:2], (False, "cancelled"), "the session IS cancelled from step one")
        self.assertEqual(self.stored()["pending_notices"], [f"cancel:{OCC}", f"expire:{OCC}"])
        self.sweep(NOW + ws.REMINDER_LEASE_SECONDS)
        emails = [e for e, slot, _, _ in self.told if slot == "cancel"]
        self.assertEqual(sorted(set(emails)), ["live7@x.co", "test0@x.co", "test1@x.co", "test2@x.co"])
        self.assertEqual(emails.count("test0@x.co"), 1)
        self.assertFalse(self.stored().get("pending_notices"))
        self.sweep(NOW + 2 * ws.REMINDER_LEASE_SECONDS)
        self.assertEqual(len([1 for _, slot, _, _ in self.told if slot == "cancel"]), len(emails))

    # -- closing the open checkouts survives Stripe being unreachable (§23.11) ----------------------
    def record(self, mode="test"):
        return self.store.get("t1", ws.sitting_key(mode, "ev_1", OCC))

    def test_a_checkout_stripe_could_not_be_asked_about_is_kept_and_closed_by_the_sweep(self):
        self.stripe_down = {"cs_test_open"}
        response = self.cancel()
        self.assertEqual(response["statusCode"], 200, "the session is cancelled whatever Stripe does")
        self.assertEqual(self.body(response)["checkouts"], {"expired": 0, "left": 1, "paid": 0, "failed": 1})
        self.assertEqual(self.decision()[:2], (False, "cancelled"))
        self.assertEqual(self.register(50), ws.SESSION_CANCELLED)
        kept = self.record()
        self.assertEqual((kept["cx_outstanding"], kept["cx_attempts"], kept["cx_state"]), (1, 1, "open"))
        self.assertEqual(kept["cx_done"], ["cs_test_paid"])
        self.assertIn(f"expire:{OCC}", self.stored()["pending_notices"])

        self.sweep(NOW + 900)                                  # Stripe is still down
        kept = self.record()
        self.assertEqual((kept["cx_outstanding"], kept["cx_attempts"], kept["cx_state"]), (1, 2, "open"))
        self.assertIn(f"expire:{OCC}", self.stored()["pending_notices"])

        self.stripe_down = set()
        self.expired.clear()
        self.sweep(NOW + 1800)
        self.assertEqual(self.expired, [("test", "cs_test_open")], "only the one still outstanding is asked about")
        kept = self.record()
        self.assertEqual((kept["cx_outstanding"], kept["cx_state"]), (0, "closed"))
        self.assertEqual(sorted(kept["cx_done"]), ["cs_test_open", "cs_test_paid"])
        self.assertFalse(self.stored().get("pending_notices"))
        self.sweep(NOW + 2700)
        self.assertEqual(self.expired, [("test", "cs_test_open")], "and never again")
        self.assertEqual(self.orders.get("t1", "ord_1"), self.order, "a completed order is never altered")
        self.assertEqual(len([1 for _, slot, _, _ in self.told if slot == "cancel"]), 4, "nobody is told twice")

    def exhaust(self, start=1):
        from stripe_link.domain.session_notices import EXPIRY_MAX_ATTEMPTS
        for n in range(start, start + EXPIRY_MAX_ATTEMPTS + 2):
            self.sweep(NOW + 900 * n)
        return start + EXPIRY_MAX_ATTEMPTS + 2

    def test_failing_again_and_again_is_given_up_on_and_said_and_the_operator_is_told_once(self):
        from stripe_link.domain.session_notices import EXPIRY_MAX_ATTEMPTS
        self.stripe_down = {"cs_test_open"}
        self.cancel()
        after = self.exhaust()
        kept = self.record()
        self.assertEqual((kept["cx_outstanding"], kept["cx_attempts"], kept["cx_state"]),
                         (1, EXPIRY_MAX_ATTEMPTS, "failed"), "the sweep stops; it does not try for ever")
        self.assertEqual(self.alerts, [{"tenant_id": "t1", "mode": "test", "event_id": "ev_1", "occurrence_id": OCC,
                                        "outstanding": 1, "attempts": EXPIRY_MAX_ATTEMPTS}],
                         "one notification, of identifiers and counts and nothing else")
        self.assertEqual(kept["cx_alert"], "sent")
        self.assertFalse(self.stored().get("pending_notices"))
        shown = self.sessions()[OCC]["checkouts"]
        self.assertEqual((shown["outstanding"], shown["attempts"], shown["gave_up"], shown["operator_told"]),
                         (1, EXPIRY_MAX_ATTEMPTS, True, True))
        for n in range(after, after + 4):
            self.sweep(NOW + 900 * n)
        self.assertEqual(len(self.alerts), 1, "later sweeps do not tell them again")
        self.assertEqual(self.record()["cx_attempts"], EXPIRY_MAX_ATTEMPTS, "nor ask Stripe again")

    def test_a_notification_that_could_not_be_published_stays_owed_and_is_published_later(self):
        self.stripe_down, self.sns_down = {"cs_test_open"}, True
        self.cancel()
        after = self.exhaust()
        kept = self.record()
        self.assertEqual((kept["cx_state"], kept["cx_alert"]), ("failed", "pending"))
        self.assertEqual(self.alerts, [])
        self.assertIn(f"expire:{OCC}", self.stored()["pending_notices"], "still owed: the operator has not been told")
        self.assertFalse(self.sessions()[OCC]["checkouts"]["operator_told"])
        self.expired.clear()
        self.sns_down = False
        self.sweep(NOW + 900 * after)
        self.assertEqual(len(self.alerts), 1)
        self.assertEqual(self.expired, [], "telling the operator asks nothing more of Stripe")
        self.assertEqual(self.record()["cx_alert"], "sent")
        self.assertFalse(self.stored().get("pending_notices"))
        self.sweep(NOW + 900 * (after + 1))
        self.assertEqual(len(self.alerts), 1)

    def test_the_request_cannot_publish_so_a_cycle_exhausted_by_it_is_announced_by_the_sweep(self):
        from stripe_link.domain.session_notices import EXPIRY_MAX_ATTEMPTS
        self.stripe_down = {"cs_test_open"}
        for _ in range(EXPIRY_MAX_ATTEMPTS):                # the operator presses Cancel again and again
            self.cancel()
        self.assertEqual((self.record()["cx_state"], self.record()["cx_alert"]), ("failed", "pending"))
        self.assertEqual(self.alerts, [])
        self.sweep(NOW + 900)
        self.assertEqual(len(self.alerts), 1)

    def test_the_operators_retry_begins_a_new_cycle_which_may_be_announced_again(self):
        from stripe_link.domain.session_notices import EXPIRY_MAX_ATTEMPTS
        self.stripe_down = {"cs_test_open"}
        self.cancel()
        after = self.exhaust()
        self.assertEqual(len(self.alerts), 1)
        again = self.cancel(now=NOW + 900 * after)          # the retry fails too: Stripe is still down
        self.assertEqual(self.body(again)["checkouts"]["failed"], 1)
        kept = self.record()
        self.assertEqual((kept["cx_state"], kept["cx_attempts"], kept["cx_alert"]), ("open", 1, ""))
        self.assertIn(f"expire:{OCC}", self.stored()["pending_notices"], "the sweep is owed the new cycle")
        self.exhaust(after + 1)
        self.assertEqual(len(self.alerts), 2, "one per exhausted cycle")
        self.assertEqual(self.record()["cx_attempts"], EXPIRY_MAX_ATTEMPTS)

    def test_the_operators_retry_that_works_closes_it_and_announces_nothing(self):
        self.stripe_down = {"cs_test_open"}
        self.cancel()
        after = self.exhaust()
        self.stripe_down = set()
        again = self.cancel(now=NOW + 900 * after)
        self.assertEqual(self.body(again)["checkouts"], {"expired": 1, "left": 0, "paid": 0, "failed": 0})
        shown = self.sessions()[OCC]["checkouts"]
        self.assertEqual((shown["outstanding"], shown["gave_up"]), (0, False))
        self.sweep(NOW + 900 * (after + 1))
        self.assertEqual(len(self.alerts), 1)
        self.assertEqual(len([1 for _, slot, _, _ in self.told if slot == "cancel"]), 4, "nobody is told twice")

    def test_a_payment_that_completed_during_the_cancellation_is_kept_for_the_tenant_and_not_refunded(self):
        self.paid_meanwhile = {"cs_test_open": {"amount_total": 2700, "currency": "usd", "paid_at": NOW + 2,
                                                "payment_intent": "pi_raced"}}
        response = self.cancel()
        self.assertEqual(self.body(response)["checkouts"], {"expired": 0, "left": 1, "paid": 1, "failed": 0})
        shown = self.sessions()[OCC]["checkouts"]["paid"]
        self.assertEqual(shown, [{"lead_id": "lead_test_0", "amount_total": 2700, "currency": "usd",
                                  "paid_at": NOW + 2, "payment_intent": "pi_raced"}])
        self.sweep(NOW + 900)
        self.assertEqual(len(self.sessions()[OCC]["checkouts"]["paid"]), 1, "found once, listed once")
        self.assertEqual(self.sessions("live")[OCC]["checkouts"]["paid"], [], "in the mode it was paid in only")

    def test_a_payment_whose_time_stripe_does_not_give_is_for_review_and_claims_no_time(self):
        self.paid_meanwhile = {"cs_test_open": {"amount_total": 900, "currency": "usd", "paid_at": 0, "payment_intent": ""}}
        self.cancel()
        shown = self.sessions()[OCC]["checkouts"]["paid"]
        self.assertEqual([(row["amount_total"], row["paid_at"]) for row in shown], [(900, 0)])
        import pathlib
        # The session list's words, shared by the Events editor and the webinar's management screen.
        editor = (pathlib.Path(__file__).resolve().parents[1] / "dashboard/src/composables/eventSessions.js").read_text()
        self.assertIn('paid.paid_at ? "was paid while this session was being cancelled"', editor)
        self.assertIn('"was paid on a checkout for this cancelled session and needs your review"', editor)
        self.assertEqual(self.orders.get("t1", "ord_1"), self.order)

    def test_a_checkout_recorded_just_after_the_cancellation_is_found_by_the_later_look(self):
        self.cancel()
        self.store.transact([ws.checkout_note("t1", "lead_test_2", session_id="cs_test_late",
                                              source=ws.SOURCE_POST_REGISTRATION, basis=ws.BASIS_REGULAR, now=NOW + 1)])
        self.open_checkouts.add("cs_test_late")
        self.sweep(NOW + 900)
        self.assertIn(("test", "cs_test_late"), self.expired)
        self.assertFalse(self.stored().get("pending_notices"))

    def test_registrants_that_could_not_be_read_do_not_count_as_nothing_to_close(self):
        from stripe_link.repositories.documents import RepositoryError
        self.stripe_down = {"cs_test_open"}
        self.cancel()
        self.stripe_down = set()
        names = [name for name in dir(self.leads) if name.startswith(("query", "list", "scan"))]
        originals = {name: getattr(self.leads, name) for name in names}
        def down(*a, **k):
            raise RepositoryError("leads unavailable")
        for name in names:
            setattr(self.leads, name, down)
        try:
            self.sweep(NOW + 900)
        finally:
            for name, fn in originals.items():
                setattr(self.leads, name, fn)
        self.assertIn(f"expire:{OCC}", self.stored()["pending_notices"], "a failed read is not a finished job")
        self.sweep(NOW + 1800)
        self.assertFalse(self.stored().get("pending_notices"))
        self.assertIn(("test", "cs_test_open"), self.expired)

    def test_a_cancelled_session_is_not_reminded(self):
        self.cancel()
        self.told.clear()
        self.sweep(START - 1800)
        self.assertEqual(self.told, [])

    def test_a_session_that_has_started_cannot_be_cancelled(self):
        refused = self.cancel(now=START + 60)
        self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (409, "session_started"))
        self.assertEqual(self.told, [])

    def test_an_invented_session_cannot_be_cancelled(self):
        refused = self.cancel("occ_s1799999999")
        self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (404, "unknown_session"))

    def test_a_session_nobody_booked_is_cancelled_without_a_record_and_leaves_the_schedule(self):
        other = session_id(at("2027-01-04T12:00"))
        self.assertEqual(self.cancel(other)["statusCode"], 200)
        self.assertIsNone(self.store.get("t1", ws.sitting_key("test", "ev_1", other)))
        self.assertEqual(self.sessions()[other]["status"], "cancelled") if other in self.sessions() else None
        self.assertEqual(self.decision(occurrence_id=other)[:2], (False, "cancelled"))

    def test_the_event_cannot_be_deleted_while_people_are_booked(self):
        delete = {"httpMethod": "DELETE", "resource": "/events/{event_id}",
                  "queryStringParameters": {"tenant_id": "t1"}, "pathParameters": {"event_id": "ev_1"}}
        refused = self.call(delete)
        self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (409, "event_has_booked_sessions"))
        self.assertIsNotNone(self.stored())
        self.cancel()
        self.assertEqual(self.call(delete)["statusCode"], 200)
        self.assertIsNone(self.stored())


class HandAddedSessions(Changes):
    EVENT = staticmethod(lambda: _manual(_row("o1"), _row("o2", START + 86_400)))

    def test_one_with_registrants_cannot_be_removed_or_moved_only_cancelled(self):
        self.register(1, occurrence_id="o1")
        removed = self.edit(occurrences=[_row("o2", START + 86_400)])
        self.assertEqual((removed["statusCode"], self.body(removed)["error"]), (409, "session_has_registrants"))
        moved = self.edit(occurrences=[_row("o1", START + 3600), _row("o2", START + 86_400)])
        self.assertEqual((moved["statusCode"], self.body(moved)["error"]), (409, "session_is_booked"))
        self.assertEqual(self.cancel("o1")["statusCode"], 200)
        self.assertEqual(self.told, [("test1@x.co", "cancel", "o1", "test")])
        self.assertEqual(self.stored()["occurrences"][0]["status"], "cancelled")
        self.assertEqual(self.edit(occurrences=[_row("o2", START + 86_400)])["statusCode"], 201,
                         "cancelled and announced: now it may go")

    def test_one_nobody_registered_for_is_the_tenants_to_remove(self):
        self.assertEqual(self.edit(occurrences=[_row("o2", START + 86_400)])["statusCode"], 201)

    def test_the_event_cannot_become_recurring_while_a_hand_added_session_has_registrants(self):
        self.register(1, occurrence_id="o1")
        refused = self.edit(occurrences=[], schedule=dict(RULE))
        self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (409, "session_has_registrants"))
        self.assertEqual(len(self.stored()["occurrences"]), 2)

    def test_cancelling_by_saving_the_status_does_what_the_action_does(self):
        self.register(1, occurrence_id="o1")
        self.store.transact([ws.checkout_note("t1", "lead_test_1", session_id="cs_test_open",
                                              source=ws.SOURCE_POST_REGISTRATION, basis=ws.BASIS_REGULAR, now=NOW)])
        self.open_checkouts = {"cs_test_open"}
        self.assertEqual(self.edit(occurrences=[_row("o1", status="cancelled"), _row("o2", START + 86_400)])["statusCode"], 201)
        self.assertEqual(self.told, [("test1@x.co", "cancel", "o1", "test")])
        self.assertEqual(self.expired, [("test", "cs_test_open")])
        self.assertEqual(self.store.get("t1", ws.sitting_key("test", "ev_1", "o1"))["status"], "cancelled")
        self.assertEqual(self.register(2, occurrence_id="o1"), ws.SESSION_CANCELLED)

    def test_a_cancelled_session_cannot_be_reopened(self):
        self.cancel("o1")
        refused = self.edit(occurrences=[_row("o1"), _row("o2", START + 86_400)])
        self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (409, "session_cancelled"))


class TheSessionsListIsPerMode(Changes):
    def test_each_mode_sees_its_own_registrants_and_never_the_sum(self):
        for n in range(3):
            self.register(n, "test")
        self.register(9, "live")
        self.assertEqual((self.sessions("test")[OCC]["registered"], self.sessions("live")[OCC]["registered"]), (3, 1))
        other = session_id(at("2027-01-04T12:00"))
        self.assertEqual((self.sessions("test")[other]["registered"], self.sessions("test")[other]["booked"]), (0, False))

    def test_it_shows_a_reminder_that_failed(self):
        self.register(1)
        self.store.transact([ws.Write(ws.SITTINGS, "t1", ws.sitting_key("test", "ev_1", OCC),
                                      set={"rem_60_state": "failed", "rem_60_attempts": 3, "rem_60_missed": 1})])
        row = self.sessions()[OCC]["reminders"][-1]
        self.assertEqual((row["lead_minutes"], row["state"], row["missed"]), (60, "failed", 1))


class TheSchedulePreview(unittest.TestCase):
    def ask(self, schedule, minutes=60):
        return handler({"httpMethod": "POST", "resource": "/events/schedule-preview",
                        "body": json.dumps({"schedule": schedule, "duration_minutes": minutes})}, None,
                       events_repo=FakeDocumentRepository("event_id"))

    def test_it_lists_the_next_sessions_of_a_rule(self):
        body = json.loads(self.ask(RULE)["body"])
        self.assertEqual(len(body["sessions"]), 5)
        self.assertTrue(all(row["occurrence_id"] == session_id(row["starts_at"]) for row in body["sessions"]))

    def test_it_says_why_a_rule_cannot_be_saved(self):
        refused = self.ask({**RULE, "hours": 1}, minutes=90)
        self.assertEqual((refused["statusCode"], json.loads(refused["body"])["error"]), (400, "invalid_schedule"))


if __name__ == "__main__":
    unittest.main()
