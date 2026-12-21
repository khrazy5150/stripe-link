"""Lead capture API.

- POST /leads is PUBLIC (anonymous visitor on a published landing page). Tenant/offer are resolved
  server-side from the payload IDs, never from a client-supplied key. Protected by a honeypot + payload
  caps (rate limiting is a documented follow-up, plans/LEAD_CAPTURE.md §8).
- GET/PATCH paths are tenant-scoped like every other authenticated dashboard handler.

See plans/LEAD_CAPTURE.md.
"""
import json
import logging
import os
import secrets
import time
from typing import Callable

from stripe_link.common import (
    error_response,
    header_value,
    json_response,
    parse_json_body,
    path_params,
    query_params,
    resolve_stripe_mode,
    tenant_id_from_event,
)
from stripe_link.domain.documents import DocumentValidationError, validate_lead_submission
from stripe_link.domain import webinar_sales
from stripe_link.domain.events import CANCELLED, CLOSED, DELIVERY_AUTO, FULL, PASSED
from stripe_link.domain.events import delivery as event_delivery
from stripe_link.domain.opportunities import STAGE_LANDING, stage_opportunities
from stripe_link.entitlement_gate import require_capability
from stripe_link.domain.page_views import identifier_slug
from stripe_link.domain.leads import (
    registration_refusal,
    attendance_token,
    record_attendance,
    write_lead_fields,
    LeadValidationError,
    build_consent,
    build_lead_submission,
    is_spam,
    lead_capture_fields,
    lead_id_for,
    lead_notification,
    registration_mode,
    validate_and_extract_fields,
)
from stripe_link.repositories.documents import (
    RepositoryError,
    events_repository,
    leads_repository,
    notifications_repository,
    offers_repository,
    products_repository,
)


logger = logging.getLogger(__name__)


# What a visitor is told, per refusal state. The domain returns a STATE; the sentence belongs here.
_REGISTRATION_REFUSALS = {
    PASSED: "That session has already started.",
    FULL: "This session is full.",
    CANCELLED: "That session was cancelled.",
    CLOSED: "That session is no longer taking registrations.",
    "unknown": "That session is no longer available.",
}


def handler(
    event,
    context,
    *,
    leads_repo=None,
    offers_repo=None,
    products_repo=None,
    notifications_repo=None,
    events_repo=None,
    now_fn: Callable[[], int] = lambda: int(time.time()),
    tenant_repo=None,
    sittings=None,
    served_mode=None,
    page_in=None,
):
    method = (event or {}).get("httpMethod", "").upper()
    if method == "OPTIONS":
        return json_response({})
    # Leads are mode-agnostic CRM records; the offer/product context they capture is read in the request's mode.
    mode = resolve_stripe_mode(event)
    leads_repo = leads_repo or leads_repository()
    if method == "POST":
        # ONE PUBLIC ENDPOINT, TWO SHAPES. A webinar attendance beacon is a POST from a published page by
        # somebody who is not signed in -- the same trust properties the ingest below already has, and the
        # same table. A route of its own would be a second copy of those decisions plus CloudFormation
        # transform budget, which this stack has spent real time recovering before (plans/WEBINAR.md §13).
        #
        # Routed on the payload rather than the path for that reason. It differs from ingest in the way
        # that matters: ingest is anonymous and this names a registrant, which is what the token is for.
        if _is_attendance_beacon(event):
            return registrant_action(
                event, leads_repo=leads_repo,
                events_repo=events_repo or events_repository(), now=now_fn(),
                sittings=sittings, offers_repo=offers_repo, products_repo=products_repo)
        return ingest_lead(
            event,
            leads_repo=leads_repo,
            offers_repo=offers_repo or offers_repository(mode=mode),
            products_repo=products_repo or products_repository(mode=mode),
            notifications_repo=notifications_repo,
            events_repo=events_repo,
            now=now_fn(),
            mode=mode,
            sittings=sittings,
            served_mode=served_mode,
            page_in=page_in,
        )
    # Tenant-side lead access requires the `lead_capture` plan capability. The public POST ingest above stays open
    # (buyers never see a plan gate); an unentitled tenant simply can't view/manage leads.
    if method in {"GET", "PATCH"}:
        gate = require_capability(event, "lead_capture", tenant_repo)
        if gate is not None:
            return gate
    if method == "GET":
        lead_id = path_params(event).get("lead_id")
        if lead_id:
            return get_lead(event, leads_repo, lead_id)
        return list_leads(event, leads_repo)
    if method == "PATCH":
        lead_id = path_params(event).get("lead_id")
        if not lead_id:
            return error_response("lead_id is required.", code="missing_lead")
        return update_lead_status(event, leads_repo, lead_id, now_fn())
    return error_response(f"Unsupported method '{method}'.", status_code=405, code="method_not_allowed")


def _is_attendance_beacon(event) -> bool:
    """True when this POST is a watch beacon rather than a registration. Parsed defensively: a malformed
    body is not an attendance beacon, and `ingest_lead` below will produce the proper error for it."""
    try:
        payload = parse_json_body(event)
    except ValueError:
        return False
    return isinstance(payload, dict) and bool(payload.get("attend_token"))


