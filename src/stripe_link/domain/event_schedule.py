"""The sessions a recurring schedule produces (plans/WEBINAR_SALES.md §5.1, §5.2).

Pure: a rule and a time range in, session starts out. Nothing is stored for a session nobody has booked,
so everything that needs one -- the page's picker, the registration check, the room -- asks here.

A scheduled session's id encodes its start (`occ_s<epoch>`), so an id can be checked against the rule
without anything having been stored: it is this event's session exactly when the rule produces that
instant. The id is never used alone as a key (§5.2).

The rules (§5.1):
  * weekly_times: the listed local times on the listed weekdays. 0 is Monday.
  * every_n_hours: from `first` to `last`, every N hours, RESTARTING EACH LOCAL DAY. A continuous count
    would drift by an hour twice a year.
  * A local time that does not exist that day (spring forward) is skipped.
  * A local time that occurs twice (fall back) yields one session, the earlier one.
  * Sessions may not overlap: the gap is at least the recording's length.
  * No more often than hourly.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MANUAL = "manual"
WEEKLY_TIMES = "weekly_times"
EVERY_N_HOURS = "every_n_hours"
KINDS = (MANUAL, WEEKLY_TIMES, EVERY_N_HOURS)
HOUR_STEPS = (1, 2, 3, 4, 6, 8, 12)
MAX_TIMES = 24
SESSIONS_SHOWN_DEFAULT = 3
SESSIONS_SHOWN_MAX = 5
MIN_GAP_SECONDS = 3600
# How far a render looks for sessions to show (§7.2), and how far ahead anything may be booked.
HORIZON_DAYS = 30
HORIZON_MAX_DAYS = 90

_ID = re.compile(r"^occ_s(\d{9,11})$")
_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ScheduleError(ValueError):
    """Why a schedule cannot be saved. The message is for the tenant."""


def schedule_of(event: Any) -> dict[str, Any]:
    raw = (event or {}).get("schedule") if isinstance(event, dict) else None
    return raw if isinstance(raw, dict) else {}


def kind(event: Any) -> str:
    """`manual` for every event written before schedules existed, and for anything unrecognised."""
    value = str(schedule_of(event).get("kind") or MANUAL)
    return value if value in KINDS else MANUAL


def is_recurring(event: Any) -> bool:
    return kind(event) != MANUAL


def revision(event: Any) -> int:
    try:
        return max(0, int(schedule_of(event).get("revision") or 0))
    except (TypeError, ValueError):
        return 0


def sessions_shown(event: Any) -> int:
    try:
        wanted = int((event or {}).get("sessions_shown") or SESSIONS_SHOWN_DEFAULT)
    except (TypeError, ValueError, AttributeError):
        wanted = SESSIONS_SHOWN_DEFAULT
    return min(SESSIONS_SHOWN_MAX, max(1, wanted))


def seat_limit(event: Any) -> int:
    """Seats in EACH session. 0 and absent mean unlimited."""
    try:
        return max(0, int((event or {}).get("seat_limit") or 0))
    except (TypeError, ValueError, AttributeError):
        return 0


def session_id(starts_at: int) -> str:
    return f"occ_s{int(starts_at)}"


def start_of(occurrence_id: Any) -> int:
    """The start a scheduled session's id encodes, or 0 for any other id."""
    found = _ID.match(str(occurrence_id or ""))
    return int(found.group(1)) if found else 0


def _zone(schedule: dict[str, Any]) -> ZoneInfo | None:
    try:
        return ZoneInfo(str(schedule.get("timezone") or ""))
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return None


def _minutes(text: Any) -> int | None:
    found = _TIME.match(str(text or ""))
    return int(found.group(1)) * 60 + int(found.group(2)) if found else None


def _day(text: Any) -> date | None:
    if not _DATE.match(str(text or "")):
        return None
    try:
        return date.fromisoformat(str(text))
    except ValueError:
        return None


