"""A registration link belongs to ITS session, and a cancelled session says so (plans/WEBINAR_SALES.md §26.20).

The defect (author, DEV, 2026-12-20): a person registered for the 4:00 session; the session was
cancelled; the link in their confirmation opened a room for the 5:00 session that said "Your spot is
reserved!". The server was right throughout (no seat, no access, nothing recorded for 5:00). The page's
room script was not: the cancelled session is no longer on the page, and the script fell back to the
next one and never read the phase the server sent.

Two halves, both held here:

  * THE SERVER. Its room answer names the session it is about. For a cancelled session nothing is
    counted as watched and nothing is given back: the registration, its seat and its figures stay as
    they were. A credential opens its own session and no other.
  * THE PAGE. The emitted room script is RUN, against a small DOM and a scripted server: a link that
    names a session never shows another; a cancellation is shown as one, in an open room too; a
    connection that fails concludes nothing; and the room asks once a minute, one request at a time.
"""
from __future__ import annotations

import ast
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from handlers import event_reminders
from stripe_link.domain import ics, webinar_sales as ws
from stripe_link.runtime import webinar_room
from test_webinar_room_state import RECORDING, START, TENANT, TOKEN, World, _event, _lead

NODE = shutil.which("node")
ROOT = Path(__file__).resolve().parents[1]
HOUR = 3600


def _two_sessions(**overrides):
    """4:00 (o1) and 5:00 (o2), an hour each."""
    return _event(occurrences=[
        {"occurrence_id": "o1", "starts_at": START, "timezone": "America/Denver", "status": "scheduled"},
        {"occurrence_id": "o2", "starts_at": START + HOUR, "timezone": "America/Denver", "status": "scheduled"},
    ], **overrides)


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
        self.store.transact([ws.Write(ws.SITTINGS, TENANT, self.key, set={"status": "cancelled", "cancelled_at": self.now})])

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

    def test_a_session_that_no_longer_exists_has_no_room(self):
        self.leads.put(_lead(occurrence_id="o_gone"))
        self.assertEqual(self.beacon(action="room"), {"status": "accepted"})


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
        bare = {"status": "accepted"}
        for cancelled in (False, True):
            if cancelled:
                self.cancel()
            self.assertEqual(self.beacon(attend_token="tok_wrong", action="room"), bare)
            self.assertEqual(self.beacon(attend_token="tok_wrong", action="unregister"), bare)
            self.assertEqual(self.beacon(lead_id="lead_other", action="room"), bare)
        self.assertEqual(self.lead()["status"], "new")

    def test_a_registration_in_the_other_mode_is_refused_as_before(self):
        self.cancel()
        self.assertEqual(self.beacon(action="room", mode="live"), {"status": "accepted"})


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

    def test_the_sweep_sends_no_reminder_for_a_cancelled_session(self):
        self.cancel()
        self.now = START - 55 * 60            # inside the one-hour reminder's window
        sent = []
        event_reminders.sweep_event(
            self.events.get(TENANT, "ev_1"), now=self.now, leads_repo=self.leads, sittings=self.store,
            send=lambda *args, **kwargs: sent.append((args, kwargs))) if hasattr(event_reminders, "sweep_event") else None
        self.assertEqual(sent, [])
        record = self.store.get(TENANT, self.key)
        self.assertEqual([key for key in record if key.startswith("rem_") and not key.startswith("rem_cancel")], [])
        source = (ROOT / "src/handlers/event_reminders.py").read_text()
        self.assertIn('if not start or str(occurrence.get("status") or "scheduled") == "cancelled":\n            continue', source)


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
const panels = ['registered', 'soon', 'live', 'ended', 'replay', 'cancelled', 'unavailable', 'checking'].map((name) => {
  const n = make('panel:' + name); n.dataset.roomPanel = name; n.hidden = true; return n; });
