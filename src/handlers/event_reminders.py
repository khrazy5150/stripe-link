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
import uuid

from stripe_link.domain import webinar_sales
from stripe_link import ops_metrics
from stripe_link.domain import session_notices
from stripe_link.domain.leads import registrants_for_occurrence, registration_mode, write_lead_fields
from stripe_link.domain.events import (
    DELIVERY_AUTO,
    capacity as event_capacity,
    REMINDER_LEAD_MINUTES,
    delivery,
    duration_seconds,
    ends_at as occurrence_ends_at,
    occurrences,
    registered_count,
    starts_at as occurrence_starts_at,
)
from stripe_link.repositories.documents import (
    RepositoryError,
    events_repository,
    leads_repository,
)

from stripe_link.domain.events import is_draft
logger = logging.getLogger(__name__)

# A session cannot be reminded about more than a day ahead, so anything further out is skipped without
# listing a single lead.
HORIZON_SECONDS = 86_400 + 3_600


MODES = ("test", "live")


def handler(event, context, *, events_repo=None, leads_repo=None, send_fn=None, now_fn=None,
            sittings=None, catalog_for=None, recording_check=None, confirm_fn=None, renew_fn=None,
            notice_fn=None, seats_fn=None, expire_fn=None, alert_fn=None):
    events_repo = events_repo or events_repository()
    leads_repo = leads_repo or leads_repository()
    send_fn = send_fn or _send_reminder
    now = int((now_fn or time.time)())
    # Who holds a reminder's lease: this invocation, and no other (§14.5).
    owner = str(getattr(context, "aws_request_id", "") or "") or uuid.uuid4().hex

    scheduled = events_repo.scan_type()
    totals = {"notices": 0, "sent": 0, "failed": 0, "unplaced": 0, "confirmations": 0, "changes": 0, "pages": 0,
              "checkouts_failed": 0, "withheld": 0}
    frozen = 0

    for record in scheduled:
        tenant_id = str(record.get("tenant_id") or "")
        if not tenant_id:
            continue
        if is_draft(record):
            continue                      # a webinar still being set up: nothing to freeze, remind or renew
        if sittings is None:
            from stripe_link.repositories.sittings import sitting_store
            sittings = sitting_store()
        booked = _Booked(record, sittings, leads_repo)
        try:
            frozen += freeze_due_sessions(record, now=now, sittings=sittings, catalog_for=catalog_for,
                                          recording_check=recording_check or _recording_answers,
                                          booked=booked)
        except Exception as exc:  # noqa: BLE001 - the fallback freezes on first use; reminders must still go
            logger.warning("event sweep: sessions of %s not frozen: %s", record.get("event_id"),
                           type(exc).__name__)

        try:
            sessions = booked.sessions(now - 600, now + HORIZON_SECONDS)
        except Exception as exc:  # noqa: BLE001 - one event must not stop the sweep
            logger.warning("event sweep: sessions of %s not listed: %s", record.get("event_id"), type(exc).__name__)
            sessions = []
        for occurrence in sessions:
            try:
                remind_session(record, occurrence, booked, sittings=sittings, send_fn=send_fn, now=now,
                               totals=totals, owner=owner, confirm_fn=confirm_fn or _resend_confirmation)
            except Exception as exc:  # noqa: BLE001 - one session must not stop the sweep
                logger.warning("event reminders: session %s of %s not handled: %s",
                               occurrence.get("occurrence_id"), record.get("event_id"), type(exc).__name__)
        if record.get("pending_notices"):
            # A cancellation or a changed end time that its own request did not finish announcing.
            try:
                told = session_notices.settle_pending(
                    sittings, events_repo, tenant_id=tenant_id, event=record, owner=owner, now=now,
                    audience_for=lambda occurrence_id: booked.audience({"occurrence_id": occurrence_id}),
                    send=lambda session, registrant, slot, _record=record, _tenant=tenant_id:
                        (notice_fn or send_session_notice)(_record, session, registrant, slot, _tenant, now=now),
                    # Read afresh and allowed to FAIL: `booked.audience` answers "nobody" when the read
                    # fails, and nobody to ask about would strike the work off as finished.
                    checkout_audience_for=lambda occurrence_id, _record=record, _tenant=tenant_id:
                        _registrants_for(leads_repo, _tenant, occurrence_id, str(_record.get("event_id") or "")),
                    alert=alert_fn or _alert_expiry_exhausted,
                    expire=lambda mode, session_id, cancelled_at, _tenant=tenant_id:
                        (expire_fn or _expire_checkout)(_tenant, mode, session_id, cancelled_at))
                totals["changes"] += told["sent"]
                totals["checkouts_failed"] += told.get("checkouts_failed", 0)
                totals["failed"] += told["failed"]
            except Exception as exc:  # noqa: BLE001 - one event must not stop the sweep
                logger.warning("event sweep: changes of %s not announced: %s", record.get("event_id"),
                               type(exc).__name__)
        try:
            totals["pages"] += (seats_fn or refresh_seat_counts)(record, booked, sittings, now=now)
        except Exception as exc:  # noqa: BLE001 - the server still refuses a full session
            logger.warning("event sweep: seat counts of %s not refreshed on its pages: %s",
                           record.get("event_id"), type(exc).__name__)
        try:
            (renew_fn or _renew_horizon)(record, now=now)
        except Exception as exc:  # noqa: BLE001 - reported by the alarm, never by a failed sweep
            logger.error("event sweep: horizon of %s not checked: %s", record.get("event_id"), type(exc).__name__)
            ops_metrics.emit(ops_metrics.HORIZON_NOT_RENEWED)

    return {"events": len(scheduled), **totals, "frozen": frozen}


