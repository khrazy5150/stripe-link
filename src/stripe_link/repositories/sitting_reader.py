"""Reading session records, and nothing else (plans/WEBINAR_SALES.md §7.2, §22.9).

The page renderer shows each session's seat count in the page's own mode, which means reading that
mode's session records. It must not thereby reach the registrations table: the renderer has no
business there, and a function's grants follow what its code can reach. So the reads live here, on
the events table alone, and the full store (`sittings.py`) builds on this for its transactions.

Every key is built from a tenant id and must carry its Stripe mode, so no caller can read another
tenant's rows or both sets of books.
"""
from __future__ import annotations

import re
from typing import Any

from stripe_link.repositories.documents import (KEY_PARTITION, KEY_SORT, RepositoryError,
                                                assert_jb_resource_name, tenant_shared_pk)

_KEYS = (KEY_PARTITION, KEY_SORT, "GSI1PK", "GSI1SK", "GSI2PK", "GSI2SK")
MODE_SCOPED = re.compile(r"^SITTING(?:ORDER|BUYER)?#(?:test|live)#.")


class SittingReader:
    def __init__(self, *, events_table: str, client=None):
        self.events_table = str(events_table or "")
        if not self.events_table:
            raise RepositoryError("EVENTS_TABLE is not configured.")
        assert_jb_resource_name(self.events_table)
        self._client = client

    @property
    def client(self):
        if self._client is None:
            import boto3

            self._client = boto3.client("dynamodb")
        return self._client

    @staticmethod
    def _load(item: dict[str, Any] | None) -> dict[str, Any] | None:
        if not item:
            return None
        from boto3.dynamodb.types import TypeDeserializer

        deserializer = TypeDeserializer()
        return {k: deserializer.deserialize(v) for k, v in item.items() if k not in _KEYS}

    def _read(self, tenant_id: str, condition: str, values: dict[str, Any]) -> list[dict[str, Any]]:
        request = {"TableName": self.events_table, "ConsistentRead": True,
                   "KeyConditionExpression": f"#pk = :pk AND {condition}",
                   "ExpressionAttributeNames": {"#pk": KEY_PARTITION, "#sk": KEY_SORT},
                   "ExpressionAttributeValues": {":pk": {"S": tenant_shared_pk(tenant_id)}, **values}}
        out: list[dict[str, Any]] = []
        while True:
            page = self.client.query(**request)
            out += [self._load(item) for item in page.get("Items", [])]
            if not page.get("LastEvaluatedKey"):
                return out
            request["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def get(self, tenant_id: str, key: str) -> dict[str, Any] | None:
        if not str(tenant_id or "").strip() or not MODE_SCOPED.match(str(key)):
            raise RepositoryError("A sitting read needs a tenant and a key that carries its Stripe mode.")
        found = self.client.get_item(
            TableName=self.events_table, ConsistentRead=True,
            Key={KEY_PARTITION: {"S": tenant_shared_pk(tenant_id)}, KEY_SORT: {"S": str(key)}})
        return self._load(found.get("Item"))

    def query(self, tenant_id: str, prefix: str) -> list[dict[str, Any]]:
        if not str(tenant_id or "").strip() or not MODE_SCOPED.match(str(prefix)):
            raise RepositoryError("A sitting read needs a tenant and a prefix that carries its Stripe mode.")
        return self._read(tenant_id, "begins_with(#sk, :prefix)", {":prefix": {"S": prefix}})

    def between(self, tenant_id: str, low: str, high: str) -> list[dict[str, Any]]:
        """Records whose key is in `[low, high]`: a recurring event's sessions in a window of time."""
        if not str(tenant_id or "").strip() or not MODE_SCOPED.match(str(low)) or not MODE_SCOPED.match(str(high)):
            raise RepositoryError("A sitting read needs a tenant and keys that carry their Stripe mode.")
        return self._read(tenant_id, "#sk BETWEEN :low AND :high", {":low": {"S": low}, ":high": {"S": high}})

