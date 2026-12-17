"""Existing registrations and session records brought into agreement (plans/WEBINAR_SALES.md §5.2):
counted from the registrations themselves, per mode, in steps that survive being killed, and with
everything that cannot be placed reported instead of guessed."""
import json
import unittest

from stripe_link.domain import registration_reconciliation as rec
from stripe_link.domain import webinar_sales as ws
from tests.fakes import FakeDocumentRepository
from tests.registration_fixtures import store_over
from tests.test_atomic_registration import NOW, TEN, Endpoint, recurring
from stripe_link.domain.event_schedule import session_id

SOON = NOW + 86_400


def manual(event_id="ev_m", count=0, **extra):
    return {"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1", "event_id": event_id,
            "title": "Live training", "duration_minutes": 60,
            "occurrences": [{"occurrence_id": "o1", "starts_at": SOON, "timezone": "UTC", "status": "scheduled",
                             "registered_count": count}], **extra}


def old(n, *, mode="test", event_id="ev_m", occurrence_id="o1", email=None, **extra):
    """A registration as stored BEFORE registration was a transaction: no marker, no seat on a record."""
    lead = {"tenant_id": "t1", "lead_id": f"lead_{n}", "event_id": event_id, "occurrence_id": occurrence_id,
            "fields": {"email": email or f"p{n}@example.com"}, "email_normalized": email or f"p{n}@example.com",
            "created_at": NOW - 1000 + (n if isinstance(n, int) else 0), "status": "new", **extra}
    if mode:
        lead["stripe_mode"] = mode
    return lead


class World(unittest.TestCase):
    def setUp(self):
        self.leads = FakeDocumentRepository("lead_id")
        self.events = FakeDocumentRepository("event_id")
        self.store = store_over(self.leads, self.events)

    def given(self, *leads):
        for lead in leads:
            self.leads.put(lead)

    def survey(self):
        return rec.survey("t1", self.events.list_for_tenant("t1"), self.leads.list_for_tenant("t1"), self.store)

    def session(self, mode="test", event_id="ev_m", occurrence_id="o1"):
        return next(s for s in self.survey()["sessions"]
                    if (s.mode, s.event_id, s.occurrence_id) == (mode, event_id, occurrence_id))

    def reader(self, session):
        return lambda: [lead for lead in self.leads.list_for_tenant("t1")
                        if (lead.get("stripe_mode"), lead.get("event_id"), lead.get("occurrence_id"))
                        == (session.mode, session.event_id, session.occurrence_id)]

    def reconcile(self, session, run="run_1"):
        return rec.reconcile(self.store, session, self.reader(session), run=run, now=NOW)

    def record(self, mode="test", event_id="ev_m", occurrence_id="o1"):
        return self.store.get("t1", ws.sitting_key(mode, event_id, occurrence_id)) or {}

    def markers(self, mode=None):
        return [m for m in self.store.markers.values() if mode in (None, m["stripe_mode"])]