PAGE_SEATS = "page_seats"     # the seat count the mode's pages were last asked to show
SEATS_SHOWN_AHEAD = 30 * 86_400


def _alert_expiry_exhausted(facts):
    from stripe_link import ops_alerts
    ops_alerts.checkout_expiry_exhausted(facts)


def _expire_checkout(tenant_id, mode, session_id, cancelled_at):
    from stripe_link.checkout_expiry import expire_checkout
    return expire_checkout(tenant_id, mode, session_id, cancelled_at)


def refresh_seat_counts(record, booked, sittings, *, now, republish=None) -> int:
    """Keep "N left" on the public page honest (plans/WEBINAR_SALES.md §7.2). Returns pages asked for.

    A published page is static: the seats left in each session are the count at its last render. For
    every coming session with a seat limit, in each mode it is booked in, the count the page was last
    asked to show is kept on that mode's record; when the real count has moved, the mode's pages are
    asked to render again (a request, never a write of the page) and the record is brought up to date.
    The page can therefore be behind by one sweep. It cannot oversell: registration counts the seat on
    the record, at the moment, and refuses a full session whatever a page shows.
    """
    from stripe_link.domain.event_pages import republish_pages_for_event

    tenant_id, event_id = str(record.get("tenant_id") or ""), str(record.get("event_id") or "")
    moved: dict[str, list[tuple[dict, int]]] = {}
    for occurrence in booked.sessions(now, now + SEATS_SHOWN_AHEAD):
        if not event_capacity(occurrence):
            continue
        for mode, sitting in booked.sittings_of(occurrence).items():
            seats = int(sitting.get(webinar_sales.SEATS) or 0)
            if seats != int(sitting.get(PAGE_SEATS) or 0):
                moved.setdefault(mode, []).append((occurrence, seats))
    asked = 0
    for mode, rows in moved.items():
        asked += len((republish or republish_pages_for_event)(tenant_id, event_id, now=now, modes=(mode,)))
        for occurrence, seats in rows:
            sittings.transact([webinar_sales.Write(
                webinar_sales.SITTINGS, tenant_id,
                webinar_sales.sitting_key(mode, event_id, str(occurrence.get("occurrence_id") or "")),
                set={PAGE_SEATS: seats}, expect_exists=True)])
    return asked


