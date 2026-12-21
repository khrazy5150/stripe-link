"""Lead-capture domain logic (pure — no I/O).

A lead is a visitor submitting the inline form CTA on a published landing page. This module holds the
pure pieces the handler composes: normalization, field validation against the product's declared
`lead_capture.fields[]`, spam/abuse checks, and document/notification shaping. See plans/LEAD_CAPTURE.md.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from typing import Any

SCHEMA_VERSION = "2026-05-29"

# The hidden honeypot field the form renders; real users never fill it, bots do.
HONEYPOT_FIELD = "company_website"

LEAD_STATUSES = {"new", "contacted", "qualified", "archived"}

# Guardrails on the public ingest payload.
MAX_FIELDS = 25
MAX_FIELD_NAME_LEN = 64
MAX_FIELD_VALUE_LEN = 2000


class LeadValidationError(ValueError):
    """Raised when a submission fails field validation (maps to HTTP 400)."""


def normalize_email(value: Any) -> str:
    return str(value or "").strip().lower()


def normalize_phone(value: Any) -> str:
    """Keep a leading + and digits only, so the same number normalizes consistently for lookup/erase."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    plus = "+" if raw.lstrip().startswith("+") else ""
    return plus + re.sub(r"\D", "", raw)


def is_spam(payload: dict[str, Any]) -> bool:
    """Honeypot gate: a real submit leaves HONEYPOT_FIELD empty. Cheap first line of defense."""
    return bool(str((payload or {}).get(HONEYPOT_FIELD) or "").strip())


def validate_and_extract_fields(submitted: dict[str, Any], declared_fields: list[dict[str, Any]]) -> dict[str, str]:
    """Validate the submitted `fields` against the product's declared lead_capture.fields[].

    Enforces: declared-only (unknown keys dropped), required-present, light type checks, size caps.
    Returns the cleaned field map. Raises LeadValidationError on the first hard failure.
    """
    if not isinstance(submitted, dict):
        raise LeadValidationError("Lead fields must be an object.")
    if len(submitted) > MAX_FIELDS:
        raise LeadValidationError("Too many fields submitted.")

    # Default schema when a product declares an action but no explicit fields: a single required email.
    declared = declared_fields or [{"name": "email", "type": "email", "required": True}]
    declared_by_name = {str(field.get("name") or "").strip(): field for field in declared if field.get("name")}

    cleaned: dict[str, str] = {}
    for name, field in declared_by_name.items():
        if len(name) > MAX_FIELD_NAME_LEN:
            continue
        raw = submitted.get(name)
        value = str(raw if raw is not None else "").strip()
        if len(value) > MAX_FIELD_VALUE_LEN:
            raise LeadValidationError(f"Field '{name}' is too long.")
        field_type = str(field.get("type") or "text").strip().lower()
        required = bool(field.get("required"))
        if not value:
            if required:
                raise LeadValidationError(f"Field '{name}' is required.")
            continue
        if field_type == "email" and "@" not in value:
            raise LeadValidationError(f"Field '{name}' must be a valid email address.")
        if field_type in {"phone", "tel"} and not re.search(r"\d", value):
            raise LeadValidationError(f"Field '{name}' must be a valid phone number.")
        cleaned[name] = value

    if not cleaned:
        raise LeadValidationError("At least one field is required.")
    return cleaned


def lead_id_for(tenant_id: str, offer_id: str, idempotency_key: str, *, now: int, token: str) -> str:
    """Deterministic id when the client sends an idempotency key (so retries resolve to the same lead);
    otherwise a fresh time-prefixed id. Sorting for listing is done on created_at, not the id."""
    key = str(idempotency_key or "").strip()
    if key:
        digest = hashlib.sha1(f"{tenant_id}|{offer_id}|{key}".encode("utf-8")).hexdigest()[:24]
        return f"lead_{digest}"
    return f"lead_{int(now)}_{token}"


def consent_record(entry: Any, *, ip: str, now: int, offer_id: str) -> dict[str, Any]:
    """Normalize one opt-in into a stored proof record. `entry` is the client's {granted, text} for a list."""
    entry = entry if isinstance(entry, dict) else {}
    return {
        "granted": bool(entry.get("granted")),
        "text": str(entry.get("text") or "").strip()[:MAX_FIELD_VALUE_LEN],
        "timestamp": int(now),
        "ip": str(ip or "")[:64],
        "method": "web_form",
        "source_offer_id": str(offer_id or ""),
    }


