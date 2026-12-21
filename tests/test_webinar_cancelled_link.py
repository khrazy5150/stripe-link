"""A registration link belongs to ITS session, and a cancelled session says so (plans/WEBINAR_SALES.md §26.20).

The defect (author, DEV, 2026-12-20): a person registered for the 4:00 session; the session was
cancelled; the link in their confirmation opened a room for the 5:00 session that said "Your spot is
reserved!". The server was right throughout (no seat, no access, nothing recorded for 5:00). The page's
room script was not: the cancelled session is no longer on the page, and the script fell back to the
next one and never read the phase the server sent.

Two halves, both held here:

  * THE SERVER. Its room answer names the session it is about, and for a cancelled one the next session
    somebody could register for, by the rule that decides a registration. It SAYS when a link is not an
    active registration, instead of saying nothing. For a cancelled session nothing is counted as
    watched and nothing is given back. A credential opens its own session and no other.
  * THE PAGE. The emitted room script is RUN, against a small DOM and a scripted server: a link that
    names a session never shows another; only the server's answer makes a room cancelled or
    unavailable; a connection that fails concludes nothing and never opens an empty session screen;
    and the room asks once a minute, one request at a time.
"""
from __future__ import annotations

import ast
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from fakes import FakeDocumentRepository
from handlers import event_reminders
from stripe_link.domain import event_changes, ics, session_notices, webinar_sales as ws
from stripe_link.runtime import webinar_room
from test_webinar_room_state import RECORDING, START, TENANT, TOKEN, World, _event, _lead

NODE = shutil.which("node")
ROOT = Path(__file__).resolve().parents[1]
HOUR = 3600


def _two_sessions(**overrides):
    """4:00 (o1) and 5:00 (o2), an hour each."""
    return _event(**{"occurrences": [
        {"occurrence_id": "o1", "starts_at": START, "timezone": "America/Denver", "status": "scheduled"},
        {"occurrence_id": "o2", "starts_at": START + HOUR, "timezone": "America/Denver", "status": "scheduled"},
    ], **overrides})


class CancelledWorld(World):
    """One registration, for o1; o1 is cancelled the way the product cancels it (its record says so)."""

    def setUp(self):
        super().setUp()
        self.events.put(_two_sessions())
        self.store.transact([ws.Write(ws.SITTINGS, TENANT, self.key,
                                      set={"status": "scheduled", ws.SEATS: 1, "occurrence_id": "o1",
                                           "event_id": "ev_1", "starts_at": START, "timezone": "America/Denver"})])
        person = "jane@example.com"
        self.leads.put(_lead(email_normalized=person))
        self.marker = ws.marker_key("test", "ev_1", "o1", person)
        self.store.transact([ws.Write(ws.MARKERS, TENANT, self.marker, set={"lead_id": "lead_1"})])

    def cancel(self):
        """Cancelled the way the product cancels: the EVENT says so (the domain's own `cancellation`), and
        this mode's record of the session says so (`mark_cancelled`). The announcement is taken as made."""
        at = START - 2 * HOUR
        event = self.events.get(TENANT, "ev_1")
        changed = event_changes.cancellation(event, ws.session_for(event, "o1", self.store.get(TENANT, self.key)), now=at)
        self.events.put({**changed, "pending_notices": []})
        session_notices.mark_cancelled(self.store, tenant_id=TENANT, mode="test", event_id="ev_1",
                                       session={"occurrence_id": "o1", "starts_at": START, "timezone": "America/Denver"}, now=at)

    def lead(self):
        return self.leads.get(TENANT, "lead_1")

    def seats(self):
        return self.store.get(TENANT, self.key)[ws.SEATS]


class TheAnswerNamesItsSessionTests(CancelledWorld):
    def test_every_room_answer_says_which_session_it_is_about(self):
        self.now = START - 600
        room = self.beacon(action="room")["room"]
        self.assertEqual(room["session"], {"id": "o1", "start": START, "end": START + HOUR,
                                           "replay_until": START + HOUR + 86_400, "zone": "America/Denver"})

    def test_it_is_the_registrations_session_whatever_the_request_claims(self):
        """Nothing in a request can point a credential at another session."""
        self.now = START + HOUR + 30          # o2 is running, o1 is over
        for claim in ({"occurrence_id": "o2"}, {"o": "o2"}, {"session": "o2"}, {"session": {"id": "o2"}}):
            room = self.beacon(action="room", **claim)["room"]
            self.assertEqual(room["session"]["id"], "o1", claim)
            self.assertNotEqual(room["phase"], "live", claim)

    def test_a_cancelled_session_is_said_to_be_cancelled_and_nothing_else_is_given(self):
        self.cancel()
        for moment in (START - 600, START + 30, START + HOUR + 30, START + 2 * HOUR):
            self.now = moment
            room = self.beacon(action="room")["room"]
            self.assertEqual(room["phase"], "cancelled", moment)
            self.assertEqual(room["session"]["id"], "o1")
            self.assertEqual(room["session"]["start"], START)
            self.assertNotIn("recording", room)
            self.assertNotIn("offer", room)
            self.assertNotIn(RECORDING, json.dumps(room))

    def test_a_session_that_no_longer_exists_is_said_to_be_unavailable(self):
        self.leads.put(_lead(occurrence_id="o_gone"))
        self.assertEqual(self.beacon(action="room"), UNAVAILABLE(self.now))


def UNAVAILABLE(now):
    return {"status": "accepted", "room": {"phase": "unavailable", "now": now}}


BARE = {"status": "accepted"}


class TheServerSaysWhatItKnowsTests(CancelledWorld):
    """Authoritative answers (§26.22). Silence used to stand for "not a registration", and silence is
    also what a failure looks like; the room had to guess. Now the server says it, and only a failure
    is silent."""

    def test_every_way_of_not_being_an_active_registration_gets_one_and_the_same_answer(self):
        said = UNAVAILABLE(self.now)
        self.assertEqual(self.beacon(attend_token="tok_wrong", action="room"), said)
        self.assertEqual(self.beacon(lead_id="lead_nobody", action="room"), said)
        self.assertEqual(self.beacon(tenant_id="t_other", action="room"), said)
        self.assertEqual(self.beacon(action="room", mode="live"), said, "a page of the other mode")
        self.assertEqual(self.beacon(attend_token="tok_wrong", position=5), said, "a watch signal too")
        self.leads.put(_lead(status="archived"))
        self.assertEqual(self.beacon(action="room"), said, "a seat already given back")
        self.leads.put(_lead(stripe_mode=""))
        self.assertEqual(self.beacon(action="room"), said, "a registration that recorded no mode")

    def test_it_carries_nothing_about_any_session(self):
        answer = self.beacon(attend_token="tok_wrong", action="room")
        self.assertEqual(sorted(answer["room"]), ["now", "phase"])

    def test_giving_a_seat_back_is_still_answered_bare_whoever_asks(self):
        for payload in ({"attend_token": "tok_wrong"}, {"lead_id": "lead_nobody"}, {}):
            self.assertEqual(self.beacon(action="unregister", **payload), BARE)

    def test_a_failure_is_silent_and_is_never_the_unavailable_answer(self):
        """The registration cannot be read (the database is down): bare, which the room reads as a miss."""
        class Down:
            def get(self, *_args, **_kwargs):
                raise RuntimeError("dynamo is unhappy")
        self.leads, kept = Down(), self.leads
        try:
            self.assertEqual(self.beacon(action="room"), BARE)
        finally:
            self.leads = kept

    def test_a_session_that_cannot_be_read_is_silent_too(self):
        class Down:
            def get(self, *_args, **_kwargs):
                raise RuntimeError("dynamo is unhappy")
        self.events, kept = Down(), self.events
        try:
            self.assertEqual(self.beacon(action="room"), BARE)
        finally:
            self.events = kept

    def test_a_live_delivery_registration_is_answered_as_it_always_was(self):
        self.events.put(_event(delivery="live", join_url="https://zoom.example.com/j/1", room_offer=None))
        self.assertEqual(self.beacon(action="room"), BARE)
        self.assertEqual(self.beacon(position=5), BARE)


