"""What a webinar's management screen reports (plans/WEBINAR_SALES.md §9.3, P6).

A READ MODEL, and nothing else. Every number here is one of the counters a session's record already
keeps (`webinar_sales.counters`), which registration, the room and the payment webhooks write, each in
its own transaction. Nothing is counted here, nothing is stored here, and nothing here is read by
registration, checkout, the reminders or the room: this module turns counters into the figures a tenant
reads, with the denominator each figure was approved with.

Three rules it exists to hold in one place:

* **Each rate has its own denominator.** Buying during the scheduled session is measured against the
  people who attended it; buying from the replay against the people who watched the replay; buying after
  registering against the people registered. A sale after registering is therefore never part of the
  session's conversion.
* **Purchases and buyers are different figures** and are never added together: one registrant who buys
  twice is one buyer and two purchases.
* **What is left after refunds is derived, never stored** (`webinar_sales.net_figures`).

There is deliberately no "registration rate": no store counts visitors in a way that can be divided
into registrations (decision I, §15.2). The screen shows the page's visits beside these figures, under
its own label.

The same function is given a session's stored counters and the counters a recount computes from the
facts, so "the screen equals a recount" is a comparison of two calls to it.
"""
from __future__ import annotations

from typing import Any

from . import webinar_sales as ws

# What a tenant reads for each place a sale can come from. No word here may imply a live presenter
# (§15.3 refinement 7).
SOURCE_LABELS = {
    ws.SOURCE_ROOM: "During the scheduled session",
    ws.SOURCE_REPLAY: "From the replay",
    ws.SOURCE_POST_REGISTRATION: "After registering",
}
BOUGHT_LABELS = {
    ws.SOURCE_ROOM: "Bought during the scheduled session",
    ws.SOURCE_REPLAY: "Bought from the replay",
    ws.SOURCE_POST_REGISTRATION: "Bought after registering",
}
OF_REGISTERED = "of registered"
OF_ATTENDED = "of those who attended"
OF_WATCHED = "of those who watched the replay"


def _figures(stored: Any) -> dict[str, int]:
    """Counters by name, from a session's record or from a plain `{name: number}` (a recount's)."""
    if not isinstance(stored, dict):
        return {}
    out: dict[str, int] = {}
    for key, value in stored.items():
        if not str(key).startswith(("n_", "paid_", "refunded_")) or isinstance(value, (dict, list, str, bool)):
            continue
        try:
            out[str(key)] = int(value)
        except (TypeError, ValueError):
            continue
    return out


def add_counters(*many: Any) -> dict[str, int]:
    """Several sessions' counters as one: an event's figures are its sessions' summed, never a second
    set of counters that could disagree with them."""
    total: dict[str, int] = {}
    for stored in many:
        for name, value in _figures(stored).items():
            total[name] = total.get(name, 0) + value
    return total


def _stage(key: str, label: str, count: int, of: int | None = None, of_label: str = "") -> dict[str, Any]:
    """One line of the funnel. `rate` is None when there is nothing to divide by: a tenant is shown
    "no one attended yet", never 0% of nobody."""
    row: dict[str, Any] = {"key": key, "label": label, "count": int(count)}
    if of is not None:
        row.update(of=int(of), of_label=of_label,
                   rate=(round(int(count) / int(of), 4) if int(of) > 0 else None))
    return row


def currency_of(*sittings: Any) -> str:
    """The currency the figures are in, from what a session was frozen with. Empty when no session of
    the event has been frozen with an offer: the screen then falls back to the product's own price."""
    for sitting in sittings:
        offer = ((sitting or {}).get("terms") or {}).get("offer") if isinstance(sitting, dict) else None
        currency = str(((offer or {}).get("regular") or {}).get("currency") or "").lower()
        if currency:
            return currency
    return ""


