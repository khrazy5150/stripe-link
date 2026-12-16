"""Receipt business rules: keys, payments, snapshots and queue timing. Pure: no I/O, no clock.

plans/CUSTOMER_RECEIPTS.md. Three record types share one tenant+mode partition of the receipts table:

  GROUP#<order_id>                          one per checkout: the payments made on it, the receipts owed,
                                            and any upsell payment attempt still being confirmed
  RECEIPT#<order_id>#<CHECKOUT|UPD<n>>      an immutable financial snapshot
  DELIVERY#RECEIPT#<order_id>#<rev>#<n>     one attempt to email a receipt (receipt != email)

`order_id` is always the FULL internal id of the checkout order (`order_<session id>`); the 8-character
reference printed on a receipt is display only.
"""
from __future__ import annotations

import re
from typing import Any

from stripe_link.domain.tips import fee_breakdown

# Timing. Seconds throughout.
QUIET_WINDOW = 15 * 60          # an abandoned funnel is receipted this long after its last activity
ATTEMPT_LEASE = 90              # an upsell request owns its payment attempt this long (Lambda timeout is 60)
RECOVERY_WINDOW = 24 * 3600     # then an unconfirmed attempt becomes a visible reconciliation exception
CHECKOUT_WAIT = 3 * 24 * 3600   # Stripe retries a webhook for 3 days; an updated receipt waits for receipt #1
AWAITING_CHECKOUT_RECHECK = 5 * 60
DELIVERY_LEASE = 120            # a claimed delivery is someone's for this long
MAX_DELIVERY_ATTEMPTS = 8       # then it is `failed`, off the queue, and the merchant is told

QUEUE_PK = "RECEIPT_QUEUE"
CHECKOUT = "CHECKOUT"

# A Checkout Session counts as a confirmed payment when Stripe says it is paid (plans/CUSTOMER_RECEIPTS.md §3).
# `no_payment_required` counts too: a 100%-discounted or free order has nothing left to confirm, and its
# receipt is how a free digital product's download link reaches the buyer. Only `unpaid` is refused.
CONFIRMED_CHECKOUT_STATUSES = ("paid", "no_payment_required")


# ---- keys -------------------------------------------------------------------------------------------------

def group_sk(order_id: str) -> str:
    return f"GROUP#{order_id}"


def receipt_sk(order_id: str, revision: str) -> str:
    return f"RECEIPT#{order_id}#{revision}"


def receipt_prefix(order_id: str) -> str:
    return f"RECEIPT#{order_id}#"


def delivery_sk(receipt_key: str, n: int) -> str:
    return f"DELIVERY#{receipt_key}#{int(n)}"


def delivery_prefix(receipt_key: str) -> str:
    return f"DELIVERY#{receipt_key}#"


def parent_order_id(session_id: str) -> str:
    """The checkout order every later payment on the same session belongs to."""
    return f"order_{session_id}"


def update_revision(n: int) -> str:
    return f"UPD{int(n)}"


def queue_sort_key(due: int, sk: str) -> str:
    return f"{int(due):012d}#{sk}"


def queued(item: dict[str, Any], sk: str, due: int | None) -> dict[str, Any]:
    """`item` placed on the retry queue at `due`, or taken off it when `due` is None.

    Sparse by construction (§8): an item off the queue carries no queue keys at all, so the GSI holds only
    what is actionable and the sweep never scans.
    """
    out = {k: v for k, v in item.items() if k not in ("GSI1PK", "GSI1SK", "next_attempt_at")}
    if due is not None:
        out.update(GSI1PK=QUEUE_PK, GSI1SK=queue_sort_key(due, sk), next_attempt_at=int(due))
    return out


def backoff(attempts: int) -> int:
    """1, 2, 4, 8 ... minutes, capped at six hours."""
    return int(min(60 * (2 ** max(0, int(attempts) - 1)), 6 * 3600))


# ---- payments ---------------------------------------------------------------------------------------------