class TheNextSessionIsTheServersTests(CancelledWorld):
    """`next` on a cancelled room answer: where they could register now, decided as a registration is."""

    def setUp(self):
        super().setUp()
        self.events.put(_two_sessions(occurrences=[
            {"occurrence_id": "o1", "starts_at": START, "timezone": "America/Denver", "status": "scheduled"},
            {"occurrence_id": "o2", "starts_at": START + HOUR, "timezone": "America/Denver", "status": "scheduled"},
            {"occurrence_id": "o3", "starts_at": START + 2 * HOUR, "timezone": "America/Denver", "status": "scheduled"},
        ]))
        self.cancel()
        self.now = START - 600

    def next(self, **payload):
        room = self.beacon(action="room", **payload)["room"]
        self.assertEqual(room["phase"], "cancelled")
        return room["next"]

    def change(self, **fields):
        self.events.put({**self.events.get(TENANT, "ev_1"), **fields})

    def test_it_is_the_soonest_session_open_for_registration(self):
        self.assertEqual(self.next(), {"id": "o2", "start": START + HOUR, "zone": "America/Denver"})

    def test_never_the_cancelled_session_itself_and_never_one_that_has_started(self):
        self.now = START + HOUR + 60
        self.assertEqual(self.next()["id"], "o3")

    def test_a_session_cancelled_since_is_skipped(self):
        event = self.events.get(TENANT, "ev_1")
        event["occurrences"][1]["status"] = "cancelled"
        self.events.put(event)
        self.assertEqual(self.next()["id"], "o3")
        self.store.transact([ws.Write(ws.SITTINGS, TENANT, ws.sitting_key("test", "ev_1", "o3"),
                                      set={"status": "cancelled", "occurrence_id": "o3", "event_id": "ev_1", "starts_at": START + 2 * HOUR})])
        self.assertIsNone(self.next())

    def test_a_full_session_is_skipped_by_this_modes_own_count(self):
        event = self.events.get(TENANT, "ev_1")
        for row in event["occurrences"]:
            row["capacity"] = 1
        self.events.put(event)
        self.store.transact([ws.Write(ws.SITTINGS, TENANT, ws.sitting_key("test", "ev_1", "o2"),
                                      set={"status": "scheduled", ws.SEATS: 1, "occurrence_id": "o2", "event_id": "ev_1",
                                           "starts_at": START + HOUR})])
        self.assertEqual(self.next()["id"], "o3", "o2 is full in test mode")

    def test_the_other_modes_seats_do_not_close_it(self):
        event = self.events.get(TENANT, "ev_1")
        for row in event["occurrences"]:
            row["capacity"] = 1
        self.events.put(event)
        self.store.transact([ws.Write(ws.SITTINGS, TENANT, ws.sitting_key("live", "ev_1", "o2"),
                                      set={"status": "scheduled", ws.SEATS: 1, "occurrence_id": "o2", "event_id": "ev_1",
                                           "starts_at": START + HOUR})])
        self.assertEqual(self.next()["id"], "o2", "a seat taken in live mode is not a seat taken in test mode")

    def test_a_webinar_that_is_no_longer_published_has_no_next_session(self):
        self.change(status="draft")
        self.assertIsNone(self.next())

    def test_with_nothing_left_it_is_null_not_absent(self):
        self.now = START + 3 * HOUR
        room = self.beacon(action="room")["room"]
        self.assertIn("next", room)
        self.assertIsNone(room["next"])

    def test_nothing_the_request_says_changes_it(self):
        self.assertEqual(self.next(next="o3", occurrence_id="o3", o="o3")["id"], "o2")

    def test_it_comes_from_this_tenants_event_only(self):
        other = FakeDocumentRepository("event_id")
        other.put({**_two_sessions(), "tenant_id": "t_other", "occurrences": [
            {"occurrence_id": "o9", "starts_at": START + 60, "timezone": "UTC", "status": "scheduled"}]})
        self.assertEqual(self.next()["id"], "o2")
        self.assertIsNone(self.events.get("t_other", "ev_1"))

    def test_only_a_cancelled_answer_carries_it(self):
        self.leads.put(_lead(lead_id="lead_2", occurrence_id="o2", attend_token=TOKEN))
        room = self.beacon(lead_id="lead_2", action="room")["room"]
        self.assertEqual(room["phase"], "upcoming")
        self.assertNotIn("next", room)

    def test_if_it_cannot_be_worked_out_the_cancellation_is_still_said_and_next_is_left_out(self):
        from unittest import mock
        from handlers import leads as leads_handler
        with mock.patch.object(leads_handler, "_next_session", side_effect=RuntimeError("down")):
            room = self.beacon(action="room")["room"]
        self.assertEqual(room["phase"], "cancelled")
        self.assertNotIn("next", room)


class ACancelledSessionIsHistoryTests(CancelledWorld):
    def test_a_watch_signal_for_a_cancelled_session_is_not_recorded(self):
        self.cancel()
        before = dict(self.lead())
        for position in (5, 40, 70):
            self.now += 30
            self.beacon(position=position, played=60)
        self.assertEqual(self.lead(), before, "no attendance, no funnel flag, no new timestamp")
        self.assertNotIn("attendance", self.lead())
        record = self.store.get(TENANT, self.key)
        self.assertEqual([key for key in record if key.startswith("n_")], [], "no stage was counted")

    def test_the_same_signal_for_a_session_that_stands_is_recorded_as_before(self):
        self.beacon(position=5)
        self.assertIn("attendance", self.lead())

    def test_giving_back_a_seat_on_a_cancelled_session_changes_nothing(self):
        self.cancel()
        before, record = dict(self.lead()), dict(self.store.get(TENANT, self.key))
        self.assertEqual(self.beacon(action="unregister"), {"status": "accepted"})
        self.assertEqual(self.lead(), before)
        self.assertEqual(self.lead()["status"], "new")
        self.assertEqual(self.store.get(TENANT, self.key), record)
        self.assertEqual(self.seats(), 1)
        self.assertIsNotNone(self.store.get(TENANT, self.marker, table=ws.MARKERS), "the registration's marker stays")

    def test_giving_back_a_seat_on_a_session_that_stands_still_works(self):
        self.beacon(action="unregister")
        self.assertEqual(self.lead()["status"], "archived")
        self.assertEqual(self.seats(), 0)

    def test_the_answer_is_the_same_bare_one_either_way(self):
        """Nothing about the refusal can be read from outside."""
        stands = self.beacon(action="unregister")
        self.leads.put(_lead(email_normalized="jane@example.com"))
        self.cancel()
        self.assertEqual(self.beacon(action="unregister"), stands)


