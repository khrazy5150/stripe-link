"""Scheduled events — tenant-scoped CRUD, and the things a change to one sets off
(plans/WEBINAR.md P1, P3; plans/WEBINAR_SALES.md §5.3, §5.4, §5.7).

Reads are `document_route`, the shared CRUD. A SAVE is not: it is decided against what it replaces
(`domain/event_changes.py`) and written only while that is still what is stored. Cancelling a session
is its own action, because the people who registered are expecting to attend and a cancellation
nobody is told about is the same as not cancelling.
"""
import logging

from stripe_link.common import (error_response, json_response, parse_json_body, path_params, query_params,
                                resolve_stripe_mode, tenant_id_from_event)
from stripe_link.domain import session_notices, webinar_builder, webinar_sales
from stripe_link.document_route import document_route
from stripe_link.domain.documents import DocumentValidationError, validate_event
from stripe_link.domain.event_changes import (Refusal, booked_sessions, deletion_refusal, read_sessions, review,
                                              session_history, session_list)
from stripe_link.domain.leads import registration_mode, write_lead_fields
from stripe_link.domain.events import CANCELLED, STATUS_ACTIVE, is_draft, occurrences
from stripe_link.repositories.documents import RepositoryError, events_repository, leads_repository

logger = logging.getLogger(__name__)


def handler(event, context, events_repo=None, leads_repo=None, notice_fn=None, now_fn=None,
            republish_fn=None, sittings=None, catalog_for=None, expire_fn=None, documents_for=None,
            recording_check=None):
    events_repo = events_repo or events_repository()
    method = (event or {}).get("httpMethod", "").upper()
    if method == "OPTIONS":
        return json_response({})
    resource = str((event or {}).get("resource") or "")
    deps = _Deps(events_repo, leads_repo, sittings, notice_fn, now_fn, republish_fn, catalog_for, expire_fn,
                 documents_for=documents_for, recording_check=recording_check, owner=str(getattr(context, "aws_request_id", "") or "") or "request")
    try:
        if resource.endswith("/schedule-preview") and method == "POST":
            return _preview_schedule(event)
        if resource.endswith("/sessions/{occurrence_id}/cancel") and method == "POST":
            return _cancel_session(event, deps)
        if resource.endswith("/sessions") and method == "GET":
            return _list_sessions(event, deps)
        if resource.endswith("/readiness") and method == "GET":
            return _readiness(event, deps)
        if method in {"POST", "PUT"}:
            return _save(event, deps)
        if method == "DELETE":
            refused = _deletion_refused(event, deps)
            if refused is not None:
                return refused
    except Refusal as refusal:
        return error_response(refusal.message, status_code=refusal.status, code=refusal.code, extra=refusal.extra)
    return document_route(event, method, events_repo, "event", validate_event, "events", id_param="event_id")


class _Deps:
    """What a request needs, built lazily so a read never constructs what only a cancellation uses."""

    def __init__(self, events_repo, leads_repo, sittings, notice_fn, now_fn, republish_fn, catalog_for,
                 expire_fn, *, owner, documents_for=None, recording_check=None):
        self.events_repo, self._leads, self._sittings = events_repo, leads_repo, sittings
        self.notice_fn, self.now_fn, self.republish_fn = notice_fn, now_fn, republish_fn
        self.catalog_for, self.expire_fn, self.owner = catalog_for, expire_fn, owner
        self._documents_for = documents_for
        self._recording_check = recording_check

    def documents(self, tenant_id, mode):
        """Everything of ONE mode that a webinar's readiness is read from: `{products, offers, pages,
        sites}`. Read-only, and read whole: the relationships of §4 are walked backwards from the event."""
        if self._documents_for is not None:
            return self._documents_for(tenant_id, mode)
        from stripe_link.repositories.documents import (offers_repository, pages_repository,
                                                        products_repository, sites_repository)
        return {"products": products_repository(mode=mode).list_for_tenant(tenant_id),
                "offers": offers_repository(mode=mode).list_for_tenant(tenant_id),
                "pages": pages_repository(mode=mode).list_for_tenant(tenant_id),
                "sites": sites_repository(mode=mode).list_for_tenant(tenant_id)}

    def readiness(self, tenant_id, record, mode):
        from stripe_link.domain.webinar_readiness import webinar_readiness
        from stripe_link.repositories.recording_probe import probe_recording
        # A recording on our own CDN is asked for (one bounded request); nothing else is fetched.
        return webinar_readiness(record, mode=mode, now=self.now(),
                                 recording_check=self._recording_check or probe_recording,
                                 **self.documents(tenant_id, mode))

    def now(self) -> int:
        import time
        return int((self.now_fn or time.time)())

    @property
    def leads(self):
        if self._leads is None:
            self._leads = leads_repository()
        return self._leads

    @property
    def sittings(self):
        if self._sittings is None:
            from stripe_link.repositories.sittings import sitting_store
            self._sittings = sitting_store()
        return self._sittings

    def audience(self, tenant_id, event_id, occurrence_id):
        from handlers.event_reminders import _registrants_for
        return _registrants_for(self.leads, tenant_id, occurrence_id, event_id)

    def announce(self, tenant_id, saved):
        """Work the notices the event owes. Best-effort here: the sweep finishes what this leaves."""
        if not saved.get("pending_notices"):
            return {"sent": 0, "failed": 0, "open": 0}
        from handlers.event_reminders import send_session_notice
        moment = self.now()
        send = self.notice_fn or send_session_notice
        return session_notices.settle_pending(
            self.sittings, self.events_repo, tenant_id=tenant_id, event=saved, owner=self.owner, now=moment,
            audience_for=lambda occurrence_id: [who for who in self.audience(tenant_id, saved.get("event_id"), occurrence_id)
                                                if _placed(who, occurrence_id)],
            send=lambda session, registrant, slot: send(saved, session, registrant, slot, tenant_id, now=moment))


