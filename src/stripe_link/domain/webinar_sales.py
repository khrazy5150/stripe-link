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
                                        duration_minutes, ends_at, occurrence_by_id, replay_until,
                                        session_state, starts_at)
from stripe_link.domain.funnels import POST_REGISTRATION_CONTEXT, post_registration_offer
from stripe_link.domain.opportunities import STAGE_LANDING, stage_opportunities
from stripe_link.domain.pricing import PricingError, recurring_terms, resolve_offer

# Where a purchase came from. Set by the server, never by the page (§6.3).
SOURCE_POST_REGISTRATION = "post_registration"
SOURCE_ROOM = "webinar_room"
SOURCE_REPLAY = "webinar_replay"
SOURCES = (SOURCE_POST_REGISTRATION, SOURCE_ROOM, SOURCE_REPLAY)

BASIS_REGULAR = "regular"
BASIS_FLASH = "flash"          # P2. Named here so a counter key never has to be renamed.
BASES = (BASIS_REGULAR, BASIS_FLASH)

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

# Funnel stages a registrant passes once each (§9.3, §14.8). Live and replay are never mixed.
FLAGS = (
    "live_attended", "live_pitch", "live_offer_seen", "live_clicked",
    "replay_watched", "replay_pitch", "replay_offer_seen", "replay_clicked",
    "post_registration_clicked",
)

SITTINGS = "sittings"
LEADS = "leads"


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

    `table` is SITTINGS (key = a sort key from the helpers below) or LEADS (key = the lead id).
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


class Conflict(Exception):
    """A transaction did not commit because an expectation failed. `failed` holds the indexes of the
    writes whose own condition was false; every other write was fine and was not applied either."""

    def __init__(self, failed: list[int]):
        super().__init__(f"conditions failed at {failed}")
        self.failed = list(failed)


class SittingStore(Protocol):
    def get(self, tenant_id: str, key: str) -> dict[str, Any] | None: ...
    def query(self, tenant_id: str, prefix: str) -> list[dict[str, Any]]: ...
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
    return {"offer_id": str(raw["offer_id"]).strip(), "appears_at_seconds": max(0, appears),
            "button_label": str(raw.get("button_label") or "").strip()[:BUTTON_LABEL_MAX]}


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
    if int(appears) >= duration_minutes(event) * 60:
        raise ValueError("The offer must appear before the recording ends.")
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
                      "duration_seconds": duration_minutes(event) * 60},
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
    return terms


def is_frozen(sitting: Any) -> bool:
    """LOCKED means this, and only this: the terms are stored. Never a countdown (§15.1)."""
    return isinstance((sitting or {}).get("terms"), dict)


def due_for_freezing(event: Any, occurrence: Any, *, now: int) -> bool:
    """A booked session the sweep should freeze now: it starts within the lead time, or has started and
    could still be watched or bought from."""
    return session_phase(event, occurrence, now=now) not in (PHASE_CANCELLED, PHASE_CLOSED) \
        and starts_at(occurrence) - int(now) <= FREEZE_LEAD_SECONDS


def freeze_write(tenant_id: str, mode: str, event_id: str, occurrence: Any, terms: dict[str, Any]) -> Write:
    occurrence_id = str((occurrence or {}).get("occurrence_id") or "")
    return Write(SITTINGS, tenant_id, sitting_key(mode, event_id, occurrence_id),
                 set={"terms": terms, "starts_at": starts_at(occurrence)},
                 set_once=_identity(tenant_id, mode, event_id, occurrence_id),
                 expect_absent=("terms",))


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
            reachable = bool(recording_check(url))
        except Exception:  # noqa: BLE001 - a check that cannot run says nothing; it must not stop a freeze
            reachable = None
    terms = build_terms(event, offer, products, now=now, recording_reachable=reachable)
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
    return any(str(p.get("product_id") or "") == str(product_id) and not p.get("refunded")
               for p in (lead or {}).get("purchases") or [] if isinstance(p, dict))


# ---------------------------------------------------------------------------------------------------------
# What the room is told
# ---------------------------------------------------------------------------------------------------------

def room_state(event: Any, occurrence: Any, sitting: Any, lead: Any, *, now: int) -> dict[str, Any]:
    """What one verified registrant's room may know right now (§7.1).

    The recording's address is given only while their session is running or its replay is open. The
    offer is given once the session has started, never before: nothing is disclosed from a session the
    caller has not frozen first, and a session that has not started has nothing to sell yet.
    """
    phase = session_phase(event, occurrence, now=now)
    state: dict[str, Any] = {"phase": phase, "now": int(now)}
    terms = (sitting or {}).get("terms") if is_frozen(sitting) else None
    if not terms or phase in (PHASE_UPCOMING, PHASE_CLOSED, PHASE_CANCELLED):
        return state
    recording = terms.get("recording") or {}
    if phase in (PHASE_LIVE, PHASE_REPLAY) and recording.get("url"):
        state["recording"] = {"src": recording["url"]}
    offer = terms.get("offer")
    if offer:
        if has_bought(lead, offer.get("product_id") or ""):
            state["bought"] = True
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
    return state


