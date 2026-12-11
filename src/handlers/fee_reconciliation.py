"""Scheduled sweep: replace estimated Stripe fees with what Stripe actually took.

plans/FEE_RECONCILIATION.md Phase 1. The authoritative reconciliation pass, and the one that needs no
Stripe configuration: it reads orders that marked themselves an estimate, asks Stripe for the charge's
balance transaction, and corrects the order AND its ledger entry together.

**Why a sweep and not a webhook.** An upsell is a PaymentIntent we create ourselves, so nothing fires
afterwards to correct it, and the balance transaction is not attached yet when the handler asks -- proven
rather than assumed: `stripe returned []` on the create expansion and again on an immediate retry, on a
real funnel. A `charge.updated` subscription would narrow the window and is Phase 2, but the sweep stays
underneath it as the safety net, because an event that never arrives leaves no trace and a sweep that
finds nothing costs one scan.

**Every failure is per-order.** One tenant's revoked key, one unsettled charge, one Stripe outage must
not stop the pass: the next one picks up whatever this one left, because `fees_source` still says
`estimate` and the order is still inside the retry window.
"""
import logging
import os
import time

from stripe_link.domain.fee_reconciliation import (_whole, charge_reference, drift, due, fees_of,
                                                   platform_fee_discrepancy_line, settled)
from stripe_link.domain.ledger import sale_entry_from_order
from stripe_link.domain.orphan_charges import charge_window, orphans, summarize
from stripe_link.silo import current_silo
from stripe_link.kms_secrets import KmsSecretCipher
from stripe_link.repositories.documents import (ledger_repository, notifications_repository,
                                                orders_repository, platform_config_repository,
                                                shipments_repository, stripe_keys_repository)
from stripe_link.stripe_platform_secrets import checkout_credentials

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

MODES = ("test", "live")


def handler(event, context, *, orders_repo=None, ledger_repo=None, stripe_repo=None,
            secret_cipher=None, fetch_fees=None, true_up=None, now_fn=None, modes=MODES,
            shipments_repo=None, notifications_repo=None, list_charges=None, this_silo=None,
            config_repo=None):
    """Reconcile both Stripe modes. Returns a per-mode tally, which is also what the logs carry."""
    from handlers.stripe_webhook import fetch_actual_fees, true_up_fees

    fetch_fees = fetch_fees or fetch_actual_fees
    true_up = true_up or true_up_fees
    secret_cipher = secret_cipher or KmsSecretCipher()
    now = int((now_fn or time.time)())
    stripe_repo = stripe_repo or (stripe_keys_repository() if os.environ.get("STRIPE_KEYS_TABLE") else None)

    tally = {}
    for mode in modes:
        orders_for_mode = orders_repo or orders_repository(mode=mode)
        # RESOLVED ONCE per mode, because the orphan/audit pass below needs the same one. It used to be
        # built inline in the call above, which is why adding a second reader of the ledger would
        # otherwise have constructed a second repository for the same table.
        ledger_for_mode = ledger_repo or (ledger_repository(mode=mode)
                                          if os.environ.get("LEDGER_TABLE") else None)
        tally[mode] = _reconcile_mode(
            mode, now,
            orders_repo=orders_for_mode,
            ledger_repo=ledger_for_mode,
            stripe_repo=stripe_repo, secret_cipher=secret_cipher,
            fetch_fees=fetch_fees, true_up=true_up)
        # A SECOND PASS OVER THE SAME SCAN. Reading the orders table is the expensive half and it is
        # already happening; asking "and is this one overdue to ship?" costs nothing on top. The two
        # decisions stay in separate functions -- and separate modules -- so sharing a walk does not make
        # them one concern (plans/THANK_YOU_PAGE.md P4).
        tally[mode]["overdue_notified"] = _notify_overdue(
            mode, now, orders_repo=orders_for_mode, shipments_repo=shipments_repo,
            notifications_repo=notifications_repo)
        # A FOURTH PASS over the same scan, and the one the tracking feed was built for
        # (plans/DELIVERY_TRACKING.md). The pass above asks "should this have shipped by now?"; this one
        # asks "did it ARRIVE by the date the tenant promised?" -- a question that was unanswerable until
        # `tracking_status` had a writer, and which this deliberately only asks of parcels we can see.
        tally[mode]["guarantees_due"] = _notify_guarantees_due(
            mode, now, orders_repo=orders_for_mode, shipments_repo=shipments_repo,
            notifications_repo=notifications_repo, config_repo=config_repo)
        # A THIRD PASS, and the only one that reads the other direction. The two above walk our orders
        # and ask Stripe about them, so neither can ever find a sale we never recorded -- which is
        # exactly what happened twice on 2026-10-07, and was caught by the operator reading the Stripe
        # dashboard by eye a day later. This asks Stripe what it charged and reports what we do not hold.
        tally[mode]["orphan_charges"] = _report_orphan_charges(
            mode, now, orders_repo=orders_for_mode, stripe_repo=stripe_repo,
            secret_cipher=secret_cipher, list_charges=list_charges,
            notifications_repo=notifications_repo, this_silo=this_silo,
            ledger_repo=ledger_for_mode, drift=tally[mode].setdefault("ledger_drift", {}))
    logger.info("order sweep: %s", tally)
    return tally


