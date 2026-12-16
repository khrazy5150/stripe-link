"""Scheduled sweep: email registrants before their session (plans/WEBINAR.md P2).

**Driven by EVENTS, not by leads.** Registrations are leads keyed by TENANT with no index on
`occurrence_id` (plans/WEBINAR.md §10a), so finding "everyone registered for Wednesday" by scanning the
lead table would mean reading every tenant's entire lead history every fifteen minutes — a high-volume PII
table, swept for the benefit of the handful of sessions actually starting soon.

Inverting it costs nothing and avoids the missing index entirely: the events table is small, a sweep reads
it, and only a tenant with a session inside the reminder window has their leads listed at all.

A SEPARATE handler from `handlers/reminders.py` on purpose. That one is appointment SMS and returns early
when no origination number is configured — folding webinar email into it would have made these reminders
silently depend on a 10DLC registration they have nothing to do with.

Best-effort per session: one failure never blocks the rest, and because what is due is DERIVED from
`starts_at` rather than planned and stored, a sweep that fails simply sends late on the next run.

**It also freezes sessions about to start** (plans/WEBINAR_SALES.md §5.4, §14.2): thirty minutes ahead,
a prerecorded session's recording and offer are fixed for the people in it. This sweep is the normal way
that happens and NOT the guarantee -- it runs every fifteen minutes and can be missed, so every request
that would disclose or charge freezes first if nothing has. Same sweep because it reads the same small
table on the same clock; a second schedule would be a second function for one conditional write.
"""
import logging
import time

from stripe_link.domain import webinar_sales
from stripe_link.domain.leads import registrants_for_occurrence
from stripe_link.domain.events import (
    DELIVERY_AUTO,
    delivery,
    due_reminder_leads,
    ends_at as occurrence_ends_at,
    occurrences,
    record_reminder,
    starts_at as occurrence_starts_at,
)
from stripe_link.repositories.documents import (
    RepositoryError,
    events_repository,
    leads_repository,
)

logger = logging.getLogger(__name__)

# A session cannot be reminded about more than a day ahead, so anything further out is skipped without
# listing a single lead.
HORIZON_SECONDS = 86_400 + 3_600


def handler(event, context, *, events_repo=None, leads_repo=None, send_fn=None, now_fn=None,
            sittings=None, catalog_for=None, recording_check=None):
    events_repo = events_repo or events_repository()
    leads_repo = leads_repo or leads_repository()
    send_fn = send_fn or _send_reminder
    now = int((now_fn or time.time)())

    scheduled = events_repo.scan_type()
    sent = 0
    failed = 0
    sessions = 0
    frozen = 0

    for record in scheduled:
        tenant_id = str(record.get("tenant_id") or "")
        if not tenant_id:
            continue
        changed = False
        try:
            frozen += freeze_due_sessions(record, now=now, sittings=sittings, catalog_for=catalog_for,
                                          recording_check=recording_check or _recording_answers)
        except Exception as exc:  # noqa: BLE001 - the fallback freezes on first use; reminders must still go
            logger.warning("event sweep: sessions of %s not frozen: %s", record.get("event_id"),
                           type(exc).__name__)

        for occurrence in occurrences(record):
            start = occurrence_starts_at(occurrence)
            if not start or start - now > HORIZON_SECONDS:
                continue
            leads_due = due_reminder_leads(record, occurrence, now=now)
            if not leads_due:
                continue
            # Asked per SITTING, against the occurrence index, and only for a sitting that actually has
            # a notice due. The old shape listed a tenant's whole lead history once per event; this asks
            # only about the handful of people the mail is for (plans/WEBINAR.md §10a).
            try:
                audience = _registrants_for(leads_repo, tenant_id,
                                            str(occurrence.get("occurrence_id") or ""),
                                            str(record.get("event_id") or ""))
            except RepositoryError as exc:
                logger.warning("event reminders: could not list leads for %s: %s", tenant_id, exc)
                audience = []
            # Only the MOST IMMINENT notice is sent. The rest are superseded rather than queued: telling
            # someone a session starts "tomorrow" when it starts in thirty minutes is wrong, not merely
            # redundant. Recording them is what stops them firing on the next sweep.
            lead_minutes, superseded = leads_due[0], leads_due[1:]
            sessions += 1
            delivered = 0
            for registrant in audience:
                try:
                    send_fn(record, occurrence, registrant, lead_minutes, tenant_id)
                    delivered += 1
                except Exception as exc:  # noqa: BLE001 — one bad address must not stop the room
                    failed += 1
                    logger.warning("event reminder failed for %s: %s", registrant.get("email"), exc)
            sent += delivered
            # Marked even when the audience was empty: the question this answers is "has this notice gone
            # out", and for nobody it has. Leaving it unmarked would re-list the leads every fifteen
            # minutes until the session started.
            occurrence.update(record_reminder(occurrence, lead_minutes, now=now, recipients=delivered))
            for stale in superseded:
                occurrence.update(record_reminder(occurrence, stale, now=now, status="superseded"))
            changed = True

        if changed:
            try:
                events_repo.put(record)
            except RepositoryError as exc:
                # The reminders went out; only the bookkeeping failed. Logged loudly because the next
                # sweep will send them AGAIN, which is the one duplicate this design can produce.
                logger.warning("event reminders sent but not recorded for %s: %s", record.get("event_id"), exc)

    return {"events": len(scheduled), "notices": sessions, "sent": sent, "failed": failed, "frozen": frozen}


