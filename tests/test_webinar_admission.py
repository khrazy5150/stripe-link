"""Being registered is not the same as having been let in (plans/WEBINAR_SALES.md §26.39).

A registration is ADMITTED to its session by the server, once, the first time its room asks while the
session runs and before the late-join cut-off. An admitted viewer reloads and reconnects for as long as
the session runs. One that was never admitted is told ENTRY CLOSED after the cut-off -- not "ended" -- and
gets nothing of the session: no recording, no offer, no limited-time price, no replay before the end, and
no purchase from the room. Admission is not attendance and not playback.

Exercised through the real handlers against the in-memory store, at the domain rule, and by running the
emitted room script.
"""
import copy
import json
import unittest

import test_registrant_checkout as rc
import test_webinar_cancelled_link as cl
import test_webinar_room_state as rs
from fakes import FakeDocumentRepository
from handlers import leads as leads_handler
from sitting_fakes import InMemorySittingStore
from stripe_link.domain import webinar_sales as ws
from stripe_link.repositories.documents import RepositoryError
from stripe_link.runtime import html as page_html, webinar_room

START, TENANT, TOKEN, RECORDING = rs.START, rs.TENANT, rs.TOKEN, rs.RECORDING
CUTOFF = START + 180            # late joining for three minutes
END = START + 3600              # a sixty-minute session
REPLAY_CLOSES = END + 86_400    # replay for one day
OFFER_AT = START + 60


def setUpModule():
    rc._RETURN_HOSTS.start()        # the checkout tests' own return-address allowance


def tearDownModule():
    rc._RETURN_HOSTS.stop()


def _event(**overrides):
    return rs._event(late_join_minutes=3, room_offer={"offer_id": "off_room", "appears_at_seconds": 60},
                     **overrides)


class Admission(rs.World):
    def setUp(self):
        super().setUp()
        self.events.put(_event())
        self.leads.put(rs._lead(lead_id="lead_2"))

    def ask(self, lead_id="lead_1", tenant=TENANT, **payload):
        """One request from a registrant's page: the whole reply body."""
        body = {"tenant_id": tenant, "lead_id": lead_id, "attend_token": TOKEN, "action": "room", **payload}
        response = leads_handler.handler(
            {"httpMethod": "POST", "body": json.dumps(body)}, None, leads_repo=self.leads,
            offers_repo=self.offers, products_repo=self.products, events_repo=self.events,
            now_fn=lambda: self.now, sittings=self.store)
        self.assertEqual(response["statusCode"], 202)
        return json.loads(response["body"])

    def room(self, lead_id="lead_1", **payload):
        return self.ask(lead_id, **payload)["room"]

    def stored(self, lead_id="lead_1", tenant=TENANT):
        return self.leads.get(tenant, lead_id)

    def assertNothingOfTheSession(self, reply):
        text = json.dumps(reply)
        for secret in (RECORDING, "recording", "offer", "49700", "The Course", "flash", "replay\""):
            self.assertNotIn(secret, text.replace('"replay_until"', ""))

    def before_the_next_write(self, change):
        """Runs `change(stored documents)` just before the store's next transaction commits: what another
        request does between this one reading the registration and writing to it."""
        real, seen = self.store.transact, []

        def transact(writes):
            if any(w.table == ws.LEADS and ws.ADMITTED_AT in w.set for w in writes):
                seen.append(copy.deepcopy(writes))
                if len(seen) == 1:
                    change(self.leads.documents)
            return real(writes)

        self.store.transact = transact
        return seen


