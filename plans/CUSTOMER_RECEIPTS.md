# Customer receipts

**Status:** PLANNED, revision 2 (2026-12-06), after the author's review. Locked: **at most two emails per order
in the normal case** (checkout receipt + one "We've updated your order" when the funnel ENDS). Phase 0 (budget
gate) comes before any code. The "View your order" page is Phase 2.

**Why:** the author's own prod test order (Chewy Mart, `a0ENhCrD`, 2026-12-06). The buyer paid **$93.22** in
three charges and was emailed proof of **$39.35**. That one receipt listed one item against a total that
covered two.

| Charge | Amount | What the buyer received |
|---|---|---|
| Checkout: Dog Treats $16.82 + **Puppy Dog Bowl (bump) $15.54** + postage $6.99 | $39.35 | a receipt listing **only the treats** |
| Upsell 1: Polhide Itch Chews | $16.62 | **nothing** |
| Upsell 2: Dog Pee Pads | $37.25 | **nothing** |

---

## 1. Objective

> **Every confirmed successful payment must create a durable receipt obligation that remains recoverable
> until the corresponding financial documentation has been generated and submitted for delivery. Delivery
> failures must be tracked and recoverable.**

The rest of this document serves that sentence. In particular:

- **Every confirmed successful payment creates an obligation.** It does not get an email of its own; one
  receipt may cover several payments.
- **A receipt is financial documentation; an email is a delivery attempt.** They are separate records (§5).
- **Delivery is at-least-once, not exactly-once.** The architecture can't guarantee exactly-once email.
  In the rare ambiguous-send case it accepts a possible duplicate rather than a missing receipt (§6).

## 2. What the buyer receives

- **Receipt #1, immediately after checkout:** every line of the checkout charge (offer, bump labelled
  "Order bump", discounts, postage, tax). The lines **add up exactly** to the amount charged.
- **Receipt #2, "We've updated your order", when the funnel ends:** "Your additional purchases" (each
  accepted upsell/downsell), then "Your complete order", "Previously paid", "Additional payments" and
  "Total paid for your order". Sent **only if** at least one upsell payment succeeded.
- **Late accept:** a payment that succeeds after receipt #2 was finalized gets another updated receipt
  (`UPD2`). The only way past two emails is the buyer's own later purchase.

**Every receipt lists its payments individually**, so the buyer can match charges to the bank statement:
each payment's reference, date and time (in the store's timezone), amount, and card brand/last-4 when
Stripe provides them. Receipt #2 lists all three payments of `a0ENhCrD` separately, not just their sum.

## 3. When a payment counts as confirmed

| Event | Counts when | Notes |
|---|---|---|
| `checkout.session.completed` | `session.payment_status == "paid"` | **defensive check, new.** Today a receipt is sent regardless |
| `checkout.session.async_payment_succeeded` | always | **not handled today.** It must create the obligation that a completed-but-unpaid session deferred, or a delayed payment would never be receipted. Confirm the event is subscribed on both Connect endpoints |
| `checkout.session.async_payment_failed` | never | no obligation; the deferred session is closed |
| Upsell charge (`handlers/upsell.py`, synchronous off-session) | `payment_intent.status == "succeeded"` | today an upsell order is **written with any status** (`processing`, …). Only `succeeded` advances the obligation |
| Subscription renewal (`invoice.paid`) | unchanged | already one email per payment; can move onto this model later |

**Out of scope, documented:** an off-session upsell that comes back `processing` isn't confirmed later,
because the webhook doesn't handle `payment_intent.succeeded`. Card upsells settle synchronously, so this
is theoretical today. It becomes real the moment a delayed-settlement method can be charged off-session.

## 4. The obligation: the order group record

Receipt #2 covers payments made at different times, so the obligation can't be one record written with one
order. It's a persistent **order group** record that every confirmed payment updates **in the same
transaction** as the order it records.

**It lives in `ReceiptsTable`, not on the parent order.** Measured: the parent order is rewritten
wholesale by at least four writers (`refunds.py`, `stripe_webhook.py` disputes/renewals,
`fee_reconciliation.py`). Each does read-modify-`put`, so obligation fields stored on the order would be
silently erased by whichever writer read an older copy.

Logical fields (names may change):

| Field | Purpose |
|---|---|
| `group_id` | the full internal parent `order_id` |
| `payment_version` | +1 with each confirmed payment, in the same transaction as that payment's order |
| `receipted_version` | the highest `payment_version` covered by a finalized receipt |
| `receipt_revision` | numbers subsequent receipts (`UPD1`, `UPD2`, …) |
| `payments[]` | per-payment facts for the receipt: order_id, payment_intent, amount, paid_at, method |
| `last_activity_at` | any funnel activity (charge, accept, decline), for the quiet window |
| `funnel_ended_at` | terminal signal timestamp |
| `payment_in_progress_until` | a **lease**, set before an upsell charge starts and cleared when it finishes. An expiring timestamp, so a Lambda that dies mid-charge can't block the group forever |