def local_times(schedule: dict[str, Any]) -> list[int]:
    """Minutes after local midnight at which a day's sessions start, ascending. [] for a broken rule."""
    which = str(schedule.get("kind") or "")
    if which == WEEKLY_TIMES:
        times = {_minutes(t) for t in schedule.get("times") or []}
        return sorted(t for t in times if t is not None)
    if which == EVERY_N_HOURS:
        first, last = _minutes(schedule.get("first")), _minutes(schedule.get("last"))
        try:
            step = int(schedule.get("hours") or 0)
        except (TypeError, ValueError):
            step = 0
        if first is None or last is None or step not in HOUR_STEPS or last < first:
            return []
        return list(range(first, last + 1, step * 60))
    return []


def _weekdays(schedule: dict[str, Any]) -> set[int]:
    if str(schedule.get("kind") or "") == EVERY_N_HOURS and not schedule.get("days"):
        return set(range(7))
    return {int(d) for d in schedule.get("days") or [] if _whole(d) and 0 <= d <= 6}


def _whole(value: Any) -> bool:
    """A whole number, as JSON gives it (int) or as DynamoDB gives it back (Decimal). Never a bool."""
    from decimal import Decimal

    if isinstance(value, bool):
        return False
    return isinstance(value, int) or (isinstance(value, Decimal) and value == value.to_integral_value())


