"""An in-memory `SittingStore` (plans/WEBINAR_SALES.md P1): the same all-or-nothing semantics as the
DynamoDB one, so the webinar domain is exercised without AWS.

Registrations are held as plain documents keyed by lead id, which is also what a test reads back.
"""
import copy

from stripe_link.domain.webinar_sales import EVENTS, LEADS, MARKERS, SITTINGS, Conflict


class InMemorySittingStore:
    def __init__(self, leads=None, *, leads_repo=None, events_repo=None):
        """`leads_repo` and `events_repo` are `FakeDocumentRepository`s to SHARE with: a registration
        written in a transaction is then the same document the handler's own repository reads, as it is
        in the one real table."""
        self.items = {}                     # (tenant, key) -> item
        self.leads = leads_repo.documents if leads_repo is not None else {}      # (tenant, lead_id) -> lead
        self.markers = {}                   # (tenant, key) -> marker
        self.events = events_repo.documents if events_repo is not None else {}   # only ever checked
        self.transactions = 0
        self.fail_next = None               # raise this instead of committing the next transaction
        for lead in leads or []:
            self.leads[(lead["tenant_id"], lead["lead_id"])] = copy.deepcopy(lead)

    def _space(self, table):
        if table == SITTINGS:
            return self.items
        if table == LEADS:
            return self.leads
        if table == MARKERS:
            return self.markers
        if table == EVENTS:
            return self.events
        raise AssertionError(f"unknown table {table}")

    def get(self, tenant_id, key, *, table=SITTINGS):
        return copy.deepcopy(self._space(table).get((tenant_id, key)))

    def lead(self, tenant_id, lead_id):
        return copy.deepcopy(self.leads.get((tenant_id, lead_id)))

    def query(self, tenant_id, prefix):
        return [copy.deepcopy(item) for (tenant, key), item in sorted(self.items.items())
                if tenant == tenant_id and key.startswith(prefix)]

    def between(self, tenant_id, low, high):
        return [copy.deepcopy(item) for (tenant, key), item in sorted(self.items.items())
                if tenant == tenant_id and low <= key <= high]

    @staticmethod
    def _holds(write, current):
        if write.expect_new and current is not None:
            return False
        if write.expect_exists and current is None:
            return False
        if any(attribute in (current or {}) for attribute in write.expect_absent):
            return False
        current = current or {}
        if any(attribute in current and current[attribute] == unwanted
               for attribute, unwanted in write.expect_not_equal.items()):
            return False
        if any(attribute in current and not int(current[attribute]) < int(limit)
               for attribute, limit in write.expect_below.items()):
            return False
        if any(attribute not in current or not int(current[attribute]) > int(floor)
               for attribute, floor in write.expect_above.items()):
            return False
        return all(current.get(attribute) == expected
                   for attribute, expected in write.expect_equal.items())

    def transact(self, writes):
        self.transactions += 1
        if self.fail_next is not None:
            error, self.fail_next = self.fail_next, None
            raise error
        failed = [index for index, write in enumerate(writes)
                  if not self._holds(write, self._space(write.table).get((write.tenant_id, write.key)))]
        if failed:
            raise Conflict(failed)
        for write in writes:
            space = self._space(write.table)
            slot = (write.tenant_id, write.key)
            if write.check_only:
                continue
            if write.delete:
                space.pop(slot, None)
                continue
            if write.put is not None:
                space[slot] = copy.deepcopy(write.put)
                continue
            item = space.setdefault(slot, {})
            for attribute, value in write.set.items():
                item[attribute] = copy.deepcopy(value)
            for attribute, value in write.set_once.items():
                item.setdefault(attribute, copy.deepcopy(value))
            for attribute, values in write.append.items():
                item[attribute] = list(item.get(attribute) or []) + copy.deepcopy(list(values))
            for attribute, amount in write.add.items():
                item[attribute] = int(item.get(attribute) or 0) + int(amount)
