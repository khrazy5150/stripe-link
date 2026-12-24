import base64
import json
import os
from decimal import Decimal
from typing import Any

from stripe_link.common import normalize_stripe_mode


class RepositoryError(RuntimeError):
    pass


class ResourceIsolationError(RepositoryError):
    pass


def assert_jb_resource_name(name: str) -> None:
    if not name.startswith("jb-"):
        raise ResourceIsolationError(f"Refusing to use non-jb resource '{name}'.")


def encode_cursor(last_evaluated_key: dict[str, Any] | None) -> str:
    """An opaque continuation token for a caller. Base64 of the DynamoDB LastEvaluatedKey.

    Opaque on purpose: the shape of a table's key is an implementation detail, and a caller that learns to
    construct one would break the day the key changes. Empty string when there is nothing more to read.
    """
    if not last_evaluated_key:
        return ""
    return base64.urlsafe_b64encode(json.dumps(last_evaluated_key, sort_keys=True).encode()).decode()


def decode_cursor(cursor: str) -> dict[str, Any] | None:
    """The LastEvaluatedKey a cursor carries, or None if it is absent or unusable.

    A malformed cursor reads as "start from the beginning" rather than raising: a stale bookmark in a URL
    should not 500. It cannot be used to read another tenant's rows — the KeyConditionExpression pins the
    partition regardless of where the cursor points.
    """
    if not cursor:
        return None
    try:
        decoded = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
    except Exception:  # noqa: BLE001 - any malformed token means "no bookmark"
        return None
    return decoded if isinstance(decoded, dict) and decoded else None


def _query_page(table: Any, *, limit: int | None, cursor: str, **query: Any) -> tuple[list[dict[str, Any]], str]:
    """One page of a query: up to `limit` items plus the cursor for the next page.

    DynamoDB's own Limit counts items READ, and a page can come back short while more remain, so this keeps
    reading until it has `limit` items or the partition is exhausted. Returns ([], "") for an empty table.
    """
    items: list[dict[str, Any]] = []
    request = dict(query)
    start_key = decode_cursor(cursor)
    if start_key:
        request["ExclusiveStartKey"] = start_key

    while True:
        if limit:
            request["Limit"] = max(limit - len(items), 1)
        response = table.query(**request)
        items.extend(response.get("Items", []))
        last_evaluated_key = response.get("LastEvaluatedKey")
        if limit and len(items) >= limit:
            # Trim an overshoot and hand back a cursor pointing at the first item we did NOT return.
            if len(items) > limit:
                items = items[:limit]
            return items, encode_cursor(last_evaluated_key) if last_evaluated_key else ""
        if not last_evaluated_key:
            return items, ""
        request["ExclusiveStartKey"] = last_evaluated_key


