"""Receipt use cases (plans/CUSTOMER_RECEIPTS.md), written against `ReceiptStore` and plain callables.

Nothing here imports an SDK. Handlers wire in the DynamoDB store (`repositories/receipts.py`), the mailer,
the notifications table and Stripe; the tests wire in an in-memory store and fakes.

Every group/delivery write is read -> decide -> write-if-unchanged (`rev`, see writes.py). A write that loses
a race is retried from a fresh read where the caller is the only one who can do the work (recording a
payment), and abandoned where someone else will (finalizing, delivering: the sweep revisits).
"""
from __future__ import annotations

import copy
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from stripe_link.domain.receipting import model
from stripe_link.domain.receipts import snapshot_receipt_content
from stripe_link.domain.receipting.writes import (
    ABSENT, CONTENTION, FAULT, ORDERS, RECEIPTS, TRANSIENT, Check, Put, TransactionCancelled, classify,
)

logger = logging.getLogger(__name__)

_RETRIES = 6


class ReceiptStore(Protocol):
    """The receipts table, always addressed by tenant AND mode (§8 isolation)."""

    def get(self, tenant_id: str, mode: str, sk: str) -> dict[str, Any] | None:
        """Strongly consistent read. The item carries its `SK`, never its partition key."""

    def query_prefix(self, tenant_id: str, mode: str, prefix: str) -> list[dict[str, Any]]:
        """Every item in the tenant+mode partition whose SK starts with `prefix` (consistent)."""

    def transact(self, ops: list[Put | Check]) -> None:
        """All or nothing. Raises `TransactionCancelled` with one reason per operation."""

    def due(self, now: int, limit: int) -> list[tuple[str, str, str]]:
        """(tenant_id, mode, sk) of queued items whose time has come, earliest first."""


class AttemptInProgress(Exception):
    """An earlier upsell payment on this order is still being confirmed (§4a): refuse, never overwrite.

    Carries the open attempt, so a caller can tell "the same checkout is still open" (offer its link again)
    from "something else is in flight" (plans/POST_PURCHASE_PAYMENT_PATHS.md §4b)."""

    def __init__(self, parent_order_id: str, attempt: dict[str, Any] | None = None):
        super().__init__(parent_order_id)
        self.attempt = dict(attempt or {})


class PermanentDeliveryFailure(Exception):
    """The address can never receive (reserved, malformed, missing): retrying cannot help."""


class ReceiptNotFound(Exception):
    pass


@dataclass
class Deps:
    """The outside world, as plain callables. Each has a production default in the handler wiring."""
    mailer: Callable[..., dict[str, Any]] | None = None
    email_context: Callable[..., dict[str, str]] | None = None
    render: Callable[..., dict[str, str]] | None = None
    notify: Callable[[str, str, dict[str, Any]], Any] | None = None
    find_upsell_payment: Callable[[str, str, dict[str, Any]], dict[str, Any]] | None = None
    after_upsell_recorded: Callable[[dict[str, Any]], Any] | None = None
    new_id: Callable[[], str] = field(default=lambda: uuid.uuid4().hex)


# ---- group plumbing ---------------------------------------------------------------------------------------

def _group_put(group_before: dict[str, Any] | None, group_after: dict[str, Any], now: int) -> Put:
    """The group written over exactly the image it was computed from, re-queued for its next reason."""
    rev = int((group_before or {}).get("rev") or 0)
    sk = model.group_sk(group_after["order_id"])
    after = {k: v for k, v in group_after.items() if k != "SK"}
    after.update(rev=rev + 1, updated_at=now)
    return Put(RECEIPTS, after["tenant_id"], after["mode"], sk, model.queued(after, sk, model.group_due(after)),
               expect=ABSENT if group_before is None else rev)


def _load_group(store: ReceiptStore, tenant_id: str, mode: str, order_id: str):
    found = store.get(tenant_id, mode, model.group_sk(order_id))
    base = copy.deepcopy(found) if found else model.new_group(tenant_id=tenant_id, mode=mode,
                                                              order_id=order_id, now=0)
    return found, base


def _fresh(base: dict[str, Any], found: dict[str, Any] | None, now: int) -> dict[str, Any]:
    if found is None:
        base.update(created_at=now, last_activity_at=now)
    return base


