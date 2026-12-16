"""An in-memory `SittingStore` (plans/WEBINAR_SALES.md P1): the same all-or-nothing semantics as the
DynamoDB one, so the webinar domain is exercised without AWS.

Registrations are held as plain documents keyed by lead id, which is also what a test reads back.
"""
import copy

from stripe_link.domain.webinar_sales import LEADS, SITTINGS, Conflict


class InMemorySittingStore:
    def __init__(self, leads=None):
        self.items = {}                     # (tenant, key) -> item
        self.leads = {}                     # (tenant, lead_id) -> lead
        self.transactions = 0
        for lead in leads or []:
            self.leads[(lead["tenant_id"], lead["lead_id"])] = copy.deepcopy(lead)

    def _space(self, table):
        if table == SITTINGS:
            return self.items
        if table == LEADS:
            return self.leads
        raise AssertionError(f"unknown table {table}")

    def get(self, tenant_id, key):
        return copy.deepcopy(self.items.get((tenant_id, key)))

    def lead(self, tenant_id, lead_id):
        return copy.deepcopy(self.leads.get((tenant_id, lead_id)))

    def query(self, tenant_id, prefix):
        return [copy.deepcopy(item) for (tenant, key), item in sorted(self.items.items())
                if tenant == tenant_id and key.startswith(prefix)]

    @staticmethod
    def _holds(write, current):
        if write.expect_new and current is not None:
            return False
        if write.expect_exists and current is None:
            return False
        if any(attribute in (current or {}) for attribute in write.expect_absent):
            return False
        return all((current or {}).get(attribute) == expected
                   for attribute, expected in write.expect_equal.items())

    def transact(self, writes):
        self.transactions += 1
        failed = [index for index, write in enumerate(writes)
                  if not self._holds(write, self._space(write.table).get((write.tenant_id, write.key)))]
        if failed:
            raise Conflict(failed)
        for write in writes:
            space = self._space(write.table)
            slot = (write.tenant_id, write.key)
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
