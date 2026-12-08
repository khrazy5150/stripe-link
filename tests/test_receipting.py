"""plans/CUSTOMER_RECEIPTS.md §10: the acceptance tests, against the use cases and an in-memory store.

The store keeps DynamoDB's promises (receipt_fakes.py), and `before_commit` puts a competing write between
a caller's read and its commit, which is where every race in this design lives.
"""
import pytest

from receipt_fakes import InMemoryReceiptStore
from stripe_link.domain.receipting import model
from stripe_link.domain.receipting.service import (
    AttemptInProgress, Deps, PermanentDeliveryFailure, ReceiptNotFound, begin_upsell_attempt, close_attempt,
    deliver, finalize_receipt, mark_funnel_ended, note_payment_intent, receipt_history, record_checkout,
    record_upsell_payment, recover_attempt, resend_receipt, sweep, touch_activity,
)

T, M = "tenant-chewy", "live"
SESSION = "cs_live_a0ENhCrDq9xYz"
PARENT = f"order_{SESSION}"
T0 = 1_765_000_000


class Mail:
    def __init__(self, fail=0, error=None):
        self.sent, self.fail, self.error = [], fail, error

    def __call__(self, **kwargs):
        if self.fail:
            self.fail -= 1
            raise self.error or RuntimeError("SES throttled")
        self.sent.append(kwargs)
        return {"MessageId": f"ses-{len(self.sent)}"}


def make_deps(mail=None, notes=None, find=None, after=None):
    ids = iter(range(1, 10_000))
    return Deps(mailer=mail if mail is not None else Mail(),
                email_context=lambda *a, **k: {"business_name": "Chewy Mart", "support_email": "help@chewy.test",
                                               "timezone": "America/Los_Angeles"},
                notify=(lambda t, m, rec: notes.append(rec)) if notes is not None else None,
                find_upsell_payment=find, after_upsell_recorded=after,
                new_id=lambda: f"id{next(ids)}")


def checkout_order(email="jane@example.com", *, session=SESSION, lines=None, total=3935, shipping=699,
                   tax=0, discount=0, pi="pi_checkout"):
    order = {"tenant_id": T, "order_id": f"order_{session}", "session_id": session, "currency": "usd",
             "amount_total": total, "customer": {"name": "Jane", "email": email},
             "attribution": {"page_id": "page-1"}, "product": {"name": "Dog Treats"},
             "line_items": lines if lines is not None else [
                 {"name": "Dog Treats", "amount_subtotal": 1682, "quantity": 1, "is_order_bump": False},
                 {"name": "Puppy Dog Bowl", "amount_subtotal": 1554, "quantity": 1, "is_order_bump": True}],
             "created_at": str(T0), "status": "paid"}
    if shipping:
        order["shipping_amount"] = shipping
    if tax:
        order["tax_amount"] = tax
    if discount:
        order["discount_amount"] = discount
    if pi:
        order["payment_intent_id"] = pi
    return order


def upsell_order(seq, amount, *, name="Itch Chews", pi=None, at=T0 + 60):
    return {"tenant_id": T, "order_id": f"{PARENT}_upsell_{seq}", "session_id": SESSION, "currency": "usd",
            "amount_total": amount, "customer": {"name": "Jane", "email": "jane@example.com"},
            "product": {"name": name}, "payment_intent_id": pi or f"pi_upsell_{seq}", "status": "paid",
            "created_at": str(at), "attribution": {"page_id": ""}}


def checkout(store, deps, now=T0, **kw):
    out = record_checkout(store, tenant_id=T, mode=M, order=checkout_order(**kw), now=now, deps=deps)
    if out.get("delivery_sk"):
        deliver(store, tenant_id=T, mode=M, delivery_key=out["delivery_sk"], now=now, deps=deps)
    return out


def accept(store, deps, seq, amount, now, **kw):
    token = begin_upsell_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT,
                                 attempt={"sequence": seq, "order_id": f"{PARENT}_upsell_{seq}",
                                          "order_draft": upsell_order(seq, amount, at=now, **kw)},
                                 now=now, deps=deps)
    order = upsell_order(seq, amount, at=now, **kw)
    note_payment_intent(store, tenant_id=T, mode=M, parent_order_id=PARENT, token=token,
                        payment_intent_id=order["payment_intent_id"], now=now)
    return record_upsell_payment(store, tenant_id=T, mode=M, parent_order_id=PARENT, order=order, token=token, now=now)