def build_consent(payload_consent: Any, *, ip: str, now: int, offer_id: str) -> dict[str, Any]:
    """Two independent, granular opt-ins (tenant list + Junior Bay platform list). Never bundled.
    The Junior Bay list additionally requires double-opt-in confirmation before it is honored."""
    payload_consent = payload_consent if isinstance(payload_consent, dict) else {}
    platform = consent_record(payload_consent.get("platform_marketing"), ip=ip, now=now, offer_id=offer_id)
    platform["double_opt_in_confirmed"] = False
    return {
        "tenant_marketing": consent_record(payload_consent.get("tenant_marketing"), ip=ip, now=now, offer_id=offer_id),
        "platform_marketing": platform,
    }


def build_lead_submission(
    *,
    tenant_id: str,
    lead_id: str,
    offer_id: str,
    page_id: str,
    fields: dict[str, str],
    consent: dict[str, Any],
    provenance: dict[str, Any],
    idempotency_key: str,
    now: int,
    event_id: str = "",
    occurrence_id: str = "",
    wants_next: bool = False,
    registrants_index: str = "",
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "document_type": "lead_submission",
        "tenant_id": tenant_id,
        "lead_id": lead_id,
        "offer_id": str(offer_id or ""),
        "page_id": str(page_id or ""),
        # A webinar registration is a LEAD (plans/WEBINAR.md §4): one list of people, one export, one
        # consent story, one place PII lives. These say WHICH session, which every reminder and join link
        # has to answer. Empty on an ordinary lead capture.
        "event_id": str(event_id or ""),
        "occurrence_id": str(occurrence_id or ""),
        # Asked to hear about the NEXT sitting of this event. Carries an event and no occurrence, which
        # is exactly what it means: none of the current ones suited.
        "wants_next": bool(wants_next),
        # SPARSE INDEX KEY, written only on a registration (plans/WEBINAR.md §10a). Without it "everyone
        # registered for Wednesday" means listing a tenant's entire lead history and filtering in memory.
        #
        # Sparse is what makes the index affordable: an ordinary lead capture carries no occurrence, so it
        # never enters the index and never pays for it. Only registrations do, which is the whole set the
        # query is ever asked about. Writing it HERE rather than in the repository keeps the generic
        # document repository generic -- one entity's index has no business in the class every entity
        # shares.
        # The sort key is the lead id -- unique within the sitting, and deliberately NOT a tenant key:
        # building one of those outside the repository is forbidden here (test_mode_scope_census), and
        # the tenant filter belongs in the query anyway, where `list_by_index` already applies it.
        # `registrants_index` is given for every NEW registration: tenant, mode and event are in it,
        # because a recurring session's id is its start time and two events, or two tenants, can start
        # at the same instant (plans/WEBINAR_SALES.md §5.2). The bare form is what older registrations
        # carry, and is still read.
        **({"GSI2PK": registrants_index or f"OCCURRENCE#{occurrence_id}", "GSI2SK": str(lead_id)}
           if str(occurrence_id or "").strip() else {}),
        "fields": fields,
        "email_normalized": normalize_email(fields.get("email")),
        "phone_normalized": normalize_phone(fields.get("phone")),
        "consent": consent,
        "status": "new",
        "provenance": provenance,
        "idempotency_key": str(idempotency_key or ""),
        # WHO IS WATCHING, on a page that has no idea who anybody is. A registrant clicks the link in
        # their confirmation mail days later; the page cannot ask them to sign in, because there are no
        # buyer accounts here and building some to count minutes would be the tail wagging the dog.
        #
        # So the mail carries this with the lead id, and the beacon reads the row and compares. The same
        # "the token dereferences server-side" shape the tip jar's manage link uses -- but with no token
        # table, because unlike a Stripe customer id the only thing this has to resolve to is the row it
        # already lives on. A lead id alone would not do: they are sequential enough to walk, and walking
        # them would let anyone write attendance onto a stranger's registration.
        "attend_token": secrets.token_urlsafe(16),
        "created_at": int(now),
        "updated_at": int(now),
    }


# How many seconds of drift between two beacons still counts as the same sitting. The player beacons on a
# shorter cycle than this, so an ordinary gap (a tab backgrounded, a flaky connection) is forgiven, while a
# visitor who closes the page and returns an hour later does not get the hour counted.
ATTENDANCE_GAP_SECONDS = 90


def attendance_token(lead: dict[str, Any] | None) -> str:
    return str((lead or {}).get("attend_token") or "")