const film = make('video'); film.paused = false; film.attrs.src = 'https://media.example/r.mp4'; film.pauses = 0; film.loads = 0;
film.pause = () => { film.paused = true; film.pauses += 1; }; film.load = () => { film.loads += 1; };
const again = [make('again:cancelled'), make('again:unavailable')];
const some = [make('some:label'), make('some:when'), make('some:note'), again[0]];
const none = [make('none')];
const give = make('give');
const roomEl = { classList: { toggle() {}, remove() {} },
  querySelector(sel) {
    if (/ video$/.test(sel)) return null;
    return nodes[sel] || (nodes[sel] = make(sel));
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
    return null;
  } };
const listeners = {};
const document = { hidden: false, addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
  fullscreenElement: null, createElement: () => make('made') };
const stored = { 'slRegistrant:/published/abc': JSON.stringify({ r: 'lead_1', k: 'tok', o: S.link || '' }) };
const window = { location: { pathname: '/published/abc', href: 'https://pages.example/published/abc?o=' + (S.link || '') },
  sessionStorage: { removeItem(key) { delete stored[key]; }, getItem(key) { return stored[key] || null; } },
  slRefusedSessions: new Set(), innerHeight: 800, open() { return null; } };
const sent = [];
let server = 'hang';
const fetch = (url, options) => {
  const body = JSON.parse(options.body);
  sent.push({ at: Math.floor(clock / 1000) - S.t0, action: body.action || 'watch', keys: Object.keys(body).sort().join(',') });
  if (server === 'fail') return Promise.reject(new Error('network'));
  if (server === 'hang') return new Promise(() => {});
  if (server === 'error') return Promise.resolve({ json: () => Promise.resolve({ message: 'Internal server error' }) });
  if (server === 'html') return Promise.resolve({ json: () => Promise.reject(new Error('not json')) });
  if (server === 'bare') return Promise.resolve({ json: () => Promise.resolve({ status: 'accepted' }) });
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
    if (step.click === 'again') again[0].handlers.click.forEach((fn) => fn());
    const ticks = step.ticks || 1;
    for (let i = 0; i < ticks; i += 1) {
      if (i) clock += 1000;
      if (roomOn()) applyRoom(Math.floor(clock / 1000) + roomSkew);
      await flush();
    }
    if (roomOn()) applyRoom(Math.floor(clock / 1000) + roomSkew);
    out.push({ at: Math.floor(clock / 1000) - S.t0, on: roomOn(),
      panel: panels.filter((p) => !p.hidden).map((p) => p.dataset.roomPanel).join('+'),
      date: text('[data-room-date]'), time: text('[data-room-time]'),
      goneDate: text('[data-room-gone-date]'), goneTime: text('[data-room-gone-time]'),
      next: some.every((n) => !n.hidden) ? text('[data-room-next-when]') : '', nextNone: !none[0].hidden,
      againShown: !again[0].hidden, give: !give.hidden, done: roomDone, sent: sent.length,
      film: { paused: film.paused, src: film.attrs.src || '' }, href: window.location.href,
      kept: Boolean(stored[regStore]) });
  }
  console.log(JSON.stringify({ steps: out, sent }));
})();
"""

T0 = 1_797_760_000          # the device's clock at the first step
FOUR = T0 + 7200            # "4:00": two hours away
FIVE = FOUR + HOUR


def _page_session(session_id, start, **more):
    return {"id": session_id, "start": start, "end": start + 1200, "join_until": start + 900, "replay_until": 0,
            "date": f"date-of-{session_id}", "time": f"time-of-{session_id}", "ics": "", **more}


def _told(session_id="occ_4", start=FOUR, phase="upcoming", **more):
    return {"phase": phase, "session": {"id": session_id, "start": start, "end": start + 1200,
                                        "replay_until": 0, "zone": "America/Denver"}, **more}


@unittest.skipIf(NODE is None, "node is not installed; cannot run the emitted JavaScript")
class RoomScript(unittest.TestCase):
    BOTH = [_page_session("occ_4", FOUR), _page_session("occ_5", FIVE), _page_session("occ_6", FIVE + HOUR)]
    AFTER = BOTH[1:]             # the page as re-rendered after 4:00 was cancelled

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
        out = self.run_room([{"server": "fail"}, {"server": _told(phase="cancelled")}, {"at": 6, "ticks": 2}], sessions=self.AFTER)
        waiting, _asked, told = out["steps"]
        self.assertEqual(waiting["panel"], "checking", "nothing of another session while the server is asked")
        self.assertEqual(waiting["date"], "")
        self.assertEqual(told["panel"], "cancelled")
        self.assertNotIn("occ_5", told["date"] + told["time"])
        for step in out["steps"]:
            self.assertNotIn(step["panel"], ("registered", "soon", "live", "ended", "replay"))

    def test_it_shows_the_cancelled_sessions_own_date_and_time_in_the_hosts_zone(self):
        out = self.run_room([{"server": _told(phase="cancelled")}, {"at": 3}], sessions=self.AFTER)
        shown = out["steps"][-1]
        import datetime, zoneinfo
        moment = datetime.datetime.fromtimestamp(FOUR, zoneinfo.ZoneInfo("America/Denver"))
        self.assertEqual(shown["goneDate"], f"{moment:%A}, {moment:%B} {moment.day}, {moment.year}")
        self.assertEqual(shown["goneTime"], f"{moment.hour % 12 or 12}:{moment:%M} {moment:%p} MST")

    def test_it_names_the_next_session_and_does_not_move_the_seat(self):
        out = self.run_room([{"server": _told(phase="cancelled")}, {"at": 3}], sessions=self.AFTER)
        shown = out["steps"][-1]
        self.assertEqual(shown["next"], "date-of-occ_5 at time-of-occ_5")
        self.assertTrue(shown["againShown"])
        self.assertFalse(shown["nextNone"])
        self.assertFalse(shown["give"], "nothing to give back")
        markup = webinar_room.render_webinar_room("Disposable Webinar")
        panel = markup[markup.index('data-room-panel="cancelled"'):markup.index('data-room-panel="unavailable"')]
        for words in ("This session has been cancelled", "Disposable Webinar", "Your cancelled session",
                      "Join us at another session", "The next available session is:", "Choose another session",
                      "Your registration is not transferred automatically. Please reserve a new seat to attend."):
            self.assertIn(words, panel)
        for gone in ("data-room-cal", "Join webinar", "data-room-d", "data-room-clock", "data-room-offer",
                     "data-room-live-slot", "data-room-replay", "Add to my calendar", "reserved"):
            self.assertNotIn(gone, panel)

    def test_with_no_later_session_it_says_so_and_offers_no_button(self):
        out = self.run_room([{"server": _told(phase="cancelled")}, {"at": 3}], sessions=[])
        shown = out["steps"][-1]
        self.assertEqual(shown["panel"], "cancelled")
        self.assertTrue(shown["nextNone"])
        self.assertFalse(shown["againShown"])
        self.assertEqual(shown["next"], "")

    def test_a_full_or_refused_session_is_not_offered_as_the_next_one(self):
        sessions = [_page_session("occ_5", FIVE, open=0), _page_session("occ_6", FIVE + HOUR)]
        out = self.run_room([{"server": _told(phase="cancelled")}, {"at": 3}], sessions=sessions)
        self.assertEqual(out["steps"][-1]["next"], "date-of-occ_6 at time-of-occ_6")

    def test_choosing_another_session_leaves_the_credential_behind(self):
        out = self.run_room([{"server": _told(phase="cancelled")}, {"at": 3}, {"click": "again"}], sessions=self.AFTER)
        before, after = out["steps"][-2], out["steps"][-1]
        self.assertTrue(before["kept"])
        self.assertFalse(after["kept"], "this tab no longer holds the registration")
        self.assertEqual(after["href"], "/published/abc", "the page, with nothing of the link on it")

    def test_after_saying_so_nothing_more_is_asked(self):
        out = self.run_room([{"server": _told(phase="cancelled")}, {"at": 3}, {"at": 400, "ticks": 5}, {"at": 4000, "back": True}],
                            sessions=self.AFTER)
        self.assertTrue(out["steps"][1]["done"])
        self.assertEqual(out["steps"][1]["sent"], out["steps"][-1]["sent"])


class AnOpenWaitingRoomTests(RoomScript):
    """The tab was opened before the cancellation: its page still lists 4:00."""

    def test_it_learns_of_the_cancellation_within_a_minute_without_being_touched(self):
        out = self.run_room([{"server": _told()}, {"at": 30}, {"at": 31, "server": _told(phase="cancelled")},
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
                             {"at": 400, "server": _told(phase="cancelled"), "back": True}, {"at": 401}])
        self.assertEqual(out["steps"][2]["sent"], 1)
        self.assertEqual(out["steps"][3]["sent"], 2)
        self.assertEqual(out["steps"][-1]["panel"], "cancelled")

    def test_the_door_does_not_open_before_the_server_is_asked_at_the_start(self):
        """Counting down on the page's clock alone would open a cancelled session's screen."""
        at = FOUR - T0
        out = self.run_room([{"server": _told()}, {"at": at - 2}, {"at": at, "server": "fail"}, {"at": at + 3},
                             {"at": at + 4, "server": _told(phase="cancelled")}, {"at": at + 5, "ticks": 4}])
        self.assertEqual(out["steps"][2]["panel"], "soon", "held: no screen yet")
        self.assertEqual(out["steps"][3]["panel"], "soon")
        self.assertEqual(out["steps"][-1]["panel"], "cancelled")
        self.assertNotIn("live", [step["panel"] for step in out["steps"]])

    def test_and_opens_on_the_answer_that_it_stands(self):
        at = FOUR - T0
        out = self.run_room([{"server": _told()}, {"at": at - 2}, {"at": at, "server": _told(phase="live")}, {"at": at + 1, "ticks": 2}])
        self.assertEqual(out["steps"][-1]["panel"], "live")

    def test_a_dead_connection_at_the_start_delays_the_room_ten_seconds_and_does_not_close_it(self):
        at = FOUR - T0
        out = self.run_room([{"server": _told()}, {"at": at - 2}, {"at": at, "server": "fail"}, {"at": at + 9},
                             {"at": at + 11, "ticks": 2}])
        self.assertEqual(out["steps"][3]["panel"], "soon")
        self.assertEqual(out["steps"][-1]["panel"], "live")

    def test_a_recording_that_is_playing_is_stopped_and_let_go(self):
        at = FOUR - T0
        out = self.run_room([{"server": _told()}, {"at": at + 30, "server": _told(phase="live")}, {"at": at + 31, "ticks": 2},
                             {"at": at + 40, "server": _told(phase="cancelled")}, {"at": at + 75, "ticks": 2}], film=True)
        self.assertEqual(out["steps"][2]["panel"], "live")
        last = out["steps"][-1]
        self.assertEqual(last["panel"], "cancelled")
        self.assertEqual(last["film"], {"paused": True, "src": ""})


class ALinkBelongsToItsSessionTests(RoomScript):
    def test_a_link_that_names_a_session_never_falls_back(self):
        """Whatever the server does: silent, failing, erroring, or not knowing the credential."""
        for server in ("hang", "fail", "error", "html", "bare"):
            with self.subTest(server):
                out = self.run_room([{"server": server}, {"at": 5, "ticks": 30}, {"at": 600, "ticks": 5}], sessions=self.AFTER)
                for step in out["steps"]:
                    self.assertIn(step["panel"], ("checking", "unavailable"))
                    self.assertEqual(step["date"], "", "no other session's date was ever written")

    def test_an_unknown_session_id_is_unavailable(self):
        out = self.run_room([{"server": "bare"}, {"at": 5, "ticks": 12}], link="occ_never", sessions=self.BOTH)
        last = out["steps"][-1]
        self.assertEqual(last["panel"], "unavailable")
        self.assertTrue(last["done"])
        self.assertFalse(last["give"])
        markup = webinar_room.render_webinar_room("x")
        panel = markup[markup.index('data-room-panel="unavailable"'):markup.index('data-room-panel="checking"')]
        self.assertIn("This registration link is not available", panel)
        self.assertIn("data-room-again", panel)

    def test_a_credential_the_server_does_not_know_gets_no_room_even_for_a_listed_session(self):
        """The page lists 4:00 and the link names it, but the server answers as it does to a stranger."""
        out = self.run_room([{"server": "bare"}, {"at": 5}, {"at": 6, "ticks": 12}])
        self.assertEqual(out["steps"][0]["panel"], "registered", "shown from the page until the server has spoken")
        self.assertEqual(out["steps"][-1]["panel"], "unavailable")
        self.assertEqual(out["steps"][-1]["sent"], 3, "three answers, then it stops asking")

    def test_one_or_two_bare_answers_are_not_enough(self):
        out = self.run_room([{"server": "bare"}, {"at": 5}, {"at": 6, "server": _told()}, {"at": 10, "ticks": 3}, {"at": 300, "ticks": 3}])
        self.assertEqual(out["steps"][-1]["panel"], "registered")

    def test_the_servers_session_outranks_the_link(self):
        """A link edited to name 5:00, with a 4:00 registration's credential."""
        out = self.run_room([{"server": _told("occ_4", FOUR)}, {"at": 3}], link="occ_5")
        self.assertEqual(out["steps"][-1]["date"], "date-of-occ_4")
        out = self.run_room([{"server": _told("occ_4", FOUR, phase="cancelled")}, {"at": 3}], link="occ_5", sessions=self.AFTER)
        self.assertEqual(out["steps"][-1]["panel"], "cancelled")
        self.assertEqual(out["steps"][-1]["next"], "date-of-occ_5 at time-of-occ_5")

    def test_a_session_the_page_does_not_list_is_shown_from_the_servers_times(self):
        """Not cancelled, only absent from this page: it is still theirs, and still no other."""
        out = self.run_room([{"server": _told()}, {"at": 3}], sessions=self.AFTER)
        shown = out["steps"][-1]
        self.assertEqual(shown["panel"], "registered")
        self.assertNotIn("occ_5", shown["date"])
        self.assertIn("2026", shown["date"])

    def test_a_link_from_before_links_named_a_session_still_falls_back(self):
        out = self.run_room([{"server": "hang"}, {"at": 3}], link="", recorded=False)
        self.assertEqual(out["steps"][-1]["panel"], "registered")
        self.assertEqual(out["steps"][-1]["date"], "date-of-occ_4", "the next to start, as before")

    def test_but_the_server_still_decides_whose_it_is(self):
        out = self.run_room([{"server": _told("occ_5", FIVE)}, {"at": 3}], link="")
        self.assertEqual(out["steps"][-1]["date"], "date-of-occ_5")
        out = self.run_room([{"server": _told("occ_4", FOUR, phase="cancelled")}, {"at": 3}], link="", sessions=self.AFTER)
        self.assertEqual(out["steps"][-1]["panel"], "cancelled")

    def test_a_live_delivery_webinar_keeps_its_room_without_any_answer(self):
        out = self.run_room([{"server": "bare"}, {"at": 5, "ticks": 20}], recorded=False)
        self.assertEqual(out["steps"][-1]["panel"], "registered")
        out = self.run_room([{"server": "bare"}, {"at": 5, "ticks": 3}], recorded=False, sessions=self.AFTER)
        self.assertEqual(out["steps"][-1]["panel"], "unavailable")


