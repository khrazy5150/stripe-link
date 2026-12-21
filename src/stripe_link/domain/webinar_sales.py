"""Selling from a webinar (plans/WEBINAR_SALES.md P1): what a session may sell, what is frozen for it, who
may buy, and what is counted.

Four ideas, and each is here once.

**A sitting.** One booked running of an event in one Stripe mode. It is the record that holds what does
not belong on the event document: the session's frozen `terms`, its funnel counters, and one small record
per order. Kept in the events table beside its event, under its own key, so an event listing never sees it.

**Frozen terms** (§5.4, §14.2). From the first moment the server discloses a session's recording or offer
to anyone, that session's terms never change. Everything the room shows and everything checkout charges is
read from `terms`, not from the event, the offer or the product, which is why editing or archiving any of
them during a session changes nothing for the people in it. Written once, conditionally; the first writer
wins and every reader reads the winner.

**Authorization** (§6.2, §14.3). Identifiers authorize nothing. A registrant proves the token on their own
registration; the server then checks mode, session and terms, and chooses the price itself.

**Counting** (§9.3). A fact and its counter are written in one transaction, with the fact as the
condition, so a repeat adds nothing. Counters are a cache of the facts and `recount` rebuilds them.

Pure: no SDK, no clock, no I/O. Storage is reached through `SittingStore`.
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass, field
from typing import Any, Protocol

from stripe_link.domain import tips
from stripe_link.domain.events import (CANCELLED, DELIVERY_AUTO, ENDED, LIVE, UPCOMING, delivery,
                                        duration_seconds, ends_at, joinable_until, occurrence_by_id,
                                        replay_until, session_state, starts_at)
from stripe_link.domain.funnels import POST_REGISTRATION_CONTEXT, post_registration_offer
from stripe_link.domain.opportunities import STAGE_LANDING, stage_opportunities
from stripe_link.domain.pricing import (FLASH_CHECKOUT_LOCK_MARGIN_SECONDS, FLASH_CHECKOUT_LOCK_SECONDS,
                                        PricingError, context_paired_price, recurring_terms, resolve_offer)

# Where a purchase came from. Set by the server, never by the page (§6.3).
SOURCE_POST_REGISTRATION = "post_registration"
SOURCE_ROOM = "webinar_room"
SOURCE_REPLAY = "webinar_replay"
SOURCES = (SOURCE_POST_REGISTRATION, SOURCE_ROOM, SOURCE_REPLAY)

BASIS_REGULAR = "regular"
BASIS_FLASH = "flash"
BASES = (BASIS_REGULAR, BASIS_FLASH)

# The limited-time price (§6.1, P2). It is the product's own `flash_sale` price -- the context a page
# flash sale already uses -- paired to the standard price the room offer sells.
FLASH_CONTEXT = "flash_sale"
FLASH_MINUTES_MAX = 24 * 60
# How long a checkout opened at the limited-time price stays payable. Stripe's minimum for a Checkout
# Session's expiry is 30 minutes from ITS creation (probe, plans/evidence/webinar_p0_stripe_probe.md), and
# its clock is not ours, so the request carries a margin; Stripe refuses a session that asks for less.
# One lock for every flash price, page or room (domain/pricing.py).
FLASH_LOCK_SECONDS = FLASH_CHECKOUT_LOCK_SECONDS
FLASH_LOCK_MARGIN_SECONDS = FLASH_CHECKOUT_LOCK_MARGIN_SECONDS

# When freezing is ATTEMPTED. Not the guarantee: the guarantee is "before anything is disclosed" (§14.2).
FREEZE_LEAD_SECONDS = 30 * 60

# With no replay, how long the ended screen keeps its offer and the registrant's link keeps working.
ENDED_SCREEN_SECONDS = 24 * 60 * 60

BUTTON_LABEL_MAX = 40
DEFAULT_BUTTON_LABEL = "Get it now"

# What the room is doing for one registrant.
PHASE_UPCOMING = "upcoming"
PHASE_LIVE = "live"
PHASE_ENDED = "ended"          # over; replay not on offer (or not opened yet makes no difference to the server)
PHASE_REPLAY = "replay"        # over, and the replay window is open
PHASE_CLOSED = "closed"        # nothing left to watch or buy
PHASE_CANCELLED = "cancelled"
# Running, and this registration was never let in before the late-join cut-off. Said only to a registrant
# and only while the session runs: at its end the registration's phase is whatever the session's is.
PHASE_ENTRY_CLOSED = "entry_closed"

# Funnel stages a registrant passes once each (§9.3, §14.8). The scheduled session and the replay are
# never mixed. OPENING IS NOT WATCHING (§17.10): `replay_opened` is the registrant's link being opened
# while the replay is available, and `replay_watched` needs the recording to have actually played.
FLAGS = (
    "live_attended", "live_pitch", "live_offer_seen", "live_clicked",
    "replay_opened", "replay_watched", "replay_pitch", "replay_offer_seen", "replay_clicked",
    "post_registration_clicked",
    # AFTER THE SESSION, on the ended screen, without opening the replay (§26.42). Their own stages: being
    # on the ended screen is not replay engagement and is never counted as it.
    "after_session_offer_seen", "after_session_clicked",
    # A registration whose page was an OLDER RUNTIME while its session could be watched or bought from: its
    # playback is not measured and its replay engagement is not counted. Kept as history on the session, so
    # a session whose collection included it is never reported as fully measured.
    "older_runtime",
)

# What the room's page says it is (`rt` on every request). A page that does not say is an older one.
RUNTIME_VERSION = 2
# Stamped on a session's record when it is FROZEN by code that counts this way. Never added afterwards:
# a session frozen earlier stays unstamped for good, whatever is counted on it later.
METRICS_VERSION = 2
METRICS_CURRENT, METRICS_MIXED, METRICS_LEGACY = "current", "mixed", "legacy"
ENGAGEMENT_REPLAY = "replay"
# HOW LONG AFTER A SESSION ENDS, AND AFTER A REPLAY CLOSES, a page's last count of seconds played is still
# taken (§26.48). A page reports every thirty seconds and once more as it leaves; without this the seconds
# played just before the end are never recorded. It is a window for a NUMBER to arrive and for nothing
# else: admission, the recording, the replay, the offer and checkout all end exactly when they did before.
PLAYBACK_REPORT_GRACE_SECONDS = 60
# WHERE A PURCHASE'S CHECKOUT WAS STARTED (§26.43): analytics only, frozen when the checkout is created.
# `offer_source` keeps its two room values; this says which of three places it really was. No value means
# UNKNOWN -- an older page, or a checkout made before this existed -- and unknown is never guessed at.
ENGAGEMENT_LIVE, ENGAGEMENT_AFTER_SESSION = "live", "after_session"
ENGAGEMENTS = (ENGAGEMENT_LIVE, ENGAGEMENT_AFTER_SESSION, ENGAGEMENT_REPLAY)
ENGAGEMENT_CONTEXT = "engagement_context"

# How much of the recording must really have played, in one visit, to count as having watched it.
MIN_PLAYBACK_SECONDS = 5

# What a tenant reads. The keys say "live" because they were named for the session that runs at its
# scheduled time; an automated webinar has no live presenter, and no tenant-facing word may imply one
# (§15.3 refinement 7). Every screen that shows a stage takes its wording from here.
FLAG_LABELS = {
    "live_attended": "Attended scheduled session",
    "live_pitch": "Reached the offer in the scheduled session",
    "live_offer_seen": "Saw the offer in the scheduled session",
    "live_clicked": "Started checkout in the scheduled session",
    "replay_opened": "Opened the replay page",
    "replay_watched": "Watched the replay",
    "replay_pitch": "Reached the offer in the replay",
    "replay_offer_seen": "Saw the offer on the replay page",
    "replay_clicked": "Started checkout from the replay",
    "post_registration_clicked": "Started checkout after registering",
    "after_session_offer_seen": "Saw the offer after the session",
    "after_session_clicked": "Started checkout after the session",
    "older_runtime": "On an older page version",
}

SITTINGS = "sittings"
LEADS = "leads"
MARKERS = "markers"      # one per (mode, event, session, person): what makes "the same email twice" one seat
EVENTS = "events"        # the event document itself, only ever CHECKED here, never written


class Refused(Exception):
    """A registrant request the server will not honour. `message` is what the buyer is told."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class Unsupported(ValueError):
    """A product or offer a webinar cannot sell in this deliverable (§16). The message names why."""


# ---------------------------------------------------------------------------------------------------------
# Storage vocabulary
# ---------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Write:
    """One conditional write. A transaction is a list of these: all commit or none does.

    `table` is SITTINGS (key = a sort key from the helpers below), LEADS (key = the lead id), MARKERS
    (key = `marker_key`) or EVENTS (key = the event id; `check_only`).
    """
    table: str
    tenant_id: str
    key: str
    put: dict[str, Any] | None = field(default=None, hash=False)          # a whole new item
    set: dict[str, Any] = field(default_factory=dict, hash=False)         # attribute = value
    set_once: dict[str, Any] = field(default_factory=dict, hash=False)    # only where the attribute is absent
    add: dict[str, int] = field(default_factory=dict, hash=False)         # numeric counters
    append: dict[str, list] = field(default_factory=dict, hash=False)     # list attributes
    expect_new: bool = False                                               # the item must not exist
    expect_exists: bool = False                                            # the item must exist
    expect_absent: tuple[str, ...] = ()                                    # these attributes must not exist
    expect_equal: dict[str, Any] = field(default_factory=dict, hash=False)
    expect_not_equal: dict[str, Any] = field(default_factory=dict, hash=False)   # absent passes
    expect_below: dict[str, int] = field(default_factory=dict, hash=False)       # attribute < n; absent passes
    expect_above: dict[str, int] = field(default_factory=dict, hash=False)       # attribute > n; absent fails
    delete: bool = False                                                   # remove the item
    check_only: bool = False                                               # conditions, and no change


class Conflict(Exception):
    """A transaction did not commit because an expectation failed. `failed` holds the indexes of the
    writes whose own condition was false; every other write was fine and was not applied either."""

    def __init__(self, failed: list[int]):
        super().__init__(f"conditions failed at {failed}")
        self.failed = list(failed)


class SittingStore(Protocol):
    def get(self, tenant_id: str, key: str) -> dict[str, Any] | None: ...
    def query(self, tenant_id: str, prefix: str) -> list[dict[str, Any]]: ...
    def between(self, tenant_id: str, low: str, high: str) -> list[dict[str, Any]]: ...
    def transact(self, writes: list[Write]) -> None: ...


def sitting_key(mode: str, event_id: str, occurrence_id: str) -> str:
    """An occurrence id is never a key by itself (§5.2): the mode and the event travel with it."""
    return f"SITTING#{_mode(mode)}#{event_id}#{occurrence_id}"


def event_sittings_prefix(mode: str, event_id: str) -> str:
    return f"SITTING#{_mode(mode)}#{event_id}#"


# Sub-records use their own leading token, so a prefix read of a sitting's orders cannot also match the
# orders of a session whose id merely begins the same way, nor the sitting itself.
def orders_prefix(mode: str, event_id: str, occurrence_id: str) -> str:
    return f"SITTINGORDER#{_mode(mode)}#{event_id}#{occurrence_id}#"


def order_key(mode: str, event_id: str, occurrence_id: str, order_id: str) -> str:
    return orders_prefix(mode, event_id, occurrence_id) + str(order_id)


def buyers_prefix(mode: str, event_id: str, occurrence_id: str) -> str:
    return f"SITTINGBUYER#{_mode(mode)}#{event_id}#{occurrence_id}#"


def event_buyers_prefix(mode: str, event_id: str) -> str:
    """Every buyer record of the event in one mode, whatever the session: one read for the whole event."""
    return f"SITTINGBUYER#{_mode(mode)}#{event_id}#"


def buyer_key(mode: str, event_id: str, occurrence_id: str, source: str, lead_id: str) -> str:
    return buyers_prefix(mode, event_id, occurrence_id) + f"{source}#{lead_id}"


def _mode(mode: Any) -> str:
    value = str(mode or "").strip().lower()
    if value not in ("test", "live"):
        raise ValueError("A sitting is Stripe-mode-scoped: mode must be 'test' or 'live'.")
    return value