def _report_orphan_charges(mode, now, *, orders_repo, stripe_repo, secret_cipher, list_charges=None,
                           notifications_repo=None, this_silo=None, ledger_repo=None, drift=None):
    """Ask Stripe what it charged, and report anything THIS SILO should hold an order for and does not.

    Per TENANT, because charges live on the connected account and the credentials are per tenant. The
    tenants are taken from the Stripe-keys table, which is the only place that knows who is connected --
    an orders scan cannot enumerate them, and a tenant whose every sale went missing would be invisible
    to one.

    **"Should hold" is not "does not hold", and conflating them made this pass cry wolf every five
    minutes in both silos** (plans/MONEY_ACROSS_SILOS.md Part 4). Both deployments hold credentials for
    the same connected account, so each lists the other's charges; the stamp decides whose a charge is,
    by the same rule the webhook used to decide where to write it.

    Never raises. This is a reporting pass bolted onto a sweep that has real work to do; a Stripe outage
    must not stop fees being reconciled.
    """
    from stripe_link.stripe_client import stripe_request

    silo = this_silo if this_silo is not None else current_silo()
    out = {"tenants": 0, "charges": 0, "orphans": 0, "amount": 0, "failed": 0, "silo": silo, "notified": 0}
    # BUILD THE NOTIFICATIONS REPOSITORY, which this pass never did. `handler` has it defaulting to None
    # for injection, `_notify_overdue` resolves it lazily, and this pass did not -- so `_notify_orphans`
    # took the `is None` early return on every scheduled run and the alarm existed only as an ERROR log
    # nobody was watching. The detection built to end the silence was itself silent (found 2026-10-10).
    notifications_repo = notifications_repo or (notifications_repository(mode=mode)
                                                if os.environ.get("NOTIFICATIONS_TABLE") else None)
    if stripe_repo is None:
        return out
    lister = list_charges or (lambda **kwargs: stripe_request("GET", "/charges", **kwargs))
    created_gte, created_lte = charge_window(now)
    try:
        connected = stripe_repo.connected(mode) or []
    except Exception as exc:  # noqa: BLE001
        logger.warning("orphan sweep could not list %s tenants: %s: %s", mode, type(exc).__name__, exc)
        return dict(out, failed=1)

    for row in connected:
        tenant_id = str(row.get("tenant_id") or "")
        if not tenant_id:
            continue
        out["tenants"] += 1
        try:
            api_key, account = checkout_credentials(tenant_id, mode, row, secret_cipher)
            if not api_key:
                out["failed"] += 1
                continue
            # `expand[]=data.invoice` costs nothing -- same one call -- and is the only way to reach a
            # subscription charge's silo stamp, which lives on the invoice because `payment_intent_data`
            # is payment-mode only and never reaches a renewal's charge.
            # `data.balance_transaction` is the SECOND expand, added for the ledger audit. Without it
            # `charge.balance_transaction` arrives as a bare id, `fees_from_balance_transaction` reads it
            # as unsettled, and the fee half of the audit would silently never run -- present in the code
            # and absent in effect, which is the shape of the three defects P4 fixed. Stripe permits four
            # expands and this call now uses two, at no extra round trip.
            listed = lister(api_key=api_key, stripe_account=account,
                            params=[("created[gte]", created_gte), ("created[lte]", created_lte),
                                    ("limit", 100), ("expand[]", "data.invoice"),
                                    ("expand[]", "data.balance_transaction")])
            charges = list((listed or {}).get("data") or [])
            out["charges"] += len(charges)
            # A SECOND QUESTION ABOUT THE SAME LISTING. Asking Stripe for a tenant's charges is the
            # expensive half and it is already done; "and do the ones we hold agree with the ledger?" is
            # free on top (plans/MONEY_ACROSS_SILOS.md P4). Separate function, separate module, as with
            # the overdue pass that shares the orders scan -- sharing a walk does not make two decisions
            # one concern.
            _audit_ledger(tenant_id, charges, mode=mode, silo=silo,
                          ledger_repo=ledger_repo, into=drift)
            found = orphans(charges,
                            order_for_payment_intent=orders_repo.find_by_payment_intent,
                            order_for_id=lambda order_id, _t=tenant_id: orders_repo.get(_t, order_id),
                            # The same repo the audit pass beside this one already reads, for the same
                            # tenant: a tenant-raised invoice records its money as a LEDGER entry and
                            # never as an order, so without this every paid invoice reads as missing.
                            ledger_entry_for_id=(
                                (lambda entry_id, _t=tenant_id: ledger_repo.get(_t, entry_id))
                                if ledger_repo is not None else None),
                            this_silo=silo, mode=mode)
            if not found:
                continue
            out["orphans"] += len(found)
            out["amount"] += sum(int(f.get("amount") or 0) for f in found)
            # LOUD, because the whole point is that the previous two went unnoticed for a day. The
            # summary carries the charge ids so the operator can open them directly rather than hunting.
            logger.error("UNRECORDED STRIPE MONEY tenant=%s mode=%s silo=%s %s",
                         tenant_id, mode, silo, summarize(found))
            out["notified"] += _notify_orphans(notifications_repo, tenant_id, mode, found, now, silo)
        except Exception as exc:  # noqa: BLE001 - one tenant's failure is not another's
            out["failed"] += 1
            logger.warning("orphan sweep failed for %s (%s): %s: %s",
                           tenant_id, mode, type(exc).__name__, exc)
    return out