class _Booked:
    """Which modes a session is BOOKED in, and who by. Read once per session, shared by the freeze and
    the reminders so they cannot disagree.

    A mode is in use when the session has a record in it (a registration creates one,
    `webinar_sales.book_session`). For a session booked before that was so, there is no record in either
    mode, and the registrants' own recorded modes say which are in use. Nothing here ever names a mode
    that nobody registered in (plans/WEBINAR_SALES.md §21.6).
    """

    def __init__(self, record, sittings, leads_repo):
        self.record, self.sittings, self.leads_repo = record, sittings, leads_repo
        self.tenant_id = str(record.get("tenant_id") or "")
        self.event_id = str(record.get("event_id") or "")
        self._sittings: dict[str, dict] = {}
        self._audience: dict[str, list] = {}

    def sittings_of(self, occurrence) -> dict[str, dict]:
        occurrence_id = str(occurrence.get("occurrence_id") or "")
        if occurrence_id not in self._sittings:
            found = {}
            for mode in MODES:
                sitting = self.sittings.get(
                    self.tenant_id, webinar_sales.sitting_key(mode, self.event_id, occurrence_id))
                if sitting:
                    found[mode] = sitting
            self._sittings[occurrence_id] = found
        return self._sittings[occurrence_id]

    def audience(self, occurrence) -> list[dict]:
        occurrence_id = str(occurrence.get("occurrence_id") or "")
        if occurrence_id not in self._audience:
            try:
                self._audience[occurrence_id] = _registrants_for(
                    self.leads_repo, self.tenant_id, occurrence_id, self.event_id)
            except RepositoryError as exc:
                logger.warning("event sweep: could not list registrants of %s: %s", occurrence_id, exc)
                self._audience[occurrence_id] = []
        return self._audience[occurrence_id]

    def sessions(self, start: int, end: int) -> list[dict]:
        """Every BOOKED session of this event starting in `[start, end]`, soonest first.

        A hand-added session is on the event. A recurring one exists only as its record, so the records
        are what is listed -- per mode, by the few key prefixes that cover the window -- and each is read
        back as the session it is: still on the schedule, or kept from an earlier one (§5.3). A session
        nobody has registered for has no record and is never listed: there is nobody to remind and
        nothing to freeze.
        """
        found: dict[str, dict] = {}
        for occurrence in occurrences(self.record):
            if start <= occurrence_starts_at(occurrence) <= end:
                found[str(occurrence.get("occurrence_id") or "")] = occurrence
        # Always, not only for an event that is recurring NOW: a session booked under a rule is kept by
        # its record after the event goes back to hand-added sessions (§5.3).
        if True:
            for mode in MODES:
                for prefix in webinar_sales.session_window_prefixes(mode, self.event_id, start, end):
                    for sitting in self.sittings.query(self.tenant_id, prefix):
                        occurrence_id = str(sitting.get("occurrence_id") or "")
                        if not occurrence_id or not start <= occurrence_starts_at(sitting) <= end:
                            continue
                        self._sittings.setdefault(occurrence_id, {})[mode] = sitting
                        session = webinar_sales.session_for(self.record, occurrence_id, sitting)
                        if session:
                            found.setdefault(occurrence_id, session)
        return sorted(found.values(), key=occurrence_starts_at)

    def modes(self, occurrence) -> list[str]:
        found = self.sittings_of(occurrence)
        if found:
            return [mode for mode in MODES if mode in found]
        if not registered_count(occurrence) or self.leads_repo is None:
            return []
        placed = {registrant["stripe_mode"] for registrant in self.audience(occurrence)}
        return [mode for mode in MODES if mode in placed]