def _identity(tenant_id: str, mode: str, event_id: str, occurrence_id: str) -> dict[str, Any]:
    return {"document_type": "sitting", "tenant_id": tenant_id, "stripe_mode": _mode(mode),
            "event_id": event_id, "occurrence_id": occurrence_id, "status": "scheduled"}


# ---------------------------------------------------------------------------------------------------------
# Configuration: what may be sold (§16)
# ---------------------------------------------------------------------------------------------------------

def room_offer(event: Any) -> dict[str, Any] | None:
    """The event's room offer, normalized, or None when it has none."""
    raw = (event or {}).get("room_offer")
    if not isinstance(raw, dict) or not str(raw.get("offer_id") or "").strip():
        return None
    try:
        appears = int(raw.get("appears_at_seconds") or 0)
    except (TypeError, ValueError):
        appears = 0
    try:
        flash = int(raw.get("flash_minutes") or 0)
    except (TypeError, ValueError):
        flash = 0
    return {"offer_id": str(raw["offer_id"]).strip(), "appears_at_seconds": max(0, appears),
            "button_label": str(raw.get("button_label") or "").strip()[:BUTTON_LABEL_MAX],
            "flash_minutes": max(0, min(flash, FLASH_MINUTES_MAX))}


def validate_room_offer(event: Any) -> None:
    """The shape of `room_offer`, checked from the event alone. Raises ValueError with what to fix.

    The offer must FIT the recording (§5.1): revealed before the recording ends. What the offer sells is
    checked separately (`room_offer_item`), because that needs the offer and its product.
    """
    raw = (event or {}).get("room_offer")
    if raw in (None, {}):
        return
    if not isinstance(raw, dict):
        raise ValueError("Event room_offer must be an object.")
    if not str(raw.get("offer_id") or "").strip():
        raise ValueError("Event room_offer needs the offer to show.")
    appears = raw.get("appears_at_seconds", 0)
    if isinstance(appears, bool) or not isinstance(appears, (int, float)) or int(appears) != appears or appears < 0:
        raise ValueError("Event room_offer appears_at_seconds must be a whole number of seconds, 0 or more.")
    if delivery(event) != DELIVERY_AUTO:
        raise ValueError("Only a prerecorded webinar can show an offer in its room.")
    if int(appears) >= duration_seconds(event):
        raise ValueError("The offer must appear before the recording ends.")
    flash = raw.get("flash_minutes", 0)
    if flash is None:
        flash = 0
    if isinstance(flash, bool) or not isinstance(flash, (int, float)) or int(flash) != flash or flash < 0:
        raise ValueError("Event room_offer flash_minutes must be a whole number of minutes, 0 or more.")
    # The window belongs to the session (§6.1): once the recording is over the price is the regular one,
    # so a clock that would still be running then promises time the buyer will not get.
    if int(flash) and int(appears) + int(flash) * 60 > duration_seconds(event):
        raise ValueError("The limited-time price must end before the recording does. Shorten it, or show "
                         "the offer earlier.")
    label = raw.get("button_label")
    if label is not None and (not isinstance(label, str) or len(label.strip()) > BUTTON_LABEL_MAX):
        raise ValueError(f"Event room_offer button_label must be text of at most {BUTTON_LABEL_MAX} characters.")


def unsupported_reason(product: Any, price: Any) -> str:
    """Why this product at this price cannot be sold from a webinar, or "" when it can (§16.1)."""
    product = product or {}
    price = price or {}
    kind = str(product.get("product_type") or "").strip().lower()
    if kind != "digital":
        named = {"physical": "a physical product, which needs postage worked out at checkout",
                 "service": "a service, which needs a booking"}.get(kind, "not a digital product")
        return f"'{product.get('name') or 'This product'}' is {named}. A webinar can sell a digital product."
    if tips.is_tip_price(price):
        return "A pay-what-you-want price cannot be sold from a webinar."
    if recurring_terms(price):
        return "A subscription cannot be sold from a webinar. Use a one-time price."
    if int(price.get("unit_amount") or 0) <= 0:
        return "The price must be more than zero."
    return ""


def room_offer_item(offer: Any, products_by_id: dict[str, Any]) -> dict[str, Any]:
    """The one thing a room offer sells: {product, price, resolved}. Raises Unsupported otherwise.

    Resolved by the same `resolve_offer` checkout uses, so "what the room shows" and "what an ordinary
    visitor to this offer's own page would be charged by default" cannot be two different answers.
    """
    if not offer:
        raise Unsupported("That offer no longer exists.")
    landing = [item for item in stage_opportunities(offer, STAGE_LANDING)]
    if len(landing) != 1 or not str(landing[0].get("product_id") or ""):
        raise Unsupported("The room offer must sell exactly one product.")
    if landing[0].get("selectable_prices"):
        raise Unsupported("The room offer cannot ask the buyer to choose between prices.")
    try:
        resolved = resolve_offer(offer, products_by_id)
    except PricingError as exc:
        raise Unsupported(str(exc)) from exc
    line = (resolved.get("items") or [{}])[0]
    product = products_by_id.get(str(line.get("product_id") or "")) or {}
    price = next((p for p in product.get("prices") or [] if p.get("price_id") == line.get("price_id")), None)
    if not price:
        raise Unsupported("The room offer's price could not be found.")
    if str(price.get("context") or "standard") != "standard":
        raise Unsupported("The room offer must use the product's standard price.")
    reason = unsupported_reason(product, price)
    if reason:
        raise Unsupported(reason)
    return {"product": product, "price": price}


def flash_price(product: Any, regular: Any) -> tuple[dict[str, Any] | None, str]:
    """(the limited-time price paired to `regular`, "") or (None, why there is none).

    The product's `flash_sale` price for the same quantity, which is how a page flash sale pairs them
    (plans/SALES_FUNNELS.md). It must be something the room can sell and something a clock can honestly
    count down to: one charge, the same currency, and less than the regular price.
    """
    product, regular = product or {}, regular or {}
    # The same pairing a page's flash sale view and ordinary checkout use (domain.pricing).
    found = context_paired_price(product, regular, FLASH_CONTEXT)
    if found and found.get("active") is False:
        found = None
    name = product.get("name") or "This product"
    if not found:
        return None, (f"'{name}' has no flash sale price, so there is no limited-time price to show. Add a "
                      "flash sale price to the product, or turn the limited-time price off.")
    reason = unsupported_reason(product, found)
    if reason:
        return None, reason
    if str(found.get("currency") or "usd").lower() != str(regular.get("currency") or "usd").lower():
        return None, f"The flash sale price of '{name}' is in a different currency from its standard price."
    if int(found.get("unit_amount") or 0) >= int(regular.get("unit_amount") or 0):
        return None, (f"The flash sale price of '{name}' is not lower than its standard price, so there is "
                      "nothing to count down to. Lower it on the product, or turn the limited-time price off.")
    return found, ""


def room_offer_check(event: Any, offer: Any, products_by_id: dict[str, Any]) -> dict[str, str]:
    """Why this event's room offer cannot be saved as configured, or `{}` (§16.1, and the clock of §6.1).

    `{"message", "kind", "product_id"}`. `kind` is `offer` when the offer itself cannot be sold from a
    room, and `clock` when it can but the limited-time price has nothing behind it -- which has two ways
    out, and the editor offers both: give the product a flash sale price, or turn the limited time off.
    A clock with no price behind it is refused where it is set rather than saved and silently not shown.

    The Webinar Builder (P5) asks this same question at its Sales step; it must not grow its own.
    """
    configured = room_offer(event)
    if not configured:
        return {}
    try:
        item = room_offer_item(offer, products_by_id)
    except Unsupported as exc:
        return {"message": str(exc), "kind": "offer", "product_id": ""}
    if configured["flash_minutes"]:
        why = flash_price(item["product"], item["price"])[1]
        if why:
            return {"message": why, "kind": "clock", "product_id": str(item["product"].get("product_id") or "")}
    return {}


def room_offer_problem(event: Any, offer: Any, products_by_id: dict[str, Any]) -> str:
    return room_offer_check(event, offer, products_by_id).get("message", "")


def post_registration_item(offer: Any, products_by_id: dict[str, Any]) -> dict[str, Any] | None:
    """What a registration offer sells the moment someone registers, or None. Raises Unsupported when the
    product carries a `post_registration` price that a webinar cannot sell."""
    found = post_registration_offer(offer or {}, products_by_id)
    if not found:
        return None
    reason = unsupported_reason(found["product"], found["price"])
    if reason:
        raise Unsupported(reason)
    return {"product": found["product"], "price": found["price"]}


# ---------------------------------------------------------------------------------------------------------
# Frozen terms
# ---------------------------------------------------------------------------------------------------------

def _price_terms(price: dict[str, Any]) -> dict[str, Any]:
    return {"price_id": str(price.get("price_id") or ""),
            "stripe_price_id": str(price.get("stripe_price_id") or ""),
            "unit_amount": int(price.get("unit_amount") or 0),
            "currency": str(price.get("currency") or "usd").lower()}


def build_terms(event: Any, offer: Any, products_by_id: dict[str, Any] | None, *, now: int,
                recording_reachable: bool | None = None) -> dict[str, Any]:
    """What a session is frozen with (§16.3). Small on purpose: no document is copied.

    A room offer that cannot be sold freezes as NO offer, with the reason kept for the tenant: the room
    then shows no card, which is the only honest thing to show for something checkout would refuse.
    """
    terms: dict[str, Any] = {
        "frozen_at": int(now),
        "recording": {"url": str((event or {}).get("video_url") or "").strip()
                      if delivery(event) == DELIVERY_AUTO else "",
                      "duration_seconds": duration_seconds(event)},
        "offer": None,
    }
    if recording_reachable is not None:
        terms["recording"]["reachable"] = bool(recording_reachable)
    configured = room_offer(event)
    if not configured:
        return terms
    try:
        item = room_offer_item(offer, products_by_id or {})
    except Unsupported as exc:
        terms["offer_problem"] = str(exc)
        return terms
    product, price = item["product"], item["price"]
    terms["offer"] = {
        "offer_id": configured["offer_id"],
        "product_id": str(product.get("product_id") or ""),
        "product_name": str(product.get("name") or ""),
        "regular": _price_terms(price),
        "appears_at_seconds": configured["appears_at_seconds"],
        "button_label": configured["button_label"] or DEFAULT_BUTTON_LABEL,
    }
    # The clock is frozen only with a price behind it. A product whose flash sale price was removed since
    # the event was saved freezes with the regular price alone, and the reason is kept for the tenant.
    if configured["flash_minutes"]:
        limited, why = flash_price(product, price)
        if limited:
            terms["offer"]["flash"] = _price_terms(limited)
            terms["offer"]["flash_minutes"] = configured["flash_minutes"]
        else:
            terms["clock_problem"] = why
    return terms


def offer_window(event: Any, occurrence: Any, offer: Any) -> tuple[int, int]:
    """(appears_at, flash_ends) of a frozen offer, as moments (§6.1). `flash_ends` is 0 with no clock.

    Both belong to the SESSION, not to the viewer: a refresh does not restart the clock and a late
    arrival gets what is left of it. The window never outlasts the recording.
    """
    offer = offer or {}
    appears = starts_at(occurrence) + int(offer.get("appears_at_seconds") or 0)
    minutes = int(offer.get("flash_minutes") or 0)
    if not minutes or not (offer.get("flash") or {}).get("unit_amount"):
        return appears, 0
    return appears, min(appears + minutes * 60, ends_at(event, occurrence))


def flash_open(event: Any, occurrence: Any, offer: Any, *, now: int) -> bool:
    """Is the limited-time price on sale at this instant? Only while the session itself is running."""
    appears, ends = offer_window(event, occurrence, offer)
    return bool(ends) and session_phase(event, occurrence, now=now) == PHASE_LIVE and appears <= int(now) < ends


def is_frozen(sitting: Any) -> bool:
    """LOCKED means this, and only this: the terms are stored. Never a countdown (§15.1)."""
    return isinstance((sitting or {}).get("terms"), dict)