def record_attendance(lead: dict[str, Any], *, position: int, now: int, until: int | None = None) -> dict[str, Any]:
    """Fold one beacon into a registrant's watch record. Returns the UPDATED lead; never mutates.

    `position` is where the player is in the recording, which is not the same as how long this person has
    been watching -- an auto-webinar seats a late arrival at the live edge, so someone joining forty
    minutes in starts at 2400 and has watched nothing. `watched_seconds` therefore accumulates the TIME
    BETWEEN BEACONS, not the position; `furthest_position` records how deep into the session they got.

    Keeping both is the point. Position alone says a late arrival saw the end; elapsed alone cannot tell a
    tenant whether anyone reached the pitch. Together they answer "did they stay, and how far in were
    they when they stopped".

    PRESENCE STOPS AT THE SESSION'S END (`until`, the server's own clock; §26.52). A beacon that arrives
    after it -- the live player's last report, a little late -- adds the time up to the end and no
    further, and does not move the position: nobody is in a room that has closed. One that would change
    nothing returns the SAME lead, so there is nothing to write, and one from a registration with no
    record yet does not start one. `until` is None for an event with no scheduled session, which is
    counted exactly as it always was.
    """
    previous = lead.get("attendance") if isinstance(lead.get("attendance"), dict) else {}
    last_seen = int(previous.get("last_seen_at") or 0)
    watched = int(previous.get("watched_seconds") or 0)
    late = until is not None and int(now) > int(until)
    at = int(until) if late else int(now)
    if late and (not previous or at <= last_seen):
        return lead
    # The first beacon of a sitting adds nothing: there is no interval to measure yet, and crediting one
    # would hand every drive-by visitor a free chunk of attendance.
    gap = at - last_seen
    if last_seen and 0 < gap <= ATTENDANCE_GAP_SECONDS:
        watched += gap
    furthest = int(previous.get("furthest_position") or 0)
    return {
        **lead,
        "attendance": {
            "watched_seconds": watched,
            "furthest_position": furthest if late else max(furthest, max(0, int(position))),
            "first_seen_at": int(previous.get("first_seen_at") or at),
            "last_seen_at": at,
        },
        "updated_at": int(now),
    }


# ---------------------------------------------------------------------------------------------------------
# Playback actually measured (plans/WEBINAR_SALES.md §26.42)
# ---------------------------------------------------------------------------------------------------------
#
# `attendance.watched_seconds` above is TIME IN THE ROOM and keeps that meaning. What follows is a second,
# separate measurement: the seconds the recording really advanced, as each page load counts them. It is
# kept apart from `attendance`, for the scheduled session (`live_playback`) and the replay
# (`replay_playback`), and it is a DURATION: it says nothing about which parts were played, is not unique
# coverage of the recording and is never a completion percentage.
#
# Each page load is a VISIT and reports its own cumulative count; the highest value per visit is kept, so
# a repeated or late-arriving beacon changes nothing. KNOWN LIMITS, accepted for the first release: two
# tabs playing at once each count, and a beacon delayed past the remembered consolidated visits counts
# as a new visit; both only up to the aggregate bound the caller passes.

LIVE_PLAYBACK = "live_playback"
REPLAY_PLAYBACK = "replay_playback"
PLAYBACK_VISITS_KEPT = 8             # visits remembered one by one; older ones are folded into `base`
PLAYBACK_CONSOLIDATED_KEPT = 32      # ids of folded visits still recognised, so a late beacon is not recounted
PLAYBACK_VISIT_SLACK_SECONDS = 10    # a visit cannot have played longer than it has existed, give or take this
_VISIT_ID_MAX = 24


def playback_visit_id(value: Any) -> str:
    """A visit id as the page sent it, or '' when it is not one (then nothing is measured)."""
    text = str(value or "")
    return text if 0 < len(text) <= _VISIT_ID_MAX and text.isalnum() else ""


