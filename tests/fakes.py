class FakeDocumentRepository:
    def __init__(self, id_field):
        self.id_field = id_field
        self.documents = {}

    def put(self, document):
        key = (document["tenant_id"], document[self.id_field])
        self.documents[key] = dict(document)
        return self.documents[key]

    def get(self, tenant_id, document_id):
        document = self.documents.get((tenant_id, document_id))
        return dict(document) if document else None

    def put_if_absent(self, document):
        """Mirrors the real conditional put: False when the key already exists, and nothing written."""
        key = (document["tenant_id"], document[self.id_field])
        if key in self.documents:
            return False
        self.documents[key] = dict(document)
        return True

    def set_fields(self, tenant_id, document_id, fields):
        """Mirrors the real narrow update: named attributes only, and only on a document that exists."""
        key = (tenant_id, document_id)
        if key not in self.documents:
            return False
        self.documents[key].update(fields)
        return True

    def request_republish(self, tenant_id, document_id, *, now, drafts=False):
        """Mirrors the real narrow update: one attribute, only on a page that is still published
        (or, when drafts are asked for, still a draft)."""
        stored = self.documents.get((tenant_id, document_id))
        if stored is None or str(stored.get("status") or "") not in (("published", "draft") if drafts else ("published",)):
            return False
        stored["republish_requested_at"] = int(now)
        return True

    def put_if_fields_unchanged(self, document, *, fields, expected):
        """Mirrors the real conditional put: written only while the stored document still has what was
        read for `fields` (None: only if it does not exist yet)."""
        key = (document["tenant_id"], document[self.id_field])
        stored = self.documents.get(key)
        if expected is None:
            if stored is not None:
                return False
        else:
            if stored is None:
                return False
            for field in fields:
                if (field in stored) != (field in expected) or (field in stored and stored[field] != expected[field]):
                    return False
        self.documents[key] = dict(document)
        return True

    def set_site_id(self, tenant_id, document_id, site_id):
        """Mirrors the real narrow update: one attribute, removed when empty, only on a page that exists."""
        stored = self.documents.get((tenant_id, document_id))
        if stored is None:
            return False
        if str(site_id or "").strip():
            stored["site_id"] = str(site_id).strip()
        else:
            stored.pop("site_id", None)
        return True

    def put_if_revision(self, document, *, expected):
        """Mirrors the real optimistic put: written only while the stored revision is `expected`."""
        key = (document["tenant_id"], document[self.id_field])
        stored = self.documents.get(key)
        if expected is None:
            if stored is not None:
                return False
        elif stored is None or int(stored.get("revision") or 0) != int(expected):
            return False
        self.documents[key] = dict(document)
        return True

    def put_if_status(self, document, *, allowed, allow_absent=False):
        """Mirrors the real conditional put: written only while the stored status is one of `allowed`."""
        key = (document["tenant_id"], document[self.id_field])
        stored = self.documents.get(key)
        if stored is None:
            if not allow_absent:
                return False
        elif str(stored.get("status") or "") not in tuple(allowed or ()):
            return False
        self.documents[key] = dict(document)
        return True

    def take_lease(self, tenant_id, document_id, *, field, owner, now, until):
        """Mirrors the real conditional mark: taken only when absent, expired or already this owner's."""
        stored = self.documents.get((tenant_id, document_id))
        if stored is None:
            return False
        held = stored.get(field) or {}
        if held and int(held.get("until") or 0) >= int(now) and held.get("owner") != owner:
            return False
        stored[field] = {"owner": str(owner), "until": int(until)}
        return True

    def put_if_lease(self, document, *, field, owner):
        """Mirrors the real conditional put: written, without the lease, only while `owner` holds it."""
        key = (document["tenant_id"], document[self.id_field])
        stored = self.documents.get(key)
        if stored is None or (stored.get(field) or {}).get("owner") != owner:
            return False
        self.documents[key] = {name: value for name, value in document.items() if name != field}
        return True

    def increment_counter(self, tenant_id, document_id, field, amount=1):
        key = (tenant_id, document_id)
        if key not in self.documents:
            return None
        value = int(self.documents[key].get(field) or 0) + amount
        self.documents[key][field] = value
        return value

    def delete(self, tenant_id, document_id):
        document = self.documents.pop((tenant_id, document_id), None)
        return dict(document) if document else None

    def list_for_tenant(self, tenant_id):
        return [
            dict(document)
            for (doc_tenant_id, _), document in self.documents.items()
            if doc_tenant_id == tenant_id
        ]

    def list_page_for_tenant(self, tenant_id, *, limit=None, cursor=""):
        """Mirrors DynamoDocumentRepository: one page plus an opaque cursor ("" when exhausted).
        The fake's cursor is just the offset, base64'd, so tests exercise the same round trip."""
        import base64

        rows = self.list_for_tenant(tenant_id)
        start = 0
        if cursor:
            try:
                start = int(base64.urlsafe_b64decode(cursor.encode()).decode())
            except Exception:  # noqa: BLE001 - a bad bookmark means "from the beginning", as in the real repo
                start = 0
        page = rows[start:] if limit is None else rows[start:start + limit]
        end = start + len(page)
        next_cursor = base64.urlsafe_b64encode(str(end).encode()).decode() if end < len(rows) else ""
        return page, next_cursor

    def find_by_id(self, document_id):
        for document in self.documents.values():
            if document.get(self.id_field) == document_id:
                return dict(document)
        return None

    def scan_type(self):
        return [dict(document) for document in self.documents.values()]

    def find_by_payment_intent(self, payment_intent_id):
        for document in self.documents.values():
            if document.get("payment_intent_id") == payment_intent_id:
                return dict(document)
        return None

    def find_by_stripe_refund(self, stripe_refund_id):
        for document in self.documents.values():
            if document.get("stripe_refund_id") == stripe_refund_id:
                return dict(document)
        return None

    def list_for_order(self, order_id):
        return [dict(document) for document in self.documents.values() if document.get("order_id") == order_id]

    def increment_view(self, tenant_id, document_id, page_id, amount=1):
        document = self.documents.get((tenant_id, document_id))
        if not document:
            return
        stats = document.setdefault("stats", {})
        views = stats.setdefault("views_by_page", {})
        views[page_id] = int(views.get(page_id, 0)) + amount