def due_for_freezing(event: Any, occurrence: Any, *, now: int) -> bool:
    """A booked session the sweep should freeze now: it starts within the lead time, or has started and
    could still be watched or bought from."""
    return session_phase(event, occurrence, now=now) not in (PHASE_CANCELLED, PHASE_CLOSED) \
        and starts_at(occurrence) - int(now) <= FREEZE_LEAD_SECONDS


def freeze_write(tenant_id: str, mode: str, event_id: str, occurrence: Any, terms: dict[str, Any],
                 *, seats: int = 0) -> Write:
    occurrence_id = str((occurrence or {}).get("occurrence_id") or "")
    return Write(SITTINGS, tenant_id, sitting_key(mode, event_id, occurrence_id),
                 set={"terms": terms, "starts_at": starts_at(occurrence), "metrics_version": METRICS_VERSION},
                 set_once=_identity(tenant_id, mode, event_id, occurrence_id),
                 add={SEATS: int(seats)} if seats else {},
                 expect_absent=("terms",))


SEATS = "registered"   # registrations holding a seat in THIS mode's session


def materialize_write(tenant_id: str, mode: str, event_id: str, occurrence: Any, *, seats: int = 0) -> Write:
    """The session's record in ONE mode, created if it is not there and otherwise only counted on."""
    occurrence_id = str((occurrence or {}).get("occurrence_id") or "")
    return Write(SITTINGS, tenant_id, sitting_key(mode, event_id, occurrence_id),
                 set_once={**_identity(tenant_id, mode, event_id, occurrence_id),
                           "starts_at": starts_at(occurrence)},
                 add={SEATS: int(seats)} if seats else {})


def _own_seats(sitting: Any) -> int | None:
    if not (isinstance(sitting, dict) and SEATS in sitting):
        return None
    try:
        return max(0, int(sitting.get(SEATS) or 0))
    except (TypeError, ValueError):
        return 0


def seats_taken(sitting: Any, occurrence: Any, other: Any = None) -> int:
    """Seats taken in ONE mode.

    That mode's own count, where it has one. Where it has none, the event's shared count LESS the seats
    the other mode is known to hold: the event still counts every registration in both modes, so what is
    left over is this mode's, plus any registration made before modes were counted apart. Those older
    ones cannot be placed, and are counted against both modes -- which can only close a door early, never
    let a test registration open a real seat (plans/WEBINAR_SALES.md §21.5).
    """
    own = _own_seats(sitting)
    if own is not None:
        return own
    try:
        shared = max(0, int((occurrence or {}).get("registered_count") or 0))
    except (TypeError, ValueError):
        shared = 0
    return max(0, shared - (_own_seats(other) or 0))


def event_as_booked_in(event: Any, occurrence_id: Any, sitting: Any, other: Any = None) -> dict[str, Any]:
    """The event with ONE session's seat count replaced by the count of the mode being asked about, so
    the single acceptance rule (`events.accepts_registration`) answers for that mode. `other` is the
    other mode's record of the same session."""
    wanted = str(occurrence_id or "")
    rows = []
    for row in (event or {}).get("occurrences") or []:
        if isinstance(row, dict) and str(row.get("occurrence_id") or "") == wanted:
            row = {**row, "registered_count": seats_taken(sitting, row, other)}
        rows.append(row)
    return {**(event or {}), "occurrences": rows}


def book_session(store: SittingStore, *, tenant_id: str, mode: str, event: Any, occurrence: Any,
                 offers_repo: Any, products_repo: Any, now: int) -> dict[str, Any]:
    """A registration in `mode` gives the session its record in THAT mode, takes a seat there, and
    touches no other mode.

    This is what makes a mode "in use" (plans/WEBINAR_SALES.md §21.6): the sweep freezes and reminds only
    sessions that have a record, so nothing operational is ever written for a mode nobody registered in.
    Inside the freeze window the record is created WITH its frozen terms and its first seat in ONE
    conditional write -- there is no moment at which a session about to start exists unfrozen. If the
    session is already frozen, only the seat is written.
    """
    event_id = str((event or {}).get("event_id") or "")
    key = sitting_key(mode, event_id, str((occurrence or {}).get("occurrence_id") or ""))
    if delivery(event) == DELIVERY_AUTO and due_for_freezing(event, occurrence, now=now) \
            and not is_frozen(store.get(tenant_id, key)):
        terms = session_terms(tenant_id, event, offers_repo=offers_repo, products_repo=products_repo, now=now)
        try:
            store.transact([freeze_write(tenant_id, mode, event_id, occurrence, terms, seats=1)])
            return store.get(tenant_id, key) or {}
        except Conflict:
            pass                      # frozen meanwhile by the sweep or another registrant: seat only
    store.transact([materialize_write(tenant_id, mode, event_id, occurrence, seats=1)])
    return store.get(tenant_id, key) or {}


def release_seat(store: SittingStore, *, tenant_id: str, mode: str, event_id: str, occurrence: Any) -> None:
    """Give a seat back in the mode it was taken in. Only where that mode keeps its own count."""
    key = sitting_key(mode, event_id, str((occurrence or {}).get("occurrence_id") or ""))
    current = store.get(tenant_id, key) or {}
    taken = int(current.get(SEATS) or 0) if SEATS in current else 0
    if taken <= 0:
        return
    try:
        store.transact([Write(SITTINGS, tenant_id, key, add={SEATS: -1}, expect_exists=True,
                              expect_equal={SEATS: current[SEATS]})])
    except Conflict:
        pass                          # moved meanwhile; a seat held slightly long, never a negative count


# ---------------------------------------------------------------------------------------------------------
# Registration: one transaction (§5.5)
# ---------------------------------------------------------------------------------------------------------

REGISTERED = "registered"
DUPLICATE = "duplicate"
SESSION_FULL = "full"
SESSION_CANCELLED = "cancelled"
EVENT_CHANGED = "event_changed"
SESSION_BUSY = "busy"          # its count is being re-established from its registrations: ask again
RECONCILING = "reconciling"    # True on a session's record for exactly that long (registration_reconciliation)


def session_for(event: Any, occurrence_id: Any, sitting: Any = None) -> dict[str, Any] | None:
    """The session an id names: on the event (hand-added, or produced by its rule), else from its own
    record -- a session booked under an earlier rule is kept by that record and by nothing else (§5.3)."""
    from .events import booked_occurrence

    found = occurrence_by_id(event, occurrence_id) if event and occurrence_id else None
    if found is not None:
        if str((sitting or {}).get("status") or "") == "cancelled":
            found = {**found, "status": "cancelled"}
        return found
    if sitting and str(sitting.get("occurrence_id") or "") == str(occurrence_id or ""):
        return booked_occurrence(event, sitting)
    return None


def registration_decision(event: Any, occurrence_id: Any, sitting: Any, other: Any = None, *,
                          now: int) -> tuple[bool, str, dict[str, Any] | None]:
    """May somebody register for this session in this mode right now? `(ok, reason, session)`.

    The SERVER's answer (§5.5): the id must be a session of this event -- on it, produced by its rule,
    or booked and kept -- and be open; or be running and still inside the late-join cutoff, which is
    enforced here and nowhere else. `sitting` is this mode's record of the session, `other` the other
    mode's (only to place registrations older than per-mode counts).
    """
    from .events import (CLOSED, OPEN, PASSED, accepts_late_join, registration_state, session_state)

    session = session_for(event, occurrence_id, sitting)
    if session is None:
        return False, "unknown", None
    from .events import is_draft
    if is_draft(event):
        return False, CLOSED, session     # a webinar still being set up takes no registrations (§8.2)
    counted = {**session, "registered_count": seats_taken(sitting, session, other)}
    state = registration_state(counted, now=now)
    if state == OPEN:
        return True, OPEN, session
    if state == PASSED and not session.get("closed") and delivery(event) == DELIVERY_AUTO \
            and session_state(event, session, now=now) == LIVE and accepts_late_join(event, session, now=now):
        from .events import FULL, seats_left

        left = seats_left(counted)
        if left is not None and left <= 0:
            return False, FULL, session
        return True, "late_join", session
    return False, (PASSED if state == CLOSED and starts_at(session) <= int(now) else state), session


def marker_key(mode: str, event_id: str, occurrence_id: str, person: str) -> str:
    """The registration marker's key. `person` is the normalized email (else phone): hashed, so the key
    holds no address. An id is never a key alone (§5.2): the mode and the event are in it."""
    import hashlib

    digest = hashlib.sha256(str(person or "").strip().lower().encode()).hexdigest()[:40]
    return f"REGISTRATION#{_mode(mode)}#{event_id}#{occurrence_id}#{digest}"


def registrants_index_key(tenant_id: str, mode: str, event_id: str, occurrence_id: str) -> str:
    """The registrants-of-a-session index partition. Scoped by tenant, mode and event, because a
    recurring session's id is its start time and two events can start at the same instant."""
    return f"OCCURRENCE#{tenant_id}#{_mode(mode)}#{event_id}#{occurrence_id}"


def _event_unchanged(tenant_id: str, event: Any) -> Write:
    """The event is still the revision this request read. Anything that could make the registration
    wrong -- the rule changed, the session cancelled, the seat limit lowered -- is a save, and a save
    bumps the revision; so the registration commits against the event it validated or not at all."""
    seen = int((event or {}).get("revision") or 0)
    return Write(EVENTS, tenant_id, str((event or {}).get("event_id") or ""), check_only=True,
                 **({"expect_equal": {"revision": seen}} if seen else {"expect_absent": ("revision",)}))


def registration_writes(*, tenant_id: str, mode: str, event: Any, occurrence: Any, lead: dict[str, Any],
                        terms: dict[str, Any] | None, now: int) -> list[Write]:
    """The writes of one registration, in the order `register` reads a conflict back: marker,
    registration, seat, event. `terms` is given exactly when the session must be frozen by this
    registration (it starts within the freeze window and is not frozen yet)."""
    from .event_schedule import revision as schedule_revision

    event_id = str((event or {}).get("event_id") or "")
    occurrence_id = str((occurrence or {}).get("occurrence_id") or "")
    lead_id = str(lead.get("lead_id") or "")
    person = str(lead.get("email_normalized") or lead.get("phone_normalized") or lead_id)
    from .events import capacity

    limit = capacity(occurrence)
    seat = Write(
        SITTINGS, tenant_id, sitting_key(mode, event_id, occurrence_id),
        add={SEATS: 1},
        set_once={**_identity(tenant_id, mode, event_id, occurrence_id), "starts_at": starts_at(occurrence),
                  "timezone": str((occurrence or {}).get("timezone") or ""),
                  "schedule_revision": schedule_revision(event),
                  **({"terms": terms, "frozen_at": int(now), "metrics_version": METRICS_VERSION}
                     if terms is not None else {})},
        # Not while its count is being re-established (`registration_reconciliation`): a seat taken
        # between that count being read and written would be counted out again.
        expect_not_equal={"status": "cancelled", RECONCILING: True},
        expect_below={SEATS: limit} if limit else {})
    return [
        Write(MARKERS, tenant_id, marker_key(mode, event_id, occurrence_id, person),
              put={"document_type": "registration_marker", "tenant_id": tenant_id, "stripe_mode": _mode(mode),
                   "event_id": event_id, "occurrence_id": occurrence_id, "lead_id": lead_id,
                   "created_at": int(now)},
              expect_new=True),
        # A registration ACCEPTED WHILE ITS SESSION RUNS was accepted under the late-join rule, and that
        # is the admission: the seat is not taken and then refused at the door a second later.
        Write(LEADS, tenant_id, lead_id,
              put={**lead, **(admission_fields(occurrence, now=now)
                              if delivery(event) == DELIVERY_AUTO
                              and session_state(event, occurrence, now=now) == LIVE else {})},
              expect_new=True),
        seat,
        _event_unchanged(tenant_id, event),
    ]