def registrant_action(event, *, leads_repo, events_repo=None, now, sittings=None, offers_repo=None,
                      products_repo=None):
    """What an IDENTIFIED registrant may do without an account: send a watch beacon, or give the seat back
    (plans/AUTO_WEBINAR.md P4, plans/WEBINAR.md §12).

    Both prove the same `attend_token` on the same public POST, so the verification lives in one place
    rather than being written twice and drifting. `action: "unregister"` is the only thing that is not a
    beacon; everything else is one.

    **Always 202, whatever happens.** An unknown registration and a wrong token get the same bare answer,
    so this cannot be used to discover which registrations exist or to probe whether a cancellation took.
    It is also the cheapest answer for something fired every thirty seconds.

    **A proven registrant of a prerecorded webinar is also told the state of their room**
    (plans/WEBINAR_SALES.md §7.1): whether their session is running, the recording's address while it or
    its replay is open, the offer once the session has started, and whether they have bought it. That is
    the only place the recording's address is given out -- it is no longer on the page -- and it does not
    weaken the paragraph above: holding the token is what was already being proven, and a caller without
    it still learns nothing.

    The token is compared with `secrets.compare_digest`. Timing on a string compare is a thin channel, but
    what it guards is a stranger's registration record and constant-time costs nothing.
    """
    accepted = json_response({"status": "accepted"}, status_code=202)
    try:
        payload = parse_json_body(event)
    except ValueError:
        return accepted
    # THE SERVER SAYS SO WHEN A LINK IS NOT A REGISTRATION IT CAN SHOW (plans/WEBINAR_SALES.md §26.22).
    # A room used to have to GUESS that from silence, and silence is also what a failed request looks
    # like. So anything that asks about a room -- everything except giving a seat back -- is told
    # `unavailable` when the credential is not an active registration: unknown, wrong, another mode's,
    # a seat already given back, or a session that no longer exists. ONE answer for all of them, so it
    # still cannot be used to find out which registrations exist, or which of those reasons applied.
    # Giving a seat back keeps the bare answer it always had. A FAILURE here is never this answer: it
    # stays bare, and the room reads bare as "not known yet", keeps what it last knew and asks again.
    unavailable = accepted if str(payload.get("action") or "") == "unregister" else json_response(
        {"status": "accepted", "room": webinar_sales.room_unavailable(now=int(now))}, status_code=202)
    tenant_id = identifier_slug(payload.get("tenant_id"))
    lead_id = identifier_slug(payload.get("lead_id"))
    token = str(payload.get("attend_token") or "")
    if not tenant_id or not lead_id or not token:
        return unavailable
    try:
        position = max(0, int(payload.get("position") or 0))
    except (TypeError, ValueError):
        position = 0
    try:
        lead = leads_repo.get(tenant_id, lead_id)
        if not lead:
            return unavailable
        expected = attendance_token(lead)
        if not expected or not secrets.compare_digest(expected, token):
            return unavailable
        # THE PAGE SAYS WHICH MODE IT WAS PUBLISHED IN, and a registration acts only from a page of the
        # mode it recorded. Everything below already reads and writes in the registration's own mode and
        # no other; this is what stops a registration made in one mode from being USED on the other
        # mode's page -- its room opened, its seat given back, its watching counted (§22.14). The same
        # bare answer as a wrong token.
        # A registration that recorded NO mode has no other mode's page: it gets no room below, and may
        # still be marked as gone.
        claimed, recorded = str(payload.get("mode") or "").strip().lower(), registration_mode(lead)
        if claimed and recorded and claimed != recorded:
            print(json.dumps({"registrant_action_refused": {"tenant_id": tenant_id, "lead_id": lead_id,
                                                            "reason": "mode_mismatch", "page": claimed}}))
            return unavailable
        # THE REGISTRATION'S OWN SESSION, read once, before anything is done with the credential. A
        # session that was CANCELLED is history (plans/WEBINAR_SALES.md §26.20): its registration, its
        # seat and its figures stay exactly as they were when it was cancelled. So for it nothing is
        # given back and nothing is counted as watched; the room below is still told, so the page can say
        # it was cancelled. When the session cannot be read the registration is treated as before.
        unread = False
        try:
            session = _registration_session(lead, events_repo=events_repo, sittings=sittings)
        except Exception as exc:  # noqa: BLE001 - not knowing must not stop someone leaving
            print(f"session of {lead_id} not read: {type(exc).__name__}: {exc}")
            session, unread = None, True
        # A prerecorded webinar's registration whose session cannot be found (it no longer exists, or the
        # registration recorded no mode) has no room, and that is said. `_GONE` is not a session.
        gone, session = session is _GONE, (None if session is _GONE else session)
        called_off = bool(session) and webinar_sales.registration_cancelled(
            session["event"], session["occurrence"], now=int(now))
        if str(payload.get("action") or "") == "unregister":
            if called_off:
                print(json.dumps({"registrant_action_refused": {"tenant_id": tenant_id, "lead_id": lead_id,
                                                                "reason": "session_cancelled", "action": "unregister"}}))
                return accepted
            return _unregister(lead, leads_repo=leads_repo, events_repo=events_repo, now=int(now),
                               sittings=sittings)
        if str(lead.get("status") or "") == "archived":
            return unavailable   # the seat was given back: nothing to count, nothing to show
        if gone:
            return unavailable
        # `action: "room"` asks what to show and is not evidence of watching anything.
        # ...and neither is anything sent by a registration that is shut out of its running session
        # (§26.39): it has no recording to be watching.
        shut = bool(session) and webinar_sales.entry_closed(lead, session["event"], session["occurrence"],
                                                            now=int(now))
        if str(payload.get("action") or "") != "room" and not called_off and not shut:
            # Time in the room stops at the session's end, by the server's clock (§26.52). An event with
            # no scheduled session has no such end and is counted as it always was.
            until = None
            if session:
                from stripe_link.domain.events import ends_at
                until = ends_at(session["event"], session["occurrence"]) or None
            watched = record_attendance(lead, position=position, now=int(now), until=until)
            if watched is not lead:
                write_lead_fields(leads_repo, lead, {"attendance": watched["attendance"],
                                                     "updated_at": watched["updated_at"]})
    except Exception as exc:  # noqa: BLE001 - a viewer must never see a failure here
        print(f"registrant action not recorded for {lead_id}: {type(exc).__name__}: {exc}")
        return accepted
    try:
        room = None if unread else _room_reply(lead, payload, position=position, session=session,
                                               offers_repo=offers_repo, products_repo=products_repo, now=int(now),
                                               reread=leads_repo.get)
    except Exception as exc:  # noqa: BLE001 - the beacon was recorded; the room keeps what it last knew
        print(f"room state not built for {lead_id}: {type(exc).__name__}: {exc}")
        room = None
    if room is None:
        return accepted
    return json_response({"status": "accepted", "room": room}, status_code=202)