def remind_session(record, occurrence, booked, *, sittings, send_fn, now, totals, owner="sweep",
                   confirm_fn=None):
    """Send what is due about one session, ONE MODE AT A TIME, in a way a crash cannot lose (§5.6, §14.5).

    Each mode has its own audience (the registrations recorded in it), its own state (on that mode's
    session record, never on the event both modes share) and its own business identity on the mail. A
    registration with no recorded mode belongs to neither: it is counted, logged and not mailed.

    Per reminder: take it with a lease, send recipient by recipient, mark EACH registration once its
    message is accepted, then settle. A sweep that dies leaves a lease that expires; the next one takes
    over and skips everyone already marked. Three attempts, or the session starting, ends it as
    `failed`, with the number not reached.
    """
    tenant_id, event_id = booked.tenant_id, booked.event_id
    modes = booked.modes(occurrence)
    if not modes:
        return
    audience = booked.audience(occurrence)
    unplaced = [registrant for registrant in audience if not registrant["stripe_mode"]]
    if unplaced:
        totals["unplaced"] += len(unplaced)
        logger.error("event reminders: %s registration(s) of session %s have no recorded mode and were not "
                     "reminded", len(unplaced), occurrence.get("occurrence_id"))
    start = occurrence_starts_at(occurrence)
    for mode in modes:
        sitting = booked.sittings_of(occurrence).get(mode) or {}
        mine = [registrant for registrant in audience if registrant["stripe_mode"] == mode]
        if confirm_fn is not None:
            _confirm_the_unconfirmed(record, occurrence, mine, tenant_id, confirm_fn, booked.leads_repo, now, totals)
        if now >= start:
            # Started. A reminder still open can no longer be sent: say so instead of leaving it open.
            for lead_minutes in REMINDER_LEAD_MINUTES:
                view = webinar_sales.reminder_view(sitting, lead_minutes, occurrence)
                if view["attempts"] and view["state"] in (webinar_sales.R_PENDING, webinar_sales.R_SENDING):
                    webinar_sales.claim_reminder(sittings, tenant_id=tenant_id, mode=mode, event_id=event_id,
                                                 occurrence=occurrence, sitting=sitting, lead_minutes=lead_minutes,
                                                 owner=owner, now=now)
            continue
        due = webinar_sales.reminders_due(record, occurrence, sitting, now=now)
        if not due:
            continue
        # Only the MOST IMMINENT notice is sent. The rest are superseded rather than queued: telling
        # someone a session starts "tomorrow" when it starts in thirty minutes is wrong, not merely
        # redundant. Settling them is what stops them firing on the next sweep.
        lead_minutes, superseded = due[0], due[1:]
        for stale in superseded:
            webinar_sales.supersede_reminder(sittings, tenant_id=tenant_id, mode=mode, event_id=event_id,
                                             occurrence=occurrence, sitting=sitting, lead_minutes=stale, now=now)
        # Someone who registered AFTER this notice's moment is not sent it late.
        due_to = [registrant for registrant in mine
                  if int(registrant.get("registered_at") or 0) <= start - lead_minutes * 60]
        # Registrations whose reminders are withheld, by name, on this mode's record of the session
        # (§23.12). Set aside and said so; never marked as reminded.
        withheld = webinar_sales.reminders_withheld(sitting)
        held = [registrant for registrant in due_to if registrant["lead_id"] in withheld]
        if held:
            due_to = [registrant for registrant in due_to if registrant["lead_id"] not in withheld]
            totals["withheld"] += len(held)
            logger.info("event reminders: %s reminder withheld from %s registration(s) of session %s (%s)",
                        lead_minutes, len(held), occurrence.get("occurrence_id"), mode)
            if not due_to:
                webinar_sales.supersede_reminder(sittings, tenant_id=tenant_id, mode=mode, event_id=event_id,
                                                 occurrence=occurrence, sitting=sitting, lead_minutes=lead_minutes,
                                                 now=now, state=webinar_sales.R_WITHHELD)
                continue
        outcome = session_notices.deliver(
            sittings, tenant_id=tenant_id, mode=mode, event_id=event_id, occurrence=occurrence, sitting=sitting,
            slot=lead_minutes, registrants=due_to, owner=owner, now=now,
            send=lambda registrant, _minutes=lead_minutes: send_fn(record, occurrence, registrant, _minutes, tenant_id))
        if outcome is None:
            continue                         # another sweep holds it, or it has just been marked failed
        totals["notices"] += 1
        totals["sent"] += outcome["sent"]
        totals["failed"] += outcome["failed"]
        if outcome["state"] == webinar_sales.R_FAILED:
            logger.error("event reminders: the %s-minute reminder of %s did not reach %s registrant(s) "
                         "after %s attempts", lead_minutes, occurrence.get("occurrence_id"), outcome["failed"],
                         outcome["attempts"])


def _confirm_the_unconfirmed(record, occurrence, registrants, tenant_id, confirm_fn, leads_repo, now, totals):
    """Re-send a confirmation that never was (§5.5): the registration is stored before its mail, so a
    send that failed leaves a person registered and unaware. Only registrations that say they are still
    waiting, older than two minutes, at most three times."""
    for registrant in registrants:
        if not registrant.get("confirmation_pending") or int(registrant.get("confirmation_attempts") or 0) >= 3 \
                or now - int(registrant.get("registered_at") or 0) < 120:
            continue
        lead = {"tenant_id": tenant_id, "lead_id": registrant["lead_id"]}
        attempts = int(registrant.get("confirmation_attempts") or 0) + 1
        try:
            confirm_fn(record, occurrence, registrant, tenant_id)
            write_lead_fields(leads_repo, lead, {"confirmation_pending": False, "confirmation_sent_at": int(now),
                                                 "confirmation_attempts": attempts})
            totals["confirmations"] += 1
        except Exception as exc:  # noqa: BLE001
            write_lead_fields(leads_repo, lead, {"confirmation_attempts": attempts})
            logger.warning("event sweep: a confirmation was not re-sent: %s", type(exc).__name__)


def _catalog(mode):
    from stripe_link.repositories.documents import offers_repository, products_repository
    return offers_repository(mode=mode), products_repository(mode=mode)