def _audit_ledger(tenant_id, charges, *, mode, silo, ledger_repo, into):
    """Does our ledger hold the same money Stripe does, for the charges we DO hold?

    The complement of the orphan pass. That one asks "is there money here with no order?" and catches a
    sale that never landed; this asks "and are the ones that landed right?" and catches a wrong amount, a
    fee that never settled, and a write keyed to the wrong place. One missing sale is reported by exactly
    one of them, because `audit` deliberately does not report an unmatched charge.

    **Reports, never corrects.** Both times this went wrong the cause was a missing event and a mis-keyed
    write; neither is fixed by adjusting a total until it matches, and a self-correcting ledger would
    have hidden both.

    Never raises, and accumulates into the caller's tally so a silent pass is visible as zeros rather
    than as an absent key.
    """
    if ledger_repo is None or into is None:
        return
    from stripe_link.domain.reconciliation import audit, describe

    try:
        result = audit(charges, mode=mode, this_silo=silo,
                       entry_for_id=lambda entry_id: ledger_repo.get(tenant_id, entry_id))
    except Exception as exc:  # noqa: BLE001 - a reporting pass must not stop fees being reconciled
        into["failed"] = int(into.get("failed") or 0) + 1
        logger.warning("ledger audit failed for %s (%s): %s: %s",
                       tenant_id, mode, type(exc).__name__, exc)
        return
    for key in ("examined", "matched", "unmatched", "failed", "fee_checked"):
        into[key] = int(into.get(key) or 0) + int(result.get(key) or 0)
    if result.get("findings"):
        into["disagreeing"] = int(into.get("disagreeing") or 0) + len(result["findings"])
        into["worst_cents"] = max(int(into.get("worst_cents") or 0), int(result.get("worst_cents") or 0))
        # LOUD, like the orphan alarm beside it, and for the same reason: the previous two money bugs
        # were both found by a human reading the Stripe dashboard by eye, a day late.
        logger.error("LEDGER DISAGREES WITH STRIPE tenant=%s mode=%s silo=%s %s",
                     tenant_id, mode, silo, describe(result))