_GONE = object()     # a prerecorded webinar's registration with no session to show


def _registration_session(lead, *, events_repo, sittings):
    """The session a registration of a prerecorded webinar is for: `{event, occurrence, sitting, sittings,
    mode}`. Always the REGISTRATION's own session, by the id it recorded: nothing a request says can
    point it at another one.

    None when this is not a prerecorded webinar's registration at all (a live-delivery event, a lead that
    is not for an event): such a registration has no room and is answered as it always was. `_GONE` when
    it IS a prerecorded webinar's and there is still nothing to show: the session no longer exists, or
    the registration recorded no mode."""
    tenant_id = str(lead.get("tenant_id") or "")
    event_id = str(lead.get("event_id") or "")
    occurrence_id = str(lead.get("occurrence_id") or "")
    mode = str(lead.get("stripe_mode") or "").strip().lower()
    if not (event_id and events_repo):
        return None
    scheduled = events_repo.get(tenant_id, event_id)
    if not scheduled or event_delivery(scheduled) != DELIVERY_AUTO:
        return None
    if not occurrence_id or mode not in ("test", "live"):
        return _GONE
    if sittings is None:
        from stripe_link.repositories.sittings import sitting_store
        sittings = sitting_store()
    sitting = sittings.get(tenant_id, webinar_sales.sitting_key(mode, event_id, occurrence_id))
    # From the event, or -- for a session booked under an earlier schedule -- from its own record (§5.3).
    occurrence = webinar_sales.session_for(scheduled, occurrence_id, sitting)
    if not occurrence:
        return _GONE
    return {"event": scheduled, "occurrence": occurrence, "sitting": sitting, "sittings": sittings, "mode": mode}


NEXT_SESSION_CANDIDATES = 8      # how many upcoming sessions are tried before answering "none"


def _next_session(session, *, tenant_id, now):
    """The next session somebody could REGISTER for right now, in the registration's own mode, or None.

    The server's answer, by the rule that decides a registration (`_decide`): the event's current
    schedule, its cancellations, whether it is still published, and the seats taken in this mode. Never
    the cancelled session itself. Read from this tenant's event and this mode's records only."""
    scheduled, own = session["event"], str(session["occurrence"].get("occurrence_id") or "")
    from stripe_link.domain.events import open_occurrences, starts_at
    tried = 0
    for candidate in open_occurrences(scheduled, now=now):
        candidate_id = str(candidate.get("occurrence_id") or "")
        if not candidate_id or candidate_id == own or starts_at(candidate) <= int(now):
            continue
        if tried >= NEXT_SESSION_CANDIDATES:
            break
        tried += 1
        ok, reason, found = _decide(session["sittings"], scheduled, tenant_id, session["mode"], candidate_id, now)
        if ok and reason == "open" and found:
            return {"id": candidate_id, "start": starts_at(found), "zone": str(found.get("timezone") or "")}
    return None


def _room_reply(lead, payload, *, position, session, offers_repo, products_repo, now, reread):
    """The room state for one PROVEN registrant, or None when this registration has no room.

    Freezes the session first if nothing has yet (§14.2: nothing is disclosed from an unfrozen session),
    then LETS THE REGISTRATION IN to its running session if it may be (§26.39), then counts whatever
    funnel stage this call is the first evidence of, then answers. Counting is best-effort and after the
    freeze; the answer never waits on it.

    Admission is NOT best-effort. It is recorded, or confirmed from what is stored, before the answer is
    built, and the answer is built from the registration as it then stands. If it can be neither written
    nor read this raises, and the caller answers with no room at all: the page keeps what it last knew
    and asks again. `reread(tenant_id, lead_id)` reads the stored registration.
    """
    if not session:
        return None
    tenant_id = str(lead.get("tenant_id") or "")
    event_id = str(lead.get("event_id") or "")
    occurrence_id = str(lead.get("occurrence_id") or "")
    scheduled, occurrence, sitting = session["event"], session["occurrence"], session["sitting"]
    sittings, mode = session["sittings"], session["mode"]
    if not webinar_sales.is_frozen(sitting) and webinar_sales.due_for_freezing(scheduled, occurrence, now=now):
        sitting = webinar_sales.freeze_session(
            sittings, tenant_id=tenant_id, mode=mode, event=scheduled, occurrence=occurrence,
            offers_repo=offers_repo or offers_repository(mode=mode),
            products_repo=products_repo or products_repository(mode=mode), now=now)
    lead = webinar_sales.admit(sittings, lead, scheduled, occurrence, now=now, reread=reread)
    try:
        played = max(0, int(payload.get("played") or 0))
    except (TypeError, ValueError):
        played = 0
    # A request that only asks what to show is not evidence of watching anything (§17.10).
    playing = str(payload.get("action") or "") != "room"
    # WHAT THE PAGE SAYS ABOUT ITSELF (§26.42): which runtime it is, whether the viewer has ENTERED THE
    # REPLAY (pressed the control; the replay player exists), and the seconds the replay player advanced
    # since. A page that says none of it is an older one. All of it is the browser's word.
    runtime = _whole(payload.get("rt"))
    in_replay = bool(payload.get("replay")) and runtime >= webinar_sales.RUNTIME_VERSION
    replay_played = _whole(payload.get("replay_played"))
    # ...and whether it is showing THE ENDED SCREEN (§26.53). A statement about a screen and nothing more:
    # it is evidence for one stage, weighed in `beacon_flags` against this server's clock. It opens no
    # recording, no offer and no checkout -- `room_state` below never sees it.
    ended_screen = (str(payload.get("screen") or "") == "ended" and not playing
                    and runtime >= webinar_sales.RUNTIME_VERSION)
    admitted = webinar_sales.is_admitted(lead, occurrence)
    try:
        lead = _measure_playback(lead, payload, sittings=sittings, scheduled=scheduled, occurrence=occurrence,
                                 position=position, played=played, replay_played=replay_played, playing=playing,
                                 in_replay=in_replay, admitted=admitted, runtime=runtime, now=now, reread=reread)
    except Exception as exc:  # noqa: BLE001 - a measurement must not cost a viewer their room
        logger.warning("playback not measured for event %s: %s", event_id, type(exc).__name__)
    for flag in webinar_sales.beacon_flags(scheduled, occurrence, sitting, position=position,
                                           offer_seen=bool(payload.get("offer_seen")), now=now,
                                           playing=playing, played=played, admitted=admitted,
                                           replay=in_replay, replay_played=replay_played, runtime=runtime,
                                           ended_screen=ended_screen):
        if lead.get(f"funnel_{flag}"):
            continue
        try:
            webinar_sales.count_once(sittings, tenant_id=tenant_id, mode=mode, event_id=event_id,
                                     occurrence_id=occurrence_id, lead_id=str(lead.get("lead_id") or ""),
                                     flag=flag, now=now)
        except Exception as exc:  # noqa: BLE001 - a statistic must not cost a viewer their room
            logger.warning("funnel stage %s not counted for event %s: %s", flag, event_id, type(exc).__name__)
    room = webinar_sales.room_state(scheduled, occurrence, sitting, lead, now=now)
    if room.get("phase") == webinar_sales.PHASE_CANCELLED:
        # Where they could register instead. `next` is null when there is nowhere; it is LEFT OUT when
        # that could not be worked out, and the room then says neither and asks again.
        try:
            room["next"] = _next_session({**session, "sitting": sitting}, tenant_id=tenant_id, now=now)
        except Exception as exc:  # noqa: BLE001 - the cancellation is still said
            logger.warning("next session of %s not found: %s", event_id, type(exc).__name__)
    return room