def _placed(registrant, occurrence_id) -> bool:
    """A change is announced in the registration's OWN mode: it is signed by that mode's business
    identity. One with no recorded mode is reported and not mailed -- reading it as live would be a
    guess about which books a person belongs to (plans/WEBINAR_SALES.md §21.6)."""
    if registrant.get("stripe_mode"):
        return True
    logger.error("change to session %s not announced to registration %s: no recorded mode",
                 occurrence_id, registrant.get("lead_id"))
    return False


def _save(event, deps):
    try:
        incoming = parse_json_body(event)
        if not isinstance(incoming, dict):
            raise ValueError("The event must be a JSON object.")
        tenant_id = str(incoming.get("tenant_id") or "")
        # Read BEFORE the write: the save is decided against what it replaces.
        previous = deps.events_repo.get(tenant_id, str(incoming.get("event_id") or "")) if tenant_id else None
    except (ValueError, RepositoryError) as exc:
        return error_response(str(exc), code="invalid_event")
    now = deps.now()
    problem = _room_offer_problem(incoming, previous, resolve_stripe_mode(event), deps.catalog_for)
    if problem:
        # A clock with no price behind it has two ways out, and the editor offers both: the product to
        # edit is named so it can link straight to it.
        if problem.get("kind") == "clock":
            return error_response(problem["message"], code="room_offer_no_flash_price",
                                  extra={"product_id": problem.get("product_id", "")})
        return error_response(problem["message"], code="invalid_event")
    booked = []
    if previous is not None:
        # BEFORE the edit is applied: a session about to start, or running, is frozen from the event AS
        # IT WAS, so this save cannot change what the people in it see or pay (§14.2). The guarantee
        # does not rest on this succeeding -- every disclosing request freezes first too.
        try:
            from handlers.event_reminders import freeze_due_sessions
            freeze_due_sessions(previous, now=now, sittings=deps.sittings, catalog_for=deps.catalog_for,
                                leads_repo=_leads_for_freeze(deps._leads))
        except Exception as exc:  # noqa: BLE001
            logger.warning("sessions of %s not frozen before an edit: %s", previous.get("event_id"),
                           type(exc).__name__)
        booked = booked_sessions(previous, read_sessions(deps.sittings, tenant_id, previous, now=now), now=now)
    try:
        confirmed = "duration" in str(query_params(event).get("confirm") or "")
        decision = review(previous, incoming, booked, now=now, confirmed=confirmed)
        document = webinar_builder.with_run_lease(previous, decision["event"], now=now)
        validate_event(document)
        if document.get("builder") is not None:
            # Only a builder-made webinar: its list row flags a draft nobody has touched in 30 days (§8.2).
            document["updated_at"] = int(now)
        _status_change(event, deps, tenant_id, previous, document, booked)
        if not deps.events_repo.put_if_revision(document, expected=decision["expected"]):
            raise Refusal("event_changed", "This event was changed after you opened it. Reload it and make "
                                           "your change again; nothing was saved.")
    except (DocumentValidationError, ValueError, RepositoryError) as exc:
        return error_response(str(exc), code="invalid_event")

    # The event IS saved. Everything below is consequence, and none of it may unsay that.
    try:
        _republish_pages(document, deps.republish_fn)
    except Exception:  # noqa: BLE001
        logger.warning("pages of %s not re-rendered after a save", document.get("event_id"), exc_info=True)
    if previous is not None:
        try:
            # Announcing marks each mode's record of a cancelled session, which is what closes it to
            # new checkouts; only then are the open ones closed at Stripe.
            deps.announce(tenant_id, document)
            for row in decision["cancelled"]:
                _expire_for(deps, tenant_id, document, row["occurrence_id"])
            _announce_new_sitting(previous, document, deps.leads, now=now)
        except Exception as exc:  # noqa: BLE001 - the sweep finishes what is owed
            logger.warning("changes to %s not fully announced: %s", document.get("event_id"), type(exc).__name__)
    stored = deps.events_repo.get(tenant_id, str(document.get("event_id") or "")) or document
    return json_response({"event": stored}, status_code=201)