class ACredentialOpensItsOwnSessionOnlyTests(CancelledWorld):
    def test_a_cancelled_registration_is_given_no_recording_while_another_session_runs(self):
        self.cancel()
        self.now = START + HOUR + 60          # o2 is running
        reply = self.beacon(position=30, played=60, occurrence_id="o2")
        self.assertNotIn(RECORDING, json.dumps(reply))
        self.assertEqual(reply["room"]["phase"], "cancelled")
        self.assertIsNone(self.store.get(TENANT, ws.sitting_key("test", "ev_1", "o2")),
                          "nothing was created for the other session: no record, no seat, no freeze")

    def test_it_cannot_buy_from_its_own_cancelled_session_or_from_another(self):
        self.cancel()
        event = self.events.get(TENANT, "ev_1")
        own = ws.session_for(event, "o1", self.store.get(TENANT, self.key))
        with self.assertRaises(ws.Refused) as refused:
            ws.authorize_room_purchase(self.lead(), event, own, self.store.get(TENANT, self.key),
                                       offer_id="off_room", now=START + 700)
        self.assertEqual(refused.exception.code, "session_cancelled")
        with self.assertRaises(ws.Refused) as other:
            ws.verify_registrant(self.lead(), TOKEN, mode="test", event_id="ev_1", occurrence_id="o2")
        self.assertEqual(other.exception.code, "not_registered")

    def test_a_wrong_credential_learns_nothing_cancelled_or_not(self):
        """The same answer before and after the cancellation, and the same as for nobody at all."""
        for cancelled in (False, True):
            if cancelled:
                self.cancel()
            said = {"status": "accepted", "room": {"phase": "unavailable", "now": self.now}}
            self.assertEqual(self.beacon(attend_token="tok_wrong", action="room"), said)
            self.assertEqual(self.beacon(lead_id="lead_other", action="room"), said)
            self.assertEqual(self.beacon(attend_token="tok_wrong", action="unregister"), {"status": "accepted"})
        self.assertEqual(self.lead()["status"], "new")

    def test_a_registration_in_the_other_mode_opens_nothing(self):
        self.cancel()
        answer = self.beacon(action="room", mode="live")
        self.assertEqual(answer["room"]["phase"], "unavailable")
        self.assertNotIn("session", answer["room"])


class TheCalendarAndTheRemindersTests(CancelledWorld):
    def test_the_cancellation_removes_the_entry_the_confirmation_made(self):
        event = {**self.events.get(TENANT, "ev_1"), "revision": 15}
        session = ws.session_for(event, "o1", None)
        first = ics.invite_for_occurrence(event, session, now=START)
        gone = ics.invite_for_occurrence(event, {**session, "status": "cancelled"}, now=START, cancelled=True,
                                         sequence=max(1, int(event["revision"])))
        uid = [line for line in first.split("\r\n") if line.startswith("UID:")]
        self.assertEqual(uid, ["UID:o1@juniorbay"])
        self.assertEqual([line for line in gone.split("\r\n") if line.startswith("UID:")], uid)
        self.assertNotIn("SEQUENCE", first, "the confirmation carries none, which a calendar reads as 0")
        self.assertIn("SEQUENCE:15", gone)
        self.assertIn("METHOD:CANCEL", gone)
        self.assertIn("STATUS:CANCELLED", gone)

    def test_the_notice_sender_uses_the_events_revision_and_never_less_than_one(self):
        source = (ROOT / "src/handlers/event_reminders.py").read_text()
        self.assertIn("calendar_invite=invite_for_occurrence(record, session, cancelled=cancelled,\n"
                      "                                                     sequence=max(1, int(record.get(\"revision\") or 0))),",
                      source)

    # -- the reminder sweep, RUN against the session (not read as text) ---------------------------------
    def sweep(self, now):
        """The real sweep handler. `sent` is every reminder it tried to send: (session, minutes)."""
        sent = []
        totals = event_reminders.handler(
            {}, None, events_repo=self.events, leads_repo=self.leads, sittings=self.store, now_fn=lambda: now,
            send_fn=lambda record, occurrence, registrant, minutes, tenant: sent.append(
                (occurrence.get("occurrence_id"), minutes, registrant.get("lead_id"))),
            catalog_for=self.catalog, recording_check=lambda url: True, confirm_fn=lambda *a: None,
            renew_fn=lambda *a, **k: None, seats_fn=lambda *a, **k: 0, notice_fn=lambda *a, **k: None,
            expire_fn=lambda *a, **k: "left", alert_fn=lambda *a, **k: None)
        return sent, totals

    def reachable(self):
        """What a real registration carries, so the sweep can find it and would write to it."""
        self.leads.put(_lead(email_normalized="jane@example.com", email="jane@example.com", created_at=START - 3 * 86_400,
                             fields={"email": "jane@example.com", "first_name": "Jane"}))

    def test_the_control_a_session_that_stands_is_reminded(self):
        """Without this the next test would pass on a sweep that reminds nobody of anything."""
        self.reachable()
        sent, totals = self.sweep(START - 55 * 60)
        self.assertEqual(sent, [("o1", 60, "lead_1")])
        self.assertEqual(totals["sent"], 1)
        self.assertEqual(self.store.get(TENANT, self.key)["rem_60_state"], "sent")

    def test_the_sweep_sends_no_reminder_for_a_cancelled_session(self):
        self.reachable()
        self.cancel()
        before = dict(self.lead())
        for moment in (START - 25 * HOUR, START - 23 * HOUR, START - 55 * 60, START - 5 * 60, START + 60):
            sent, totals = self.sweep(moment)
            self.assertEqual(sent, [], moment)
            self.assertEqual(totals["sent"], 0, moment)
        record = self.store.get(TENANT, self.key)
        self.assertEqual([key for key in record if key.startswith("rem_")], [], "no reminder slot was even opened")
        self.assertEqual(self.lead(), before, "the registration carries no reminder mark")

    def test_cancelling_after_the_first_reminder_stops_the_second(self):
        self.reachable()
        first, _ = self.sweep(START - 23 * HOUR)
        self.assertEqual([(session, minutes) for session, minutes, _lead_id in first], [("o1", 1440)])
        self.cancel()
        sent, _ = self.sweep(START - 55 * 60)
        self.assertEqual(sent, [])
        self.assertNotIn("rem_60_state", self.store.get(TENANT, self.key))

    def test_the_other_session_of_the_same_webinar_is_still_reminded(self):
        self.reachable()
        self.cancel()
        self.leads.put(_lead(lead_id="lead_2", occurrence_id="o2", email_normalized="sam@example.com",
                             email="sam@example.com", created_at=START - 3 * 86_400, fields={"email": "sam@example.com"}))
        self.store.transact([ws.Write(ws.SITTINGS, TENANT, ws.sitting_key("test", "ev_1", "o2"),
                                      set={"status": "scheduled", ws.SEATS: 1, "occurrence_id": "o2", "event_id": "ev_1",
                                           "starts_at": START + HOUR, "timezone": "America/Denver"})])
        sent, _ = self.sweep(START + HOUR - 55 * 60)
        self.assertEqual(sent, [("o2", 60, "lead_2")], "only the session that stands, only its own registrant")


# ---------------------------------------------------------------------------------------------------------
# The page: the emitted room script, run
# ---------------------------------------------------------------------------------------------------------

def _island_lines():
    """The lines of the page's island that hold the room's state and its one way of asking the server
    (runtime/html.py), as emitted: from `let roomState` to the end of `roomSend`."""
    source = (ROOT / "src/stripe_link/runtime/html.py").read_text().split("\n")
    start = next(i for i, line in enumerate(source) if line.strip() == '"      let roomState = null;",')
    end = next(i for i, line in enumerate(source) if i > start and line.strip() == "*PURCHASE_RETURN_SCRIPT_LINES,")
    return [ast.literal_eval(line.strip().rstrip(",")) for line in source[start:end] if line.strip().startswith('"')]