def _notify_orphans(notifications_repo, tenant_id, mode, found, now, silo="") -> int:
    """One notification per CHARGE, keyed by its id so a repeating sweep does not repeat the alarm.

    Returns how many were written, so "the sweep found money and told nobody" is visible in the tally
    rather than inferable from its absence.
    """
    if notifications_repo is None:
        return 0
    sent = 0
    for fact in found:
        charge_id = str(fact.get("charge_id") or "")
        if not charge_id:
            continue
        try:
            notifications_repo.put({
                "tenant_id": tenant_id,
                "notification_id": f"orphan_charge_{charge_id}",
                "document_type": "notification",
                "kind": "unrecorded_charge",
                "severity": "critical",
                "title": "A payment was taken that we have no order for",
                "body": (f"Stripe charged {fact.get('amount')} {str(fact.get('currency') or '').upper()} "
                         f"({charge_id}) in {mode} mode and this account holds no order for it."),
                "stripe_mode": mode,
                "charge_id": charge_id,
                # What the sweep DECIDED, so a wrong alarm can be argued with rather than just believed.
                "silo": silo or fact.get("silo") or "",
                "orphan_reason": fact.get("reason") or "",
                "invoice_id": fact.get("invoice_id") or "",
                "payment_intent_id": fact.get("payment_intent_id"),
                "amount": fact.get("amount"),
                "created_at": now,
            })
            sent += 1
        except Exception as exc:  # noqa: BLE001 - the log line above is the durable record
            logger.warning("could not notify orphan %s: %s: %s", charge_id, type(exc).__name__, exc)
    return sent


def _reconcile_mode(mode, now, *, orders_repo, ledger_repo, stripe_repo, secret_cipher, fetch_fees, true_up):
    out = {"examined": 0, "corrected": 0, "unsettled": 0, "failed": 0, "drift_cents": 0}
    # SETTLE AGES, so the 180s gate can one day be argued from production rather than from two test-mode
    # charges. Read the caveat on `_settle_evidence` before trusting these: the sweep cannot observe a
    # charge settling EARLIER than the gate that let it look.
    ages: list[int] = []
    try:
        orders = orders_repo.scan_type()
    except Exception as exc:  # noqa: BLE001 - one mode's table problem is not the other's
        logger.warning("fee reconciliation could not scan %s orders: %s: %s", mode, type(exc).__name__, exc)
        return dict(out, failed=1)

    # Credentials are per TENANT, and resolving them costs a Secrets Manager read and a KMS decrypt. A
    # sweep touching twenty of one tenant's orders must pay for that once.
    creds: dict[str, tuple[str, str]] = {}
    for order in orders:
        if not due(order, now):
            continue
        out["examined"] += 1
        tenant_id = str(order.get("tenant_id") or "")
        try:
            if tenant_id not in creds:
                keys = (stripe_repo.get(tenant_id) if stripe_repo else None) or {}
                creds[tenant_id] = checkout_credentials(tenant_id, mode, keys, secret_cipher)
            api_key, account = creds[tenant_id]
            if not api_key:
                out["failed"] += 1
                continue
            age = now - _whole(order.get("created_at"))
            moved = reconcile_order(order, api_key=api_key, stripe_account=account, now=now,
                                    orders_repo=orders_repo, ledger_repo=ledger_repo,
                                    fetch_fees=fetch_fees, true_up=true_up)
            if moved is None:
                # Still not attached. Not a failure -- `fees_source` still says `estimate`, so the next
                # pass will ask again until the order ages out of the window.
                #
                # Logged with its age because this is the ONLY direct evidence the sweep produces about
                # how long settlement really takes: a charge that was still unsettled at N seconds puts a
                # hard floor under the delay. A success only puts a ceiling on it.
                out["unsettled"] += 1
                logger.info("fee settle: order=%s age=%ds NOT YET readable",
                            order.get("order_id"), age)
                continue
            out["corrected"] += 1
            out["drift_cents"] += moved
            ages.append(age)
            logger.info("fee settle: order=%s age=%ds readable drift=%+dc",
                        order.get("order_id"), age, moved)
        except Exception as exc:  # noqa: BLE001 - one bad order never stops the pass
            out["failed"] += 1
            logger.warning("fee reconciliation failed for %s: %s: %s",
                           order.get("order_id"), type(exc).__name__, exc)
    if ages:
        out["settled_age_min"] = min(ages)
        out["settled_age_max"] = max(ages)
    return out