class ABadConnectionConcludesNothingTests(RoomScript):
    def test_failures_never_cancel_and_never_make_a_link_unavailable(self):
        for server in ("fail", "error", "html", "hang"):
            with self.subTest(server):
                out = self.run_room([{"server": _told()}, {"at": 5, "server": server}, {"at": 6, "ticks": 400}])
                last = out["steps"][-1]
                self.assertEqual(last["panel"], "registered")
                self.assertEqual(last["date"], "date-of-occ_4")
                self.assertFalse(last["done"])

    def test_a_failure_before_the_first_answer_keeps_the_listed_session_and_keeps_asking(self):
        out = self.run_room([{"server": "fail"}, {"at": 1, "ticks": 200}, {"at": 300, "server": _told()}, {"at": 360, "ticks": 3}])
        self.assertEqual(out["steps"][1]["panel"], "registered")
        self.assertGreater(out["steps"][1]["sent"], 3)
        self.assertEqual(out["steps"][-1]["panel"], "registered")

    def test_it_recovers_and_says_cancelled_once_the_server_can_be_reached(self):
        out = self.run_room([{"server": "fail"}, {"at": 5, "ticks": 20}, {"at": 40, "server": _told(phase="cancelled")},
                             {"at": 41, "ticks": 8}], sessions=self.AFTER)
        self.assertEqual(out["steps"][1]["panel"], "checking")
        self.assertEqual(out["steps"][-1]["panel"], "cancelled")