_HARNESS = r"""
const S = SCENARIO;
let clock = S.t0 * 1000;
Date.now = () => clock;
const nodes = {};
const make = (key) => {
  const n = { key, hidden: false, textContent: '', href: '', dataset: {}, attrs: {}, handlers: {}, disabled: false, firstChild: null,
    setAttribute(k, v) { n.attrs[k] = v; }, getAttribute(k) { return n.attrs[k] === undefined ? null : n.attrs[k]; },
    removeAttribute(k) { delete n.attrs[k]; },
    addEventListener(type, fn) { (n.handlers[type] = n.handlers[type] || []).push(fn); },
    querySelector() { return null; }, appendChild() {}, closest() { return null; } };
  return n;
};
const panels = ['registered', 'soon', 'live', 'entry_closed', 'ended', 'replay', 'cancelled', 'unavailable', 'connecting'].map((name) => {
  const n = make('panel:' + name); n.dataset.roomPanel = name; n.hidden = true; return n; });
const film = make('video'); film.paused = false; film.attrs.src = 'https://media.example/r.mp4';
film.pause = () => { film.paused = true; }; film.load = () => {};
const again = [make('again:cancelled'), make('again:unavailable')];
const some = [make('some:label'), make('some:when'), make('some:note'), again[0]];
some.forEach((n) => { n.hidden = true; });
const none = [make('none')]; none[0].hidden = true;
const give = make('give');
// THE REPLAY'S PLAYER exists only once the page has made one (the "Watch the replay" press), §26.42.
let replayFilm = null;
const roomEl = { classList: { toggle() {}, remove() {} },
  querySelector(sel) {
    if (/ video$/.test(sel)) return null;
    if (!nodes[sel]) {
      nodes[sel] = make(sel);
      if (sel === '[data-room-replay-slot]') nodes[sel].appendChild = (child) => { nodes[sel].firstChild = child; replayFilm = child; };
    }
    return nodes[sel];
  },
  querySelectorAll(sel) {
    if (sel === '[data-room-panel]') return panels;
    if (sel === 'video') return S.film ? [film] : [];
    if (sel === '[data-room-again]') return again;
    if (sel === '[data-room-next-some]') return some;
    if (sel === '[data-room-next-none]') return none;
    return [];
  } };
const eventCta = { dataset: { eventTitle: 'Disposable Webinar', eventIcs: '' },
  querySelector(sel) {
    if (sel === '[data-room]') return roomEl;
    if (sel === '.sl-event-unregister') return give;
    if (sel === '[data-room-replay-slot] video') return replayFilm;
    if (sel === '[data-room-live-slot] video') return S.liveFilm ? liveFilm : null;
    return null;
  } };
const liveFilm = make('live'); liveFilm.paused = false; liveFilm.seeking = false; liveFilm.currentTime = 0; liveFilm.dataset = {};
const listeners = {};
const windowListeners = {};
// THE BROWSER'S PARTING QUEUE (§26.48). `S.beacon`: 'ok' takes the report, 'refuse' will not queue it,
// absent means the browser has no sendBeacon at all. A queued report gets no answer, ever.
const navigator = S.beacon === undefined ? {} : { sendBeacon(url, text) {
  if (S.beacon === 'refuse') return false;
  const body = JSON.parse(text); sent.push(Object.assign(describe(body), { via: 'beacon' })); return true; } };
const document = { hidden: false, addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
  fullscreenElement: null,
  createElement: () => { const n = make('made'); n.paused = true; n.seeking = false; n.currentTime = 0;
    n.play = () => { n.paused = false; }; return n; } };
const stored = { 'slRegistrant:/published/abc': JSON.stringify({ r: 'lead_1', k: 'tok', o: S.link || '' }) };
const window = { location: { pathname: '/published/abc', href: 'https://pages.example/published/abc?o=' + (S.link || '') },
  sessionStorage: { removeItem(key) { delete stored[key]; }, getItem(key) { return stored[key] || null; } },
  slRefusedSessions: new Set(), innerHeight: 800, open() { return null; },
  addEventListener(type, fn) { (windowListeners[type] = windowListeners[type] || []).push(fn); } };
const sent = [];
let server = 'hang';
const describe = (body) => ({ at: Math.floor(clock / 1000) - S.t0, action: body.action || (body.source ? 'buy' : 'watch'), keys: Object.keys(body).sort().join(','),
    rt: body.rt, visit: body.visit, replay: Boolean(body.replay), replay_played: body.replay_played, played: body.played, position: body.position,
    offer_seen: Boolean(body.offer_seen), engagement: body.engagement || '', screen: body.screen || '' });
const fetch = (url, options) => {
  const body = JSON.parse(options.body);
  sent.push(Object.assign(describe(body), { via: options.keepalive ? 'keepalive' : 'fetch' }));
  if (server === 'fail') return Promise.reject(new Error('network'));
  if (server === 'hang') return new Promise(() => {});
  if (server === 'error') return Promise.resolve({ json: () => Promise.resolve({ message: 'Internal server error' }) });
  if (server === 'html') return Promise.resolve({ json: () => Promise.reject(new Error('not json')) });
  if (server === 'bare') return Promise.resolve({ json: () => Promise.resolve({ status: 'accepted' }) });
  if (server === 'empty') return Promise.resolve({ json: () => Promise.resolve({ status: 'accepted', room: {} }) });
  const answer = Object.assign({ now: Math.floor(clock / 1000) }, server);
  return Promise.resolve({ json: () => Promise.resolve({ status: 'accepted', room: answer }) });
};
const sessions = S.sessions;
const knownRegistrant = true;
let seatGivenBack = false;
const regParams = new URLSearchParams(S.link ? 'o=' + S.link : '');
const regStore = 'slRegistrant:/published/abc';
const regTenant = 't1', regId = 'lead_1', regKey = 'tok', regMode = 'test', regBeacon = 'https://api.example/leads';
const regCheckout = 'https://api.example/checkout';
const recordedOnly = S.recorded !== false;
const slPickSession = (list, wanted, now) => list.find((s) => s.id && s.id === wanted)
  || list.find((s) => now >= s.start && now < s.end)
  || list.filter((s) => now < s.start).sort((a, b) => a.start - b.start)[0]
  || list.slice().sort((a, b) => b.end - a.end)[0];
ISLAND
ROOM
const flush = async () => { for (let i = 0; i < 50; i += 1) await Promise.resolve(); };
const text = (sel) => (nodes[sel] ? nodes[sel].textContent : '');
(async () => {
  const out = [];
  for (const step of S.steps) {
    if (step.at !== undefined) clock = (S.t0 + step.at) * 1000;
    if (step.server !== undefined) server = step.server;
    if (step.hidden !== undefined) document.hidden = step.hidden;
    if (step.back) { document.hidden = false; (listeners.visibilitychange || []).forEach((fn) => fn()); }
    if (step.hide) { document.hidden = true; (listeners.visibilitychange || []).forEach((fn) => fn()); }
    if (step.pagehide) (windowListeners.pagehide || []).forEach((fn) => fn());
    if (step.film && replayFilm) { if (step.film === 'pause') replayFilm.paused = true; if (step.film === 'resume') replayFilm.paused = false;
      ((replayFilm.handlers[step.film === 'resume' ? 'play' : step.film]) || []).forEach((fn) => fn()); }
    if (step.beacon !== undefined) S.beacon = step.beacon;
    if (step.click === 'again') again[0].handlers.click.forEach((fn) => fn());
    if (step.click === 'replay' && nodes['[data-room-replay]']) (nodes['[data-room-replay]'].handlers.click || []).forEach((fn) => fn());
    if (step.click === 'buy' && nodes['[data-room-offer-buy]']) (nodes['[data-room-offer-buy]'].handlers.click || []).forEach((fn) => fn());
    const ticks = step.ticks || 1;
    for (let i = 0; i < ticks; i += 1) {
      if (i) clock += 1000;
      if (i && step.play && replayFilm) replayFilm.currentTime += 1;
      if (i && step.playLive) liveFilm.currentTime += 1;
      if (roomOn()) applyRoom(Math.floor(clock / 1000) + roomSkew);
      await flush();
    }
    if (roomOn()) applyRoom(Math.floor(clock / 1000) + roomSkew);
    const card = nodes['[data-room-next-card]'];
    out.push({ at: Math.floor(clock / 1000) - S.t0, on: roomOn(),
      panel: panels.filter((p) => !p.hidden).map((p) => p.dataset.roomPanel).join('+'),
      date: text('[data-room-date]'), time: text('[data-room-time]'),
      goneDate: text('[data-room-gone-date]'), goneTime: text('[data-room-gone-time]'),
      conn: text('[data-room-conn-text]'),
      next: some.every((n) => !n.hidden) ? text('[data-room-next-when]') : '', nextNone: !none[0].hidden,
      nextCard: Boolean(card && !card.hidden), againShown: !again[0].hidden, give: !give.hidden, done: roomDone,
      sent: sent.length, film: { paused: film.paused, src: film.attrs.src || '' }, href: window.location.href,
      kept: Boolean(stored[regStore]),
      // What a session may put on screen (the entry-closed tests, test_webinar_admission.py).
      replay: Boolean(nodes['[data-room-replay]'] && !nodes['[data-room-replay]'].hidden),
      offer: Boolean(nodes['[data-room-offer]'] && !nodes['[data-room-offer]'].hidden),
      entryNote: (nodes['[data-room-entry-note]'] && !nodes['[data-room-entry-note]'].hidden) ? text('[data-room-entry-note]') : '',
      asked: sent.map((s) => s.action).join(',') });
  }
  console.log(JSON.stringify({ steps: out, sent }));
})();
"""