class WhoIsLetInTests(Admission):
    def test_asking_while_the_door_is_open_admits_and_records_it_on_the_registration(self):
        self.now = START + 30
        room = self.room()
        self.assertEqual(room["phase"], "live")
        self.assertEqual(room["recording"], {"src": RECORDING})
        stored = self.stored()
        self.assertEqual((stored["admitted_at"], stored["admitted_occurrence_id"]), (START + 30, "o1"))
        self.assertNotIn("admitted_at", self.stored("lead_2"), "one registration's admission is its own")

    def test_an_admitted_viewer_reloads_after_the_cut_off_and_is_back_in(self):
        self.now = START + 30
        self.room()
        for later in (CUTOFF, CUTOFF + 1, START + 2000, END - 1):
            self.now = later
            room = self.room()
            self.assertEqual(room["phase"], "live", later)
            self.assertEqual(room["recording"], {"src": RECORDING})
            self.assertEqual(room["now"], later, "seated from the server's clock")
            self.assertEqual(room["session"]["start"], START)
        self.assertEqual(self.stored()["admitted_at"], START + 30, "the first admission is the record")

    def test_a_registration_never_admitted_is_told_entry_closed_and_nothing_else(self):
        self.now = CUTOFF + 5
        reply = self.ask()
        self.assertEqual(reply["room"]["phase"], "entry_closed")
        self.assertEqual(set(reply["room"]), {"phase", "now", "session"})
        self.assertNothingOfTheSession(reply)
        self.assertNotIn("admitted_at", self.stored())

    def test_the_offer_and_its_reveal_time_are_not_told_to_someone_shut_out(self):
        self.now = START + 30
        self.room("lead_1")
        self.now = CUTOFF + 5
        inside, outside = self.room("lead_1"), self.room("lead_2")
        self.assertEqual(inside["offer"]["amount"], 49700, "the admitted viewer's offer is untouched")
        self.assertEqual(inside["offer"]["appears_at_seconds"], 60)
        self.assertNotIn("offer", outside)
        self.assertNotIn("offer_due_at", outside)

    def test_with_no_cut_off_the_door_is_open_for_the_whole_session(self):
        self.events.put(rs._event())
        self.now = END - 1
        self.assertEqual(self.room()["recording"], {"src": RECORDING})
        self.assertEqual(self.stored()["admitted_at"], END - 1)


class TheExactBoundariesTests(Admission):
    """The server's clock (`now_fn`), second by second. The cut-off is exclusive."""

    def test_one_second_before_the_start_nobody_is_admitted(self):
        self.now = START - 1
        room = self.room()
        self.assertEqual(room["phase"], "upcoming")
        self.assertNotIn("recording", room)
        self.assertNotIn("admitted_at", self.stored())

    def test_the_first_second_of_the_session_admits(self):
        self.now = START
        self.assertEqual(self.room()["phase"], "live")
        self.assertEqual(self.stored()["admitted_at"], START)

    def test_the_last_second_before_the_cut_off_admits_and_the_cut_off_itself_does_not(self):
        self.now = CUTOFF - 1
        self.assertEqual(self.room("lead_1")["recording"], {"src": RECORDING})
        self.now = CUTOFF
        self.assertEqual(self.room("lead_2")["phase"], "entry_closed")
        self.assertNotIn("admitted_at", self.stored("lead_2"))
        self.assertEqual(ws.admission(self.stored("lead_2"), _event(), _event()["occurrences"][0], now=CUTOFF - 1),
                         ws.ADMISSION_OPEN)
        self.assertEqual(ws.admission(self.stored("lead_2"), _event(), _event()["occurrences"][0], now=CUTOFF),
                         ws.ADMISSION_CLOSED)

    def test_entry_stays_closed_to_the_last_second_and_the_replay_opens_at_the_end_not_before(self):
        self.now = END - 1
        room = self.room()
        self.assertEqual(room["phase"], "entry_closed")
        self.assertNotIn("recording", room)
        self.now = END
        room = self.room()
        self.assertEqual(room["phase"], "replay", "at the scheduled end a registrant has the replay")
        self.assertEqual(room["recording"], {"src": RECORDING})
        self.assertEqual(room["offer"]["amount"], 49700, "at the regular price")
        self.assertNotIn("flash", room["offer"])
        self.assertNotIn("admitted_at", self.stored(), "watching a replay is not admission to the session")

    def test_no_replay_phase_is_ever_given_while_the_session_runs(self):
        self.now = START + 30
        self.room("lead_1")
        for at in (START, START + 30, CUTOFF, START + 1800, END - 1):
            self.now = at
            for lead_id in ("lead_1", "lead_2"):
                self.assertNotEqual(self.room(lead_id)["phase"], "replay", (at, lead_id))

    def test_the_replay_closes_when_it_always_did(self):
        self.now = REPLAY_CLOSES - 1
        self.assertEqual(self.room()["phase"], "replay")
        self.now = REPLAY_CLOSES
        room = self.room()
        self.assertEqual(room["phase"], "closed")
        self.assertNothingOfTheSession(room)