def _receipt_item(group: dict[str, Any], revision: str, keys: list[str], now: int,
                  links: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"tenant_id": group["tenant_id"], "mode": group["mode"], "record_type": "receipt",
            "order_id": group["order_id"], "revision": revision, "page_id": group.get("page_id", ""),
            "snapshot": model.build_snapshot(group, revision=revision, keys=keys, now=now),
            "links": dict(links or {}), "created_at": now}


def _initial_delivery(group: dict[str, Any], receipt_key: str, now: int, deps: Deps) -> Put | None:
    to = str((group.get("customer") or {}).get("email") or "").strip()
    if not to:
        return None
    item = model.new_delivery(tenant_id=group["tenant_id"], mode=group["mode"], order_id=group["order_id"],
                              receipt_key=receipt_key, n=1, to=to, reason="initial",
                              delivery_attempt_id=f"dlv_{deps.new_id()}", now=now)
    return Put(RECEIPTS, group["tenant_id"], group["mode"], model.delivery_sk(receipt_key, 1), item, expect=ABSENT)


def _identity_from_order(group: dict[str, Any], order: dict[str, Any]) -> None:
    customer = order.get("customer") or {}
    if customer.get("email") or customer.get("name"):
        group["customer"] = {"name": str(customer.get("name") or ""), "email": str(customer.get("email") or "")}
    group.setdefault("currency", str(order.get("currency") or "usd"))
    page_id = str((order.get("attribution") or {}).get("page_id") or "")
    if page_id:
        group["page_id"] = page_id


def _add_payment(group: dict[str, Any], payment: dict[str, Any]) -> None:
    version = int(group.get("payment_version") or 0) + 1
    group.setdefault("payments", {})[payment["key"]] = {**payment, "version": version}
    group["payment_version"] = version


# ---- §6a receipt #1, in the checkout transaction ----------------------------------------------------------