def reconcile_order(order, *, api_key, stripe_account, now, orders_repo, ledger_repo,
                    fetch_fees=None, true_up=None, fetch_invoice_fees=None):
    """Replace ONE order's estimated Stripe fee with the real one. Returns the drift in cents, or None
    when the balance transaction still is not there.

    The single-order primitive, so the 15-minute sweep and the `payment_intent.succeeded` webhook do the
    same thing rather than two things that drift apart -- the rule this codebase keeps relearning, most
    recently when an upsell grew a second shipping-pricing path.

    The caller decides WHICH orders to offer: the sweep by age, the webhook because Stripe just said this
    charge succeeded. Neither decides what correcting means.
    """
    from handlers.stripe_webhook import (fetch_actual_fees, fetch_actual_fees_for_invoice,
                                         true_up_fees)

    fetch_fees = fetch_fees or fetch_actual_fees
    fetch_invoice_fees = fetch_invoice_fees or fetch_actual_fees_for_invoice
    true_up = true_up or true_up_fees
    before = fees_of(order)
    # The order says HOW it can be reached. A checkout order names its PaymentIntent; a subscription
    # renewal whose invoice carried none names only the invoice, and asking Stripe for "" found nothing
    # forever.
    reference = charge_reference(order)
    if reference is None:
        return None
    kind, value = reference
    ask = fetch_fees if kind == "payment_intent" else fetch_invoice_fees
    after = true_up(before, ask(value, api_key=api_key, stripe_account=stripe_account))
    if not settled(after):
        return None
    moved = drift(before, after)
    order["fees"] = after
    order["updated_at"] = now
    orders_repo.put(order)
    _restate_ledger(ledger_repo, order, now)
    if moved:
        logger.info("fee reconciliation corrected %s by %+d cents (%s -> %s)",
                    order.get("order_id"), moved, before.get("stripe_fee"), after.get("stripe_fee"))
    # Not an error in the order (it now records what Stripe collected) but a fee the platform's pricing
    # expected and did not get -- or, by a rounded cent, got more of -- which is the platform's to act on
    # (plans/ORDER_BUMP_PLATFORM_FEE.md).
    line = platform_fee_discrepancy_line(order.get("order_id"), after)
    if line:
        logger.warning(line)
    return moved


def _settle_evidence() -> str:
    """What the `fee settle:` log lines can and cannot tell you. Documentation, deliberately a function so
    it sits in the module a reader lands in rather than in a plan nobody opens.

    They record, per correction, how old the order was when its balance transaction proved readable. Over
    weeks that is a real production distribution, which is what the author asked for before tightening the
    180s gate to 120 (2026-10-04).

    **But it is censored data, and the censoring is ours.** The sweep only looks at orders older than
    `MIN_AGE_SECONDS`, so a charge that settled at 95s is first observed at 180s and recorded as 180.
    These lines can therefore prove "settled by N" and never "settled at N" -- they can justify LOOSENING
    the gate and can never, on their own, justify tightening it.

    To tighten it honestly, lower the gate below the suspected delay for a while and read the
    `NOT YET readable` lines instead: an order unsettled at 90s is direct evidence of a floor, and each
    one costs a single Stripe call. That is the experiment, and it is the opposite of the instinct to
    only log successes.
    """
    return __doc__ or ""


