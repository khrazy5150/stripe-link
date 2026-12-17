"""Existing registrations and session records, brought into agreement (plans/WEBINAR_SALES.md §5.2, §23).

Since P3B a registration is one transaction: a marker (one person, one seat), the registration, and a
seat on the session's record in the mode it was made in. Registrations made before that have no marker,
and their session's record either does not exist or counts only what was added to it afterwards. This
finds each such session, in each mode, and writes what the registrations themselves say: one marker per
person and the number of people as the seat count.

**It reports, and it does not guess.** A registration that recorded no mode cannot be placed in one and
is listed as unplaced; so is one whose event is gone, or whose session neither the event nor a record
describes. None of those is written, counted or changed. A registration is never rewritten at all: its
recorded mode, its links and its credential stay exactly as they are.

**More registrations than one transaction holds.** A session is reconciled in steps, each of them safe
to repeat, and a run that dies is finished by running it again:

  1. the session's record is marked `reconciling`. From that write on, a registration for the session
     does not commit (`webinar_sales.registration_writes` expects the mark absent) and is answered "try
     again" -- so nothing can be added between the count being read and being written;
  2. the registrations are read again, now that none can arrive;
  3. the markers are written in chunks, each one only if it is not there. A marker holds no seat, so a
     chunk written twice, or half the chunks written, counts nothing twice;
  4. the count is SET (never added to) to the number of people, and the mark is lifted, in one write
     that only this run's mark can make;
  5. the registrations are read once more. Somebody who gave their seat back inside those seconds is
     found there: the marker this run wrote for them is withdrawn and the session is done again.

A run that dies between 1 and 4 leaves the mark, and a marked session takes no sign-ups until the next
run, which treats the mark as "not finished" whatever the numbers say.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Callable

from . import webinar_sales as ws
from .leads import normalize_email, registration_mode

SEED, AGREES, LEFT = "seed", "agrees", "left"
NO_MODE, NO_EVENT, NO_SESSION = "no_recorded_mode", "event_not_found", "session_not_found"
MODES = ("test", "live")
CHUNK = 25                 # far inside the 100-action limit, and small enough to lose little when killed
MAX_PASSES = 3


def is_registration(lead: Any) -> bool:
    """A registration for a session: it names an event and a session. Somebody who asked to be told
    about the next session names no session and holds no seat."""
    return bool(isinstance(lead, dict) and lead.get("event_id") and lead.get("occurrence_id"))


def holds_a_seat(lead: Any) -> bool:
    return is_registration(lead) and str(lead.get("status") or "") != "archived"


def person(lead: dict[str, Any]) -> str:
    """Who a registration is, exactly as a new registration's marker names them. A registration from
    before the normalized address was stored is read from the address it was given."""
    return str(lead.get("email_normalized") or lead.get("phone_normalized")
               or normalize_email((lead.get("fields") or {}).get("email")) or lead.get("lead_id") or "")


def people(leads: list[dict[str, Any]]) -> dict[str, str]:
    """`{person: lead_id}` among registrations still holding a seat. Somebody registered twice is one
    person, and their marker names the registration they made first."""
    found: dict[str, tuple[int, str]] = {}
    for lead in leads:
        if not holds_a_seat(lead):
            continue
        made = (int(lead.get("created_at") or 0), str(lead.get("lead_id") or ""))
        who = person(lead)
        if who and (who not in found or made < found[who]):
            found[who] = made
    return {who: made[1] for who, made in found.items()}


@dataclass
class Session:
    tenant_id: str
    mode: str
    event_id: str
    occurrence_id: str
    registrations: int = 0                  # stored registrations still holding a seat
    people: int = 0                         # distinct people among them: the true count
    recorded: bool = False                  # the session has a record in this mode
    stored: int | None = None               # the count that record holds; None when it holds none
    markers_missing: int = 0
    interrupted: bool = False               # an earlier run marked it and did not finish
    occurrence: dict[str, Any] | None = None
    action: str = LEFT
    notes: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return ws.sitting_key(self.mode, self.event_id, self.occurrence_id)

    def as_report(self) -> dict[str, Any]:
        return {"tenant_id": self.tenant_id, "mode": self.mode, "event_id": self.event_id,
                "occurrence_id": self.occurrence_id, "registrations": self.registrations,
                "people": self.people, "record": self.recorded, "stored_count": self.stored,
                "markers_missing": self.markers_missing, "interrupted": self.interrupted,
                "action": self.action, "notes": list(self.notes)}


def survey(tenant_id: str, events: list[dict[str, Any]], leads: list[dict[str, Any]],
           store: ws.SittingStore) -> dict[str, Any]:
    """What is stored for one tenant, and what each session needs. Reads only.

    Returns `{"sessions": [Session], "unplaced": [{lead_id, reason, ...}], "event_counts": [...]}`.
    `event_counts` lists hand-added sessions whose count on the EVENT document differs from the
    registrations: reported because §1-1 found that number untrustworthy, and never written (§5.2).
    """
    by_id = {str(e.get("event_id") or ""): e for e in events if isinstance(e, dict)}
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    unplaced: list[dict[str, Any]] = []
    for lead in leads:
        if not is_registration(lead):
            continue
        event_id, occurrence_id = str(lead["event_id"]), str(lead["occurrence_id"])
        mode = registration_mode(lead)
        row = {"lead_id": str(lead.get("lead_id") or ""), "event_id": event_id, "occurrence_id": occurrence_id,
               "recorded_mode": mode, "holds_a_seat": holds_a_seat(lead), "created_at": int(lead.get("created_at") or 0)}
        if not mode:
            unplaced.append({**row, "reason": NO_MODE})
        elif event_id not in by_id:
            unplaced.append({**row, "reason": NO_EVENT})
        else:
            grouped.setdefault((mode, event_id, occurrence_id), []).append(lead)

    records: dict[tuple[str, str, str], dict[str, Any]] = {}
    for event_id in by_id:
        for mode in MODES:
            for record in store.query(tenant_id, ws.event_sittings_prefix(mode, event_id)):
                if str(record.get("document_type") or "sitting") == "sitting" and record.get("occurrence_id"):
                    records[(mode, event_id, str(record["occurrence_id"]))] = record

    sessions: list[Session] = []
    for slot in sorted(set(grouped) | set(records)):
        mode, event_id, occurrence_id = slot
        record, mine = records.get(slot), grouped.get(slot, [])
        who = people(mine)
        session = Session(tenant_id, mode, event_id, occurrence_id,
                          registrations=sum(1 for lead in mine if holds_a_seat(lead)), people=len(who),
                          recorded=record is not None, stored=ws._own_seats(record),
                          interrupted=bool((record or {}).get(ws.RECONCILING) is True),
                          occurrence=ws.session_for(by_id[event_id], occurrence_id, record))
        if session.occurrence is None:
            # Neither the event nor a record says when this session is. Its registrations are listed
            # and nothing is written for it: a record needs a start, and inventing one is guessing.
            unplaced += [{"lead_id": str(lead.get("lead_id") or ""), "event_id": event_id,
                          "occurrence_id": occurrence_id, "recorded_mode": mode, "reason": NO_SESSION,
                          "holds_a_seat": holds_a_seat(lead), "created_at": int(lead.get("created_at") or 0)}
                         for lead in mine]
            continue
        session.markers_missing = sum(
            1 for name in who
            if store.get(tenant_id, ws.marker_key(mode, event_id, occurrence_id, name), table=ws.MARKERS) is None)
        if session.registrations > session.people:
            session.notes.append(f"{session.registrations} registrations are {session.people} people")
        if session.interrupted:
            session.action = SEED
            session.notes.append("an earlier run did not finish this session")
        elif not session.people and not session.stored:
            session.notes.append("no registrations: its record is left as it is")
        elif session.stored == session.people and not session.markers_missing:
            session.action = AGREES
        else:
            session.action = SEED
            if session.stored is not None and session.stored != session.people:
                session.notes.append(f"stored count {session.stored} is wrong: {session.people} registered")
        sessions.append(session)

    event_counts = []
    for event_id, event in sorted(by_id.items()):
        for row in event.get("occurrences") or []:
            if not isinstance(row, dict) or "registered_count" not in row:
                continue
            occurrence_id = str(row.get("occurrence_id") or "")
            placed = {mode: len(people(grouped.get((mode, event_id, occurrence_id), []))) for mode in MODES}
            no_mode = sum(1 for u in unplaced if u["reason"] == NO_MODE and u["holds_a_seat"]
                          and (u["event_id"], u["occurrence_id"]) == (event_id, occurrence_id))
            stored = int(row.get("registered_count") or 0)
            if stored != sum(placed.values()) + no_mode:
                event_counts.append({"event_id": event_id, "occurrence_id": occurrence_id,
                                     "count_on_event": stored, **placed, "no_recorded_mode": no_mode})
    return {"sessions": sessions, "unplaced": unplaced, "event_counts": event_counts}


def _record_write(session: Session, **changes: Any) -> ws.Write:
    """A write to the session's record that also gives it its identity if this run is creating it."""
    return replace(ws.materialize_write(session.tenant_id, session.mode, session.event_id, session.occurrence),
                   **changes)