def is_confirmed_checkout(payment_status: Any) -> bool:
    return str(payment_status or "") in CONFIRMED_CHECKOUT_STATUSES


# A STORED order's status, read later (a label purchase), where the checkout's status may since have moved on:
# a refund or dispute rewrites it, and an order only reaches those after its payment was confirmed. An
# ALLOWLIST, not "anything but unpaid": a status nobody listed is refused rather than shipped
# (plans/PAYMENT_METHOD_SETTINGS.md §8a).
CONFIRMED_ORDER_STATUSES = frozenset(CONFIRMED_CHECKOUT_STATUSES) | {
    "completed", "partially_refunded", "refunded", "disputed", "cancelled"}


def is_confirmed_order(order: dict[str, Any] | None) -> bool:
    order = order or {}
    status = str(order.get("payment_status") or order.get("status") or "").strip().lower()
    return status in CONFIRMED_ORDER_STATUSES


def payment_key(order: dict[str, Any]) -> str:
    """The payment's unique identity within its group (plans/CUSTOMER_RECEIPTS.md §5).

    The PaymentIntent when there is one. A subscription's first payment arrives on a session with
    `payment_intent: null`, so it falls back to the order, which is just as unique (one order per session).
    """
    pi = str(order.get("payment_intent_id") or "").strip()
    return pi or f"order:{order.get('order_id') or ''}"


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


_QTY_PREFIX = re.compile(r"^\s*\d+\s*[x×]\s*")


def _line_name(line: dict[str, Any]) -> str:
    name = _QTY_PREFIX.sub("", str(line.get("name") or "").strip()).strip()
    tier = str(line.get("tier_label") or "").strip()
    return f"{name} ({tier})" if name and tier else (name or tier or "Item")


def _balanced(amount: int, lines: list[dict[str, Any]], *, shipping: int, discount: int,
              tax: int, fallback_name: str) -> dict[str, Any]:
    """Lines and charges that add up EXACTLY to what the card was charged (§10 payment integrity).

    Stripe reports tax either on top of the lines (exclusive) or inside them (inclusive); which one is
    decided by the arithmetic, not assumed. With no line detail at all (the fetch failed) the merchandise
    is one line carrying whatever the charges do not explain. Anything still unexplained is shown as an
    adjustment rather than silently absorbed, because a receipt that does not add up is the bug this fixes.
    """
    if not lines:
        lines = [{"name": fallback_name or "Your order", "quantity": 1,
                  "amount": amount - shipping - tax + discount, "kind": "item"}]
    subtotal = sum(_int(line.get("amount")) for line in lines)
    tax_included = False
    adjustment = 0
    if subtotal - discount + shipping + tax == amount:
        pass
    elif tax and subtotal - discount + shipping == amount:
        tax_included = True
    else:
        adjustment = amount - (subtotal - discount + shipping + tax)
    return {"lines": lines, "subtotal": subtotal, "shipping": shipping, "discount": discount, "tax": tax,
            "tax_included": tax_included, "adjustment": adjustment}


def _method(order: dict[str, Any]) -> dict[str, Any]:
    """How the payment was made, when the order recorded it (domain/payment_methods.summarize). Absent on
    orders written before methods were recorded; the receipt then leaves the line out."""
    method = order.get("payment_method")
    return {"method": dict(method)} if isinstance(method, dict) and method.get("type") else {}