def end(store, deps, now):
    mark_funnel_ended(store, tenant_id=T, mode=M, order_id=PARENT, now=now)
    return finalize_receipt(store, tenant_id=T, mode=M, order_id=PARENT, now=now, deps=deps)


def group(store):
    return store.get(T, M, model.group_sk(PARENT))


# ---- journeys -----------------------------------------------------------------------------------------------

def test_the_a0ENhCrD_journey_sends_exactly_two_receipts_and_the_second_totals_every_payment():
    store, mail = InMemoryReceiptStore(), Mail()
    deps = make_deps(mail)
    checkout(store, deps)
    assert accept(store, deps, 1, 1662, T0 + 30) == "recorded"
    assert accept(store, deps, 2, 3725, T0 + 60, name="Dog Pee Pads") == "recorded"
    assert end(store, deps, T0 + 90) == "finalized"
    sweep(store, now=T0 + 91, deps=deps)

    assert len(mail.sent) == 2
    first, second = mail.sent
    assert first["subject"] == "Your receipt from Chewy Mart"
    assert "Puppy Dog Bowl: USD 15.54" in first["text"] and "Dog Treats" in first["text"]
    assert "Total paid: USD 39.35" in first["text"]  # a receipt, not an invoice
    assert second["subject"] == "We've updated your order from Chewy Mart"
    assert "Total paid for your order: USD 93.22" in second["text"]
    assert "Previously paid: USD 39.35" in second["text"] and "Additional payments: USD 53.87" in second["text"]
    for ref in ("a0ENhCrD", "a0ENhCrD-U1", "a0ENhCrD-U2"):
        assert ref in second["text"]
    assert "PST" in second["text"]  # the store's timezone, not UTC
    assert "Reference: a0ENhCrD-U1" in second["text"]
    # The merchant's funnel vocabulary never reaches the buyer: a bump, an upsell and a downsell are all just
    # products, and the upsells are "additional purchases" (the snapshot keeps each line's kind for analytics).
    for message in (first, second):
        for part in (message["text"], message["html"]):
            for word in ("order bump", "upsell", "downsell", "funnel"):
                assert word not in part.lower(), (word, message["subject"])


def test_declining_everything_sends_exactly_one_receipt():
    store, mail = InMemoryReceiptStore(), Mail()
    deps = make_deps(mail)
    checkout(store, deps)
    token = begin_upsell_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT,
                                 attempt={"sequence": 1}, now=T0 + 30, deps=deps)
    close_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT, token=token, reason="card_declined", now=T0 + 31)
    assert end(store, deps, T0 + 40) == "nothing_owed"
    sweep(store, now=T0 + 10_000, deps=deps)
    assert len(mail.sent) == 1
    assert store.due(T0 + 100_000, 50) == []


def test_an_abandoned_funnel_is_receipted_by_the_sweep_after_the_quiet_window():
    store, mail = InMemoryReceiptStore(), Mail()
    deps = make_deps(mail)
    checkout(store, deps)
    accept(store, deps, 1, 1662, T0 + 30)
    sweep(store, now=T0 + 30 + model.QUIET_WINDOW - 1, deps=deps)
    assert len(mail.sent) == 1  # still inside the quiet window
    sweep(store, now=T0 + 30 + model.QUIET_WINDOW, deps=deps)  # finalizes, queues the delivery due now
    sweep(store, now=T0 + 30 + model.QUIET_WINDOW + 1, deps=deps)
    assert [m["subject"] for m in mail.sent][1] == "We've updated your order from Chewy Mart"


def test_a_duplicate_webhook_writes_no_second_receipt_and_no_second_delivery():
    store, mail = InMemoryReceiptStore(), Mail()
    deps = make_deps(mail)
    assert checkout(store, deps)["status"] == "recorded"
    assert record_checkout(store, tenant_id=T, mode=M, order=checkout_order(), now=T0 + 1, deps=deps)["status"] == "duplicate"
    assert len(store.of_type("receipt")) == 1 and len(store.of_type("delivery")) == 1
    assert len(mail.sent) == 1


