"""Scheduled events — a webinar and its occurrences (plans/WEBINAR.md P1).

An **event** is the thing ("How to sell AI tools"); an **occurrence** is one running of it (Wednesday 7pm
EST, and again Friday 9:30am AEST for Australia). Registrations point at an occurrence, not at the event,
because "which one did they sign up for" is the question every reminder and every join link has to answer.

Pure logic: no repository, no clock of its own, no I/O. `now` is always passed in, so a test can stand on
either side of a start time without sleeping and the renderer can ask "is this open?" at publish time with
the same function the registration endpoint uses to refuse.
"""
from __future__ import annotations

from typing import Any

PROVIDERS = ("zoom", "webinarjam", "meet", "teams", "other")
OCCURRENCE_STATUSES = ("scheduled", "cancelled")

# Registration states, in the order the page cares about them.
OPEN = "open"
FULL = "full"
PASSED = "passed"
CANCELLED = "cancelled"

# What the SESSION is doing, which is a different question from whether you may still register.
# A webinar is a free event whose whole point is that people watch the presentation, so the page's job
# changes at the start time: before it collects a lead, during it pushes them at the join URL, after it
# says they missed it (author, 2026-10-14).
UPCOMING = "upcoming"
LIVE = "live"
ENDED = "ended"

# How long a session runs when the event does not say. Long enough that a page is not declaring a webinar
# over while the host is still talking, which is the failure that matters here.
DEFAULT_DURATION_MINUTES = 90


def duration_minutes(event: Any) -> int:
    try:
        minutes = int((event or {}).get("duration_minutes") or 0)
    except (TypeError, ValueError, AttributeError):
        minutes = 0
    return minutes if minutes > 0 else DEFAULT_DURATION_MINUTES


# The longest a session may be said to run. A bound, so a typo cannot hold a room open for a week.
MAX_DURATION_SECONDS = 24 * 3600


def duration_seconds(event: Any) -> int:
    """THE length of a session, in seconds. The one definition (plans/WEBINAR_SALES.md §25.13).

    `duration_seconds`, when the event has it, is the recording's own length (read from the file, rounded
    up to the second). An event without it -- every event saved before the field existed, and one whose length
    was typed in -- runs `duration_minutes` whole minutes. Everything that needs to know when a session
    is over, whether sessions overlap, whether an offer fits the recording or when a replay closes asks
    HERE, so the two fields cannot come to mean two lengths. `duration_minutes` is kept beside it (the
    seconds rounded up, enforced on save) for what only ever says "about N minutes".
    """
    raw = (event or {}).get("duration_seconds") if isinstance(event, dict) else None
    if raw is not None and not isinstance(raw, bool):
        try:
            seconds = int(raw)
        except (TypeError, ValueError):
            seconds = 0
        if seconds > 0 and seconds == raw:
            return seconds
    return duration_minutes(event) * 60


