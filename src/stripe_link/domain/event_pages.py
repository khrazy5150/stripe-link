"""The pages that show a scheduled event, and re-rendering them when the event changes.

A page is a pre-rendered artifact. What it says about its event -- the sittings on offer, the recording
that plays, the join link -- is read ONCE, at publish, and baked in (plans/AUTO_WEBINAR.md §1). Nothing
re-read it afterwards. So a tenant who uploaded their recording after publishing the registration page
kept a page that told every visitor "the host has not posted the link yet", and a tenant who added a
sitting kept a page that did not offer it, until they happened to re-save the page itself (found on a
real event, 2026-12-14). The Events screen gives no hint that a second save somewhere else is needed,
and it should not have to.

The page does not name its event. The chain is page -> offer -> product -> `lead_capture.event_id`, so
finding the pages means walking it backwards. All three are mode-scoped and the event is not, so the
walk is done once per mode: the same event is on the tenant's test page and their live one.

Same shape as the Collection cascade in `handlers/collections.py`, and it terminates for the same
reason: re-putting a page fires the publish stream, and nothing on the publish path writes an event.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable

from .funnels import offer_product_ids

logger = logging.getLogger(__name__)

MODES = ("test", "live")


def pages_showing_event(tenant_id: str, event_id: str, *, products_repo: Any, offers_repo: Any,
                        pages_repo: Any, drafts: bool = False) -> list[str]:
    """PUBLISHED page ids whose offer carries a product that registers for this event; with
    `drafts=True`, draft pages too.

    A DRAFT HAS AN ARTIFACT TOO: its stored preview, the page behind `/preview/{code}`. This used to
    say a draft "has no artifact to go stale", and skipped them. So a tenant who changed the schedule
    after the page existed kept a preview offering the old sessions, and a correction to the renderer
    never reached a draft whose page document was not itself re-saved (author's DEV acceptance test,
    2026-12-17, plans/WEBINAR_SALES.md §25.17). Saving the event asks for drafts; the horizon sweep,
    which renews what VISITORS are served, still asks only for published pages.
    """
    statuses = ("published", "draft") if drafts else ("published",)
    event_id = str(event_id or "").strip()
    if not tenant_id or not event_id:
        return []
    product_ids = {
        str(product.get("product_id") or "")
        for product in products_repo.list_for_tenant(tenant_id)
        if str(((product or {}).get("lead_capture") or {}).get("event_id") or "") == event_id
    }
    product_ids.discard("")
    if not product_ids:
        return []
    offer_ids = {
        str(offer.get("offer_id") or "")
        for offer in offers_repo.list_for_tenant(tenant_id)
        if product_ids.intersection(offer_product_ids(offer))
    }
    offer_ids.discard("")
    if not offer_ids:
        return []
    return [
        str(page.get("page_id") or "")
        for page in pages_repo.list_for_tenant(tenant_id)
        if str(page.get("offer_id") or "") in offer_ids
        and str(page.get("status") or "") in statuses
        and str(page.get("page_id") or "")
    ]


def _production_repositories(mode: str) -> tuple[Any, Any, Any]:
    from ..repositories.documents import offers_repository, pages_repository, products_repository

    return products_repository(mode=mode), offers_repository(mode=mode), pages_repository(mode=mode)


def republish_pages_for_event(tenant_id: str, event_id: str, *,
                              repositories_for: Callable[[str], tuple[Any, Any, Any]] | None = None,
                              now: int | None = None, modes: tuple[str, ...] = MODES) -> list[str]:
    """Ask for every published page showing this event to be rendered again, and the stored preview
    of every draft page showing it, in both modes (or only in `modes`). Returns `mode:page_id` for
    each request recorded.

    A REQUEST, NOT A RE-PUT (plans/WEBINAR_SALES.md §7.3). This used to read each page, stamp it and
    put it back, which is a read-modify-write on a document its tenant edits: a save between the read
    and the put was undone, and an unpublish between them was reversed. It now makes one narrow update
    per page -- `republish_requested_at`, only while the page is still published or still a draft --
    which reaches the publish stream exactly as the re-put did and can overwrite nothing. The stream
    renders the page AS STORED: a draft gets its preview and nothing is published.

    BEST-EFFORT, PER MODE AND PER PAGE. The event is already saved; a page that fails to re-render must
    not turn the tenant's save into an error they cannot act on, and must not stop the others.
    """
    repositories_for = repositories_for or _production_repositories
    stamp = int(now if now is not None else time.time())
    republished: list[str] = []
    for mode in modes:
        try:
            products_repo, offers_repo, pages_repo = repositories_for(mode)
            page_ids = pages_showing_event(tenant_id, event_id, products_repo=products_repo,
                                           offers_repo=offers_repo, pages_repo=pages_repo, drafts=True)
        except Exception:  # noqa: BLE001 - the save stands; finding its readers is the best-effort half
            logger.exception("events: could not find %s pages showing %s", mode, event_id)
            continue
        for page_id in page_ids:
            try:
                if request_republish(pages_repo, tenant_id, page_id, now=stamp, drafts=True):
                    republished.append(f"{mode}:{page_id}")
            except Exception:  # noqa: BLE001
                logger.exception("events: re-publish of %s page %s after %s changed failed",
                                 mode, page_id, event_id)
    return republished


def request_republish(pages_repo: Any, tenant_id: str, page_id: str, *, now: int, drafts: bool = False) -> bool:
    """One narrow, conditional request. A repository without the narrow update is refused rather than
    given a whole-document put: the whole point is that nothing is written back."""
    narrow = getattr(pages_repo, "request_republish", None)
    if narrow is None:
        raise RuntimeError("This pages repository cannot request a re-render without re-putting the page.")
    if drafts:
        return bool(narrow(tenant_id, page_id, now=int(now), drafts=True))
    return bool(narrow(tenant_id, page_id, now=int(now)))


# ---------------------------------------------------------------------------------------------------------
# The horizon (plans/WEBINAR_SALES.md §7.2)
# ---------------------------------------------------------------------------------------------------------
# A recurring event has no list of sessions, and a published page is a static file: it can only offer
# the sessions that were written into it. So a render BAKES the schedule some way ahead, says how far,
# and the sweep asks for a new render before that runs out.

HORIZON_DAYS = 30
HORIZON_MAX_DAYS = 90
HORIZON_MAX_SESSIONS = 300          # a page's size is bounded whatever the rule: hourly reaches ~12 days
RENEW_WHEN_DAYS_LEFT = 7
RENEW_WAIT_SECONDS = 3 * 15 * 60    # three sweeps: a request older than this did not produce a render
DAY = 86_400


def bake(event: Any, records: list[dict[str, Any]] | None, *, now: int) -> dict[str, Any]:
    """The event as ONE MODE'S page shows it: its sessions written out as plain rows, each with that
    mode's own seat count (§22.9: never the two modes' together).

    * A hand-added event keeps its rows; only the counts change.
    * A recurring event gets its rule's sessions for the next 30 days -- extended, to 90 at most, until
      there are `sessions_shown` to offer -- and every session booked in this mode that the rule no
      longer produces, marked closed, so its registrants' links keep working. `schedule` is removed
      from the copy and `baked_until` says how far it reaches: past it the page knows nothing.

    Cancelled sessions are left out. A full one stays (its registrants need it) and the picker, which
    asks the same registration rule the server does, does not offer it. `records` are this mode's
    session records; None means they could not be read, and the counts are then the event's own.
    """
    from . import webinar_sales
    from .event_schedule import is_recurring, schedule_of, sessions_between, sessions_shown
    from .events import duration_seconds, occurrences, rule_occurrence, starts_at

    if not isinstance(event, dict):
        return event
    by_id = {str(row.get("occurrence_id") or ""): row for row in records or [] if isinstance(row, dict)}
    moment = int(now)

    def counted(row: dict[str, Any]) -> dict[str, Any]:
        record = by_id.get(str(row.get("occurrence_id") or ""))
        if record is None and records is None:
            return row
        return {**row, "registered_count": webinar_sales.seats_taken(record, row if record is None else {})}

    if not is_recurring(event):
        baked = dict(event)
        rows = [counted(row) for row in occurrences(event)]
        on_event = {str(row.get("occurrence_id") or "") for row in rows}
        # Booked under a rule the event no longer has: kept by its record alone (§5.3).
        rows += _kept(event, by_id, on_event, moment)
        baked["occurrences"] = rows
        return baked

    schedule = schedule_of(event)
    wanted = sessions_shown(event)
    starts: list[int] = []
    days = HORIZON_DAYS
    while True:
        # From one recording-length back, so the session running now is there to be joined. Older ones
        # matter only to the people booked on them, and those come from the records below.
        starts = sessions_between(schedule, moment - duration_seconds(event),
                                  moment + days * DAY)[:HORIZON_MAX_SESSIONS]
        ahead = [start for start in starts if start > moment
                 and rule_occurrence(event, start)["status"] != "cancelled"]
        if len(ahead) >= wanted or days >= HORIZON_MAX_DAYS or len(starts) >= HORIZON_MAX_SESSIONS:
            break
        days = min(HORIZON_MAX_DAYS, days + HORIZON_DAYS)
    until = moment + days * DAY
    if len(starts) >= HORIZON_MAX_SESSIONS:
        until = starts[-1]                     # the cap, not the calendar, is where this page stops knowing
    rows = [counted(row) for row in (rule_occurrence(event, start) for start in starts)
            if row["status"] != "cancelled"]
    listed = {str(rule_occurrence(event, start)["occurrence_id"]) for start in starts}
    rows += _kept(event, by_id, listed, moment)
    baked = {key: value for key, value in event.items() if key != "schedule"}
    baked["occurrences"] = sorted(rows, key=starts_at)
    baked["baked_until"] = int(until)
    baked["baked_recurring"] = True
    return baked


def _kept(event: Any, by_id: dict[str, dict[str, Any]], known: set[str], now: int) -> list[dict[str, Any]]:
    """Sessions booked in this mode that the rows so far do not include and whose room is still open:
    one that has already run (its replay), or one an earlier rule produced and this one does not
    (closed to sign-ups, §5.3)."""
    from . import webinar_sales

    rows = []
    for occurrence_id, record in by_id.items():
        if occurrence_id in known:
            continue
        row = webinar_sales.session_for(event, occurrence_id, record)
        if row is None or str(row.get("status") or "") == "cancelled" or webinar_sales.closes_at(event, row) <= now:
            continue
        rows.append({**row, "registered_count": webinar_sales.seats_taken(record, {})})
    return rows


def baked_until(events_by_id: Any) -> int:
    """The EARLIEST horizon among the recurring events a page shows: when the page first runs out."""
    ends = [int(event.get("baked_until") or 0) for event in (events_by_id or {}).values()
            if isinstance(event, dict) and event.get("baked_recurring")]
    return min(ends) if ends else 0


def renewal_due(horizon_until: int, requested_at: int, *, now: int) -> str:
    """What the sweep does about one page's horizon: `""` (nothing), `"request"` (ask for a render),
    `"wait"` (asked recently; give the render time), or `"retry"` (asked three sweeps ago and the
    horizon has not moved: count a failure and ask again)."""
    if horizon_until and int(horizon_until) - int(now) >= RENEW_WHEN_DAYS_LEFT * DAY:
        return ""
    if not requested_at:
        return "request"
    age = int(now) - int(requested_at)
    if age < RENEW_WAIT_SECONDS:
        return "wait"
    return "retry"


def renew_horizon(event: Any, *, now: int, repositories_for: Callable[[str], tuple[Any, Any, Any]] | None = None,
                  horizon_of: Callable[[str, str, str], int] | None = None,
                  report: Callable[[str, str, str], None] | None = None) -> dict[str, int]:
    """For one RECURRING event: re-render each published page whose baked sessions run out within a
    week. `horizon_of(mode, tenant_id, page_id)` reads what the last render stamped on the artifact (0
    when it stamped nothing); `report(mode, page_id, reason)` is told of each page that did not renew.

    About one request per page every three weeks. A page whose tenant unpublished it is not requested:
    the request is conditional on the page still being published, so the sweep cannot put it back.
    """
    from .event_schedule import is_recurring

    result = {"requested": 0, "failed": 0}
    if not is_recurring(event) or horizon_of is None:
        return result
    tenant_id, event_id = str(event.get("tenant_id") or ""), str(event.get("event_id") or "")
    repositories_for = repositories_for or _production_repositories
    for mode in MODES:
        products_repo, offers_repo, pages_repo = repositories_for(mode)
        for page_id in pages_showing_event(tenant_id, event_id, products_repo=products_repo,
                                           offers_repo=offers_repo, pages_repo=pages_repo):
            page = pages_repo.get(tenant_id, page_id) or {}
            due = renewal_due(horizon_of(mode, tenant_id, page_id), int(page.get("republish_requested_at") or 0),
                              now=now)
            if due in ("", "wait"):
                continue
            if due == "retry":
                result["failed"] += 1
                if report is not None:
                    report(mode, page_id, "a re-render was requested and the page's sessions were not renewed")
            if request_republish(pages_repo, tenant_id, page_id, now=now):
                result["requested"] += 1
    return result