def test_a_duplicate_whose_group_was_never_written_is_still_a_duplicate():
    """Stripe redelivers an event whose order the PRE-receipts code wrote: the order claim says duplicate."""
    store, deps = InMemoryReceiptStore(), make_deps()
    store.items[("orders", T, M, PARENT)] = checkout_order()
    assert record_checkout(store, tenant_id=T, mode=M, order=checkout_order(), now=T0, deps=deps)["status"] == "duplicate"
    assert store.of_type("receipt") == []


def test_an_ses_failure_is_retried_until_submitted():
    store, mail = InMemoryReceiptStore(), Mail(fail=2)
    deps = make_deps(mail)
    out = checkout(store, deps)
    d = store.get(T, M, out["delivery_sk"])
    assert d["state"] == "pending" and d["attempts"] == 1
    sweep(store, now=T0 + model.backoff(1), deps=deps)
    sweep(store, now=T0 + model.backoff(1) + model.backoff(2), deps=deps)
    d = store.get(T, M, out["delivery_sk"])
    assert d["state"] == "submitted" and d["ses_message_id"] == "ses-1" and "GSI1PK" not in d
    assert len(mail.sent) == 1


def test_a_resend_reuses_the_snapshot_and_records_a_new_delivery():
    store, mail = InMemoryReceiptStore(), Mail()
    deps = make_deps(mail)
    checkout(store, deps)
    before = store.of_type("receipt")
    key = resend_receipt(store, tenant_id=T, mode=M, order_id=PARENT, now=T0 + 500, deps=deps)
    deliver(store, tenant_id=T, mode=M, delivery_key=key, now=T0 + 500, deps=deps)
    assert store.of_type("receipt") == before
    assert key.endswith("#2") and store.get(T, M, key)["reason"] == "resend"
    assert mail.sent[0]["text"] == mail.sent[1]["text"]


def test_a_corrected_address_keeps_the_snapshot_and_records_a_new_attempt():
    store, mail = InMemoryReceiptStore(), Mail()
    deps = make_deps(mail)
    checkout(store, deps, email="jane@exmaple.com")
    key = resend_receipt(store, tenant_id=T, mode=M, order_id=PARENT, now=T0 + 500, to="jane@example.com", deps=deps)
    deliver(store, tenant_id=T, mode=M, delivery_key=key, now=T0 + 500, deps=deps)
    assert store.get(T, M, key)["reason"] == "corrected_address"
    assert [m["to"] for m in mail.sent] == ["jane@exmaple.com", "jane@example.com"]
    history = receipt_history(store, tenant_id=T, mode=M, order_id=PARENT)
    assert [d["reason"] for d in history[0]["deliveries"]] == ["initial", "corrected_address"]


# ---- integrity and concurrency ------------------------------------------------------------------------------

@pytest.mark.parametrize("kw, rows", [
    ({}, None),
    ({"total": 4285, "tax": 350}, "Tax"),                       # exclusive tax, on top
    ({"total": 3935, "tax": 300}, "Tax included"),              # inclusive tax, inside the lines
    ({"total": 3435, "discount": 500}, "Discount"),
    ({"total": 3935, "lines": []}, None),                       # line fetch failed: one balancing line
])
def test_lines_discounts_postage_and_tax_reconcile_exactly_to_the_amount_charged(kw, rows):
    payment = model.checkout_payment(checkout_order(**kw))
    lines = sum(line["amount"] for line in payment["lines"])
    tax = 0 if payment["tax_included"] else payment["tax"]
    assert lines - payment["discount"] + payment["shipping"] + tax + payment["adjustment"] == payment["amount"]
    assert payment["adjustment"] == 0
    if rows:
        from stripe_link.domain.receipts import _payment_rows
        assert rows in [label for label, _ in _payment_rows(payment, "usd")]


def test_concurrent_finalization_produces_one_receipt():
    store, deps = InMemoryReceiptStore(), make_deps()
    checkout(store, deps)
    accept(store, deps, 1, 1662, T0 + 30)
    mark_funnel_ended(store, tenant_id=T, mode=M, order_id=PARENT, now=T0 + 40)
    store.before_commit = lambda ops: finalize_receipt(store, tenant_id=T, mode=M, order_id=PARENT,
                                                       now=T0 + 40, deps=deps)
    assert finalize_receipt(store, tenant_id=T, mode=M, order_id=PARENT, now=T0 + 40, deps=deps) == "contention"
    assert [r["revision"] for r in store.of_type("receipt")] == ["CHECKOUT", "UPD1"]