def _query_all_pages(table: Any, **query: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    request = dict(query)

    while True:
        response = table.query(**request)
        items.extend(response.get("Items", []))

        last_evaluated_key = response.get("LastEvaluatedKey")
        if not last_evaluated_key:
            return items

        request["ExclusiveStartKey"] = last_evaluated_key


def _delete_partition_items(table: Any, pk_value: str, *, sk_prefix: str = "") -> int:
    """Delete every item under one partition key, optionally narrowed to a sort-key prefix.

    Projects the keys only: a delete needs the key and nothing else, and a test partition can be large.
    """
    from boto3.dynamodb.conditions import Key

    condition = Key(KEY_PARTITION).eq(pk_value)
    if sk_prefix:
        condition = condition & Key(KEY_SORT).begins_with(sk_prefix)
    items = _query_all_pages(
        table,
        KeyConditionExpression=condition,
        ProjectionExpression=f"{KEY_PARTITION}, {KEY_SORT}",
    )
    with table.batch_writer() as batch:
        for item in items:
            batch.delete_item(Key={KEY_PARTITION: item[KEY_PARTITION], KEY_SORT: item[KEY_SORT]})
    return len(items)


def delete_proven_items(table: Any, tenant_id: str, *, sk_prefix: str,
                        predicate: Any) -> dict[str, int]:
    """Delete a tenant's items under one sort-key prefix that `predicate` can PROVE belong to the mode.

    The counterpart to `delete_all_for_tenant`, for the handful of document types that are deliberately NOT
    mode-scoped -- leads, reviews, notifications, refund requests, slot locks. Their key says nothing about
    mode, so there is no key that reaches only the test ones and a predicate has to decide.

    It lives HERE, beside the repositories, for one reason: so that no handler needs to spell `TENANT#` to
    do it. Whatever cannot be addressed should at least be built in the one module that owns keys.

    Returns {deleted, kept}. `kept` is not a rounding error -- it is the count of documents that proved
    nothing, and reporting it is the difference between a known limit and a tenant wondering why their
    sandbox still has reviews in it.
    """
    from boto3.dynamodb.conditions import Key

    condition = Key(KEY_PARTITION).eq(f"TENANT#{tenant_id}")
    if sk_prefix:
        condition = condition & Key(KEY_SORT).begins_with(sk_prefix)
    items = _query_all_pages(table, KeyConditionExpression=condition)
    doomed = [item for item in items if predicate(item)]
    if doomed:
        with table.batch_writer() as batch:
            for item in doomed:
                batch.delete_item(Key={KEY_PARTITION: item[KEY_PARTITION], KEY_SORT: item[KEY_SORT]})
    return {"deleted": len(doomed), "kept": len(items) - len(doomed)}


def delete_all_for_tenant(repository: Any, tenant_id: str) -> int:
    """Delete every document this repository can see for one tenant. THE MODE IS THE REPOSITORY'S.

    This exists so that nothing outside this module ever hand-builds a tenant key again. The delete-test-data
    action used to assemble `TENANT#{id}` itself, query the whole partition and decide per item whether the
    item looked like test data. That predicate was the only thing standing between the action and live
    documents -- correct, but correct by vigilance, and it drifted: the hand-kept table list silently missed
    seven mode-scoped tables (shipments, coupon grants and redemptions, booking credits, collections,
    experiments, sites), so a tenant could clear their sandbox and still have a test coupon count against its
    own usage limit.

    Here the mode is in the KEY, so a live document is not filtered out -- it is unreachable:

      - key-scoped documents are read as `SK begins_with TYPE#{mode}#`;
      - money documents are read from the partition `TENANT#{id}#{mode}` (plans/STRIPE_MODE_STORAGE.md).

    Both shapes refuse to be built without a mode, so there is no third path where this answers for both
    sets of books at once.
    """
    if isinstance(repository, DynamoDocumentRepository):
        # A key-scoped repository without a mode reads `TYPE#` -- which is a PREFIX of `TYPE#test#id` AND
        # of `TYPE#live#id`. Harmless on a list; on a bulk delete it is the whole accident this module
        # exists to prevent, so it is refused here as well as in the constructor.
        if repository.mode is None:
            raise RepositoryError(
                f"Refusing to bulk-delete '{repository.document_type}' without a Stripe mode: the "
                "mode-less sort prefix spans test AND live documents.")
        return _delete_partition_items(
            repository.table, f"TENANT#{tenant_id}", sk_prefix=repository._list_prefix())
    if isinstance(repository, (TenantRangeRepository, RefundsRepository, LedgerRepository)):
        # These refuse a missing mode in their constructor, so `repository.mode` is always set here.
        return _delete_partition_items(repository.table, tenant_mode_pk(tenant_id, repository.mode))
    raise RepositoryError(
        f"{type(repository).__name__} stores no tenant partition; it cannot be cleared this way.")


def dynamo_safe(value: Any) -> Any:
    """Convert floats to Decimal, recursively, on the way into DynamoDB.

    DynamoDB has no float type and boto3 refuses one outright: "Float types are not supported. Use Decimal
    types instead." The exception escapes the handler, so API Gateway answers with a gateway 5xx that
    carries no CORS headers -- which a browser reports as "Failed to fetch", naming neither the field nor
    the document. A crop rect is four floats and an aspect ratio is a fifth, so the whole class of
    geometry-carrying documents would fail this way.

    Converted via `str` deliberately: Decimal(0.1) is 0.1000000000000000055511151231257827, while
    Decimal(str(0.1)) is 0.1. The stored document should read the way the author wrote it.

    NaN and infinities have no DynamoDB representation at all, so they are dropped rather than raised on --
    a nonsensical coordinate must not be the reason a tenant cannot save their page.
    """
    if isinstance(value, bool):  # bool is an int subclass; it stores natively and must not be touched
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return Decimal(str(value))
    if isinstance(value, dict):
        return {key: dynamo_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [dynamo_safe(item) for item in value]
    return value


class DynamoDocumentRepository:
    def __init__(
        self,
        table_name: str,
        *,
        document_type: str,
        id_field: str,
        table: Any | None = None,
        mode: str | None = None,
        mode_scoped: bool = False,
    ):
        if not table_name:
            raise RepositoryError("Table name is required.")
        assert_jb_resource_name(table_name)
        self.table_name = table_name
        self.document_type = document_type
        self.id_field = id_field
        self._table = table
        # When set, this repo is Stripe-mode-scoped: mode is baked into the SK + GSI1PK so a tenant's test and
        # live documents (which may share an id after a test->live promote) are DISTINCT items that coexist in
        # the one per-deployment table (plans/STRIPE_MODE_DECOUPLING.md).
        #
        # A mode-scoped type with NO mode is refused rather than tolerated. It does not read across test and
        # live -- it reads a THIRD, empty key space (`ORDER#id` beside `ORDER#test#id` and `ORDER#live#id`),
        # so the caller gets a confident empty answer instead of an error. Found 2026-09-26 in the refund
        # return gate: an unmoded product read found nothing, the policy snapshot concluded "no return
        # required", and every refund would have skipped its gate. Silence is the worst failure mode
        # available, so this one is loud.
        if mode_scoped and mode is None:
            raise RepositoryError(
                f"'{document_type}' documents are Stripe-mode-scoped; pass mode='test' or mode='live'. "
                "Omitting it reads an empty key space and answers confidently with nothing.")
        self.mode = normalize_stripe_mode(mode) if mode is not None else None

    @property
    def table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb").Table(self.table_name)
        return self._table

    @property
    def sort_prefix(self) -> str:
        return self.document_type.upper()

    def _sk(self, document_id: str) -> str:
        if self.mode is not None:
            return f"{self.sort_prefix}#{self.mode}#{document_id}"
        return f"{self.sort_prefix}#{document_id}"

    def _list_prefix(self) -> str:
        if self.mode is not None:
            return f"{self.sort_prefix}#{self.mode}#"
        return f"{self.sort_prefix}#"

    def _gsi1pk(self, document_id: str) -> str:
        if self.mode is not None:
            return f"{self.sort_prefix}#{self.mode}#{document_id}"
        return f"{self.sort_prefix}#{document_id}"

    def _key(self, tenant_id: str, document_id: str) -> dict[str, str]:
        return {
            "PK": f"TENANT#{tenant_id}",
            "SK": self._sk(document_id),
        }

    def put(self, document: dict[str, Any]) -> dict[str, Any]:
        tenant_id = str(document.get("tenant_id") or "").strip()
        document_id = str(document.get(self.id_field) or "").strip()
        if not tenant_id:
            raise RepositoryError("Document tenant_id is required.")
        if not document_id:
            raise RepositoryError(f"Document {self.id_field} is required.")

        if self.mode is not None:
            document = {**document, "stripe_mode": self.mode}

        item = {
            **document,
            **self._key(tenant_id, document_id),
            "GSI1PK": self._gsi1pk(document_id),
            "GSI1SK": f"TENANT#{tenant_id}",
        }
        self.table.put_item(Item=dynamo_safe(item))
        return document

    def update_route_crawl_facts(self, tenant_id: str, document_id: str,
                                 facts: dict[str, dict[str, Any]]) -> None:
        """Write the sitemap's facts onto individual Site route entries, WITHOUT rewriting the document.

        Same reason `AiUsageRepository` has its own class: a read-modify-write loses concurrent writes.
        Here the loss is silent and delayed rather than immediate. Verifying a custom domain republishes
        every page on the Site at once; each publish was loading the whole Site, setting its own page's
        `indexable`, and putting the document back, so the last writer restored every sibling's value from
        the copy it had read a second earlier. Observed on shop.coderbay.net 2026-10-23: both pages
        rendered index,follow and the sitemap came out right -- it is built from the in-memory copy, which
        was correct -- while the STORED flags stayed at the pre-verification `false`. Nothing looked
        broken, and the next single-page publish would have rebuilt the sitemap from those stored flags
        and silently dropped every page but the one publishing.

        One `update_item` per slug, each touching only `pages.<slug>.{indexable,lastmod,images}`. A
        concurrent publish writing a different slug cannot collide; one writing the SAME slug is writing
        the same answer. `attribute_exists` guards against resurrecting a route that was detached between
        the read that found the slug and this write.
        """
        for slug, fact in (facts or {}).items():
            names: dict[str, str] = {"#pages": "pages", "#slug": slug}
            values: dict[str, Any] = {}
            sets: list[str] = []
            removes: list[str] = []
            if "indexable" in fact:
                names["#indexable"] = "indexable"
                values[":indexable"] = bool(fact["indexable"])
                sets.append("#pages.#slug.#indexable = :indexable")
            if fact.get("lastmod"):
                names["#lastmod"] = "lastmod"
                values[":lastmod"] = int(fact["lastmod"])
                sets.append("#pages.#slug.#lastmod = :lastmod")
            if "images" in fact:
                names["#images"] = "images"
                images = [str(url) for url in (fact.get("images") or []) if url]
                if images:
                    values[":images"] = images
                    sets.append("#pages.#slug.#images = :images")
                else:
                    # A page whose images were deleted must stop advertising them, so an empty list is a
                    # removal rather than a skip.
                    removes.append("#pages.#slug.#images")
            if not sets and not removes:
                continue
            expression = " ".join(part for part in (
                ("SET " + ", ".join(sets)) if sets else "",
                ("REMOVE " + ", ".join(removes)) if removes else "",
            ) if part)
            kwargs: dict[str, Any] = {
                "Key": self._key(tenant_id, document_id),
                "UpdateExpression": expression,
                "ConditionExpression": "attribute_exists(#pages.#slug)",
                "ExpressionAttributeNames": names,
            }
            if values:
                kwargs["ExpressionAttributeValues"] = dynamo_safe(values)
            try:
                self.table.update_item(**kwargs)
            except Exception as exc:  # noqa: BLE001
                # A ConditionalCheckFailed means the route is gone -- nothing to record, and not an error.
                if "ConditionalCheckFailed" not in str(type(exc).__name__) + str(exc):
                    raise

    def update_domain_health(self, tenant_id: str, document_id: str,
                             health: dict[str, Any]) -> None:
        """Record the domain health sweep's verdict on a Site, WITHOUT rewriting the document.

        Same reason as `update_route_crawl_facts` above: a sweep walks many Sites and `check_domain`
        writes this very document when a tenant clicks Verify. A read-modify-write would let the sweep
        restore a stale `domain_provisioning` over a verification that landed mid-pass -- silently, and in
        the one block whose whole job is to say whether the domain works.

        `attribute_exists(domain_provisioning)` guards the case where the tenant disconnected between the
        scan that found the Site and this write: there is then nothing to annotate, and that is not an
        error.
        """
        if not health:
            return
        try:
            self.table.update_item(
                Key=self._key(tenant_id, document_id),
                UpdateExpression="SET #prov.#health = :health",
                ConditionExpression="attribute_exists(#prov)",
                ExpressionAttributeNames={"#prov": "domain_provisioning", "#health": "health"},
                ExpressionAttributeValues=dynamo_safe({":health": health}),
            )
        except Exception as exc:  # noqa: BLE001
            if "ConditionalCheckFailed" not in str(type(exc).__name__) + str(exc):
                raise

    def set_site_id(self, tenant_id: str, document_id: str, site_id: str) -> bool:
        """Stamp (or clear) the Site a page belongs to, WITHOUT rewriting the page.

        A targeted update for the same reason as `update_tracking` below: a page document has several
        writers -- the builder saving sections, the publisher writing artifact facts, and now the Site
        route map -- and a read-modify-write from here would restore whatever this function had read a
        moment earlier over a tenant's edit, silently
        (`feedback_shared_document_read_modify_write`). Only `site_id` is touched.

        An empty `site_id` REMOVES the attribute rather than storing "": a detached page has no Site, and
        an empty string would be a value that reads as one until every consumer remembers to check for it.

        Returns False when the page has gone, which is not an error -- a Site can legitimately still list
        a page id that was deleted, and the route map is reconciled separately.
        """
        tenant_id, document_id = str(tenant_id or "").strip(), str(document_id or "").strip()
        if not tenant_id or not document_id:
            return False
        site_id = str(site_id or "").strip()
        try:
            if site_id:
                self.table.update_item(
                    Key=self._key(tenant_id, document_id),
                    UpdateExpression="SET #s = :s",
                    ConditionExpression="attribute_exists(PK)",
                    ExpressionAttributeNames={"#s": "site_id"},
                    ExpressionAttributeValues={":s": site_id},
                )
            else:
                self.table.update_item(
                    Key=self._key(tenant_id, document_id),
                    UpdateExpression="REMOVE #s",
                    ConditionExpression="attribute_exists(PK)",
                    ExpressionAttributeNames={"#s": "site_id"},
                )
        except Exception:  # noqa: BLE001 - a missing page must not fail the Site save that triggered this
            return False
        return True

    def update_tracking(self, tenant_id: str, document_id: str, fields: dict[str, Any]) -> bool:
        """Write a carrier's tracking reading onto a Shipment, WITHOUT rewriting the document.

        Same reason as the two sweeps above, and a sharper version of it: this document has two writers
        now. A carrier can scan a parcel in the same minute a tenant voids its label or marks it shipped
        by hand, and a read-modify-write from the webhook would restore whatever it had read a moment
        earlier over the tenant's own change -- silently, and the artifact would still look right because
        it was built from the in-memory copy (`feedback_shared_document_read_modify_write`).

        So only the `tracking_*` and `delivered_at` attributes are touched, each by name. Returns False
        when the shipment has gone, which is not an error: a webhook for a deleted test shipment is a
        thing Shippo will keep sending for a while and there is nothing to do about it.
        """
        if not fields:
            return False
        names = {f"#f{i}": key for i, key in enumerate(fields)}
        values = {f":v{i}": value for i, value in enumerate(fields.values())}
        sets = ", ".join(f"{n} = :v{i}" for i, n in enumerate(names))
        try:
            self.table.update_item(
                Key=self._key(tenant_id, document_id),
                UpdateExpression=f"SET {sets}",
                # The shipment must already exist. Without this an event for a shipment we never had
                # would CREATE a key-only row, which `list_for_tenant` would then hand the Orders screen
                # as a shipment with no order, no status and no label.
                ConditionExpression="attribute_exists(PK)",
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=dynamo_safe(values),
            )
            return True
        except Exception as exc:  # noqa: BLE001
            if "ConditionalCheckFailed" in str(type(exc).__name__) + str(exc):
                return False
            raise

    def set_fields(self, tenant_id: str, document_id: str, fields: dict[str, Any]) -> bool:
        """Write named attributes onto an existing document WITHOUT rewriting it. False when it has gone.

        For any document with more than one writer. A registration is one: the watch beacon, the payment
        webhook and checkout each record something on it, and a read-modify-write from the beacon -- which
        fires every thirty seconds -- would put back whatever it read over a purchase recorded a moment
        before (`feedback_shared_document_read_modify_write`).
        """
        return self.update_tracking(tenant_id, document_id, fields)

    def get(self, tenant_id: str, document_id: str, *, consistent: bool = False) -> dict[str, Any] | None:
        """`consistent=True` reads what was last written, for a caller deciding whether to act on a copy
        it already holds (the render guard). The default stays eventually consistent and half the cost."""
        response = self.table.get_item(Key=self._key(tenant_id, document_id),
                                       **({"ConsistentRead": True} if consistent else {}))
        item = response.get("Item")
        if not item:
            return None
        return self._strip_keys(item)

    def delete(self, tenant_id: str, document_id: str) -> dict[str, Any] | None:
        response = self.table.delete_item(
            Key=self._key(tenant_id, document_id),
            ReturnValues="ALL_OLD",
        )
        item = response.get("Attributes")
        if not item:
            return None
        return self._strip_keys(item)

    def list_for_tenant(self, tenant_id: str, *, consistent: bool = False) -> list[dict[str, Any]]:
        """Every document of this type for the tenant. Unbounded on purpose — internal callers (publishing,
        sweeps, funnel resolution) genuinely need the whole set. API handlers that answer a browser should
        prefer list_page_for_tenant, which cannot outgrow the Lambda response limit.

        `consistent` opts into a strongly-consistent read, for the caller that has just WRITTEN the thing
        it is about to read. The default stays eventually consistent: it is half the cost, it must not be
        served by the partition leader, and no browser-facing listing needs the guarantee. Only the base
        table supports this — the query here is on PK/SK, not a GSI, so it is available.
        """
        from boto3.dynamodb.conditions import Key

        items = _query_all_pages(
            self.table,
            KeyConditionExpression=Key("PK").eq(f"TENANT#{tenant_id}") & Key("SK").begins_with(self._list_prefix()),
            **({"ConsistentRead": True} if consistent else {}),
        )
        return [self._strip_keys(item) for item in items]

    def list_page_for_tenant(
        self, tenant_id: str, *, limit: int | None = None, cursor: str = "",
    ) -> tuple[list[dict[str, Any]], str]:
        """One page of the tenant's documents, plus the cursor for the next page ("" when exhausted).

        `limit=None` returns everything, so an existing caller that does not paginate is unchanged. The
        point of the page shape is that the API contract exists BEFORE anything depends on the unbounded
        one: a full-document list of ~2.9KB items breaches the 6MB Lambda response limit somewhere around
        2,000 records, and that failure is a cliff, not a slope.
        """
        from boto3.dynamodb.conditions import Key

        items, next_cursor = _query_page(
            self.table,
            limit=limit,
            cursor=cursor,
            KeyConditionExpression=Key("PK").eq(f"TENANT#{tenant_id}") & Key("SK").begins_with(self._list_prefix()),
        )
        return [self._strip_keys(item) for item in items], next_cursor

    def scan_type(self) -> list[dict[str, Any]]:
        """Cross-tenant scan of every document of this repo's type. Intended for periodic
        sweeps (e.g. due-reminder delivery), not the request path — it reads the whole table.
        Mode-scoped when the repo is bound to a mode; otherwise returns every mode."""
        from boto3.dynamodb.conditions import Attr

        items: list[dict[str, Any]] = []
        request: dict[str, Any] = {"FilterExpression": Attr("SK").begins_with(self._list_prefix())}
        while True:
            response = self.table.scan(**request)
            items.extend(response.get("Items", []))
            last_evaluated_key = response.get("LastEvaluatedKey")
            if not last_evaluated_key:
                break
            request["ExclusiveStartKey"] = last_evaluated_key
        return [self._strip_keys(item) for item in items]

    def find_by_id(self, document_id: str) -> dict[str, Any] | None:
        """Look up a document by id alone (cross-tenant) via GSI1. Assumes document_id is unique
        within the repo's mode (the GSI1PK carries the mode when the repo is mode-scoped)."""
        from boto3.dynamodb.conditions import Key

        response = self.table.query(
            IndexName="GSI1",
            KeyConditionExpression=Key("GSI1PK").eq(self._gsi1pk(document_id)),
            Limit=1,
        )
        items = response.get("Items", [])
        if not items:
            return None
        return self._strip_keys(items[0])

    def list_by_index(self, partition_value: str, *, index: str, partition_attr: str,
                      tenant_id: str = "") -> list[dict[str, Any]]:
        """Every document under one partition of a secondary index, paged to the end.

        Generic on purpose: the index name and its key attribute are the caller's, so one entity needing
        an index does not put that entity's vocabulary into the class every entity shares.

        `tenant_id` filters the result rather than narrowing the query. The index's sort key is not
        assumed to be a tenant, and an index whose partition values are globally unique ids -- which is
        the case this exists for -- would gain nothing from narrowing but would quietly return nothing if
        the sort key were ever shaped differently.
        """
        from boto3.dynamodb.conditions import Key

        value = str(partition_value or "").strip()
        if not value:
            return []
        documents: list[dict[str, Any]] = []
        last_evaluated_key = None
        while True:
            request: dict[str, Any] = {
                "IndexName": index,
                "KeyConditionExpression": Key(partition_attr).eq(value),
            }
            if last_evaluated_key:
                request["ExclusiveStartKey"] = last_evaluated_key
            response = self.table.query(**request)
            documents.extend(self._strip_keys(item) for item in response.get("Items", []))
            last_evaluated_key = response.get("LastEvaluatedKey")
            if not last_evaluated_key:
                break
        if tenant_id:
            documents = [doc for doc in documents if str(doc.get("tenant_id") or "") == str(tenant_id)]
        return documents

    def put_if_absent(self, document: dict[str, Any]) -> bool:
        """`put`, but only if this document does not already exist. True when it was written.

        The idempotency primitive for events that arrive more than once. Stripe retries a webhook until it
        gets a 2xx and can deliver the same event twice on its own, so anything that COUNTS has to refuse
        the second copy at the database rather than trust the delivery.
        """
        tenant_id = str(document.get("tenant_id") or "").strip()
        document_id = str(document.get(self.id_field) or "").strip()
        if not tenant_id:
            raise RepositoryError("Document tenant_id is required.")
        if not document_id:
            raise RepositoryError(f"Document {self.id_field} is required.")

        if self.mode is not None:
            document = {**document, "stripe_mode": self.mode}
        item = {
            **document,
            **self._key(tenant_id, document_id),
            "GSI1PK": self._gsi1pk(document_id),
            "GSI1SK": f"TENANT#{tenant_id}",
        }
        try:
            self.table.put_item(
                Item=dynamo_safe(item),
                ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)",
            )
        except Exception as exc:  # noqa: BLE001 - boto raises a client error class we do not import here
            if type(exc).__name__ == "ConditionalCheckFailedException" or "ConditionalCheckFailed" in str(exc):
                return False
            raise
        return True

    def request_republish(self, tenant_id: str, document_id: str, *, now: int, drafts: bool = False) -> bool:
        """Ask for a published page to be rendered again, WITHOUT writing the page back.

        One attribute, and only while the page is still published. Re-putting the whole document to
        trigger a render is how a re-render wrote an older copy over a tenant's change, or put back a
        page its owner had just unpublished (plans/WEBINAR_SALES.md §7.3). The change reaches the
        publish stream as a MODIFY whose image IS the stored page, so the render guard lets it through.
        True when the request was recorded; False when the page is gone or no longer published.

        `drafts=True` also asks for a DRAFT page. A draft has no published artifact, but it has a
        stored preview, and the render of a draft writes that and nothing else (plans/WEBINAR_SALES.md
        §25.17). An archived page is never asked for, either way.
        """
        condition, values = "attribute_exists(PK) AND #s = :published", {":now": int(now), ":published": "published"}
        if drafts:
            condition = "attribute_exists(PK) AND #s IN (:published, :draft)"
            values[":draft"] = "draft"
        try:
            self.table.update_item(
                Key=self._key(tenant_id, document_id),
                UpdateExpression="SET #r = :now",
                ConditionExpression=condition,
                ExpressionAttributeNames={"#r": "republish_requested_at", "#s": "status"},
                ExpressionAttributeValues=values,
            )
        except Exception as exc:  # noqa: BLE001 - boto raises a client error class we do not import here
            if type(exc).__name__ == "ConditionalCheckFailedException" or "ConditionalCheckFailed" in str(exc):
                return False
            raise
        return True

    def put_if_fields_unchanged(self, document: dict[str, Any], *, fields: tuple[str, ...],
                                expected: dict[str, Any] | None) -> bool:
        """`put`, but only while the stored document still has the values that were read for `fields`.
        True when written.

        For a document that is saved whole by one writer while other writers change single attributes of
        it (`set_site_id`, `request_republish`). The whole-document writer copies those attributes from
        what it read; if one of them was changed between its read and its write, an unconditional `put`
        would put the old value back over the change, silently
        (`feedback_shared_document_read_modify_write`). Here the write is refused instead and the caller
        reads again. DynamoDB evaluates the condition and the write as one operation.

        `expected=None`: the document must not exist yet. Otherwise it must exist, each of `fields` named
        in `expected` must still equal the value given, and each of `fields` NOT named in `expected` must
        still be absent.
        """
        tenant_id = str(document.get("tenant_id") or "").strip()
        document_id = str(document.get(self.id_field) or "").strip()
        if not tenant_id:
            raise RepositoryError("Document tenant_id is required.")
        if not document_id:
            raise RepositoryError(f"Document {self.id_field} is required.")
        if self.mode is not None:
            document = {**document, "stripe_mode": self.mode}
        item = {
            **document,
            **self._key(tenant_id, document_id),
            "GSI1PK": self._gsi1pk(document_id),
            "GSI1SK": f"TENANT#{tenant_id}",
        }
        kwargs: dict[str, Any] = {"Item": dynamo_safe(item)}
        if expected is None:
            kwargs["ConditionExpression"] = "attribute_not_exists(PK)"
        else:
            clauses, names, values = ["attribute_exists(PK)"], {}, {}
            for index, field in enumerate(fields):
                names[f"#f{index}"] = field
                if field not in expected:
                    clauses.append(f"attribute_not_exists(#f{index})")
                elif expected[field] is None:
                    clauses.append(f"attribute_type(#f{index}, :null)")
                    values[":null"] = "NULL"
                else:
                    clauses.append(f"#f{index} = :v{index}")
                    values[f":v{index}"] = expected[field]
            kwargs["ConditionExpression"] = " AND ".join(clauses)
            if names:
                kwargs["ExpressionAttributeNames"] = names
            if values:
                kwargs["ExpressionAttributeValues"] = dynamo_safe(values)
        try:
            self.table.put_item(**kwargs)
        except Exception as exc:  # noqa: BLE001 - boto raises a client error class we do not import here
            if type(exc).__name__ == "ConditionalCheckFailedException" or "ConditionalCheckFailed" in str(exc):
                return False
            raise
        return True

    def put_if_revision(self, document: dict[str, Any], *, expected: int | None) -> bool:
        """`put`, but only while the stored document is still at revision `expected`. True when written.

        The optimistic-save primitive for a document an editor reads, changes and writes back while
        other things act on it: a save made from an older copy is refused instead of silently undoing
        what happened in between (plans/WEBINAR_SALES.md §5.3). `expected=None` means the document
        must not exist yet; 0 means it exists and was written before revisions were kept.
        """
        tenant_id = str(document.get("tenant_id") or "").strip()
        document_id = str(document.get(self.id_field) or "").strip()
        if not tenant_id:
            raise RepositoryError("Document tenant_id is required.")
        if not document_id:
            raise RepositoryError(f"Document {self.id_field} is required.")
        if self.mode is not None:
            document = {**document, "stripe_mode": self.mode}
        item = {
            **document,
            **self._key(tenant_id, document_id),
            "GSI1PK": self._gsi1pk(document_id),
            "GSI1SK": f"TENANT#{tenant_id}",
        }
        kwargs: dict[str, Any] = {"Item": dynamo_safe(item)}
        if expected is None:
            kwargs["ConditionExpression"] = "attribute_not_exists(PK)"
        elif int(expected) == 0:
            kwargs["ConditionExpression"] = "attribute_exists(PK) AND (attribute_not_exists(#r) OR #r = :r)"
        else:
            kwargs["ConditionExpression"] = "#r = :r"
        if expected is not None:
            kwargs["ExpressionAttributeNames"] = {"#r": "revision"}
            kwargs["ExpressionAttributeValues"] = {":r": int(expected)}
        try:
            self.table.put_item(**kwargs)
        except Exception as exc:  # noqa: BLE001 - boto raises a client error class we do not import here
            if type(exc).__name__ == "ConditionalCheckFailedException" or "ConditionalCheckFailed" in str(exc):
                return False
            raise
        return True

    def put_if_status(self, document: dict[str, Any], *, allowed: tuple[str, ...],
                      allow_absent: bool = False) -> bool:
        """`put`, but only while the stored document's `status` is one of `allowed`. True when written.

        The state-machine primitive for a document two requests can race on. A label purchase moves a
        shipment `draft` -> `purchasing` -> `purchased`, and the middle step is where money is spent: two
        simultaneous Buy clicks must not BOTH reach the carrier, and a hand-recorded shipment must not land
        on top of a bought label (plans/SHIPPING_MANAGEMENT.md §5.5, D3, D9). An unconditional `put` gives
        neither; this gives both, because DynamoDB evaluates the condition and the write as one operation.

        `allow_absent` additionally accepts a document that does not exist yet.
        """
        tenant_id = str(document.get("tenant_id") or "").strip()
        document_id = str(document.get(self.id_field) or "").strip()
        if not tenant_id:
            raise RepositoryError("Document tenant_id is required.")
        if not document_id:
            raise RepositoryError(f"Document {self.id_field} is required.")
        allowed = tuple(str(status) for status in allowed or ())
        if not allowed and not allow_absent:
            raise RepositoryError("put_if_status needs at least one allowed status.")
        if self.mode is not None:
            document = {**document, "stripe_mode": self.mode}
        item = {
            **document,
            **self._key(tenant_id, document_id),
            "GSI1PK": self._gsi1pk(document_id),
            "GSI1SK": f"TENANT#{tenant_id}",
        }
        values = {f":s{i}": status for i, status in enumerate(allowed)}
        clauses = []
        if allow_absent:
            clauses.append("attribute_not_exists(PK)")
        if allowed:
            clauses.append(f"#status IN ({', '.join(values)})")
        kwargs: dict[str, Any] = {"Item": dynamo_safe(item), "ConditionExpression": " OR ".join(clauses)}
        if allowed:
            kwargs["ExpressionAttributeNames"] = {"#status": "status"}
            kwargs["ExpressionAttributeValues"] = values
        try:
            self.table.put_item(**kwargs)
        except Exception as exc:  # noqa: BLE001 - boto raises a client error class we do not import here
            if type(exc).__name__ == "ConditionalCheckFailedException" or "ConditionalCheckFailed" in str(exc):
                return False
            raise
        return True

    def take_lease(self, tenant_id: str, document_id: str, *, field: str, owner: str, now: int,
                   until: int) -> bool:
        """Mark an existing document as being worked by `owner` until `until`. True when taken.

        One attribute, written only while nobody else holds it: absent, expired, or already this
        owner's. For work on a document that must not run twice at once and whose worker can die: the
        mark expires on its own, so a crashed worker cannot block the document (plans/WEBINAR_SALES.md
        §14.9). False when another worker holds it, or the document does not exist.
        """
        try:
            self.table.update_item(
                Key=self._key(tenant_id, document_id),
                UpdateExpression="SET #f = :lease",
                ConditionExpression="attribute_exists(PK) AND (attribute_not_exists(#f) OR #f.#u < :now "
                                    "OR #f.#o = :owner)",
                ExpressionAttributeNames={"#f": field, "#u": "until", "#o": "owner"},
                ExpressionAttributeValues={":lease": {"owner": str(owner), "until": int(until)},
                                           ":now": int(now), ":owner": str(owner)},
            )
        except Exception as exc:  # noqa: BLE001 - boto raises a client error class we do not import here
            if type(exc).__name__ == "ConditionalCheckFailedException" or "ConditionalCheckFailed" in str(exc):
                return False
            raise
        return True

    def put_if_lease(self, document: dict[str, Any], *, field: str, owner: str) -> bool:
        """`put`, but only while `owner` still holds the lease in `field`. True when written.

        The document is stored WITHOUT the lease, so the write that records the work also gives the
        lease back. A worker whose lease was lost -- it expired and another took it, or the document
        was saved again underneath it -- writes nothing, so a stale result never lands on a newer
        document (§15.1, "sync commits need the lease").
        """
        tenant_id = str(document.get("tenant_id") or "").strip()
        document_id = str(document.get(self.id_field) or "").strip()
        if not tenant_id:
            raise RepositoryError("Document tenant_id is required.")
        if not document_id:
            raise RepositoryError(f"Document {self.id_field} is required.")
        document = {key: value for key, value in document.items() if key != field}
        if self.mode is not None:
            document = {**document, "stripe_mode": self.mode}
        item = {
            **document,
            **self._key(tenant_id, document_id),
            "GSI1PK": self._gsi1pk(document_id),
            "GSI1SK": f"TENANT#{tenant_id}",
        }
        try:
            self.table.put_item(
                Item=dynamo_safe(item), ConditionExpression="#f.#o = :owner",
                ExpressionAttributeNames={"#f": field, "#o": "owner"},
                ExpressionAttributeValues={":owner": str(owner)},
            )
        except Exception as exc:  # noqa: BLE001 - boto raises a client error class we do not import here
            if type(exc).__name__ == "ConditionalCheckFailedException" or "ConditionalCheckFailed" in str(exc):
                return False
            raise
        return True

    def increment_counter(self, tenant_id: str, document_id: str, field: str, amount: int = 1) -> int | None:
        """Atomically add to a top-level numeric field and return its new value.

        A read-modify-write `put` loses increments whenever two orders land at once, which for a coupon's
        redemption cap means letting a 501st buyer through a limit of 500.
        """
        response = self.table.update_item(
            Key=self._key(tenant_id, document_id),
            UpdateExpression="ADD #field :amount",
            ExpressionAttributeNames={"#field": field},
            ExpressionAttributeValues={":amount": amount},
            ReturnValues="UPDATED_NEW",
        )
        updated = (response or {}).get("Attributes") or {}
        value = updated.get(field)
        return int(value) if value is not None else None

    def increment_view(self, tenant_id: str, document_id: str, page_id: str, amount: int = 1) -> None:
        """Atomically bump stats.views_by_page[page_id] by amount.

        Used by the experiment resolver on every running resolve, where a full read-modify-write
        put() would race under concurrent traffic. Assumes stats.views_by_page exists (the map is
        seeded when the document is created); ADD creates the per-page counter on first hit.
        """
        self.table.update_item(
            Key=self._key(tenant_id, document_id),
            UpdateExpression="ADD #stats.#views.#page :amount",
            ExpressionAttributeNames={"#stats": "stats", "#views": "views_by_page", "#page": page_id},
            ExpressionAttributeValues={":amount": amount},
        )

    def _strip_keys(self, item: dict[str, Any]) -> dict[str, Any]:
        return {
            key: value
            for key, value in item.items()
            if key not in {"PK", "SK", "GSI1PK", "GSI1SK"}
        }


def products_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("PRODUCTS_TABLE", ""),
        document_type="product",
        id_field="product_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def shipments_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("SHIPMENTS_TABLE", ""),
        document_type="shipment",
        id_field="shipment_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def offers_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("OFFERS_TABLE", ""),
        document_type="offer",
        id_field="offer_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def coupons_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("COUPONS_TABLE", ""),
        document_type="coupon",
        id_field="coupon_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def coupon_grants_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    """Per-recipient codes for a targeted coupon. `grant_id` is the CODE, so checkout reads one item by key
    instead of scanning a tenant's coupons (plans/COUPONS_COMPLETION.md C5)."""
    return DynamoDocumentRepository(
        os.environ.get("COUPON_GRANTS_TABLE", ""),
        document_type="coupon_grant",
        id_field="grant_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def coupon_redemptions_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    """One durable row per coupon actually redeemed (plans/COUPONS_COMPLETION.md, Option B slice 1).

    A LEDGER, not a counter. `redemption_id` is derived from the checkout session, so a replayed webhook
    writes the same id and is refused by `put_if_absent` instead of counting twice.
    """
    return DynamoDocumentRepository(
        os.environ.get("COUPON_REDEMPTIONS_TABLE", ""),
        document_type="coupon_redemption",
        id_field="redemption_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def pages_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("PAGES_TABLE", ""),
        document_type="page",
        id_field="page_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def sites_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("SITES_TABLE", ""),
        document_type="site",
        id_field="site_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


class SubdomainRegistry:
    """Global (cross-tenant) reservation of platform subdomains.

    A Site's platform hostname (`{label}.jbay.uk`) is a real routable address, so its label must be
    unique across ALL tenants, not just within one. This is enforced with sentinel items in the Sites
    table (PK=SUBDOMAIN#{label}, SK=RESERVATION) claimed via a conditional put: the first writer wins
    under concurrency. A reservation is never recycled — once a label points at a Site it keeps
    pointing there even after a rename, so previously-shared hosted URLs never resolve to someone else.
    """

    def __init__(self, table_name: str, *, table: Any | None = None):
        if not table_name:
            raise RepositoryError("Table name is required.")
        assert_jb_resource_name(table_name)
        self.table_name = table_name
        self._table = table

    @property
    def table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb").Table(self.table_name)
        return self._table

    @staticmethod
    def _key(label: str) -> dict[str, str]:
        return {"PK": f"SUBDOMAIN#{label}", "SK": "RESERVATION"}

    def owner_of(self, label: str) -> str | None:
        """Return the site_id that currently owns `label`, or None if the label is unreserved."""
        label = str(label or "").strip().lower()
        if not label:
            return None
        item = self.table.get_item(Key=self._key(label)).get("Item")
        return item.get("site_id") if item else None

    def reservation_of(self, label: str) -> dict[str, str] | None:
        """The full reservation (site_id + tenant_id) owning `label`, or None. Lets the availability check tell a
        tenant's OWN address (in their other mode) apart from a genuinely foreign one."""
        label = str(label or "").strip().lower()
        if not label:
            return None
        item = self.table.get_item(Key=self._key(label)).get("Item")
        if not item:
            return None
        return {"site_id": item.get("site_id") or "", "tenant_id": item.get("tenant_id") or ""}

    def release(self, label: str, *, site_id: str) -> bool:
        """Free `label`, but ONLY if `site_id` still owns it. True when it was freed.

        The guard is not paranoia. A site_id is preserved across Stripe modes, so a tenant's live Site and
        its test counterpart share one -- and each reserves its OWN label (`shop` and `shop-test`). The
        label is therefore the only thing that distinguishes them, and releasing "every reservation owned
        by this site_id" would hand back a live hostname when a test Site is deleted. Checked against real
        data: both reservations in prod carry the same site_id.

        The conditional delete also means a label reassigned to another Site since is never taken from it.

        **Deliberately narrow.** Retired usernames are kept forever on purpose -- a handle is an identity,
        and `record_hosting_history` says so: "the name is retired, not freed". Retired hostnames stay
        reserved too, because the tenant's own old links still point at them and freeing one would let a
        stranger receive that traffic. Only a Site's CURRENT platform subdomain is released here.
        """
        from botocore.exceptions import ClientError

        label = str(label or "").strip().lower()
        if not label or not site_id:
            return False
        try:
            self.table.delete_item(
                Key=self._key(label),
                ConditionExpression="#sid = :sid",
                ExpressionAttributeNames={"#sid": "site_id"},
                ExpressionAttributeValues={":sid": site_id},
            )
            return True
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise RepositoryError(str(exc)) from exc

    def reserve(self, label: str, *, site_id: str, tenant_id: str, now: int) -> bool:
        """Claim `label` for `site_id`. Return True on success, False if another Site already owns it.
        Idempotent: re-reserving a label this same Site already owns succeeds."""
        from botocore.exceptions import ClientError

        label = str(label or "").strip().lower()
        if not label:
            raise RepositoryError("Subdomain label is required.")
        if not site_id:
            raise RepositoryError("site_id is required to reserve a subdomain.")
        item = {
            **self._key(label),
            "document_type": "subdomain_reservation",
            "subdomain": label,
            "site_id": site_id,
            "tenant_id": tenant_id,
            "reserved_at": int(now),
        }
        try:
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK) OR #sid = :sid",
                ExpressionAttributeNames={"#sid": "site_id"},
                ExpressionAttributeValues={":sid": site_id},
            )
            return True
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise RepositoryError(str(exc)) from exc


def subdomain_registry(table: Any | None = None) -> SubdomainRegistry:
    return SubdomainRegistry(os.environ.get("SITES_TABLE", ""), table=table)


def calendar_connections_repository(table: Any | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("CALENDAR_CONNECTIONS_TABLE", ""),
        document_type="calendar_connection",
        id_field="connection_id",
        table=table,
    )


def oauth_states_repository(table: Any | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("CALENDAR_CONNECTIONS_TABLE", ""),
        document_type="oauth_state",
        id_field="state_id",
        table=table,
    )


class SimpleKeyRepository:
    def __init__(
        self,
        table_name: str,
        *,
        key_field: str,
        table: Any | None = None,
    ):
        if not table_name:
            raise RepositoryError("Table name is required.")
        assert_jb_resource_name(table_name)
        self.table_name = table_name
        self.key_field = key_field
        self._table = table

    @property
    def table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb").Table(self.table_name)
        return self._table

    def put(self, document: dict[str, Any]) -> dict[str, Any]:
        key_value = str(document.get(self.key_field) or "").strip()
        if not key_value:
            raise RepositoryError(f"Document {self.key_field} is required.")
        # Floats must become Decimal or boto3 raises "Float types are not supported" and the whole save
        # 500s. Every other repository here already does this; this one did not, and nothing noticed
        # because a shipping config only ever held strings and WHOLE numbers -- JSON `10` arrives as a
        # Python int. A box's empty_weight of 0.35 was the first fractional value one had ever carried.
        self.table.put_item(Item=dynamodb_safe_document(document))
        return document

    def get(self, key_value: str) -> dict[str, Any] | None:
        response = self.table.get_item(Key={self.key_field: key_value})
        return response.get("Item")

    def set_attribute(self, key_value: str, name: str, value: Any,
                      seed: dict[str, Any] | None = None) -> dict[str, Any]:
        """Write ONE top-level attribute, leaving every other attribute alone. Returns what was written.

        For a screen that owns one section of a document it does not own
        (`feedback_shared_document_read_modify_write`). `TenantConfig` is written whole by
        `PUT /config` from the Configuration screen; a SECOND screen doing load-mutate-put on the same
        document would restore its own stale copy of refund policies, legal links and page defaults over
        whatever the first one had just saved -- and the save would look like it worked, because the
        response is built from the copy in memory.

        **UPSERT, by design.** The config table starts empty and most tenants have never saved
        Configuration at all, so a conditional update would refuse the setting of the tenant most likely
        to be changing one. `seed` carries the identity fields a created row needs to be readable
        (`document_type`, `schema_version`), each applied with `if_not_exists` so an EXISTING document
        keeps its own -- a seed that overwrote them would quietly restamp a document's schema version on
        every unrelated save.
        """
        key_value = str(key_value or "").strip()
        name = str(name or "").strip()
        if not key_value:
            raise RepositoryError(f"Document {self.key_field} is required.")
        if not name:
            raise RepositoryError("An attribute name is required.")
        names = {"#a": name}
        values = {":v": dynamodb_safe_document(value)}
        clauses = ["#a = :v"]
        # THE KEY IS NEVER IN THE EXPRESSION. DynamoDB refuses it outright -- *"Cannot update attribute
        # tenant_id. This attribute is part of the key"* -- and `update_item` writes it from `Key=` on a
        # create anyway, so a caller naming it in `seed` is describing the row correctly and would be
        # punished for it. Dropped here rather than at each call site: a fake table records the
        # expression happily, so this only ever surfaces against the real one (found 2026-11-05, in dev).
        for index, field in enumerate(sorted(f for f in (seed or {}) if f != self.key_field)):
            token, placeholder = f"#s{index}", f":s{index}"
            names[token] = field
            values[placeholder] = dynamodb_safe_document((seed or {})[field])
            clauses.append(f"{token} = if_not_exists({token}, {placeholder})")
        self.table.update_item(
            Key={self.key_field: key_value},
            UpdateExpression="SET " + ", ".join(clauses),
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
        )
        return value

    def set_nested(self, key_value: str, container: str, member: str, value: Any, *,
                   container_exists: bool = False) -> bool:
        """Write ONE member of a map attribute, leaving the rest of the document alone.

        For the per-Site shipping override (plans/SHIPPING_PER_SITE.md §S4). The overrides live in a map
        on a document the whole account shares, so a read-modify-write from a Site's own screen would
        restore whatever it read a moment earlier over another Site's save -- two shipping screens open at
        once and one business silently loses its warehouse
        (`feedback_shared_document_read_modify_write`). Only `container.member` is touched.

        `value is None` REMOVES the member rather than storing an empty map, because "this Site states
        nothing" and "this Site states nothing in particular" must not be two different stored shapes that
        every reader then has to collapse.

        **The container is created by a SEPARATE update, not in the same expression.** DynamoDB refuses
        `SET #c = if_not_exists(#c, :empty), #c.#m = :v` outright -- *"Two document paths overlap with each
        other... path one: [sites], path two: [sites, <member>]"* -- so the obvious one-statement form is
        illegal. Found by running it against the real table; a fake that records the expression text
        accepts it happily.

        The extra call is skipped when the caller already knows the map exists (`container_exists`), which
        it does whenever it has just read the document. And it cannot lose a sibling even when it does run:
        `if_not_exists` writes only when the attribute is absent, and writes an empty map.

        Returns False when the document itself has gone, which is the caller's cue that there is nothing
        to override.
        """
        key_value = str(key_value or "").strip()
        member = str(member or "").strip()
        if not key_value or not container or not member:
            return False
        names = {"#c": container, "#m": member}
        try:
            if value is None:
                self.table.update_item(
                    Key={self.key_field: key_value},
                    UpdateExpression="REMOVE #c.#m",
                    ConditionExpression=f"attribute_exists({self.key_field})",
                    ExpressionAttributeNames=names,
                )
            else:
                if not container_exists:
                    # The map FIRST, in its own statement. A bare `SET #c.#m` on a document with no
                    # `sites` attribute fails with ValidationException -- a tenant's FIRST override would
                    # have 500'd -- and folding the two into one expression is what DynamoDB refuses as
                    # overlapping paths.
                    self.table.update_item(
                        Key={self.key_field: key_value},
                        UpdateExpression="SET #c = if_not_exists(#c, :empty)",
                        ConditionExpression=f"attribute_exists({self.key_field})",
                        ExpressionAttributeNames={"#c": container},
                        ExpressionAttributeValues={":empty": {}},
                    )
                self.table.update_item(
                    Key={self.key_field: key_value},
                    UpdateExpression="SET #c.#m = :v",
                    ConditionExpression=f"attribute_exists({self.key_field})",
                    ExpressionAttributeNames=names,
                    ExpressionAttributeValues={":v": dynamodb_safe_document(value)},
                )
        except Exception as exc:  # noqa: BLE001 - a conditional failure means "no such document"
            if "ConditionalCheckFailed" in type(exc).__name__ or "ConditionalCheckFailed" in str(exc):
                return False
            raise
        return True


class AiUsageRepository:
    """The per-tenant AI generation counter (PK=`tenant_id`, SK=`period`).

    Increments with DynamoDB's atomic ADD rather than get-then-put, and that is the whole reason this
    is its own class instead of `SimpleKeyRepository`. A read-modify-write counter loses increments
    under concurrency, and a quota that undercounts is not a quota -- under the platform-paid Bedrock
    path it is our money that leaks. The write returns the NEW value so the caller can enforce on the
    number it just created rather than one it read a moment ago.

    A period rolls over by not existing: absent row means zero used. Rows carry a TTL so spent periods
    expire on their own instead of accumulating forever.
    """

    def __init__(self, table_name: str, *, table: Any | None = None):
        if not table_name:
            raise RepositoryError("AI usage table name is required.")
        assert_jb_resource_name(table_name)
        self.table_name = table_name
        self._table = table

    @property
    def table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb").Table(self.table_name)
        return self._table

    def used(self, tenant_id: str, period: str) -> int:
        item = (self.table.get_item(Key={"tenant_id": str(tenant_id), "period": str(period)})
                or {}).get("Item") or {}
        return int(item.get("used") or 0)

    def consume(self, tenant_id: str, period: str, *, at: int, expires_at: int = 0, by: int = 1) -> int:
        """Count one generation and return the running total AFTER it."""
        response = self.table.update_item(
            Key={"tenant_id": str(tenant_id), "period": str(period)},
            UpdateExpression="ADD #used :by SET updated_at = :at, expires_at = :exp",
            ExpressionAttributeNames={"#used": "used"},
            ExpressionAttributeValues={":by": int(by), ":at": int(at),
                                       ":exp": int(expires_at or (int(at) + 90 * 24 * 3600))},
            ReturnValues="UPDATED_NEW",
        )
        return int((response.get("Attributes") or {}).get("used") or 0)

    def consume_if_available(self, tenant_id: str, period: str, *, allowance: int, at: int,
                             expires_at: int = 0, by: int = 1) -> dict[str, Any]:
        """Take a slot ONLY if the allowance still has room. The check and the increment are ONE write.

        `consume()` returning the new total is not enough on its own, and the handler that used it proved
        why: it read `used`, decided on that read, then incremented. Two requests at `used=2` of an
        allowance of 3 both passed the decision and both incremented, producing four generations from a
        three-generation allowance -- under a comment asserting that could not happen. Any check that is a
        separate round trip from the increment has that window; the only fix is to put the condition in the
        write, which is what DynamoDB's ConditionExpression is for.

        Returns `{"allowed": bool, "used": int}`. On refusal `used` is the count that was already there,
        and NOTHING was written -- the slot is not taken and then handed back, because a failed conditional
        update does not apply.

        A negative allowance means UNLIMITED (the `exempt` tenants), which is why it cannot simply be fed
        to the comparison: `used < -1` is false for every row, so an exempt tenant would be refused on their
        first generation.
        """
        ceiling = int(allowance)
        step = int(by)
        if ceiling == 0 or (0 < ceiling < step):
            # No allowance at all, or a step bigger than the whole allowance. Refuse without writing, and
            # WITHOUT the condition below, whose attribute_not_exists branch would otherwise let a fresh
            # row through on an allowance of zero.
            return {"allowed": False, "used": self.used(tenant_id, period)}

        values: dict[str, Any] = {":by": step, ":at": int(at),
                                  ":exp": int(expires_at or (int(at) + 90 * 24 * 3600))}
        kwargs: dict[str, Any] = {
            "Key": {"tenant_id": str(tenant_id), "period": str(period)},
            "UpdateExpression": "ADD #used :by SET updated_at = :at, expires_at = :exp",
            "ExpressionAttributeNames": {"#used": "used"},
            "ReturnValues": "UPDATED_NEW",
        }
        if ceiling > 0:
            # Post-increment must land within the allowance, so pre-increment must be at or below
            # allowance - by. The absent-row branch is the first generation of a period.
            values[":ceiling"] = ceiling - step
            kwargs["ConditionExpression"] = "attribute_not_exists(#used) OR #used <= :ceiling"
        kwargs["ExpressionAttributeValues"] = values

        try:
            response = self.table.update_item(**kwargs)
        except Exception as exc:  # noqa: BLE001 - a refusal is expected traffic, not a fault
            if type(exc).__name__ == "ConditionalCheckFailedException" or "ConditionalCheckFailed" in str(exc):
                return {"allowed": False, "used": self.used(tenant_id, period)}
            raise
        return {"allowed": True, "used": int((response.get("Attributes") or {}).get("used") or 0)}

    def add_cost(self, tenant_id: str, period: str, *, micros: int, at: int, expires_at: int = 0) -> int:
        """Accumulate spend on a usage row. Returns the running total in micro-dollars.

        Integer micros, never a float: DynamoDB `ADD` on floats accumulates rounding error, and
        Decimal-from-DynamoDB has already cost this repo a production bug. Separate from `consume` because
        cost is only known AFTER the call returns, while the slot is spent before it.
        """
        response = self.table.update_item(
            Key={"tenant_id": str(tenant_id), "period": str(period)},
            UpdateExpression="ADD cost_micros :c SET updated_at = :at, expires_at = :exp",
            ExpressionAttributeValues={":c": int(micros), ":at": int(at),
                                       ":exp": int(expires_at or (int(at) + 400 * 24 * 3600))},
            ReturnValues="UPDATED_NEW",
        )
        return int((response.get("Attributes") or {}).get("cost_micros") or 0)

    def cost(self, tenant_id: str, period: str) -> int:
        item = (self.table.get_item(Key={"tenant_id": str(tenant_id), "period": str(period)})
                or {}).get("Item") or {}
        try:
            return int(item.get("cost_micros") or 0)
        except (TypeError, ValueError):
            return 0

    def release(self, tenant_id: str, period: str, *, at: int) -> int:
        """Give a generation back when it never happened.

        The count is taken BEFORE the call, so the tenant is not billed for our outage: a provider
        error or an unusable answer refunds the slot. A completed generation is never released, even
        if the tenant dislikes the page.
        """
        response = self.table.update_item(
            Key={"tenant_id": str(tenant_id), "period": str(period)},
            UpdateExpression="ADD #used :neg SET updated_at = :at",
            ConditionExpression="attribute_exists(tenant_id) AND #used > :zero",
            ExpressionAttributeNames={"#used": "used"},
            ExpressionAttributeValues={":neg": -1, ":at": int(at), ":zero": 0},
            ReturnValues="UPDATED_NEW",
        )
        return int((response.get("Attributes") or {}).get("used") or 0)


class AiGenerationEventsRepository:
    """The permanent AI ledger (PK=`tenant_id`, SK=`event_key` = zero-padded epoch + generation id).

    No TTL, and the table has no TTL attribute configured either -- deliberately, so enabling one is a visible
    decision rather than a default someone copies from the tables beside it. The rule (author, 2026-09-29): if
    deleting a record would lose evidence of what Junior Bay charged, generated, or authorized, it does not
    belong in an expiring operational table.

    Time-first sort key because `new_id` is random: "this tenant's generations in October" is a range query on
    the key rather than a scan or a secondary index.
    """

    def __init__(self, table_name: str, *, table: Any | None = None):
        if not table_name:
            raise RepositoryError("AI generation events table name is required.")
        assert_jb_resource_name(table_name)
        self.table_name = table_name
        self._table = table

    @property
    def table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb").Table(self.table_name)
        return self._table

    def put(self, event: dict[str, Any]) -> dict[str, Any]:
        if not event.get("tenant_id") or not event.get("event_key"):
            raise RepositoryError("A generation event needs a tenant_id and an event_key.")
        self.table.put_item(Item=event)
        return event

    def complete(self, tenant_id: str, event_key: str, patch: dict[str, Any]) -> None:
        """Merge the outcome onto an existing event.

        Best-effort by contract: the caller is on the generation path and an unwritable ledger row must never
        fail a generation the tenant has already paid a slot for. A missing outcome is visible in the data --
        the row stays `started` -- which is a better failure than a 500 after the money was spent.
        """
        if not patch:
            return
        names = {f"#f{i}": key for i, key in enumerate(patch)}
        values = {f":v{i}": value for i, value in enumerate(patch.values())}
        expression = "SET " + ", ".join(f"{n} = :v{i}" for i, n in enumerate(names))
        self.table.update_item(
            Key={"tenant_id": str(tenant_id), "event_key": str(event_key)},
            UpdateExpression=expression,
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
        )

    def for_tenant(self, tenant_id: str, *, since: int = 0, until: int = 0, limit: int = 100) -> list:
        """A tenant's generations, newest first, optionally within a window."""
        from boto3.dynamodb.conditions import Key

        condition = Key("tenant_id").eq(str(tenant_id))
        if since or until:
            low = f"{int(since or 0):010d}#"
            high = f"{int(until or 9_999_999_999):010d}#~"
            condition = condition & Key("event_key").between(low, high)
        response = self.table.query(
            KeyConditionExpression=condition, ScanIndexForward=False, Limit=int(limit))
        return list(response.get("Items") or [])


class JobsRepository:
    """Background jobs (PK=`tenant_id`, SK=`job_id`).

    Not AI-specific, and never really was -- the name was. Any work too slow for the request path lands
    here: a generation, a test-data wipe, whatever comes next. `job_type` says which, so one reaper and
    one polling endpoint serve all of them rather than each new job growing its own rail.

    Plain attribute keys rather than `DynamoDocumentRepository`'s PK/SK, matching `AiUsageRepository`
    beside it: these two tables are operational records, not tenant documents, and neither needs the
    mode-scoping or GSI machinery that the document repository exists to provide. Not mode-scoped for
    the same reason -- a job is a unit of WORK, and the mode it generates in is a field on it.
    """

    def __init__(self, table_name: str, *, table: Any | None = None):
        if not table_name:
            raise RepositoryError("Jobs table name is required.")
        assert_jb_resource_name(table_name)
        self.table_name = table_name
        self._table = table

    @property
    def table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb").Table(self.table_name)
        return self._table

    def put(self, document: dict[str, Any]) -> dict[str, Any]:
        for field in ("tenant_id", "job_id"):
            if not str(document.get(field) or "").strip():
                raise RepositoryError(f"Job {field} is required.")
        self.table.put_item(Item=dynamodb_safe_document(document))
        return document

    def get(self, tenant_id: str, job_id: str, *, consistent: bool = False) -> dict[str, Any] | None:
        options = {"ConsistentRead": True} if consistent else {}
        response = self.table.get_item(Key={"tenant_id": str(tenant_id), "job_id": str(job_id)}, **options)
        return response.get("Item")

    def page_for_tenant(self, tenant_id, *, limit, cursor="", prefix="", legacy_type=""):
        from boto3.dynamodb.conditions import Attr, Key

        key = Key("tenant_id").eq(tenant_id)
        if prefix:
            key &= Key("job_id").begins_with(prefix)
        if legacy_type:
            # The original owner keys are UUIDs. Gallery records sort outside this range.
            key &= Key("job_id").between("0", "g")
        options = {"KeyConditionExpression": key, "Limit": limit, "ScanIndexForward": False,
                   "ConsistentRead": True}
        if cursor:
            options["ExclusiveStartKey"] = {"tenant_id": tenant_id, "job_id": cursor}
        if legacy_type:
            options["FilterExpression"] = Attr("document_type").eq(legacy_type) & Attr("video_created_at").not_exists()
        response = self.table.query(**options)
        return response.get("Items", []), (response.get("LastEvaluatedKey") or {}).get("job_id", "")

    def put_if_current(self, document, *, field, expected):
        """Write a projection without replacing a newer value from a concurrent request."""
        from boto3.dynamodb.conditions import Attr
        from botocore.exceptions import ClientError

        condition = Attr("job_id").not_exists()
        if expected is not None:
            condition |= Attr(field).eq(expected)
        try:
            self.table.put_item(Item=dynamodb_safe_document(document), ConditionExpression=condition)
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise

    def unfinished(self, limit: int = 200, *, document_type: str | None = None) -> list[dict[str, Any]]:
        """Jobs that have not reached a terminal state, across all tenants.

        `document_type` is NOT optional in practice: this table holds every kind of background job, and a
        reaper that claims all of them will apply one kind's compensation to another's -- the generation
        reaper refunds an AI allowance, which a test-data wipe never spent. Each reaper asks for its own.

        A SCAN, deliberately and with a cap. The alternative is a GSI on status, and this runs once
        every five minutes over a table whose rows expire after a week -- an index would cost more to
        carry than the scan costs to run. If that stops being true the scan will be slow before it is
        wrong, which is the safer way round.
        """
        expression = "#s IN (:queued, :running)"
        names = {"#s": "status"}
        values = {":queued": "queued", ":running": "running"}
        if document_type:
            expression += " AND #d = :d"
            names["#d"] = "document_type"
            values[":d"] = str(document_type)
        response = self.table.scan(
            FilterExpression=expression,
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
            Limit=int(limit),
        )
        return list(response.get("Items") or [])


class StripeKeysRepository:
    """A tenant's Stripe keys for BOTH modes, isolated in ONE per-deployment table (Stripe-mode decoupling,
    plans/STRIPE_MODE_DECOUPLING.md). Mode is part of the composite key (PK=`tenant_id`, SK=`mode`) — NOT a
    second physical table — so a deployment holds a tenant's test AND live keys side by side. `mode` is stamped
    onto every write and required on every read; anything not explicitly "live" is treated as "test" (fail-safe)."""

    def __init__(
        self,
        table_name: str,
        *,
        key_field: str = "tenant_id",
        mode_field: str = "mode",
        table: Any | None = None,
    ):
        if not table_name:
            raise RepositoryError("Stripe keys table name is required.")
        assert_jb_resource_name(table_name)
        self.table_name = table_name
        self.key_field = key_field
        self.mode_field = mode_field
        self._table = table

    @property
    def table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb").Table(self.table_name)
        return self._table

    @staticmethod
    def _mode(value: Any) -> str:
        return "live" if str(value or "").strip().lower() == "live" else "test"

    def _key(self, key_value: str, mode: str) -> dict[str, str]:
        return {self.key_field: key_value, self.mode_field: self._mode(mode)}

    def put(self, document: dict[str, Any]) -> dict[str, Any]:
        key_value = str(document.get(self.key_field) or "").strip()
        if not key_value:
            raise RepositoryError(f"Document {self.key_field} is required.")
        document = {**document, self.mode_field: self._mode(document.get(self.mode_field))}
        self.table.put_item(Item=document)
        return document

    def get(self, key_value: str, mode: str = "test") -> dict[str, Any] | None:
        response = self.table.get_item(Key=self._key(key_value, mode))
        return response.get("Item")

    def connected(self, mode: str) -> list[dict[str, Any]]:
        """Every tenant with a Connect account in this mode.

        The orphan-charge sweep needs to ask Stripe what it charged, and charges live on the CONNECTED
        account — so it has to enumerate who is connected. An orders scan cannot do that: a tenant whose
        every sale went missing would have no orders to be found by, which is precisely the case the
        sweep exists for.

        Paginated, because a scan returns one page and a sweep that silently saw the first 1MB of tenants
        would under-report missing money — the one failure this whole pass is meant to prevent.
        """
        from boto3.dynamodb.conditions import Attr

        request: dict[str, Any] = {
            "FilterExpression": Attr(self.mode_field).eq(self._mode(mode)) & Attr("connect_account_id").exists(),
        }
        rows: list[dict[str, Any]] = []
        while True:
            response = self.table.scan(**request)
            rows.extend(response.get("Items", []))
            last = response.get("LastEvaluatedKey")
            if not last:
                return rows
            request["ExclusiveStartKey"] = last

    def find_by_connect_account_id(self, account_id: str, mode: str = "test") -> dict[str, Any] | None:
        account_id = str(account_id or "").strip()
        if not account_id:
            return None

        from boto3.dynamodb.conditions import Attr

        request: dict[str, Any] = {
            "FilterExpression": Attr("connect_account_id").eq(account_id) & Attr(self.mode_field).eq(self._mode(mode)),
        }

        while True:
            response = self.table.scan(**request)
            items = response.get("Items", [])
            if items:
                return items[0]

            last_evaluated_key = response.get("LastEvaluatedKey")
            if not last_evaluated_key:
                return None

            request["ExclusiveStartKey"] = last_evaluated_key


class AppConfigRepository:
    def __init__(self, table_name: str, *, table: Any | None = None):
        if not table_name:
            raise RepositoryError("Table name is required.")
        assert_jb_resource_name(table_name)
        self.table_name = table_name
        self._table = table

    @property
    def table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb").Table(self.table_name)
        return self._table

    def put(self, document: dict[str, Any]) -> dict[str, Any]:
        config_key = str(document.get("config_key") or "").strip()
        environment = str(document.get("environment") or "").strip()
        if not config_key:
            raise RepositoryError("Document config_key is required.")
        if not environment:
            raise RepositoryError("Document environment is required.")
        self.table.put_item(Item=dynamodb_safe_document(document))
        return document

    def get(self, config_key: str, environment: str) -> dict[str, Any] | None:
        response = self.table.get_item(Key={"config_key": config_key, "environment": environment})
        return response.get("Item")


def app_config_repository(table: Any | None = None) -> AppConfigRepository:
    return AppConfigRepository(
        os.environ.get("APP_CONFIG_TABLE", ""),
        table=table,
    )


def dynamodb_safe_document(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, list):
        return [dynamodb_safe_document(item) for item in value]
    if isinstance(value, dict):
        return {key: dynamodb_safe_document(item) for key, item in value.items()}
    return value


# THE TENANT+MODE PARTITION, shared by every table whose sort key is a real business identifier.
#
# The document family (products, pages, offers...) puts mode in its SORT key, because that key is already
# synthetic -- `PRODUCT#live#id`. Orders cannot: their sort key IS `order_id`, a value written into Stripe
# PaymentIntent metadata and used as the partition key of two GSIs. Prefixing it would leak the mode into
# an identifier that travels to Stripe and joins three tables.
#
# So the mode goes in the PARTITION instead. `tenant_id` and `order_id` stay ordinary document fields --
# stripped of nothing, readable by everything -- while the keys DynamoDB sorts on are synthetic and
# carried alongside. Three things follow:
#
#   - `list_for_tenant` becomes a key condition rather than a FilterExpression, so DynamoDB reads only the
#     rows of that mode instead of reading everything and charging for what it discards;
#   - a GSI partitioned on this key is mode-scoped for free;
#   - a read without a mode cannot silently return test money alongside real money, because there is no
#     key that spans both.
#
# plans/STRIPE_MODE_STORAGE.md.
KEY_PARTITION = "PK"
KEY_SORT = "SK"


def tenant_mode_pk(tenant_id: str, mode: str) -> str:
    return f"TENANT#{str(tenant_id or '').strip()}#{normalize_stripe_mode(mode)}"


def tenant_shared_pk(tenant_id: str) -> str:
    """The partition of a table that is NOT mode-partitioned (events, leads). It spans both sets of books,
    so whoever uses it must put the mode somewhere else and prove it: the sitting store does, in the sort
    key, and refuses a key without one. Spelled here so that this module stays the only place a tenant
    key is built (tests/test_mode_scope_census.py)."""
    return f"TENANT#{str(tenant_id or '').strip()}"


def with_tenant_mode_keys(document: dict[str, Any], *, tenant_id: str, document_id: str,
                          mode: str) -> dict[str, Any]:
    """The document plus its synthetic keys and its mode stamp."""
    return {**document,
            KEY_PARTITION: tenant_mode_pk(tenant_id, mode),
            KEY_SORT: str(document_id),
            "stripe_mode": normalize_stripe_mode(mode)}


def without_keys(item: dict[str, Any] | None) -> dict[str, Any] | None:
    """A stored item as the application sees it: synthetic keys removed, document fields untouched."""
    if item is None:
        return None
    return {k: v for k, v in item.items() if k not in (KEY_PARTITION, KEY_SORT)}


class TenantRangeRepository:
    def __init__(
        self,
        table_name: str,
        *,
        id_field: str,
        table: Any | None = None,
        mode: str | None = None,
    ):
        if not table_name:
            raise RepositoryError("Table name is required.")
        assert_jb_resource_name(table_name)
        self.table_name = table_name
        self.id_field = id_field
        self._table = table
        # Mode lives in the PARTITION key (see `tenant_mode_pk`), not in a filter. It was a filtered
        # attribute until 2026-10-07: every read fetched both modes' rows and discarded one half AFTER
        # being charged for it, which is cost that scales with the rows thrown away.
        #
        # Refused when absent, for the same reason the key-scoped repositories refuse it -- but the failure
        # here is worse. An unfiltered read does not miss quietly, it returns test money ALONGSIDE real
        # money, which is how a tenant's revenue total silently includes transactions that never happened.
        if mode is None:
            raise RepositoryError(
                f"'{id_field}' documents are Stripe-mode-scoped; pass mode='test' or mode='live'. "
                "Omitting it returns test and live rows together.")
        self.mode = normalize_stripe_mode(mode) if mode is not None else None

    @property
    def table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb").Table(self.table_name)
        return self._table

    def put(self, document: dict[str, Any]) -> dict[str, Any]:
        tenant_id = str(document.get("tenant_id") or "").strip()
        document_id = str(document.get(self.id_field) or "").strip()
        if not tenant_id:
            raise RepositoryError("Document tenant_id is required.")
        if not document_id:
            raise RepositoryError(f"Document {self.id_field} is required.")
        stored = with_tenant_mode_keys(document, tenant_id=tenant_id, document_id=document_id,
                                       mode=self.mode)
        self.table.put_item(Item=stored)
        return without_keys(stored)

    def get(self, tenant_id: str, document_id: str) -> dict[str, Any] | None:
        response = self.table.get_item(Key={
            KEY_PARTITION: tenant_mode_pk(tenant_id, self.mode), KEY_SORT: str(document_id)})
        return without_keys(response.get("Item"))

    def list_for_tenant(self, tenant_id: str) -> list[dict[str, Any]]:
        from boto3.dynamodb.conditions import Key

        items = _query_all_pages(self.table, KeyConditionExpression=Key(KEY_PARTITION).eq(
            tenant_mode_pk(tenant_id, self.mode)))
        return [without_keys(item) for item in items]

    def scan_type(self) -> list[dict[str, Any]]:
        """Cross-tenant scan of every document in this table, in this repo's mode. For periodic sweeps
        only -- it reads the whole table, and a request path must never call it.

        A FilterExpression, not a key condition -- and correctly so: this spans tenants, so there is no
        single partition to seek to. `list_for_tenant` gets the cheap path; a cross-tenant sweep cannot.

        The filter is NOT optional, and the constructor already refuses a repo without a mode: an
        unfiltered scan does not fail quietly, it returns test money alongside real money. Same reasoning
        as `list_for_tenant`, and more important on a sweep, which writes."""
        from boto3.dynamodb.conditions import Attr

        items: list[dict[str, Any]] = []
        request: dict[str, Any] = {"FilterExpression": Attr("stripe_mode").eq(self.mode)}
        while True:
            response = self.table.scan(**request)
            items.extend(response.get("Items", []))
            last_evaluated_key = response.get("LastEvaluatedKey")
            if not last_evaluated_key:
                break
            request["ExclusiveStartKey"] = last_evaluated_key
        return [without_keys(item) for item in items]

    def find_by_payment_intent(self, payment_intent_id: str) -> dict[str, Any] | None:
        """Resolve an order from a Stripe PaymentIntent via the PaymentIntentIndex GSI."""
        from boto3.dynamodb.conditions import Key

        if not payment_intent_id:
            return None
        response = self.table.query(
            IndexName="PaymentIntentIndex",
            KeyConditionExpression=Key("payment_intent_id").eq(payment_intent_id),
            Limit=1,
        )
        items = response.get("Items", [])
        if not items:
            return None
        # PaymentIntentIndex is KEYS_ONLY, so the query returns the base-table keys and nothing else: the
        # row itself still has to be fetched. This was invisible until the mode retrofit, because the old
        # keys WERE `tenant_id` + `order_id` -- a keys-only projection happened to carry everything a
        # caller needed to identify the order. Now the keys are PK/SK and stripping them leaves a stub
        # with neither, so `orders_repo.put` on the result raised "Document tenant_id is required" and a
        # live refund never reached the ledger.
        stub = items[0]
        if KEY_PARTITION not in stub or KEY_SORT not in stub:
            return without_keys(stub)  # a projection that already carries the document
        found = self.table.get_item(Key={KEY_PARTITION: stub[KEY_PARTITION], KEY_SORT: stub[KEY_SORT]})
        item = found.get("Item")
        # The keys are stripped either way, so a caller cannot tell which read path an order arrived by.
        return without_keys(item) if item else None


class RefundsRepository:
    """Immutable refunds ledger, partitioned by tenant AND mode, with GSIs to dedupe by
    stripe_refund_id and list by order_id.

    It took no mode at all until 2026-10-07 -- the same gap as the ledger's, one table over, latent only
    because the table was empty. A refund is money moving back; mixing test and live refunds is the same
    error as mixing test and live sales, and it would have surfaced the first time anyone refunded a live
    order.
    """

    def __init__(self, table_name: str, *, table: Any | None = None, mode: str | None = None):
        if not table_name:
            raise RepositoryError("Table name is required.")
        assert_jb_resource_name(table_name)
        self.table_name = table_name
        self._table = table
        if mode is None:
            raise RepositoryError(
                "Refunds are Stripe-mode-scoped; pass mode='test' or mode='live'. "
                "Omitting it would mix test refunds with real ones.")
        self.mode = normalize_stripe_mode(mode)

    @property
    def table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb").Table(self.table_name)
        return self._table

    def put(self, document: dict[str, Any]) -> dict[str, Any]:
        tenant_id = str(document.get("tenant_id") or "").strip()
        refund_id = str(document.get("refund_id") or "").strip()
        if not tenant_id:
            raise RepositoryError("Refund tenant_id is required.")
        if not refund_id:
            raise RepositoryError("Refund refund_id is required.")
        stored = with_tenant_mode_keys(dynamodb_safe_document(document), tenant_id=tenant_id,
                                       document_id=refund_id, mode=self.mode)
        self.table.put_item(Item=stored)
        return without_keys(stored)

    def get(self, tenant_id: str, refund_id: str) -> dict[str, Any] | None:
        response = self.table.get_item(Key={
            KEY_PARTITION: tenant_mode_pk(tenant_id, self.mode), KEY_SORT: str(refund_id)})
        return without_keys(response.get("Item"))

    def list_for_order(self, order_id: str) -> list[dict[str, Any]]:
        from boto3.dynamodb.conditions import Key

        # Order ids carry no mode, so this GSI spans both and the filter stays here.
        items = [without_keys(item) for item in _query_all_pages(
            self.table, IndexName="OrderIndex", KeyConditionExpression=Key("order_id").eq(order_id))
            if normalize_stripe_mode(item.get("stripe_mode")) == self.mode]
        items.sort(key=lambda item: int(item.get("created_at") or 0))
        return items

    def find_by_stripe_refund(self, stripe_refund_id: str) -> dict[str, Any] | None:
        from boto3.dynamodb.conditions import Key

        if not stripe_refund_id:
            return None
        response = self.table.query(
            IndexName="StripeRefundIndex",
            KeyConditionExpression=Key("stripe_refund_id").eq(stripe_refund_id),
            Limit=1,
        )
        items = response.get("Items", [])
        # A Stripe refund id is globally unique AND mode-implicit -- a live refund id cannot collide with
        # a test one -- so a hit here needs no filter. Keys are still stripped.
        return without_keys(items[0]) if items else None


def refunds_repository(table: Any | None = None, *, mode: str | None = None) -> RefundsRepository:
    return RefundsRepository(os.environ.get("REFUNDS_TABLE", ""), table=table, mode=mode)


class LedgerRepository:
    """Append-only transaction ledger keyed (tenant_id, entry_id), with an OrderIndex GSI to
    list every financial movement for an order. Entry ids are deterministic per financial
    effect (e.g. le_sale_<payment_intent>), so a duplicate append overwrites the same row —
    idempotent by primary key."""

    def __init__(self, table_name: str, *, table: Any | None = None, mode: str | None = None):
        if not table_name:
            raise RepositoryError("Table name is required.")
        assert_jb_resource_name(table_name)
        self.table_name = table_name
        self._table = table
        # Mode is in the PARTITION key now, and the stamp is `stripe_mode` -- the same name every other
        # repository writes. It used to be a client-side filter on a field called `mode`, which is the
        # drift that hid a live upsell recording itself as test money (plans/STRIPE_MODE_STORAGE.md §3).
        #
        # Still refused when absent: one endpoint serves both modes by design, so the isolation that
        # design depends on has to be enforced on the READ, and a confident wrong total is worse than an
        # error.
        if mode is None:
            raise RepositoryError(
                "Ledger entries are Stripe-mode-scoped; pass mode='test' or mode='live'. "
                "Omitting it would add test money to real money.")
        self.mode = normalize_stripe_mode(mode)

    @property
    def table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb").Table(self.table_name)
        return self._table

    def append(self, document: dict[str, Any]) -> dict[str, Any]:
        tenant_id = str(document.get("tenant_id") or "").strip()
        entry_id = str(document.get("entry_id") or "").strip()
        if not tenant_id:
            raise RepositoryError("Ledger entry tenant_id is required.")
        if not entry_id:
            raise RepositoryError("Ledger entry entry_id is required.")
        stored = with_tenant_mode_keys(dynamodb_safe_document(document), tenant_id=tenant_id,
                                       document_id=entry_id, mode=self.mode)
        self.table.put_item(Item=stored)
        return without_keys(stored)

    def get(self, tenant_id: str, entry_id: str) -> dict[str, Any] | None:
        response = self.table.get_item(Key={
            KEY_PARTITION: tenant_mode_pk(tenant_id, self.mode), KEY_SORT: str(entry_id)})
        return without_keys(response.get("Item"))

    def list_for_tenant(self, tenant_id: str) -> list[dict[str, Any]]:
        from boto3.dynamodb.conditions import Key

        items = [without_keys(item) for item in _query_all_pages(
            self.table, KeyConditionExpression=Key(KEY_PARTITION).eq(
                tenant_mode_pk(tenant_id, self.mode)))]
        items.sort(key=lambda item: int(item.get("occurred_at") or item.get("created_at") or 0))
        return items

    def list_for_order(self, order_id: str) -> list[dict[str, Any]]:
        from boto3.dynamodb.conditions import Key

        # Order ids are globally unique and carry no mode, so this GSI spans both -- the filter stays
        # here, on the one read that cannot be a partitioned key condition.
        items = [without_keys(item) for item in _query_all_pages(
            self.table, IndexName="OrderIndex", KeyConditionExpression=Key("order_id").eq(order_id))
            if normalize_stripe_mode(item.get("stripe_mode") or item.get("mode")) == self.mode]
        items.sort(key=lambda item: int(item.get("occurred_at") or item.get("created_at") or 0))
        return items


def ledger_repository(table: Any | None = None, *, mode: str | None = None) -> LedgerRepository:
    return LedgerRepository(os.environ.get("LEDGER_TABLE", ""), table=table, mode=mode)


class SlotLockRepository:
    """Atomic slot holds (in the services table) that prevent double-booking. A claim is a
    conditional put keyed by (tenant, fulfiller, slot_start); it succeeds only if no live lock
    exists — an expired lock (hold_expires_at < now) may be reclaimed. DynamoDB TTL on
    hold_expires_at eventually sweeps abandoned holds."""

    def __init__(self, table_name: str, *, table: Any | None = None):
        if not table_name:
            raise RepositoryError("Table name is required.")
        assert_jb_resource_name(table_name)
        self.table_name = table_name
        self._table = table

    @property
    def table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb").Table(self.table_name)
        return self._table

    def _key(self, tenant_id: str, fulfiller_id: str | None, slot_start: str) -> dict[str, str]:
        return {"PK": f"TENANT#{tenant_id}", "SK": f"SLOTLOCK#{fulfiller_id or 'any'}#{slot_start}"}

    def claim(self, tenant_id: str, fulfiller_id: str | None, slot_start: str, *, appointment_id: str, hold_expires_at: int, now: int) -> bool:
        """Return True if the slot was claimed, False if it is already held by a live lock."""
        from botocore.exceptions import ClientError

        item = {
            **self._key(tenant_id, fulfiller_id, slot_start),
            "tenant_id": tenant_id,
            "document_type": "slot_lock",
            "fulfiller_id": fulfiller_id or "",
            "slot_start": slot_start,
            "appointment_id": appointment_id,
            "hold_expires_at": int(hold_expires_at),
        }
        try:
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(SK) OR #hold < :now",
                ExpressionAttributeNames={"#hold": "hold_expires_at"},
                ExpressionAttributeValues={":now": int(now)},
            )
            return True
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise RepositoryError(str(exc)) from exc

    def release(self, tenant_id: str, fulfiller_id: str | None, slot_start: str) -> None:
        self.table.delete_item(Key=self._key(tenant_id, fulfiller_id, slot_start))