T0 = 1_797_760_000          # the device's clock at the first step
FOUR = T0 + 7200            # "4:00": two hours away
FIVE = FOUR + HOUR
RESERVED = "We're having trouble connecting to the webinar. Your registration is still reserved."


def _page_session(session_id, start, **more):
    return {"id": session_id, "start": start, "end": start + 1200, "join_until": start + 900, "replay_until": 0,
            "date": f"date-of-{session_id}", "time": f"time-of-{session_id}", "ics": "", **more}


def _told(session_id="occ_4", start=FOUR, phase="upcoming", **more):
    return {"phase": phase, "session": {"id": session_id, "start": start, "end": start + 1200,
                                        "replay_until": 0, "zone": "America/Denver"}, **more}


NEXT_FIVE = {"id": "occ_5", "start": FIVE, "zone": "America/Denver"}


def _cancelled(**more):
    return _told(phase="cancelled", **{"next": NEXT_FIVE, **more})


GONE = {"phase": "unavailable"}
# Everything that is NOT an answer: no connection, an error page, a reply that is not JSON, a reply with
# no room in it, a reply whose room says nothing, and a request that never returns.
NOT_ANSWERS = ("fail", "error", "html", "bare", "empty", "hang")


def _host_words(epoch):
    import datetime
    import zoneinfo
    moment = datetime.datetime.fromtimestamp(epoch, zoneinfo.ZoneInfo("America/Denver"))
    return (f"{moment:%A}, {moment:%B} {moment.day}, {moment.year}", f"{moment.hour % 12 or 12}:{moment:%M} {moment:%p} MST")


@unittest.skipIf(NODE is None, "node is not installed; cannot run the emitted JavaScript")
class RoomScript(unittest.TestCase):
    BOTH = [_page_session("occ_4", FOUR), _page_session("occ_5", FIVE), _page_session("occ_6", FIVE + HOUR)]
    AFTER = BOTH[1:]             # the page as re-rendered after 4:00 was cancelled
    SESSION_PANELS = ("registered", "soon", "live", "ended", "replay")

    def run_room(self, steps, *, link="occ_4", sessions=None, **more):
        scenario = json.dumps({"t0": T0, "link": link, "sessions": self.BOTH if sessions is None else sessions,
                               "steps": steps, **more})
        source = (_HARNESS.replace("SCENARIO", f"({scenario})")
                  .replace("ISLAND", "\n".join(_island_lines()))
                  .replace("ROOM", "\n".join(webinar_room.ROOM_SCRIPT_LINES)))
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as handle:
            handle.write(source)
            path = handle.name
        try:
            result = subprocess.run([NODE, path], capture_output=True, text=True, timeout=60)
        finally:
            Path(path).unlink(missing_ok=True)
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        return json.loads(result.stdout)