**Owed** ⇔ `payment_version > receipted_version`. A successful payment can't be forgotten: the order and
the `payment_version` increment commit together or not at all. A Lambda that dies straight afterwards
leaves an owed group, and the sweep finds it.

## 5. Finalization: one function, two callers

Both the terminal signal (`post_checkout`) and the sweep call **the same
`finalize_receipt(group)`**. There is no second receipt-generation path.

```
finalize_receipt(group):
  read group (consistent read) -> v = payment_version
  if v == receipted_version: return                 # nothing owed
  if payment_in_progress_until > now: return        # a charge is in flight; the sweep retries later
  snapshot = build from group.payments[0..v]        # lines + per-payment refs/dates + totals
  TransactWriteItems:
    Update group: SET receipted_version = v, receipt_revision += 1
                  CONDITION payment_version = v                  # no payment landed meanwhile
                            AND receipted_version < v            # nobody finalized it first
                            AND (no lease OR lease expired)
    Put receipt:  id = <full order_id>#UPD<rev>, immutable snapshot, queue keys set
                  CONDITION attribute_not_exists
  on TransactionCanceled: return (another caller won, or a payment arrived: the sweep will see the new version)
```

- **Concurrent finalization:** terminal signal and sweep race; the condition lets exactly one commit.
- **Concurrent payment:** an upsell succeeding while the snapshot is assembled bumps `payment_version`. The
  condition fails, nothing is marked covered, and the next pass includes it. No payment is omitted.
- **When finalization may happen:**
  - **Sweep:** owed AND (`funnel_ended_at` set OR `last_activity_at` older than 15 minutes) AND no
    live lease. With a 5-minute cadence, the abandoned-funnel email goes out **about 15 to 20 minutes**
    after the last activity, not exactly 15.
  - **Terminal signal:** stamps `funnel_ended_at` (idempotent). It finalizes only if there's no live
    lease; otherwise the sweep does it. A redirect can't override an unresolved payment.
- **The terminal route is a GET.** Refreshes, revisits, prefetching and link scanners all hit it. It only
  stamps a timestamp and calls `finalize_receipt`, which is idempotent by version, so repeats create
  nothing. It never authorizes or initiates a payment.
- **Receipt #1** uses the same path: the checkout transaction records the order, creates the group at
  `payment_version = 1`, and the webhook calls `finalize_receipt` at once. The funnel doesn't need to end
  for the checkout receipt.

## 6. Delivery: receipt ≠ email

**Receipt** (`RECEIPT#…`): immutable financial snapshot. It never changes after finalization.
**Delivery attempt** (`DELIVERY#…`, a typed record in the same table): recipient, `delivery_attempt_id`,
SES `MessageId`, reason (`initial` / `retry` / `resend` / `corrected_address`), timestamps and its own
status.

```
Receipt rcpt …#UPD1  · immutable · $93.22 order total
  Delivery 1  Bounced     original recipient   SES msg A
  Delivery 2  Delivered   corrected recipient  SES msg B
  Delivery 3  Submitted   merchant resend      SES msg C
```

**Send claim with an expiring lease:** `pending → sending → submitted` (or `→ failed`).

```
claim:  Update delivery SET state = sending, lease_until = now + 2 min
        CONDITION state = pending OR (state = sending AND lease_until < now)
send:   SES SendEmail, tagged receipt_id, delivery_attempt_id, tenant, mode
record: Update SET state = submitted, ses_message_id, submitted_at  (CONDITION we still hold the lease)
fail:   state = pending, attempts += 1, next_attempt_at = backoff;  after N attempts: state = failed
```

The inline sender and the sweep can't normally send the same delivery at the same time. **Documented
limitation:** if SES accepts the email and the Lambda dies before recording the `MessageId`, the lease
expires and the sweep re-sends. The buyer may get a duplicate. That's the chosen trade-off: a duplicate
rather than a missing receipt.

**Phase 1b delivery events:** an EventBridge destination on `jb-delivery`. The handler finds the delivery
attempt by its `delivery_attempt_id` tag, checks the tenant and mode in the tags, and updates **that
attempt only**. An old bounce for attempt 1 can't overwrite attempt 2's `Delivered`.

## 7. `ReceiptsTable`

**Separate from the orders table.** Measured: order items are keyed `PK=TENANT#{t}#{mode}`, `SK=<order_id>`
with no type prefix. `list_for_tenant` reads the whole partition and `scan_type` sweeps the whole table, so
a receipt there would appear as an order and in fee reconciliation.

| Record | PK | SK |
|---|---|---|
| Order group | `TENANT#{tenant}#{mode}` | `GROUP#{full parent order_id}` |
| Receipt | `TENANT#{tenant}#{mode}` | `RECEIPT#{full parent order_id}#{CHECKOUT\|UPD<n>}` |
| Delivery attempt | `TENANT#{tenant}#{mode}` | `DELIVERY#{receipt key}#{attempt n}` |