class OneQuestionAtATimeTests(RoomScript):
    def test_nothing_is_sent_while_a_request_is_out(self):
        out = self.run_room([{"server": "hang"}, {"at": 1, "ticks": 14}])
        self.assertEqual(out["steps"][-1]["sent"], 1)

    def test_a_request_that_never_returns_cannot_silence_the_room(self):
        out = self.run_room([{"server": "hang"}, {"at": 1, "ticks": 40}])
        self.assertEqual(out["steps"][-1]["sent"], 3, "one, and again each time fifteen seconds have passed")

    def test_the_first_answer_is_chased_then_the_pace_drops(self):
        out = self.run_room([{"server": "fail"}, {"at": 1, "ticks": 600}])
        asked = [row["at"] for row in out["sent"]]
        self.assertLessEqual(len(asked), 12 + 10)
        self.assertTrue(all(b - a >= 59 for a, b in zip(asked[12:], asked[13:])), asked)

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
        self.assertEqual(out["sent"][0]["keys"], "action,attend_token,lead_id,mode,played,tenant_id")


class WhatDidNotChangeTests(RoomScript):
    def test_a_finished_session_and_its_replay_read_as_before(self):
        replay = [_page_session("occ_4", FOUR, replay_until=FOUR + 86_400), _page_session("occ_5", FIVE)]
        at = FOUR - T0 + 1300
        out = self.run_room([{"server": _told()}, {"at": at, "server": _told(phase="replay", recording={"src": "https://m/r.mp4"})},
                             {"at": at + 2, "ticks": 2}], sessions=replay)
        self.assertEqual(out["steps"][-1]["panel"], "ended")
        self.assertFalse(out["steps"][-1]["done"])

    def test_buyer_facing_words(self):
        markup = webinar_room.render_webinar_room("x").lower()
        for word in ("upsell", "downsell", "order bump", "funnel", "postage", "host is live", "presenter"):
            self.assertNotIn(word, markup)

    def test_the_new_panels_are_the_rooms_own_markup_and_classes(self):
        markup = webinar_room.render_webinar_room("x")
        self.assertEqual(markup.count("<section"), 1)
        self.assertEqual(markup.count('class="sl-room-panel"'), 8)
        self.assertNotIn("<h1", markup)
        self.assertNotIn("<h2", markup)
        self.assertNotIn("<h3", markup)


if __name__ == "__main__":
    unittest.main()