def beacon_flags(event: Any, occurrence: Any, sitting: Any, *, position: int, offer_seen: bool,
                 now: int) -> list[str]:
    """Which funnel stages one accepted beacon is evidence of (§9.3). Position is the browser's word at
    thirty-second resolution: good enough for a funnel, and never used to authorize anything."""
    phase = session_phase(event, occurrence, now=now)
    prefix = {PHASE_LIVE: "live", PHASE_REPLAY: "replay"}.get(phase)
    if not prefix:
        return []
    flags = ["live_attended" if prefix == "live" else "replay_watched"]
    offer = ((sitting or {}).get("terms") or {}).get("offer") if is_frozen(sitting) else None
    if offer:
        if int(position or 0) >= int(offer.get("appears_at_seconds") or 0):
            flags.append(f"{prefix}_pitch")
        if offer_seen:
            flags.append(f"{prefix}_offer_seen")
    return flags


# ---------------------------------------------------------------------------------------------------------
# Who may buy what, at which price (§14.3). P1: the regular price only.
# ---------------------------------------------------------------------------------------------------------

_NOT_YET = Refused("not_available_yet", "This offer is not available yet.")
_GONE = Refused("webinar_closed", "This webinar is no longer available.")
_CANCELLED = Refused("session_cancelled", "This session was cancelled.")
_NO_OFFER = Refused("offer_unavailable", "This offer is not available.")