class AskingAgainTests(Admission):
    def test_repeated_requests_write_once_and_inflate_nothing(self):
        self.store.items[(TENANT, self.key)] = {**ws._identity(TENANT, "test", "ev_1", "o1"), ws.SEATS: 2}
        self.now = START + 30
        self.room()
        seats = self.store.get(TENANT, self.key)[ws.SEATS]
        first = self.stored()
        counters = {k: v for k, v in self.store.get(TENANT, self.key).items() if k.startswith("n_")}
        writes = self.before_the_next_write(lambda documents: None)
        for step in range(10):
            self.now = START + 31 + step * 40           # across the cut-off and beyond
            self.assertEqual(self.room()["phase"], "live")
        self.assertEqual(writes, [], "an admitted registration is not written to again")
        self.assertEqual(self.stored(), first, "nothing on the registration changed: no attendance, no new admission")
        self.assertNotIn("attendance", self.stored(), "asking what to show is not watching")
        after = self.store.get(TENANT, self.key)
        self.assertEqual(after[ws.SEATS], seats, "a seat is counted at registration and nowhere else")
        self.assertEqual({k: v for k, v in after.items() if k.startswith("n_")}, counters)

    def test_reloading_adds_no_attendance_beyond_the_time_in_the_room(self):
        self.now = START + 30
        self.room(action="", position=30, played=0)
        self.now = START + 60
        self.room(action="", position=60, played=30)
        watched = self.stored()["attendance"]["watched_seconds"]
        self.assertEqual(watched, 30)
        for _reload in range(5):                        # five reloads in the same second
            self.room()
        self.assertEqual(self.stored()["attendance"]["watched_seconds"], watched)
        self.assertEqual(self.store.get(TENANT, self.key).get("n_live_attended"), 1, "attended once")

    def test_someone_shut_out_adds_no_attendance_and_no_funnel_stage_whatever_they_send(self):
        self.now = START + 30
        self.room("lead_1")                              # the session is frozen and has one viewer
        self.now = CUTOFF + 10
        for _again in range(3):
            self.now += 30
            room = self.room("lead_2", action="", position=500, played=400, offer_seen=True)
            self.assertEqual(room["phase"], "entry_closed")
        stored = self.stored("lead_2")
        self.assertNotIn("attendance", stored)
        self.assertEqual([k for k in stored if k.startswith("funnel_")], [])
        sitting = self.store.get(TENANT, self.key)
        self.assertFalse([k for k, v in sitting.items() if k.startswith("n_live") and v], sitting)

    def test_an_admitted_viewer_is_still_counted_after_the_cut_off(self):
        self.now = START + 30
        self.room()
        self.now = CUTOFF + 60
        self.room(action="", position=240, played=30)
        self.assertTrue(self.stored().get("funnel_live_attended"))