def test_a_payment_landing_during_assembly_is_never_omitted():
    store, mail = InMemoryReceiptStore(), Mail()
    deps = make_deps(mail)
    checkout(store, deps)
    accept(store, deps, 1, 1662, T0 + 30)
    mark_funnel_ended(store, tenant_id=T, mode=M, order_id=PARENT, now=T0 + 40)
    store.before_commit = lambda ops: record_upsell_payment(
        store, tenant_id=T, mode=M, parent_order_id=PARENT, order=upsell_order(2, 3725), now=T0 + 40)
    assert finalize_receipt(store, tenant_id=T, mode=M, order_id=PARENT, now=T0 + 40, deps=deps) == "contention"
    assert finalize_receipt(store, tenant_id=T, mode=M, order_id=PARENT, now=T0 + 41, deps=deps) == "finalized"
    upd = [r for r in store.of_type("receipt") if r["revision"] == "UPD1"][0]
    assert upd["snapshot"]["totals"]["total"] == 3935 + 1662 + 3725


def test_a_late_accept_after_the_update_gets_UPD2():
    store, mail = InMemoryReceiptStore(), Mail()
    deps = make_deps(mail)
    checkout(store, deps)
    accept(store, deps, 1, 1662, T0 + 30)
    end(store, deps, T0 + 40)
    accept(store, deps, 2, 3725, T0 + 100)
    assert finalize_receipt(store, tenant_id=T, mode=M, order_id=PARENT, now=T0 + 101, deps=deps) == "finalized"
    assert sorted(r["revision"] for r in store.of_type("receipt")) == ["CHECKOUT", "UPD1", "UPD2"]
    upd2 = store.get(T, M, model.receipt_sk(PARENT, "UPD2"))
    assert upd2["snapshot"]["totals"] == {"previously_paid": 3935 + 1662, "additional": 3725, "total": 9322}


@pytest.mark.parametrize("status, confirmed", [("paid", True), ("no_payment_required", True), ("unpaid", False), ("", False)])
def test_only_a_confirmed_checkout_counts(status, confirmed):
    assert model.is_confirmed_checkout(status) is confirmed


def test_an_upsell_charged_then_lost_is_recovered_with_its_obligation():
    """Stripe charged; the Lambda died before recording. The sweep finds the payment after the lease."""
    store, mail = InMemoryReceiptStore(), Mail()
    recorded = []
    deps = make_deps(mail, find=lambda t, m, attempt: {"status": "succeeded",
                                                       "payment_intent": {"id": "pi_upsell_1"}},
                     after=recorded.append)
    checkout(store, deps)
    begin_upsell_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT, now=T0 + 30, deps=deps,
                         attempt={"sequence": 1, "order_id": f"{PARENT}_upsell_1",
                                  "order_draft": {**upsell_order(1, 1662, at=T0 + 30), "payment_intent_id": ""}})
    # ... the Lambda dies here ...
    assert group(store)["GSI1PK"] == model.QUEUE_PK  # still discoverable with no receipt owed
    tally = sweep(store, now=T0 + 30 + model.ATTEMPT_LEASE + 1, deps=deps)
    assert tally.get("attempt_recovered") == 1
    assert store.order(T, M, f"{PARENT}_upsell_1")["payment_intent_id"] == "pi_upsell_1"
    assert recorded and recorded[0]["order_id"] == f"{PARENT}_upsell_1"
    g = group(store)
    assert g["attempt"]["state"] == "resolved" and model.owed_keys(g) == ["pi_upsell_1"]


def test_the_same_payment_processed_twice_advances_the_version_once():
    store, deps = InMemoryReceiptStore(), make_deps()
    checkout(store, deps)
    order = upsell_order(1, 1662)
    assert record_upsell_payment(store, tenant_id=T, mode=M, parent_order_id=PARENT, order=order, now=T0 + 30) == "recorded"
    assert record_upsell_payment(store, tenant_id=T, mode=M, parent_order_id=PARENT, order=order, now=T0 + 31) == "duplicate"
    assert group(store)["payment_version"] == 2