def slot_locks_repository(table: Any | None = None) -> SlotLockRepository:
    return SlotLockRepository(os.environ.get("SERVICES_TABLE", ""), table=table)


def webhook_events_repository(table: Any | None = None) -> SimpleKeyRepository:
    return SimpleKeyRepository(os.environ.get("WEBHOOK_EVENTS_TABLE", ""), key_field="event_id", table=table)


def stripe_keys_repository(table: Any | None = None) -> StripeKeysRepository:
    return StripeKeysRepository(
        os.environ.get("STRIPE_KEYS_TABLE", ""),
        key_field="tenant_id",
        table=table,
    )


def platform_config_repository(table: Any | None = None) -> SimpleKeyRepository:
    return SimpleKeyRepository(
        os.environ.get("PLATFORM_CONFIG_TABLE", ""),
        key_field="tenant_id",
        table=table,
    )


def shipping_config_repository(table: Any | None = None) -> SimpleKeyRepository:
    return SimpleKeyRepository(
        os.environ.get("SHIPPING_CONFIG_TABLE", ""),
        key_field="tenant_id",
        table=table,
    )


def ai_provider_config_repository(table: Any | None = None) -> SimpleKeyRepository:
    # NOT mode-scoped: there is no test/live axis for an AI provider, so a mode here would be a field
    # nobody could answer. Its own table rather than a field on TenantConfig, mirroring stripe_keys --
    # a per-tenant secret is worth isolating even when the Bedrock path carries no secret at all.
    return SimpleKeyRepository(
        os.environ.get("AI_PROVIDER_CONFIG_TABLE", ""),
        key_field="tenant_id",
        table=table,
    )


