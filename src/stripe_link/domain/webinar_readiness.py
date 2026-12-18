"""Can this webinar be published, and if not, why (plans/WEBINAR_SALES.md §9.2).

One pure function. The management screen shows its answer as a checklist; the server asks it before an
event is made active and before a page showing a builder-made webinar is published, so the list a tenant
reads and the rule that refuses them cannot disagree.

Everything is found the way the rest of the system finds it (§4): the registration product is the one
whose `lead_capture.event_id` names the event; the registration offer is the one selling it; the page
is the one built on that offer; the Site is the one whose route map holds the page. The event's own
ledger (`event.builder.resources`) is NOT consulted: it records what the builder made, and a tenant may
have changed any of it in a native editor since.

The caller passes documents of ONE mode, the mode being published. Something that exists only in the
other mode is simply not there, which is what the "mode" row of §9.2 asks for.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from . import composition, downloads
from . import recording_check as recordings
from . import webinar_sales
from .event_schedule import ScheduleError
from .event_schedule import validate as validate_schedule
from .events import DELIVERY_AUTO, delivery, duration_seconds, open_occurrences
from .funnels import offer_product_ids, opportunities_from_offer

# The builder step that fixes each line (§8.1), so the screen can open it.
STEP_RECORDING, STEP_REGISTRATION, STEP_SALES, STEP_PAGE = 2, 3, 4, 5
PLAYABLE = (".mp4", ".webm", ".m4v", ".mov")


def _line(key: str, ok: bool, text: str, *, fix: str = "", step: int = 0, **extra: Any) -> dict[str, Any]:
    line = {"key": key, "ok": bool(ok), "text": text}
    if ok and extra.get("warning"):
        # Passes, and says something the tenant should know before they publish.
        line["warning"] = extra["warning"]
    if not ok:
        line["fix"] = fix
        line["step"] = step
        line.update({name: value for name, value in extra.items() if value})
    return line


# What a registration page cannot do without, as the page composer names them (composition_rules.json,
# `lead_event`): the inline form, and the element that shows an after-registration offer.
REGISTRATION_ELEMENT, AFTER_ELEMENT = "checkout_cta", "post_registration_offer"


def _page_shows(offer: Any, page: Any, element: str) -> bool:
    """Would the published page carry this element? Asked of the composer, which is what the renderer
    obeys: an element stored on the page and switched off is not on it."""
    return any(str(section.get("type") or "") == element
               for section in composition.compose_page(offer or {}, page or {}))


def _clock(seconds: int) -> str:
    """57:02, or 1:02:05 from an hour up: a recording's length as a player shows it."""
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


def _recording_state(url: str, check: recordings.RecordingCheck | None) -> str:
    """The check's answer, or UNAVAILABLE when there is no check or it broke: never a pass by default."""
    if check is None:
        return recordings.UNAVAILABLE
    try:
        state = check(url)
    except Exception:  # noqa: BLE001 - a broken check knows nothing, which is not the same as "fine"
        return recordings.UNAVAILABLE
    return state if state in recordings.STATES else recordings.UNAVAILABLE


def _live(document: Any) -> bool:
    return isinstance(document, dict) and str(document.get("status") or "active") != "archived"


def _mode_word(mode: str) -> str:
    return "live" if str(mode) == "live" else "test"