def fold_playback(previous: Any, *, visit: str, played: int, now: int, bound: int,
                  position: int | None = None) -> dict[str, Any] | None:
    """Fold one visit's cumulative `played` seconds into a playback record. Returns the NEW record, or
    None when nothing changes (a duplicate, an older value, a visit already consolidated, no visit id).

    `bound` is the most this registration can have played in total by `now` (the caller's: the session's
    length and the time since admission; or the time since the replay was entered). The total is never
    above it and NEVER DECREASES: a visit folded away keeps counting through `base`.
    """
    visit = playback_visit_id(visit)
    if not visit:
        return None
    record = previous if isinstance(previous, dict) else {}
    visits = {str(k): dict(v) for k, v in (record.get("visits") or {}).items() if isinstance(v, dict)}
    done = [str(v) for v in (record.get("consolidated") or [])]
    base = max(0, int(record.get("base") or 0))
    if visit in done:
        return None                     # folded away already: what it played is in `base`
    try:
        played = max(0, int(played or 0))
    except (TypeError, ValueError):
        return None
    known = visits.get(visit)
    first_at = int(known["at"]) if known and known.get("at") is not None else int(now)
    played = min(played, max(0, int(now) - first_at) + PLAYBACK_VISIT_SLACK_SECONDS)
    furthest = max(int(record.get("furthest_position") or 0), max(0, int(position or 0)))
    if known and played <= int(known.get("p") or 0) and furthest == int(record.get("furthest_position") or 0):
        return None                     # a duplicate or an out-of-order beacon
    visits[visit] = {"p": max(played, int((known or {}).get("p") or 0)), "at": first_at}
    while len(visits) > PLAYBACK_VISITS_KEPT:
        oldest = min((key for key in visits if key != visit), key=lambda key: (int(visits[key].get("at") or 0), key))
        base += int(visits.pop(oldest).get("p") or 0)
        done = (done + [oldest])[-PLAYBACK_CONSOLIDATED_KEPT:]
    measured = base + sum(int(v.get("p") or 0) for v in visits.values())
    total = max(int(record.get("played_seconds") or 0), min(measured, max(0, int(bound))))
    return {"played_seconds": total, "base": base, "visits": visits, "consolidated": done,
            "furthest_position": furthest, "first_at": int(record.get("first_at") or now), "last_at": int(now),
            "rev": int(record.get("rev") or 0) + 1}


def playback_seconds(lead: Any, which: str) -> int | None:
    """Seconds of playback MEASURED for this registration, or None when it was never measured. None is
    not zero: a registration from before this measurement, or one on an older page, has no figure, and
    none is to be shown or averaged for it."""
    record = (lead or {}).get(which) if isinstance(lead, dict) else None
    if not isinstance(record, dict) or "played_seconds" not in record:
        return None
    return max(0, int(record.get("played_seconds") or 0))


def playback_summary(leads: Any, which: str) -> dict[str, Any]:
    """Playback across registrations: `{measured, of, total_seconds, average_seconds}`. The average is over
    the registrations that were measured, and None when none was."""
    rows = [lead for lead in leads or [] if isinstance(lead, dict)]
    values = [v for v in (playback_seconds(lead, which) for lead in rows) if v is not None]
    return {"measured": len(values), "of": len(rows), "total_seconds": sum(values) if values else None,
            "average_seconds": round(sum(values) / len(values)) if values else None}


def write_lead_fields(leads_repo, lead: dict[str, Any], fields: dict[str, Any]) -> None:
    """Write `fields` onto a stored registration and nothing else.

    A registration has several writers -- the watch beacon every thirty seconds, the payment webhook,
    checkout -- so none of them may put back the whole document it read: that restores what it read over
    what another wrote in between. The repository's narrow update is used where there is one; a
    repository without it (a test fake) gets the equivalent whole put.
    """
    narrow = getattr(leads_repo, "set_fields", None)
    if narrow is not None:
        narrow(str(lead.get("tenant_id") or ""), str(lead.get("lead_id") or ""), fields)
    else:
        leads_repo.put({**lead, **fields})


REGISTRATION_MODES = ("test", "live")


# Why a registration is refused before anything is written. Reasons, not sentences.
CONTEXT_UNVERIFIED = "context_unverified"
MODE_MISMATCH = "mode_mismatch"
PAGE_NOT_FOUND = "page_not_found"
PAGE_NOT_FOR_OFFER = "page_not_for_offer"
EVENT_NOT_ON_OFFER = "event_not_on_offer"


def registration_refusal(*, claimed_mode: str, served_mode: str, page: dict[str, Any] | None, offer_id: str,
                         event_id: str, products_by_id: dict[str, dict[str, Any]]) -> str:
    """"" when a webinar registration may be recorded in `served_mode`; otherwise why not.

    The mode is the SERVER's: the one our records say the page at the registration's address is served
    in. The request's own mode is only a claim compared with it, in both directions -- a test page
    claiming live and a live page claiming test are refused alike. And the things the request names must
    belong together in that mode: the page exists there and presents this offer, and the event is the one
    a product of this offer registers people for. (plans/WEBINAR_SALES.md §22.9)
    """
    if served_mode not in REGISTRATION_MODES:
        return CONTEXT_UNVERIFIED
    if str(claimed_mode or "").strip().lower() != served_mode:
        return MODE_MISMATCH
    if not page:
        return PAGE_NOT_FOUND
    offers = {str(page.get("offer_id") or "")} | {str((section or {}).get("offer_id") or "")
                                                 for section in page.get("sections") or [] if isinstance(section, dict)}
    if offer_id not in offers - {""}:
        return PAGE_NOT_FOR_OFFER
    events = {str(((product or {}).get("lead_capture") or {}).get("event_id") or "") for product in products_by_id.values()}
    if event_id not in events - {""}:
        return EVENT_NOT_ON_OFFER
    return ""