def _notify_overdue(mode, now, *, orders_repo, shipments_repo=None, notifications_repo=None) -> int:
    """Put a bell notice on every paid order that should have shipped by now. Returns how many.

    The notice earns its place by `feedback_notices_only_when_actionable`: "you have orders" is not a
    notice, because the tenant knows. "This order should have shipped by now" is — we stored the date we
    promised the buyer on their behalf, so we can name which promise is at risk and what to do about it.

    Idempotent by PRIMARY KEY, not by query: the notification id is derived from the order id, so a sweep
    running every five minutes rewrites one row instead of filling the bell with copies of itself.
    """
    from stripe_link.domain.fulfilment_overdue import is_overdue, overdue_notification

    sent = 0
    try:
        from datetime import datetime, timezone as _tz

        today = datetime.fromtimestamp(now, _tz.utc).date()
        notifications = notifications_repo or (notifications_repository(mode=mode)
                                               if os.environ.get("NOTIFICATIONS_TABLE") else None)
        shipments = _ShipmentsByOrder(shipments_repo or (shipments_repository(mode=mode)
                                      if os.environ.get("SHIPMENTS_TABLE") else None))
        if notifications is None:
            return 0
        expected: dict[str, set[str]] = {}
        for order in orders_repo.scan_type():
            try:
                tenant_id = str(order.get("tenant_id") or "")
                expected.setdefault(tenant_id, set())
                if not is_overdue(order, _shipment_for(shipments, order), today):
                    continue
                notice = overdue_notification(order, today)
                notifications.put(notice)
                # WHAT SHOULD STILL BE THERE. The notice mirrors `is_overdue`, so anything under this
                # prefix that this pass did not just write is a notice whose cause has gone.
                expected[tenant_id].add(notice["notification_id"])
                sent += 1
            except Exception as exc:  # noqa: BLE001 - one bad order never stops the pass
                logger.warning("overdue notice failed for %s: %s: %s",
                               order.get("order_id"), type(exc).__name__, exc)
        # Only where the shipments table ANSWERED. With no table at all `_shipment_for` returns the
        # "assume shipped" sentinel, so nothing is overdue and an unguarded clear would empty every bell.
        if shipments.readable:
            _clear_stale_notices(expected, "notif_overdue_", notifications, skip=shipments.failed)
    except Exception as exc:  # noqa: BLE001 - and a broken pass never stops the fee reconciliation
        logger.warning("overdue sweep could not run for %s: %s: %s", mode, type(exc).__name__, exc)
    return sent


def _notify_guarantees_due(mode, now, *, orders_repo, shipments_repo=None, notifications_repo=None,
                           config_repo=None) -> int:
    """Put a bell notice on every order that has outrun a delivery guarantee its tenant enabled.

    NOTIFIES, NEVER REFUNDS. The published sentence says "we refund it or send it again -- your choice",
    so a sweep that moved money would deny the buyer the choice the page promised them; and nobody has
    asked them anything yet. What has come due is a conversation.

    Reports only on promises the TENANT made: `buyer_guarantees.resolve` returns the ones they enabled
    with the day counts they set, and a tenant who enabled none is never asked about again. The config is
    read once per tenant rather than once per order -- the scan walks a tenant's orders together.

    Never raises, on either scale. One bad order does not stop the tenant; one bad tenant does not stop
    the pass; and a broken pass does not stop the fee reconciliation it is riding on.
    """
    from stripe_link.domain.buyer_guarantees import resolve as resolve_guarantees
    from stripe_link.domain.guarantee_due import due_guarantees, guarantee_notification

    sent = 0
    try:
        notifications = notifications_repo or (notifications_repository(mode=mode)
                                               if os.environ.get("NOTIFICATIONS_TABLE") else None)
        if notifications is None:
            return 0
        shipments_source = shipments_repo or (shipments_repository(mode=mode)
                                              if os.environ.get("SHIPMENTS_TABLE") else None)
        if shipments_source is None:
            # NO SHIPMENTS TABLE MEANS NO NOTICES, which is the opposite of the overdue pass's answer and
            # right for the opposite reason. There, unknowable has to read as "shipped" or it cries wolf
            # about every order; here, unknowable means we cannot see a delivery -- and announcing a
            # broken promise from an absence is exactly the fault this sweep is gated to avoid.
            return 0
        shipments = _ShipmentsByOrder(shipments_source)
        configs = config_repo or (platform_config_repository()
                                  if os.environ.get("PLATFORM_CONFIG_TABLE") else None)
        if configs is None:
            # The promises live on TenantConfig. Without it we do not know what anyone promised, and a
            # guarantee nobody enabled must never produce a notice.
            return 0

        promises: dict[str, list] = {}
        expected: dict[str, set[str]] = {}
        for order in orders_repo.scan_type():
            try:
                tenant_id = str(order.get("tenant_id") or "")
                expected.setdefault(tenant_id, set())
                if tenant_id not in promises:
                    promises[tenant_id] = resolve_guarantees(configs.get(tenant_id) or {})
                if not promises[tenant_id]:
                    continue
                for overdue in due_guarantees(order, shipments.for_order(order),
                                              promises[tenant_id], now=now):
                    notice = guarantee_notification(order, overdue, now=now)
                    notifications.put(notice)
                    expected[tenant_id].add(notice["notification_id"])
                    sent += 1
            except Exception as exc:  # noqa: BLE001 - one bad order never stops the pass
                logger.warning("guarantee notice failed for %s: %s: %s",
                               order.get("order_id"), type(exc).__name__, exc)
        # A parcel that arrives LATE settles the promise, and the notice has to go with it. Without this
        # a guarantee that came due on Tuesday and was delivered on Wednesday would sit in the bell for
        # ever, telling the tenant to settle something already settled.
        _clear_stale_notices(expected, "notif_guarantee_", notifications, skip=shipments.failed)
    except Exception as exc:  # noqa: BLE001 - and a broken pass never stops the fee reconciliation
        logger.warning("guarantee sweep could not run for %s: %s: %s", mode, type(exc).__name__, exc)
    return sent


