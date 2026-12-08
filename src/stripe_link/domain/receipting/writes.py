"""The write vocabulary of the receipts domain: what to write, and what must still be true when it lands.

Every mutable record (an order group, a delivery attempt) carries a `rev` counter, and every write to one
says which `rev` it read. That is optimistic concurrency: a write commits only over the exact image it was
computed from, so ANY concurrent change (a payment, a decline, another worker's claim, a lease takeover)
cancels it and the caller re-reads. The plan's individual conditions (`payment_version = v`,
`last_activity_at = a`, `claim_token = :t`, "no unresolved attempt") are all implied by "nothing changed
since I read it", and are checked against that image in Python, where they can be tested.

Immutable records (receipts, delivery attempts at creation, the checkout order) are written `ABSENT`:
they may be created once and never replaced.

A transaction is a list of these. The repository renders them to one TransactWriteItems; the in-memory
store used by the tests applies them all-or-nothing. Pure: no SDK here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

RECEIPTS = "receipts"
ORDERS = "orders"

ABSENT = "absent"  # the item must not exist yet


@dataclass(frozen=True)
class Put:
    """Write a whole item. `expect` is ABSENT, an int (the `rev` the caller read), or None (unconditional)."""
    table: str
    tenant_id: str
    mode: str
    sk: str
    item: dict[str, Any] = field(hash=False)
    expect: Any = None


@dataclass(frozen=True)
class Check:
    """Assert an item is unchanged (`rev`) or still ABSENT, without writing it."""
    table: str
    tenant_id: str
    mode: str
    sk: str
    expect: Any


class TransactionCancelled(Exception):
    """The transaction did not commit. `reasons` holds one code per operation, in order.

    "None" means that operation was fine; "ConditionalCheckFailed" means its expectation did not hold;
    anything else ("TransactionConflict", "ThrottlingError", "ValidationError", ...) is a fault of a
    different kind, which `classify` sorts out.
    """

    def __init__(self, reasons: list[str], message: str = ""):
        super().__init__(message or f"transaction cancelled: {reasons}")
        self.reasons = list(reasons)


CONTENTION = "contention"   # someone else changed it first: re-read, or let the sweep revisit
TRANSIENT = "transient"     # throttled / conflicting: retry with backoff
FAULT = "fault"             # access denied, validation: log at ERROR and raise a platform notification

_TRANSIENT = {"TransactionConflict", "ThrottlingError", "ProvisionedThroughputExceeded",
              "RequestLimitExceeded", "InternalServerError"}


def classify(exc: Exception) -> str:
    """Sort a failed transaction (plans/CUSTOMER_RECEIPTS.md §6b): contention is expected, faults are not."""
    if not isinstance(exc, TransactionCancelled):
        return FAULT
    codes = {r for r in exc.reasons if r and r != "None"}
    if not codes:
        return TRANSIENT
    if codes <= {"ConditionalCheckFailed"}:
        return CONTENTION
    if codes <= _TRANSIENT | {"ConditionalCheckFailed"}:
        return TRANSIENT
    return FAULT
