"""An in-memory `ReceiptStore` that keeps DynamoDB's promises: all-or-nothing transactions, per-operation
cancellation reasons, consistent reads, a sparse queue index, and numbers that come back as Decimal.

`before_commit` lets a test run a competing write at the worst possible moment: after the caller has read
and decided, before its transaction lands.
"""
from __future__ import annotations

import copy
import json
from decimal import Decimal
from typing import Any, Callable

from stripe_link.domain.receipting.model import QUEUE_PK
from stripe_link.domain.receipting.writes import ABSENT, Check, Put, TransactionCancelled


def _as_stored(value: Any) -> Any:
    """What DynamoDB hands back: every number a Decimal (the Decimal-from-Dynamo trap, on purpose)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _as_stored(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_as_stored(v) for v in value]
    return value


class InMemoryReceiptStore:
    def __init__(self):
        self.items: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        self.before_commit: Callable[[list], None] | None = None
        self.fail_with: list[str] | None = None
        self.transactions = 0

    def _k(self, table, tenant_id, mode, sk):
        assert tenant_id and mode in ("test", "live"), "tenant and mode are required"
        return (table, tenant_id, mode, sk)

    def get(self, tenant_id, mode, sk):
        found = self.items.get(self._k("receipts", tenant_id, mode, sk))
        return copy.deepcopy(found) if found else None

    def order(self, tenant_id, mode, order_id):
        found = self.items.get(self._k("orders", tenant_id, mode, order_id))
        return copy.deepcopy(found) if found else None

    def query_prefix(self, tenant_id, mode, prefix):
        return [copy.deepcopy(v) for (table, t, m, sk), v in sorted(self.items.items())
                if table == "receipts" and t == tenant_id and m == mode and sk.startswith(prefix)]

    def due(self, now, limit):
        hits = [(v["GSI1SK"], t, m, sk) for (table, t, m, sk), v in self.items.items()
                if table == "receipts" and v.get("GSI1PK") == QUEUE_PK and int(v["GSI1SK"].split("#")[0]) <= now]
        return [(t, m, sk) for _, t, m, sk in sorted(hits)][:limit]

    def _holds(self, op) -> bool:
        current = self.items.get(self._k(op.table, op.tenant_id, op.mode, op.sk))
        if op.expect is None:
            return True
        if op.expect == ABSENT:
            return current is None
        return current is not None and int(current.get("rev") or 0) == int(op.expect)

    def transact(self, ops):
        self.transactions += 1
        if self.before_commit:
            hook, self.before_commit = self.before_commit, None
            hook(ops)
        if self.fail_with:
            reasons, self.fail_with = self.fail_with, None
            raise TransactionCancelled(reasons)
        reasons = ["None" if self._holds(op) else "ConditionalCheckFailed" for op in ops]
        if any(r != "None" for r in reasons):
            raise TransactionCancelled(reasons)
        for op in ops:
            if isinstance(op, Put):
                json.dumps(op.item, default=str)  # must be serialisable
                stored = _as_stored(copy.deepcopy(op.item))
                stored["SK"] = op.sk
                self.items[self._k(op.table, op.tenant_id, op.mode, op.sk)] = stored
            else:
                assert isinstance(op, Check)

    # helpers for tests
    def of_type(self, record_type, tenant_id=None):
        return [v for (table, t, m, sk), v in self.items.items()
                if table == "receipts" and v.get("record_type") == record_type and (tenant_id is None or t == tenant_id)]