def freeze_due_sessions(record, *, now, sittings=None, catalog_for=None, recording_check=None,
                        lead_seconds=webinar_sales.FREEZE_LEAD_SECONDS, booked=None, leads_repo=None):
    """Freeze this event's prerecorded sessions that start within the lead time or are running, IN THE
    MODES THEY ARE BOOKED IN.

    It used to freeze every session in both modes, on the reasoning that an event belongs to both. The
    event does; a session's record does not. That wrote a frozen, offer-less record in a mode nobody had
    registered in, for every session that ever started (plans/WEBINAR_SALES.md §21.3). A session nobody
    has registered for is now left alone: the first registration creates its record, frozen if it is
    already inside this window (`webinar_sales.book_session`). Sessions already over are left to the
    freeze-on-first-use fallback.

    Returns how many sittings this call froze. Also used by an event save, with the event AS IT WAS, so
    an edit cannot slip under a session that is about to start (§14.2).
    """
    if delivery(record) != DELIVERY_AUTO:
        return 0
    tenant_id = str(record.get("tenant_id") or "")
    event_id = str(record.get("event_id") or "")
    count = 0
    if sittings is None:
        from stripe_link.repositories.sittings import sitting_store
        sittings = sitting_store()
    if booked is None:
        booked = _Booked(record, sittings, leads_repo)
    # Running sessions too: one that started up to a recording-length ago.
    for occurrence in booked.sessions(now - duration_seconds(record), now + lead_seconds):
        start = occurrence_starts_at(occurrence)
        if not start or str(occurrence.get("status") or "scheduled") == "cancelled":
            continue
        if start - now > lead_seconds or now >= occurrence_ends_at(record, occurrence):
            continue
        for mode in booked.modes(occurrence):
            if webinar_sales.is_frozen(booked.sittings_of(occurrence).get(mode)):
                continue
            offers_repo, products_repo = (catalog_for or _catalog)(mode)
            webinar_sales.freeze_session(
                sittings, tenant_id=tenant_id, mode=mode, event=record, occurrence=occurrence,
                offers_repo=offers_repo, products_repo=products_repo, now=now,
                recording_check=recording_check)
            count += 1
    return count


def _recording_answers(url: str, *, probe=None) -> bool | None:
    """Is the recording there? Asked once, at freeze, so a session is not locked onto a file that is not
    there without anyone being told (§14.2).

    ONLY A RECORDING ON THE PLATFORM'S CDN IS ASKED, through the one bounded request the readiness check
    makes (`repositories/recording_probe.py`: allowlisted host, first kilobyte, four seconds, no redirect).
    This used to send a HEAD to whatever address the tenant had typed, following redirects: a request
    from our network to a destination of a tenant's choosing (§25.13, R9). A recording on another site is
    now NOT FETCHED and answers None, "not checked": the session freezes and its reminders go exactly as
    for any other, with no claim about the recording either way.
    """
    from stripe_link.domain.recording_check import OK, is_platform_recording

    if not is_platform_recording(url):
        return None
    if probe is None:
        from stripe_link.repositories.recording_probe import probe_recording as probe
    try:
        ok = probe(url) == OK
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
             "registered_at": int(lead.get("created_at") or 0),
             "stripe_mode": registration_mode(lead),
             # What each reminder's own mark on this registration says, and whether its confirmation
             # is still owed (§5.5, §5.6).
             **{key: value for key, value in lead.items() if key.startswith("reminded_")},
             # Checkouts opened from this registration, so cancelling the session can expire them (§5.7).
             "checkout_session_ids": [str(row.get("id")) for row in lead.get("checkout_sessions") or []
                                      if isinstance(row, dict) and row.get("id")],
             "confirmation_pending": bool(lead.get("confirmation_pending")),
             "confirmation_attempts": int(lead.get("confirmation_attempts") or 0)})
    return audience


def _send_reminder(record, occurrence, registrant, lead_minutes, tenant_id):
    from stripe_link.domain.registration_email import registration_reminder, watch_url
    from stripe_link.mailer import send_email
    from stripe_link.sender_identity import sending_identity

    identity = sending_identity(tenant_id, page_id=str(registrant.get("page_id") or ""),
                                mode=str(registrant["stripe_mode"]))
    message = registration_reminder(record, occurrence, lead_minutes,
                                    name=registrant.get("name") or "",
                                    watch_url=watch_url(record, registrant.get("page_url") or "",
                                                        registrant.get("lead_id") or "",
                                                        registrant.get("attend_token") or "",
                                                        str(occurrence.get("occurrence_id") or "")),
                                    brand=str(identity.get("business_name") or ""),
                                    reply_to=str(identity.get("reply_to") or ""))
    if not message["subject"]:
        return
    send_email(to=registrant["email"], subject=message["subject"], html=message["html"],
               text=message["text"], tenant_id=tenant_id,
               from_name=identity["business_name"], reply_to=identity["reply_to"])