class TwoRequestsAtOnceTests(Admission):
    def test_the_loser_of_the_race_is_admitted_from_what_the_winner_stored(self):
        def winner(documents):
            documents[(TENANT, "lead_1")].update({"admitted_at": START + 29, "admitted_occurrence_id": "o1"})

        self.now = START + 30
        writes = self.before_the_next_write(winner)
        room = self.room()
        self.assertEqual(len(writes), 1, "it tried, and the condition refused it")
        self.assertEqual(room["recording"], {"src": RECORDING}, "a refused write is not a refused viewer")
        self.assertEqual(self.stored()["admitted_at"], START + 29, "the winner's record stands")

    def test_what_is_found_after_a_refused_write_must_admit_to_this_same_session(self):
        """The write was refused and the stored record does NOT admit to this session (the seat was given
        back in between): nothing of the session is told."""
        def gone(documents):
            documents[(TENANT, "lead_1")].update({"status": "archived", "admitted_at": START - 500,
                                                  "admitted_occurrence_id": "o_other"})

        self.now = START + 30
        self.before_the_next_write(gone)
        reply = self.ask()
        self.assertNothingOfTheSession(reply)
        self.assertEqual(self.stored()["admitted_occurrence_id"], "o_other", "and nothing was written over it")

    def test_an_admission_recorded_for_another_session_admits_to_nothing_here(self):
        self.leads.put(rs._lead(admitted_at=START - 86_400, admitted_occurrence_id="o_yesterday"))
        self.now = CUTOFF + 5
        self.assertEqual(self.room()["phase"], "entry_closed")
        self.now = START + 30
        self.leads.put(rs._lead(admitted_at=START - 86_400, admitted_occurrence_id="o_yesterday"))
        self.assertEqual(self.room()["recording"], {"src": RECORDING})
        self.assertEqual(self.stored()["admitted_occurrence_id"], "o1", "admitted to this one, on its own merits")

    def test_the_write_touches_two_attributes_and_overwrites_nothing_written_meanwhile(self):
        def others(documents):
            documents[(TENANT, "lead_1")].update({
                "attendance": {"watched_seconds": 12, "furthest_position": 40, "first_seen_at": 1, "last_seen_at": 2},
                "purchases": [{"product_id": "prod_x", "order_id": "ord_1"}], "funnel_live_clicked": START + 20,
                "checkout_sessions": [{"id": "cs_1"}], "fields": {"email": "jane@example.com", "name": "Changed"}})

        self.now = START + 30
        writes = self.before_the_next_write(others)
        self.room()
        (write,) = writes[0]
        self.assertEqual(set(write.set), {"admitted_at", "admitted_occurrence_id"})
        self.assertIsNone(write.put)
        self.assertFalse(write.add or write.append or write.set_once or write.delete)
        stored = self.stored()
        self.assertEqual(stored["attendance"]["watched_seconds"], 12)
        self.assertEqual(stored["purchases"], [{"product_id": "prod_x", "order_id": "ord_1"}])
        self.assertEqual(stored["funnel_live_clicked"], START + 20)
        self.assertEqual(stored["checkout_sessions"], [{"id": "cs_1"}])
        self.assertEqual(stored["fields"]["name"], "Changed")
        self.assertEqual(stored["admitted_at"], START + 30)


class WhenItCannotBeRecordedTests(Admission):
    def setUp(self):
        super().setUp()
        self.now = START + 20
        self.room("lead_1")          # the session is frozen; lead_2 has not asked yet

    def test_a_failed_write_tells_the_page_nothing_about_the_session(self):
        self.now = START + 30
        self.store.fail_next = RepositoryError("ProvisionedThroughputExceededException")
        reply = self.ask("lead_2")
        self.assertEqual(reply, {"status": "accepted"}, "no room at all: the page keeps what it knew and asks again")
        self.assertNotIn("admitted_at", self.stored("lead_2"))
        self.assertEqual(self.room("lead_2")["recording"], {"src": RECORDING}, "and the next request succeeds")

    def test_a_refused_write_that_cannot_be_confirmed_tells_nothing_either(self):
        self.now = START + 30
        self.store.fail_next = ws.Conflict([0])
        real = self.leads.get
        calls = []

        def get(tenant_id, lead_id):
            calls.append(lead_id)
            if len(calls) > 1:              # the handler's own read succeeds; the confirmation does not
                raise RepositoryError("read failed")
            return real(tenant_id, lead_id)

        self.leads.get = get
        reply = self.ask("lead_2")
        self.leads.get = real
        self.assertEqual(reply, {"status": "accepted"})
        self.assertNothingOfTheSession(reply)

    def test_room_state_alone_discloses_nothing_to_a_registration_not_yet_recorded(self):
        """The rule itself, without the handler: before the cut-off, a registration with no admission
        record is told the session is running and nothing more."""
        event = _event()
        state = ws.room_state(event, event["occurrences"][0], self.store.get(TENANT, self.key),
                              self.stored("lead_2"), now=START + 30)
        self.assertEqual(set(state), {"phase", "now", "session"})
        self.assertEqual(state["phase"], "live")