def _clear_stale_notices(expected, prefix, notifications, *, skip=()) -> int:
    """Delete every notice under `prefix` whose condition no longer holds. Returns how many.

    **A notice must exist exactly while the thing it reports is true**, and nothing in this codebase ever
    took the second half of that seriously: every emitter writes, none withdraws. So a notice outlived its
    cause and sat `unread` in the bell for ever -- a tenant who shipped the parcel still had "Order waiting
    to ship" telling them to.

    That was survivable while the notices were right. It stopped being survivable when `_shipment_for`
    asked DynamoDB for a key that could not exist, so the overdue pass fired on orders that HAD shipped:
    fixing the lookup stops new false notices and leaves every one already written sitting there. This
    clears them, and the sweep runs every five minutes -- so the backlog drains itself rather than needing
    a migration nobody would run twice.

    ONE LIST PER TENANT, and deletes only where something actually changed. The alternative -- a point
    delete per non-overdue order, idempotent and tempting -- is a write per order per sweep for ever, which
    is real money for a table that is almost always already correct.

    `expected` is `{tenant_id: {notification_id, ...}}` built by the pass that owns the prefix, so a tenant
    absent from it has no notices of this kind to keep and all of theirs go.

    **`skip` IS LOAD-BEARING: A FAILED READ MUST NOT BECOME A DELETE.** Every predicate here depends on
    the shipments table, and when that table will not answer nothing looks overdue -- so an empty
    `expected` would mean "withdraw every notice this tenant has" on the strength of an outage. Withdrawing
    a true notice is worse than keeping a stale one: the tenant stops being told about a parcel that really
    is late. So a tenant whose shipments could not be listed is left exactly as they were.
    """
    cleared = 0
    skip = set(skip or ())
    for tenant_id, keep in expected.items():
        if tenant_id in skip:
            continue
        try:
            for notice in notifications.list_for_tenant(tenant_id) or []:
                notice_id = str(notice.get("notification_id") or "")
                if notice_id.startswith(prefix) and notice_id not in keep:
                    notifications.delete(tenant_id, notice_id)
                    cleared += 1
        except Exception as exc:  # noqa: BLE001 - one tenant's bell never stops the others
            logger.warning("stale notice sweep failed for %s: %s: %s",
                           tenant_id, type(exc).__name__, exc)
    return cleared