def register(store: SittingStore, *, tenant_id: str, mode: str, event: Any, occurrence: Any,
             lead: dict[str, Any], terms_fn: Any = None, now: int) -> tuple[str, dict[str, Any]]:
    """Register one person for one session in one mode: marker, registration and seat, all or none.

    Returns `(outcome, detail)`:
      REGISTERED         the three were written. `detail` is the session's record.
      DUPLICATE          this person already holds a seat in this session; nothing was written.
                         `detail` is their marker (it names the existing registration).
      SESSION_FULL       the last seat went to somebody else; nothing was written.
      SESSION_CANCELLED  the session was cancelled; nothing was written.
      EVENT_CHANGED      the event was saved between this request reading it and committing. Nothing
                         was written; the caller reads the event again and decides again.
      SESSION_BUSY       the session's count is being re-established; nothing was written. Seconds.

    `terms_fn()` gives the terms to freeze with. It is called only when this registration must freeze
    the session (§5.3): then the record is created frozen, with its first seat, in the same commit.
    """
    event_id = str((event or {}).get("event_id") or "")
    occurrence_id = str((occurrence or {}).get("occurrence_id") or "")
    key = sitting_key(mode, event_id, occurrence_id)
    existing = store.get(tenant_id, key)
    terms = None
    if terms_fn is not None and delivery(event) == DELIVERY_AUTO and not is_frozen(existing) \
            and due_for_freezing(event, occurrence, now=now):
        terms = terms_fn()
    writes = registration_writes(tenant_id=tenant_id, mode=mode, event=event, occurrence=occurrence,
                                 lead=lead, terms=terms, now=now)
    try:
        store.transact(writes)
        return REGISTERED, store.get(tenant_id, key) or {}
    except Conflict as conflict:
        failed = set(conflict.failed)
    if 0 in failed:
        return DUPLICATE, store.get(tenant_id, writes[0].key, table=MARKERS) or {}
    if 3 in failed:
        return EVENT_CHANGED, {}
    if 2 in failed:
        current = store.get(tenant_id, key) or {}
        if str(current.get("status") or "") == "cancelled":
            return SESSION_CANCELLED, current
        return (SESSION_BUSY if current.get(RECONCILING) is True else SESSION_FULL), current
    raise Conflict(sorted(failed))     # the lead id collided: not a state a caller can act on


def unregister_writes(*, tenant_id: str, mode: str, lead: dict[str, Any], now: int) -> list[Write]:
    """Giving the seat back: the mirror transaction. The registration is MARKED, never deleted (it is
    the consent record); the marker goes, so the same person may register again; the seat is returned."""
    event_id, occurrence_id = str(lead.get("event_id") or ""), str(lead.get("occurrence_id") or "")
    lead_id = str(lead.get("lead_id") or "")
    person = str(lead.get("email_normalized") or lead.get("phone_normalized") or lead_id)
    return [
        Write(LEADS, tenant_id, lead_id, set={"status": "archived", "unregistered_at": int(now), "updated_at": int(now)},
              expect_exists=True, expect_not_equal={"status": "archived"}),
        Write(MARKERS, tenant_id, marker_key(mode, event_id, occurrence_id, person), delete=True),
        Write(SITTINGS, tenant_id, sitting_key(mode, event_id, occurrence_id), add={SEATS: -1},
              expect_above={SEATS: 0}),
    ]


def unregister(store: SittingStore, *, tenant_id: str, mode: str, lead: dict[str, Any], now: int) -> bool:
    """True when the seat was given back by this call. False when there was nothing to give back: it
    was already returned (a double tap), or this registration never held a counted seat."""
    writes = unregister_writes(tenant_id=tenant_id, mode=mode, lead=lead, now=now)
    try:
        store.transact(writes)
        return True
    except Conflict as conflict:
        if 0 in conflict.failed:
            return False                  # already archived: the first tap did all three
    # A registration from before seats were counted per mode holds no counted seat. It is still marked.
    store.transact(writes[:2])
    return False


# ---------------------------------------------------------------------------------------------------------
# Reminders: recoverable delivery attempts, bounded retries, visible failures (§5.6, §14.5)
# ---------------------------------------------------------------------------------------------------------
# State lives on the MODE's session record, one group of attributes per reminder, so each step is one
# conditional write on values this sweep has just read. Delivery is not guaranteed and is not claimed.

REMINDER_LEASE_SECONDS = 600          # the sweep's own timeout is 120: a live sweep cannot outlast its lease
REMINDER_MAX_ATTEMPTS = 3
R_PENDING, R_SENDING, R_SENT, R_FAILED, R_SUPERSEDED = "pending", "sending", "sent", "failed", "superseded"
# Settled without a message because every registration it was due to has its reminders withheld
# (`reminders_withheld`). Never "sent": nothing was.
R_WITHHELD = "withheld"
_R_SETTLED = (R_SENT, R_FAILED, R_SUPERSEDED, R_WITHHELD)
# On ONE mode's record of ONE session: `{lead_id: {"reason", "at"}}` for registrations that are not
# sent the automated reminders. Written by hand for a named case (§23.12); nothing in the product
# writes it and there is no setting for it. The registration itself is not touched or marked.
WITHHELD = "reminders_withheld"


def reminders_withheld(sitting: Any) -> dict[str, Any]:
    held = (sitting if isinstance(sitting, dict) else {}).get(WITHHELD)
    return {str(lead_id): entry for lead_id, entry in held.items()} if isinstance(held, dict) else {}


def _slot(lead_minutes: Any) -> str:
    """A reminder is named by its minutes; a notice about a change (cancelled, moved end time) by a
    word. Both are delivered by the same recoverable steps, so both are a slot on the session record."""
    return str(lead_minutes) if isinstance(lead_minutes, str) else str(int(lead_minutes))


def _r(lead_minutes: Any, name: str) -> str:
    return f"rem_{_slot(lead_minutes)}_{name}"


def reminded_field(lead_minutes: Any) -> str:
    """The mark on ONE registration that this reminder was accepted for it."""
    return f"reminded_{_slot(lead_minutes)}"


def reminder_view(sitting: Any, lead_minutes: int, occurrence: Any = None) -> dict[str, Any]:
    """One reminder's state for one session in one mode. `occurrence` is given for a hand-added session,
    whose event may still carry a mark from before reminders were per mode: that mark still means sent."""
    sitting = sitting if isinstance(sitting, dict) else {}
    state = str(sitting.get(_r(lead_minutes, "state")) or "")
    if not state:
        rows = list(sitting.get("reminders") or []) + list((occurrence or {}).get("reminders") or [])
        for row in rows:
            if isinstance(row, dict) and str(row.get("lead_minutes") or 0) == _slot(lead_minutes) \
                    and row.get("status") in (R_SENT, R_SUPERSEDED):
                state = str(row["status"])
    number = lambda name: int(sitting.get(_r(lead_minutes, name)) or 0)   # noqa: E731
    return {"lead_minutes": lead_minutes if isinstance(lead_minutes, str) else int(lead_minutes), "state": state or R_PENDING, "owner": str(sitting.get(_r(lead_minutes, "owner")) or ""),
            "lease_until": number("lease"), "attempts": number("attempts"), "recipients": number("recipients"),
            "missed": number("missed"), "at": number("at")}


def reminders_due(event: Any, occurrence: Any, sitting: Any, *, now: int) -> list[int]:
    """The reminders to work on now, most imminent first: inside their window, the session not started,
    not settled, and not held by a sweep whose lease is still running."""
    from .events import REMINDER_LEAD_MINUTES

    start, moment = starts_at(occurrence), int(now)
    if not start or moment >= start or session_state(event, occurrence, now=moment) != UPCOMING:
        return []
    due = []
    for lead_minutes in REMINDER_LEAD_MINUTES:
        view = reminder_view(sitting, lead_minutes, occurrence)
        if moment < start - lead_minutes * 60 or view["state"] in _R_SETTLED:
            continue
        if view["state"] == R_SENDING and view["lease_until"] > moment:
            continue
        due.append(lead_minutes)
    return sorted(due)


def _reminder_write(tenant_id: str, mode: str, event_id: str, occurrence: Any, lead_minutes: int,
                    view: dict[str, Any], **changes: Any) -> Write:
    """Change one reminder's state, only if it is still exactly as `view` read it."""
    occurrence_id = str((occurrence or {}).get("occurrence_id") or "")
    add = {_r(lead_minutes, "attempts"): 1} if changes.pop("attempt", False) else {}
    untouched = not view["owner"] and not view["attempts"] and view["state"] == R_PENDING
    expect: dict[str, Any] = {} if untouched else {_r(lead_minutes, "state"): view["state"]}
    if view["owner"]:
        expect[_r(lead_minutes, "owner")] = view["owner"]
        expect[_r(lead_minutes, "lease")] = view["lease_until"]
    return Write(SITTINGS, tenant_id, sitting_key(mode, event_id, occurrence_id),
                 set={_r(lead_minutes, name): value for name, value in changes.items()}, add=add,
                 set_once={**_identity(tenant_id, mode, event_id, occurrence_id), "starts_at": starts_at(occurrence),
                           "timezone": str((occurrence or {}).get("timezone") or "")},
                 expect_absent=(_r(lead_minutes, "state"),) if untouched else (), expect_equal=expect)


def claim_reminder(store: SittingStore, *, tenant_id: str, mode: str, event_id: str, occurrence: Any,
                   sitting: Any, lead_minutes: int, owner: str, now: int) -> dict[str, Any] | None:
    """Take a reminder for this sweep: `pending`, or `sending` with an expired lease. Returns the state
    this sweep now owns, or None when another sweep holds it or took it first.

    A reminder that has used its attempts, or whose session has started, is not taken: it is marked
    `failed`, so that it stops and the failure is visible.
    """
    view = reminder_view(sitting, lead_minutes, occurrence)
    if view["state"] in _R_SETTLED or (view["state"] == R_SENDING and view["lease_until"] > int(now)):
        return None
    spent = view["attempts"] >= REMINDER_MAX_ATTEMPTS or int(now) >= starts_at(occurrence)
    changes = ({"state": R_FAILED, "owner": "", "lease": 0, "at": int(now)} if spent else
               {"state": R_SENDING, "owner": owner, "lease": int(now) + REMINDER_LEASE_SECONDS, "attempt": True})
    try:
        store.transact([_reminder_write(tenant_id, mode, event_id, occurrence, lead_minutes, view, **changes)])
    except Conflict:
        return None
    if spent:
        return None
    return {**view, "state": R_SENDING, "owner": owner, "lease_until": int(now) + REMINDER_LEASE_SECONDS,
            "attempts": view["attempts"] + 1}


def supersede_reminder(store: SittingStore, *, tenant_id: str, mode: str, event_id: str, occurrence: Any,
                       sitting: Any, lead_minutes: int, now: int, state: str = R_SUPERSEDED) -> None:
    """A less imminent reminder that a more imminent one replaced: settled, so it can never fire late.
    With `state=R_WITHHELD`, one that had nobody left to go to once the withheld were set aside."""
    view = reminder_view(sitting, lead_minutes, occurrence)
    if view["state"] in _R_SETTLED or (view["state"] == R_SENDING and view["lease_until"] > int(now)):
        return
    try:
        store.transact([_reminder_write(tenant_id, mode, event_id, occurrence, lead_minutes, view,
                                        state=state, owner="", lease=0, at=int(now))])
    except Conflict:
        pass


def mark_reminded(store: SittingStore, *, tenant_id: str, mode: str, event_id: str, occurrence: Any,
                  lead_id: str, claim: dict[str, Any], now: int) -> bool:
    """Record, on the registration itself, that this reminder was accepted for it -- only while this
    sweep still owns the lease. False means the lease was taken: stop, another sweep is finishing."""
    lead_minutes = claim["lead_minutes"]
    occurrence_id = str((occurrence or {}).get("occurrence_id") or "")
    try:
        store.transact([
            Write(LEADS, tenant_id, lead_id, set={reminded_field(lead_minutes): int(now)}, expect_exists=True),
            Write(SITTINGS, tenant_id, sitting_key(mode, event_id, occurrence_id), check_only=True,
                  expect_equal={_r(lead_minutes, "owner"): claim["owner"], _r(lead_minutes, "lease"): claim["lease_until"]}),
        ])
        return True
    except Conflict as conflict:
        # Only the lease check failing means the lease is gone. A registration that is no longer there
        # (index 0) is one person not marked, not a reason to stop reminding everybody else.
        return 1 not in conflict.failed