def checkout_payment(order: dict[str, Any]) -> dict[str, Any]:
    """The checkout charge as a receipt payment: every line, the bump labelled, postage, discount and tax."""
    lines = []
    for line in order.get("line_items") or []:
        if not isinstance(line, dict):
            continue
        lines.append({"name": _line_name(line), "quantity": max(1, _int(line.get("quantity")) or 1),
                      "amount": _int(line.get("amount_subtotal")),
                      "kind": "bump" if line.get("is_order_bump") else "item"})
    amount = _int(order.get("amount_total"))
    # A supporter who covered the fees typed $10.00 and was charged $11.00; the receipt shows both, as the
    # tip card did before they paid (domain/tips.fee_breakdown).
    tip = fee_breakdown(order)
    return {
        "key": payment_key(order),
        "order_id": str(order.get("order_id") or ""),
        "kind": "checkout",
        **({"tip": {"tip": tip[0], "fees_covered": tip[1]}} if tip else {}),
        "payment_intent_id": str(order.get("payment_intent_id") or ""),
        "amount": amount,
        "currency": str(order.get("currency") or "usd"),
        # `created_at` is when the buyer OPENED checkout; an order recorded before `paid_at` existed has
        # only that, which is the best it can say.
        "paid_at": _int(order.get("paid_at") or order.get("created_at")),
        **_method(order),
        # The add-ons' postage joins shipping when it was charged as its own line; an older order has it
        # inside the add-on's amount already, so adding it there would count it twice.
        **_balanced(amount, lines, shipping=_int(order.get("shipping_amount")) + (
                        _int(order.get("bump_shipping_amount")) if order.get("bump_postage_itemized") else 0),
                    discount=_int(order.get("discount_amount")), tax=_int(order.get("tax_amount")),
                    fallback_name=str((order.get("product") or {}).get("name") or "")),
    }


def upsell_payment(order: dict[str, Any]) -> dict[str, Any]:
    """A one-click upsell (or downsell) charge as a receipt payment."""
    amount = _int(order.get("amount_total"))
    shipping = _int(order.get("shipping_amount"))
    name = str((order.get("product") or {}).get("name") or "") or "Additional purchase"
    return {
        "key": payment_key(order),
        "order_id": str(order.get("order_id") or ""),
        "kind": "upsell",
        "payment_intent_id": str(order.get("payment_intent_id") or ""),
        "amount": amount,
        "currency": str(order.get("currency") or "usd"),
        "paid_at": _int(order.get("created_at")),
        **_method(order),
        **_balanced(amount, [{"name": name, "quantity": 1, "amount": amount - shipping, "kind": "upsell"}],
                    shipping=shipping, discount=0, tax=0, fallback_name=name),
    }


# ---- the group --------------------------------------------------------------------------------------------

def new_group(*, tenant_id: str, mode: str, order_id: str, now: int) -> dict[str, Any]:
    return {"tenant_id": tenant_id, "mode": mode, "record_type": "group", "order_id": order_id,
            "payments": {}, "payment_version": 0, "receipted_keys": [], "receipt_revision": 0,
            "has_checkout": False, "last_activity_at": now, "created_at": now, "updated_at": now, "rev": 0}


def payments_of(group: dict[str, Any]) -> list[dict[str, Any]]:
    """The group's payments in the order they were recorded."""
    return sorted((group.get("payments") or {}).values(), key=lambda p: (_int(p.get("version")), str(p.get("key"))))


def owed_keys(group: dict[str, Any]) -> list[str]:
    """Payments no receipt has covered yet."""
    covered = set(group.get("receipted_keys") or [])
    return [p["key"] for p in payments_of(group) if p.get("key") not in covered]


def attempt_unresolved(group: dict[str, Any]) -> bool:
    """An attempt is unresolved while `open`, whether its lease is live or expired (§4a)."""
    return str((group.get("attempt") or {}).get("state") or "") == "open"


def group_due(group: dict[str, Any]) -> int | None:
    """When the sweep must next look at this group, or None when there is no reason to (§6b).

    Two independent reasons: a receipt is owed, or a payment attempt is unresolved. The earliest of them.
    """
    dues = []
    attempt = group.get("attempt") or {}
    if attempt_unresolved(group):
        dues.append(_int(attempt.get("next_check_at") or attempt.get("lease_until")))
    if owed_keys(group):
        ended = _int(group.get("funnel_ended_at"))
        due = ended if ended else _int(group.get("last_activity_at")) + QUIET_WINDOW
        dues.append(max(due, _int(group.get("hold_until"))))
    return min(dues) if dues else None