class SurveyTests(World):
    def test_a_session_with_old_registrations_needs_its_record_and_markers(self):
        self.events.put(manual(count=3))
        self.given(old(1), old(2), old(3))
        session = self.session()
        self.assertEqual((session.action, session.people, session.recorded, session.stored, session.markers_missing),
                         (rec.SEED, 3, False, None, 3))

    def test_a_stored_count_that_is_wrong_is_reported_with_the_true_one(self):
        self.events.put(manual())
        self.given(old(1), old(2))
        self.store.transact([ws.materialize_write("t1", "test", "ev_m", manual()["occurrences"][0], seats=7)])
        session = self.session()
        self.assertEqual((session.action, session.stored, session.people), (rec.SEED, 7, 2))
        self.assertIn("stored count 7 is wrong: 2 registered", session.notes)

    def test_each_mode_is_its_own_session(self):
        self.events.put(manual())
        self.given(old(1), old(2), old(3, mode="live"))
        self.assertEqual((self.session("test").people, self.session("live").people), (2, 1))

    def test_the_same_person_twice_is_one_seat_and_a_seat_given_back_is_none(self):
        self.events.put(manual())
        self.given(old(1, email="jane@example.com"), old(2, email="jane@example.com"),
                   old(3, status="archived"))
        session = self.session()
        self.assertEqual((session.registrations, session.people), (2, 1))
        self.assertIn("2 registrations are 1 people", session.notes)

    def test_a_registration_with_no_recorded_mode_is_reported_and_placed_nowhere(self):
        self.events.put(manual(count=1))
        self.given(old(1, mode=""))
        found = self.survey()
        self.assertEqual(found["sessions"], [])
        self.assertEqual([(u["lead_id"], u["reason"]) for u in found["unplaced"]], [("lead_1", rec.NO_MODE)])
        self.assertEqual(found["event_counts"], [], "the event's own count is explained by it")

    def test_a_registration_for_an_event_or_session_that_is_gone_is_reported(self):
        self.events.put(manual())
        self.given(old(1, event_id="ev_gone"), old(2, occurrence_id="o_deleted"))
        self.assertEqual(sorted((u["lead_id"], u["reason"]) for u in self.survey()["unplaced"]),
                         [("lead_1", rec.NO_EVENT), ("lead_2", rec.NO_SESSION)])
        self.assertEqual(self.survey()["sessions"], [])

    def test_a_count_on_the_event_that_differs_from_its_registrations_is_reported_not_written(self):
        self.events.put(manual(count=9))
        self.given(old(1), old(2, mode="live"))
        before = json.dumps(self.events.get("t1", "ev_m"), sort_keys=True)
        self.assertEqual(self.survey()["event_counts"], [
            {"event_id": "ev_m", "occurrence_id": "o1", "count_on_event": 9, "test": 1, "live": 1,
             "no_recorded_mode": 0}])
        self.assertEqual(json.dumps(self.events.get("t1", "ev_m"), sort_keys=True), before)

    def test_an_empty_record_is_left_as_it_is(self):
        self.events.put(manual())
        self.store.transact([ws.materialize_write("t1", "live", "ev_m", manual()["occurrences"][0])])
        session = self.session("live")
        self.assertEqual((session.action, session.recorded, session.stored), (rec.LEFT, True, None))

    def test_a_recurring_session_is_found_from_its_id_and_a_kept_one_from_its_record(self):
        self.events.put(recurring())
        self.given(old(1, event_id="ev_1", occurrence_id=session_id(TEN)))
        self.assertEqual(self.session(event_id="ev_1", occurrence_id=session_id(TEN)).occurrence["starts_at"], TEN)
        # 09:00 is not a session of this rule; with no record nothing says it ever was.
        self.given(old(2, event_id="ev_1", occurrence_id=session_id(TEN - 3600)))
        self.assertEqual([u["reason"] for u in self.survey()["unplaced"]], [rec.NO_SESSION])

    def test_surveying_writes_nothing(self):
        self.events.put(manual(count=3))
        self.given(old(1), old(2))
        self.survey()
        self.assertEqual((self.store.items, self.store.markers, self.store.transactions), ({}, {}, 0))


