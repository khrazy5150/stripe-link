"""What saving an event may do to sessions people are booked on (plans/WEBINAR_SALES.md §5.3, §5.4, §5.7).

An event is edited as a whole document, by an editor that read it some time ago. Three things follow.

* **A save made from an older copy is refused.** Every save carries the revision it read and is written
  only while that is still the stored one; the registration transaction checks the same number, so a
  registration commits against the event it validated or not at all.
* **A booked session is not the editor's to move or drop.** Its id, start and time zone are fixed. A
  recurring session that the new rule no longer produces is kept by its own record. A hand-added one
  cannot be removed or moved while it has registrants: stopping it is the Cancel action, which tells them.
* **A change of recording length is not silent.** It needs confirmation, and each booked registrant is
  sent a calendar update.

Pure: the caller reads the session records and writes what this returns.
"""
from __future__ import annotations

from typing import Any

from . import webinar_performance, webinar_sales
from .event_schedule import is_recurring, schedule_of, seat_limit
from .event_schedule import revision as schedule_revision
from .events import capacity, duration_seconds, ends_at, occurrences, starts_at

MODES = ("test", "live")
CANCEL = "cancel"
# Owed after a cancellation, beside its notice: the session's open checkouts are still to be closed at
# Stripe (`session_notices.work_expiry`). Listed with the notices so the same sweep finishes it.
EXPIRE = "expire"
MAX_PENDING_NOTICES = 200
# Written by the server only. An editor's copy of these is ignored: what is stored is carried forward.
SERVER_OWNED = ("cancelled_sessions", "pending_notices")


