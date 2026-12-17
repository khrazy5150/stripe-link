"""Scheduled events — tenant-scoped CRUD (plans/WEBINAR.md P1, P3).

Mostly `document_route`, the shared CRUD the services handler already used. The one thing it cannot do is
notice that something CHANGED, and cancelling a session is exactly that: the people who registered are
expecting to attend, and a cancellation nobody is told about is the same as not cancelling.
"""
import logging

from stripe_link.common import error_response, json_response, parse_json_body, resolve_stripe_mode
from stripe_link.domain import webinar_sales
from stripe_link.document_route import document_route
from stripe_link.domain.documents import validate_event
from stripe_link.domain.leads import registrants_for_occurrence, registration_mode, write_lead_fields
from stripe_link.domain.events import (
    CANCELLED,
    UPCOMING,
    next_occurrence,
    occurrence_by_id,
    occurrences,
    session_state,
)
from stripe_link.repositories.documents import RepositoryError, events_repository, leads_repository

logger = logging.getLogger(__name__)


def handler(event, context, events_repo=None, leads_repo=None, notify_fn=None, now_fn=None,
            republish_fn=None, sittings=None, catalog_for=None):
    events_repo = events_repo or events_repository()
    method = (event or {}).get("httpMethod", "").upper()
    if method == "OPTIONS":
        return json_response({})

    previous = None
    if method in {"POST", "PUT"}:
        # Read BEFORE the write, so the save can be compared with what it replaced. Failing to read is not
        # a reason to refuse the save -- it only means this save cannot notify anyone.
        try:
            incoming = parse_json_body(event)
            previous = events_repo.get(str(incoming.get("tenant_id") or ""),
                                       str(incoming.get("event_id") or ""))
        except Exception:  # noqa: BLE001 — document_route re-parses and reports a bad body properly
            previous = None
            incoming = None
        if isinstance(incoming, dict):
            problem = _room_offer_problem(incoming, previous, resolve_stripe_mode(event), catalog_for)
            if problem:
                # A clock with no price behind it has two ways out, and the editor offers both: the
                # product to edit is named so it can link straight to it.
                if problem.get("kind") == "clock":
                    return error_response(problem["message"], code="room_offer_no_flash_price",
                                          extra={"product_id": problem.get("product_id", "")})
                return error_response(problem["message"], code="invalid_event")
        if previous is not None:
            # BEFORE the edit is applied: a session about to start, or running, is frozen from the event
            # AS IT WAS, so this save cannot change what the people in it see or pay (§14.2). The
            # guarantee does not rest on this succeeding -- every disclosing request freezes first too.
            try:
                import time as _time
                from handlers.event_reminders import freeze_due_sessions
                freeze_due_sessions(previous, now=int((now_fn or _time.time)()), sittings=sittings,
                                    catalog_for=catalog_for, leads_repo=_leads_for_freeze(leads_repo))
            except Exception as exc:  # noqa: BLE001
                logger.warning("sessions of %s not frozen before an edit: %s", previous.get("event_id"),
                               type(exc).__name__)

    response = document_route(event, method, events_repo, "event", validate_event, "events",
                              id_param="event_id",
                              on_saved=lambda saved: _republish_pages(saved, republish_fn))

    if previous is not None and str(response.get("statusCode")) == "201":
        import time
        saved = parse_json_body(event)
        leads = leads_repo or leads_repository()
        moment = int((now_fn or time.time)())
        _announce_cancellations(previous, saved, leads, notify_fn or _notify_cancelled, now=moment)
        _announce_new_sitting(previous, saved, leads, now=moment)
    return response


def _leads_for_freeze(leads_repo):
    """The registrations, for a session booked before sessions had a record per mode: their recorded
    modes are what say which mode to freeze. None when the table is not configured (nothing is guessed)."""
    if leads_repo is not None:
        return leads_repo
    import os
    return leads_repository() if os.environ.get("LEADS_TABLE") else None