def minutes_for(seconds: int) -> int:
    """The whole minutes that hold this many seconds: 3422 (57:02) is 58."""
    return max(1, -(-int(seconds) // 60))


def ends_at(event: Any, occurrence: Any) -> int:
    """When this sitting finishes. 0 when it has no start."""
    start = starts_at(occurrence)
    return start + duration_seconds(event) if start else 0


def session_state(event: Any, occurrence: Any, *, now: int) -> str:
    """UPCOMING, LIVE, ENDED or CANCELLED -- what the PAGE should be doing right now.

    Deliberately separate from `registration_state`. That one answers "may this person still sign up";
    this one answers "is the thing happening". They disagree during the live window, which is the whole
    reason both exist: a session that has started is no longer registerable in the ordinary sense, but it
    is exactly when someone needs the join link put in front of them.
    """
    if str((occurrence or {}).get("status") or "scheduled") == "cancelled":
        return CANCELLED
    start = starts_at(occurrence)
    if not start:
        return ENDED
    moment = int(now)
    if moment < start:
        return UPCOMING
    return LIVE if moment < ends_at(event, occurrence) else ENDED


# How the session is DELIVERED (plans/AUTO_WEBINAR.md). `auto` plays a recording that starts on a
# schedule; `live` hands the visitor a join link to whatever provider is hosting it. Everything else about
# the two is identical -- the registration page, the leads, the reminders, the confirmation email -- which
# is the whole argument for auto being a delivery mode rather than a second kind of event.
# A webinar being set up in the builder is a DRAFT (plans/WEBINAR_SALES.md §8.2): it needs only a title,
# takes no registrations, gets no reminders, and no page showing it can be published. Absent means
# active, which is every event written before the field existed and every one made in the Events editor.
STATUS_DRAFT = "draft"
STATUS_ACTIVE = "active"
EVENT_STATUSES = (STATUS_DRAFT, STATUS_ACTIVE)


def is_draft(event: Any) -> bool:
    return str((event or {}).get("status") or "") == STATUS_DRAFT


DELIVERY_AUTO = "auto"
DELIVERY_LIVE = "live"
DELIVERY_MODES = (DELIVERY_AUTO, DELIVERY_LIVE)


def delivery(event: Any) -> str:
    """`auto` or `live`. **Absent means AUTO** (author, 2026-11-15: auto is the first kind of webinar a
    tenant creates).

    Note what that default does to events saved before this field existed: they become auto-webinars with
    no recording. That is deliberate and safe, because `render_event_live` already refuses to render a
    button that goes nowhere -- an auto event with no `video_url` falls back to the same honest "the host
    has not posted the link yet" block a live event with no `join_url` shows. The alternative default,
    `live`, would have been wrong the other way: it reads an explicit choice into events whose author never
    made one.
    """
    value = str((event or {}).get("delivery") or "").strip().lower()
    return value if value in DELIVERY_MODES else DELIVERY_AUTO


# The longest a replay may be offered. A bound, so a typo cannot publish a recording for a decade.
MAX_REPLAY_DAYS = 365


def replay_days(event: Any) -> int:
    """How many days after a sitting ends its registrants may watch it again. **0 means no replay**,
    which is what absent means and what every event saved before this field existed gets.

    Off unless the host turns it on, on purpose (plans/AUTO_WEBINAR.md §2). The scheduled start is what
    makes the registration page's urgency honest, and a replay nobody chose to offer quietly undoes it:
    "be there Friday at eight" is not true of a recording anyone can open on Saturday.
    """
    value = (event or {}).get("replay_days")
    if isinstance(value, bool):
        return 0
    try:
        days = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return min(max(days, 0), MAX_REPLAY_DAYS)


def replay_source(event: Any) -> str:
    """The recording a replay plays, or "" when there is none to offer.

    Only an AUTO event has one: its recording is the session. A live event ran in somebody else's room
    and left nothing here to play back.
    """
    if delivery(event) != DELIVERY_AUTO or not replay_days(event):
        return ""
    return str((event or {}).get("video_url") or "").strip()


def replay_until(event: Any, occurrence: Any) -> int:
    """The moment a sitting's replay closes. 0 when it has none."""
    end = ends_at(event, occurrence)
    if not end or not replay_source(event):
        return 0
    return end + replay_days(event) * 86_400


def joinable_until(event: Any, occurrence: Any) -> int:
    """The last moment somebody may still be let INTO a running session.

    `late_join_minutes` on the event, measured from the start. **0 (and absent) means the whole session**,
    which is what every event written before this field meant and what a live webinar still wants: a host
    who is talking would rather have a late arrival than an empty seat.

    It exists for the auto-webinar, where the recording is the same every time and the pitch is at the
    end. Walking somebody in two minutes before the close is worse than telling them they missed it --
    they see the ask without the argument, which is the one impression that cannot be repaired. The number
    is the TENANT's because only they know where their content turns, so there is deliberately no clever
    default: either they set one or everyone gets in.
    """
    start = starts_at(occurrence)
    if not start:
        return 0
    end = ends_at(event, occurrence)
    try:
        minutes = int((event or {}).get("late_join_minutes") or 0)
    except (TypeError, ValueError, AttributeError):
        minutes = 0
    if minutes <= 0:
        return end
    return min(end, start + minutes * 60)


def accepts_late_join(event: Any, occurrence: Any, *, now: int) -> bool:
    """Whether a visitor arriving right now may still be let in. Only meaningful while LIVE; a session
    that has not started or has ended is governed by `session_state`."""
    return int(now) < joinable_until(event, occurrence)


def elapsed_seconds(event: Any, occurrence: Any, *, now: int) -> int:
    """How far into the session we are, in seconds -- the position an auto-webinar's player seeks to.

    Clamped to the session: 0 before it starts, and never past its end. A viewer arriving forty minutes
    late joins forty minutes in, exactly as they would a live broadcast, which is the entire point of
    scheduling a recording. The caller decides what to do with it; this function has no opinion about
    whether the session is live (ask `session_state`).

    Returns 0 for an occurrence with no start, matching `session_state`'s treatment of the same case.
    """
    start = starts_at(occurrence)
    if not start:
        return 0
    end = ends_at(event, occurrence)
    return max(0, min(int(now), end) - start)


def live_occurrence(event: Any, *, now: int) -> dict[str, Any] | None:
    """The sitting happening right now, if one is. The page shows its join link above everything else."""
    for row in occurrences(event):
        if session_state(event, row, now=now) == LIVE:
            return row
    # A recurring event's sessions are not stored: the one running now started within the last
    # recording-length, and the rule says whether one did.
    for start in reversed(_rule_starts(event, int(now) - duration_seconds(event) + 1, int(now) + 1)):
        row = rule_occurrence(event, start)
        if session_state(event, row, now=now) == LIVE:
            return row
    return None


# ---- recurring sessions (plans/WEBINAR_SALES.md §5.1-§5.3) -----------------------------------------------
# A recurring event stores a RULE, not sessions. Everything below turns the rule into the same occurrence
# rows the rest of this module already reads, so a session nobody has booked needs no record anywhere.

CLOSED = "closed"                    # booked, but no longer on the schedule: it runs, and takes no sign-ups
MAX_CANCELLED_SESSIONS = 200


def _rule_starts(event: Any, start: int, end: int) -> list[int]:
    from .event_schedule import is_recurring, schedule_of, sessions_between

    return sessions_between(schedule_of(event), start, end) if is_recurring(event) else []


def cancelled_sessions(event: Any) -> set[str]:
    raw = (event or {}).get("cancelled_sessions") if isinstance(event, dict) else None
    return {str(item) for item in (raw or []) if isinstance(item, str) and item}


def rule_occurrence(event: Any, start: int) -> dict[str, Any]:
    """The occurrence row for the rule's session at `start`. The caller has established the rule
    produces it; this only gives it the shape a stored occurrence has."""
    from .event_schedule import schedule_of, seat_limit, session_id

    occurrence_id = session_id(start)
    return {"occurrence_id": occurrence_id, "starts_at": int(start),
            "timezone": str(schedule_of(event).get("timezone") or ""),
            "status": "cancelled" if occurrence_id in cancelled_sessions(event) else "scheduled",
            "capacity": seat_limit(event), "recurring": True}


def booked_occurrence(event: Any, sitting: Any) -> dict[str, Any] | None:
    """The occurrence row for a session that EXISTS ONLY AS ITS RECORD: it was booked under an earlier
    rule and the current one no longer produces it (§5.3). Kept exactly -- id, start, time zone -- and
    closed to new sign-ups. None when the record does not describe a session."""
    from .event_schedule import seat_limit

    if not isinstance(sitting, dict) or not sitting.get("occurrence_id") or not starts_at(sitting):
        return None
    occurrence_id = str(sitting["occurrence_id"])
    cancelled = str(sitting.get("status") or "") == "cancelled" or occurrence_id in cancelled_sessions(event)
    return {"occurrence_id": occurrence_id, "starts_at": starts_at(sitting),
            "timezone": str(sitting.get("timezone") or ""), "status": "cancelled" if cancelled else "scheduled",
            "capacity": seat_limit(event), "recurring": True, "closed": True}


def upcoming_rule_occurrences(event: Any, *, now: int, count: int) -> list[dict[str, Any]]:
    """The next `count` sessions the rule produces that are not cancelled, soonest first. It looks 30
    days ahead and extends to 90 at most (§7.2); more are asked for than wanted so that cancelled ones
    do not leave a short list."""
    from .event_schedule import is_recurring, next_sessions, schedule_of

    if not is_recurring(event) or count <= 0:
        return []
    skipped = cancelled_sessions(event)
    starts = next_sessions(schedule_of(event), now=int(now), count=count + len(skipped))
    return [rule_occurrence(event, start) for start in starts
            if rule_occurrence(event, start)["status"] != "cancelled"][:count]


def occurrences(event: Any) -> list[dict[str, Any]]:
    """Every occurrence on the event, as dicts. Anything that is not one is dropped rather than raising:
    a malformed row must not take the page down for the ones beside it."""
    raw = (event or {}).get("occurrences") if isinstance(event, dict) else None
    return [row for row in (raw or []) if isinstance(row, dict)]


def occurrence_by_id(event: Any, occurrence_id: Any) -> dict[str, Any] | None:
    wanted = str(occurrence_id or "").strip()
    if not wanted:
        return None
    for row in occurrences(event):
        if str(row.get("occurrence_id") or "") == wanted:
            return row
    # A recurring session's id encodes its start, so nothing needs to have been stored: it is this
    # event's session exactly when the rule, as it stands, produces that instant. An invented id, a
    # past rule's id and another event's id all fail here (a booked one is resolved from its record,
    # `booked_occurrence`).
    from .event_schedule import is_recurring, produces, schedule_of, start_of

    start = start_of(wanted)
    if start and is_recurring(event) and produces(schedule_of(event), start):
        return rule_occurrence(event, start)
    return None


def starts_at(occurrence: Any) -> int:
    try:
        return max(0, int((occurrence or {}).get("starts_at") or 0))
    except (TypeError, ValueError, AttributeError):
        return 0


def capacity(occurrence: Any) -> int:
    """0 means UNLIMITED, which is also what an absent capacity means. A tenant who clears the field is
    saying "no limit", not "nobody may register"."""
    try:
        return max(0, int((occurrence or {}).get("capacity") or 0))
    except (TypeError, ValueError, AttributeError):
        return 0


def registered_count(occurrence: Any) -> int:
    try:
        return max(0, int((occurrence or {}).get("registered_count") or 0))
    except (TypeError, ValueError, AttributeError):
        return 0


def seats_left(occurrence: Any) -> int | None:
    """Remaining seats, or None when the occurrence is uncapped. None is not 0 -- a page must be able to
    tell "unlimited" from "sold out", and they are the two states this most needs to distinguish."""
    limit = capacity(occurrence)
    if not limit:
        return None
    return max(0, limit - registered_count(occurrence))


def registration_state(occurrence: Any, *, now: int) -> str:
    """Whether this occurrence can still be registered for, and if not, why.

    Order matters: a CANCELLED occurrence reports cancelled even if it is also full and in the past,
    because that is the one a visitor needs explaining. Past beats full for the same reason -- "you missed
    it" is true and actionable, "it is full" invites them to wait for a seat that will never free up.
    """
    if str((occurrence or {}).get("status") or "scheduled") == "cancelled":
        return CANCELLED
    moment = starts_at(occurrence)
    if not moment or moment <= int(now):
        return PASSED
    if (occurrence or {}).get("closed"):
        return CLOSED
    left = seats_left(occurrence)
    if left is not None and left <= 0:
        return FULL
    return OPEN


def is_open(occurrence: Any, *, now: int) -> bool:
    return registration_state(occurrence, now=now) == OPEN


def open_occurrences(event: Any, *, now: int) -> list[dict[str, Any]]:
    """The ones a visitor may still choose, soonest first. Sorting here rather than trusting the stored
    order means a tenant who adds a session out of sequence still gets a sensible picker."""
    from .event_schedule import SESSIONS_SHOWN_MAX

    rows = [row for row in occurrences(event) if is_open(row, now=now)]
    # A recurring event has no end to list, so this is as many as a page may ever show (§5.1).
    rows += upcoming_rule_occurrences(event, now=now, count=SESSIONS_SHOWN_MAX)
    return sorted(rows, key=starts_at)


def next_occurrence(event: Any, *, now: int) -> dict[str, Any] | None:
    """The soonest occurrence still open, or None. This is what a page offers when the one the visitor
    came for has passed -- the case that justifies occurrences living inside the event."""
    upcoming = open_occurrences(event, now=now)
    return upcoming[0] if upcoming else None


def accepts_registration(event: Any, occurrence_id: Any, *, now: int) -> tuple[bool, str]:
    """May this registration be accepted? Returns (ok, reason).

    The server calls this; the page calls it too, at publish, to decide what to render. One function, so a
    page cannot invite a registration the endpoint will refuse. The reason is a STATE from this module, not
    a sentence -- the wording belongs to whatever is showing it.
    """
    occurrence = occurrence_by_id(event, occurrence_id)
    if occurrence is None:
        return False, "unknown"
    if is_draft(event):
        return False, CLOSED              # a draft is not open to anybody, whatever its sessions say
    state = registration_state(occurrence, now=now)
    return (state == OPEN), state


def record_registration(event: dict[str, Any], occurrence_id: Any) -> dict[str, Any]:
    """The event with that occurrence's `registered_count` incremented by one.

    Returns a NEW document rather than mutating: the caller writes it back, and a function that quietly
    edited the dict it was handed would make the write ordering impossible to follow.

    Read-compare-write, so two registrations landing in the same instant can both pass a capacity check
    and overbook by one. That is accepted for v1: the alternative is an atomic counter the document
    repository does not currently offer, and a webinar seat is not a seat on a plane.
    """
    updated = dict(event or {})
    rows = []
    wanted = str(occurrence_id or "").strip()
    for row in occurrences(updated):
        if str(row.get("occurrence_id") or "") == wanted:
            row = {**row, "registered_count": registered_count(row) + 1}
        rows.append(row)
    updated["occurrences"] = rows
    return updated


def release_registration(event: dict[str, Any], occurrence_id: Any) -> dict[str, Any]:
    """The event with that occurrence's `registered_count` decremented by one, never below zero.

    The mirror of `record_registration`, and clamped for the reason that one overbooks: the count is
    read-compare-write, so it can drift. A seat count that has drifted high is a door closed slightly
    early; a NEGATIVE one would make `seats_left` claim more room than the session has and reopen a
    session that is genuinely full. Drifting toward caution is the only safe direction here.
    """
    updated = dict(event or {})
    rows = []
    wanted = str(occurrence_id or "").strip()
    for row in occurrences(updated):
        if str(row.get("occurrence_id") or "") == wanted:
            row = {**row, "registered_count": max(0, registered_count(row) - 1)}
        rows.append(row)
    updated["occurrences"] = rows
    return updated


# When registrants are reminded, as minutes before the session. The day-before catches people who need to
# move something; the hour-before catches everyone else, and is the one that actually fills a room.
REMINDER_LEAD_MINUTES = (1440, 60)
EMAIL_CHANNEL = "email"


def _reminder_records(occurrence: Any) -> list[dict[str, Any]]:
    return [row for row in ((occurrence or {}).get("reminders") or []) if isinstance(row, dict)]


def reminder_sent(occurrence: Any, lead_minutes: int) -> bool:
    """Whether this notice is SETTLED -- delivered, or deliberately skipped because a more imminent one
    went instead. Both mean "do not send it", which is the only question the sweep asks."""
    return any(
        int(row.get("lead_minutes") or 0) == int(lead_minutes)
        and row.get("status") in ("sent", "superseded")
        for row in _reminder_records(occurrence)
    )


def due_reminder_leads(event: Any, occurrence: Any, *, now: int) -> list[int]:
    """Which lead times are due for this sitting right now, soonest-sent first.

    Derived from `starts_at` rather than planned ahead and stored. A stored schedule has to be rewritten
    whenever the tenant moves the session, and a missed sweep leaves it stale; deriving means the answer is
    always current and a sweep that does not run simply sends late rather than not at all.

    Nothing is due once the session has started -- a reminder arriving mid-session is noise, and the page
    is already showing the join link by then.
    """
    start = starts_at(occurrence)
    moment = int(now)
    if not start or moment >= start:
        return []
    if session_state(event, occurrence, now=moment) != UPCOMING:
        return []
    due = [
        lead for lead in REMINDER_LEAD_MINUTES
        if moment >= start - lead * 60 and not reminder_sent(occurrence, lead)
    ]
    # MOST IMMINENT FIRST. When several are due at once -- a session created an hour before it runs, or a
    # sweep that missed a window -- only the first is worth sending: "starts tomorrow" about a session
    # starting in thirty minutes is not a duplicate, it is wrong. The caller sends `[0]` and supersedes
    # the rest so they cannot fire later.
    return sorted(due)


def record_reminder(occurrence: dict[str, Any], lead_minutes: int, *,
                    now: int, status: str = "sent", recipients: int = 0) -> dict[str, Any]:
    """The occurrence with this reminder's outcome stamped on it. Returns a NEW dict, like every other
    writer here, so the caller controls when it is persisted."""
    rows = [row for row in _reminder_records(occurrence)
            if int(row.get("lead_minutes") or 0) != int(lead_minutes)]
    rows.append({
        "lead_minutes": int(lead_minutes),
        "channel": EMAIL_CHANNEL,
        "status": status,
        "sent_at": int(now),
        "recipients": int(recipients),
    })
    return {**occurrence, "reminders": rows}