class TheCancelledLinkTests(RoomScript):
    def test_the_defect_a_cancelled_sessions_link_never_shows_the_next_session(self):
        """The page no longer lists 4:00. Before: the 5:00 room, "Your spot is reserved!"."""
        out = self.run_room([{"server": "fail"}, {"server": _cancelled()}, {"at": 6, "ticks": 2}], sessions=self.AFTER)
        waiting, _asked, told = out["steps"]
        self.assertEqual(waiting["panel"], "connecting", "nothing of another session while the server is asked")
        self.assertEqual(waiting["conn"], "We're checking your registration.", "and no promise of a seat nobody has confirmed")
        self.assertEqual(waiting["date"], "")
        self.assertEqual(told["panel"], "cancelled")
        for step in out["steps"]:
            self.assertNotIn(step["panel"], self.SESSION_PANELS)
            self.assertEqual(step["date"], "", "the reserved panel's date was never written")

    def test_it_shows_the_cancelled_sessions_own_date_and_time_in_the_hosts_zone(self):
        out = self.run_room([{"server": _cancelled()}, {"at": 3}], sessions=self.AFTER)
        shown = out["steps"][-1]
        self.assertEqual((shown["goneDate"], shown["goneTime"]), _host_words(FOUR))

    def test_the_next_session_is_the_one_the_server_names(self):
        """Not the page's list: the page here lists 5:00 first, and the server says 6:00 (5:00 is full)."""
        later = {"id": "occ_6", "start": FIVE + HOUR, "zone": "America/Denver"}
        out = self.run_room([{"server": _cancelled(next=later)}, {"at": 3}], sessions=self.AFTER)
        shown = out["steps"][-1]
        self.assertEqual(shown["next"], "date-of-occ_6 at time-of-occ_6", "this page's own words for a session it lists")
        self.assertTrue(shown["againShown"])
        self.assertFalse(shown["nextNone"])
        self.assertFalse(shown["give"], "nothing to give back")

    def test_a_next_session_this_page_does_not_list_is_worded_from_the_servers_time(self):
        far = {"id": "occ_new", "start": FIVE + 5 * HOUR, "zone": "America/Denver"}
        out = self.run_room([{"server": _cancelled(next=far)}, {"at": 3}], sessions=self.AFTER)
        date, time = _host_words(FIVE + 5 * HOUR)
        self.assertEqual(out["steps"][-1]["next"], f"{date} at {time}")

    def test_the_pages_own_list_is_never_used_to_offer_one(self):
        """The server says there is none; the page still lists two. No button."""
        out = self.run_room([{"server": _cancelled(next=None)}, {"at": 3}], sessions=self.AFTER)
        shown = out["steps"][-1]
        self.assertEqual(shown["panel"], "cancelled")
        self.assertTrue(shown["nextNone"])
        self.assertFalse(shown["againShown"])
        self.assertEqual(shown["next"], "")

    def test_when_the_server_could_not_work_it_out_neither_is_said_and_it_is_asked_again(self):
        unknown = _told(phase="cancelled")
        out = self.run_room([{"server": unknown}, {"at": 3}, {"at": 70, "server": _cancelled()}, {"at": 71, "ticks": 3}],
                            sessions=self.AFTER)
        first, last = out["steps"][1], out["steps"][-1]
        self.assertEqual(first["panel"], "cancelled", "the cancellation is said at once")
        self.assertFalse(first["nextCard"])
        self.assertFalse(first["nextNone"])
        self.assertFalse(first["againShown"])
        self.assertFalse(first["done"])
        self.assertEqual(last["next"], "date-of-occ_5 at time-of-occ_5")
        self.assertTrue(last["done"])

    def test_the_panel_says_what_was_asked_and_holds_nothing_of_a_session(self):
        markup = webinar_room.render_webinar_room("Disposable Webinar")
        panel = markup[markup.index('data-room-panel="cancelled"'):markup.index('data-room-panel="unavailable"')]
        for words in ("This session has been cancelled", "Disposable Webinar", "Your cancelled session",
                      "Join us at another session", "The next available session is:", "Choose another session",
                      "Your registration is not transferred automatically. Please reserve a new seat to attend.",
                      "No other sessions are scheduled right now."):
            self.assertIn(words, panel)
        for gone in ("data-room-cal", "Join webinar", "data-room-d", "data-room-clock", "data-room-offer",
                     "data-room-live-slot", "data-room-replay", "Add to my calendar", "reserved"):
            self.assertNotIn(gone, panel)

    def test_choosing_another_session_leaves_the_credential_behind(self):
        out = self.run_room([{"server": _cancelled()}, {"at": 3}, {"click": "again"}], sessions=self.AFTER)
        before, after = out["steps"][-2], out["steps"][-1]
        self.assertTrue(before["kept"])
        self.assertFalse(after["kept"], "this tab no longer holds the registration")
        self.assertEqual(after["href"], "/published/abc", "the page, with nothing of the link on it")

    def test_after_saying_so_nothing_more_is_asked(self):
        out = self.run_room([{"server": _cancelled()}, {"at": 3}, {"at": 400, "ticks": 5}, {"at": 4000, "back": True}],
                            sessions=self.AFTER)
        self.assertTrue(out["steps"][1]["done"])
        self.assertEqual(out["steps"][1]["sent"], out["steps"][-1]["sent"])


class AnOpenWaitingRoomTests(RoomScript):
    """The tab was opened before the cancellation: its page still lists 4:00."""

    def test_it_learns_of_the_cancellation_within_a_minute_without_being_touched(self):
        out = self.run_room([{"server": _told()}, {"at": 30}, {"at": 31, "server": _cancelled()},
                             {"at": 59}, {"at": 62, "ticks": 2}])
        first, still, _change, before, after = out["steps"]
        self.assertEqual(first["panel"], "registered")
        self.assertEqual(first["date"], "date-of-occ_4")
        self.assertEqual(still["sent"], 1, "asked on opening, and not again for a minute")
        self.assertEqual(before["panel"], "registered")
        self.assertEqual(after["panel"], "cancelled")
        self.assertEqual(after["goneDate"], "date-of-occ_4", "the page's own words for the session it lists")
        self.assertEqual(after["next"], "date-of-occ_5 at time-of-occ_5")

    def test_it_asks_once_a_minute_while_it_is_on_screen(self):
        out = self.run_room([{"server": _told()}, {"at": 1, "ticks": 600}])
        asked = [row["at"] for row in out["sent"]]
        self.assertEqual(len(asked), 11)
        self.assertTrue(all(59 <= b - a <= 61 for a, b in zip(asked, asked[1:])), asked)
        self.assertEqual({row["action"] for row in out["sent"]}, {"room"}, "a question, never a watch signal")

    def test_it_asks_nothing_while_the_tab_is_hidden_and_at_once_on_coming_back(self):
        out = self.run_room([{"server": _told()}, {"at": 5, "hidden": True}, {"at": 6, "ticks": 300},
                             {"at": 400, "server": _cancelled(), "back": True}, {"at": 401}])
        self.assertEqual(out["steps"][2]["sent"], 1)
        self.assertEqual(out["steps"][3]["sent"], 2)
        self.assertEqual(out["steps"][-1]["panel"], "cancelled")

    def test_a_recording_that_is_playing_is_stopped_and_let_go(self):
        at = FOUR - T0
        out = self.run_room([{"server": _told()}, {"at": at + 30, "server": _told(phase="live")}, {"at": at + 31, "ticks": 2},
                             {"at": at + 40, "server": _cancelled()}, {"at": at + 75, "ticks": 2}], film=True)
        self.assertEqual(out["steps"][2]["panel"], "live")
        last = out["steps"][-1]
        self.assertEqual(last["panel"], "cancelled")
        self.assertEqual(last["film"], {"paused": True, "src": ""})