class AdmissionIsOneRegistrationsTests(Admission):
    def occurrence(self, occurrence_id="o1"):
        return {"occurrence_id": occurrence_id, "starts_at": START}

    def test_it_is_believed_only_for_the_session_it_names_on_a_registration_for_that_session(self):
        admitted = rs._lead(admitted_at=START + 5, admitted_occurrence_id="o1")
        self.assertTrue(ws.is_admitted(admitted, self.occurrence("o1")))
        self.assertFalse(ws.is_admitted(admitted, self.occurrence("o2")), "another session")
        self.assertFalse(ws.is_admitted(rs._lead(occurrence_id="o2", admitted_at=START + 5, admitted_occurrence_id="o1"),
                                        self.occurrence("o1")), "a registration for another session")
        self.assertFalse(ws.is_admitted(rs._lead(admitted_at=START + 5), self.occurrence("o1")), "names no session")
        self.assertFalse(ws.is_admitted(rs._lead(admitted_occurrence_id="o1"), self.occurrence("o1")), "no time")
        self.assertFalse(ws.is_admitted(None, self.occurrence("o1")))
        self.assertFalse(ws.is_admitted(admitted, {}))

    def test_another_registration_tenant_event_and_mode_are_not_admitted_by_it(self):
        self.leads.put(rs._lead(tenant_id="t2"))                               # same lead id, another tenant
        events_2 = _event()
        self.events.put({**events_2, "tenant_id": "t2"})
        self.events.put({**_event(), "event_id": "ev_2"})                       # same session id, another event
        self.leads.put(rs._lead(lead_id="lead_3", event_id="ev_2"))
        self.now = START + 30
        self.room("lead_1")
        self.now = CUTOFF + 5
        self.assertEqual(self.room("lead_1")["phase"], "live")
        self.assertEqual(self.room("lead_2")["phase"], "entry_closed", "another registration")
        self.assertEqual(self.room("lead_3")["phase"], "entry_closed", "another event")
        self.assertEqual(self.ask("lead_1", tenant="t2")["room"]["phase"], "entry_closed", "another tenant")
        for lead_id, tenant in (("lead_2", TENANT), ("lead_3", TENANT), ("lead_1", "t2")):
            self.assertNotIn("admitted_at", self.stored(lead_id, tenant))

    def test_a_page_of_the_other_mode_neither_admits_nor_is_told_anything(self):
        self.now = START + 30
        reply = self.ask(mode="live")                   # the registration recorded test
        self.assertEqual(reply["room"]["phase"], "unavailable")
        self.assertNotIn("admitted_at", self.stored())

    def test_a_seat_that_was_given_back_is_not_admitted(self):
        self.leads.put(rs._lead(status="archived"))
        self.now = START + 30
        self.assertEqual(self.ask()["room"]["phase"], "unavailable")
        self.assertNotIn("admitted_at", self.stored())

    def test_a_cancelled_session_admits_nobody(self):
        event = _event()
        event["occurrences"][0]["status"] = "cancelled"
        self.events.put(event)
        self.now = START + 30
        self.assertEqual(self.room()["phase"], "cancelled")
        self.assertNotIn("admitted_at", self.stored())


class TheViewerWhoWasAlreadyInsideTests(Admission):
    """Compatibility for a session running when this rule is deployed: the server's own earlier evidence
    of live watching counts, for that exact session only."""

    def test_live_attendance_already_recorded_for_this_session_counts_as_admission(self):
        self.leads.put(rs._lead(funnel_live_attended=START + 40))
        self.now = CUTOFF + 300
        room = self.room()
        self.assertEqual(room["recording"], {"src": RECORDING})

    def test_it_does_not_reach_another_session(self):
        attended = rs._lead(occurrence_id="o_other", funnel_live_attended=START + 40)
        self.assertFalse(ws.is_admitted(attended, {"occurrence_id": "o1", "starts_at": START}))

    def test_a_viewer_who_had_not_yet_reached_the_attendance_threshold_does_not_qualify(self):
        """Documented limit: five seconds of playback are needed for that evidence to exist. Attendance
        fields alone (a beacon was received) are not it."""
        self.leads.put(rs._lead(attendance={"watched_seconds": 0, "furthest_position": 3,
                                            "first_seen_at": START + 1, "last_seen_at": START + 1}))
        self.now = CUTOFF + 5
        self.assertEqual(self.room()["phase"], "entry_closed")


