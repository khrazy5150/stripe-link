"""DynamoDB implementation of `SittingStore` (plans/WEBINAR_SALES.md P1).

Sittings, and the order and buyer records under them, live in the EVENTS table: the webinar domain owns
both, and the key keeps them out of an event listing (`EVENT#...`). A transaction may also touch one
registration in the LEADS table -- a funnel flag, a purchase, a checkout -- and it does so by naming
individual attributes, never by rewriting the document: a registration has several writers (the beacon,
the webhook, checkout), and a read-modify-write from any of them would undo the others
(`feedback_shared_document_read_modify_write`).

Every key is built here from a tenant id, so no caller can reach another tenant's rows.
"""
from __future__ import annotations

import os
import re
from typing import Any

from stripe_link.domain.webinar_sales import EVENTS, LEADS, MARKERS, SITTINGS, Conflict, Write
from stripe_link.repositories.documents import (KEY_PARTITION, KEY_SORT, RepositoryError,
                                                assert_jb_resource_name, dynamodb_safe_document,
                                                tenant_shared_pk)

_KEYS = (KEY_PARTITION, KEY_SORT, "GSI1PK", "GSI1SK", "GSI2PK", "GSI2SK")

# The events table is not partitioned by Stripe mode, so the mode has to be IN the sort key, and this is
# where that is enforced rather than trusted: a sitting key or prefix that does not name test or live is
# refused, so no caller can read or write across both sets of books (`feedback_mode_key_compliance`).
_MODE_SCOPED = re.compile(r"^SITTING(?:ORDER|BUYER)?#(?:test|live)#.")
# A registration marker lives in the leads table, which is not partitioned by mode either: same rule.
_MARKER = re.compile(r"^REGISTRATION#(?:test|live)#.")


