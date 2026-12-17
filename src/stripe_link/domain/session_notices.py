"""Telling the people booked on a session that it changed: cancelled, or ending at a different time
(plans/WEBINAR_SALES.md §5.4, §5.7), and the cancellation itself.

A change is announced with the same recoverable steps a reminder uses (§5.6): a slot on each mode's
session record taken with a lease, one mark per registration once its message is accepted, three
attempts. The event lists the notices it still owes (`pending_notices`), so whoever comes next -- the
request that made the change, a repeat of it, or the 15-minute sweep -- finishes what is left and
nobody is told twice.

No SDK here: the session records, registrations, Stripe and the mailer arrive as arguments.
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from . import webinar_sales
from .event_changes import CANCEL, MODES, Refusal, cancellation, notice, pending_notices
from .events import starts_at

logger = logging.getLogger(__name__)

_SETTLED = (webinar_sales.R_SENT, webinar_sales.R_FAILED, webinar_sales.R_SUPERSEDED)


def deliver(store: Any, *, tenant_id: str, mode: str, event_id: str, occurrence: Any, sitting: Any, slot: Any,
            registrants: list[dict[str, Any]], send: Callable[[dict[str, Any]], None], owner: str,
            now: int) -> dict[str, Any] | None:
    """One attempt at one slot (a reminder or a notice) for one session in one mode.

    None when there was nothing to take: settled, held by a live lease, or just marked failed. Else
    `{state, sent, failed, reached, attempts}`; `state` is "" when the lease was lost part-way, in
    which case whoever took it finishes.
    """
    claim = webinar_sales.claim_reminder(store, tenant_id=tenant_id, mode=mode, event_id=event_id,
                                         occurrence=occurrence, sitting=sitting, lead_minutes=slot,
                                         owner=owner, now=now)
    if claim is None:
        return None
    mark = webinar_sales.reminded_field(slot)
    sent = failed = reached = 0
    common = dict(tenant_id=tenant_id, mode=mode, event_id=event_id, occurrence=occurrence, claim=claim, now=now)
    for registrant in registrants:
        if registrant.get(mark):
            reached += 1                     # an earlier attempt reached them: never twice
            continue
        try:
            send(registrant)
        except Exception as exc:  # noqa: BLE001 -- one bad address must not stop the room
            failed += 1
            logger.warning("session notice %s failed for a registrant of %s: %s", slot,
                           (occurrence or {}).get("occurrence_id"), type(exc).__name__)
            continue
        sent += 1
        reached += 1
        # After the mailer accepted it, and only while this caller still owns the lease. The one
        # duplicate this can produce is a crash between the line above and this one: one message, to
        # one person, per crash.
        if not webinar_sales.mark_reminded(store, lead_id=registrant["lead_id"], **common):
            logger.error("session notice %s: lease on %s lost mid-send; stopping", slot,
                         (occurrence or {}).get("occurrence_id"))
            return {"state": "", "sent": sent, "failed": failed, "reached": reached, "attempts": claim["attempts"]}
    state = webinar_sales.finish_reminder(store, recipients=reached, missed=failed, **common)
    return {"state": state, "sent": sent, "failed": failed, "reached": reached, "attempts": claim["attempts"]}


def mark_cancelled(store: Any, *, tenant_id: str, mode: str, event_id: str, session: Any, now: int) -> None:
    """This mode's record of the session says cancelled: from here registration and checkout refuse it
    (§5.7 step 1). Creates the record where the mode has registrants and no record yet. Repeatable."""
    occurrence_id = str((session or {}).get("occurrence_id") or "")
    identity = {key: value for key, value in
                webinar_sales._identity(tenant_id, mode, event_id, occurrence_id).items() if key != "status"}
    store.transact([webinar_sales.Write(
        webinar_sales.SITTINGS, tenant_id, webinar_sales.sitting_key(mode, event_id, occurrence_id),
        set={"status": "cancelled"},
        set_once={**identity, "starts_at": starts_at(session), "timezone": str((session or {}).get("timezone") or ""),
                  "cancelled_at": int(now)})])


def expire_checkouts(registrants: list[dict[str, Any]], expire: Callable[[str, str], str]) -> dict[str, int]:
    """Expire the open Checkout Sessions of these registrations (§5.7 step 2). `expire(mode, session_id)`
    answers `expired`, or `left` for one Stripe says is already complete or closed -- a completed order
    is never altered. Counts by answer; a call that raises is `failed` and is safe to repeat."""
    counts = {"expired": 0, "left": 0, "failed": 0}
    for registrant in registrants:
        for session_id in registrant.get("checkout_session_ids") or []:
            try:
                answer = expire(str(registrant.get("stripe_mode") or ""), session_id)
                counts["expired" if answer == "expired" else "left"] += 1
            except Exception as exc:  # noqa: BLE001 -- reported; one bad call must not stop the rest
                counts["failed"] += 1
                logger.warning("checkout of a cancelled session not expired: %s", type(exc).__name__)
    return counts


def settle(store: Any, *, tenant_id: str, event: Any, slot: str, occurrence_id: str,
           audience: list[dict[str, Any]], send: Callable[[dict[str, Any], dict[str, Any], str], None],
           owner: str, now: int) -> dict[str, Any]:
    """Work one owed notice in every mode that has registrants or a record. `send(session, registrant,
    slot)`. Returns `{done, sent, failed, session}`; `done` means no mode has anything left to try."""
    event_id = str((event or {}).get("event_id") or "")
    records = {mode: store.get(tenant_id, webinar_sales.sitting_key(mode, event_id, occurrence_id)) for mode in MODES}
    session = webinar_sales.session_for(event, occurrence_id, records.get("test") or records.get("live"))
    result = {"done": True, "sent": 0, "failed": 0, "session": session}
    if session is None:
        return result                        # nothing to describe: the entry is dropped
    for mode in MODES:
        mine = [registrant for registrant in audience if registrant.get("stripe_mode") == mode]
        if not mine and not records.get(mode):
            continue
        if slot == CANCEL and str((records.get(mode) or {}).get("status") or "") != "cancelled":
            mark_cancelled(store, tenant_id=tenant_id, mode=mode, event_id=event_id, session=session, now=now)
            records[mode] = store.get(tenant_id, webinar_sales.sitting_key(mode, event_id, occurrence_id))
        view = webinar_sales.reminder_view(records.get(mode), slot)
        if view["state"] in _SETTLED:
            continue
        if not mine:
            # A record and nobody to tell: settle it, so the entry does not wait on an empty room.
            webinar_sales.supersede_reminder(store, tenant_id=tenant_id, mode=mode, event_id=event_id,
                                             occurrence=session, sitting=records.get(mode), lead_minutes=slot, now=now)
            continue
        outcome = deliver(store, tenant_id=tenant_id, mode=mode, event_id=event_id, occurrence=session,
                          sitting=records.get(mode), slot=slot, registrants=mine,
                          send=lambda registrant: send(session, registrant, slot), owner=owner, now=now)
        if outcome is None:
            after = webinar_sales.reminder_view(
                store.get(tenant_id, webinar_sales.sitting_key(mode, event_id, occurrence_id)), slot)
            result["done"] = result["done"] and after["state"] in _SETTLED
            continue
        result["sent"] += outcome["sent"]
        result["failed"] += outcome["failed"]
        result["done"] = result["done"] and outcome["state"] in _SETTLED
    return result


def settle_pending(store: Any, events_repo: Any, *, tenant_id: str, event: dict[str, Any],
                   audience_for: Callable[[str], list[dict[str, Any]]],
                   send: Callable[[dict[str, Any], dict[str, Any], str], None], owner: str, now: int) -> dict[str, int]:
    """Work every notice the event still owes, and strike the finished ones off its list.

    The strike is a narrow write of the one attribute, made from what is stored now, so it cannot undo
    a save. If a save puts a finished entry back, the next pass finds it settled and strikes it again.
    """
    totals = {"sent": 0, "failed": 0, "open": 0}
    finished = []
    for slot, occurrence_id in pending_notices(event):
        try:
            outcome = settle(store, tenant_id=tenant_id, event=event, slot=slot, occurrence_id=occurrence_id,
                             audience=audience_for(occurrence_id), send=send, owner=owner, now=now)
        except Exception as exc:  # noqa: BLE001 -- one session must not stop the others
            logger.warning("session notice %s for %s not worked: %s", slot, occurrence_id, type(exc).__name__)
            totals["open"] += 1
            continue
        totals["sent"] += outcome["sent"]
        totals["failed"] += outcome["failed"]
        if outcome["done"]:
            finished.append(notice(slot, occurrence_id))
        else:
            totals["open"] += 1
    if finished:
        event_id = str(event.get("event_id") or "")
        stored = events_repo.get(tenant_id, event_id) or {}
        left = [entry for entry in stored.get("pending_notices") or [] if entry not in finished]
        events_repo.set_fields(tenant_id, event_id, {"pending_notices": left})
    return totals


def cancel_session(store: Any, events_repo: Any, *, tenant_id: str, event: dict[str, Any], occurrence_id: str,
                   now: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """Step 1 of a cancellation (§5.7): the event, then each mode's record, say cancelled. Returns
    `(event as stored, session)`. Repeating it on a cancelled session changes nothing and returns the
    same, so the steps after it can be run again. Raises `Refusal`."""
    event_id = str(event.get("event_id") or "")
    records = {mode: store.get(tenant_id, webinar_sales.sitting_key(mode, event_id, occurrence_id)) for mode in MODES}
    session = webinar_sales.session_for(event, occurrence_id, records.get("test") or records.get("live"))
    document = cancellation(event, session, now=now)
    if document is not None:
        # The event first: a registration in flight checks its revision and is turned away.
        if not events_repo.put_if_revision(document, expected=int(event.get("revision") or 0)):
            raise Refusal("event_changed", "This event was changed a moment ago. Reload it and try again; "
                                           "nothing was cancelled.")
        event = document
        session = {**session, "status": "cancelled"}
    for mode in MODES:
        if records.get(mode) and str(records[mode].get("status") or "") != "cancelled":
            mark_cancelled(store, tenant_id=tenant_id, mode=mode, event_id=event_id, session=session, now=now)
    return event, session