class RegisteringWhileItRunsTests(unittest.TestCase):
    def writes(self, now):
        event = _event()
        lead = rs._lead(lead_id="lead_9", email_normalized="late@example.com")
        return ws.registration_writes(tenant_id=TENANT, mode="test", event=event, occurrence=event["occurrences"][0],
                                      lead=lead, terms=None, now=now)[1].put

    def test_a_registration_accepted_under_the_late_join_rule_is_admitted_with_it(self):
        put = self.writes(START + 170)
        self.assertEqual((put["admitted_at"], put["admitted_occurrence_id"]), (START + 170, "o1"))

    def test_registering_before_the_start_admits_nobody(self):
        self.assertNotIn("admitted_at", self.writes(START - 1))


class BuyingFromTheRoomTests(rc.RegistrantCheckoutCase):
    """Direct purchase requests. The fixture's offer appears at 1200 s and `now` is 1300 s in."""

    def setUp(self):
        super().setUp()
        self.event["late_join_minutes"] = 10            # the cut-off is 600 s in
        self.events.put(self.event)
        self.outsider = {k: v for k, v in self.lead.items() if not k.startswith("admitted")}

    def shut_out(self):
        self.leads.put(self.outsider)
        self.sittings.leads[(rc.TENANT, "lead_1")] = dict(self.outsider)

    def test_someone_shut_out_cannot_start_a_purchase_at_either_price(self):
        self.shut_out()
        for claim in ({}, {"price_basis": "flash"}):
            response = self.buy(**claim)
            self.assertEqual(response["statusCode"], 409)
            self.refused(response, "entry_closed")
            self.assertEqual(json.loads(response["body"])["message"], "Entry to this session has closed.")
        self.assertNotIn("checkout_sessions", self.leads.get(rc.TENANT, "lead_1"), "and no click is recorded")

    def test_the_refusal_does_not_say_what_is_for_sale(self):
        self.shut_out()
        for offer_id in ("off_room", "off_nothing"):
            self.refused(self.buy(offer_id=offer_id), "entry_closed")

    def test_an_admitted_viewer_buys_after_the_cut_off_exactly_as_before(self):
        response = self.buy()
        self.assertEqual(response["statusCode"], 200, response["body"])
        self.assertEqual(self.sent()["metadata[offer_source]"], "webinar_room")
        self.assertEqual(self.sent()["metadata[price_basis]"], "regular")

    def test_once_the_session_is_over_anyone_registered_buys_from_the_replay_at_the_regular_price(self):
        self.shut_out()
        self.now = rc.START + 3600
        response = self.buy()
        self.assertEqual(response["statusCode"], 200, response["body"])
        self.assertEqual(self.sent()["metadata[offer_source]"], "webinar_replay")
        self.assertEqual(self.sent()["metadata[price_basis]"], "regular")
        self.now = rc.START + 3600 + 5
        self.refused_after = self.buy(price_basis="flash")
        self.assertEqual(json.loads(self.refused_after["body"])["error"], "offer_ended")

    def test_the_rule_itself(self):
        occurrence = self.event["occurrences"][0]
        sitting = {"terms": {"offer": {"offer_id": "off_room", "product_id": "prod_course",
                                       "appears_at_seconds": 1200, "regular": {"unit_amount": 49700}}},
                   "frozen_at": 1}
        with self.assertRaises(ws.Refused) as closed:
            ws.authorize_room_purchase(self.outsider, self.event, occurrence, sitting, offer_id="off_room",
                                       now=rc.START + 600)
        self.assertEqual(closed.exception.code, "entry_closed")
        with self.assertRaises(ws.Refused) as early:       # the door is open, but nobody has let them in
            ws.authorize_room_purchase(self.outsider, self.event, occurrence, sitting, offer_id="off_room",
                                       now=rc.START + 599)
        self.assertEqual(early.exception.code, "not_available_yet")