class ReconcileTests(World):
    def test_the_true_count_and_one_marker_per_person_are_written(self):
        self.events.put(manual(count=5))
        self.given(old(1), old(2, email="jane@example.com"), old(3, email="jane@example.com"), old(4, mode="live"))
        done = self.reconcile(self.session())
        self.assertEqual((done["outcome"], done["seats"], done["markers_written"]), ("done", 2, 2))
        record = self.record()
        self.assertEqual((record[ws.SEATS], record[ws.RECONCILING], record["starts_at"], record["stripe_mode"]),
                         (2, False, SOON, "test"))
        self.assertEqual(sorted(m["lead_id"] for m in self.markers("test")), ["lead_1", "lead_2"])
        self.assertEqual((self.markers("live"), self.record("live")), ([], {}), "the other mode is untouched")
        self.assertEqual(self.session().action, rec.AGREES)

    def test_no_registration_is_changed(self):
        self.events.put(manual())
        self.given(old(1), old(2, mode="live", attend_token_salt="s"))
        before = json.dumps(self.leads.list_for_tenant("t1"), sort_keys=True)
        for mode in ("test", "live"):
            self.reconcile(self.session(mode))
        self.assertEqual(json.dumps(self.leads.list_for_tenant("t1"), sort_keys=True), before)

    def test_a_wrong_count_is_replaced_not_added_to(self):
        self.events.put(manual())
        self.given(old(1), old(2))
        self.store.transact([ws.materialize_write("t1", "test", "ev_m", manual()["occurrences"][0], seats=7)])
        self.reconcile(self.session())
        self.assertEqual(self.record()[ws.SEATS], 2)

    def test_more_people_than_one_transaction_holds(self):
        self.events.put(manual())
        self.given(*[old(n) for n in range(130)])
        sizes = []
        transact = self.store.transact
        self.store.transact = lambda writes: (sizes.append(len(writes)), transact(writes))[1]
        done = self.reconcile(self.session())
        self.assertEqual((done["seats"], len(self.markers()), self.record()[ws.SEATS]), (130, 130, 130))
        self.assertLessEqual(max(sizes), rec.CHUNK)

    def test_running_it_again_changes_nothing(self):
        self.events.put(manual())
        self.given(old(1), old(2))
        self.reconcile(self.session())
        again = rec.reconcile(self.store, self.session(), self.reader(self.session()), run="run_2", now=NOW)
        self.assertEqual((again["seats"], again["markers_written"], len(self.markers())), (2, 0, 2))

    def test_a_run_killed_part_way_through_its_markers_is_finished_by_the_next(self):
        class Killed(BaseException):
            pass

        self.events.put(manual())
        self.given(*[old(n) for n in range(60)])
        session, transact, calls = self.session(), self.store.transact, []

        def dies_on_the_third(writes):
            calls.append(1)
            if len(calls) == 3:
                raise Killed()
            return transact(writes)

        self.store.transact = dies_on_the_third
        with self.assertRaises(Killed):
            self.reconcile(session)
        self.store.transact = transact
        # Half done: some markers, the mark still on, and NO count written from a partial read.
        self.assertEqual((len(self.markers()), self.record()[ws.RECONCILING], ws.SEATS in self.record()),
                         (rec.CHUNK, True, False))
        again = self.session()
        self.assertEqual((again.action, again.interrupted), (rec.SEED, True))
        done = rec.reconcile(self.store, again, self.reader(again), run="run_2", now=NOW)
        self.assertEqual((done["seats"], done["markers_written"], len(self.markers()), self.record()[ws.SEATS]),
                         (60, 60 - rec.CHUNK, 60, 60))
        self.assertFalse(self.record()[ws.RECONCILING])

    def test_a_run_another_run_took_over_writes_no_count(self):
        self.events.put(manual())
        self.given(old(1))
        session = self.session()
        reads = self.reader(session)

        def taken_over():
            self.store.transact([ws.Write(ws.SITTINGS, "t1", session.key, set={"reconciling_run": "run_2"})])
            return reads()

        done = rec.reconcile(self.store, session, taken_over, run="run_1", now=NOW)
        self.assertEqual(done["outcome"], "superseded")
        self.assertNotIn(ws.SEATS, self.record())

    def test_a_seat_given_back_while_the_session_was_closed_is_counted_out(self):
        self.events.put(manual())
        self.given(old(1), old(2))
        session, reads, asked = self.session(), None, []
        reads = self.reader(session)

        def reader():
            asked.append(1)
            if len(asked) == 2:        # after the count was written: lead_2 gave the seat back meanwhile
                self.leads.put({**self.leads.get("t1", "lead_2"), "status": "archived"})
            return reads()

        done = rec.reconcile(self.store, session, reader, run="run_1", now=NOW)
        self.assertEqual((done["outcome"], done["seats"], done["markers_withdrawn"], done["passes"]), ("done", 1, 1, 2))
        self.assertEqual((self.record()[ws.SEATS], [m["lead_id"] for m in self.markers()]), (1, ["lead_1"]))


class RegistrationDuringARunTests(Endpoint):
    """A session being reconciled takes no sign-ups, and one that has been takes them as any other."""

    def setUp(self):
        super().setUp()
        self.session = rec.Session("t1", "test", "ev_1", session_id(TEN),
                                   occurrence={"occurrence_id": session_id(TEN), "starts_at": TEN})

    def test_a_registration_is_asked_to_try_again_and_nothing_is_written(self):
        self.store.transact([rec._record_write(self.session, set={ws.RECONCILING: True, "reconciling_run": "r"})])
        response = self.register("new@example.com")
        self.assertEqual((response["statusCode"], json.loads(response["body"])["error"]),
                         (503, "registration_unavailable"))
        self.assertEqual((self.leads.list_for_tenant("t1"), self.store.markers), ([], {}))
        self.assertNotIn(ws.SEATS, self.store.get("t1", self.session.key))

    def test_afterwards_the_old_registrant_is_a_duplicate_and_a_new_one_takes_the_next_seat(self):
        self.leads.put({"tenant_id": "t1", "lead_id": "lead_old", "event_id": "ev_1",
                        "occurrence_id": session_id(TEN), "stripe_mode": "test", "status": "new",
                        "fields": {"email": "jane@example.com"}, "email_normalized": "jane@example.com",
                        "created_at": NOW - 50})
        rec.reconcile(self.store, self.session, lambda: self.leads.list_for_tenant("t1"), run="r", now=NOW)
        self.assertEqual(self.register("jane@example.com")["statusCode"], 200)
        self.assertEqual(len(self.leads.list_for_tenant("t1")), 1, "the same person again holds one seat")
        self.assertEqual(self.register("new@example.com")["statusCode"], 201)
        self.assertEqual(self.store.get("t1", self.session.key)[ws.SEATS], 2)


if __name__ == "__main__":
    unittest.main()