class FakeSubdomainRegistry:
    """In-memory stand-in for the global subdomain reservation (first-claim-wins, idempotent per site)."""

    def __init__(self):
        self.reservations = {}  # label -> {site_id, tenant_id}

    def owner_of(self, label):
        item = self.reservations.get(str(label or "").strip().lower())
        return item["site_id"] if item else None

    def reservation_of(self, label):
        item = self.reservations.get(str(label or "").strip().lower())
        return dict(item) if item else None

    def reserve(self, label, *, site_id, tenant_id, now):
        label = str(label or "").strip().lower()
        owner = self.reservations.get(label)
        if owner and owner["site_id"] != site_id:
            return False
        self.reservations[label] = {"site_id": site_id, "tenant_id": tenant_id}
        return True


class FakeSimpleRepository:
    def __init__(self, key_field):
        self.key_field = key_field
        self.documents = {}

    def put(self, document):
        self.documents[document[self.key_field]] = dict(document)
        return self.documents[document[self.key_field]]

    def get(self, key_value):
        document = self.documents.get(key_value)
        return dict(document) if document else None


class FakeAppConfigRepository:
    def __init__(self):
        self.documents = {}

    def put(self, document):
        key = (document["config_key"], document["environment"])
        self.documents[key] = dict(document)
        return self.documents[key]

    def get(self, config_key, environment):
        document = self.documents.get((config_key, environment))
        return dict(document) if document else None


class RowRepository:
    """A list-of-rows repository for the label and shipment tests, with the SAME conditional writes the
    real one has. A fake that only knew `put` is how the label endpoint's unconditional claim went
    unnoticed: every test passed against a store that could not lose a race."""

    def __init__(self, rows=None, key="order_id"):
        self.rows = list(rows or [])
        self.key = key

    def get(self, tenant_id, doc_id=None):
        if doc_id is None:  # shipping-config style: get(tenant_id)
            return self.rows[0] if self.rows else None
        found = next((r for r in self.rows if r.get(self.key) == doc_id), None)
        return dict(found) if found else None

    def list_for_tenant(self, tenant_id):
        return [dict(row) for row in self.rows]

    def put(self, document):
        self.rows = [r for r in self.rows if r.get(self.key) != document.get(self.key)] + [dict(document)]
        return document

    def put_if_absent(self, document):
        if any(r.get(self.key) == document.get(self.key) for r in self.rows):
            return False
        self.rows.append(dict(document))
        return True

    def put_if_status(self, document, *, allowed, allow_absent=False):
        stored = next((r for r in self.rows if r.get(self.key) == document.get(self.key)), None)
        if stored is None:
            if not allow_absent:
                return False
        elif str(stored.get("status") or "") not in tuple(allowed or ()):
            return False
        self.put(document)
        return True

    def update_tracking(self, tenant_id, document_id, fields):
        for row in self.rows:
            if row.get(self.key) == document_id:
                row.update(fields)
                return True
        return False