def test_the_inline_sender_and_the_sweep_cannot_send_one_delivery_at_once():
    store, mail = InMemoryReceiptStore(), Mail()
    deps = make_deps(mail)
    out = record_checkout(store, tenant_id=T, mode=M, order=checkout_order(), now=T0, deps=deps)
    store.before_commit = lambda ops: deliver(store, tenant_id=T, mode=M, delivery_key=out["delivery_sk"], now=T0, deps=deps)
    assert deliver(store, tenant_id=T, mode=M, delivery_key=out["delivery_sk"], now=T0, deps=deps) == "contention"
    assert len(mail.sent) == 1


def test_an_ambiguous_submission_is_resent_after_the_lease():
    """SES accepted; the Lambda died before recording the MessageId. A duplicate beats a missing receipt."""
    store = InMemoryReceiptStore()
    sent = []

    def dies_after_sending(**kwargs):
        sent.append(kwargs)
        raise SystemExit("Lambda timed out")
    out = record_checkout(store, tenant_id=T, mode=M, order=checkout_order(), now=T0, deps=make_deps())
    with pytest.raises(SystemExit):
        deliver(store, tenant_id=T, mode=M, delivery_key=out["delivery_sk"], now=T0, deps=make_deps(dies_after_sending))
    mail = Mail()
    sweep(store, now=T0 + model.DELIVERY_LEASE - 1, deps=make_deps(mail))
    assert mail.sent == []
    sweep(store, now=T0 + model.DELIVERY_LEASE + 1, deps=make_deps(mail))
    assert len(sent) == 1 and len(mail.sent) == 1
    assert store.get(T, M, out["delivery_sk"])["state"] == "submitted"


def test_retry_exhaustion_stops_leaves_the_queue_and_tells_the_merchant():
    store, notes = InMemoryReceiptStore(), []
    mail = Mail(fail=99)
    deps = make_deps(mail, notes)
    out = checkout(store, deps)
    now = T0
    for attempt in range(1, model.MAX_DELIVERY_ATTEMPTS):
        now += model.backoff(attempt)
        sweep(store, now=now, deps=deps)
    d = store.get(T, M, out["delivery_sk"])
    assert d["state"] == "failed" and d["attempts"] == model.MAX_DELIVERY_ATTEMPTS and "GSI1PK" not in d
    assert [n["kind"] for n in notes] == ["receipt_undelivered"]


def test_an_address_that_can_never_receive_fails_at_once():
    store, notes = InMemoryReceiptStore(), []
    deps = make_deps(Mail(fail=1, error=PermanentDeliveryFailure("reserved domain")), notes)
    out = checkout(store, deps)
    assert store.get(T, M, out["delivery_sk"])["state"] == "failed" and len(notes) == 1


def test_a_repeated_terminal_request_creates_nothing_new():
    store, deps = InMemoryReceiptStore(), make_deps()
    checkout(store, deps)
    accept(store, deps, 1, 1662, T0 + 30)
    assert end(store, deps, T0 + 40) == "finalized"
    writes = store.transactions
    assert end(store, deps, T0 + 41) == "nothing_owed"
    assert end(store, deps, T0 + 42) == "nothing_owed"
    assert store.transactions == writes
    assert len(store.of_type("delivery")) == 2


def test_tenant_isolation():
    store, deps = InMemoryReceiptStore(), make_deps()
    checkout(store, deps)
    assert store.get("someone-else", M, model.group_sk(PARENT)) is None
    with pytest.raises(ReceiptNotFound):
        resend_receipt(store, tenant_id="someone-else", mode=M, order_id=PARENT, now=T0, deps=deps)


def test_test_and_live_receipts_cannot_be_confused():
    store, deps = InMemoryReceiptStore(), make_deps()
    checkout(store, deps)
    assert store.get(T, "test", model.group_sk(PARENT)) is None
    assert receipt_history(store, tenant_id=T, mode="test", order_id=PARENT) == []


# ---- revision 3 ---------------------------------------------------------------------------------------------