def registration_mode(lead: Any) -> str:
    """The Stripe mode a registration RECORDED, or "" when it recorded none.

    Never a default. A registration captured before the mode was stamped (2026-10-18) belongs to a mode
    nobody wrote down, and reading it as live -- which five call sites did -- signs a reminder with the
    live business identity and counts a test person among real ones. An unplaced registration is
    REPORTED and left out of everything that depends on the mode (reminders, cancellation notices,
    announcements) until its mode is established from evidence (plans/WEBINAR_SALES.md §21.6).
    """
    value = str((lead or {}).get("stripe_mode") or "").strip().lower()
    return value if value in REGISTRATION_MODES else ""


def registrants_for_occurrence(leads_repo, tenant_id: str, occurrence_id: str,
                               event_id: str = "") -> list[dict[str, Any]]:
    """Everyone registered for ONE sitting, by index rather than by filtering a tenant's whole history
    (plans/WEBINAR.md §10a).

    Falls back to the in-memory filter when the repository has no index query -- a fake in a test, or a
    deploy where the index is still backfilling. A GSI added to a live table is available immediately but
    populates in the background, so for a short while after the deploy a query would return fewer rows
    than exist, and returning half a registrant list is worse than being slow.

    Cancelled registrations are left out: somebody who gave the seat back is not coming, and reminding
    them is the one thing they explicitly asked not to happen.
    """
    rows: list[dict[str, Any]] = []
    wanted = str(occurrence_id or "")
    if hasattr(leads_repo, "list_by_index"):
        # Both key shapes: the scoped one every new registration carries, per mode, and the bare one of
        # registrations made before it. Read together and merged by id.
        partitions = [f"OCCURRENCE#{wanted}"]
        if event_id:
            partitions += [f"OCCURRENCE#{tenant_id}#{mode}#{event_id}#{wanted}" for mode in REGISTRATION_MODES]
        try:
            seen: dict[str, dict[str, Any]] = {}
            for partition in partitions:
                for lead in leads_repo.list_by_index(partition, index="GSI2", partition_attr="GSI2PK",
                                                     tenant_id=tenant_id):
                    seen.setdefault(str(lead.get("lead_id") or ""), lead)
            rows = list(seen.values())
        except Exception:  # noqa: BLE001 - an index problem must not cancel the mail it feeds
            rows = []
    if not rows:
        rows = [lead for lead in leads_repo.list_for_tenant(tenant_id)
                if str(lead.get("occurrence_id") or "") == wanted]
    # Matched on the EVENT as well, not just the sitting. The index narrows to one occurrence id, but
    # occurrence ids are generated per event rather than globally, so occurrence alone is a weaker match
    # than the filter this replaced -- and a reminder sent to somebody else's registrants is the kind of
    # mistake that is noticed by the people who receive it.
    wanted_event = str(event_id or "")
    return [lead for lead in rows
            if str(lead.get("status") or "") != "archived"
            and (not wanted_event or str(lead.get("event_id") or "") == wanted_event)]


def lead_display_name(lead: dict[str, Any]) -> str:
    fields = lead.get("fields") or {}
    return str(fields.get("name") or fields.get("email") or fields.get("phone") or "A visitor").strip()


def lead_notification(lead: dict[str, Any], tenant_id: str, now: int) -> dict[str, Any]:
    """Bell notification emitted on capture. Same shape as other emitters (booking/invoice)."""
    who = lead_display_name(lead)
    return {
        "schema_version": SCHEMA_VERSION,
        "document_type": "notification",
        "tenant_id": tenant_id,
        "notification_id": f"notif_lead_{lead.get('lead_id', '')}",
        "type": "lead",
        "severity": "info",
        "title": "New lead",
        "message": f"{who} submitted the form on your landing page.",
        "status": "unread",
        "sort_priority": 90,
        "related": {"lead_id": lead.get("lead_id", ""), "offer_id": lead.get("offer_id", "")},
        "action": {"label": "View leads", "route": "leads"},
        "created_at": int(now),
        "read_at": None,
        "archived_at": None,
    }


def lead_capture_fields(offer: dict[str, Any], products_by_id: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Resolve the declared form fields from the offer's primary lead-gen product."""
    for item in (offer or {}).get("items") or []:
        product = products_by_id.get(str((item or {}).get("product_id") or ""))
        capture = (product or {}).get("lead_capture")
        if isinstance(capture, dict):
            fields = capture.get("fields")
            return fields if isinstance(fields, list) else []
    return []