class TheDoorOpensOnlyOnAnAnswerTests(RoomScript):
    """At the start time (§26.22). The session screen is the server's to open, never the page's clock's,
    and never a timer's."""
    AT = FOUR - T0

    def test_it_opens_on_the_answer_that_the_session_stands(self):
        out = self.run_room([{"server": _told()}, {"at": self.AT - 2}, {"at": self.AT, "server": _told(phase="live")},
                             {"at": self.AT + 1, "ticks": 2}])
        self.assertEqual(out["steps"][-1]["panel"], "live")

    def test_a_cancellation_at_the_start_never_shows_the_session_screen(self):
        out = self.run_room([{"server": _told()}, {"at": self.AT - 2}, {"at": self.AT, "server": "fail"}, {"at": self.AT + 3},
                             {"at": self.AT + 4, "server": _cancelled()}, {"at": self.AT + 5, "ticks": 6}])
        self.assertEqual(out["steps"][-1]["panel"], "cancelled")
        self.assertNotIn("live", [step["panel"] for step in out["steps"]])

    def test_with_the_server_unreachable_it_never_opens_an_empty_room(self):
        """Before: after ten seconds the session screen opened with nothing in it."""
        for server in NOT_ANSWERS:
            with self.subTest(server):
                out = self.run_room([{"server": _told()}, {"at": self.AT - 2}, {"at": self.AT, "server": server},
                                     {"at": self.AT + 3}, {"at": self.AT + 8, "ticks": 3}, {"at": self.AT + 60, "ticks": 30},
                                     {"at": self.AT + 600, "ticks": 5}])
                panels = [step["panel"] for step in out["steps"]]
                self.assertNotIn("live", panels)
                self.assertEqual(panels[3], "soon", "the starting screen, for the first few seconds")
                self.assertEqual(panels[-3:], ["connecting"] * 3)

    def test_it_says_it_is_retrying_and_that_the_registration_is_still_reserved(self):
        out = self.run_room([{"server": _told()}, {"at": self.AT, "server": "fail"}, {"at": self.AT + 20, "ticks": 3}])
        self.assertEqual(out["steps"][-1]["conn"], RESERVED)
        self.assertTrue(out["steps"][-1]["give"], "they may still give the seat back")
        markup = webinar_room.render_webinar_room("x")
        panel = markup[markup.index('data-room-panel="connecting"'):markup.index("data-room-offer hidden")]
        for words in ("Connecting to your webinar…", "We\'re automatically retrying. Please keep this page open.",
                      "Waiting for connection"):
            self.assertIn(words, panel)
        for gone in ("data-room-live-slot", "Join webinar", "data-room-cal", "video"):
            self.assertNotIn(gone, panel)

    def test_the_retries_slow_down_and_are_bounded(self):
        out = self.run_room([{"server": _told()}, {"at": self.AT, "server": "fail"}, {"at": self.AT + 1, "ticks": 300}])
        asked = [row["at"] - self.AT for row in out["sent"] if row["at"] >= self.AT]
        gaps = [b - a for a, b in zip(asked, asked[1:])]
        self.assertTrue(all(gap <= 30 for gap in gaps), gaps)
        self.assertLess(gaps[0], 30, "sooner at first")
        self.assertTrue(all(gap == 30 for gap in gaps[3:]), gaps)
        self.assertLessEqual(len(asked), 14, "thirteen requests in five minutes, not three hundred")

    def test_one_request_at_a_time_while_it_waits(self):
        out = self.run_room([{"server": _told()}, {"at": self.AT, "server": "hang"}, {"at": self.AT + 1, "ticks": 14}])
        self.assertEqual(len([row for row in out["sent"] if row["at"] >= self.AT]), 1)

    def test_when_the_server_is_back_the_room_opens_by_itself(self):
        out = self.run_room([{"server": _told()}, {"at": self.AT, "server": "fail"}, {"at": self.AT + 1, "ticks": 60},
                             {"at": self.AT + 62, "server": _told(phase="live", recording={"src": "https://m/r.mp4"})},
                             {"at": self.AT + 63, "ticks": 35}])
        self.assertEqual(out["steps"][2]["panel"], "connecting")
        self.assertEqual(out["steps"][-1]["panel"], "live")

    def test_somebody_arriving_mid_session_waits_for_the_answer_too(self):
        out = self.run_room([{"at": self.AT + 120, "server": "fail"}, {"at": self.AT + 125, "ticks": 20},
                             {"at": self.AT + 150, "server": _told(phase="live")}, {"at": self.AT + 151, "ticks": 20}])
        self.assertEqual(out["steps"][0]["panel"], "connecting")
        self.assertEqual(out["steps"][1]["conn"], "We're having trouble connecting to the webinar.",
                         "not 'still reserved': nobody has confirmed this registration yet")
        self.assertEqual(out["steps"][-1]["panel"], "live")

    def test_once_inside_a_lost_connection_does_not_put_them_out(self):
        out = self.run_room([{"server": _told()}, {"at": self.AT + 5, "server": _told(phase="live")}, {"at": self.AT + 6, "ticks": 2},
                             {"at": self.AT + 20, "server": "fail"}, {"at": self.AT + 21, "ticks": 200}])
        self.assertEqual(out["steps"][-1]["panel"], "live")


class OnlyTheServerSaysCancelledOrUnavailableTests(RoomScript):
    def test_no_number_of_non_answers_makes_a_link_unavailable_or_cancelled(self):
        """The three-answers rule is gone: silence is not an answer however often it is repeated."""
        for server in NOT_ANSWERS:
            with self.subTest(server):
                out = self.run_room([{"server": server}, {"at": 5, "ticks": 60}, {"at": 600, "ticks": 60}, {"at": 3000, "ticks": 60}])
                for step in out["steps"]:
                    self.assertEqual(step["panel"], "registered", "the listed session, as last known")
                    self.assertFalse(step["done"])

    def test_nor_when_the_page_does_not_list_the_session(self):
        for server in NOT_ANSWERS:
            with self.subTest(server):
                out = self.run_room([{"server": server}, {"at": 5, "ticks": 60}, {"at": 600, "ticks": 60}], sessions=self.AFTER)
                for step in out["steps"]:
                    self.assertEqual(step["panel"], "connecting")
                    self.assertEqual(step["date"], "", "no other session's date was ever written")
                    self.assertFalse(step["done"])

    def test_the_last_confirmed_state_is_kept_through_failures(self):
        for server in NOT_ANSWERS:
            with self.subTest(server):
                out = self.run_room([{"server": _told()}, {"at": 5, "server": server}, {"at": 6, "ticks": 400}])
                last = out["steps"][-1]
                self.assertEqual((last["panel"], last["date"]), ("registered", "date-of-occ_4"))
                self.assertFalse(last["done"])

    def test_the_servers_unavailable_is_what_makes_a_link_unavailable(self):
        for sessions in (self.BOTH, self.AFTER):
            out = self.run_room([{"server": GONE}, {"at": 2}, {"at": 300, "ticks": 5}], sessions=sessions)
            last = out["steps"][-1]
            self.assertEqual(last["panel"], "unavailable")
            self.assertTrue(last["done"])
            self.assertFalse(last["give"])
            self.assertEqual(last["sent"], 1, "said once; nothing more is asked")

    def test_an_unknown_session_id_is_unavailable_once_the_server_says_so(self):
        out = self.run_room([{"server": "fail"}, {"at": 4, "ticks": 3}, {"at": 10, "server": GONE}, {"at": 11, "ticks": 10}],
                            link="occ_never")
        self.assertEqual(out["steps"][1]["panel"], "connecting")
        self.assertEqual(out["steps"][-1]["panel"], "unavailable")
        markup = webinar_room.render_webinar_room("x")
        panel = markup[markup.index('data-room-panel="unavailable"'):markup.index('data-room-panel="connecting"')]
        self.assertIn("This registration link is not available", panel)
        self.assertIn("data-room-again", panel)

    def test_a_registration_that_stops_being_one_is_told_so(self):
        """Confirmed earlier, then the seat is given back from another tab."""
        out = self.run_room([{"server": _told()}, {"at": 30, "server": GONE}, {"at": 62, "ticks": 2}])
        self.assertEqual(out["steps"][-1]["panel"], "unavailable")

    def test_it_recovers_and_says_cancelled_once_the_server_can_be_reached(self):
        out = self.run_room([{"server": "fail"}, {"at": 5, "ticks": 20}, {"at": 40, "server": _cancelled()},
                             {"at": 41, "ticks": 40}], sessions=self.AFTER)
        self.assertEqual(out["steps"][1]["panel"], "connecting")
        self.assertEqual(out["steps"][-1]["panel"], "cancelled")