def record_checkout(store: ReceiptStore, *, tenant_id: str, mode: str, order: dict[str, Any], now: int,
                    links: dict[str, Any] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    """Write the checkout order, its group, receipt #1 and that receipt's first delivery, atomically.

    The order write is the webhook's idempotency claim, exactly as before: a redelivered event finds the
    order there and the whole transaction cancels as a duplicate. The caller has already checked that
    the session is a confirmed payment (`model.is_confirmed_checkout`).
    """
    deps = deps or Deps()
    order_id = str(order["order_id"])
    payment = model.checkout_payment(order)
    receipt_key = model.receipt_sk(order_id, model.CHECKOUT)
    for _ in range(_RETRIES):
        found, group = _load_group(store, tenant_id, mode, order_id)
        if payment["key"] in (group.get("payments") or {}):
            return {"status": "duplicate", "order_id": order_id}
        group = _fresh(group, found, now)
        _identity_from_order(group, order)
        _add_payment(group, payment)
        group.update(has_checkout=True, last_activity_at=now)
        group["receipted_keys"] = list(group.get("receipted_keys") or []) + [payment["key"]]
        ops = [Put(ORDERS, tenant_id, mode, order_id, order, expect=ABSENT),
               _group_put(found, group, now),
               Put(RECEIPTS, tenant_id, mode, receipt_key,
                   _receipt_item(group, model.CHECKOUT, [payment["key"]], now, links), expect=ABSENT)]
        delivery = _initial_delivery(group, receipt_key, now, deps)
        if delivery:
            ops.append(delivery)
        try:
            store.transact(ops)
        except TransactionCancelled as exc:
            if exc.reasons and exc.reasons[0] == "ConditionalCheckFailed":
                return {"status": "duplicate", "order_id": order_id}  # the order was already claimed
            if classify(exc) in (CONTENTION, TRANSIENT):
                continue
            raise
        return {"status": "recorded", "order_id": order_id,
                "delivery_sk": delivery.sk if delivery else "", "receipt_sk": receipt_key}
    raise RuntimeError(f"receipt #1 for {order_id}: gave up after {_RETRIES} conflicting writes")


# ---- §4 upsell payment attempts -----------------------------------------------------------------------------

def begin_upsell_attempt(store: ReceiptStore, *, tenant_id: str, mode: str, parent_order_id: str,
                         attempt: dict[str, Any], now: int, deps: Deps | None = None,
                         seed_checkout: Callable[[], dict[str, Any] | None] | None = None,
                         lease: int | None = None) -> str:
    """Before Stripe is called: record what is about to be charged, and take the lease. Returns the token.

    Refuses (AttemptInProgress) while an earlier attempt is unresolved, live lease or expired: an expired
    lease permits recovery, never replacement (§4a).

    `lease` overrides the one-click lease: a CHECKOUT attempt (the buyer pays on Stripe's page) is
    unresolved until its session expires, not for 90 seconds (plans/POST_PURCHASE_PAYMENT_PATHS.md §4b).
    """
    deps = deps or Deps()
    lease = int(lease or model.ATTEMPT_LEASE)
    for _ in range(_RETRIES):
        found, group = _load_group(store, tenant_id, mode, parent_order_id)
        if model.attempt_unresolved(group):
            raise AttemptInProgress(parent_order_id, group.get("attempt"))
        if found is None:
            group = _fresh(group, None, now)
            _seed_legacy_checkout(group, seed_checkout)
        token = deps.new_id()
        group["attempt"] = {**attempt, "state": "open", "claim_token": token, "started_at": now,
                            "lease_until": now + lease,
                            "next_check_at": now + lease, "recovery_checks": 0,
                            "payment_intent_id": ""}
        group["last_activity_at"] = now
        try:
            store.transact([_group_put(found, group, now)])
        except TransactionCancelled as exc:
            if classify(exc) in (CONTENTION, TRANSIENT):
                continue
            raise
        return token
    raise RuntimeError(f"upsell attempt on {parent_order_id}: gave up after {_RETRIES} conflicting writes")


def _seed_legacy_checkout(group: dict[str, Any], seed_checkout) -> None:
    """MIGRATION, remove once no funnel predates receipts (any checkout older than CHECKOUT_WAIT).

    A funnel whose checkout was recorded before this shipped has an order but no group, and its receipt
    went out the old way. Seed the group from that order and mark it receipted, so the update lists it as
    previously paid instead of waiting three days for a receipt #1 that will never be written. When the
    order is not there yet, the webhook simply has not arrived: leave the group unseeded, and receipt #1
    will join it.
    """
    if seed_checkout is None:
        return
    try:
        order = seed_checkout()
    except Exception as exc:  # noqa: BLE001 - the attempt matters more than the seed
        logger.warning("receipt group seed failed for %s: %s: %s", group.get("order_id"), type(exc).__name__, exc)
        return
    if not order:
        return
    payment = model.checkout_payment(order)
    _identity_from_order(group, order)
    _add_payment(group, payment)
    group.update(has_checkout=True, legacy_checkout_receipt=True)
    group["receipted_keys"] = list(group.get("receipted_keys") or []) + [payment["key"]]


def _mutate_attempt(store: ReceiptStore, tenant_id: str, mode: str, parent_order_id: str, token: str,
                    change: Callable[[dict[str, Any], dict[str, Any]], None], now: int) -> bool:
    """Apply `change(group, attempt)` only while `token` still owns an open attempt. Token-matched (§4a)."""
    for _ in range(_RETRIES):
        found, group = _load_group(store, tenant_id, mode, parent_order_id)
        attempt = group.get("attempt") or {}
        if not found or attempt.get("claim_token") != token or attempt.get("state") != "open":
            return False
        change(group, group["attempt"])
        try:
            store.transact([_group_put(found, group, now)])
            return True
        except TransactionCancelled as exc:
            if classify(exc) in (CONTENTION, TRANSIENT):
                continue
            raise
    return False


def note_payment_intent(store: ReceiptStore, *, tenant_id: str, mode: str, parent_order_id: str, token: str,
                        payment_intent_id: str, now: int) -> bool:
    """Persist the PaymentIntent id the moment Stripe answers, so recovery can retrieve it directly."""
    def change(group, attempt):
        attempt["payment_intent_id"] = payment_intent_id
    return _mutate_attempt(store, tenant_id, mode, parent_order_id, token, change, now)


def note_checkout_session(store: ReceiptStore, *, tenant_id: str, mode: str, parent_order_id: str, token: str,
                          session_id: str, url: str, expires_at: int, now: int) -> bool:
    """Persist the Checkout Session the buyer was sent to, so the webhook can settle it and recovery can
    retrieve it by id (strongly consistent) rather than search."""
    def change(group, attempt):
        attempt.update(checkout_session_id=session_id, checkout_url=url, checkout_expires_at=int(expires_at))
    return _mutate_attempt(store, tenant_id, mode, parent_order_id, token, change, now)


def settle_checkout_session(store: ReceiptStore, *, tenant_id: str, mode: str, parent_order_id: str,
                            session_id: str, payment_intent_id: str, now: int, deps: Deps,
                            payment_method: dict[str, Any] | None = None) -> str:
    """A post-purchase Checkout Session was PAID: record it on the ORIGINAL order (plans/POST_PURCHASE_
    PAYMENT_PATHS.md §4c). The order is the attempt's own draft -- written before the buyer left for Stripe --
    so the webhook records exactly what was offered, priced and posted, the same as the one-click path.

    "recorded" | "duplicate" | "unknown_session". Registering the payment does not depend on the attempt
    still being open (a confirmed payment is recorded whoever confirms it); resolving it does.
    """
    group = store.get(tenant_id, mode, model.group_sk(parent_order_id)) or {}
    attempt = group.get("attempt") or {}
    if attempt.get("checkout_session_id") != session_id or not attempt.get("order_draft"):
        # Paid, but no attempt we can match: never drop money silently.
        _notify(deps, tenant_id, mode, {
            "notification_id": f"receipt_checkout_{session_id}", "kind": "unconfirmed_upsell_payment",
            "severity": "critical", "title": "An additional purchase could not be matched to its order",
            "body": (f"Checkout {session_id} on order {parent_order_id} ({mode} mode) was paid but could not be "
                     "matched to the offer it was for. Check Stripe before refunding or recharging."),
            "order_id": parent_order_id, "created_at": now}, platform=True)
        return "unknown_session"
    order = {**attempt["order_draft"], "payment_intent_id": payment_intent_id, "status": "paid",
             "updated_at": now, **({"payment_method": dict(payment_method)} if payment_method else {})}
    token = str(attempt.get("claim_token") or "") if attempt.get("state") == "open" else ""
    outcome = record_upsell_payment(store, tenant_id=tenant_id, mode=mode, parent_order_id=parent_order_id,
                                    order=order, token=token, now=now)
    if outcome == "recorded" and deps.after_upsell_recorded:
        try:
            deps.after_upsell_recorded(order)
        except Exception as exc:  # noqa: BLE001 - the payment is recorded; the ledger has its own audit
            logger.error("checkout upsell %s: side effects failed: %s: %s",
                         order.get("order_id"), type(exc).__name__, exc)
    return outcome


def close_attempt(store: ReceiptStore, *, tenant_id: str, mode: str, parent_order_id: str, token: str,
                  reason: str, now: int) -> bool:
    """Stripe declined (or recovery confirmed it failed): no payment, no obligation."""
    def change(group, attempt):
        attempt.update(state="closed", closed_reason=reason, closed_at=now)
        group["last_activity_at"] = now
    return _mutate_attempt(store, tenant_id, mode, parent_order_id, token, change, now)


def record_upsell_payment(store: ReceiptStore, *, tenant_id: str, mode: str, parent_order_id: str,
                          order: dict[str, Any], token: str = "", now: int) -> str:
    """One transaction: the upsell order, the payment registered once (§5), the attempt resolved if ours.

    The same function serves the inline path and recovery. Registering the payment does not depend on
    owning the attempt -- a confirmed payment is recorded whoever confirmed it -- but resolving the attempt
    does: a late-returning original cannot clear the recovery worker's claim, or the other way round.
    """
    payment = model.upsell_payment(order)
    for _ in range(_RETRIES):
        found, group = _load_group(store, tenant_id, mode, parent_order_id)
        group = _fresh(group, found, now)
        attempt = group.get("attempt") or {}
        mine = bool(token) and attempt.get("claim_token") == token and attempt.get("state") == "open"
        duplicate = payment["key"] in (group.get("payments") or {})
        if duplicate and not mine:
            return "duplicate"
        if not duplicate:
            _identity_from_order(group, order)
            _add_payment(group, payment)
        if mine:
            group["attempt"] = {**attempt, "state": "resolved", "resolved_at": now,
                                "payment_intent_id": payment["payment_intent_id"]}
        group["last_activity_at"] = now
        ops = [_group_put(found, group, now)]
        if not duplicate:
            ops.insert(0, Put(ORDERS, tenant_id, mode, str(order["order_id"]), order))
        try:
            store.transact(ops)
        except TransactionCancelled as exc:
            if classify(exc) in (CONTENTION, TRANSIENT):
                continue
            raise
        return "duplicate" if duplicate else "recorded"
    raise RuntimeError(f"upsell payment on {parent_order_id}: gave up after {_RETRIES} conflicting writes")


def recover_attempt(store: ReceiptStore, *, tenant_id: str, mode: str, parent_order_id: str, now: int,
                    deps: Deps) -> str:
    """§4 recovery: an unresolved attempt whose lease lapsed is looked for, never presumed failed."""
    group = store.get(tenant_id, mode, model.group_sk(parent_order_id))
    attempt = (group or {}).get("attempt") or {}
    if not group or not model.attempt_unresolved(group):
        return "no_attempt"
    if int(attempt.get("lease_until") or 0) >= now or int(attempt.get("next_check_at") or 0) > now:
        return "not_due"
    # Our own token first, conditional on the image we read: two sweeps cannot both recover it.
    token = deps.new_id()
    claimed = copy.deepcopy(group)
    claimed["attempt"].update(claim_token=token, lease_until=now + model.ATTEMPT_LEASE,
                              next_check_at=now + model.ATTEMPT_LEASE)
    try:
        store.transact([_group_put(group, claimed, now)])
    except TransactionCancelled as exc:
        if classify(exc) == FAULT:
            raise
        return "contention"

    try:
        found = (deps.find_upsell_payment or (lambda *_: {"status": "error"}))(tenant_id, mode, claimed["attempt"])
    except Exception as exc:  # noqa: BLE001 - an outage is a reason to look again, never to close (§4)
        logger.warning("upsell recovery lookup failed for %s: %s: %s", parent_order_id, type(exc).__name__, exc)
        found = {"status": "error"}
    status = str((found or {}).get("status") or "error")

    if status == "succeeded":
        intent = found.get("payment_intent") or {}
        order = {**(claimed["attempt"].get("order_draft") or {}),
                 "payment_intent_id": str(intent.get("id") or claimed["attempt"].get("payment_intent_id") or ""),
                 "status": "paid", "updated_at": now, "recovered_at": now,
                 **({"payment_method": dict(found["payment_method"])} if found.get("payment_method") else {})}
        outcome = record_upsell_payment(store, tenant_id=tenant_id, mode=mode, parent_order_id=parent_order_id,
                                        order=order, token=token, now=now)
        if outcome == "recorded" and deps.after_upsell_recorded:
            try:
                deps.after_upsell_recorded(order)
            except Exception as exc:  # noqa: BLE001 - the payment is recorded; the ledger has its own audit
                logger.error("recovered upsell %s: side effects failed: %s: %s",
                             order.get("order_id"), type(exc).__name__, exc)
        return "recovered" if outcome == "recorded" else outcome
    if status == "failed":
        close_attempt(store, tenant_id=tenant_id, mode=mode, parent_order_id=parent_order_id, token=token,
                      reason="payment_failed", now=now)
        return "closed"

    # processing / not_found / error: keep it. A search miss is not proof (Stripe search is eventually
    # consistent), and an error is never a reason to close.
    started = int(claimed["attempt"].get("started_at") or 0)
    if now - started >= model.RECOVERY_WINDOW:
        def escalate(g, a):
            a.update(state="exception", exception_at=now, exception_reason=status)
        if _mutate_attempt(store, tenant_id, mode, parent_order_id, token, escalate, now):
            _notify(deps, tenant_id, mode, {
                "notification_id": f"receipt_attempt_{claimed['attempt'].get('order_id') or parent_order_id}",
                "kind": "unconfirmed_upsell_payment", "severity": "critical",
                "title": "An upsell payment could not be confirmed",
                "body": (f"An upsell on order {parent_order_id} ({mode} mode) was sent to Stripe and could not "
                         f"be confirmed for 24 hours (last result: {status}). Check Stripe for "
                         f"{claimed['attempt'].get('order_id') or 'this order'} before refunding or recharging."),
                "order_id": parent_order_id, "created_at": now})
            return "exception"
        return "contention"

    def later(g, a):
        checks = int(a.get("recovery_checks") or 0) + 1
        a.update(recovery_checks=checks, lease_until=now, next_check_at=now + model.backoff(checks),
                 last_recovery_result=status)
    _mutate_attempt(store, tenant_id, mode, parent_order_id, token, later, now)
    return "pending"


# ---- §6b updated receipts ---------------------------------------------------------------------------------

def touch_activity(store: ReceiptStore, *, tenant_id: str, mode: str, order_id: str, now: int) -> None:
    """A funnel step happened: an owed update waits for its quiet window to start again. Best-effort."""
    for _ in range(3):
        found = store.get(tenant_id, mode, model.group_sk(order_id))
        if not found:
            return
        group = copy.deepcopy(found)
        group["last_activity_at"] = now
        try:
            store.transact([_group_put(found, group, now)])
            return
        except TransactionCancelled as exc:
            if classify(exc) == FAULT:
                raise


def mark_funnel_ended(store: ReceiptStore, *, tenant_id: str, mode: str, order_id: str, now: int) -> bool:
    """The buyer reached the end of the funnel. Idempotent: a refresh or a link scanner changes nothing."""
    for _ in range(3):
        found = store.get(tenant_id, mode, model.group_sk(order_id))
        if not found:
            return False
        if found.get("funnel_ended_at"):
            return True
        group = copy.deepcopy(found)
        group["funnel_ended_at"] = now
        try:
            store.transact([_group_put(found, group, now)])
            return True
        except TransactionCancelled as exc:
            if classify(exc) == FAULT:
                raise
    return False


def finalize_receipt(store: ReceiptStore, *, tenant_id: str, mode: str, order_id: str, now: int,
                     deps: Deps | None = None) -> str:
    """Build the next `UPD<n>` receipt when one is owed and the funnel is over. One path for both callers.

    The receipt, its first delivery and the group's new state commit together or not at all; the group
    write is conditional on the image every check below was made against (§6b), so a payment, a decline or
    another finalizer landing in between cancels it.
    """
    deps = deps or Deps()
    found = store.get(tenant_id, mode, model.group_sk(order_id))
    if not found:
        return "nothing_owed"
    blocker = model.finalize_blocker(found, now)
    if blocker == "awaiting_checkout" and int(found.get("hold_until") or 0) <= now:
        held = copy.deepcopy(found)
        held["hold_until"] = now + model.AWAITING_CHECKOUT_RECHECK
        try:
            store.transact([_group_put(found, held, now)])
        except TransactionCancelled as exc:
            if classify(exc) == FAULT:
                raise
    if blocker:
        return blocker

    keys = model.owed_keys(found)
    n = int(found.get("receipt_revision") or 0) + 1
    revision = model.update_revision(n)
    receipt_key = model.receipt_sk(order_id, revision)
    group = copy.deepcopy(found)
    group["receipted_keys"] = list(group.get("receipted_keys") or []) + keys
    group["receipt_revision"] = n
    ops = [_group_put(found, group, now),
           Put(RECEIPTS, tenant_id, mode, receipt_key, _receipt_item(group, revision, keys, now), expect=ABSENT)]
    delivery = _initial_delivery(group, receipt_key, now, deps)
    if delivery:
        ops.append(delivery)
    try:
        store.transact(ops)
    except TransactionCancelled as exc:
        kind = classify(exc)
        if kind == FAULT:
            logger.error("receipt finalization FAULT for %s/%s %s: %s", tenant_id, mode, order_id, exc.reasons)
            _notify(deps, tenant_id, mode, {
                "notification_id": f"receipt_fault_{order_id}_{revision}", "kind": "receipt_fault",
                "severity": "critical", "title": "A receipt could not be written",
                "body": f"Writing receipt {revision} for order {order_id} failed: {exc.reasons}.",
                "order_id": order_id, "created_at": now}, platform=True)
            raise
        return kind
    return "finalized"


# ---- §7 delivery ------------------------------------------------------------------------------------------

def _latest_receipt(store: ReceiptStore, tenant_id: str, mode: str, order_id: str) -> dict[str, Any] | None:
    receipts = store.query_prefix(tenant_id, mode, model.receipt_prefix(order_id))

    def rank(r):
        rev = str(r.get("revision") or "")
        return int(rev[3:]) if rev.startswith("UPD") and rev[3:].isdigit() else 0
    return max(receipts, key=rank) if receipts else None


def deliver(store: ReceiptStore, *, tenant_id: str, mode: str, delivery_key: str, now: int, deps: Deps) -> str:
    """Claim one delivery, submit it, record the outcome. Claim and record are both token-owned."""
    delivery = store.get(tenant_id, mode, delivery_key)
    if not delivery:
        return "missing"
    if not model.delivery_claimable(delivery, now):
        return "not_claimable"
    receipt = store.get(tenant_id, mode, str(delivery.get("receipt_sk") or ""))
    if not receipt:
        return "missing_receipt"

    # ORDERING: the update is not submitted while receipt #1 is still on its way, unless #1 failed for good.
    checks: list[Check] = []
    if receipt.get("revision") != model.CHECKOUT:
        first_key = model.receipt_sk(str(receipt.get("order_id") or ""), model.CHECKOUT)
        for earlier in store.query_prefix(tenant_id, mode, model.delivery_prefix(first_key)):
            if model.delivery_in_flight(earlier):
                return "waiting_for_checkout_receipt"
            checks.append(Check(RECEIPTS, tenant_id, mode, earlier["SK"], expect=int(earlier.get("rev") or 0)))

    token = deps.new_id()
    rev = int(delivery.get("rev") or 0)
    claimed = model.queued({**{k: v for k, v in delivery.items() if k != "SK"}, "state": "sending",
                            "claim_token": token, "lease_until": now + model.DELIVERY_LEASE,
                            "rev": rev + 1, "updated_at": now},
                           delivery_key, now + model.DELIVERY_LEASE)
    try:
        store.transact([Put(RECEIPTS, tenant_id, mode, delivery_key, claimed, expect=rev), *checks])
    except TransactionCancelled as exc:
        if classify(exc) == FAULT:
            raise
        return "contention"

    try:
        context = (deps.email_context or (lambda *a, **k: {}))(
            tenant_id, page_id=str(receipt.get("page_id") or ""), mode=mode) or {}
        content = (deps.render or snapshot_receipt_content)(receipt, business_name=context.get("business_name", ""),
                              support_email=context.get("support_email", ""),
                              timezone_name=context.get("timezone", "") or "UTC")
        response = deps.mailer(
            to=claimed["to"], subject=content["subject"], html=content["html"], text=content["text"],
            from_name=context.get("business_name", ""), reply_to=context.get("support_email", ""),
            tenant_id=tenant_id,
            tags={"receipt": f"{receipt.get('order_id')}_{receipt.get('revision')}",
                  "delivery_attempt_id": claimed["delivery_attempt_id"], "tenant": tenant_id, "mode": mode})
    except Exception as exc:  # noqa: BLE001 - a failed send is recorded, never lost
        return _record_failure(store, tenant_id, mode, delivery_key, claimed, exc, now, deps)

    # Token-owned record: an invocation whose lease lapsed (and was re-claimed) cannot write over the new
    # holder. If SES accepted and we die before this line, the lease lapses and the sweep re-sends: a
    # duplicate is preferred over a missing receipt (§7, documented limitation).
    done = model.queued({**claimed, "state": "submitted", "ses_message_id": str((response or {}).get("MessageId") or ""),
                         "submitted_at": now, "rev": claimed["rev"] + 1, "updated_at": now, "last_error": ""},
                        delivery_key, None)
    done.pop("claim_token", None)
    try:
        store.transact([Put(RECEIPTS, tenant_id, mode, delivery_key, done, expect=claimed["rev"])])
    except TransactionCancelled as exc:
        if classify(exc) == FAULT:
            raise
        return "submitted_unrecorded"
    return "submitted"


def _record_failure(store, tenant_id, mode, delivery_key, claimed, exc, now, deps) -> str:
    attempts = int(claimed.get("attempts") or 0) + 1
    permanent = isinstance(exc, PermanentDeliveryFailure)
    exhausted = permanent or attempts >= model.MAX_DELIVERY_ATTEMPTS
    logger.warning("receipt delivery %s attempt %s failed (%s): %s: %s", claimed.get("delivery_attempt_id"),
                   attempts, "final" if exhausted else "will retry", type(exc).__name__, exc)
    after = {**claimed, "attempts": attempts, "last_error": f"{type(exc).__name__}: {exc}"[:500],
             "state": "failed" if exhausted else "pending", "rev": claimed["rev"] + 1, "updated_at": now}
    after.pop("claim_token", None)
    after = model.queued(after, delivery_key, None if exhausted else now + model.backoff(attempts))
    try:
        store.transact([Put(RECEIPTS, tenant_id, mode, delivery_key, after, expect=claimed["rev"])])
    except TransactionCancelled as cancel:
        if classify(cancel) == FAULT:
            raise
        return "contention"
    if exhausted:
        _notify(deps, tenant_id, mode, {
            "notification_id": f"receipt_undelivered_{claimed.get('delivery_attempt_id')}",
            "kind": "receipt_undelivered", "severity": "warning",
            "title": "A receipt could not be emailed",
            "body": (f"The receipt for order {claimed.get('order_id')} could not be sent to {claimed.get('to')} "
                     f"({after['last_error']}). Open the order to resend it, or to send it to a corrected address."),
            "order_id": claimed.get("order_id"), "created_at": now})
        return "failed"
    return "retry"


def resend_receipt(store: ReceiptStore, *, tenant_id: str, mode: str, order_id: str, now: int,
                   to: str = "", deps: Deps | None = None) -> str:
    """A merchant resend, or a corrected address: a NEW delivery attempt of the SAME snapshot (§7).

    Returns the new delivery's key. The receipt is never rebuilt.
    """
    deps = deps or Deps()
    receipt = _latest_receipt(store, tenant_id, mode, order_id)
    if not receipt:
        raise ReceiptNotFound(order_id)
    receipt_key = receipt["SK"]
    original = str(((receipt.get("snapshot") or {}).get("customer") or {}).get("email") or "").strip()
    to = str(to or "").strip() or original
    if not to:
        raise ReceiptNotFound(f"{order_id}: no address to send to")
    reason = "resend" if to.lower() == original.lower() else "corrected_address"
    for _ in range(_RETRIES):
        existing = store.query_prefix(tenant_id, mode, model.delivery_prefix(receipt_key))
        n = max([int(d.get("n") or 0) for d in existing] + [0]) + 1
        item = model.new_delivery(tenant_id=tenant_id, mode=mode, order_id=order_id, receipt_key=receipt_key,
                                  n=n, to=to, reason=reason, delivery_attempt_id=f"dlv_{deps.new_id()}", now=now)
        try:
            store.transact([Put(RECEIPTS, tenant_id, mode, model.delivery_sk(receipt_key, n), item, expect=ABSENT)])
            return model.delivery_sk(receipt_key, n)
        except TransactionCancelled as exc:
            if classify(exc) == FAULT:
                raise
    raise RuntimeError(f"resend for {order_id}: gave up after {_RETRIES} conflicting writes")


def receipt_history(store: ReceiptStore, *, tenant_id: str, mode: str, order_id: str) -> list[dict[str, Any]]:
    """What the merchant sees on an order: each receipt and every delivery attempt of it."""
    out = []
    for receipt in store.query_prefix(tenant_id, mode, model.receipt_prefix(order_id)):
        deliveries = store.query_prefix(tenant_id, mode, model.delivery_prefix(receipt["SK"]))
        out.append({"revision": receipt.get("revision"), "created_at": receipt.get("created_at"),
                    "total": ((receipt.get("snapshot") or {}).get("totals") or {}).get("total"),
                    "deliveries": [{k: d.get(k) for k in ("n", "to", "reason", "state", "attempts",
                                                          "submitted_at", "last_error", "created_at")}
                                   for d in sorted(deliveries, key=lambda d: int(d.get("n") or 0))]})
    return out


# ---- the sweep --------------------------------------------------------------------------------------------

def sweep(store: ReceiptStore, *, now: int, deps: Deps, limit: int = 200) -> dict[str, int]:
    """Everything due on the queue: recover attempts, finalize owed updates, submit deliveries.

    One item's failure is that item's: it stays queued and is counted, and the pass moves on.
    """
    tally: dict[str, int] = {}

    def count(key: str) -> None:
        tally[key] = tally.get(key, 0) + 1

    for tenant_id, mode, sk in store.due(now, limit):
        try:
            if sk.startswith("GROUP#"):
                order_id = sk[len("GROUP#"):]
                group = store.get(tenant_id, mode, sk)
                if group and model.attempt_unresolved(group):
                    count(f"attempt_{recover_attempt(store, tenant_id=tenant_id, mode=mode, parent_order_id=order_id, now=now, deps=deps)}")
                count(f"group_{finalize_receipt(store, tenant_id=tenant_id, mode=mode, order_id=order_id, now=now, deps=deps)}")
            elif sk.startswith("DELIVERY#"):
                count(f"delivery_{deliver(store, tenant_id=tenant_id, mode=mode, delivery_key=sk, now=now, deps=deps)}")
        except Exception as exc:  # noqa: BLE001 - per item
            count("failed")
            logger.error("receipt sweep item %s/%s %s failed: %s: %s", tenant_id, mode, sk, type(exc).__name__, exc)
    return tally


def _notify(deps: Deps, tenant_id: str, mode: str, record: dict[str, Any], *, platform: bool = False) -> None:
    if not deps.notify:
        return
    try:
        deps.notify(tenant_id, mode, {**record, "platform": platform})
    except Exception as exc:  # noqa: BLE001 - the log line is the durable record
        logger.error("receipt notification %s failed: %s: %s", record.get("notification_id"), type(exc).__name__, exc)