def finish_reminder(store: SittingStore, *, tenant_id: str, mode: str, event_id: str, occurrence: Any,
                    claim: dict[str, Any], recipients: int, missed: int, now: int) -> str:
    """Settle a reminder this sweep owns. Everybody reached: `sent`. Somebody not: back to `pending` for
    the next sweep (which skips everyone already marked), or `failed` once the attempts are spent.
    Returns the state written, or "" when the lease was no longer this sweep's."""
    lead_minutes = claim["lead_minutes"]
    if not missed:
        state = R_SENT
    elif claim["attempts"] >= REMINDER_MAX_ATTEMPTS:
        state = R_FAILED
    else:
        state = R_PENDING
    try:
        store.transact([_reminder_write(tenant_id, mode, event_id, occurrence, lead_minutes, claim, state=state,
                                        owner="", lease=0, recipients=int(recipients), missed=int(missed),
                                        at=int(now))])
        return state
    except Conflict:
        return ""


def reminder_summary(sitting: Any, occurrence: Any = None) -> list[dict[str, Any]]:
    """What the management screen shows: each reminder that has a state worth showing."""
    from .events import REMINDER_LEAD_MINUTES

    out = []
    for lead_minutes in REMINDER_LEAD_MINUTES:
        view = reminder_view(sitting, lead_minutes, occurrence)
        if view["state"] != R_PENDING or view["attempts"]:
            out.append({k: view[k] for k in ("lead_minutes", "state", "attempts", "recipients", "missed", "at")})
    return out


def session_window_keys(mode: str, event_id: str, start: int, end: int) -> tuple[str, str]:
    """The key range holding every RECURRING session of an event that starts in `[start, end]`: one
    read, however long the window, because the ids sort by start."""
    base = event_sittings_prefix(mode, event_id)
    return f"{base}occ_s{max(0, int(start)):010d}", f"{base}occ_s{max(0, int(end)):010d}"