class ALinkBelongsToItsSessionTests(RoomScript):
    def test_a_link_that_names_a_session_never_falls_back(self):
        for server in NOT_ANSWERS + (GONE,):
            with self.subTest(str(server)):
                out = self.run_room([{"server": server}, {"at": 5, "ticks": 30}, {"at": 600, "ticks": 5}], sessions=self.AFTER)
                for step in out["steps"]:
                    self.assertIn(step["panel"], ("connecting", "unavailable"))
                    self.assertEqual(step["date"], "")

    def test_the_servers_session_outranks_the_link(self):
        """A link edited to name 5:00, with a 4:00 registration's credential."""
        out = self.run_room([{"server": _told("occ_4", FOUR)}, {"at": 3}], link="occ_5")
        self.assertEqual(out["steps"][-1]["date"], "date-of-occ_4")
        out = self.run_room([{"server": _told("occ_4", FOUR, phase="cancelled", next=NEXT_FIVE)}, {"at": 3}],
                            link="occ_5", sessions=self.AFTER)
        self.assertEqual(out["steps"][-1]["panel"], "cancelled")
        self.assertEqual(out["steps"][-1]["goneDate"], _host_words(FOUR)[0])

    def test_a_session_the_page_does_not_list_is_shown_from_the_servers_times(self):
        """Not cancelled, only absent from this page: it is still theirs, and still no other."""
        out = self.run_room([{"server": _told()}, {"at": 3}], sessions=self.AFTER)
        shown = out["steps"][-1]
        self.assertEqual(shown["panel"], "registered")
        self.assertEqual(shown["date"], _host_words(FOUR)[0])

    def test_a_link_from_before_links_named_a_session_still_falls_back(self):
        out = self.run_room([{"server": "hang"}, {"at": 3}], link="")
        self.assertEqual(out["steps"][-1]["panel"], "registered")
        self.assertEqual(out["steps"][-1]["date"], "date-of-occ_4", "the next to start, as before")

    def test_but_the_server_still_decides_whose_it_is(self):
        out = self.run_room([{"server": _told("occ_5", FIVE)}, {"at": 3}], link="")
        self.assertEqual(out["steps"][-1]["date"], "date-of-occ_5")
        out = self.run_room([{"server": _told("occ_4", FOUR, phase="cancelled", next=NEXT_FIVE)}, {"at": 3}],
                            link="", sessions=self.AFTER)
        self.assertEqual(out["steps"][-1]["panel"], "cancelled")
        out = self.run_room([{"server": GONE}, {"at": 3}], link="")
        self.assertEqual(out["steps"][-1]["panel"], "unavailable")


class ALiveDeliveryWebinarIsUntouchedTests(RoomScript):
    """Out of scope (§26.22). Its room is told nothing by the server, and behaves exactly as before:
    including, still, the fallback. These hold that nothing here changed it."""

    def test_its_room_is_the_pages_list_and_the_clock_whatever_the_server_says(self):
        for server in NOT_ANSWERS + (GONE, _cancelled()):
            with self.subTest(str(server)):
                out = self.run_room([{"server": server}, {"at": 5, "ticks": 20}], recorded=False)
                self.assertEqual(out["steps"][-1]["panel"], "registered")
                self.assertEqual(out["steps"][-1]["date"], "date-of-occ_4")

    def test_it_asks_nothing_while_it_only_waits_as_before(self):
        out = self.run_room([{"server": "bare"}, {"at": 5, "ticks": 600}], recorded=False)
        self.assertEqual(out["steps"][-1]["sent"], 1)

    def test_the_known_gap_a_named_session_the_page_dropped_still_falls_back(self):
        """Recorded as open in the plan. This is the OLD behaviour, pinned so that changing it is a
        decision and not an accident."""
        out = self.run_room([{"server": "bare"}, {"at": 5, "ticks": 3}], recorded=False, sessions=self.AFTER)
        self.assertEqual(out["steps"][-1]["date"], "date-of-occ_5")

    def test_the_door_is_not_held_for_it(self):
        at = FOUR - T0
        out = self.run_room([{"server": "bare"}, {"at": at + 1, "ticks": 2}], recorded=False)
        self.assertEqual(out["steps"][-1]["panel"], "live")


class OneQuestionAtATimeTests(RoomScript):
    def test_nothing_is_sent_while_a_request_is_out(self):
        out = self.run_room([{"server": "hang"}, {"at": 1, "ticks": 14}])
        self.assertEqual(out["steps"][-1]["sent"], 1)

    def test_a_request_that_never_returns_cannot_silence_the_room(self):
        out = self.run_room([{"server": "hang"}, {"at": 1, "ticks": 40}])
        self.assertEqual(out["steps"][-1]["sent"], 3, "one, and again each time fifteen seconds have passed")

    def test_before_the_first_answer_the_retries_slow_to_once_a_minute(self):
        out = self.run_room([{"server": "fail"}, {"at": 1, "ticks": 900}])
        asked = [row["at"] for row in out["sent"]]
        gaps = [b - a for a, b in zip(asked, asked[1:])]
        self.assertEqual(gaps[:4], [4, 8, 16, 32], asked)
        self.assertTrue(all(gap == 60 for gap in gaps[4:]), gaps)

    def test_a_closed_session_is_not_asked_about_again(self):
        at = FOUR - T0 + 1200 + 5
        out = self.run_room([{"server": _told()}, {"at": at, "server": _told(phase="closed")}, {"at": at + 1, "ticks": 2},
                             {"at": at + 5, "ticks": 300}])
        self.assertEqual(out["steps"][-1]["panel"], "ended", "a finished session reads as it did")
        self.assertEqual(out["steps"][-1]["sent"], out["steps"][2]["sent"])

    def test_the_page_starts_one_timer_however_often_it_runs(self):
        source = (ROOT / "src/stripe_link/runtime/html.py").read_text()
        self.assertIn("if (!window.slEventTick) window.slEventTick = setInterval(applyEventState, knownRegistrant ? 1000 : 15000);", source)
        self.assertEqual(source.count("setInterval(applyEventState"), 1)
        script = "\n".join(webinar_room.ROOM_SCRIPT_LINES)
        self.assertNotIn("setInterval", script, "the room has no timer of its own: it is driven by the page's one")
        self.assertNotIn("setTimeout(room", script)

    def test_the_question_carries_the_credential_in_the_body_and_nothing_about_another_session(self):
        out = self.run_room([{"server": _told()}])
        self.assertEqual(out["sent"][0]["keys"], "action,attend_token,lead_id,mode,played,rt,tenant_id,visit")


class WhatDidNotChangeTests(RoomScript):
    def test_a_finished_session_and_its_replay_read_as_before(self):
        replay = [_page_session("occ_4", FOUR, replay_until=FOUR + 86_400), _page_session("occ_5", FIVE)]
        at = FOUR - T0 + 1300
        out = self.run_room([{"server": _told()}, {"at": at, "server": _told(phase="replay", recording={"src": "https://m/r.mp4"})},
                             {"at": at + 2, "ticks": 2}], sessions=replay)
        self.assertEqual(out["steps"][-1]["panel"], "ended")
        self.assertFalse(out["steps"][-1]["done"])

    def test_a_finished_session_opened_with_no_connection_still_reads_ended(self):
        at = FOUR - T0 + 1300
        out = self.run_room([{"at": at, "server": "fail"}, {"at": at + 5, "ticks": 5}])
        self.assertEqual(out["steps"][-1]["panel"], "ended")

    def test_buyer_facing_words(self):
        markup = webinar_room.render_webinar_room("x").lower()
        for word in ("upsell", "downsell", "order bump", "funnel", "postage", "host is live", "presenter"):
            self.assertNotIn(word, markup)

    def test_the_new_panels_are_the_rooms_own_markup_and_classes(self):
        markup = webinar_room.render_webinar_room("x")
        self.assertEqual(markup.count("<section"), 1)
        self.assertEqual(markup.count('class="sl-room-panel"'), 9)      # + entry closed (§26.39)
        for tag in ("<h1", "<h2", "<h3"):
            self.assertNotIn(tag, markup)

    def test_no_rule_counts_answers_any_more(self):
        source = "\n".join(webinar_room.ROOM_SCRIPT_LINES) + (ROOT / "src/stripe_link/runtime/html.py").read_text()
        self.assertNotIn("roomBare", source)
        self.assertNotIn("START_HOLD_SECONDS) + \";\"", (ROOT / "src/stripe_link/runtime/webinar_room.py").read_text())


if __name__ == "__main__":
    unittest.main()