def test_a_crash_after_the_checkout_commit_leaves_receipt_1_due_immediately():
    store, mail = InMemoryReceiptStore(), Mail()
    record_checkout(store, tenant_id=T, mode=M, order=checkout_order(), now=T0, deps=make_deps())
    sweep(store, now=T0, deps=make_deps(mail))
    assert len(mail.sent) == 1


def test_a_crash_after_finalization_leaves_its_delivery_already_queued():
    store, mail = InMemoryReceiptStore(), Mail()
    deps = make_deps(mail)
    checkout(store, deps)
    accept(store, deps, 1, 1662, T0 + 30)
    end(store, deps, T0 + 40)  # commits receipt + delivery; nothing is sent inline
    assert any(sk.startswith("DELIVERY#RECEIPT#") and sk.endswith("UPD1#1") for _, _, sk in store.due(T0 + 40, 10))


def test_an_expired_lease_holder_cannot_overwrite_another_claim():
    store = InMemoryReceiptStore()
    out = record_checkout(store, tenant_id=T, mode=M, order=checkout_order(), now=T0, deps=make_deps())
    other = Mail()

    def slow(**kwargs):  # the first holder stalls past its lease; a second invocation claims and sends
        assert deliver(store, tenant_id=T, mode=M, delivery_key=out["delivery_sk"],
                       now=T0 + model.DELIVERY_LEASE + 1, deps=make_deps(other)) == "submitted"
        return {"MessageId": "late"}
    assert deliver(store, tenant_id=T, mode=M, delivery_key=out["delivery_sk"], now=T0,
                   deps=make_deps(slow)) == "submitted_unrecorded"
    assert store.get(T, M, out["delivery_sk"])["ses_message_id"] == "ses-1"


def test_funnel_activity_during_quiet_window_finalization_prevents_a_premature_receipt():
    store, deps = InMemoryReceiptStore(), make_deps()
    checkout(store, deps)
    accept(store, deps, 1, 1662, T0 + 30)
    now = T0 + 30 + model.QUIET_WINDOW
    store.before_commit = lambda ops: touch_activity(store, tenant_id=T, mode=M, order_id=PARENT, now=now)
    assert finalize_receipt(store, tenant_id=T, mode=M, order_id=PARENT, now=now, deps=deps) == "contention"
    assert finalize_receipt(store, tenant_id=T, mode=M, order_id=PARENT, now=now, deps=deps) == "quiet_window"


def test_an_ended_owed_group_is_immediately_eligible_after_an_interrupted_finalization():
    store, deps = InMemoryReceiptStore(), make_deps()
    checkout(store, deps)
    accept(store, deps, 1, 1662, T0 + 30)
    mark_funnel_ended(store, tenant_id=T, mode=M, order_id=PARENT, now=T0 + 40)
    store.fail_with = ["None", "TransactionConflict", "None"]
    assert finalize_receipt(store, tenant_id=T, mode=M, order_id=PARENT, now=T0 + 40, deps=deps) == "transient"
    assert (T, M, model.group_sk(PARENT)) in store.due(T0 + 40, 10)


def test_the_update_waits_for_receipt_1_and_goes_once_receipt_1_failed_for_good():
    store, mail = InMemoryReceiptStore(), Mail()
    deps = make_deps(mail)
    first = record_checkout(store, tenant_id=T, mode=M, order=checkout_order(), now=T0, deps=deps)
    accept(store, deps, 1, 1662, T0 + 30)
    end(store, deps, T0 + 40)
    upd = model.delivery_sk(model.receipt_sk(PARENT, "UPD1"), 1)
    assert deliver(store, tenant_id=T, mode=M, delivery_key=upd, now=T0 + 41, deps=deps) == "waiting_for_checkout_receipt"
    d = store.get(T, M, first["delivery_sk"])
    store.items[("receipts", T, M, first["delivery_sk"])] = model.queued({**d, "state": "failed", "rev": d["rev"] + 1},
                                                                        first["delivery_sk"], None)
    assert deliver(store, tenant_id=T, mode=M, delivery_key=upd, now=T0 + 42, deps=deps) == "submitted"


# ---- revision 4 ---------------------------------------------------------------------------------------------