def _room_offer_problem(incoming, previous, mode, catalog_for=None):
    """Why the room offer being saved cannot be sold from a webinar, as `{message, kind, product_id}`, or
    `{}` (plans/WEBINAR_SALES.md §16, §19).

    Asked only when the room offer is new or has changed. An unrelated edit must not be refused because
    a product was archived last week: the sessions already frozen are unaffected by that, and the next
    one freezes with no offer and says why.

    Checked in the mode the tenant is working in, which is the mode whose offers the editor listed.
    """
    configured = webinar_sales.room_offer(incoming)
    if not configured or configured == webinar_sales.room_offer(previous):
        return {}
    try:
        if catalog_for is None:
            from handlers.event_reminders import _catalog as catalog_for
        offers_repo, products_repo = catalog_for(mode)
        tenant_id = str(incoming.get("tenant_id") or "")
        offer = offers_repo.get(tenant_id, configured["offer_id"])
        if not offer:
            return {"message": "That offer was not found. Choose an offer from the list.", "kind": "offer"}
        from stripe_link.domain.pricing import load_offer_products
        # What it sells, and -- when a limited-time price is asked for -- that the product has one (§6.1).
        return webinar_sales.room_offer_check(incoming, offer,
                                              load_offer_products(tenant_id, offer, products_repo))
    except (webinar_sales.Unsupported, ValueError) as exc:    # PricingError is a ValueError
        return {"message": str(exc), "kind": "offer"}
    except RepositoryError as exc:
        return {"message": f"The offer could not be checked: {exc}", "kind": "offer"}


def _republish_pages(saved, republish_fn=None):
    """Re-render the published pages that show this event, now that it has changed.

    A page bakes its event in at publish -- the sittings, the recording, the join link -- so a save here
    that nothing carried to the page left it describing the event as it used to be: a recording uploaded
    after publishing never played, and the page went on saying the host had not posted the link
    (2026-12-14). See `domain/event_pages.py`.

    Runs as the save's `on_saved` hook, which is best-effort by construction: the event is saved either
    way, and a re-render that did not happen must not turn that into an error.
    """
    if republish_fn is None:
        from stripe_link.domain.event_pages import republish_pages_for_event as republish_fn
    republish_fn(str(saved.get("tenant_id") or ""), str(saved.get("event_id") or ""))


def _announce_cancellations(previous, saved, leads_repo, notify_fn, *, now):
    """Email the registrants of any session that was just cancelled.

    Only sessions that changed TO cancelled, and only ones that had not already run: re-saving an event
    must not re-send, and telling someone a session they already attended is cancelled is worse than
    silence.

    Best-effort and synchronous. A webinar's registrant list is small enough that this is not worth a
    queue, and the alternative -- a tenant cancelling and nobody being told until a sweep ran -- is the
    failure this exists to prevent.
    """
    tenant_id = str(saved.get("tenant_id") or "")
    newly_cancelled = [
        row for row in occurrences(saved)
        if str(row.get("status") or "") == "cancelled"
        and str((occurrence_by_id(previous, row.get("occurrence_id")) or {}).get("status") or "scheduled") != "cancelled"
    ]
    if not newly_cancelled:
        return

    # Offered as the alternative, resolved once: the next sitting still open AFTER the cancellations are
    # applied, so a tenant cancelling both sittings does not have one of them offered as the replacement.
    replacement = next_occurrence(saved, now=now)

    try:
        registrants = _registrants_by_occurrence(
            leads_repo, tenant_id, saved.get("event_id"),
            occurrence_ids=[str(row.get("occurrence_id") or "") for row in newly_cancelled])
    except RepositoryError as exc:
        logger.warning("event cancelled but registrants not listed for %s: %s", tenant_id, exc)
        return

    for occurrence in newly_cancelled:
        # A session that already ran cannot be "cancelled" to anyone who was there.
        if session_state(saved, {**occurrence, "status": "scheduled"}, now=now) != UPCOMING:
            continue
        for registrant in registrants.get(str(occurrence.get("occurrence_id") or "")) or []:
            try:
                notify_fn(saved, occurrence, registrant, replacement, tenant_id)
            except Exception as exc:  # noqa: BLE001 — one bad address must not silence the rest
                logger.warning("cancellation notice failed for %s: %s", registrant.get("email"), exc)


def _registrants_by_occurrence(leads_repo, tenant_id, event_id, occurrence_ids=()):
    """This tenant's registrations for one event, grouped by occurrence.

    One query per sitting against the GSI2 occurrence index (plans/WEBINAR.md §10a), instead of listing a
    tenant's entire lead history and filtering it in memory. An event caps at 24 sittings, and only the
    ones being announced about are asked for.
    """
    grouped: dict[str, list[dict]] = {}
    for occurrence_id in occurrence_ids:
        for lead in registrants_for_occurrence(leads_repo, tenant_id, occurrence_id, str(event_id or "")):
            email = str((lead.get("fields") or {}).get("email") or "").strip()
            # A cancellation is announced in the registration's OWN mode: it is signed by that mode's
            # business identity. One with no recorded mode is reported and not mailed -- it was read as
            # live, which is a guess about which books a person belongs to (plans/WEBINAR_SALES.md §21.6).
            mode = registration_mode(lead)
            if email and not mode:
                logger.error("cancellation of %s not announced to registration %s: no recorded mode",
                             occurrence_id, lead.get("lead_id"))
                continue
            if email:
                grouped.setdefault(str(occurrence_id), []).append(
                    {"email": email, "name": str((lead.get("fields") or {}).get("name") or ""),
                     "page_id": str(lead.get("page_id") or ""),
                     "stripe_mode": mode})
    return grouped