def _whole(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _measure_playback(lead, payload, *, sittings, scheduled, occurrence, position, played, replay_played,
                      playing, in_replay, admitted, runtime, now, reread):
    """Record the seconds this visit says the recording really advanced (§26.42, §26.48): during the
    session for a registration that was let in, on its watch beacon; in the replay only after the viewer
    entered it. Nothing is measured for an older page (it names no visit).

    A LAST COUNT MAY ARRIVE A LITTLE LATE (`PLAYBACK_REPORT_GRACE_SECONDS`): the seconds played just before
    a session ended, or just before the replay closed, come on the page's next request. They are taken
    only from a registration that already had the right to be counted -- let in to the session; already
    in the replay -- only when they are more than is stored, and under the same bounds, which stop at the
    session's end and at the replay's close. Nothing but the number is taken: no stage is counted from it.

    THE AGGREGATE BOUND is what no registration can exceed whatever its tabs report: for the session, its
    own length and the time since the registration was let in; for the replay, the time since it entered.
    """
    from stripe_link.domain.events import ends_at, replay_until, starts_at
    from stripe_link.domain.leads import LIVE_PLAYBACK, PLAYBACK_VISIT_SLACK_SECONDS, REPLAY_PLAYBACK

    visit = payload.get("visit")
    if runtime < webinar_sales.RUNTIME_VERSION or not visit:
        return lead
    grace = webinar_sales.PLAYBACK_REPORT_GRACE_SECONDS
    phase = webinar_sales.session_phase(scheduled, occurrence, now=now)
    start, end = starts_at(occurrence), ends_at(scheduled, occurrence)
    live_now = phase == webinar_sales.PHASE_LIVE and playing
    live_late = (phase in (webinar_sales.PHASE_REPLAY, webinar_sales.PHASE_ENDED, webinar_sales.PHASE_CLOSED)
                 and bool(end) and end <= int(now) <= end + grace and played > 0)
    if admitted and (live_now or live_late):
        entered = max(start, int(lead.get(webinar_sales.ADMITTED_AT) or start))
        bound = min(end - start, max(0, min(int(now), end) - entered) + PLAYBACK_VISIT_SLACK_SECONDS)
        lead = webinar_sales.record_playback(sittings, lead, LIVE_PLAYBACK, visit=visit, played=played, now=now,
                                             bound=bound, reread=reread, position=position if live_now else None)
    if not in_replay:
        return lead
    closes = replay_until(scheduled, occurrence)
    stored = lead.get(REPLAY_PLAYBACK) if isinstance(lead.get(REPLAY_PLAYBACK), dict) else None
    replay_now = phase == webinar_sales.PHASE_REPLAY
    # After the close: only a registration that had ALREADY entered the replay, and only more than is stored.
    replay_late = (phase == webinar_sales.PHASE_CLOSED and bool(closes) and int(now) <= closes + grace
                   and stored is not None and replay_played > 0)
    if replay_now or replay_late:
        entered = int((stored or {}).get("first_at") or now)
        bound = max(0, min(int(now), closes or int(now)) - entered) + PLAYBACK_VISIT_SLACK_SECONDS
        lead = webinar_sales.record_playback(sittings, lead, REPLAY_PLAYBACK, visit=visit, played=replay_played,
                                             now=now, bound=bound, reread=reread,
                                             position=position if replay_now else None)
    return lead


def _sittings_or_none(sittings):
    """The session store, or None where the events table is not configured (the seat rule then falls back
    to the event's own count, as before)."""
    if sittings is not None:
        return sittings
    if not os.environ.get("EVENTS_TABLE"):
        return None
    from stripe_link.repositories.sittings import sitting_store
    return sitting_store()


def _sitting_in(sittings, tenant_id, mode, event_id, occurrence_id):
    if sittings is None or mode not in ("test", "live"):
        return None
    try:
        return sittings.get(tenant_id, webinar_sales.sitting_key(mode, event_id, occurrence_id))
    except Exception as exc:  # noqa: BLE001 - the event's own count still closes the door
        logger.warning("session record of %s not read in %s mode: %s", occurrence_id, mode, type(exc).__name__)
        return None


def _unregister(lead, *, leads_repo, events_repo, now, sittings=None):
    """Give the seat back. The registrant's row is MARKED, not deleted.

    Deleting would take the consent record and the provenance with it -- the evidence that this person
    asked to be contacted, and when. That is exactly what a complaint has to be answered with, so the one
    moment it is most tempting to erase a row is the moment it is least safe to. `archived` is a status
    the leads screen already understands, so the tenant side needs nothing new.

    Idempotent: a double tap or a retried beacon must not decrement the seat count twice and hand the
    session a seat it does not have.
    """
    accepted = json_response({"status": "accepted"}, status_code=202)
    if str(lead.get("status") or "") == "archived":
        return accepted
    tenant_id = str(lead.get("tenant_id") or "")
    mode = registration_mode(lead)
    store = _sittings_or_none(sittings) if (mode and lead.get("event_id") and lead.get("occurrence_id")) else None
    if store is not None:
        # The mirror transaction (§5.5): the registration marked, its marker removed so the same person
        # may register again, and the seat returned in the mode it was taken in -- together.
        try:
            webinar_sales.unregister(store, tenant_id=tenant_id, mode=mode, lead=lead, now=int(now))
            return accepted
        except Exception as exc:  # noqa: BLE001 - fall through: the person must still be marked as gone
            logger.error("seat of %s not given back in one write: %s", lead.get("event_id"), type(exc).__name__)
    # A registration with no recorded mode held no mode's seat, so there is none to give back: it is
    # only marked. A lead still marked registered would keep getting reminders for a session the person
    # has left, which is the one thing they asked not to happen.
    write_lead_fields(leads_repo, lead, {"status": "archived", "unregistered_at": int(now),
                                         "updated_at": int(now)})
    return accepted


def _request_context(event) -> dict:
    ctx = (event or {}).get("requestContext") or {}
    identity = ctx.get("identity") or {}
    return {
        "ip": str(identity.get("sourceIp") or "")[:64],
        "user_agent": str(header_value(event, "User-Agent") or "")[:512],
        "referer": str(header_value(event, "Referer") or header_value(event, "Referrer") or "")[:512],
    }


def _served_mode(event, tenant_id, page_url, page_id):
    from stripe_link import return_url_policy

    return return_url_policy.served_mode(event, tenant_id, page_url, page_id=page_id)


def _page_in(mode, tenant_id, page_id):
    from stripe_link.repositories.documents import pages_repository

    return pages_repository(mode=mode).get(tenant_id, page_id)


def ingest_lead(event, *, leads_repo, offers_repo, products_repo, notifications_repo, events_repo=None, now,
                mode="test", sittings=None, served_mode=None, page_in=None):
    try:
        payload = parse_json_body(event)
    except ValueError as exc:
        return error_response(str(exc), code="invalid_lead")

    # Honeypot: silently accept-and-drop so bots get no signal that they were caught.
    if is_spam(payload):
        return json_response({"status": "accepted"}, status_code=202)

    tenant_id = str(payload.get("tenant_id") or "").strip()
    offer_id = str(payload.get("offer_id") or "").strip()
    page_id = str(payload.get("page_id") or "").strip()
    if not tenant_id or not offer_id:
        return error_response("tenant_id and offer_id are required.", code="invalid_lead")

    offer = offers_repo.get(tenant_id, offer_id)
    if not offer:
        return error_response("Offer not found.", status_code=404, code="not_found")

    products_by_id = {}
    for item in stage_opportunities(offer, STAGE_LANDING):
        product_id = str((item or {}).get("product_id") or "").strip()
        if product_id and product_id not in products_by_id:
            product = products_repo.get(tenant_id, product_id)
            if product:
                products_by_id[product_id] = product

    declared = lead_capture_fields(offer, products_by_id)
    try:
        fields = validate_and_extract_fields(payload.get("fields") or {}, declared)
    except LeadValidationError as exc:
        return error_response(str(exc), code="invalid_lead")

    # A webinar registration names the session it is for. The SERVER decides whether that session can
    # still be registered for -- the page asks the same function at publish, but a page is a cached
    # artifact and the visitor's copy may be hours old, so the client is never the authority here.
    event_id = str(payload.get("event_id") or "").strip()
    occurrence_id = str(payload.get("occurrence_id") or "").strip()
    scheduled_event = None
    # "Tell me about the next one" names an EVENT and no sitting, because the whole point is that none of
    # them suits. It therefore skips the checks below -- every one of which asks a question about a
    # specific occurrence, and the honest answer to all of them here is "that is not what was asked".
    wants_next = bool(payload.get("wants_next")) and not occurrence_id
    context = _request_context(event)
    registered_on = ""
    if event_id and (occurrence_id or wants_next):
        # THE MODE IS THE SERVER'S. Everything a registration starts -- its seat, its session record, its
        # mail, its links -- is per mode, so the mode cannot be whatever the request says. It is the mode
        # our records give the page at the address the registration was made on, and the request's own
        # is only compared with it. Checked before the first read of the event and before any write: a
        # refusal leaves no registration, no session, no seat and no mail (plans/WEBINAR_SALES.md §22.9).
        registered_on = _registration_page_url(payload.get("page_url"), context["referer"])
        established = (served_mode or _served_mode)(event, tenant_id, registered_on, page_id)
        page = None
        if established and page_id:
            try:
                page = (page_in or _page_in)(established, tenant_id, page_id)
            except Exception:  # noqa: BLE001 - an unreadable page refuses; it never admits
                logger.exception("registration: page %s unreadable for %s", page_id, tenant_id)
        refused = registration_refusal(claimed_mode=mode, served_mode=established, page=page, offer_id=offer_id,
                                       event_id=event_id, products_by_id=products_by_id)
        if refused:
            # Named in the log, never with the address or the body: a legitimate host this misses then
            # shows up as a refusal with a reason, not as ordinary traffic.
            from urllib.parse import urlsplit

            print(json.dumps({"registration_refused": {
                "tenant_id": tenant_id, "reason": refused, "claimed": mode, "served": established,
                "host": urlsplit(registered_on).hostname or "", "page_id": page_id, "event_id": event_id}}))
            return error_response("This registration could not be verified. Please reload the page and try again.",
                                  status_code=403, code=f"registration_{refused}")
    if wants_next:
        event_id = str(payload.get("event_id") or "").strip()
    elif event_id or occurrence_id:
        if not (event_id and occurrence_id):
            return error_response("event_id and occurrence_id are required together.", code="invalid_registration")
        # Resolved HERE, not at the top: an ordinary lead capture never touches the events table, and
        # building the repository for every submission would make the common path depend on a table it
        # has no business knowing about.
        events_repo = events_repo or events_repository()
        scheduled_event = events_repo.get(tenant_id, event_id)
        if not scheduled_event:
            return error_response("Event not found.", status_code=404, code="not_found")
        # The SERVER decides whether this session may be registered for, in the mode being registered
        # in: a test registration never takes a real seat (plans/WEBINAR_SALES.md §5.5, §21.5).
        sittings = _sittings_or_none(sittings)
        if sittings is None:
            return error_response("Registration is not available right now.", status_code=503, code="registration_unavailable")
        accepted, reason, session = _decide(sittings, scheduled_event, tenant_id, mode, occurrence_id, now)
        if not accepted:
            # The REASON travels, so the page can say "that session has already run" rather than "no".
            return error_response(_REGISTRATION_REFUSALS.get(reason, "This session is not accepting registrations."),
                                  status_code=409, code=f"registration_{reason}")

    idempotency_key = str(payload.get("idempotency_key") or "").strip()
    lead_id = lead_id_for(tenant_id, offer_id, idempotency_key, now=now, token=secrets.token_hex(8))

    # Request-level idempotency: a retried submit resolves to the same lead, returned without a rewrite.
    if idempotency_key:
        existing = leads_repo.get(tenant_id, lead_id)
        if existing:
            return json_response({"lead_id": lead_id, "status": "duplicate"}, status_code=200)

    consent = build_consent(payload.get("consent"), ip=context["ip"], now=now, offer_id=offer_id)
    provenance = {**context, "submitted_at": int(now)}
    lead = build_lead_submission(
        tenant_id=tenant_id,
        lead_id=lead_id,
        offer_id=offer_id,
        page_id=page_id,
        fields=fields,
        consent=consent,
        provenance=provenance,
        idempotency_key=idempotency_key,
        now=now,
        event_id=event_id,
        occurrence_id=occurrence_id,
        wants_next=wants_next,
        registrants_index=(webinar_sales.registrants_index_key(tenant_id, mode, event_id, occurrence_id)
                           if scheduled_event is not None else ""),
    )
    # WHICH BOOKS THIS CAME FROM. Leads are a CRM record rather than a transaction, so the repository is
    # not mode-scoped -- but a tenant testing their own form still gets a fake person in the list beside
    # their real ones, and `delete test data` cannot tell them apart. Unlike a refund request, a lead
    # carries no id that reveals the mode: page_id and offer_id are deliberately IDENTICAL across modes
    # (the cross-mode copy preserves ids), so there is nothing to derive it from later. It has to be
    # recorded at capture or it is lost.
    lead["stripe_mode"] = mode
    # WHERE THEY REGISTERED, kept because the confirmation is not the only mail that links back there:
    # the reminder sweep runs days later with no request to read an address from, and without this it had
    # nothing to build a watch link out of. Registrations only -- an ordinary lead is never sent back.
    if scheduled_event is None:
        registered_on = ""
    if registered_on:
        lead["page_url"] = registered_on
    if scheduled_event is not None:
        # Owed until the mailer has taken it. The registration is stored first, so a send that fails
        # leaves a person registered and unaware; the sweep re-sends what is still owed (§5.5).
        lead["confirmation_pending"] = True
    try:
        validate_lead_submission(lead)
    except DocumentValidationError as exc:
        return error_response(str(exc), code="invalid_lead")

    reply = {"lead_id": lead_id, "status": "captured"}
    if scheduled_event is None:
        try:
            leads_repo.put(lead)
        except RepositoryError as exc:
            return error_response(str(exc), code="invalid_lead")
        _emit_lead_notification(notifications_repo, lead, tenant_id, now, mode)
        return json_response(reply, status_code=201)

    # ONE TRANSACTION: the marker, the registration and the seat, or none of them (§5.5). A seat cannot
    # exist without its registration, nor a registration without its seat, and the same person twice
    # holds one seat.
    outcome, detail = None, {}
    for _attempt in range(2):
        try:
            outcome, detail = webinar_sales.register(
                sittings, tenant_id=tenant_id, mode=mode, event=scheduled_event, occurrence=session, lead=lead,
                terms_fn=lambda: webinar_sales.session_terms(tenant_id, scheduled_event, offers_repo=offers_repo,
                                                             products_repo=products_repo, now=int(now)),
                now=int(now))
        except (RepositoryError, webinar_sales.Conflict) as exc:
            logger.error("registration for %s not written: %s", event_id, type(exc).__name__)
            return error_response("We could not register you just now. Please try again.", status_code=503,
                                  code="registration_unavailable")
        if outcome != webinar_sales.EVENT_CHANGED:
            break
        # The event was saved while this request was in flight. Read it again and decide again: the
        # session may have been cancelled, or may no longer be one the schedule produces.
        scheduled_event = events_repo.get(tenant_id, event_id) or {}
        accepted, reason, session = _decide(sittings, scheduled_event, tenant_id, mode, occurrence_id, now)
        if not accepted:
            return error_response(_REGISTRATION_REFUSALS.get(reason, "This session is not accepting registrations."),
                                  status_code=409, code=f"registration_{reason}")
    if outcome in (webinar_sales.SESSION_FULL, webinar_sales.SESSION_CANCELLED):
        reason = FULL if outcome == webinar_sales.SESSION_FULL else CANCELLED
        return error_response(_REGISTRATION_REFUSALS[reason], status_code=409, code=f"registration_{reason}")
    if outcome in (webinar_sales.EVENT_CHANGED, webinar_sales.SESSION_BUSY):
        return error_response("We could not register you just now. Please try again.", status_code=503,
                              code="registration_unavailable")
    if outcome == webinar_sales.DUPLICATE:
        # THE SAME PERSON AGAIN. Nothing was written: no second registration, no second seat. Their
        # existing registration's confirmation is sent again, to the address that owns it, and the reply
        # carries NO id and NO credential -- not the existing registration's, which would hand the room
        # to whoever typed the address, and no longer an unstored pair that opened nothing, which put a
        # dead button in front of them (author, 2026-12-17, plans/WEBINAR_SALES.md §24.8). The page
        # answers it with "check your inbox". The link that works is in the mail, which only the
        # address's owner can read.
        existing = leads_repo.get(tenant_id, str(detail.get("lead_id") or "")) if detail.get("lead_id") else None
        if existing and str(existing.get("status") or "") != "archived":
            _send_registration_confirmation(
                scheduled_event, occurrence_id, existing.get("fields") or fields, tenant_id,
                page_id=str(existing.get("page_id") or ""), mode=mode, lead_id=str(existing.get("lead_id") or ""),
                attend_token=attendance_token(existing), page_url=str(existing.get("page_url") or registered_on),
                session=session)
        return json_response({"status": "check_inbox"}, status_code=200)
    # The registrant's own credential, to the browser that just registered. It is the one in the link
    # they are about to be mailed, and it is what lets the offer shown at this moment be bought by
    # THIS registration rather than by anyone who learns its id (plans/WEBINAR_SALES.md §14.3).
    reply["attend_token"] = attendance_token(lead)
    if _send_registration_confirmation(scheduled_event, occurrence_id, fields, tenant_id,
                                       page_id=str(lead.get("page_id") or ""), mode=mode,
                                       lead_id=lead_id, attend_token=attendance_token(lead),
                                       page_url=registered_on, session=session) is True:
        try:
            write_lead_fields(leads_repo, lead, {"confirmation_pending": False, "confirmation_sent_at": int(now)})
        except Exception as exc:  # noqa: BLE001 - at worst the sweep confirms a second time
            logger.warning("confirmation sent but not recorded for event %s: %s", event_id, type(exc).__name__)
    _emit_lead_notification(notifications_repo, lead, tenant_id, now, mode)
    return json_response(reply, status_code=201)


def _decide(sittings, scheduled_event, tenant_id, mode, occurrence_id, now):
    event_id = str((scheduled_event or {}).get("event_id") or "")
    booked = _sitting_in(sittings, tenant_id, mode, event_id, occurrence_id)
    other = _sitting_in(sittings, tenant_id, "live" if mode == "test" else "test", event_id, occurrence_id)
    return webinar_sales.registration_decision(scheduled_event, occurrence_id, booked, other, now=int(now))


def send_registration_confirmation(scheduled_event, occurrence_id, fields, tenant_id, *,
                                   page_id="", mode="live", lead_id="", attend_token="", page_url="",
                                   session=None) -> bool:
    """Send the confirmation, with the calendar file. True when it was handed to the mailer; False when
    there was nothing to send (no address, no session). RAISES when the send fails: the sweep, which
    re-sends a confirmation that never was, needs to know (plans/WEBINAR_SALES.md §5.5)."""
    recipient = str((fields or {}).get("email") or "").strip()
    if not recipient:
        return False
    from stripe_link.domain.events import occurrence_by_id
    from stripe_link.domain.ics import invite_for_occurrence
    from stripe_link.domain.registration_email import registration_confirmation
    from stripe_link.mailer import send_email
    from stripe_link.sender_identity import sending_identity

    # `session` is given by the registration: a recurring or kept session is not on the event document.
    occurrence = session or occurrence_by_id(scheduled_event, occurrence_id)
    if occurrence is None:
        return False
    # WHO the confirmation is from. Stated rather than left to the mailer's tenant-level fallback,
    # because the registration happened ON A PAGE and that page names the Site whose business is
    # running the session (plans/SITE_AS_BUSINESS_IDENTITY.md §4). Named in the message too, in the
    # shell every other mail from the business uses.
    identity = sending_identity(tenant_id, page_id=page_id, mode=mode)
    message = registration_confirmation(
        scheduled_event, occurrence, name=str((fields or {}).get("name") or ""),
        watch_url=_watch_url(scheduled_event, page_url, lead_id, attend_token, occurrence_id),
        brand=str(identity.get("business_name") or ""), reply_to=str(identity.get("reply_to") or ""))
    if not message["subject"]:
        return False
    send_email(
        to=recipient, subject=message["subject"], html=message["html"], text=message["text"],
        tenant_id=tenant_id, from_name=identity["business_name"],
        reply_to=identity["reply_to"],
        calendar_invite=invite_for_occurrence(scheduled_event, occurrence),
        calendar_filename="session.ics",
    )
    return True


def _send_registration_confirmation(scheduled_event, occurrence_id, fields, tenant_id, **kwargs) -> bool:
    """Confirm the seat. Best-effort by design, and it says whether it went.

    A send that fails must never cost the registration: it is already stored, and a visitor who sees an
    error after giving their address will simply submit again. So a failure here is logged (never with
    the address) and swallowed -- the person IS registered -- and the registration stays marked as
    waiting for its confirmation, which the sweep sends again.
    """
    try:
        return bool(send_registration_confirmation(scheduled_event, occurrence_id, fields, tenant_id, **kwargs))
    except Exception as exc:  # noqa: BLE001 — a failed confirmation must not fail the registration
        logger.warning("registration stored but confirmation not sent for event %s: %s",
                       (scheduled_event or {}).get("event_id"), type(exc).__name__)
        return False


def _emit_lead_notification(notifications_repo, lead, tenant_id, now, mode="test"):
    import os

    repo = notifications_repo or (notifications_repository(mode=mode) if os.environ.get("NOTIFICATIONS_TABLE") else None)
    if not repo:
        return
    try:
        repo.put(lead_notification(lead, tenant_id, now))
    except Exception:  # noqa: BLE001 - a notification failure must never fail the capture
        pass


def lead_mode(lead):
    """Which books a lead came from, or "" when it belongs to both.

    No derivation is possible for an older record: a lead's page_id and offer_id are the same in both
    modes by design, so one captured before the mode was recorded simply cannot be placed. Those are
    shown in both modes rather than hidden -- a lead is a person who asked to be contacted, and losing
    one is worse than showing it twice.

    **An EVENT REGISTRATION belongs to both modes, whatever mode it was captured in**, and that is not a
    concession -- it is what keeps the screen honest. An event is deliberately mode-agnostic (a free
    session is not money, see repositories/documents.events_repository), so the session a test-mode
    registrant signed up for is a real one that will really happen. The reminder sweep emails them
    accordingly, with no mode filter. Hiding them from the live Leads screen would therefore show a
    tenant FEWER registrants than are about to be contacted -- a count they would plan a webinar around.
    What is displayed has to match what the software will do.
    """
    if str((lead or {}).get("event_id") or "").strip():
        return ""
    stored = str((lead or {}).get("stripe_mode") or "").strip().lower()
    return stored if stored in ("live", "test") else ""


def list_leads(event, leads_repo):
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    leads = leads_repo.list_for_tenant(tenant_id)
    # Mode-scoped at read time, matching the bell: `_emit_lead_notification` already scopes the
    # NOTIFICATION about a lead, while the lead itself appeared in both lists. One of those was wrong.
    mode = resolve_stripe_mode(event)
    leads = [lead for lead in leads if lead_mode(lead) in (mode, "")]
    params = query_params(event)
    offer_id = str(params.get("offer_id") or "").strip()
    status = str(params.get("status") or "").strip()
    if offer_id:
        leads = [lead for lead in leads if lead.get("offer_id") == offer_id]
    if status:
        leads = [lead for lead in leads if lead.get("status") == status]
    leads.sort(key=lambda lead: lead.get("created_at", 0), reverse=True)
    return json_response({"leads": leads, "count": len(leads)})


def get_lead(event, leads_repo, lead_id):
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    lead = leads_repo.get(tenant_id, lead_id)
    if not lead:
        return error_response("Lead not found.", status_code=404, code="not_found")
    return json_response({"lead": lead})


def update_lead_status(event, leads_repo, lead_id, now):
    try:
        body = parse_json_body(event)
    except ValueError as exc:
        return error_response(str(exc), code="invalid_lead")
    status = str(body.get("status") or "").strip()
    if status not in {"new", "contacted", "qualified", "archived"}:
        return error_response("Lead status must be one of: new, contacted, qualified, archived.", code="invalid_lead")
    tenant_id = tenant_id_from_event(event, body)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    lead = leads_repo.get(tenant_id, lead_id)
    if not lead:
        return error_response("Lead not found.", status_code=404, code="not_found")
    lead["status"] = status
    lead["updated_at"] = int(now)
    try:
        saved = leads_repo.put(lead)
        return json_response({"lead": saved})
    except RepositoryError as exc:
        return error_response(str(exc), code="invalid_lead")


def _registration_page_url(declared, referer):
    """The page a registration was made on: the address the page declared, checked against the Referer.

    The Referer alone is not enough. The form posts to the API from another origin, and a browser then
    sends only the ORIGIN (`https://shop.example/`), never the path -- so every watch link pointed at the
    site root, which is a 404 for any page that is not the homepage (found on a real confirmation,
    2026-12-14). The page therefore states its own address in the body.

    That address decides where an email points, so it is believed only when it is on the SAME origin the
    browser says the request came from. Anything else falls back to the Referer, which is what this used
    before and is no worse than it was.
    """
    from urllib.parse import urlsplit

    said = urlsplit(str(declared or "").strip()[:512])
    seen = urlsplit(str(referer or "").strip())
    if said.scheme == "https" and said.netloc and (said.scheme, said.netloc.lower()) == (seen.scheme, seen.netloc.lower()):
        return f"{said.scheme}://{said.netloc}{said.path}"
    return str(referer or "")


def _watch_url(scheduled_event, page_url, lead_id, attend_token, occurrence_id=""):
    """The registrant's watch link. The rule is the domain's, shared with the reminder sweep."""
    from stripe_link.domain.registration_email import watch_url

    return watch_url(scheduled_event, page_url, lead_id, attend_token, occurrence_id)