def ai_generation_events_repository(table: Any | None = None) -> AiGenerationEventsRepository:
    return AiGenerationEventsRepository(os.environ.get("AI_GENERATION_EVENTS_TABLE", ""), table=table)


def ai_usage_repository(table: Any | None = None) -> AiUsageRepository:
    return AiUsageRepository(os.environ.get("AI_USAGE_TABLE", ""), table=table)


def jobs_repository(table: Any | None = None) -> JobsRepository:
    return JobsRepository(os.environ.get("JOBS_TABLE", ""), table=table)


def customers_repository(table: Any | None = None, *, mode: str | None = None) -> TenantRangeRepository:
    return TenantRangeRepository(
        os.environ.get("CUSTOMERS_TABLE", ""),
        id_field="customer_id",
        table=table,
        mode=mode,
    )


def orders_repository(table: Any | None = None, *, mode: str | None = None) -> TenantRangeRepository:
    return TenantRangeRepository(
        os.environ.get("ORDERS_TABLE", ""),
        id_field="order_id",
        table=table,
        mode=mode,
    )


def tenant_profiles_repository(table: Any | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("TENANT_PROFILES_TABLE", ""),
        document_type="tenant",
        id_field="tenant_id",
        table=table,
    )


def tenant_profiles_registration_repositories(table: Any | None = None) -> list[DynamoDocumentRepository]:
    """Registration writes ONLY the local per-deployment tenant-profiles table. The legacy cross-env dual-write
    (both `-DEV` and `-PROD`) is retired under data isolation (plans/STRIPE_MODE_DECOUPLING.md) — dev runs
    unreleased code and must never write real prod profiles. Returns a single-element list so callers that iterate
    the registration targets stay unchanged."""
    return [tenant_profiles_repository(table)]