def send_session_notice(record, session, registrant, slot, tenant_id, *, now=None):
    """Tell one registrant their session was cancelled, or now ends at a different time, with the
    calendar file that removes or updates the entry they have (plans/WEBINAR_SALES.md §5.4, §5.7).

    Signed by the business of the page they registered on, in the registration's own mode. The calendar
    SEQUENCE is the event's revision: it only ever grows, so a later file always replaces an earlier one.
    """
    from stripe_link.domain.event_changes import CANCEL
    from stripe_link.domain.events import next_occurrence
    from stripe_link.domain.ics import invite_for_occurrence
    from stripe_link.domain.registration_email import registration_cancelled, session_time_changed
    from stripe_link.mailer import send_email
    from stripe_link.sender_identity import sending_identity

    cancelled = slot == CANCEL
    moment = int(now if now is not None else time.time())
    identity = sending_identity(tenant_id, page_id=str(registrant.get("page_id") or ""),
                                mode=str(registrant["stripe_mode"]))
    signed = {"brand": str(identity.get("business_name") or ""), "reply_to": str(identity.get("reply_to") or "")}
    if cancelled:
        message = registration_cancelled(record, session, name=registrant.get("name") or "",
                                         replacement=next_occurrence(record, now=moment), **signed)
    else:
        message = session_time_changed(record, session, name=registrant.get("name") or "", **signed)
    if not message["subject"]:
        return
    send_email(to=registrant["email"], subject=message["subject"], html=message["html"],
               text=message["text"], tenant_id=tenant_id,
               from_name=identity["business_name"], reply_to=identity["reply_to"],
               calendar_invite=invite_for_occurrence(record, session, cancelled=cancelled,
                                                     sequence=max(1, int(record.get("revision") or 0))),
               calendar_filename="session.ics")


def _resend_confirmation(record, occurrence, registrant, tenant_id):
    from handlers.leads import send_registration_confirmation

    send_registration_confirmation(
        record, str(occurrence.get("occurrence_id") or ""), {"email": registrant["email"], "name": registrant.get("name") or ""},
        tenant_id, page_id=str(registrant.get("page_id") or ""), mode=str(registrant["stripe_mode"]),
        lead_id=str(registrant.get("lead_id") or ""), attend_token=str(registrant.get("attend_token") or ""),
        page_url=str(registrant.get("page_url") or ""), session=occurrence)


def _renew_horizon(record, *, now, s3_client=None):
    """Ask for a new render of each published page whose written-out sessions run out within a week,
    and count a page whose last request did not produce one (plans/WEBINAR_SALES.md §7.2, §7.3).

    How far a page reaches is read from what its render stamped on the artifact. A page with no stamp
    -- rendered before sessions were written out, or never -- reads as 0 and is asked for.
    """
    import os

    from stripe_link import ops_metrics
    from stripe_link.domain.event_pages import renew_horizon
    from stripe_link.domain.event_schedule import is_recurring
    from stripe_link.runtime.artifacts import artifact_paths

    bucket = os.environ.get("PAGES_BUCKET", "")
    if not bucket or not is_recurring(record):
        return {"requested": 0, "failed": 0}
    if s3_client is None:
        import boto3
        s3_client = boto3.client("s3")

    def horizon_of(mode, tenant_id, page_id):
        key = artifact_paths(tenant_id, page_id, mode=mode)["published"]
        try:
            head = s3_client.head_object(Bucket=bucket, Key=key)
        except Exception as exc:  # noqa: BLE001
            code = str(getattr(exc, "response", {}).get("Error", {}).get("Code") or "")
            if code in ("404", "NoSuchKey", "NotFound"):
                return 0                      # not rendered yet: ask for it
            raise
        try:
            return int((head.get("Metadata") or {}).get("baked-until") or 0)
        except (TypeError, ValueError):
            return 0

    def report(mode, page_id, reason):
        logger.error("event sweep: %s page %s of event %s: %s", mode, page_id, record.get("event_id"), reason)
        ops_metrics.emit(ops_metrics.HORIZON_NOT_RENEWED)

    return renew_horizon(record, now=now, horizon_of=horizon_of, report=report)