def _status_change(event, deps, tenant_id, previous, document, booked):
    """A webinar made in the builder is a draft until it is published, and the two changes of status
    are the only saves that are checked against more than the event itself (§8.2, §9.2). Raises Refusal.

    * **draft -> active** is refused unless the readiness checklist passes, in the mode the request is
      working in. This is the first half of publishing: the page is published only after it.
    * **active -> draft** is the second half of unpublishing: refused while a page showing the event is
      still published, or while anybody is booked on a session that has not finished.

    An event with no `status` was made in the Events editor and is unaffected: it is active, as it
    always was, and nothing here is asked of it.
    """
    stored_draft = previous is not None and is_draft(previous)
    if "status" not in document and not stored_draft:
        return
    was_draft = previous is None or stored_draft
    # Absent means active, so a save of a stored draft that merely LEAVES THE FIELD OUT is an activation
    # too, and is asked the same question. (Until 2026-12-17 it was waved through as "made in the Events
    # editor": the one way a draft could go live unchecked, and it matters more now that a draft's
    # schedule may be unfinished.)
    if not is_draft(document) and was_draft:
        mode = resolve_stripe_mode(event)
        result = deps.readiness(tenant_id, document, mode)
        if not result["ready"]:
            from stripe_link.domain.webinar_readiness import refusal_text
            raise Refusal("webinar_not_ready", refusal_text(result), extra={"readiness": result})
    elif is_draft(document) and previous is not None and not was_draft:
        still_booked = [row for row in booked if not row["cancelled"]]
        if still_booked:
            people = sum(row["registered"] for row in still_booked)
            raise Refusal("webinar_has_registrants",
                          f"{people} registration{'s' if people != 1 else ''} on sessions that have not "
                          "finished. Cancel those sessions first, so the people booked are told.")
        for mode in ("test", "live"):
            docs = deps.documents(tenant_id, mode)
            from stripe_link.domain.webinar_readiness import registration_offers, registration_products
            products = {str(row.get("product_id") or "")
                        for row in registration_products(document.get("event_id"), docs["products"])}
            offers = {str(row.get("offer_id") or "") for row in registration_offers(products, docs["offers"])}
            if any(str(page.get("offer_id") or "") in offers and str(page.get("status") or "") == "published"
                   for page in docs["pages"]):
                raise Refusal("webinar_page_published",
                              "A page showing this webinar is still published. Unpublish the page first.")


def _readiness(event, deps):
    """The checklist (§9.2), for the mode the dashboard is in, with what "published" means derived from
    the two documents it is made of -- never stored (§8.2)."""
    tenant_id, record = _tenant_event(event, deps)
    mode = resolve_stripe_mode(event)
    result = deps.readiness(tenant_id, record, mode)
    docs = deps.documents(tenant_id, mode)
    page = next((row for row in docs["pages"] if str(row.get("page_id") or "") == result["found"]["page_id"]), None)
    site = next((row for row in docs["sites"] if str(row.get("site_id") or "") == result["found"]["site_id"]), None)
    page_published = str((page or {}).get("status") or "") == "published"
    return json_response({
        **result, "event_status": "draft" if is_draft(record) else "active",
        "revision": int(record.get("revision") or 0),
        "page": None if page is None else {"page_id": page.get("page_id"), "status": page.get("status"),
                                           "short_code": page.get("short_code"),
                                           "slug": (page.get("route") or {}).get("slug")},
        "site": None if site is None else {"site_id": site.get("site_id"), "name": site.get("name")},
        "published": page_published and not is_draft(record),
    })