def authorize_room_purchase(lead: Any, event: Any, occurrence: Any, sitting: Any, *, offer_id: str,
                            now: int) -> dict[str, Any]:
    """The decision for a purchase from the room: {source, basis, offer, price}. Raises Refused.

    The caller has verified the registrant and frozen the session. No row of the matrix ever substitutes
    a different price for the one the room showed.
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
    offer = ((sitting or {}).get("terms") or {}).get("offer") if is_frozen(sitting) else None
    if not offer or str(offer.get("offer_id") or "") != str(offer_id or ""):
        raise _NO_OFFER
    if phase == PHASE_LIVE and int(now) < starts_at(occurrence) + int(offer.get("appears_at_seconds") or 0):
        raise _NOT_YET
    if has_bought(lead, offer.get("product_id") or ""):
        raise Refused("already_bought", "You already have this. Check your email for your purchase details.")
    return {"source": SOURCE_ROOM if phase == PHASE_LIVE else SOURCE_REPLAY, "basis": BASIS_REGULAR,
            "offer_id": offer["offer_id"], "product_id": offer.get("product_id") or "",
            "product_name": offer.get("product_name") or "", "price": dict(offer.get("regular") or {}),
            "price_context": "standard"}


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


def checkout_note(tenant_id: str, lead_id: str, *, session_id: str, source: str, basis: str, now: int) -> Write:
    """Every registrant checkout is recorded on the registration (§6.2): the server-side record of a
    click, and what lets a cancellation expire what is still open."""
    return Write(LEADS, tenant_id, lead_id, expect_exists=True,
                 append={"checkout_sessions": [{"id": session_id, "source": source, "basis": basis,
                                                "at": int(now)}]})


def record_purchase(store: SittingStore, *, tenant_id: str, mode: str, event_id: str, occurrence_id: str,
                    lead_id: str, order_id: str, source: str, basis: str, amount: int, currency: str,
                    product_id: str, offer_id: str, now: int) -> dict[str, bool]:
    """Count one paid order, once. Safe against a redelivered webhook: the order's own record under the
    sitting is the condition, so a second delivery finds it and adds nothing.

    Returns {counted, first_for_buyer}. The buyer is counted through their own record, per source.
    """
    if source not in SOURCES or basis not in BASES:
        raise ValueError("Unknown purchase source or price basis.")
    key = order_key(mode, event_id, occurrence_id, order_id)
    order_write = Write(SITTINGS, tenant_id, key, expect_new=True, put={
        "document_type": "sitting_order", "tenant_id": tenant_id, "stripe_mode": _mode(mode),
        "event_id": event_id, "occurrence_id": occurrence_id, "order_id": order_id, "lead_id": lead_id,
        "source": source, "basis": basis, "amount": int(amount), "currency": str(currency or "usd").lower(),
        "refunded": 0, "product_id": product_id, "created_at": int(now)})
    counters = _sitting_touch(tenant_id, mode, event_id, occurrence_id,
                              {f"n_purchases_{source}": 1, f"paid_{source}_{basis}": int(amount)})
    on_lead = Write(LEADS, tenant_id, lead_id, expect_exists=True, append={"purchases": [{
        "order_id": order_id, "product_id": product_id, "offer_id": offer_id, "source": source,
        "basis": basis, "amount": int(amount), "currency": str(currency or "usd").lower(), "at": int(now)}]})
    counted = True
    try:
        store.transact([order_write, counters, on_lead])
    except Conflict as conflict:
        if 0 in conflict.failed:
            counted = False
        else:
            # The registration has gone (a tenant's test-data reset). The sale is still a sale.
            try:
                store.transact([order_write, counters])
            except Conflict:
                counted = False
    first = False
    if lead_id:
        try:
            store.transact([
                Write(SITTINGS, tenant_id, buyer_key(mode, event_id, occurrence_id, source, lead_id),
                      expect_new=True, put={"document_type": "sitting_buyer", "tenant_id": tenant_id,
                                            "stripe_mode": _mode(mode), "event_id": event_id,
                                            "occurrence_id": occurrence_id, "lead_id": lead_id,
                                            "source": source, "order_id": order_id, "at": int(now)}),
                _sitting_touch(tenant_id, mode, event_id, occurrence_id, {f"n_buyers_{source}": 1}),
            ])
            first = True
        except Conflict:
            first = False
    return {"counted": counted, "first_for_buyer": first}


def record_refund(store: SittingStore, *, tenant_id: str, mode: str, event_id: str, occurrence_id: str,
                  order_id: str, refunded_total: int) -> int:
    """Bring one order's refunded figure up to Stripe's total, and the session's with it. Returns the
    amount added (0 for a repeat). Stripe reports a TOTAL, so retries and partial refunds converge.

    An order refunded in full stops counting as a purchase (§9.3: "a paid order, not fully refunded").
    """
    key = order_key(mode, event_id, occurrence_id, order_id)
    for _attempt in range(3):
        record = store.get(tenant_id, key)
        if not record:
            return 0
        before = int(record.get("refunded") or 0)
        total = min(max(int(refunded_total or 0), before), int(record.get("amount") or 0))
        delta = total - before
        if delta <= 0:
            return 0
        source, basis = str(record.get("source")), str(record.get("basis"))
        add = {f"refunded_{source}_{basis}": delta}
        if total >= int(record.get("amount") or 0) > before:
            add[f"n_purchases_{source}"] = -1
        try:
            store.transact([
                Write(SITTINGS, tenant_id, key, set={"refunded": total}, expect_equal={"refunded": before}),
                _sitting_touch(tenant_id, mode, event_id, occurrence_id, add),
            ])
            return delta
        except Conflict:
            continue
    return 0


def attribution_fields(metadata: Any) -> dict[str, str]:
    """What a registrant checkout stamped on its Stripe session, as it belongs on `order.attribution`
    (§6.3). Empty for every other sale: `offer_source` is set only by the registrant path, on the
    server, so its presence is what says the ids beside it were verified."""
    metadata = metadata if isinstance(metadata, dict) else {}
    source = str(metadata.get("offer_source") or "")
    if source not in SOURCES:
        return {}
    basis = str(metadata.get("price_basis") or "")
    return {"offer_source": source, "price_basis": basis if basis in BASES else BASIS_REGULAR,
            "lead_id": str(metadata.get("lead_id") or ""), "event_id": str(metadata.get("event_id") or ""),
            "occurrence_id": str(metadata.get("occurrence_id") or "")}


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
        now=now)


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
    for order in store.query(tenant_id, orders_prefix(mode, event_id, occurrence_id)):
        source, basis = str(order.get("source")), str(order.get("basis"))
        amount, refunded = int(order.get("amount") or 0), int(order.get("refunded") or 0)
        bump(f"paid_{source}_{basis}", amount)
        bump(f"refunded_{source}_{basis}", refunded)
        if refunded < amount or amount == 0:
            bump(f"n_purchases_{source}")
    for buyer in store.query(tenant_id, buyers_prefix(mode, event_id, occurrence_id)):
        bump(f"n_buyers_{buyer.get('source')}")
    stored = {k: v for k, v in counters(store.get(tenant_id, sitting_key(mode, event_id, occurrence_id))).items() if v}
    differences = {name: {"stored": stored.get(name, 0), "computed": computed.get(name, 0)}
                   for name in sorted(set(stored) | set(computed))
                   if stored.get(name, 0) != computed.get(name, 0)}
    return {"stored": stored, "computed": computed, "differences": differences, "matches": not differences}


def occurrence_of(event: Any, occurrence_id: str) -> dict[str, Any] | None:
    """The event's own record of a session, or None. An id from a request is checked against the event
    it claims to belong to, never trusted (§5.5)."""
    return occurrence_by_id(event, occurrence_id) if event and occurrence_id else None