class _ShipmentsByOrder:
    """This pass's shipment lookup, BY ORDER, built once per tenant.

    **It used to be `repo.get(tenant_id, order_id)`, and that key can never exist.** A shipment is stored
    under its own id -- `shp_<order_id>_outbound_1` from `shipment_id_for` -- so the lookup asked DynamoDB
    for `SHIPMENT#<mode>#order_1` and got None every time. `has_shipped(None)` is False, so the overdue
    notice fired on every paid order carrying a promised ship date INCLUDING the ones already posted. The
    unit test passed throughout because its fake repository was keyed by order id, which is the shape the
    bug assumed rather than the shape the table has.

    So the index is built the way `fulfilment.fulfilment_context` builds it -- list the tenant's shipments
    and key them by `order_id`, newest wins, because a re-shipped order has more than one and the latest
    is the true state. Cached per tenant: the orders scan is cross-tenant and walks each tenant's orders
    together, so this is one list call per tenant rather than one per order.
    """

    def __init__(self, repo):
        self._repo = repo
        self._cache: dict[str, dict] = {}
        # Tenants whose listing FAILED, kept apart from tenants who simply have no shipments. A caller
        # withdrawing notices has to know the difference: an empty index because the tenant ships nothing
        # is an answer, and an empty index because the table would not answer is not.
        self.failed: set[str] = set()

    @property
    def readable(self) -> bool:
        return self._repo is not None

    def for_order(self, order):
        """The shipment, `None` when the tenant has none for it, or the unknowable sentinel."""
        if self._repo is None:
            # Unknowable: assume shipped rather than cry wolf about every order the tenant has.
            return {"status": "shipped"}
        tenant_id = str(order.get("tenant_id") or "")
        if tenant_id not in self._cache:
            self._cache[tenant_id] = self._build(tenant_id)
        return self._cache[tenant_id].get(str(order.get("order_id") or ""))

    def _build(self, tenant_id):
        index: dict[str, dict] = {}
        try:
            rows = self._repo.list_for_tenant(tenant_id) or []
        except Exception as exc:  # noqa: BLE001 - an unreadable tenant is skipped, never guessed at
            logger.warning("shipment index unreadable for %s: %s: %s",
                           tenant_id, type(exc).__name__, exc)
            self.failed.add(tenant_id)
            return index
        # EVERY shipment of an order, then the one that answers for it. "Newest wins" was right while an
        # order had one shipment that mattered; now rates are held on a `draft` row and an order can ship
        # in two parts, so the newest row can be a quote, or the part the promise was never about
        # (plans/SHIPPING_MANAGEMENT.md §5.3, §5.4).
        from stripe_link.domain.fulfilment_overdue import promise_keeper

        grouped: dict[str, list] = {}
        for shipment in rows:
            order_id = str(shipment.get("order_id") or "")
            if order_id:
                grouped.setdefault(order_id, []).append(shipment)
        for order_id, shipments in grouped.items():
            keeper = promise_keeper(shipments)
            if keeper is not None:
                index[order_id] = keeper
        return index


def _shipment_for(shipments, order):
    """Kept as the name both passes call. `shipments` is a `_ShipmentsByOrder`."""
    try:
        return shipments.for_order(order)
    except Exception:  # noqa: BLE001
        return {"status": "shipped"}


def _restate_ledger(ledger_repo, order, now):
    """Rewrite the order's ledger entry around the corrected fee.

    The entry id is deterministic (`le_sale_<pi>`), so appending the rebuilt row overwrites the same one
    rather than double-counting the sale -- the same property the webhook relies on to be replay-safe.

    **The original `source` is preserved**, read back off the stored row. Rebuilding would otherwise
    default it to `webhook`, which is the one thing an upsell is not, and would undo the provenance fix
    that made these rows legible in the first place.
    """
    if ledger_repo is None:
        return
    tenant_id = str(order.get("tenant_id") or "")
    entry_id = f"le_sale_{str(order.get('payment_intent_id') or order.get('order_id') or '')}"
    existing = ledger_repo.get(tenant_id, entry_id) or {}
    entry = sale_entry_from_order(order, now_epoch=now,
                                  source=str(existing.get("source") or "webhook"))
    if not entry:
        return
    # Keep the row's own history: when it first happened is not when we corrected it.
    if existing.get("occurred_at") is not None:
        entry["occurred_at"] = int(existing["occurred_at"])
    if existing.get("created_at") is not None:
        entry["created_at"] = int(existing["created_at"])
    ledger_repo.append(entry)