def _catalog(mode):
    from stripe_link.repositories.documents import offers_repository, products_repository
    return offers_repository(mode=mode), products_repository(mode=mode)


def freeze_due_sessions(record, *, now, sittings=None, catalog_for=None, recording_check=None,
                        lead_seconds=webinar_sales.FREEZE_LEAD_SECONDS):
    """Freeze this event's prerecorded sessions that start within the lead time or are running.

    In BOTH Stripe modes: an event belongs to both, a sitting to one, and a registrant's purchase is made
    in the mode they registered in. A mode in which the offer does not exist freezes with no offer, which
    is exactly what a registrant in that mode can be sold. Sessions already over are left to the
    freeze-on-first-use fallback; sweeping every replay window every fifteen minutes would read far more
    than it could ever write.

    Returns how many sittings this call froze. Also used by an event save, with the event AS IT WAS, so
    an edit cannot slip under a session that is about to start (§14.2).
    """
    if delivery(record) != DELIVERY_AUTO:
        return 0
    tenant_id = str(record.get("tenant_id") or "")
    event_id = str(record.get("event_id") or "")
    count = 0
    for occurrence in occurrences(record):
        start = occurrence_starts_at(occurrence)
        if not start or str(occurrence.get("status") or "scheduled") == "cancelled":
            continue
        if start - now > lead_seconds or now >= occurrence_ends_at(record, occurrence):
            continue
        if sittings is None:
            from stripe_link.repositories.sittings import sitting_store
            sittings = sitting_store()
        for mode in ("test", "live"):
            key = webinar_sales.sitting_key(mode, event_id, str(occurrence.get("occurrence_id") or ""))
            if webinar_sales.is_frozen(sittings.get(tenant_id, key)):
                continue
            offers_repo, products_repo = (catalog_for or _catalog)(mode)
            webinar_sales.freeze_session(
                sittings, tenant_id=tenant_id, mode=mode, event=record, occurrence=occurrence,
                offers_repo=offers_repo, products_repo=products_repo, now=now,
                recording_check=recording_check)
            count += 1
    return count


def _recording_answers(url: str) -> bool:
    """Does the recording's address respond? Asked once, at freeze, so a session is not locked onto a
    file that is not there without anyone being told (§14.2). A HEAD: the file is never downloaded."""
    from urllib.request import Request, urlopen

    try:
        with urlopen(Request(url, method="HEAD"), timeout=4) as response:  # noqa: S310 - tenant's own https URL
            ok = 200 <= int(getattr(response, "status", 200)) < 400
    except Exception:  # noqa: BLE001
        ok = False
    if not ok:
        logger.warning("event sweep: a recording did not answer at freeze")
    return ok


def _registrants_for(leads_repo, tenant_id: str, occurrence_id: str, event_id: str = "") -> list[dict]:
    """Everyone to remind about ONE sitting, by index rather than by filtering a tenant's history.

    `page_id` and `stripe_mode` ride along because the reminder has to be signed by the business running
    the session, and the registration is the only record that knows which page it came from
    (plans/SITE_AS_BUSINESS_IDENTITY.md §4).
    
    `lead_id`, `attend_token` and `page_url` ride along for the WATCH LINK: an auto event has no join
    link, so the reminder points back at the page the registrant signed up on, carrying who they are --
    the same link their confirmation had.
    """
    audience = []
    for lead in registrants_for_occurrence(leads_repo, tenant_id, occurrence_id, event_id):
        email = str((lead.get("fields") or {}).get("email") or "").strip()
        if not email:
            continue
        audience.append(
            {"email": email, "name": str((lead.get("fields") or {}).get("name") or ""),
             "page_id": str(lead.get("page_id") or ""),
             "lead_id": str(lead.get("lead_id") or ""),
             "attend_token": str(lead.get("attend_token") or ""),
             "page_url": str(lead.get("page_url") or ""),
             "stripe_mode": str(lead.get("stripe_mode") or "live")})
    return audience


def _send_reminder(record, occurrence, registrant, lead_minutes, tenant_id):
    from stripe_link.domain.registration_email import registration_reminder, watch_url
    from stripe_link.mailer import send_email
    from stripe_link.sender_identity import sending_identity

    message = registration_reminder(record, occurrence, lead_minutes,
                                    name=registrant.get("name") or "",
                                    watch_url=watch_url(record, registrant.get("page_url") or "",
                                                        registrant.get("lead_id") or "",
                                                        registrant.get("attend_token") or "",
                                                        str(occurrence.get("occurrence_id") or "")))
    if not message["subject"]:
        return
    identity = sending_identity(tenant_id, page_id=str(registrant.get("page_id") or ""),
                                mode=str(registrant.get("stripe_mode") or "live"))
    send_email(to=registrant["email"], subject=message["subject"], html=message["html"],
               text=message["text"], tenant_id=tenant_id,
               from_name=identity["business_name"], reply_to=identity["reply_to"])