def _notify_cancelled(saved, occurrence, registrant, replacement, tenant_id):
    from stripe_link.domain.registration_email import registration_cancelled
    from stripe_link.mailer import send_email
    from stripe_link.sender_identity import sending_identity

    message = registration_cancelled(saved, occurrence, name=registrant.get("name") or "",
                                     replacement=replacement)
    if not message["subject"]:
        return
    # Same business that confirmed the seat has to be the one calling it off, resolved from the page the
    # person registered on (plans/SITE_AS_BUSINESS_IDENTITY.md §4).
    identity = sending_identity(tenant_id, page_id=str(registrant.get("page_id") or ""),
                                mode=str(registrant["stripe_mode"]))
    send_email(to=registrant["email"], subject=message["subject"], html=message["html"],
               text=message["text"], tenant_id=tenant_id,
               from_name=identity["business_name"], reply_to=identity["reply_to"])


__all__ = ["handler", "CANCELLED"]


def _announce_new_sitting(previous, saved, leads_repo, *, now):
    """Tell the people who asked to hear about the next one that there is a next one.

    Only sittings that are genuinely NEW -- present now, absent before -- and only ones still in the
    future. Re-saving an event to fix a typo must not re-announce, and announcing a sitting that has
    already run is worse than saying nothing at all.

    Each person is told ONCE, ever, and their row is marked when they are. The alternative is being
    emailed about every sitting a tenant ever schedules, which is not what "tell me about the next one"
    asked for -- and the unsubscribe for it would be a product nobody wants to build.

    Best-effort and synchronous, like the cancellation announcer beside it, and for the same reason: the
    list is small, and the failure this prevents is somebody waiting for news that never comes.
    """
    from stripe_link.domain.events import starts_at

    before = {str(row.get("occurrence_id") or "") for row in occurrences(previous)}
    fresh = [row for row in occurrences(saved)
             if str(row.get("occurrence_id") or "") not in before
             and str(row.get("status") or "scheduled") != "cancelled"
             and starts_at(row) > now]
    if not fresh:
        return

    tenant_id = str(saved.get("tenant_id") or "")
    event_id = str(saved.get("event_id") or "")
    try:
        waiting = [lead for lead in leads_repo.list_for_tenant(tenant_id)
                   if lead.get("wants_next")
                   and str(lead.get("event_id") or "") == event_id
                   and not lead.get("next_announced_at")
                   and str(lead.get("status") or "") != "archived"]
    except RepositoryError as exc:
        logger.warning("new sitting not announced for %s: %s", tenant_id, exc)
        return

    # The soonest of the new sittings, because "the next one" is singular and a list of three is a
    # schedule rather than an answer.
    soonest = min(fresh, key=starts_at)
    for lead in waiting:
        email = str((lead.get("fields") or {}).get("email") or "").strip()
        if not email:
            continue
        if not registration_mode(lead):
            logger.error("new session of %s not announced to registration %s: no recorded mode",
                         event_id, lead.get("lead_id"))
            continue
        try:
            _notify_new_sitting(saved, soonest, lead, tenant_id)
            write_lead_fields(leads_repo, lead, {"next_announced_at": int(now), "updated_at": int(now)})
        except Exception as exc:  # noqa: BLE001 - one bad address must not stop the rest
            logger.warning("new sitting not announced to a registrant of %s: %s", event_id, exc)


def _notify_new_sitting(saved, occurrence, lead, tenant_id):
    from stripe_link.domain.registration_email import next_sitting_announced
    from stripe_link.mailer import send_email
    from stripe_link.sender_identity import sending_identity

    message = next_sitting_announced(saved, occurrence,
                                     name=str((lead.get("fields") or {}).get("name") or ""))
    if not message["subject"]:
        return
    identity = sending_identity(tenant_id, page_id=str(lead.get("page_id") or ""),
                                mode=registration_mode(lead))
    send_email(to=str((lead.get("fields") or {}).get("email") or ""), subject=message["subject"],
               html=message["html"], text=message["text"], tenant_id=tenant_id,
               from_name=identity["business_name"], reply_to=identity["reply_to"])