def user_preferences_repository(table: Any | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("USER_PREFERENCES_TABLE", ""),
        document_type="preferences",
        id_field="user_id",
        table=table,
    )


def user_profiles_repository(table: Any | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("USER_PROFILES_TABLE", ""),
        document_type="user_profile",
        id_field="user_id",
        table=table,
    )


class ModeScopedNotificationsRepository(DynamoDocumentRepository):
    """Notifications, isolated by Stripe mode the way orders and ledger entries already are.

    ONE prod endpoint serves both Stripe modes by design (plans/STRIPE_MODE_DECOUPLING.md P3), so a
    tenant's TEST activity writes to the PROD tables. Orders carry `stripe_mode` and LedgerRepository
    filters on `mode`; notifications carried neither, so a test-mode subscription renewal put "New sale"
    in the production bell with nothing to distinguish it from money (found 2026-09-23, nine such rows in
    `jb-notifications-prod` against zero live orders).

    Two deliberate choices:

    - **Stamped on WRITE, here.** Five call sites build notification documents and a sixth will be added
      by whoever ships the next emitter; asking each to remember is how this happened.
    - **Filtered in memory, NOT key-partitioned.** Passing `mode` to `DynamoDocumentRepository` would put
      it in the sort key, and every notification written before today would become unreachable in both
      modes. Filtering on the attribute instead lets an unstamped row still be read — as TEST, which is
      what those nine actually are.
    """

    def __init__(self, *args: Any, mode: str | None = None, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.notification_mode = normalize_stripe_mode(mode) if mode is not None else None

    def put(self, document: dict[str, Any]) -> dict[str, Any]:
        if self.notification_mode is not None and not str(document.get("mode") or "").strip():
            document = {**document, "mode": self.notification_mode}
        return super().put(document)

    def _in_mode(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if self.notification_mode is None:
            return items
        # No mode at all predates the stamp: treat it as test rather than let it into a live tenant's
        # view. Under-reporting activity is recoverable; showing test money as real is not.
        return [item for item in items if str(item.get("mode") or "test") == self.notification_mode]

    def list_for_tenant(self, tenant_id: str) -> list[dict[str, Any]]:
        return self._in_mode(super().list_for_tenant(tenant_id))

    def list_page_for_tenant(self, tenant_id: str, *, limit: int | None = None, cursor: str = ""):
        """Paged read, filtered too. Nothing pages notifications today, but an unfiltered inherited
        method is a leak waiting for the first screen that does. A page may come back shorter than
        `limit` because the filter runs after the read; the cursor is still the server's."""
        items, next_cursor = super().list_page_for_tenant(tenant_id, limit=limit, cursor=cursor)
        return self._in_mode(items), next_cursor


def notifications_repository(table: Any | None = None, *, mode: str | None = None) -> ModeScopedNotificationsRepository:
    return ModeScopedNotificationsRepository(
        os.environ.get("NOTIFICATIONS_TABLE", ""),
        document_type="notification",
        id_field="notification_id",
        table=table,
        mode=mode,
    )


def managed_zones_repository(table: Any | None = None) -> DynamoDocumentRepository:
    """Tenant DNS zones we host on our Cloudflare account (plans/MANAGED_DNS.md).

    Shares `CustomDomainsTable` with the `custom_domain` index records -- same key shape, different
    document type, so they sit beside each other as `MANAGED_ZONE#<domain>` and `CUSTOM_DOMAIN#<domain>`.

    NOT on the Site, and that is the whole point. `domain_provisioning` describes a Site's claim on a
    hostname and is thrown away when the tenant disconnects, which is right. A zone is not that: it stays
    authoritative for the entire domain -- their mail included -- until they move their nameservers back.
    Had it lived on the Site, disconnecting would orphan a zone still answering for someone's business,
    with nothing left in our data pointing at it.
    """
    return DynamoDocumentRepository(
        os.environ.get("CUSTOM_DOMAINS_TABLE", ""),
        document_type="managed_zone",
        id_field="domain",
        table=table,
    )


def refund_requests_repository(table: Any | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("NOTIFICATIONS_TABLE", ""),
        document_type="refund_request",
        id_field="refund_request_id",
        table=table,
    )


def leads_repository(table: Any | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("LEADS_TABLE", ""),
        document_type="lead_submission",
        id_field="lead_id",
        table=table,
    )


def reviews_repository(table: Any | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("REVIEWS_TABLE", ""),
        document_type="review",
        id_field="review_id",
        table=table,
    )


def collections_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    """Collections — ordered, curated groups of a Site's pages (plans/SITE_COLLECTIONS.md). Tenant-scoped like
    every other document; a Collection carries its own site_id."""
    return DynamoDocumentRepository(
        os.environ.get("COLLECTIONS_TABLE", ""),
        document_type="collection",
        id_field="collection_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def carts_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("CARTS_TABLE", ""),
        document_type="cart",
        id_field="cart_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def cart_tokens_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    # Shares CARTS_TABLE via a distinct document_type (the reviews + review_invites precedent).
    return DynamoDocumentRepository(
        os.environ.get("CARTS_TABLE", ""),
        document_type="cart_token",
        id_field="token",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def tip_tokens_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    # CARTS_TABLE is where this codebase keeps short-lived, opaque, BUYER-facing tokens with a TTL — the
    # cart_token precedent. A tip's manage link is the same kind of object, so it shares the table with its
    # own document_type rather than standing up a table for one row per recurring supporter.
    return DynamoDocumentRepository(
        os.environ.get("CARTS_TABLE", ""),
        document_type="tip_token",
        id_field="token",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def purchase_tokens_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    # Shares CARTS_TABLE with the cart and tip tokens: the same kind of object -- short-lived, opaque,
    # buyer-facing, TTL'd -- distinguished by document_type.
    return DynamoDocumentRepository(
        os.environ.get("CARTS_TABLE", ""),
        document_type="purchase_token",
        id_field="token",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def shipping_quotes_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    # Shares CARTS_TABLE with the cart, tip and purchase tokens: the same kind of object -- short-lived,
    # opaque, buyer-facing, TTL'd -- distinguished by document_type. A shipping quote is a cart's price for
    # getting somewhere, so it belongs beside the cart rather than in a table of its own.
    #
    # Mode-scoped because a TEST quote must never price a LIVE checkout: the two are rated against
    # different carrier keys, and a sandbox key quotes carriers that do not exist in production.
    return DynamoDocumentRepository(
        os.environ.get("CARTS_TABLE", ""),
        document_type="shipping_quote",
        id_field="quote_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def shipping_actuals_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    # What the carrier CHARGED, kept apart from what the buyer was QUOTED so the quote stays immutable
    # (plans/LIVE_SHIPPING_RATES.md). Overwriting the quote with the label's price would destroy the only
    # record of what the customer actually agreed to.
    #
    # Keyed by ORDER, not by quote: two buyers with an identical cart and destination share one quote row
    # (it is the same answer), but they buy two labels at two prices, and keying this by quote would let
    # one order's actual overwrite the other's.
    return DynamoDocumentRepository(
        os.environ.get("CARTS_TABLE", ""),
        document_type="shipping_actual",
        id_field="order_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def purchase_throttles_repository(table: Any | None = None) -> DynamoDocumentRepository:
    # Counters for the public /purchase/manage lookup. Same table as the tokens they gate, TTL'd the same
    # way, distinguished by document_type. NOT mode-scoped: an abuser does not pick a Stripe mode.
    return DynamoDocumentRepository(
        os.environ.get("CARTS_TABLE", ""),
        document_type="purchase_throttle",
        id_field="throttle_id",
        table=table,
    )


def review_invites_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    """Post-purchase invite records — same table as reviews, distinct document_type (own SK prefix +
    scan_type).

    Mode-partitioned like carts, and for the same reason: the sweep that reads these SENDS EMAIL to real
    customers. Without it a test-mode purchase minted an invite indistinguishable from a real one, and the
    sweep asked a live person how they were enjoying a product they never bought (found 2026-09-23 — four
    such invites in `jb-reviews-prod`, every one from a `cs_test_` session, three still active).
    """
    return DynamoDocumentRepository(
        os.environ.get("REVIEWS_TABLE", ""),
        document_type="review_invite",
        id_field="invite_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def events_repository(table: Any | None = None) -> DynamoDocumentRepository:
    """Scheduled events (plans/WEBINAR.md P1).

    NOT mode-scoped, unlike services and appointments. A webinar carries no Stripe state and is not a
    transaction -- registration is free, and a tenant flipping between test and live should not find their
    sessions have vanished.

    The original note added "the registrations themselves are leads, which are not mode-scoped either".
    That stopped being true on 2026-10-18: leads now record the mode they were captured in and the Leads
    screen filters on it (handlers/leads.py). The CONCLUSION stands -- a free session is not money, and
    the event itself still belongs to both modes -- but it no longer rests on that, and a reason left
    standing after it stops being true is how the next person makes a wrong call confidently.

    What the change does mean: a test-mode registration is now distinguishable from a real one. The
    reminder sweep (handlers/event_reminders.py) does not yet act on that, and emails both.
    """
    return DynamoDocumentRepository(
        os.environ.get("EVENTS_TABLE", ""),
        document_type="event",
        id_field="event_id",
        table=table,
    )


def services_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("SERVICES_TABLE", ""),
        document_type="service",
        id_field="service_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def fulfillers_repository(table: Any | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("SERVICES_TABLE", ""),
        document_type="fulfiller",
        id_field="fulfiller_id",
        table=table,
    )


def tenant_availability_repository(table: Any | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("SERVICES_TABLE", ""),
        document_type="tenant_availability",
        id_field="availability_id",
        table=table,
    )


def availability_exceptions_repository(table: Any | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("SERVICES_TABLE", ""),
        document_type="availability_exception",
        id_field="exception_id",
        table=table,
    )


def appointments_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("SERVICES_TABLE", ""),
        document_type="appointment",
        id_field="appointment_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def invoices_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    return DynamoDocumentRepository(
        os.environ.get("INVOICES_TABLE", ""),
        document_type="invoice",
        id_field="invoice_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def routes_repository(table: Any | None = None) -> DynamoDocumentRepository:
    """Short-URL routes, keyed by tenant but resolvable by short_code via GSI1 (find_by_id)."""
    return DynamoDocumentRepository(
        os.environ.get("ROUTES_TABLE", ""),
        document_type="route",
        id_field="short_code",
        table=table,
    )


def experiments_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    """A/B experiments, keyed by tenant but resolvable by experiment_id via GSI1 (find_by_id)."""
    return DynamoDocumentRepository(
        os.environ.get("EXPERIMENTS_TABLE", ""),
        document_type="experiment",
        id_field="experiment_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


# Platform legal pages are global (not per-tenant); they live under one reserved partition
# and are resolvable by page_id via GSI1. Built-in defaults cover the empty-table case.
PLATFORM_TENANT_ID = "platform"


def legal_pages_repository(table: Any | None = None) -> DynamoDocumentRepository:
    """Platform-global legal pages (terms/privacy/refund), resolvable by page_id via GSI1."""
    return DynamoDocumentRepository(
        os.environ.get("LEGAL_PAGES_TABLE", ""),
        document_type="legal_page",
        id_field="page_id",
        table=table,
    )


def booking_credits_repository(table: Any | None = None, *, mode: str | None = None) -> DynamoDocumentRepository:
    """What a recurring service subscription grants its customer (plans/RECURRING_SERVICES.md §4b).

    Mode-scoped like the documents it is derived from: a test-mode subscription must not grant credits a
    live-mode booking can spend.
    """
    return DynamoDocumentRepository(
        os.environ.get("BOOKING_CREDITS_TABLE", ""),
        document_type="service_entitlement",
        id_field="entitlement_id",
        table=table,
        mode=mode,
        mode_scoped=True,
    )


def abuse_reports_repository(table: Any | None = None) -> DynamoDocumentRepository:
    """Visitor reports about a platform-hosted page (plans/CREATOR_LINK_POLICY.md §6).

    Its own table, like every other entity here. Reports are written by ANONYMOUS traffic and read by us, so
    mixing them into a tenant-owned table would put untrusted writes next to the tenant's own records.
    """
    return DynamoDocumentRepository(
        os.environ.get("ABUSE_REPORTS_TABLE", ""),
        document_type="abuse_report",
        id_field="report_id",
        table=table,
    )


def custom_domains_index_repository(table: Any | None = None) -> DynamoDocumentRepository:
    """Denormalized domain -> tenant/page lookup index, kept in sync with TenantConfig.custom_domains.

    TenantConfig remains the source of truth for a domain's full record; this index exists
    only so the public resolve endpoint can look up a domain in O(1) via GSI1 instead of
    scanning every tenant's config.
    """
    return DynamoDocumentRepository(
        os.environ.get("CUSTOM_DOMAINS_TABLE", ""),
        document_type="custom_domain",
        id_field="domain",
        table=table,
    )


class ProductCategoriesRepository:
    """Shared, non-tenant-scoped taxonomy of TENANT-CONTRIBUTED categories (curated ones live in code).

    Distinct-tenant usage is counted with a DynamoDB string set: recording a usage ADDs the tenant_id, which
    is atomic and idempotent, so a tenant re-saving the same category never double-counts. Promotion (>= N
    distinct tenants) is derived at read time from the set size — see domain/categories.py.
    """

    def __init__(self, table_name: str, *, table: Any | None = None):
        if not table_name:
            raise RepositoryError("Product categories table name is required.")
        assert_jb_resource_name(table_name)
        self.table_name = table_name
        self._table = table

    @property
    def table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb").Table(self.table_name)
        return self._table

    def get(self, category_key: str) -> dict[str, Any] | None:
        response = self.table.get_item(Key={"category_key": str(category_key)})
        return response.get("Item")

    def list_all(self) -> list[dict[str, Any]]:
        """Every contributed category. The table is small and slow-changing (only the long tail lives here;
        curated categories are code), so a scan is fine and lets the endpoint filter/dedup in one place."""
        items: list[dict[str, Any]] = []
        request: dict[str, Any] = {}
        while True:
            response = self.table.scan(**request)
            items.extend(response.get("Items") or [])
            key = response.get("LastEvaluatedKey")
            if not key:
                return items
            request["ExclusiveStartKey"] = key

    def record_usage(self, category_key: str, label: str, product_type: str, tenant_id: str, now: int) -> None:
        """Register that `tenant_id` used this category for a `product_type` product. ADD is atomic and
        idempotent on both sets; label/created_at are only written on first sight (if_not_exists)."""
        category_key = str(category_key or "").strip()
        tenant_id = str(tenant_id or "").strip()
        if not category_key or not tenant_id:
            return
        expression_values: dict[str, Any] = {
            ":t": {tenant_id},
            ":label": str(label or category_key),
            ":now": int(now),
        }
        add_parts = ["tenant_ids :t"]
        if str(product_type or "").strip():
            expression_values[":pt"] = {str(product_type).strip()}
            add_parts.append("types :pt")
        self.table.update_item(
            Key={"category_key": category_key},
            UpdateExpression=(
                "ADD " + ", ".join(add_parts)
                + " SET label = if_not_exists(label, :label), created_at = if_not_exists(created_at, :now), updated_at = :now"
            ),
            ExpressionAttributeValues=expression_values,
        )


def product_categories_repository(table: Any | None = None) -> ProductCategoriesRepository:
    return ProductCategoriesRepository(os.environ.get("PRODUCT_CATEGORIES_TABLE", ""), table=table)