class DynamoSittingStore:
    def __init__(self, *, events_table: str | None = None, leads_table: str | None = None, client=None):
        self.events_table = events_table if events_table is not None else os.environ.get("EVENTS_TABLE", "")
        self.leads_table = leads_table if leads_table is not None else os.environ.get("LEADS_TABLE", "")
        if not self.events_table:
            raise RepositoryError("EVENTS_TABLE is not configured.")
        assert_jb_resource_name(self.events_table)
        if self.leads_table:
            assert_jb_resource_name(self.leads_table)
        self._client = client

    @property
    def client(self):
        if self._client is None:
            import boto3

            self._client = boto3.client("dynamodb")
        return self._client

    # ---- serialisation ----

    @staticmethod
    def _value(value: Any) -> dict[str, Any]:
        from boto3.dynamodb.types import TypeSerializer

        return TypeSerializer().serialize(dynamodb_safe_document(value))

    @staticmethod
    def _load(item: dict[str, Any] | None) -> dict[str, Any] | None:
        if not item:
            return None
        from boto3.dynamodb.types import TypeDeserializer

        deserializer = TypeDeserializer()
        return {k: deserializer.deserialize(v) for k, v in item.items() if k not in _KEYS}

    def _table(self, logical: str) -> str:
        if logical in (SITTINGS, EVENTS):
            return self.events_table
        if logical in (LEADS, MARKERS) and self.leads_table:
            return self.leads_table
        raise RepositoryError(f"No table configured for {logical!r}.")

    @staticmethod
    def _key(tenant_id: str, logical: str, key: str) -> dict[str, Any]:
        if not str(tenant_id or "").strip() or not str(key or "").strip():
            raise RepositoryError("A tenant and a key are required.")
        # The leads table's own key shape (`leads_repository`): the lead id is given, the prefix is ours.
        if logical == SITTINGS and not _MODE_SCOPED.match(str(key)):
            raise RepositoryError("A sitting key must carry its Stripe mode.")
        if logical == MARKERS and not _MARKER.match(str(key)):
            raise RepositoryError("A registration marker's key must carry its Stripe mode.")
        # The leads and events tables' own key shapes (`leads_repository`, `events_repository`): the id
        # is given, the prefix is ours.
        sort = {LEADS: f"LEAD_SUBMISSION#{key}", EVENTS: f"EVENT#{key}"}.get(logical, str(key))
        return {KEY_PARTITION: {"S": tenant_shared_pk(tenant_id)}, KEY_SORT: {"S": sort}}

    # ---- SittingStore ----

    def get(self, tenant_id: str, key: str, *, table: str = SITTINGS) -> dict[str, Any] | None:
        if table not in (SITTINGS, MARKERS):
            raise RepositoryError("Only a sitting or a registration marker is read through this store.")
        where = self._key(tenant_id, table, key)  # refused here, before anything is asked of AWS
        found = self.client.get_item(TableName=self._table(table), Key=where, ConsistentRead=True)
        return self._load(found.get("Item"))

    def query(self, tenant_id: str, prefix: str) -> list[dict[str, Any]]:
        if not str(tenant_id or "").strip() or not _MODE_SCOPED.match(str(prefix)):
            raise RepositoryError("A sitting read needs a tenant and a prefix that carries its Stripe mode.")
        request = {"TableName": self.events_table, "ConsistentRead": True,
                   "KeyConditionExpression": "#pk = :pk AND begins_with(#sk, :prefix)",
                   "ExpressionAttributeNames": {"#pk": KEY_PARTITION, "#sk": KEY_SORT},
                   "ExpressionAttributeValues": {":pk": {"S": tenant_shared_pk(tenant_id)},
                                                 ":prefix": {"S": prefix}}}
        out: list[dict[str, Any]] = []
        while True:
            page = self.client.query(**request)
            out += [self._load(item) for item in page.get("Items", [])]
            if not page.get("LastEvaluatedKey"):
                return out
            request["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def between(self, tenant_id: str, low: str, high: str) -> list[dict[str, Any]]:
        """Records whose key is in `[low, high]`: a recurring event's sessions in a window of time."""
        if not str(tenant_id or "").strip() or not _MODE_SCOPED.match(str(low)) or not _MODE_SCOPED.match(str(high)):
            raise RepositoryError("A sitting read needs a tenant and keys that carry their Stripe mode.")
        request = {"TableName": self.events_table, "ConsistentRead": True,
                   "KeyConditionExpression": "#pk = :pk AND #sk BETWEEN :low AND :high",
                   "ExpressionAttributeNames": {"#pk": KEY_PARTITION, "#sk": KEY_SORT},
                   "ExpressionAttributeValues": {":pk": {"S": tenant_shared_pk(tenant_id)},
                                                 ":low": {"S": low}, ":high": {"S": high}}}
        out: list[dict[str, Any]] = []
        while True:
            page = self.client.query(**request)
            out += [self._load(item) for item in page.get("Items", [])]
            if not page.get("LastEvaluatedKey"):
                return out
            request["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def render(self, write: Write) -> dict[str, Any]:
        """One `Write` as a TransactWriteItems element. Public so its shape can be tested without AWS."""
        table = self._table(write.table)
        key = self._key(write.tenant_id, write.table, write.key)
        names: dict[str, str] = {}
        values: dict[str, Any] = {}

        def name(attribute: str) -> str:
            token = f"#a{len(names)}"
            names[token] = attribute
            return token

        def value(item: Any) -> str:
            token = f":v{len(values)}"
            values[token] = self._value(item)
            return token

        conditions: list[str] = []
        if write.expect_new:
            conditions.append(f"attribute_not_exists({name(KEY_PARTITION)})")
        if write.expect_exists:
            conditions.append(f"attribute_exists({name(KEY_PARTITION)})")
        for attribute in write.expect_absent:
            conditions.append(f"attribute_not_exists({name(attribute)})")
        for attribute, expected in write.expect_equal.items():
            conditions.append(f"{name(attribute)} = {value(expected)}")
        for attribute, unwanted in write.expect_not_equal.items():
            token = name(attribute)
            conditions.append(f"(attribute_not_exists({token}) OR {token} <> {value(unwanted)})")
        for attribute, limit in write.expect_below.items():
            token = name(attribute)
            conditions.append(f"(attribute_not_exists({token}) OR {token} < {value(int(limit))})")
        for attribute, floor in write.expect_above.items():
            conditions.append(f"{name(attribute)} > {value(int(floor))}")

        if write.check_only:
            if not conditions:
                raise RepositoryError("A check must expect something.")
            element: dict[str, Any] = {"TableName": table, "Key": key}
            kind = "ConditionCheck"
        elif write.delete:
            element = {"TableName": table, "Key": key}
            kind = "Delete"
        elif write.put is not None:
            item = {k: self._value(v) for k, v in write.put.items()}
            if write.table == LEADS:
                # What `leads_repository().put` adds, so a registration written here is found by id
                # exactly like one written there.
                item["GSI1PK"] = {"S": f"LEAD_SUBMISSION#{write.key}"}
                item["GSI1SK"] = {"S": tenant_shared_pk(write.tenant_id)}
            element = {"TableName": table, "Item": {**item, **key}}
            kind = "Put"
        else:
            sets = [f"{name(a)} = {value(v)}" for a, v in write.set.items()]
            for attribute, item in write.set_once.items():
                token = name(attribute)
                sets.append(f"{token} = if_not_exists({token}, {value(item)})")
            for attribute, items in write.append.items():
                token = name(attribute)
                sets.append(f"{token} = list_append(if_not_exists({token}, {value([])}), {value(list(items))})")
            adds = [f"{name(a)} {value(int(v))}" for a, v in write.add.items()]
            expression = " ".join(part for part in (
                "SET " + ", ".join(sets) if sets else "", "ADD " + ", ".join(adds) if adds else "") if part)
            if not expression:
                raise RepositoryError("A write must change something.")
            element = {"TableName": table, "Key": key, "UpdateExpression": expression}
            kind = "Update"
        if conditions:
            element["ConditionExpression"] = " AND ".join(conditions)
        if names:
            element["ExpressionAttributeNames"] = names
        if values:
            element["ExpressionAttributeValues"] = values
        return {kind: element}

    def transact(self, writes: list[Write]) -> None:
        from botocore.exceptions import ClientError

        try:
            self.client.transact_write_items(TransactItems=[self.render(write) for write in writes])
        except ClientError as exc:
            error = exc.response.get("Error", {})
            reasons = [str(r.get("Code") or "None") for r in exc.response.get("CancellationReasons", [])]
            failed = [i for i, code in enumerate(reasons) if code == "ConditionalCheckFailed"]
            if error.get("Code") == "TransactionCanceledException" and failed:
                raise Conflict(failed) from exc
            raise RepositoryError(f"{error.get('Code')}: {error.get('Message')} {reasons}") from exc


def sitting_store() -> DynamoSittingStore:
    return DynamoSittingStore()