def registration_products(event_id: str, products: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Products whose form registers for this event, in any state."""
    wanted = str(event_id or "")
    return [product for product in products or []
            if wanted and str(((product or {}).get("lead_capture") or {}).get("event_id") or "") == wanted]


def _landing_product_ids(offer: Any) -> list[str]:
    ids = [str(row.get("product_id") or "") for row in opportunities_from_offer(offer or {})
           if str(row.get("stage") or "landing") == "landing"]
    return [product_id for product_id in ids if product_id] or offer_product_ids(offer or {})[:1]


def registration_offers(product_ids: set[str], offers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Offers whose landing item is one of these products."""
    return [offer for offer in offers or [] if product_ids.intersection(_landing_product_ids(offer))]


def site_of_page(page_id: str, sites: list[dict[str, Any]]) -> dict[str, Any] | None:
    for site in sites or []:
        for entry in ((site or {}).get("pages") or {}).values():
            if isinstance(entry, dict) and str(entry.get("page_id") or "") == str(page_id) \
                    and entry.get("enabled", True) is not False:
                return site
    return None


def _plain(value: Any) -> Any:
    """A stored document with its numbers as Python's own: whole `Decimal`s as `int`, the rest as `float`."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def webinar_readiness(event: dict[str, Any], *, products: list[dict[str, Any]], offers: list[dict[str, Any]],
                      pages: list[dict[str, Any]], sites: list[dict[str, Any]], mode: str, now: int,
                      recording_ready: bool | None = None,
                      recording_check: recordings.RecordingCheck | None = None) -> dict[str, Any]:
    """`{"ready": bool, "checks": [{key, ok, text, fix, step}], "found": {...ids}}`.

    `text` is what the line says, ticked or not; `fix` is what to do about a failing one; `step` is the
    builder step that does it. `recording_ready` is the caller's knowledge that the file is still being
    processed (False), when it has any; the function itself only reads the documents.

    `recording_check` answers whether a recording ON THE PLATFORM'S CDN is there (`recording_check.py`);
    the handlers pass the real one. It is asked of nothing else. With none given, a platform recording
    counts as NOT checked and the line fails: a check that was left out must not read as one that passed.
    A recording linked from elsewhere is never fetched from here and passes with a warning.
    """
    # STORED documents, so their numbers are DynamoDB's `Decimal`: a length of 60 is not an `int`, and
    # every whole-number check below (and the validators this calls) would read it as missing. Found on
    # DEV, where a finished webinar was told "The recording has no length" (2026-12-17).
    event = _plain(event or {})
    products, offers, pages, sites = (_plain(list(rows or [])) for rows in (products, offers, pages, sites))
    event_id = str(event.get("event_id") or "")
    by_id = {str(product.get("product_id") or ""): product for product in products or []}
    which = _mode_word(mode)
    checks: list[dict[str, Any]] = []

    # -- Recording ----------------------------------------------------------------------------------
    video = str(event.get("video_url") or "").strip()
    minutes = event.get("duration_minutes")
    seconds = event.get("duration_seconds")
    has_length = any(isinstance(value, int) and not isinstance(value, bool) and value > 0 for value in (minutes, seconds))
    length = _clock(duration_seconds(event))
    playable = video.lower().split("?")[0].split("#")[0].endswith(PLAYABLE)
    if delivery(event) != DELIVERY_AUTO:
        checks.append(_line("recording", False, "This event is not a recorded webinar.",
                            fix="Open it in the Events editor: only a recorded webinar is published from here.",
                            step=STEP_RECORDING))
    elif not video:
        checks.append(_line("recording", False, "There is no recording yet.",
                            fix="Upload the recording, or link to its file.", step=STEP_RECORDING))
    elif recording_ready is False:
        checks.append(_line("recording", False, "The recording is still being processed.",
                            fix="Publish once it has finished. You can keep working meanwhile.",
                            step=STEP_RECORDING))
    elif not playable:
        checks.append(_line("recording", False, "The recording is not a file that plays in a browser.",
                            fix="Use an MP4 or WebM file.", step=STEP_RECORDING))
    elif not has_length:
        checks.append(_line("recording", False, "The recording has no length.",
                            fix="Say how many minutes the recording runs.", step=STEP_RECORDING))
    elif not recordings.is_platform_recording(video):
        # Somebody else's server. Never fetched from here (§25.13); the tenant is told that, and the
        # builder itself checks that it loads in their browser before it offers Publish.
        checks.append(_line("recording", True, f"Recording linked from another site, {length}",
                            warning="Junior Bay has not checked this recording. Make sure it plays before you publish."))
    else:
        state = _recording_state(video, recording_check)
        if state == recordings.OK:
            checks.append(_line("recording", True, f"Recording ready, {length}"))
        elif state == recordings.MISSING:
            checks.append(_line("recording", False, "The recording is not available at its address.",
                                fix="It may still be processing, or it may have been removed. Open the recording step: "
                                    "it shows where the recording stands, and you can upload it again there.",
                                step=STEP_RECORDING, code="recording_missing"))
        elif state == recordings.NOT_VIDEO:
            checks.append(_line("recording", False, "The recording's address does not hold a video.",
                                fix="Upload the recording again.", step=STEP_RECORDING, code="recording_not_video"))
        else:
            checks.append(_line("recording", False, "The recording could not be checked just now.",
                                fix="Try again in a moment. This says nothing about the recording itself: "
                                    "the check did not get an answer.",
                                step=STEP_RECORDING, code="recording_unverified", temporary=True))

    # -- Schedule and sessions ----------------------------------------------------------------------
    schedule_error = ""
    try:
        validate_schedule(event.get("schedule"), duration_seconds=duration_seconds(event), now=int(now))
    except ScheduleError as exc:
        schedule_error = str(exc)
    if schedule_error:
        checks.append(_line("schedule", False, "The schedule cannot be used.", fix=schedule_error,
                            step=STEP_RECORDING))
    else:
        # Asked of the event AS IT WOULD BE once active: a draft offers no sessions, by definition.
        upcoming = open_occurrences({**event, "status": "active"}, now=int(now))
        if upcoming:
            checks.append(_line("sessions", True, "Sessions are scheduled"))
        else:
            checks.append(_line("sessions", False, "No upcoming session is open for registration.",
                                fix="Add a date, or change the schedule so that it produces sessions.",
                                step=STEP_RECORDING))

    # -- Registration product, offer, page ----------------------------------------------------------
    candidates = registration_products(event_id, products)
    usable = [product for product in candidates
              if _live(product) and str((product.get("lead_capture") or {}).get("action") or "") == "register_event"]
    registration_offer = None
    page = None
    site = None
    if not usable:
        text = ("The registration product is archived." if candidates
                else f"Registration is not set up in {which} mode.")
        checks.append(_line("registration", False, text,
                            fix="Finish the Registration step: it makes the free registration product.",
                            step=STEP_REGISTRATION))
    else:
        selling = registration_offers({str(product.get("product_id") or "") for product in usable}, offers)
        active = [offer for offer in selling if str(offer.get("status") or "active") == "active"]
        if not active:
            text = ("The registration offer is not active." if selling
                    else f"There is no registration offer in {which} mode.")
            checks.append(_line("registration", False, text,
                                fix="Finish the Landing page step: it makes the offer the page is built on.",
                                step=STEP_PAGE))
        else:
            checks.append(_line("registration", True, "Registration is set up"))
            offer_ids = {str(offer.get("offer_id") or "") for offer in active}
            built = [row for row in pages or []
                     if str(row.get("offer_id") or "") in offer_ids and _live(row)]
            # A page already on a Site first: that is the one the tenant means.
            built.sort(key=lambda row: 0 if site_of_page(str(row.get("page_id") or ""), sites) else 1)
            page = built[0] if built else None
            registration_offer = next((offer for offer in active
                                       if page and str(offer.get("offer_id") or "") == str(page.get("offer_id") or "")),
                                      active[0])

    if registration_offer is not None:
        if page is None:
            checks.append(_line("page", False, "There is no landing page for this webinar.",
                                fix="Finish the Landing page step.", step=STEP_PAGE))
        else:
            site = site_of_page(str(page.get("page_id") or ""), sites)
            if site is None:
                checks.append(_line("page", False, "The landing page is not on a Site.",
                                    fix="Choose the Site it belongs to in the Landing page step.", step=STEP_PAGE))
            elif not _page_shows(registration_offer, page, REGISTRATION_ELEMENT):
                # The page is built on the right offer and is on a Site, and nobody can register on it.
                checks.append(_line("page", False, "The landing page has no registration form.",
                                    fix=f"Switch \"{composition.element_label(REGISTRATION_ELEMENT)}\" back on "
                                        "in the page's editor: open the Landing page step and choose Open editor.",
                                    step=STEP_PAGE))
            else:
                checks.append(_line("page", True, f"Landing page is ready on {site.get('name') or 'your Site'}"))

        # -- Post-registration item, if the offer has one ---------------------------------------------
        try:
            after = webinar_sales.post_registration_item(registration_offer, by_id)
            staged = [str(row.get("product_id") or "") for row in opportunities_from_offer(registration_offer)
                      if str(row.get("stage") or "") == "post_registration"]
            missing = [product_id for product_id in staged if product_id and not _live(by_id.get(product_id))]
            if missing:
                checks.append(_line("post_registration", False,
                                    f"The product offered after registering is missing or archived in {which} mode.",
                                    fix="Choose another product in the Sales step, or switch that offer off.",
                                    step=STEP_SALES, product_id=missing[0]))
            elif staged and after is None:
                name = str((by_id.get(staged[0]) or {}).get("name") or "The product")
                checks.append(_line("post_registration", False,
                                    f"{name} has no after-registration price.",
                                    fix="Add one on the product, or switch the after-registration offer off.",
                                    step=STEP_SALES, product_id=staged[0]))
            elif after is not None and page is not None and not _page_shows(registration_offer, page, AFTER_ELEMENT):
                # Saved on the offer and absent from the page: it would be offered to nobody (§18.5).
                name = str(after["product"].get("name") or "The product")
                checks.append(_line("post_registration", False,
                                    f"{name} is set to be offered after registering, but the landing page has "
                                    f"no \"{composition.element_label(AFTER_ELEMENT)}\" element to show it.",
                                    fix="Save the Sales step again to add it, add it in the page's editor, or "
                                        "switch the after-registration offer off.",
                                    step=STEP_SALES, product_id=str(after["product"].get("product_id") or "")))
            elif after is not None:
                checks.append(_line("post_registration", True,
                                    f"{after['product'].get('name') or 'A product'} is offered after registering"))
        except webinar_sales.Unsupported as exc:
            checks.append(_line("post_registration", False, str(exc),
                                fix="Choose a digital product sold once, or switch the after-registration offer off.",
                                step=STEP_SALES))

    # -- Room offer and its clock, if enabled -------------------------------------------------------
    configured = webinar_sales.room_offer(event)
    if configured:
        room = next((offer for offer in offers or []
                     if str(offer.get("offer_id") or "") == configured["offer_id"]), None)
        timing = ""
        try:
            webinar_sales.validate_room_offer(event)
        except ValueError as exc:
            timing = str(exc)
        if room is None or not _live(room):
            checks.append(_line("room_offer", False,
                                f"The offer shown during the webinar is missing or archived in {which} mode.",
                                fix="Choose a product in the Sales step, or switch that offer off.", step=STEP_SALES))
        elif timing:
            checks.append(_line("room_offer", False, timing, fix="Change the timing in the Sales step.",
                                step=STEP_SALES))
        else:
            problem = {}
            try:
                products_of_room = {product_id: by_id[product_id] for product_id in offer_product_ids(room)
                                    if product_id in by_id}
                problem = webinar_sales.room_offer_check(event, room, products_of_room)
            except (webinar_sales.Unsupported, ValueError) as exc:
                problem = {"message": str(exc), "kind": "offer"}
            sold = {} if problem else webinar_sales.room_offer_item(room, products_of_room)["product"]
            if not problem and downloads.promises_file(sold) and not downloads.has_file(sold):
                # A download with nothing to download: the buyer would pay and receive a receipt (§18.5).
                # Asked only of a product the tenant called a download; a course, a membership or software
                # delivered another way is not held to a file.
                checks.append(_line("room_offer", False,
                                    f"{sold.get('name') or 'The product'} is a digital download with no file "
                                    "attached, so a buyer would receive nothing.",
                                    fix="Attach its file on the Products screen, or choose another product in "
                                        "the Sales step.",
                                    step=STEP_SALES, product_id=str(sold.get("product_id") or "")))
            elif not problem:
                checks.append(_line("room_offer", True, "The offer during the webinar is ready"))
            elif problem.get("kind") == "clock":
                checks.append(_line("clock", False, problem["message"],
                                    fix="Add one, or switch the limited-time price off for this webinar.",
                                    step=STEP_SALES, product_id=problem.get("product_id", "")))
            else:
                checks.append(_line("room_offer", False, problem["message"],
                                    fix="Choose another product in the Sales step, or switch that offer off.",
                                    step=STEP_SALES))

    found = {
        "registration_product_id": str((usable[0] if usable else {}).get("product_id") or ""),
        "registration_offer_id": str((registration_offer or {}).get("offer_id") or ""),
        "page_id": str((page or {}).get("page_id") or ""),
        "site_id": str((site or {}).get("site_id") or ""),
    }
    return {"ready": all(line["ok"] for line in checks), "checks": checks, "found": found, "mode": which}


def refusal_text(result: dict[str, Any]) -> str:
    """One sentence for a refused publish: the first thing to fix, and how many more there are."""
    failing = [line for line in result.get("checks") or [] if not line.get("ok")]
    if not failing:
        return ""
    first = failing[0]
    more = len(failing) - 1
    tail = "" if not more else f" ({more} more thing{'s' if more != 1 else ''} to fix.)"
    return f"This webinar is not ready to publish. {first['text']} {first.get('fix', '')}".strip() + tail