def performance(stored: Any, *, registered: int, currency: str = "") -> dict[str, Any]:
    """The figures of §9.3 from one set of counters: a session's, or an event's summed."""
    f = _figures(stored)
    n = lambda name: max(0, f.get(name, 0))      # noqa: E731
    registered = max(0, int(registered or 0))
    attended, watched = n("n_live_attended"), n("n_replay_watched")
    net = ws.net_figures(f)

    def buyers(source: str) -> int:
        return n(f"n_buyers_{source}")

    labels = ws.FLAG_LABELS
    groups = [
        {"key": "scheduled", "label": "Scheduled session", "stages": [
            _stage("live_attended", labels["live_attended"], attended, registered, OF_REGISTERED),
            _stage("live_pitch", labels["live_pitch"], n("n_live_pitch"), attended, OF_ATTENDED),
            _stage("live_offer_seen", labels["live_offer_seen"], n("n_live_offer_seen"), attended, OF_ATTENDED),
            _stage("live_clicked", labels["live_clicked"], n("n_live_clicked"), attended, OF_ATTENDED),
            # SESSION CONVERSION: its own denominator, and only sales made in the session.
            _stage("live_bought", BOUGHT_LABELS[ws.SOURCE_ROOM], buyers(ws.SOURCE_ROOM), attended, OF_ATTENDED),
        ]},
        {"key": "replay", "label": "Replay", "stages": [
            # Opening the page is not watching it (§17.10): a count, with no rate of its own.
            _stage("replay_opened", labels["replay_opened"], n("n_replay_opened")),
            _stage("replay_watched", labels["replay_watched"], watched),
            _stage("replay_pitch", labels["replay_pitch"], n("n_replay_pitch"), watched, OF_WATCHED),
            _stage("replay_offer_seen", labels["replay_offer_seen"], n("n_replay_offer_seen"), watched, OF_WATCHED),
            _stage("replay_clicked", labels["replay_clicked"], n("n_replay_clicked"), watched, OF_WATCHED),
            # REPLAY CONVERSION: against the people who watched the replay, nobody else.
            _stage("replay_bought", BOUGHT_LABELS[ws.SOURCE_REPLAY], buyers(ws.SOURCE_REPLAY), watched, OF_WATCHED),
        ]},
        {"key": "post_registration", "label": "After registering", "stages": [
            _stage("post_registration_clicked", labels["post_registration_clicked"],
                   n("n_post_registration_clicked"), registered, OF_REGISTERED),
            _stage("post_registration_bought", BOUGHT_LABELS[ws.SOURCE_POST_REGISTRATION],
                   buyers(ws.SOURCE_POST_REGISTRATION), registered, OF_REGISTERED),
        ]},
    ]
    sources = []
    for source in (ws.SOURCE_ROOM, ws.SOURCE_REPLAY, ws.SOURCE_POST_REGISTRATION):
        paid = {basis: n(f"paid_{source}_{basis}") for basis in ws.BASES}
        refunded = {basis: n(f"refunded_{source}_{basis}") for basis in ws.BASES}
        sources.append({
            "key": source, "label": SOURCE_LABELS[source],
            # Side by side, never summed into each other (§9.3).
            "purchases": n(f"n_purchases_{source}"), "refunded_purchases": n(f"n_refunded_purchases_{source}"),
            "net_purchases": net[f"net_purchases_{source}"],
            "buyers": buyers(source), "refunded_buyers": n(f"n_refunded_buyers_{source}"),
            "net_buyers": net[f"net_buyers_{source}"],
            "paid": sum(paid.values()), "refunded": sum(refunded.values()), "net_sales": net[f"net_sales_{source}"],
            "by_price": [{"key": basis, "label": "Limited-time price" if basis == ws.BASIS_FLASH else "Regular price",
                          "paid": paid[basis], "refunded": refunded[basis], "net": paid[basis] - refunded[basis]}
                         for basis in (ws.BASIS_FLASH, ws.BASIS_REGULAR)],
        })
    return {
        "registered": registered, "currency": str(currency or "").lower(), "groups": groups, "sources": sources,
        "totals": {"purchases": sum(row["purchases"] for row in sources),
                   "refunded_purchases": sum(row["refunded_purchases"] for row in sources),
                   "net_purchases": sum(row["net_purchases"] for row in sources),
                   "paid": sum(row["paid"] for row in sources), "refunded": sum(row["refunded"] for row in sources),
                   "net_sales": sum(row["net_sales"] for row in sources)},
        "has_activity": bool(registered or any(f.values())),
    }


