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
from .event_changes import CANCEL, EXPIRE, MODES, Refusal, cancellation, notice, pending_notices
from .events import starts_at

logger = logging.getLogger(__name__)

_SETTLED = (webinar_sales.R_SENT, webinar_sales.R_FAILED, webinar_sales.R_SUPERSEDED, webinar_sales.R_WITHHELD)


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


EXPIRY_MAX_ATTEMPTS = 12       # failed passes before the sweep stops trying (three hours of sweeps)
EXPIRY_SETTLE_SECONDS = 120    # how long after the cancellation a clean pass must come to be the last


def work_expiry(store: Any, *, tenant_id: str, event: Any, occurrence_id: str, audience: list[dict[str, Any]],
                expire: Callable[[str, str, int], Any], now: int, again: bool = False,
                alert: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """Close the open Checkout Sessions of a cancelled session's registrants (§5.7 step 2), one pass.

    `expire(mode, session_id, cancelled_at)` answers `expired`; `left` for one that is no longer open
    (lapsed, or an order completed before the cancellation: never touched); or a dict describing a
    paid checkout the tenant must review (paid after the cancellation began, or `paid_at` 0 when
    Stripe does not give the time). It raises when Stripe could not be asked.

    WHAT IS KEPT, on the mode's record of the session, so a pass that fails loses nothing:
      cx_done         the checkouts already dealt with. Never asked about again.
      cx_paid         paid checkouts for the tenant to review (during the cancellation, or time unknown).
                      Nothing is refunded here or anywhere automatically.
      cx_outstanding  how many the last pass could not close; cx_attempts, how many passes failed;
      cx_state        "failed" once EXPIRY_MAX_ATTEMPTS passes have failed. The sweep then stops, the
                      screen says so, and pressing Cancel again (`again`) starts a NEW cycle: the
                      attempts count from nothing and the sweep takes it up again.
      cx_alert        "pending" from the moment a cycle is exhausted until the operator has been told
                      (`alert(facts)`), then "sent". One per exhausted cycle. While it is pending the
                      work stays owed, so a notification that could not be published is published by a
                      later sweep; once sent, no later sweep sends it again.

    Every step may be repeated: asking Stripe twice about one checkout answers `left` the second time.
    Returns `{done, expired, left, paid, failed}`. `done` is what lets the owed entry be struck: nothing
    outstanding in a pass made at least EXPIRY_SETTLE_SECONDS after the cancellation (a checkout
    opened in the instant before it is recorded on its registration a moment later, and the later
    pass is what finds it), or the attempts exhausted.
    """
    event_id = str((event or {}).get("event_id") or "")
    result = {"done": True, "expired": 0, "left": 0, "paid": 0, "failed": 0}
    for mode in MODES:
        mine = [who for who in audience if who.get("stripe_mode") == mode]
        key = webinar_sales.sitting_key(mode, event_id, occurrence_id)
        record = store.get(tenant_id, key)
        if not record:
            continue          # nobody registered in this mode: there is no checkout to close
        if str(record.get("status") or "") != "cancelled":
            result["done"] = False      # not this function's to decide; the cancellation marks it first
            continue
        gave_up = str(record.get("cx_state") or "") == "failed"
        if gave_up and not again:
            # Nothing more is asked of Stripe. All that can still be owed is telling the operator.
            if str(record.get("cx_alert") or "") == ALERT_PENDING:
                result["done"] = _tell_operator(store, alert, tenant_id, key, mode, event_id, occurrence_id,
                                                record, now) and result["done"]
            continue
        cancelled_at = int(record.get("cancelled_at") or now)
        dealt_with = set(record.get("cx_done") or [])
        closed: list[str] = []
        paid: list[dict[str, Any]] = []
        failed = 0
        for who in mine:
            for session_id in who.get("checkout_session_ids") or []:
                if session_id in dealt_with or session_id in closed:
                    continue
                try:
                    answer = expire(mode, session_id, cancelled_at)
                except Exception as exc:  # noqa: BLE001 -- kept as outstanding; the next pass asks again
                    failed += 1
                    logger.warning("checkout of cancelled session %s not closed: %s", occurrence_id,
                                   type(exc).__name__)
                    continue
                closed.append(session_id)
                if isinstance(answer, dict):
                    paid.append({**answer, "session_id": session_id, "lead_id": str(who.get("lead_id") or ""),
                                 "found_at": int(now)})
                    logger.error("a paid checkout of cancelled session %s of %s needs the tenant's review "
                                 "(registration %s; %s)", occurrence_id, event_id, who.get("lead_id"),
                                 "paid after the cancellation began" if answer.get("paid_at")
                                 else "time of payment not given by Stripe")
                result["paid" if isinstance(answer, dict) else "expired" if answer == "expired" else "left"] += 1
        result["failed"] += failed
        # An operator's retry of an exhausted cycle begins a new one.
        attempts = (0 if gave_up else int(record.get("cx_attempts") or 0)) + (1 if failed else 0)
        exhausted = bool(failed) and attempts >= EXPIRY_MAX_ATTEMPTS
        if closed or failed or int(record.get("cx_outstanding") or 0) or gave_up:
            if exhausted:
                logger.error("checkouts of cancelled session %s of %s still open after %s passes; giving up",
                             occurrence_id, event_id, attempts)
            store.transact([webinar_sales.Write(
                webinar_sales.SITTINGS, tenant_id, key,
                set={"cx_outstanding": failed, "cx_at": int(now),
                     "cx_state": "failed" if exhausted else ("open" if failed else "closed"),
                     **({"cx_attempts": attempts, "cx_alert": ""} if gave_up else {}),
                     **({"cx_alert": ALERT_PENDING} if exhausted else {})},
                add={"cx_attempts": 1} if failed and not gave_up else {},
                append={name: items for name, items in (("cx_done", closed), ("cx_paid", paid)) if items},
                expect_exists=True)])
        if exhausted:
            told = _tell_operator(store, alert, tenant_id, key, mode, event_id, occurrence_id,
                                  {"cx_outstanding": failed, "cx_attempts": attempts}, now)
            result["done"] = result["done"] and told
            continue
        if failed and gave_up:
            result["reopened"] = True          # a new cycle the sweep must be owed (the caller records it)
        settled = not failed and int(now) - cancelled_at >= EXPIRY_SETTLE_SECONDS
        result["done"] = result["done"] and settled
    return result


ALERT_PENDING, ALERT_SENT = "pending", "sent"


def _tell_operator(store: Any, alert: Callable[[dict[str, Any]], None] | None, tenant_id: str, key: str, mode: str,
                   event_id: str, occurrence_id: str, record: Any, now: int) -> bool:
    """Publish the one notification of an exhausted cycle. True once it is recorded as sent. False
    leaves `cx_alert` pending and the work owed: a caller with no way to publish (the request), or a
    publish that failed, is finished by a later sweep.

    Identifiers and counts only. No registrant, address, token, checkout id or credential is passed.
    Marked AFTER publishing, so the one duplicate possible is a crash between the two lines.
    """
    if alert is None:
        return False
    try:
        alert({"tenant_id": tenant_id, "mode": mode, "event_id": event_id, "occurrence_id": occurrence_id,
               "outstanding": int((record or {}).get("cx_outstanding") or 0),
               "attempts": int((record or {}).get("cx_attempts") or 0)})
    except Exception as exc:  # noqa: BLE001 -- stays pending
        logger.error("operator not told that checkouts of cancelled session %s of %s are still open: %s",
                     occurrence_id, event_id, type(exc).__name__)
        return False
    try:
        store.transact([webinar_sales.Write(webinar_sales.SITTINGS, tenant_id, key,
                                            set={"cx_alert": ALERT_SENT, "cx_alert_at": int(now)},
                                            expect_equal={"cx_alert": ALERT_PENDING})])
    except webinar_sales.Conflict:
        pass                                   # another sweep recorded it first
    return True


def owe_expiry(events_repo: Any, *, tenant_id: str, event_id: str, occurrence_id: str) -> None:
    """Put the session's checkouts back on the event's list of owed work: an operator's retry that did
    not close everything, after the sweep had given up and struck it."""
    stored = events_repo.get(tenant_id, event_id) or {}
    owed = list(stored.get("pending_notices") or [])
    entry = notice(EXPIRE, occurrence_id)
    if stored and entry not in owed:
        events_repo.set_fields(tenant_id, event_id, {"pending_notices": owed + [entry]})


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
                   send: Callable[[dict[str, Any], dict[str, Any], str], None], owner: str, now: int,
                   expire: Callable[[str, str, int], Any] | None = None,
                   alert: Callable[[dict[str, Any]], None] | None = None,
                   checkout_audience_for: Callable[[str], list[dict[str, Any]]] | None = None) -> dict[str, int]:
    """Work everything the event still owes -- notices, and a cancelled session's checkouts to close
    (`expire`; without it those entries simply stay owed) -- and strike the finished off its list.

    The strike is a narrow write of the one attribute, made from what is stored now, so it cannot undo
    a save. If a save puts a finished entry back, the next pass finds it settled and strikes it again.
    """
    totals = {"sent": 0, "failed": 0, "open": 0, "checkouts_failed": 0}
    finished = []
    for slot, occurrence_id in pending_notices(event):
        if slot == EXPIRE:
            if expire is None:
                continue          # stays owed, for a caller that can reach Stripe
            try:
                closing = work_expiry(store, tenant_id=tenant_id, event=event, occurrence_id=occurrence_id,
                                      audience=(checkout_audience_for or audience_for)(occurrence_id),
                                      expire=expire, now=now, alert=alert)
            except Exception as exc:  # noqa: BLE001 -- stays owed
                logger.warning("checkouts of cancelled session %s not worked: %s", occurrence_id, type(exc).__name__)
                totals["open"] += 1
                continue
            totals["checkouts_failed"] += closing["failed"]
            if closing["done"]:
                finished.append(notice(slot, occurrence_id))
            else:
                totals["open"] += 1
            continue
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