def _tenant_event(event, deps):
    tenant_id = tenant_id_from_event(event)
    event_id = str(path_params(event).get("event_id") or query_params(event).get("event_id") or "")
    if not tenant_id or not event_id:
        raise Refusal("missing_event", "tenant_id and event_id are required.", status=400)
    record = deps.events_repo.get(tenant_id, event_id)
    if not record:
        raise Refusal("not_found", "Event not found.", status=404)
    return tenant_id, record


def _deletion_refused(event, deps):
    """Deleting an event people are still booked on would strand them (§5.7). None when it may go."""
    try:
        tenant_id, record = _tenant_event(event, deps)
    except Refusal:
        return None                              # document_route reports a missing id or event
    now = deps.now()
    refusal = deletion_refusal(record, booked_sessions(record, read_sessions(deps.sittings, tenant_id, record, now=now),
                                                       now=now), now=now)
    if refusal is not None:
        raise refusal
    return None


def _list_sessions(event, deps):
    tenant_id, record = _tenant_event(event, deps)
    mode = resolve_stripe_mode(event)
    now = deps.now()
    records = read_sessions(deps.sittings, tenant_id, record, now=now)
    body = {"mode": mode, "revision": int(record.get("revision") or 0), "now": now,
            "sessions": session_list(record, records, mode=mode, now=now)}
    # THE EVENT'S FIGURES, in the mode asked for (plans/WEBINAR_SALES.md §9.3, P6): every session it
    # has ever had a record for in that mode, summed. The list above stops a few days back; this does not.
    from stripe_link.domain import webinar_performance, webinar_sales
    event_id = str(record.get("event_id") or "")
    mode_records = deps.sittings.query(tenant_id, webinar_sales.event_sittings_prefix(mode, event_id))
    body["performance"] = webinar_performance.event_performance(mode_records)
    # EARLIER SESSIONS (same rows, same function), so a finished session's figures and registrants stay
    # reachable after the list above has let it go.
    body["history"] = session_history(record, body["sessions"], mode_records, mode=mode, now=now)
    # BUYERS IN TOTAL, each registrant once however many places they bought in: one read of the event's
    # buyer records in this mode.
    people = webinar_performance.unique_buyers(
        deps.sittings.query(tenant_id, webinar_sales.event_buyers_prefix(mode, event_id)))
    for row in body["sessions"] + body["history"]["sessions"]:
        webinar_performance.with_unique_buyers(row.get("performance"), people.get(row["occurrence_id"], 0))
    webinar_performance.with_unique_buyers(body["performance"], sum(people.values()))
    # A RECOUNT, when asked for: one session's figures rebuilt from its registrations and orders, beside
    # what is stored. Reads only; nothing is corrected from here.
    wanted = str(((event or {}).get("queryStringParameters") or {}).get("recount") or "").strip()
    if wanted:
        from stripe_link.domain.leads import registrants_for_occurrence
        body["recount"] = webinar_performance.recount_report(
            deps.sittings, registrants_for_occurrence(deps.leads, tenant_id, wanted, event_id),
            tenant_id=tenant_id, mode=mode, event_id=event_id, occurrence_id=wanted)
    return json_response(body)


def _preview_schedule(event):
    """The sessions a schedule WOULD produce, before it is saved: the editor shows them as the tenant
    types, and shows the reason when the rule is not one that can be saved (§5.1)."""
    import time

    from stripe_link.domain.event_schedule import ScheduleError, is_recurring, next_sessions, session_id, validate

    try:
        body = parse_json_body(event)
    except ValueError as exc:
        return error_response(str(exc), code="invalid_event")
    schedule = body.get("schedule") if isinstance(body, dict) else None
    from stripe_link.domain.events import duration_seconds
    # The length as the event itself would have it: exact seconds when the form knows them.
    length = duration_seconds({key: body.get(key) for key in ("duration_seconds", "duration_minutes")}
                              if isinstance(body, dict) else {})
    now = int(time.time())
    try:
        validate(schedule, duration_seconds=length, now=now)
    except ScheduleError as exc:
        return error_response(str(exc), code="invalid_schedule")
    if not is_recurring({"schedule": schedule}):
        return json_response({"sessions": []})
    return json_response({"sessions": [{"occurrence_id": session_id(start), "starts_at": start,
                                        "timezone": str(schedule.get("timezone") or "")}
                                       for start in next_sessions(schedule, now=now, count=5)]})