class ACheckoutThatAlreadyExistsTests(unittest.TestCase):
    """A checkout opened before this rule -- or before the viewer was shut out -- is Stripe's. Paying it is
    recorded by the webhook, which asks nothing about admission."""

    def test_its_payment_is_recorded_for_a_registration_with_no_admission(self):
        from test_webinar_sales_webhook import WEBINAR, _checkout, _mode
        from test_webhook_real_payloads_end_to_end import OrdersTable, RecordingRepo, deliver

        payload = _checkout(**{**WEBINAR, "price_basis": "flash"})
        store = InMemorySittingStore([{"tenant_id": "t_fixture", "lead_id": "lead_1", "occurrence_id": "occ_1"}])
        table = OrdersTable()
        response = deliver(payload, repos={"orders_table": table, "ledger_repo": RecordingRepo("entry_id"),
                                           "customers_repo": RecordingRepo("customer_id"), "sittings": store})
        self.assertLess(response["statusCode"], 300, response.get("body"))
        lead = store.lead("t_fixture", "lead_1")
        self.assertEqual(len(lead["purchases"]), 1)
        self.assertNotIn("admitted_at", lead, "and paying does not admit anybody")
        self.assertEqual(next(iter(table.items.values()))["attribution"]["price_basis"], "flash")
        self.assertEqual(store.get("t_fixture", ws.sitting_key(_mode(payload), "evt_1", "occ_1"))["n_purchases_webinar_room"], 1)

    def test_the_webhook_and_the_checkout_handler_do_not_consult_admission_outside_the_decision(self):
        import inspect
        from handlers import registrant_checkout, stripe_webhook
        for module in (stripe_webhook, registrant_checkout):
            source = inspect.getsource(module)
            for word in ("is_admitted", "admission", "entry_closed", "admitted_at"):
                self.assertNotIn(word, source, module.__name__)


# ---------------------------------------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------------------------------------

FOUR, T0 = cl.FOUR, cl.T0
OPEN_AT = FOUR - T0                 # seconds from the first step to the session's start
# The page's session: 20 minutes, the page's own cut-off 15 minutes in, replay for a day.
SESSION = [cl._page_session("occ_4", FOUR, replay_until=FOUR + 1200 + 86_400)]


def _live(**more):
    return cl._told(phase="live", recording={"src": "https://media.example/r.mp4"}, **more)


def _shut():
    return cl._told(phase="entry_closed")


# The harness stamps an answer with the clock at the moment it was ASKED FOR. A step that moves the clock
# before the answer has landed would read as a device whose clock is minutes wrong, so every scenario lets
# the last question land first.
SETTLE = {"ticks": 2}