def test_an_unresolved_attempt_cannot_be_overwritten():
    store, deps = InMemoryReceiptStore(), make_deps()
    checkout(store, deps)
    begin_upsell_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT, attempt={"sequence": 1}, now=T0 + 30, deps=deps)
    for later in (T0 + 31, T0 + 30 + model.ATTEMPT_LEASE + 999):  # live lease, then expired
        with pytest.raises(AttemptInProgress):
            begin_upsell_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT, attempt={"sequence": 2},
                                 now=later, deps=deps)


def test_an_expired_lease_is_recovered_not_presumed_failed_and_a_search_miss_keeps_looking():
    store, deps = InMemoryReceiptStore(), make_deps(find=lambda t, m, a: {"status": "not_found"})
    checkout(store, deps)
    begin_upsell_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT, attempt={"sequence": 1}, now=T0, deps=deps)
    assert recover_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT,
                           now=T0 + model.ATTEMPT_LEASE + 1, deps=deps) == "pending"
    g = group(store)
    assert g["attempt"]["state"] == "open" and g["GSI1PK"] == model.QUEUE_PK


def test_a_stripe_outage_during_recovery_never_closes_the_attempt():
    def outage(*_):
        raise ConnectionError("stripe down")
    store, deps = InMemoryReceiptStore(), make_deps(find=outage)
    checkout(store, deps)
    begin_upsell_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT, attempt={"sequence": 1}, now=T0, deps=deps)
    assert recover_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT,
                           now=T0 + model.ATTEMPT_LEASE + 1, deps=deps) == "pending"
    assert group(store)["attempt"]["state"] == "open"


def test_24_hours_unresolved_becomes_a_visible_exception_and_stops_blocking_the_group():
    store, notes = InMemoryReceiptStore(), []
    deps = make_deps(notes=notes, find=lambda t, m, a: {"status": "processing"})
    checkout(store, deps)
    accept(store, deps, 1, 1662, T0 + 10)
    begin_upsell_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT, attempt={"sequence": 2}, now=T0 + 20, deps=deps)
    assert recover_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT,
                           now=T0 + 20 + model.RECOVERY_WINDOW, deps=deps) == "exception"
    assert group(store)["attempt"]["state"] == "exception"
    assert [n["kind"] for n in notes] == ["unconfirmed_upsell_payment"]
    assert end(store, deps, T0 + 20 + model.RECOVERY_WINDOW + 1) == "finalized"


def test_recovery_retrieves_a_persisted_payment_intent_directly():
    seen = []
    store = InMemoryReceiptStore()
    deps = make_deps(find=lambda t, m, a: seen.append(a["payment_intent_id"]) or {"status": "failed"})
    checkout(store, deps)
    token = begin_upsell_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT, attempt={"sequence": 1}, now=T0, deps=deps)
    note_payment_intent(store, tenant_id=T, mode=M, parent_order_id=PARENT, token=token, payment_intent_id="pi_x", now=T0)
    assert recover_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT,
                           now=T0 + model.ATTEMPT_LEASE + 1, deps=deps) == "closed"
    assert seen == ["pi_x"]


def test_an_upsell_recorded_before_its_checkout_waits_for_receipt_1():
    """The buyer clicked faster than the webhook: the update waits, then lists the checkout as previously paid."""
    store, mail = InMemoryReceiptStore(), Mail()
    deps = make_deps(mail)
    accept(store, deps, 1, 1662, T0 + 5)
    assert end(store, deps, T0 + 10) == "awaiting_checkout"
    checkout(store, deps, now=T0 + 20)
    assert finalize_receipt(store, tenant_id=T, mode=M, order_id=PARENT, now=T0 + 21, deps=deps) == "finalized"
    upd = store.get(T, M, model.receipt_sk(PARENT, "UPD1"))
    assert upd["snapshot"]["totals"] == {"previously_paid": 3935, "additional": 1662, "total": 5597}


def test_a_funnel_that_predates_receipts_seeds_its_group_from_the_checkout_order():
    store, mail = InMemoryReceiptStore(), Mail()
    deps = make_deps(mail)
    begin_upsell_attempt(store, tenant_id=T, mode=M, parent_order_id=PARENT, attempt={"sequence": 1},
                         now=T0 + 5, deps=deps, seed_checkout=lambda: checkout_order())
    g = group(store)
    assert g["has_checkout"] and g["legacy_checkout_receipt"] and model.owed_keys(g) == []