def _cancel_session(event, deps):
    """Cancel one session (§5.7). Every step is safe to repeat, and pressing Cancel again on a
    cancelled session finishes whatever an earlier attempt left."""
    tenant_id, record = _tenant_event(event, deps)
    occurrence_id = str(path_params(event).get("occurrence_id") or "")
    now = deps.now()
    saved, session = session_notices.cancel_session(deps.sittings, deps.events_repo, tenant_id=tenant_id,
                                                    event=record, occurrence_id=occurrence_id, now=now)
    try:
        checkouts = _expire_for(deps, tenant_id, saved, occurrence_id, again=True)
    except Exception as exc:  # noqa: BLE001 -- the session IS cancelled; the sweep closes what is owed
        logger.warning("checkouts of %s not worked in the request: %s", occurrence_id, type(exc).__name__)
        checkouts = {"expired": 0, "left": 0, "paid": 0, "failed": 0, "deferred": True}
    told = deps.announce(tenant_id, saved)
    try:
        _republish_pages(saved, deps.republish_fn)
    except Exception:  # noqa: BLE001
        logger.warning("pages of %s not re-rendered after a cancellation", saved.get("event_id"), exc_info=True)
    stored = deps.events_repo.get(tenant_id, str(saved.get("event_id") or "")) or saved
    return json_response({"event": stored, "occurrence_id": occurrence_id, "notices": told, "checkouts": checkouts})


def _expire_for(deps, tenant_id, record, occurrence_id, *, again=False):
    """Close the cancelled session's open checkouts. What Stripe could not be asked about is kept on the
    session's record and the sweep asks again (`session_notices.work_expiry`)."""
    from stripe_link.checkout_expiry import expire_checkout
    expire = deps.expire_fn or expire_checkout
    closing = session_notices.work_expiry(
        deps.sittings, tenant_id=tenant_id, event=record, occurrence_id=occurrence_id,
        audience=[who for who in deps.audience(tenant_id, record.get("event_id"), occurrence_id)
                  if who.get("stripe_mode")],
        expire=lambda mode, session_id, cancelled_at: expire(tenant_id, mode, session_id, cancelled_at),
        now=deps.now(), again=again)
    if closing.get("reopened"):
        session_notices.owe_expiry(deps.events_repo, tenant_id=tenant_id, event_id=str(record.get("event_id") or ""),
                                   occurrence_id=occurrence_id)
    return {key: closing[key] for key in ("expired", "left", "paid", "failed")}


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
    from stripe_link.domain.events import next_occurrence, starts_at

    before = {str(row.get("occurrence_id") or "") for row in occurrences(previous)}
    fresh = [row for row in occurrences(saved)
             if str(row.get("occurrence_id") or "") not in before
             and str(row.get("status") or "scheduled") != "cancelled"
             and starts_at(row) > now]
    if not fresh:
        # A RECURRING event adds no rows: its next session comes from its rule. There is news exactly
        # when there was nothing to register for before this save and there is something now -- a
        # schedule given to an event that had run out, or changed to one that produces sessions again.
        upcoming = next_occurrence(saved, now=now)
        if upcoming is None or not upcoming.get("recurring") or next_occurrence(previous, now=now) is not None:
            return
        fresh = [upcoming]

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
    told: set[tuple[str, str]] = set()
    for lead in waiting:
        email = str((lead.get("fields") or {}).get("email") or "").strip()
        if not email:
            continue
        if not registration_mode(lead):
            logger.error("new session of %s not announced to registration %s: no recorded mode",
                         event_id, lead.get("lead_id"))
            continue
        try:
            # Somebody who asked twice is one person: told once, and both requests marked answered.
            person = (email.lower(), registration_mode(lead))
            if person not in told:
                _notify_new_sitting(saved, soonest, lead, tenant_id)
                told.add(person)
            write_lead_fields(leads_repo, lead, {"next_announced_at": int(now), "updated_at": int(now)})
        except Exception as exc:  # noqa: BLE001 - one bad address must not stop the rest
            logger.warning("new sitting not announced to a registrant of %s: %s", event_id, exc)


def _notify_new_sitting(saved, occurrence, lead, tenant_id):
    from stripe_link.domain.registration_email import next_sitting_announced
    from stripe_link.mailer import send_email
    from stripe_link.sender_identity import sending_identity

    identity = sending_identity(tenant_id, page_id=str(lead.get("page_id") or ""),
                                mode=registration_mode(lead))
    message = next_sitting_announced(saved, occurrence,
                                     name=str((lead.get("fields") or {}).get("name") or ""),
                                     brand=str(identity.get("business_name") or ""),
                                     reply_to=str(identity.get("reply_to") or ""))
    if not message["subject"]:
        return
    send_email(to=str((lead.get("fields") or {}).get("email") or ""), subject=message["subject"],
               html=message["html"], text=message["text"], tenant_id=tenant_id,
               from_name=identity["business_name"], reply_to=identity["reply_to"])