class Refusal(Exception):
    def __init__(self, code: str, message: str, *, status: int = 409, extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.code, self.message, self.status, self.extra = code, message, status, dict(extra or {})


def update_slot(revision: int) -> str:
    """The notice that a session's end time changed, named by the event revision that changed it: a
    second change is a second notice, and the revision is the calendar entry's SEQUENCE."""
    return f"update{int(revision)}"


def notice(slot: str, occurrence_id: str) -> str:
    return f"{slot}:{occurrence_id}"


def pending_notices(event: Any) -> list[tuple[str, str]]:
    """`(slot, occurrence_id)` for every notice this event still owes somebody."""
    out = []
    for entry in (event or {}).get("pending_notices") or []:
        slot, _, occurrence_id = str(entry or "").partition(":")
        if slot and occurrence_id and (slot, occurrence_id) not in out:
            out.append((slot, occurrence_id))
    return out


def booked_sessions(event: Any, sittings: dict[str, list[dict[str, Any]]], *, now: int) -> list[dict[str, Any]]:
    """Every session of this event that still matters to somebody registered for it: it holds a seat in
    some mode and its room has not closed. `sittings` is `{mode: [session records]}`.

    `{occurrence_id, session, starts_at, seats: {mode: n}, registered, frozen, cancelled, hand_added}`.
    A hand-added session registered for before sessions had records is found by the event's own count.
    """
    records: dict[str, dict[str, dict[str, Any]]] = {}
    for mode in MODES:
        for record in (sittings or {}).get(mode) or []:
            if isinstance(record, dict) and record.get("occurrence_id"):
                records.setdefault(str(record["occurrence_id"]), {})[mode] = record
    hand_added = {str(row.get("occurrence_id") or ""): row for row in occurrences(event)}
    out = []
    for occurrence_id in sorted(set(records) | set(hand_added)):
        by_mode = records.get(occurrence_id) or {}
        session = webinar_sales.session_for(event, occurrence_id, by_mode.get("test") or by_mode.get("live"))
        if session is None:
            continue
        seats = {mode: webinar_sales.seats_taken(by_mode.get(mode), session, by_mode.get(_other(mode)))
                 for mode in MODES if mode in by_mode}
        if not by_mode:
            # Booked before sessions had records: the event's count is all there is, and it has no mode.
            legacy = webinar_sales.seats_taken(None, session)
            seats = {"": legacy} if legacy else {}
        registered = sum(seats.values())
        if not registered or webinar_sales.closes_at(event, session) <= int(now):
            continue
        out.append({"occurrence_id": occurrence_id, "session": session, "starts_at": starts_at(session),
                    "seats": seats, "registered": registered,
                    "frozen": any(webinar_sales.is_frozen(record) for record in by_mode.values()),
                    "cancelled": str(session.get("status") or "") == "cancelled",
                    "hand_added": occurrence_id in hand_added})
    return sorted(out, key=lambda row: row["starts_at"])


def _other(mode: str) -> str:
    return "live" if mode == "test" else "test"


def _rule(event: Any) -> dict[str, Any]:
    return {key: value for key, value in schedule_of(event).items() if key != "revision"}


def _people(count: int) -> str:
    return "1 person is" if count == 1 else f"{count} people are"


def review(previous: Any, incoming: dict[str, Any], booked: list[dict[str, Any]], *, now: int,
           confirmed: bool = False) -> dict[str, Any]:
    """Decide a save. Returns `{"event": the document to store, "expected": the revision it replaces
    (None for a new event), "calendar_updates": [booked rows whose registrants get an update],
    "cancelled": [booked rows this save cancels]}`, or raises `Refusal`."""
    document = {key: value for key, value in incoming.items() if key not in SERVER_OWNED}
    if previous is None:
        document["revision"] = 1
        if is_recurring(document):
            document["schedule"] = {**_rule(document), "revision": 1}
        return {"event": document, "expected": None, "calendar_updates": [], "cancelled": []}

    stored = int(previous.get("revision") or 0)
    if int(incoming.get("revision") or 0) != stored:
        raise Refusal("event_changed", "This event was changed after you opened it. Reload it and make your "
                                       "change again; nothing was saved.")
    active = [row for row in booked if not row["cancelled"]]
    before = {str(row.get("occurrence_id") or ""): row for row in occurrences(previous)}
    after = {str(row.get("occurrence_id") or ""): row for row in occurrences(incoming)}

    newly_cancelled = []
    for row in active:
        if not row["hand_added"]:
            continue
        kept = after.get(row["occurrence_id"])
        if kept is None:
            raise Refusal("session_has_registrants",
                          f"{_people(row['registered'])} registered for a session you removed. Cancel that "
                          "session instead, so they are told.",
                          extra={"occurrence_id": row["occurrence_id"], "registrants": row["registered"]})
        was = before.get(row["occurrence_id"]) or {}
        if starts_at(kept) != starts_at(was) or str(kept.get("timezone") or "") != str(was.get("timezone") or ""):
            raise Refusal("session_is_booked",
                          f"{_people(row['registered'])} registered for a session you moved. A booked session "
                          "keeps its time: cancel it and add a new one instead.",
                          extra={"occurrence_id": row["occurrence_id"], "registrants": row["registered"]})
        room = capacity(kept)
        if room and any(count > room for count in row["seats"].values()):
            raise Refusal("seat_limit_below_registered",
                          f"{max(row['seats'].values())} people are already registered for a session. Its "
                          "seat limit cannot be lower than that.",
                          extra={"occurrence_id": row["occurrence_id"], "registrants": max(row["seats"].values())})
    for occurrence_id, now_row in after.items():
        # Cancelled by this save, and not yet started: its registrants are owed the news. Found from the
        # event itself, not from the session records, so people who registered before sessions had
        # records are told too. One that has already started is not announced to anybody.
        was = before.get(occurrence_id) or {}
        if str(now_row.get("status") or "scheduled") == "cancelled" and occurrence_id in before \
                and str(was.get("status") or "scheduled") != "cancelled" and starts_at(now_row) > int(now):
            newly_cancelled.append({"occurrence_id": occurrence_id, "session": now_row})
    for occurrence_id, was in before.items():
        now_row = after.get(occurrence_id)
        if now_row is not None and str(was.get("status") or "") == "cancelled" \
                and str(now_row.get("status") or "scheduled") != "cancelled":
            raise Refusal("session_cancelled", "A cancelled session cannot be reopened: the people registered "
                                               "for it were told. Add a new session instead.",
                          extra={"occurrence_id": occurrence_id})

    limit = seat_limit(incoming)
    if limit and is_recurring(incoming):
        most = max((count for row in active if not row["hand_added"] and row["starts_at"] > int(now)
                    for count in row["seats"].values()), default=0)
        if most > limit:
            raise Refusal("seat_limit_below_registered",
                          f"{most} people are already registered for a session. The seat limit cannot be "
                          "lower than that.", extra={"registrants": most})

    revision = stored + 1
    updates: list[dict[str, Any]] = []
    if duration_seconds(previous) != duration_seconds(incoming):
        gone = {row["occurrence_id"] for row in newly_cancelled}
        affected = [row for row in active
                    if row["occurrence_id"] not in gone and ends_at(previous, row["session"]) > int(now)]
        if any(row["frozen"] for row in affected):
            raise Refusal("session_frozen", "A session is about to start or is running, and what it shows is "
                                            "fixed until it is over. Change the recording length after it ends.")
        if affected and not confirmed:
            registrants = sum(row["registered"] for row in affected)
            raise Refusal("confirm_duration_change",
                          f"This changes the end time of {len(affected)} booked "
                          f"session{'' if len(affected) == 1 else 's'} with {registrants} "
                          f"registrant{'' if registrants == 1 else 's'}. Each of them will be sent a calendar update.",
                          extra={"sessions": len(affected), "registrants": registrants})
        updates = affected

    owed = [notice(slot, occurrence_id) for slot, occurrence_id in pending_notices(previous)]
    owed += [entry for row in newly_cancelled
             for entry in (notice(CANCEL, row["occurrence_id"]), notice(EXPIRE, row["occurrence_id"]))]
    owed += [notice(update_slot(revision), row["occurrence_id"]) for row in updates]
    owed = list(dict.fromkeys(owed))
    if len(owed) > MAX_PENDING_NOTICES:
        raise Refusal("too_many_changes", "Too many session changes are still being announced. Try again in a "
                                          "few minutes.")
    document["revision"] = revision
    if previous.get("cancelled_sessions"):
        document["cancelled_sessions"] = list(previous["cancelled_sessions"])
    if owed:
        document["pending_notices"] = owed
    if is_recurring(document):
        changed = _rule(document) != _rule(previous)
        document["schedule"] = {**_rule(document), "revision": schedule_revision(previous) + (1 if changed else 0) or 1}
    return {"event": document, "expected": stored, "calendar_updates": updates, "cancelled": newly_cancelled}


def deletion_refusal(event: Any, booked: list[dict[str, Any]], *, now: int) -> Refusal | None:
    """An event with people still booked on a session that has not ended cannot be deleted (§5.7)."""
    waiting = [row for row in booked if not row["cancelled"] and ends_at(event, row["session"]) > int(now)]
    if not waiting:
        return None
    registrants = sum(row["registered"] for row in waiting)
    return Refusal("event_has_booked_sessions",
                   f"{_people(registrants)} registered for {len(waiting)} session"
                   f"{'' if len(waiting) == 1 else 's'} of this event that "
                   f"{'has' if len(waiting) == 1 else 'have'} not run yet. Cancel "
                   f"{'it' if len(waiting) == 1 else 'them'} first, so they are told.",
                   extra={"sessions": len(waiting), "registrants": registrants})


def cancellation(event: dict[str, Any], session: dict[str, Any] | None, *, now: int) -> dict[str, Any] | None:
    """The event document with one session cancelled, or None when it already is. Raises `Refusal` for
    a session that does not exist or has started (a running session cannot be cancelled, §5.7)."""
    from .events import MAX_CANCELLED_SESSIONS, cancelled_sessions

    if session is None:
        raise Refusal("unknown_session", "That session was not found.", status=404)
    occurrence_id = str(session.get("occurrence_id") or "")
    owed = [notice(slot, occ) for slot, occ in pending_notices(event)]
    if str(session.get("status") or "") == "cancelled":
        return None
    if int(now) >= starts_at(session):
        raise Refusal("session_started", "A session that has started cannot be cancelled.")
    document = dict(event)
    rows = occurrences(event)
    if any(str(row.get("occurrence_id") or "") == occurrence_id for row in rows):
        document["occurrences"] = [{**row, "status": "cancelled"} if str(row.get("occurrence_id") or "") == occurrence_id
                                   else row for row in (event.get("occurrences") or [])]
    else:
        # Only sessions still to come need remembering; the list is bounded by dropping ones long over.
        kept = sorted(item for item in cancelled_sessions(event)
                      if webinar_sales.closes_at(event, {"occurrence_id": item, "starts_at": _start(item)}) > int(now))
        if len(kept) >= MAX_CANCELLED_SESSIONS:
            raise Refusal("too_many_cancelled", "Too many sessions of this event are cancelled. Change the "
                                                "schedule instead.")
        document["cancelled_sessions"] = kept + [occurrence_id]
    document["pending_notices"] = list(dict.fromkeys(
        owed + [notice(CANCEL, occurrence_id), notice(EXPIRE, occurrence_id)]))
    document["revision"] = int(event.get("revision") or 0) + 1
    return document


def _start(occurrence_id: str) -> int:
    from .event_schedule import start_of

    return start_of(occurrence_id) or 0


def read_sessions(store: Any, tenant_id: str, event: Any, *, now: int) -> dict[str, list[dict[str, Any]]]:
    """`{mode: [session records]}` for every session of the event whose room may still be open or is
    still to come. Recurring sessions in one read per mode (their ids sort by start); hand-added ones by
    id, since there are at most 24."""
    return {mode: read_mode_sessions(store, tenant_id, event, mode, now=now) for mode in MODES}


def read_mode_sessions(store: Any, tenant_id: str, event: Any, mode: str, *, now: int) -> list[dict[str, Any]]:
    """ONE mode's session records for the event: what that mode's page and that mode's dashboard count."""
    from .events import replay_days

    event_id = str((event or {}).get("event_id") or "")
    back = duration_seconds(event) + (max(replay_days(event), 1) + 1) * 86_400
    low, high = webinar_sales.session_window_keys(mode, event_id, int(now) - back, int(now) + 400 * 86_400)
    rows = [row for row in store.between(tenant_id, low, high) if row.get("occurrence_id")]
    seen = {str(row["occurrence_id"]) for row in rows}
    for occurrence in occurrences(event):
        occurrence_id = str(occurrence.get("occurrence_id") or "")
        if occurrence_id in seen or webinar_sales.closes_at(event, occurrence) <= int(now):
            continue
        record = store.get(tenant_id, webinar_sales.sitting_key(mode, event_id, occurrence_id))
        if record:
            rows.append(record)
    return rows


HISTORY_LIMIT = 100


def session_history(event: Any, listed: list[dict[str, Any]], mode_records: list[dict[str, Any]], *, mode: str,
                    now: int, limit: int = HISTORY_LIMIT) -> dict[str, Any]:
    """The event's EARLIER sessions in one mode: those with a record that `session_list` no longer shows.

    `session_list` is what is booked and coming up; it lets go of a session a day or two after its room
    closes, which is right for that list and left a tenant with no way back to a finished session's
    figures or its registrants (found in the author's P6 walkthrough, 2026-12-20). These are the same
    rows, built by the same function from the same records, most recent first.

    `mode_records` are that mode's records only, so a test session never appears in live history.
    Capped: `more` says how many older ones were left out.
    """
    shown = {str(row.get("occurrence_id") or "") for row in listed or []}
    older = [row for row in mode_records or []
             if isinstance(row, dict) and row.get("occurrence_id") and str(row["occurrence_id"]) not in shown]
    rows = [row for row in session_list(event, {mode: older}, mode=mode, now=now, upcoming=0)
            if row["booked"] and row["occurrence_id"] not in shown and row["ends_at"] <= int(now)]
    rows.sort(key=lambda row: row["starts_at"], reverse=True)
    return {"sessions": rows[:max(0, int(limit))], "more": max(0, len(rows) - max(0, int(limit)))}


def checkout_expiry_view(record: Any) -> dict[str, Any]:
    """What the management screen says about a cancelled session's checkouts: how many are still open
    at Stripe and how often closing them has failed, and any paid checkout the tenant must look at:
    paid after the cancellation began, or (`paid_at` 0) at a time Stripe does not give. Nobody refunds
    either automatically."""
    record = record if isinstance(record, dict) else {}
    paid = {str(item.get("session_id") or ""): item for item in record.get("cx_paid") or [] if isinstance(item, dict)}
    return {"outstanding": int(record.get("cx_outstanding") or 0), "attempts": int(record.get("cx_attempts") or 0),
            "gave_up": str(record.get("cx_state") or "") == "failed",
            "operator_told": str(record.get("cx_alert") or "") == "sent",
            "paid": [{"lead_id": str(item.get("lead_id") or ""), "amount_total": int(item.get("amount_total") or 0),
                      "currency": str(item.get("currency") or ""), "paid_at": int(item.get("paid_at") or 0),
                      "payment_intent": str(item.get("payment_intent") or "")} for item in paid.values()]}


def session_list(event: Any, records: dict[str, list[dict[str, Any]]], *, mode: str, now: int,
                 upcoming: int = 10) -> list[dict[str, Any]]:
    """What the management screen lists for ONE mode: the sessions booked in it that are not long over,
    and the next ones on offer. Counts are that mode's own (§22.9: never the two modes' together)."""
    from .events import (CLOSED, registration_state, session_state, upcoming_rule_occurrences)

    by_id = {str(row["occurrence_id"]): row for row in (records or {}).get(mode) or []}
    others = {str(row["occurrence_id"]): row for row in (records or {}).get(_other(mode)) or []}
    sessions: dict[str, dict[str, Any]] = {}
    for occurrence in occurrences(event) + upcoming_rule_occurrences(event, now=now, count=upcoming):
        sessions[str(occurrence.get("occurrence_id") or "")] = occurrence
    for occurrence_id, record in by_id.items():
        found = webinar_sales.session_for(event, occurrence_id, record)
        if found is not None:
            sessions[occurrence_id] = found
    out = []
    for occurrence_id, session in sessions.items():
        record = by_id.get(occurrence_id)
        if webinar_sales.closes_at(event, session) <= int(now) and not record:
            continue
        seats = webinar_sales.seats_taken(record, session, others.get(occurrence_id))
        counted = {**session, "registered_count": seats}
        state = registration_state(counted, now=now)
        figures = webinar_sales.counters(record)
        out.append({
            "occurrence_id": occurrence_id, "starts_at": starts_at(session),
            "ends_at": ends_at(event, session), "timezone": str(session.get("timezone") or ""),
            "status": "cancelled" if str(session.get("status") or "") == "cancelled" else "scheduled",
            "registration": state, "phase": session_state(event, session, now=now),
            "on_schedule": not session.get("closed") and state != CLOSED,
            "hand_added": not session.get("recurring"),
            "registered": seats, "seat_limit": capacity(session), "booked": bool(record),
            "frozen": webinar_sales.is_frozen(record),
            "buyers": sum(value for key, value in figures.items() if key.startswith("n_buyers_")),
            # The management screen's figures for this session, in this mode (§9.3, P6). None for a
            # session nobody has booked: it has no record, so there is nothing to report.
            "performance": webinar_performance.session_performance(record, registered=seats) if record else None,
            "reminders": webinar_sales.reminder_summary(record, session),
            "notices": [{"slot": slot, **{key: view[key] for key in ("state", "attempts", "recipients", "missed", "at")}}
                        for slot, view in ((slot, webinar_sales.reminder_view(record, slot))
                                           for slot, occ in pending_notices(event)
                                           if occ == occurrence_id and slot != EXPIRE)],
            "checkouts": checkout_expiry_view(record),
            "reminders_withheld": len(webinar_sales.reminders_withheld(record)),
        })
    return sorted(out, key=lambda row: row["starts_at"])