def unique_buyers(buyer_records: Any) -> dict[str, int]:
    """`{occurrence_id: people}`: the registrants who bought anything in a session, each ONCE.

    The sales table's rows count buyers per place a sale was made (`n_buyers_<source>`), and somebody who
    bought after registering and again during the session is a buyer in both rows. Those rows cannot be
    added into "buyers in total"; this is that figure, read from the buyer records themselves (one per
    registrant per place, `webinar_sales.buyer_key`). A registration belongs to one session, so the
    event's total is the sum of its sessions'.

    Like the rows beside it, it is HISTORY: somebody whose purchase was refunded still bought.

    WHAT A BUYER IS, exactly (author, 2026-12-20). A buyer is a REGISTRATION (`lead_id`) with at least
    one purchase. In a session: the registrations for that session that bought, each once, wherever they
    bought. For the webinar: the sum of its sessions' -- so deduplicated WITHIN a registration, and NOT
    across registrations. One person who registers for two sessions and buys in both is two buyers,
    because nothing in these records says the two registrations are one person. Buyer identity is not
    redesigned here and no identity is introduced to merge them.
    """
    people: dict[str, set[str]] = {}
    for record in buyer_records or []:
        if not isinstance(record, dict):
            continue
        occurrence_id, lead_id = str(record.get("occurrence_id") or ""), str(record.get("lead_id") or "")
        if occurrence_id and lead_id and str(record.get("source") or "") in ws.SOURCES:
            people.setdefault(occurrence_id, set()).add(lead_id)
    return {occurrence_id: len(found) for occurrence_id, found in people.items()}


def with_unique_buyers(figures: Any, count: int) -> Any:
    """The same figures with `totals.buyers` set. Only ever from `unique_buyers`: never a sum of rows."""
    if isinstance(figures, dict) and isinstance(figures.get("totals"), dict):
        figures["totals"]["buyers"] = max(0, int(count or 0))
    return figures


def seats_of(sitting: Any) -> int:
    """Registrations holding a seat on this mode's record of a session."""
    try:
        return max(0, int((sitting or {}).get(ws.SEATS) or 0))
    except (TypeError, ValueError, AttributeError):
        return 0


def session_performance(sitting: Any, *, registered: int | None = None) -> dict[str, Any]:
    """One session's figures, from its own record in one mode."""
    return performance(sitting, registered=seats_of(sitting) if registered is None else registered,
                       currency=currency_of(sitting))


def event_performance(sittings: list[dict[str, Any]]) -> dict[str, Any]:
    """An event's figures in one mode: every one of its sessions' counters, summed. `sittings` are that
    mode's session records, so test registrations and sales never appear beside live ones (§22.9)."""
    rows = [row for row in sittings or [] if isinstance(row, dict) and row.get("occurrence_id")]
    out = performance(add_counters(*rows), registered=sum(seats_of(row) for row in rows),
                      currency=currency_of(*rows))
    out["sessions"] = len(rows)
    return out


def recount_report(store: Any, leads: list[dict[str, Any]], *, tenant_id: str, mode: str, event_id: str,
                   occurrence_id: str) -> dict[str, Any]:
    """A session's figures as stored and as rebuilt from the facts, and whether they agree (§9.3).

    Reads only. `leads` are the session's registrations; those of the other mode are left out here, so
    a caller cannot make a test session's recount read a live registration's flags.
    """
    mine = [lead for lead in leads or []
            if str(lead.get("stripe_mode") or "").strip().lower() == str(mode).strip().lower()]
    result = ws.recount(store, mine, tenant_id=tenant_id, mode=mode, event_id=event_id, occurrence_id=occurrence_id)
    sitting = store.get(tenant_id, ws.sitting_key(mode, event_id, occurrence_id))
    registered, currency = seats_of(sitting), currency_of(sitting)
    return {
        "occurrence_id": occurrence_id, "matches": result["matches"],
        "differences": [{"name": name, **values} for name, values in result["differences"].items()],
        "shown": performance(result["stored"], registered=registered, currency=currency),
        "recounted": performance(result["computed"], registered=registered, currency=currency),
    }