def session_window_prefixes(mode: str, event_id: str, start: int, end: int) -> list[str]:
    """Key prefixes covering every RECURRING session of an event that starts in `[start, end]`. A
    recurring session's id is its ten-digit start, so sessions sort by time and a window is a few
    prefixes rather than the event's whole history."""
    base = event_sittings_prefix(mode, event_id)
    return [f"{base}occ_s{bucket}" for bucket in range(int(start) // 100_000, int(end) // 100_000 + 1)]


def reminders_write(tenant_id: str, mode: str, event_id: str, occurrence: Any, rows: list[dict[str, Any]]) -> Write:
    """What has been sent about this session IN THIS MODE. It lived on the event, which both modes
    share, so one mode's "sent" silenced the other's."""
    occurrence_id = str((occurrence or {}).get("occurrence_id") or "")
    return Write(SITTINGS, tenant_id, sitting_key(mode, event_id, occurrence_id),
                 set={"reminders": list(rows)},
                 set_once={**_identity(tenant_id, mode, event_id, occurrence_id),
                           "starts_at": starts_at(occurrence)})


def freeze(store: SittingStore, *, tenant_id: str, mode: str, event: Any, occurrence: Any,
           terms: dict[str, Any]) -> dict[str, Any]:
    """Freeze if not frozen, and return the sitting AS STORED. Losing the race is not a failure: the
    caller reads the winner's terms and uses those."""
    event_id = str((event or {}).get("event_id") or "")
    key = sitting_key(mode, event_id, str((occurrence or {}).get("occurrence_id") or ""))
    try:
        store.transact([freeze_write(tenant_id, mode, event_id, occurrence, terms)])
    except Conflict:
        pass
    return store.get(tenant_id, key) or {}


def session_terms(tenant_id: str, event: Any, *, offers_repo: Any, products_repo: Any, now: int,
                  recording_check: Any = None) -> dict[str, Any]:
    """The terms a session would be frozen with right now, read from the mode's own catalog."""
    offer, products = None, {}
    configured = room_offer(event)
    if configured:
        offer = offers_repo.get(tenant_id, configured["offer_id"])
        for item in stage_opportunities(offer or {}, STAGE_LANDING):
            product_id = str(item.get("product_id") or "")
            if product_id and product_id not in products:
                found = products_repo.get(tenant_id, product_id)
                if found:
                    products[product_id] = found
    reachable = None
    url = str((event or {}).get("video_url") or "").strip()
    if recording_check and url and delivery(event) == DELIVERY_AUTO:
        try:
            # None is "not checked" (a recording on another site is never fetched, §25.13) and is recorded
            # as nothing at all, never as unreachable.
            answer = recording_check(url)
            reachable = None if answer is None else bool(answer)
        except Exception:  # noqa: BLE001 - a check that cannot run says nothing; it must not stop a freeze
            reachable = None
    terms = build_terms(event, offer, products, now=now, recording_reachable=reachable)
    return terms


def freeze_session(store: SittingStore, *, tenant_id: str, mode: str, event: Any, occurrence: Any,
                   offers_repo: Any, products_repo: Any, now: int, recording_check: Any = None) -> dict[str, Any]:
    """Freeze-if-not-frozen for one session, reading what it needs. Returns the sitting as stored.

    The ONE way a session becomes frozen, whoever asks: the sweep thirty minutes ahead, an event save
    about to change something, and -- as the guarantee -- every request that would disclose or charge
    (§14.2). `offers_repo` and `products_repo` are the mode's own. `recording_check(url)` answers whether
    the recording's address responds; the sweep passes one, a buyer's request does not wait for it.
    """
    event_id = str((event or {}).get("event_id") or "")
    key = sitting_key(mode, event_id, str((occurrence or {}).get("occurrence_id") or ""))
    existing = store.get(tenant_id, key)
    if is_frozen(existing):
        return existing
    terms = session_terms(tenant_id, event, offers_repo=offers_repo, products_repo=products_repo, now=now,
                          recording_check=recording_check)
    return freeze(store, tenant_id=tenant_id, mode=mode, event=event, occurrence=occurrence, terms=terms)


# ---------------------------------------------------------------------------------------------------------
# The session's clock, as the server sees it
# ---------------------------------------------------------------------------------------------------------

def session_phase(event: Any, occurrence: Any, *, now: int) -> str:
    state = session_state(event, occurrence, now=now)
    if state == CANCELLED:
        return PHASE_CANCELLED
    if state == UPCOMING:
        return PHASE_UPCOMING
    if state == LIVE:
        return PHASE_LIVE
    assert state == ENDED
    end = ends_at(event, occurrence)
    if not end:
        return PHASE_CLOSED
    replay_closes = replay_until(event, occurrence)
    if replay_closes:
        return PHASE_REPLAY if int(now) < replay_closes else PHASE_CLOSED
    return PHASE_ENDED if int(now) < end + ENDED_SCREEN_SECONDS else PHASE_CLOSED


def closes_at(event: Any, occurrence: Any) -> int:
    """The moment after which a registrant's link shows and sells nothing."""
    end = ends_at(event, occurrence)
    return replay_until(event, occurrence) or (end + ENDED_SCREEN_SECONDS if end else 0)


# ---------------------------------------------------------------------------------------------------------
# The registrant
# ---------------------------------------------------------------------------------------------------------

_NOT_YOURS = Refused("not_registered", "We could not find your registration. Open the link in your "
                                       "confirmation email and try again.")


def verify_registrant(lead: Any, token: Any, *, mode: str, event_id: str = "", occurrence_id: str = "") -> None:
    """Raises Refused unless `token` proves this registration, in this mode, for this session.

    One refusal for "no such registration", "wrong token", "another session" and "seat given back", so a
    caller learns nothing about which registrations exist (§10.5). The mode refusal is its own, because
    the person holding a valid test-mode link deserves to be told why it will not take a real payment.
    """
    expected = str((lead or {}).get("attend_token") or "")
    if not lead or not expected or not hmac.compare_digest(expected, str(token or "")):
        raise _NOT_YOURS
    if str(lead.get("status") or "") == "archived":
        raise _NOT_YOURS
    if event_id and str(lead.get("event_id") or "") != event_id:
        raise _NOT_YOURS
    if occurrence_id and str(lead.get("occurrence_id") or "") != occurrence_id:
        raise _NOT_YOURS
    lead_mode = str(lead.get("stripe_mode") or "").strip().lower()
    if lead_mode not in ("test", "live") or lead_mode != _mode(mode):
        raise Refused("wrong_mode", "This registration cannot be used for this purchase.")


def has_bought(lead: Any, product_id: str) -> bool:
    """Whether this registrant HOLDS the product: bought it, and not had that order refunded in full.

    The platform's entitlement rule for a digital product, restated (domain/downloads.py:
    DOWNLOADABLE_STATUSES): a partial refund keeps the file and a full refund ends the download. So a
    fully refunded purchase is kept as history on the registration and stops counting as "has it",
    and the room offers the product again.
    """
    refunded = {str(order_id) for order_id in (lead or {}).get("refunded_orders") or []}
    return any(str(p.get("product_id") or "") == str(product_id) and not p.get("refunded")
               and str(p.get("order_id") or "") not in refunded
               for p in (lead or {}).get("purchases") or [] if isinstance(p, dict))


# ---------------------------------------------------------------------------------------------------------
# Admission (§26.39): registering is not the same as having been let in.
# ---------------------------------------------------------------------------------------------------------
#
# A registration is ADMITTED to its session the first time its room asks while the session is running and
# the late-join cut-off has not passed. That is recorded on the registration -- which is already one
# tenant's, one mode's, one event's, one session's and one person's -- and from then on the viewer may
# reload or reconnect for as long as the session runs. A registration that was never admitted is subject
# to the cut-off: after it, and until the session ends, its room is told ENTRY CLOSED and nothing else.
#
# Admission is not attendance and not playback: it says the door was opened, not that anything was watched.

ADMITTED = "admitted"            # let in to this session before the cut-off; stays in while it runs
ADMISSION_OPEN = "open"          # not let in yet, and the door is still open
ADMISSION_CLOSED = "closed"      # never let in, and the cut-off has passed

ADMITTED_AT = "admitted_at"
ADMITTED_OCCURRENCE = "admitted_occurrence_id"

_ENTRY_CLOSED = Refused("entry_closed", "Entry to this session has closed.")


def admission_fields(occurrence: Any, *, now: int) -> dict[str, Any]:
    return {ADMITTED_AT: int(now), ADMITTED_OCCURRENCE: str((occurrence or {}).get("occurrence_id") or "")}


def is_admitted(lead: Any, occurrence: Any) -> bool:
    """Whether this registration has been let in to THIS session.

    The record names the session it is for, and is believed only for that one and only on a registration
    that is itself for that one. A registration that predates the record counts as admitted when the
    server already holds its own evidence that it watched this session live (`funnel_live_attended`,
    written once, for the registration's own session): somebody inside when this rule arrived is not put
    out. That evidence needs five seconds of playback, so a viewer who had been inside for less than
    that at that moment has none and is judged by the cut-off like anybody arriving.
    """
    lead = lead if isinstance(lead, dict) else {}
    wanted = str((occurrence or {}).get("occurrence_id") or "")
    if not wanted or str(lead.get("occurrence_id") or "") != wanted:
        return False
    if lead.get(ADMITTED_AT) and str(lead.get(ADMITTED_OCCURRENCE) or "") == wanted:
        return True
    return bool(lead.get("funnel_live_attended"))


def admission(lead: Any, event: Any, occurrence: Any, *, now: int) -> str:
    """ADMITTED, ADMISSION_OPEN or ADMISSION_CLOSED, for a session that is RUNNING at `now` (the server's
    clock). The cut-off is exclusive: the second it names is already too late. With no cut-off set the
    door stays open for the whole session."""
    if is_admitted(lead, occurrence):
        return ADMITTED
    return ADMISSION_OPEN if int(now) < joinable_until(event, occurrence) else ADMISSION_CLOSED


def entry_closed(lead: Any, event: Any, occurrence: Any, *, now: int) -> bool:
    """Whether this registration is shut out of its session right now: it is running, the cut-off has
    passed and the registration was never let in. False at every other time."""
    return session_phase(event, occurrence, now=now) == PHASE_LIVE \
        and admission(lead, event, occurrence, now=now) == ADMISSION_CLOSED


def admit(store: SittingStore, lead: Any, event: Any, occurrence: Any, *, now: int, reread: Any) -> dict[str, Any]:
    """Let a verified registration in to its running session if it may be, and return the registration
    AS IT NOW STANDS: `is_admitted` of the result is the answer.

    Nothing is taken on trust. The record is written before anybody is told they are in; when the write
    is refused because something is already there (two requests at once, a second tab), the registration
    is READ AGAIN and believed only if what is there admits it to this same session. A failure to write
    or to read is raised: the caller then says nothing about the session at all.

    Only the two admission attributes are written, and only when no admission to this session is there:
    a registration's other writers (attendance, purchases, funnel stages, checkout notes) are untouched.
    Asking again writes nothing. A seat is not involved: it was counted when the registration was made.

    `reread(tenant_id, lead_id)` reads the stored registration.
    """
    lead = lead if isinstance(lead, dict) else {}
    if session_phase(event, occurrence, now=now) != PHASE_LIVE \
            or admission(lead, event, occurrence, now=now) != ADMISSION_OPEN:
        return lead
    tenant_id, lead_id = str(lead.get("tenant_id") or ""), str(lead.get("lead_id") or "")
    fields = admission_fields(occurrence, now=now)
    try:
        store.transact([Write(LEADS, tenant_id, lead_id, set=fields, expect_exists=True,
                              expect_not_equal={"status": "archived",
                                                ADMITTED_OCCURRENCE: fields[ADMITTED_OCCURRENCE]})])
        return {**lead, **fields}
    except Conflict:
        # Somebody got there first, or the registration is gone. What is stored decides.
        # A seat that was given back is not let in, whatever else its record says.
        stored = reread(tenant_id, lead_id) or {}
        if str(stored.get("status") or "") != "archived" and is_admitted(stored, occurrence):
            return stored
        return lead


# ---------------------------------------------------------------------------------------------------------
# What the room is told
# ---------------------------------------------------------------------------------------------------------

def room_session(event: Any, occurrence: Any) -> dict[str, Any]:
    """WHICH session a room answer is about: the registration's own, by id, with when it is.

    The answer used to say only a phase, and the page decided for itself which of its sessions that was
    about. A page no longer carries a session that was cancelled, so it picked another one and told a
    person whose session was cancelled that their spot in the NEXT one was reserved (found on DEV,
    plans/WEBINAR_SALES.md §26.20). The session is the registration's and nothing else's, so the server
    names it, and the page shows that session or none.

    Times only. Nothing here is a secret from the registrant: it is what their confirmation said.
    """
    start = starts_at(occurrence)
    return {"id": str((occurrence or {}).get("occurrence_id") or ""), "start": start,
            "end": ends_at(event, occurrence) if start else 0,
            "replay_until": replay_until(event, occurrence) if start else 0,
            "zone": str((occurrence or {}).get("timezone") or "")}


PHASE_UNAVAILABLE = "unavailable"


def room_unavailable(*, now: int) -> dict[str, Any]:
    """The room answer for a credential that is not an active registration of a session that exists. The
    same for every reason, so nothing about a registration can be learned from it; and distinct from no
    answer at all, which is what a failure looks like (§26.22)."""
    return {"phase": PHASE_UNAVAILABLE, "now": int(now)}


def registration_cancelled(event: Any, occurrence: Any, *, now: int) -> bool:
    """Whether the session a registration is for was cancelled. One rule for everything a registrant's
    credential can ask for: a cancelled session is not watched, counted, bought from or left."""
    return session_phase(event, occurrence, now=now) == PHASE_CANCELLED


def room_state(event: Any, occurrence: Any, sitting: Any, lead: Any, *, now: int) -> dict[str, Any]:
    """What one verified registrant's room may know right now (§7.1).

    The recording's address is given only while their session is running or its replay is open, and
    while it is running ONLY TO A REGISTRATION THAT HAS BEEN ADMITTED (`is_admitted` of the `lead` given:
    the caller admits first, with `admit`, and passes what that returned). A registration that has not
    been is told nothing of the session's content: ENTRY CLOSED once the cut-off has passed, and until
    then only that the session is running -- no recording, no offer, no price, and never a replay phase
    before the session's end.

    The offer -- its name and its price -- is given only once it is ON SALE to this registrant: from its
    reveal position while the session runs, and from the start once it is over. Before that the room is
    told only WHEN to ask again (`offer_due_at`), so the page can reveal the card on time without
    holding what it will say (§17.10). Nothing is disclosed from a session that is not frozen.
    """
    phase = session_phase(event, occurrence, now=now)
    state: dict[str, Any] = {"phase": phase, "now": int(now), "session": room_session(event, occurrence)}
    terms = (sitting or {}).get("terms") if is_frozen(sitting) else None
    if phase == PHASE_LIVE and not is_admitted(lead, occurrence):
        if admission(lead, event, occurrence, now=now) == ADMISSION_CLOSED:
            state["phase"] = PHASE_ENTRY_CLOSED
        return state
    if not terms or phase in (PHASE_UPCOMING, PHASE_CLOSED, PHASE_CANCELLED):
        return state
    recording = terms.get("recording") or {}
    if phase in (PHASE_LIVE, PHASE_REPLAY) and recording.get("url"):
        state["recording"] = {"src": recording["url"]}
    offer = terms.get("offer")
    if offer:
        due_at, flash_ends = offer_window(event, occurrence, offer)
        if has_bought(lead, offer.get("product_id") or ""):
            state["bought"] = True
        elif phase == PHASE_LIVE and int(now) < due_at:
            state["offer_due_at"] = due_at
        else:
            price = offer.get("regular") or {}
            state["offer"] = {
                "offer_id": offer.get("offer_id") or "",
                "name": offer.get("product_name") or "",
                "amount": int(price.get("unit_amount") or 0),
                "currency": price.get("currency") or "usd",
                "button_label": offer.get("button_label") or DEFAULT_BUTTON_LABEL,
                "appears_at_seconds": int(offer.get("appears_at_seconds") or 0),
            }
            # The limited-time price, only while it can be bought, with the moment it stops. The room
            # counts down against `now` above -- the server's clock -- so a browser whose own clock is
            # wrong shows the right time left, and the server decides the price whatever it shows (§6.2).
            if flash_open(event, occurrence, offer, now=now):
                state["offer"]["flash"] = {"amount": int(offer["flash"].get("unit_amount") or 0),
                                           "ends_at": flash_ends}
    return state


def beacon_flags(event: Any, occurrence: Any, sitting: Any, *, position: int, offer_seen: bool,
                 now: int, playing: bool = False, played: int = 0, admitted: bool = True,
                 replay: bool = False, replay_played: int = 0, runtime: int = RUNTIME_VERSION,
                 ended_screen: bool = False) -> list[str]:
    """Which funnel stages one accepted request is evidence of (§9.3, §17.10, §26.42).

    A request that only asks what to show is evidence of the page being open and of nothing else.

      * THE SCHEDULED SESSION, for a registration that was let in: watching is at least
        MIN_PLAYBACK_SECONDS of the recording really played in this visit, counted by the player, on the
        watch beacon (`playing`), which the room sends only while the recording is running.
      * THE REPLAY is entered, not drifted into. `replay` is the page saying the viewer pressed "Watch the
        replay" and the replay player exists; without it NOTHING here is replay engagement, however long
        the page stays open after the session. Watching it is MIN_PLAYBACK_SECONDS on a counter that
        starts at zero on entry (`replay_played`) -- never the seconds played during the session. Reaching
        the offer and seeing it in the replay need that same context.
      * AFTER THE SESSION, on the ended screen, the offer being seen is its own stage -- and the page has
        to SAY it is showing that screen (`ended_screen`, §26.53), as it says the replay was entered. A
        question asked from the live screen that lands after the end looks the same in every other way
        and carries what was true of the running session. Without the statement nothing is counted here:
        an undercount for a page rendered before it could say so, never a guess. The statement is only
        ever believed with this server's own clock: said while the session runs, or once the room has
        closed, it counts nothing; and with a replay marker beside it the two contradict each other.
        A live report that arrives late is not the ended screen's and counts no stage at all.
      * AN OLDER PAGE cannot say any of this. Its replay engagement is not counted -- an undercount, never
        a false count -- and the registration is marked `older_runtime` so that is visible.

    Position and played seconds are the browser's word: good enough for a funnel, and never used to
    authorize anything.
    """
    phase = session_phase(event, occurrence, now=now)
    if phase not in (PHASE_LIVE, PHASE_REPLAY, PHASE_ENDED) or (phase == PHASE_LIVE and not admitted):
        return []       # a running session counts only those who were let in (§26.39)
    current = int(runtime or 0) >= RUNTIME_VERSION
    flags = [] if current else ["older_runtime"]
    offer = ((sitting or {}).get("terms") or {}).get("offer") if is_frozen(sitting) else None
    reveal = int((offer or {}).get("appears_at_seconds") or 0)
    if phase == PHASE_LIVE:
        watched = bool(playing) and int(played or 0) >= MIN_PLAYBACK_SECONDS
        if watched:
            flags.append("live_attended")
        if offer:
            if watched and int(position or 0) >= reveal:
                flags.append("live_pitch")
            if offer_seen and int(now) >= starts_at(occurrence) + reveal:
                flags.append("live_offer_seen")
        return flags
    if not current:
        return flags
    if playing:
        # A LIVE REPORT THAT ARRIVES AFTER THE SESSION'S END (§26.52) -- the live player's interval report
        # or its last one as the page left -- is a count of seconds for `_measure_playback` and evidence
        # of nothing else. What it says about the offer was said of the running session; it must never be
        # read as the ended screen's. The ended screen and the replay only ever ask what to show.
        return flags
    if phase == PHASE_REPLAY and replay:
        flags.append("replay_opened")
        watched = int(replay_played or 0) >= MIN_PLAYBACK_SECONDS
        if watched:
            flags.append("replay_watched")
        if offer:
            if watched and int(position or 0) >= reveal:
                flags.append("replay_pitch")
            if offer_seen:
                flags.append("replay_offer_seen")
    elif offer and offer_seen and ended_screen and not replay:
        flags.append("after_session_offer_seen")
    return flags


def click_flags(source: str, *, engagement: str = "", runtime: int = RUNTIME_VERSION) -> list[str]:
    """The stage(s) a checkout started by a registrant is evidence of. `source` is the server's own
    (which phase it was); after the session, `engagement` is the page saying the button was pressed IN THE
    REPLAY -- otherwise it was pressed on the ended screen, which is not replay engagement. An older page
    cannot say which, so its after-session click is counted as neither."""
    if source == SOURCE_ROOM:
        return ["live_clicked"] + ([] if int(runtime or 0) >= RUNTIME_VERSION else ["older_runtime"])
    if source == SOURCE_POST_REGISTRATION:
        return ["post_registration_clicked"]
    if source != SOURCE_REPLAY:
        return []
    if int(runtime or 0) < RUNTIME_VERSION:
        return ["older_runtime"]
    return ["replay_clicked" if str(engagement or "") == ENGAGEMENT_REPLAY else "after_session_clicked"]


def engagement_context(source: str, *, engagement: Any = "", runtime: Any = 0) -> str:
    """Which of live / after_session / replay a registrant's checkout was started in, or '' for unknown.

    `source` is the server's own reading of the session's lifecycle when the checkout was authorized.
    DURING THE SESSION that alone decides: it is `live`, whatever the page says and whichever page it is.
    AFTER IT the server cannot see whether the replay player was open, so the page's word is taken -- but
    only from a page that can say (the current runtime), and only one of the two things that can be true
    then. Anything else (nothing, a value that contradicts the lifecycle, a value that is not one) is
    unknown. A sale after registering is none of the three.

    ANALYTICS ONLY. Nothing that authorizes, prices, expires, charges or fulfils reads this.
    """
    if source == SOURCE_ROOM:
        return ENGAGEMENT_LIVE
    if source != SOURCE_REPLAY:
        return ""
    try:
        current = int(runtime or 0) >= RUNTIME_VERSION
    except (TypeError, ValueError):
        current = False
    said = engagement if isinstance(engagement, str) else ""
    return said if current and said in (ENGAGEMENT_AFTER_SESSION, ENGAGEMENT_REPLAY) else ""


def metrics_quality(sitting: Any) -> str:
    """How far a session's engagement figures can be trusted to mean what §26.42 defines.

    LEGACY: frozen before that counting existed. Its replay figures include viewers who merely stayed
    after the session, and counting correctly from some later moment does not change that.
    MIXED: counted this way throughout, but at least one registration was on an older page, whose
    playback was not measured and whose replay engagement was not counted.
    CURRENT: neither.
    """
    sitting = sitting if isinstance(sitting, dict) else {}
    try:
        version = int(sitting.get("metrics_version") or 0)
        older = int(sitting.get("n_older_runtime") or 0)
    except (TypeError, ValueError):
        return METRICS_LEGACY
    if version < METRICS_VERSION:
        return METRICS_LEGACY
    return METRICS_MIXED if older > 0 else METRICS_CURRENT


# ---------------------------------------------------------------------------------------------------------
# Who may buy what, at which price (§14.3).
# ---------------------------------------------------------------------------------------------------------

_NOT_YET = Refused("not_available_yet", "This offer is not available yet.")
_GONE = Refused("webinar_closed", "This webinar is no longer available.")
_CANCELLED = Refused("session_cancelled", "This session was cancelled.")
_NO_OFFER = Refused("offer_unavailable", "This offer is not available.")
_FLASH_ENDED = Refused("offer_ended", "This offer has ended.")


def authorize_room_purchase(lead: Any, event: Any, occurrence: Any, sitting: Any, *, offer_id: str,
                            now: int, basis: str = BASIS_REGULAR) -> dict[str, Any]:
    """The decision for a purchase from the room: {source, basis, offer, price}. Raises Refused.

    The caller has verified the registrant and frozen the session. `basis` is which price the room was
    SHOWING when the button was pressed -- a claim, never an authority. The limited-time price is given
    only inside its window by the server's clock; a claim made after it is refused with "this offer has
    ended" and the room then shows the regular price. No row of the matrix ever substitutes a different
    price for the one claimed: the price is never raised silently, and never lowered either.
    """
    if str((sitting or {}).get("status") or "scheduled") == "cancelled":
        raise _CANCELLED
    phase = session_phase(event, occurrence, now=now)
    if phase == PHASE_CANCELLED:
        raise _CANCELLED
    if phase == PHASE_UPCOMING:
        raise _NOT_YET
    if phase == PHASE_CLOSED:
        raise _GONE
    # WHILE THE SESSION RUNS the offer is the room's, and the room is for those who were let in (§26.39).
    # Checked before the offer is looked at, so the refusal says nothing about what is for sale. A
    # checkout that already exists is Stripe's and is not decided here: its price stays locked.
    if phase == PHASE_LIVE and not is_admitted(lead, occurrence):
        raise (_ENTRY_CLOSED if admission(lead, event, occurrence, now=now) == ADMISSION_CLOSED else _NOT_YET)
    offer = ((sitting or {}).get("terms") or {}).get("offer") if is_frozen(sitting) else None
    if not offer or str(offer.get("offer_id") or "") != str(offer_id or ""):
        raise _NO_OFFER
    if phase == PHASE_LIVE and int(now) < starts_at(occurrence) + int(offer.get("appears_at_seconds") or 0):
        raise _NOT_YET
    if has_bought(lead, offer.get("product_id") or ""):
        raise Refused("already_bought", "You already have this. Check your email for your purchase details.")
    decision = {"source": SOURCE_ROOM if phase == PHASE_LIVE else SOURCE_REPLAY, "basis": BASIS_REGULAR,
                "offer_id": offer["offer_id"], "product_id": offer.get("product_id") or "",
                "product_name": offer.get("product_name") or "", "price": dict(offer.get("regular") or {}),
                "price_context": "standard"}
    if str(basis or BASIS_REGULAR) != BASIS_FLASH:
        return decision
    if not flash_open(event, occurrence, offer, now=now):
        # No clock at all, the clock run out, the ended screen, the replay: one answer for each.
        raise _FLASH_ENDED
    return {**decision, "basis": BASIS_FLASH, "price": dict(offer["flash"]), "price_context": FLASH_CONTEXT,
            "lock_seconds": FLASH_LOCK_SECONDS}


def authorize_post_registration(lead: Any, event: Any, occurrence: Any, offer: Any,
                                products_by_id: dict[str, Any], *, offer_id: str, now: int) -> dict[str, Any]:
    """The decision for the purchase offered right after registering. Raises Refused.

    Authorized against the offer the registration itself was made on, and only that offer's
    `post_registration` item, at that item's `post_registration` price. Open until the session starts.
    """
    if not offer or str(lead.get("offer_id") or "") != str(offer_id or "") \
            or str(offer.get("offer_id") or "") != str(offer_id or ""):
        raise _NO_OFFER
    phase = session_phase(event, occurrence, now=now)
    if phase == PHASE_CANCELLED:
        raise _CANCELLED
    if phase != PHASE_UPCOMING:
        raise Refused("offer_ended", "This offer has ended.")
    try:
        item = post_registration_item(offer, products_by_id)
    except Unsupported:
        item = None
    if not item:
        raise _NO_OFFER
    product, price = item["product"], item["price"]
    if str(product.get("status") or "active") == "archived" or price.get("active") is False:
        raise _NO_OFFER
    if has_bought(lead, product.get("product_id") or ""):
        raise Refused("already_bought", "You already have this. Check your email for your purchase details.")
    return {"source": SOURCE_POST_REGISTRATION, "basis": BASIS_REGULAR,
            "offer_id": str(offer_id), "product_id": str(product.get("product_id") or ""),
            "product_name": str(product.get("name") or ""), "price": _price_terms(price),
            "price_context": POST_REGISTRATION_CONTEXT}


def checkout_documents(decision: dict[str, Any], *, tenant_id: str, mode: str, product: Any = None,
                       inline_price: bool = False) -> tuple[dict[str, Any], dict[str, Any], dict[str, str]]:
    """(offer, products_by_id, selected_prices) to hand the ordinary checkout pipeline.

    One landing item, one price, and nothing else: the pipeline then computes the fee, the tax, the
    payment methods and the order exactly as it does for every other sale. The price entry is the
    DECISION's -- for a frozen session that is the frozen price, whatever the product says today.
    `product` supplies the description and tax fields when the product still exists; its status and its
    own prices are deliberately not consulted. `inline_price` charges the same amount without the Stripe
    price id, for when Stripe has since archived that price.
    """
    price = decision["price"]
    entry = {"price_id": price.get("price_id") or "", "context": decision.get("price_context") or "standard",
             "unit_amount": int(price.get("unit_amount") or 0), "currency": price.get("currency") or "usd",
             "pricing_model": "one_time", "active": True}
    if price.get("stripe_price_id") and not inline_price:
        entry["stripe_price_id"] = price["stripe_price_id"]
    product_id = decision["product_id"]
    stand_in = {**{k: v for k, v in (product or {}).items() if k not in ("prices", "status", "active")},
                "tenant_id": tenant_id, "product_id": product_id,
                "name": decision.get("product_name") or (product or {}).get("name") or "Product",
                "product_type": "digital", "status": "active", "stripe_mode": _mode(mode),
                "default_price_id": entry["price_id"], "prices": [entry]}
    offer = {"tenant_id": tenant_id, "offer_id": decision["offer_id"], "status": "active",
             "context": "standard", "stripe_mode": _mode(mode), "checkout": {},
             "eligibility": {"allowed_price_contexts": [entry["context"]]},
             "items": [{"product_id": product_id, "price_id": entry["price_id"], "quantity": 1}]}
    return offer, {product_id: stand_in}, {product_id: entry["price_id"]}


# ---------------------------------------------------------------------------------------------------------
# Counting (§9.3)
# ---------------------------------------------------------------------------------------------------------

def _sitting_touch(tenant_id: str, mode: str, event_id: str, occurrence_id: str, add: dict[str, int]) -> Write:
    return Write(SITTINGS, tenant_id, sitting_key(mode, event_id, occurrence_id), add=add,
                 set_once=_identity(tenant_id, mode, event_id, occurrence_id))


def count_once(store: SittingStore, *, tenant_id: str, mode: str, event_id: str, occurrence_id: str,
               lead_id: str, flag: str, now: int) -> bool:
    """A registrant's first passage through a stage: the fact on their registration and the session's
    counter, together. False when they had already passed it (nothing is written)."""
    if flag not in FLAGS:
        raise ValueError(f"Unknown funnel stage '{flag}'.")
    try:
        store.transact([
            Write(LEADS, tenant_id, lead_id, set={f"funnel_{flag}": int(now)}, expect_exists=True,
                  expect_absent=(f"funnel_{flag}",)),
            _sitting_touch(tenant_id, mode, event_id, occurrence_id, {f"n_{flag}": 1}),
        ])
        return True
    except Conflict:
        return False


def record_playback(store: SittingStore, lead: Any, which: str, *, visit: Any, played: Any, now: int,
                    bound: int, reread: Any, position: int | None = None) -> dict[str, Any]:
    """Fold one visit's played seconds into a registration's playback record (`domain.leads`) and store
    it. Returns the registration as it then stands.

    ONE attribute and its revision are written, on the condition that the revision is the one that was
    read: two tabs reporting at once cannot overwrite each other, and nothing else on the registration
    (attendance, admission, purchases, funnel stages) is touched. A write that loses is read again and
    tried once more; if it loses again it is dropped, which costs nothing -- every beacon carries its
    visit's whole count, so the next one records it.
    """
    from .leads import fold_playback

    lead = lead if isinstance(lead, dict) else {}
    tenant_id, lead_id, rev_name = str(lead.get("tenant_id") or ""), str(lead.get("lead_id") or ""), f"{which}_rev"
    for _attempt in range(2):
        folded = fold_playback(lead.get(which), visit=str(visit or ""), played=played, now=now, bound=bound,
                               position=position)
        if folded is None:
            return lead
        seen = lead.get(rev_name)
        try:
            store.transact([Write(LEADS, tenant_id, lead_id, set={which: folded, rev_name: folded["rev"]},
                                  expect_exists=True,
                                  **({"expect_equal": {rev_name: int(seen)}} if seen is not None
                                     else {"expect_absent": (rev_name,)}))])
            return {**lead, which: folded, rev_name: folded["rev"]}
        except Conflict:
            lead = reread(tenant_id, lead_id) or {}
            if not lead:
                return {}
    return lead


def checkout_note(tenant_id: str, lead_id: str, *, session_id: str, source: str, basis: str, now: int) -> Write:
    """Every registrant checkout is recorded on the registration (§6.2): the server-side record of a
    click, and what lets a cancellation expire what is still open."""
    return Write(LEADS, tenant_id, lead_id, expect_exists=True,
                 append={"checkout_sessions": [{"id": session_id, "source": source, "basis": basis,
                                                "at": int(now)}]})


def _fully_refunded(record: Any) -> bool:
    amount = int((record or {}).get("amount") or 0)
    return amount > 0 and int((record or {}).get("refunded") or 0) >= amount


def _run(store: SittingStore, named: list[tuple[str, Write]]) -> set[str]:
    """Run one transaction and return the NAMES of the writes whose condition failed (empty: it landed)."""
    try:
        store.transact([write for _name, write in named])
        return set()
    except Conflict as conflict:
        return {named[index][0] for index in conflict.failed if index < len(named)}


def _buyer_write(tenant_id: str, key: str, record: Any, changes: dict[str, int], identity: dict[str, Any]) -> Write:
    """Move a buyer's own tallies from what was read to `changes`, refusing if they moved meanwhile."""
    if record is None:
        return Write(SITTINGS, tenant_id, key, expect_new=True, put={**identity, **changes})
    known = {name: record[name] for name in ("orders", "orders_refunded") if name in record}
    absent = tuple(name for name in ("orders", "orders_refunded") if name not in record)
    return Write(SITTINGS, tenant_id, key, set=changes, expect_exists=True, expect_equal=known,
                 expect_absent=absent)


def record_purchase(store: SittingStore, *, tenant_id: str, mode: str, event_id: str, occurrence_id: str,
                    lead_id: str, order_id: str, source: str, basis: str, amount: int, currency: str,
                    product_id: str, offer_id: str, now: int, engagement_context: str = "") -> dict[str, bool]:
    """Count one paid order, once, in ONE transaction: the order's record under the sitting, the session's
    counters, the buyer's record and the purchase on the registration land together or not at all.

    Safe against a redelivered webhook: the order's own record is the condition, so a second delivery
    finds it and adds nothing anywhere. Returns {counted, first_for_buyer}.

    WHAT IS COUNTED IS HISTORY (§17.11). `n_purchases_*` and `n_buyers_*` say what was sold and to how
    many people, and a refund never lowers them; refunds are counted beside them (`record_refund`), and
    what is left is `net_figures`.
    """
    if source not in SOURCES or basis not in BASES:
        raise ValueError("Unknown purchase source or price basis.")
    # Kept on the two records when it is known, and left OFF them when it is not: a purchase from before
    # this existed has no such key, and stays that way.
    context = ({ENGAGEMENT_CONTEXT: engagement_context} if engagement_context in ENGAGEMENTS else {})
    key = order_key(mode, event_id, occurrence_id, order_id)
    order_write = Write(SITTINGS, tenant_id, key, expect_new=True, put={
        "document_type": "sitting_order", "tenant_id": tenant_id, "stripe_mode": _mode(mode),
        "event_id": event_id, "occurrence_id": occurrence_id, "order_id": order_id, "lead_id": lead_id,
        "source": source, "basis": basis, "amount": int(amount), "currency": str(currency or "usd").lower(),
        "refunded": 0, "product_id": product_id, "created_at": int(now), **context})
    on_lead = Write(LEADS, tenant_id, lead_id, expect_exists=True, append={"purchases": [{
        "order_id": order_id, "product_id": product_id, "offer_id": offer_id, "source": source,
        "basis": basis, "amount": int(amount), "currency": str(currency or "usd").lower(), "at": int(now),
        **context}]})
    buyer_at = buyer_key(mode, event_id, occurrence_id, source, lead_id) if lead_id else ""
    with_lead = bool(lead_id)
    for _attempt in range(4):
        add = {f"n_purchases_{source}": 1, f"paid_{source}_{basis}": int(amount)}
        named: list[tuple[str, Write]] = [("order", order_write)]
        first = False
        if buyer_at:
            buyer = store.get(tenant_id, buyer_at)
            orders = int((buyer or {}).get("orders") or (1 if buyer else 0))
            refunded = int((buyer or {}).get("orders_refunded") or 0)
            first = buyer is None
            if first:
                add[f"n_buyers_{source}"] = 1
            elif refunded >= orders:
                add[f"n_refunded_buyers_{source}"] = -1      # they hold a purchase again
            named.append(("buyer", _buyer_write(
                tenant_id, buyer_at, buyer, {"orders": orders + 1, "orders_refunded": refunded},
                {"document_type": "sitting_buyer", "tenant_id": tenant_id, "stripe_mode": _mode(mode),
                 "event_id": event_id, "occurrence_id": occurrence_id, "lead_id": lead_id,
                 "source": source, "order_id": order_id, "at": int(now)})))
        named.append(("sitting", _sitting_touch(tenant_id, mode, event_id, occurrence_id, add)))
        if with_lead:
            named.append(("lead", on_lead))
        failed = _run(store, named)
        if not failed:
            return {"counted": True, "first_for_buyer": first}
        if "order" in failed:
            return {"counted": False, "first_for_buyer": False}
        if "lead" in failed:
            with_lead = False        # the registration has gone (a test-data reset). The sale is still a sale.
        # otherwise the buyer's record moved under us: read it again
    return {"counted": False, "first_for_buyer": False}


def record_refund(store: SittingStore, *, tenant_id: str, mode: str, event_id: str, occurrence_id: str,
                  order_id: str, refunded_total: int) -> int:
    """Bring one order's refunded figure up to Stripe's total, and the session's with it. Returns the
    amount added (0 for a repeat). Stripe reports a TOTAL, so retries and partial refunds converge.

    NOTHING HISTORICAL IS TAKEN BACK (§17.11). The purchase stays a purchase and the buyer stays a buyer;
    a full refund is counted beside them -- `n_refunded_purchases_*`, and `n_refunded_buyers_*` once a
    buyer holds no purchase from this source that has not been refunded -- and noted on the
    registration, which is what lets the room offer the product again. A partial refund is money only.

    The order's own `refunded` figure is the condition of the whole transaction, so the same refund
    delivered twice, or two deliveries racing, moves every figure exactly once.
    """
    key = order_key(mode, event_id, occurrence_id, order_id)
    with_lead = True
    for _attempt in range(4):
        record = store.get(tenant_id, key)
        if not record:
            return 0
        before = int(record.get("refunded") or 0)
        amount = int(record.get("amount") or 0)
        total = min(max(int(refunded_total or 0), before), amount)
        delta = total - before
        if delta <= 0:
            return 0
        source, basis, lead_id = str(record.get("source")), str(record.get("basis")), str(record.get("lead_id") or "")
        add = {f"refunded_{source}_{basis}": delta}
        named: list[tuple[str, Write]] = [
            ("order", Write(SITTINGS, tenant_id, key, set={"refunded": total}, expect_equal={"refunded": before}))]
        if total >= amount > before:
            add[f"n_refunded_purchases_{source}"] = 1
            buyer_at = buyer_key(mode, event_id, occurrence_id, source, lead_id) if lead_id else ""
            buyer = store.get(tenant_id, buyer_at) if buyer_at else None
            if buyer is not None:
                orders = int(buyer.get("orders") or 1)
                refunded = int(buyer.get("orders_refunded") or 0)
                if refunded + 1 >= orders:
                    add[f"n_refunded_buyers_{source}"] = 1
                named.append(("buyer", _buyer_write(
                    tenant_id, buyer_at, buyer, {"orders": orders, "orders_refunded": refunded + 1}, {})))
            if lead_id and with_lead:
                named.append(("lead", Write(LEADS, tenant_id, lead_id, expect_exists=True,
                                            append={"refunded_orders": [order_id]})))
        named.append(("sitting", _sitting_touch(tenant_id, mode, event_id, occurrence_id, add)))
        failed = _run(store, named)
        if not failed:
            return delta
        if failed == {"lead"}:
            with_lead = False
    return 0


def net_figures(stored: Any) -> dict[str, int]:
    """What is left after refunds, per source: purchases and buyers that still stand, and money kept.

    Derived on reading, never stored: two stored figures that must always differ by a third is how
    counters drift. `stored` is a sitting or its `counters`.
    """
    figures = counters(stored) if isinstance(stored, dict) else {}
    out: dict[str, int] = {}
    for source in SOURCES:
        out[f"net_purchases_{source}"] = figures.get(f"n_purchases_{source}", 0) - figures.get(f"n_refunded_purchases_{source}", 0)
        out[f"net_buyers_{source}"] = figures.get(f"n_buyers_{source}", 0) - figures.get(f"n_refunded_buyers_{source}", 0)
        out[f"net_sales_{source}"] = sum(
            figures.get(f"paid_{source}_{basis}", 0) - figures.get(f"refunded_{source}_{basis}", 0) for basis in BASES)
    return out


def attribution_fields(metadata: Any) -> dict[str, str]:
    """What a registrant checkout stamped on its Stripe session, as it belongs on `order.attribution`
    (§6.3). Empty for every other sale: `offer_source` is set only by the registrant path, on the
    server, so its presence is what says the ids beside it were verified."""
    metadata = metadata if isinstance(metadata, dict) else {}
    source = str(metadata.get("offer_source") or "")
    if source not in SOURCES:
        return {}
    basis = str(metadata.get("price_basis") or "")
    # The engagement context rides along only when the checkout carried a known one (§26.43). Absent
    # otherwise: an order from an older page or an older checkout gets no such key, not an empty one.
    said = str(metadata.get(ENGAGEMENT_CONTEXT) or "")
    return {"offer_source": source, "price_basis": basis if basis in BASES else BASIS_REGULAR,
            "lead_id": str(metadata.get("lead_id") or ""), "event_id": str(metadata.get("event_id") or ""),
            "occurrence_id": str(metadata.get("occurrence_id") or ""),
            **({ENGAGEMENT_CONTEXT: said} if said in ENGAGEMENTS else {})}


def record_paid_order(store: SittingStore, *, tenant_id: str, mode: str, attribution: Any, order_id: str,
                      amount: int, currency: str, product_id: str, now: int) -> dict[str, bool] | None:
    """Count a paid order that came from a webinar. None when it did not (nothing to do)."""
    fields = attribution_fields(attribution)
    if not fields or not fields["event_id"] or not fields["occurrence_id"] or not order_id:
        return None
    return record_purchase(
        store, tenant_id=tenant_id, mode=mode, event_id=fields["event_id"],
        occurrence_id=fields["occurrence_id"], lead_id=fields["lead_id"], order_id=order_id,
        source=fields["offer_source"], basis=fields["price_basis"], amount=int(amount or 0),
        currency=currency, product_id=product_id, offer_id=str((attribution or {}).get("offer_id") or ""),
        now=now, engagement_context=fields.get(ENGAGEMENT_CONTEXT, ""))


def record_order_refund(store: SittingStore, *, tenant_id: str, mode: str, order: Any,
                        refunded_total: int) -> int:
    """Carry an order's refunded total to the session that sold it. 0 when it was not a webinar's."""
    fields = attribution_fields((order or {}).get("attribution"))
    if not fields or not fields["event_id"] or not fields["occurrence_id"]:
        return 0
    return record_refund(store, tenant_id=tenant_id, mode=mode, event_id=fields["event_id"],
                         occurrence_id=fields["occurrence_id"], order_id=str(order.get("order_id") or ""),
                         refunded_total=refunded_total)


def counters(sitting: Any) -> dict[str, int]:
    """The session's stored counters, by name."""
    return {key: int(value) for key, value in (sitting or {}).items()
            if key.startswith(("n_", "paid_", "refunded_")) and not isinstance(value, (dict, list, str))}


def recount(store: SittingStore, leads: list[dict[str, Any]], *, tenant_id: str, mode: str, event_id: str,
            occurrence_id: str) -> dict[str, Any]:
    """Rebuild a session's counters from the facts and report every difference (§9.3).

    The facts are the flags on each registration and the order and buyer records under the sitting.
    `leads` are the session's registrations in this mode. Reads only; correcting is the caller's choice.
    """
    computed: dict[str, int] = {}

    def bump(name: str, by: int = 1) -> None:
        if by:
            computed[name] = computed.get(name, 0) + by

    for lead in leads:
        for flag in FLAGS:
            if lead.get(f"funnel_{flag}"):
                bump(f"n_{flag}")
    standing: dict[tuple[str, str], list[bool]] = {}
    for order in store.query(tenant_id, orders_prefix(mode, event_id, occurrence_id)):
        source, basis = str(order.get("source")), str(order.get("basis"))
        bump(f"paid_{source}_{basis}", int(order.get("amount") or 0))
        bump(f"refunded_{source}_{basis}", int(order.get("refunded") or 0))
        bump(f"n_purchases_{source}")
        if _fully_refunded(order):
            bump(f"n_refunded_purchases_{source}")
        if order.get("lead_id"):
            standing.setdefault((source, str(order["lead_id"])), []).append(not _fully_refunded(order))
    for buyer in store.query(tenant_id, buyers_prefix(mode, event_id, occurrence_id)):
        bump(f"n_buyers_{buyer.get('source')}")
    # A buyer is "refunded" when none of their orders from that source still stands: read from the
    # orders themselves, so a buyer record that drifted is caught rather than believed.
    for (source, _lead_id), held in standing.items():
        if held and not any(held):
            bump(f"n_refunded_buyers_{source}")
    stored = {k: v for k, v in counters(store.get(tenant_id, sitting_key(mode, event_id, occurrence_id))).items() if v}
    differences = {name: {"stored": stored.get(name, 0), "computed": computed.get(name, 0)}
                   for name in sorted(set(stored) | set(computed))
                   if stored.get(name, 0) != computed.get(name, 0)}
    return {"stored": stored, "computed": computed, "differences": differences, "matches": not differences}


def occurrence_of(event: Any, occurrence_id: str) -> dict[str, Any] | None:
    """The event's own record of a session, or None. An id from a request is checked against the event
    it claims to belong to, never trusted (§5.5)."""
    return occurrence_by_id(event, occurrence_id) if event and occurrence_id else None
