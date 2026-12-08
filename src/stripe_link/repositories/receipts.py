"""The receipts table (plans/CUSTOMER_RECEIPTS.md §8): DynamoDB implementation of `ReceiptStore`.

Every read and write names a tenant AND a mode, and the partition key is built from both here, so no
caller can reach another tenant's receipts or confuse test money with live. The orders table joins a
transaction only for the order a payment creates (receipt #1's checkout order, an upsell's order); it is
written in the exact shape `orders_repository` writes, with the same synthetic keys.
"""
from __future__ import annotations

import os
from typing import Any

from stripe_link.domain.receipting.model import QUEUE_PK
from stripe_link.domain.receipting.writes import ABSENT, ORDERS, RECEIPTS, Check, Put, TransactionCancelled
from stripe_link.repositories.documents import (KEY_PARTITION, KEY_SORT, assert_jb_resource_name,
                                                dynamodb_safe_document, tenant_mode_pk, with_tenant_mode_keys)

QUEUE_INDEX = "GSI1"


def _parse_pk(pk: str) -> tuple[str, str]:
    """`TENANT#<tenant>#<mode>` -> (tenant, mode). The tenant id never contains '#'; the mode is last."""
    _, _, body = pk.partition("#")
    tenant, _, mode = body.rpartition("#")
    return tenant, mode


class DynamoReceiptStore:
    def __init__(self, *, receipts_table: str | None = None, orders_table: str = "", client=None):
        """`orders_table` only where a transaction writes an order (receipt #1, an upsell payment): a store
        that only finalizes or resends has no business naming it, and is not granted it."""
        self.receipts_table = receipts_table if receipts_table is not None else os.environ.get("RECEIPTS_TABLE", "")
        self.orders_table = orders_table
        if not self.receipts_table:
            raise ValueError("RECEIPTS_TABLE is not configured.")
        assert_jb_resource_name(self.receipts_table)
        self._client = client

    @property
    def client(self):
        if self._client is None:
            import boto3

            self._client = boto3.client("dynamodb")
        return self._client

    # ---- serialisation ----

    @staticmethod
    def _dump(item: dict[str, Any]) -> dict[str, Any]:
        from boto3.dynamodb.types import TypeSerializer

        serializer = TypeSerializer()
        return {k: serializer.serialize(v) for k, v in dynamodb_safe_document(item).items()}

    @staticmethod
    def _load(item: dict[str, Any] | None) -> dict[str, Any] | None:
        if not item:
            return None
        from boto3.dynamodb.types import TypeDeserializer

        deserializer = TypeDeserializer()
        out = {k: deserializer.deserialize(v) for k, v in item.items()}
        out.pop(KEY_PARTITION, None)
        return out

    def _key(self, tenant_id: str, mode: str, sk: str) -> dict[str, Any]:
        if not str(tenant_id or "").strip() or mode not in ("test", "live"):
            raise ValueError("Receipts are tenant- and mode-scoped: both are required.")
        return {KEY_PARTITION: {"S": tenant_mode_pk(tenant_id, mode)}, KEY_SORT: {"S": str(sk)}}

    def _table(self, logical: str) -> str:
        if logical == RECEIPTS:
            return self.receipts_table
        if logical == ORDERS and self.orders_table:
            return self.orders_table
        raise ValueError(f"No table configured for {logical!r}.")

    # ---- ReceiptStore ----

    def get(self, tenant_id: str, mode: str, sk: str) -> dict[str, Any] | None:
        found = self.client.get_item(TableName=self.receipts_table, Key=self._key(tenant_id, mode, sk),
                                     ConsistentRead=True)
        return self._load(found.get("Item"))

    def query_prefix(self, tenant_id: str, mode: str, prefix: str) -> list[dict[str, Any]]:
        request = {"TableName": self.receipts_table, "ConsistentRead": True,
                   "KeyConditionExpression": "#pk = :pk AND begins_with(#sk, :prefix)",
                   "ExpressionAttributeNames": {"#pk": KEY_PARTITION, "#sk": KEY_SORT},
                   "ExpressionAttributeValues": {":pk": {"S": tenant_mode_pk(tenant_id, mode)},
                                                 ":prefix": {"S": prefix}}}
        out = []
        while True:
            page = self.client.query(**request)
            out += [self._load(i) for i in page.get("Items", [])]
            if not page.get("LastEvaluatedKey"):
                return out
            request["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def due(self, now: int, limit: int) -> list[tuple[str, str, str]]:
        page = self.client.query(
            TableName=self.receipts_table, IndexName=QUEUE_INDEX, Limit=int(limit),
            KeyConditionExpression="#q = :q AND #due <= :now",
            ExpressionAttributeNames={"#q": "GSI1PK", "#due": "GSI1SK"},
            # `~` sorts after every digit and '#', so every key due at or before `now` is included.
            ExpressionAttributeValues={":q": {"S": QUEUE_PK}, ":now": {"S": f"{int(now):012d}#~"}})
        out = []
        for item in page.get("Items", []):
            tenant, mode = _parse_pk(item[KEY_PARTITION]["S"])
            out.append((tenant, mode, item[KEY_SORT]["S"]))
        return out

    def _condition(self, expect: Any) -> dict[str, Any]:
        if expect is None:
            return {}
        if expect == ABSENT:
            return {"ConditionExpression": "attribute_not_exists(#pk)",
                    "ExpressionAttributeNames": {"#pk": KEY_PARTITION}}
        return {"ConditionExpression": "#rev = :rev",
                "ExpressionAttributeNames": {"#rev": "rev"},
                "ExpressionAttributeValues": {":rev": {"N": str(int(expect))}}}

    def _render(self, op: Put | Check) -> dict[str, Any]:
        table = self._table(op.table)
        if isinstance(op, Check):
            return {"ConditionCheck": {"TableName": table, "Key": self._key(op.tenant_id, op.mode, op.sk),
                                       **self._condition(op.expect)}}
        if op.table == ORDERS:
            item = with_tenant_mode_keys(op.item, tenant_id=op.tenant_id, document_id=op.sk, mode=op.mode)
            # The hash key of PaymentIntentIndex: DynamoDB refuses it empty and fails the whole transaction.
            if not str(item.get("payment_intent_id") or ""):
                item.pop("payment_intent_id", None)
        else:
            item = {**op.item, KEY_PARTITION: tenant_mode_pk(op.tenant_id, op.mode), KEY_SORT: op.sk}
        self._key(op.tenant_id, op.mode, op.sk)  # refuses a missing tenant or mode
        return {"Put": {"TableName": table, "Item": self._dump(item), **self._condition(op.expect)}}

    def transact(self, ops: list[Put | Check]) -> None:
        from botocore.exceptions import ClientError

        try:
            self.client.transact_write_items(TransactItems=[self._render(op) for op in ops])
        except ClientError as exc:
            error = exc.response.get("Error", {})
            if error.get("Code") == "TransactionCanceledException":
                reasons = [str(r.get("Code") or "None") for r in exc.response.get("CancellationReasons", [])]
                raise TransactionCancelled(reasons or ["Unknown"], str(error.get("Message") or "")) from exc
            raise TransactionCancelled([str(error.get("Code") or "Unknown")], str(error.get("Message") or "")) from exc


def receipt_store() -> DynamoReceiptStore | None:
    """The store for the functions that RECORD payments (webhook, upsell, the sweep's recovery): receipts and
    orders in one transaction. None where this function was not given the table (receipts not wired)."""
    if not os.environ.get("RECEIPTS_TABLE"):
        return None
    return DynamoReceiptStore(orders_table=os.environ.get("ORDERS_TABLE", ""))