def _instant(zone: ZoneInfo, day: date, minutes: int) -> int | None:
    """The instant of a local wall time, or None when that time does not exist on that day.

    `fold=0` is the EARLIER of two when the time occurs twice. A time that does not exist is detected by
    the round trip: converted to UTC and back it lands on a different wall time.
    """
    local = datetime(day.year, day.month, day.day, minutes // 60, minutes % 60, tzinfo=zone, fold=0)
    back = local.astimezone(timezone.utc).astimezone(zone)
    if (back.hour, back.minute, back.day) != (local.hour, local.minute, local.day):
        return None
    return int(local.timestamp())


def sessions_between(schedule: Any, start: int, end: int) -> list[int]:
    """Every session start the rule produces with `start <= t < end`, ascending. [] for `manual`, for a
    rule that does not validate, and for an empty range."""
    schedule = schedule if isinstance(schedule, dict) else {}
    zone, times, weekdays = _zone(schedule), local_times(schedule), _weekdays(schedule)
    if zone is None or not times or not weekdays or int(end) <= int(start):
        return []
    first_day, last_day = _day(schedule.get("starts_on")), _day(schedule.get("ends_on"))
    day = datetime.fromtimestamp(int(start), zone).date() - timedelta(days=1)
    stop = datetime.fromtimestamp(int(end), zone).date() + timedelta(days=1)
    if first_day and day < first_day:
        day = first_day
    if last_day and stop > last_day:
        stop = last_day
    found: list[int] = []
    while day <= stop:
        if day.weekday() in weekdays:
            for minutes in times:
                instant = _instant(zone, day, minutes)
                if instant is not None and int(start) <= instant < int(end):
                    found.append(instant)
        day += timedelta(days=1)
    return sorted(set(found))


def produces(schedule: Any, starts_at: int) -> bool:
    """Whether the rule, as it stands, produces a session at exactly this instant."""
    moment = int(starts_at or 0)
    return bool(moment) and sessions_between(schedule, moment, moment + 1) == [moment]


def next_sessions(schedule: Any, *, now: int, count: int) -> list[int]:
    """The next `count` starts after `now`: 30 days ahead, extended to 90 at most until there are enough
    (§7.2). Fewer when the rule has no more to give."""
    found: list[int] = []
    for days in (HORIZON_DAYS, 60, HORIZON_MAX_DAYS):
        found = sessions_between(schedule, int(now) + 1, int(now) + days * 86_400)
        if len(found) >= count:
            break
    return found[:max(0, int(count))]


def _blank(value: Any) -> bool:
    return value is None or value == "" or value == []


def validate(schedule: Any, *, duration_minutes: int = 0, now: int, draft: bool = False,
             duration_seconds: int | None = None) -> None:
    """Raise `ScheduleError` unless this is a rule that can run (§5.1). `manual` (and absent) always can.

    The recording's length is `duration_seconds` (`events.duration_seconds`, exact) when the caller has
    it, else `duration_minutes` whole minutes.

    `draft` is a webinar still being set up (§8.2): its rule may be UNFINISHED. What has not been chosen
    yet -- no days, no times, no first and last start -- is not refused, because the schedule is one
    step of several and the draft is saved on leaving each of them. What HAS been chosen is held to the
    same rules as ever, and a finished rule is checked in full. Nothing reads a draft's sessions; the
    event is validated without `draft` the moment it is made active.
    """
    if schedule is None or schedule == {}:
        return
    if not isinstance(schedule, dict):
        raise ScheduleError("The schedule is not valid.")
    which = str(schedule.get("kind") or MANUAL)
    if which not in KINDS:
        raise ScheduleError("Choose how sessions repeat: on set days and times, or every few hours.")
    if which == MANUAL:
        return
    unfinished = False

    def chosen(value: Any, message: str) -> bool:
        """Whether this part of the rule has been filled in. Raises when it has not and must have been."""
        nonlocal unfinished
        if not _blank(value):
            return True
        if not draft:
            raise ScheduleError(message)
        unfinished = True
        return False

    if chosen(schedule.get("timezone"), "Choose the time zone the schedule runs in.") and _zone(schedule) is None:
        raise ScheduleError("Choose the time zone the schedule runs in.")
    for name in ("starts_on", "ends_on"):
        if schedule.get(name) not in (None, "") and _day(schedule.get(name)) is None:
            raise ScheduleError("Schedule dates must look like 2027-01-31.")
    first_day, last_day = _day(schedule.get("starts_on")), _day(schedule.get("ends_on"))
    if first_day and last_day and last_day < first_day:
        raise ScheduleError("The schedule ends before it starts.")
    if which == WEEKLY_TIMES:
        days, times = schedule.get("days"), schedule.get("times")
        if chosen(days, "Choose at least one day of the week.") \
                and (not isinstance(days, list) or len(_weekdays(schedule)) != len(days)):
            raise ScheduleError("Choose at least one day of the week.")
        if chosen(times, f"Choose between 1 and {MAX_TIMES} start times."):
            if not isinstance(times, list) or len(times) > MAX_TIMES:
                raise ScheduleError(f"Choose between 1 and {MAX_TIMES} start times.")
            if any(_minutes(t) is None for t in times) or len(local_times(schedule)) != len(times):
                raise ScheduleError("Start times must look like 19:00, each one once.")
    else:
        if chosen(schedule.get("hours"), "Sessions can repeat every 1, 2, 3, 4, 6, 8 or 12 hours.") \
                and (not _whole(schedule.get("hours")) or schedule.get("hours") not in HOUR_STEPS):
            raise ScheduleError("Sessions can repeat every 1, 2, 3, 4, 6, 8 or 12 hours.")
        ends = "Give the first and last start time of the day, like 08:00 and 22:00."
        if chosen(schedule.get("first"), ends) and chosen(schedule.get("last"), ends):
            first, last = _minutes(schedule.get("first")), _minutes(schedule.get("last"))
            if first is None or last is None:
                raise ScheduleError(ends)
            if last < first:
                raise ScheduleError("The last start time of the day is before the first.")
        if schedule.get("days") not in (None, []) and len(_weekdays(schedule)) != len(schedule.get("days") or []):
            raise ScheduleError("Days of the week are numbered 0 (Monday) to 6 (Sunday).")
    if unfinished:
        return
    # No overlap, measured rather than reasoned: a year of the rule's own sessions, clock changes
    # included, and the smallest gap between two of them.
    begin = int(now)
    if first_day:
        begin = max(begin, int(datetime(first_day.year, first_day.month, first_day.day, tzinfo=_zone(schedule)).timestamp()))
    starts = sessions_between(schedule, begin, begin + 366 * 86_400)
    if not starts:
        raise ScheduleError("This schedule produces no sessions in the next year.")
    gap = min((b - a for a, b in zip(starts, starts[1:])), default=None)
    if gap is not None:
        if gap < MIN_GAP_SECONDS:
            raise ScheduleError("Sessions can start at most once an hour.")
        length = int(duration_seconds) if duration_seconds else int(duration_minutes) * 60
        if gap < length:
            raise ScheduleError(
                f"Sessions would overlap: they start {gap // 60} minutes apart and the recording runs "
                f"{-(-length // 60)} minutes. Space them out or shorten the recording.")