def finalize_blocker(group: dict[str, Any], now: int) -> str:
    """Why an updated receipt cannot be built yet, or "" when it can (§6b, in the plan's order)."""
    if not owed_keys(group):
        return "nothing_owed"
    if attempt_unresolved(group):
        return "attempt_unresolved"
    if not group.get("funnel_ended_at") and _int(group.get("last_activity_at")) > now - QUIET_WINDOW:
        return "quiet_window"
    # Upsells recorded before their checkout (the buyer clicked faster than the webhook arrived): wait for
    # receipt #1, so the update can say what was paid before. Not forever -- Stripe stops retrying.
    if not group.get("has_checkout") and now < _int(group.get("created_at")) + CHECKOUT_WAIT:
        return "awaiting_checkout"
    return ""


def build_snapshot(group: dict[str, Any], *, revision: str, keys: list[str], now: int) -> dict[str, Any]:
    """The immutable financial content of one receipt.

    `keys` are the payments this receipt is FOR. A checkout receipt lists only its own charge; an updated
    receipt lists every payment on the order, marks the new ones, and totals "previously paid",
    "additional payments" and "total paid for your order".
    """
    new = set(keys)
    kind = "checkout" if revision == CHECKOUT else "update"
    payments = [p for p in payments_of(group) if kind == "update" or p.get("key") in new]
    listed = [{**p, "new": p.get("key") in new} for p in payments]
    additional = sum(_int(p.get("amount")) for p in listed if p["new"])
    total = sum(_int(p.get("amount")) for p in listed)
    first = listed[0] if listed else {}
    return {
        "revision": revision,
        "kind": kind,
        "order_id": str(group.get("order_id") or ""),
        "currency": str(first.get("currency") or group.get("currency") or "usd"),
        "customer": dict(group.get("customer") or {}),
        "payments": listed,
        "totals": {"previously_paid": total - additional, "additional": additional, "total": total},
        "created_at": now,
    }


def order_snapshot(order: dict[str, Any], *, now: int) -> dict[str, Any]:
    """Receipt #1's snapshot rebuilt from the order alone, for the page a buyer opens from "View your
    order" (plans/WEBINAR_SALES.md §18.12).

    The same `checkout_payment` and `build_snapshot` the stored receipt was made by, so the page and the
    email list the same lines and the same total. The customer is left out: the page greets nobody by
    name, because the proof that opens it is a link, not an inbox.
    """
    payment = checkout_payment(order)
    group = {"order_id": payment["order_id"], "currency": payment["currency"],
             "payments": {payment["key"]: {**payment, "version": 1}}}
    return build_snapshot(group, revision=CHECKOUT, keys=[payment["key"]], now=now)


# ---- deliveries -------------------------------------------------------------------------------------------

def new_delivery(*, tenant_id: str, mode: str, order_id: str, receipt_key: str, n: int, to: str,
                 reason: str, delivery_attempt_id: str, now: int) -> dict[str, Any]:
    sk = delivery_sk(receipt_key, n)
    return queued({"tenant_id": tenant_id, "mode": mode, "record_type": "delivery", "order_id": order_id,
                   "receipt_sk": receipt_key, "n": int(n), "delivery_attempt_id": delivery_attempt_id,
                   "to": str(to or "").strip(), "reason": reason, "state": "pending", "attempts": 0,
                   "created_at": now, "updated_at": now, "rev": 1}, sk, now)


def delivery_claimable(delivery: dict[str, Any], now: int) -> bool:
    """§7 claim condition: due, and either pending or held by a lease that has lapsed."""
    if _int(delivery.get("next_attempt_at")) > now or "GSI1PK" not in delivery:
        return False
    state = str(delivery.get("state") or "")
    return state == "pending" or (state == "sending" and _int(delivery.get("lease_until")) < now)


def delivery_in_flight(delivery: dict[str, Any]) -> bool:
    """Still on its way: an updated receipt must wait behind it (§7 ordering)."""
    return str(delivery.get("state") or "") in ("pending", "sending")