class TheRoomFollowsTheServerTests(cl.RoomScript):
    def run_room(self, steps, **more):
        return super().run_room(steps, sessions=SESSION, **more)

    def test_an_admitted_viewer_who_reloads_after_the_cut_off_is_in_the_session_not_told_it_ended(self):
        out = self.run_room([{"at": OPEN_AT + 1000, "server": "fail"}, {"at": OPEN_AT + 1001, "server": _live()},
                             {"at": OPEN_AT + 1003, "ticks": 8}])
        waiting, last = out["steps"][0], out["steps"][-1]
        self.assertEqual(waiting["panel"], "connecting", "the server is asked first; never 'ended' on the page's clock")
        self.assertEqual(last["panel"], "live")

    def test_a_registration_never_admitted_sees_entry_closed_with_nothing_of_the_session(self):
        out = self.run_room([{"at": OPEN_AT + 1000, "server": {**_shut(), "offer": {"name": "X", "amount": 1}}},
                             {"at": OPEN_AT + 1002, "ticks": 3}])
        shown = out["steps"][-1]
        self.assertEqual(shown["panel"], "entry_closed")
        self.assertFalse(shown["offer"], "even if an answer carried one, this panel shows no offer")
        self.assertFalse(shown["give"], "nothing left to give back")
        self.assertTrue(shown["entryNote"].startswith("A replay will be available here when the session ends"))

    def test_the_server_says_so_before_the_pages_own_cut_off_too(self):
        """The page's list says 15 minutes; the server is the authority either way."""
        out = self.run_room([{"at": OPEN_AT + 300, "server": _shut()}, {"at": OPEN_AT + 302, "ticks": 2}])
        self.assertEqual(out["steps"][-1]["panel"], "entry_closed")

    def test_entry_closed_becomes_ended_at_the_end_and_the_replay_waits_for_the_server(self):
        out = self.run_room([{"at": OPEN_AT + 1000, "server": _shut()}, SETTLE, {"at": OPEN_AT + 1002, "ticks": 2},
                             {"at": OPEN_AT + 1200, "server": "fail"}, {"at": OPEN_AT + 1201, "click": "replay"},
                             {"at": OPEN_AT + 1203, "server": cl._told(phase="replay", recording={"src": "https://media.example/r.mp4"})},
                             {"at": OPEN_AT + 1205, "ticks": 40}])
        closed, at_end, clicked, last = out["steps"][2], out["steps"][3], out["steps"][4], out["steps"][-1]
        self.assertEqual(closed["panel"], "entry_closed")
        self.assertEqual(at_end["panel"], "ended")
        self.assertFalse(at_end["replay"], "no replay control until the server says the replay is open")
        self.assertEqual(clicked["panel"], "ended", "and pressing where it would be plays nothing")
        self.assertEqual(last["panel"], "ended")
        self.assertTrue(last["replay"])

    def test_the_running_sessions_recording_is_never_played_as_a_replay(self):
        """An admitted viewer's page holds the recording's address while the session runs. The replay
        control does not use it until the server's phase is replay."""
        out = self.run_room([{"at": OPEN_AT + 100, "server": _live()}, SETTLE, {"at": OPEN_AT + 102, "ticks": 2},
                             {"at": OPEN_AT + 1200, "server": "fail", "ticks": 2}, {"click": "replay", "ticks": 2}])
        at_end, clicked = out["steps"][3], out["steps"][4]
        self.assertEqual(at_end["panel"], "ended")
        self.assertFalse(at_end["replay"])
        self.assertEqual(clicked["panel"], "ended", "not 'replay': the page still only knows a live answer")

    def test_a_live_delivery_webinars_room_keeps_the_pages_own_rule(self):
        out = self.run_room([{"at": OPEN_AT + 1000}], recorded=False)
        self.assertEqual(out["steps"][-1]["panel"], "ended")

    def test_the_panel_says_what_it_is_and_holds_nothing_of_a_session(self):
        markup = webinar_room.render_webinar_room("Disposable Webinar")
        panel = markup[markup.index('data-room-panel="entry_closed"'):markup.index('data-room-panel="replay"')]
        self.assertIn("Entry to this session has closed", panel)
        self.assertIn("This session is in progress and is no longer admitting viewers.", panel)
        for gone in ("ended", "Thank you", "data-room-offer", "data-room-live-slot", "data-room-replay\"",
                     "Watch the replay", "<video", "<h1", "<h2", "<h3"):
            self.assertNotIn(gone, panel)


class ThePublicPageTests(unittest.TestCase):
    def test_the_closed_notice_can_say_in_progress_and_keeps_the_pages_own_words(self):
        markup = page_html.render_event_closed({}, {"closed_text": "We ran this on Tuesday."})
        self.assertIn('data-event-closed-note data-closed-text="We ran this on Tuesday."', markup)
        self.assertIn(">We ran this on Tuesday.</p>", markup)

    def test_the_island_says_entry_has_closed_only_while_a_session_is_still_running(self):
        source = (cl.ROOT / "src/stripe_link/runtime/html.py").read_text()
        self.assertEqual(page_html.ENTRY_CLOSED_TEXT, "This session is in progress and entry has closed.")
        self.assertIn("const running = state === 'ended' && sessions.some((s) => now >= s.start && now < s.end);", source)
        self.assertIn("json.dumps(ENTRY_CLOSED_TEXT)", source)
        self.assertIn("(closedNote.dataset.closedText || '')", source)


if __name__ == "__main__":
    unittest.main()