- **Ids are derived from the full internal order id plus revision**, never only the 8-character short ref.
  The short ref is for display only.
- **Retry queue = a sparse GSI by construction:** actionable records carry `GSI1PK = RECEIPT_QUEUE` and
  `GSI1SK = {next_attempt_at}#{key}`. The writer **removes both attributes** when the record stops being
  actionable (submitted, or permanently failed). The sweep queries `GSI1SK <= now` and never scans. Owed
  groups go on the same queue with `next_attempt_at = last_activity_at + 15 min`, then re-key on activity.
- **Permanently failed** records leave the queue (no endless rediscovery) and are flagged for the merchant.
- **Tenant and mode isolation:** every read, write and resend goes through a repository that requires
  `tenant_id` and `mode` (the `#mode=` key, as for money tables). The resend handler takes the tenant from
  the authenticated token, never from the body. The queue GSI is global, so the sweep re-reads each item
  by its full primary key before acting.

## 8. Phases

**Phase 0: deployment gate (before any code).** Measure the transformed template (the local SAM CLI and
samtranslator method from 2026-12-06):

| Check | Required |
|---|---|
| Current transformed size | measured baseline |
| ReceiptsTable + GSI | in the estimate |
| One shared IAM ManagedPolicy (`- !Ref`), incl. `TransactWriteItems` across the orders and receipts tables | in the estimate; cross-table permissions verified |
| `RECEIPTS_TABLE` env var on StripeWebhook, Upsell, PostCheckout, Orders | in the estimate |
| Headroom after Phase 1 | sufficient, or freeing budget becomes the first task |

No Streams, no SQS, no new Lambda. **Receipt reconciliation is its own module.** The webhook function's
scheduled entry runs fee reconciliation and receipt reconciliation as separate steps, each in its own
try/except, so a failure in one never stops the other.

**Phase 1: every confirmed payment is receipted**
1. Group record + transactional `payment_version` increment for checkout (if paid),
   `async_payment_succeeded`, and upsell `succeeded`. The upsell charge takes the in-progress lease.
2. `finalize_receipt` (§5), called from the webhook (receipt #1), `post_checkout` (terminal) and the sweep.
3. Receipt snapshot with every line, discounts, postage, tax and the per-payment list (§2).
4. Delivery attempts with the send-claim lease, inline send, sweep retry with backoff, and failed records
   surfaced to the merchant.
5. Merchant **Resend receipt** (and a corrected address): a new delivery attempt for the same snapshot.
6. Tests: §9, all of them.

**Phase 1b: delivery tracking** (§6 events, per attempt).
**Phase 2: "View your order":** a signed, expiring link (the tip-jar `mint_tip_manage_link` pattern) to a
read-only page showing the latest complete order. The emails get the button then, not before.
**Phase 3: refund receipts:** a refund is a payment event and gets a receipt under the same model.

## 9. Acceptance tests (all required before prod)

Journeys:
- [ ] `a0ENhCrD` shape: checkout + bump → 2 upsells → terminal → exactly 2 emails; #2 totals $93.22 and
      lists 3 payments with refs and dates
- [ ] Decline everything → exactly 1 email
- [ ] Abandoned funnel → #2 sent by the sweep after the quiet window
- [ ] Duplicate webhook → no second receipt and no second delivery
- [ ] SES failure → retry → submitted
- [ ] Resend → the snapshot isn't rebuilt

Integrity and concurrency:
- [ ] **Payment integrity:** lines, discounts, postage and tax reconcile exactly to the amount charged
- [ ] **Concurrent finalization:** terminal and sweep at once → one receipt
- [ ] **Concurrent payment:** upsell succeeds during assembly → no payment omitted
- [ ] **Late accept:** payment after #2 → `UPD2`
- [ ] **Delayed payment:** completed-but-unpaid session → no paid receipt; `async_payment_succeeded` → receipt
- [ ] **Interrupted transaction:** Lambda dies after recording an upsell → obligation recovered
- [ ] **Concurrent email submission:** inline sender and sweep can't send the same delivery at once
- [ ] **Ambiguous SES submission:** accepted but `MessageId` unrecorded → re-sent after the lease (documented duplicate)
- [ ] **Retry exhaustion:** stops retrying, leaves the queue, visible to the merchant
- [ ] **Repeated terminal request:** refresh or revisit → nothing new
- [ ] **Tenant isolation:** a merchant can't read or resend another tenant's receipt
- [ ] **Environment isolation:** test-mode and live-mode receipts can't be confused
- [ ] **Corrected email address:** resend keeps the snapshot and records a new delivery attempt
- [ ] **Out-of-order delivery events:** an old bounce doesn't overwrite a newer delivery (Phase 1b)

## 10. Non-goals

- No per-product emails, and no marketing content in receipts beyond the existing platform footer.
- Stored `order_id`s don't change (they're the webhook and carrier idempotency keys).
- No exactly-once promise for email (§6).
