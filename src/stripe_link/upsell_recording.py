"""What recording an upsell sale does besides the order: the ledger row, and the customer's history.

Shared by the inline upsell (handlers/upsell.py) and receipt recovery (plans/CUSTOMER_RECEIPTS.md §4), which
records a payment the inline path lost. Its own module so the webhook's sweep can call it without importing
the upsell handler, and with it everything that handler reaches.
"""
import os
import time

from stripe_link.domain.ledger import sale_entry_from_order
from stripe_link.repositories.documents import customers_repository, ledger_repository


def record_upsell_ledger_entry(order_record, ledger_repo=None):
    """Append the upsell's sale to the transaction ledger.

    An upsell wrote an ORDER and nothing else: it is a PaymentIntent we create directly, so no
    `checkout.session.completed` ever fires for it and the webhook -- which is what appends every other
    sale -- never hears about it. Real revenue, real fees and real postage were absent from every report
    (found 2026-10-02: two upsell orders on the books, neither in the ledger).

    Best-effort. The money has moved and the order is written; a bookkeeping append must not undo that.
    """
    try:
        # From the ORDER, which now declares its own mode -- the same field the entry will be stamped
        # with, so the repository it is written through and the row it writes cannot disagree.
        from stripe_link.domain.ledger import _order_mode

        repo = ledger_repo or (ledger_repository(mode=_order_mode(order_record))
                               if os.environ.get("LEDGER_TABLE") else None)
        if repo is None:
            return False
        # `source` is the ledger's provenance field and it defaults to "webhook", which is the one thing
        # an upsell is not: no `checkout.session.completed` fires for a PaymentIntent we create ourselves,
        # which is the entire reason this function exists. Reading the ledger to find out where a row came
        # from is the only purpose the field has, so a wrong answer is worse than none.
        entry = sale_entry_from_order(order_record, now_epoch=int(time.time()), source="upsell")
        if not entry:
            return False
        repo.append(entry)
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[upsell] ledger entry not recorded: {type(exc).__name__}: {exc}")
        return False


def update_customer_after_upsell_from_order(order, customers_repo=None):
    """The customer update the inline path makes, from the order alone: what receipt recovery has."""
    mode = str(order.get("stripe_mode") or "test")
    repo = customers_repo or (customers_repository(mode=mode) if os.environ.get("CUSTOMERS_TABLE") else None)
    customer = order.get("customer") or {}
    return update_customer_after_upsell(
        repo, tenant_id=str(order.get("tenant_id") or ""),
        customer_id=str(customer.get("stripe_customer_id") or ""), amount=int(order.get("amount_total") or 0),
        currency=str(order.get("currency") or "usd"), product_name=str((order.get("product") or {}).get("name") or ""),
        order_id=str(order.get("order_id") or ""), now=int(time.time()))


def update_customer_after_upsell(customers_repo, *, tenant_id, customer_id, amount, currency, product_name, order_id, now):
    if not customers_repo or not customer_id:
        return None
    existing = customers_repo.get(tenant_id, customer_id)
    if not existing:
        return None

    summary = dict(existing.get("summary") or {})
    summary["total_orders"] = int(summary.get("total_orders") or 0) + 1
    summary["total_spent"] = int(summary.get("total_spent") or 0) + amount
    summary["last_purchase_at"] = now
    summary["last_product_name"] = product_name

    transaction_history = list(existing.get("transaction_history") or [])
    transaction_history.append({
        "transaction_id": order_id,
        "type": "order",
        "order_id": order_id,
        "amount": amount,
        "currency": currency,
        "created_at": now,
    })

    updated = {**existing, "summary": summary, "transaction_history": transaction_history, "updated_at": now}
    return customers_repo.put(updated)