def _write_markers(store: ws.SittingStore, session: Session, who: dict[str, str], *, now: int) -> int:
    """One marker per person, in chunks, each only where there is none. Returns how many were written."""
    written = 0
    names = sorted(who)
    for start in range(0, len(names), CHUNK):
        chunk = [ws.Write(
            ws.MARKERS, session.tenant_id,
            ws.marker_key(session.mode, session.event_id, session.occurrence_id, name),
            put={"document_type": "registration_marker", "tenant_id": session.tenant_id,
                 "stripe_mode": session.mode, "event_id": session.event_id,
                 "occurrence_id": session.occurrence_id, "lead_id": who[name], "created_at": int(now),
                 "reconciled": True},
            expect_new=True) for name in names[start:start + CHUNK]]
        while chunk:
            try:
                store.transact(chunk)
                written += len(chunk)
                break
            except ws.Conflict as conflict:           # those people already have their marker
                chunk = [write for index, write in enumerate(chunk) if index not in set(conflict.failed)]
    return written


def reconcile(store: ws.SittingStore, session: Session, read_registrations: Callable[[], list[dict[str, Any]]],
              *, run: str, now: int) -> dict[str, Any]:
    """Bring one session into agreement with its registrations (the steps in the module docstring).

    `read_registrations()` returns this session's registrations in this mode AS STORED NOW; it is asked
    more than once. Returns `{"seats", "markers_written", "markers_withdrawn", "passes", "outcome"}`,
    `outcome` being "done", or "superseded" when another run took the session over.
    """
    written = withdrawn = 0
    for attempt in range(1, MAX_PASSES + 1):
        store.transact([_record_write(session, set={ws.RECONCILING: True, "reconciling_run": run,
                                                    "reconciling_at": int(now)})])
        who = people(read_registrations())
        written += _write_markers(store, session, who, now=now)
        try:
            store.transact([_record_write(
                session, set={ws.SEATS: len(who), ws.RECONCILING: False, "reconciled_at": int(now),
                              "reconciled_run": run},
                expect_equal={"reconciling_run": run, ws.RECONCILING: True})])
        except ws.Conflict:
            return {"seats": None, "markers_written": written, "markers_withdrawn": withdrawn,
                    "passes": attempt, "outcome": "superseded"}
        # Registration is open again from here. Whoever gave their seat back while it was closed took
        # nothing off a count that was about to be overwritten -- and may have a marker from this run.
        after = people(read_registrations())
        gone = {name: lead_id for name, lead_id in who.items() if name not in after}
        for name, lead_id in gone.items():
            try:
                store.transact([ws.Write(
                    ws.MARKERS, session.tenant_id,
                    ws.marker_key(session.mode, session.event_id, session.occurrence_id, name),
                    delete=True, expect_equal={"lead_id": lead_id})])
                withdrawn += 1
            except ws.Conflict:
                pass                                   # gone already, or they have registered again
        if not gone:
            return {"seats": len(who), "markers_written": written, "markers_withdrawn": withdrawn,
                    "passes": attempt, "outcome": "done"}
    return {"seats": len(who), "markers_written": written, "markers_withdrawn": withdrawn,
            "passes": MAX_PASSES, "outcome": "unsettled"}
