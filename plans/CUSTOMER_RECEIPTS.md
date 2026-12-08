# Customer receipts

**Status:** PHASE 0 + PHASE 1 BUILT 2026-12-08 and DEPLOYED TO DEV; verified the same day on real test-mode orders (checkout + bump + one-click upsell: both emails delivered, read correctly in Gmail and Outlook). NOT ON PROD. Customer-facing wording follows the buyer-language rule (no "order bump"/"upsell"/"funnel"; "Total paid"), commit 1d7847ae. See §13 "As built" for the places the implementation differs from the wording below, and what is still open before prod (the Klarna QA order, card brand/last-4). Revision 4 (2026-12-06) is the design. Locked: **at most two emails
per order in the normal case** (checkout receipt + one "We've updated your order" when the funnel ENDS).
Phase 0 (budget gate) comes before any code. The "View your order" page is Phase 2.

**Why:** the author's own prod test order (Chewy Mart, `a0ENhCrD`, 2026-12-06). The buyer paid **$93.22** in
three charges and was emailed proof of **$39.35**. That one receipt listed one item against a total that
covered two.

| Charge | Amount | What the buyer received |
|---|---|---|
| Checkout: Dog Treats $16.82 + **Puppy Dog Bowl (bump) $15.54** + postage $6.99 | $39.35 | a receipt listing **only the treats** |
| Upsell 1: Polhide Itch Chews | $16.62 | **nothing** |
| Upsell 2: Dog Pee Pads | $37.25 | **nothing** |

---

## 1. Objective and guarantees

> **Every confirmed successful payment must create a durable receipt obligation that remains recoverable
> until the corresponding financial documentation has been generated and submitted for delivery. Delivery
> failures must be tracked and recoverable.**

**What the architecture guarantees, stated exactly:**
- Receipt obligations are durable.
- Email submission uses persistent retries and may produce duplicates in ambiguous-send scenarios.
- Exactly-once submission and successful inbox delivery are not guaranteed.
- Exhausted retries remain visible and recoverable by the merchant.

**A precondition the receipt system can't provide itself:** a receipt can only cover a payment the order
system has recorded. §4 closes the gap where Stripe charges and our record of it is lost.

## 2. What the buyer receives

- **Receipt #1, immediately after checkout:** every line of the checkout charge (offer, bump labelled
  "Order bump", discounts, postage, tax), adding up **exactly** to the amount charged.
- **Receipt #2, "We've updated your order", when the funnel ends:** "Your additional purchases", then
  "Your complete order", "Previously paid", "Additional payments" and "Total paid for your order". Sent
  **only if** at least one upsell payment succeeded.
- **Late accept:** a payment that succeeds after receipt #2 was finalized gets another updated receipt
  (`UPD2`). The only way past two emails is the buyer's own later purchase.

**Every receipt lists its payments individually:** reference, date and time (in the store's timezone),
amount, and card brand/last-4 when Stripe provides them. Receipt #2 for `a0ENhCrD` lists all three payments.

## 3. When a payment counts as confirmed

| Source | Counts when | Status |
|---|---|---|
| `checkout.session.completed` | `session.payment_status == "paid"` | **mandatory, new.** Today a receipt is sent regardless |
| Upsell charge (`handlers/upsell.py`) | `payment_intent.status == "succeeded"` | **mandatory.** Today an upsell order is written with any status |
| Upsell attempt recovery (§4) | the recovered PaymentIntent is `succeeded` | **mandatory** |
| Subscription renewal (`invoice.paid`) | unchanged | already one email per payment; can move onto this model later |
| `checkout.session.async_payment_succeeded` / `_failed` | — | **optional hardening, not Phase 1.** Junior Bay offers no ACH/SEPA |

**Verified 2026-12-06:** Checkout offers an explicit list: card, Link, and the BNPL set (Klarna,
Afterpay/Clearpay, Affirm, Zip; `domain/bnpl.py`). Stripe confirms all of these immediately, not later.
Every stored order in dev and prod reached `paid` through the existing flow; none ever arrived unpaid.
**Phase 1 QA adds one real test-mode Klarna checkout** to prove this on our own flow. A session that
completes unpaid gets no paid receipt (mandatory). Handling one that settles later is the optional extra.

## 4. Complete payment recording (the precondition)

**The gap:** Stripe charges an upsell, then the Lambda times out or crashes before writing the order. There's
no order and no obligation, so the receipt sweep has nothing to find. DynamoDB transactions can't make a
Stripe call atomic with a database write.

**What exists (measured):**
- **Upsell charges are already idempotent at Stripe.** Key `upsell:{tenant}:{session}:{offer}:{sequence}`;
  the order id `order_{session}_upsell_{sequence}` is derived before the charge and stamped on the
  PaymentIntent as `metadata[order_id]`. A retried request can't charge twice.
- **There's an orphan-charge detector** (`fee_reconciliation._report_orphan_charges`,
  `domain/orphan_charges.py`). Every 5 minutes it lists each tenant's Stripe charges (15 minutes to 6
  hours old) and notifies about any charge with no order. **It detects; it doesn't recover.**
- **Checkout** is covered by Stripe's webhook retries (up to 3 days) plus that detector.

**What Phase 1 adds: a persistent payment attempt** (a transactional outbox the other way round):

1. **Before calling Stripe**, the upsell writes an `attempt` onto the order group: `{sequence, order_id,
   idempotency_key, order_draft (the order record minus the payment result), claim_token, lease_until,
   started_at, state = open}`. This is also the **in-progress lease** that finalization respects (§6), with
   an ownership token. The write is **conditional on there being no unresolved attempt** (§4a).
2. **After Stripe responds:** first persist the actual `payment_intent_id` on the attempt (token-matched,
   one small update), so recovery can retrieve it directly if anything after this point fails. Then, if
   `succeeded`, `record_upsell_payment()` runs one transaction: put the order, register the payment (§5),
   increment `payment_version`, mark the attempt resolved **only if its claim_token matches**, and stamp
   `last_activity_at`.
3. **Stripe declines:** the attempt is closed (token-matched); no obligation.
4. **Recovery (receipt sweep).** An attempt that is still unresolved after its lease has expired is
   **recovered, not presumed failed**. An expired lease only means the original worker is no longer
   considered active; it says nothing about the payment. Recovery first **acquires its own claim token**
   on the attempt (condition: `lease_until < now`), then looks for the payment:
   - **`payment_intent_id` persisted** → retrieve that PaymentIntent directly (strongly consistent).
   - **Not persisted** (the original response was lost) → search the connected account's PaymentIntents
     for `metadata[order_id]` within the attempt's time window. **Search results aren't strongly
     consistent, so a miss isn't proof that no payment happened.**

   | Recovery result | Action |
   |---|---|
   | Confirmed `succeeded` | `record_upsell_payment()`, the same function as step 2, from `order_draft` |
   | Confirmed failed / `canceled` / `requires_payment_method` | close the attempt; no obligation |
   | `processing` | keep it; re-queue and look again next pass |
   | Stripe API unavailable / error | keep it; retry with backoff. **Never close on an error** |
   | Not found | keep searching within the 24-hour recovery window |
   | Still unresolved after 24 hours | **escalate:** `state = exception`, a platform notification and a visible reconciliation exception. Never silently dropped |

5. **Backstop unchanged:** the orphan detector still reports any unrecorded charge on any path. It stays a
   detector, because only the attempt knows what the charge was *for*.

### 4a. Attempt states and overwrite protection

`open` (lease held) → `resolved` | `closed` | `exception`. An attempt is **unresolved** while it's `open`,
whether its lease is live or expired.

- **An unresolved attempt can't be replaced.** A new upsell request on a group with one is refused
  ("Your previous payment is still being confirmed"). It doesn't overwrite it, even if the earlier lease
  has expired.
- **An expired lease permits recovery, not deletion or replacement.**
- **Every modification of an attempt is token-matched.** The original worker, the recovery worker and a
  late-returning original can't clear each other's work.
- **`exception`** stops automatic recovery and no longer blocks the group (§6b), but it stays on the
  record and in the reconciliation exceptions view until an operator resolves it. If that turns out to
  be a real payment, it's recorded through `record_upsell_payment()` and receipted by the late-accept path.

## 5. Idempotency, three independent levels

| Level | Unique identity | Enforced by | Prevents |
|---|---|---|---|
| **Payment** | mode + connected account + `payment_intent_id` | `group.payments.<pi>` written with `attribute_not_exists` in the recording transaction | the same payment advancing `payment_version` twice (duplicate webhook, a retried upsell request, recovery racing the inline path) |
| **Receipt** | full internal parent `order_id` + receipt revision (`CHECKOUT`, `UPD<n>`) | `attribute_not_exists` on the receipt item | duplicate financial documents |
| **Delivery** | `delivery_attempt_id` + per-claim `claim_token` | claim/record conditions (§7) | two invocations submitting the same email at once |

Verified: order ids are already deterministic (`order_{session}` and `order_{session}_upsell_{n}`), and
the upsell's Stripe idempotency key stops a retried request from charging twice. The payment-level
check above is the one piece missing; no other record is needed.

## 6. Receipt creation

### 6a. Receipt #1: in the checkout transaction

The webhook writes, **in one `TransactWriteItems`**:
1. the checkout order;
2. the group: `payment_version = 1`, `receipted_version = 1`, `receipt_revision = 0`,
   `payments.<pi>` (condition `attribute_not_exists(group)`, so a redelivered webhook cancels as
   already done);
3. the immutable `CHECKOUT` receipt snapshot;
4. delivery attempt 1, `pending`, on the queue with `next_attempt_at = now`.

Then it tries the send inline. If the Lambda dies anywhere after the commit, the delivery is already
queued and due **immediately**, with no quiet window and no risk of being merged into a combined receipt.

### 6b. Consolidated receipts: `finalize_receipt(group)` (UPD only)

Both the terminal signal (`post_checkout`) and the sweep call this one function, for `UPD<n>` receipts
only. Snapshot building and delivery are shared with 6a; there's no second generation path.

```
finalize_receipt(group):
  read group (consistent) -> v = payment_version, a = last_activity_at, e = funnel_ended_at
  if v == receipted_version: return                       # nothing owed
  if attempt unresolved (open, live OR expired): return   # resolve/reconcile the payment first
  if not e and a > now - 15min: return                    # quiet window not yet over
  snapshot = build(group.payments up to v)                # lines + per-payment refs/dates + totals
  TransactWriteItems (3 operations, all or nothing):
    1 Update group  SET receipted_version = v, receipt_revision += 1, REMOVE queue keys
                    CONDITION payment_version = v              # no payment landed meanwhile
                          AND receipted_version < v            # nobody finalized it first
                          AND last_activity_at = a             # no decline/accept/visit meanwhile
                          AND (funnel_ended_at exists OR last_activity_at <= now - 15min)
                          AND (no attempt OR attempt.state <> open)   # never over an unresolved attempt
                    (the condition guarantees no unresolved attempt, so removing the queue keys is safe)
    2 Put receipt   UPD<rev>, immutable snapshot      CONDITION attribute_not_exists
    3 Put delivery  attempt 1, pending, queue keys, next_attempt_at = now
```

The quiet window is **re-checked inside the transaction** (`last_activity_at = a`), so a decline or
other non-payment activity between the read and the commit cancels it. A version check alone would miss it.

**Group queue eligibility:** `actionable = receipt_owed OR unresolved_payment_attempt`. These are two
independent reasons for the sweep to visit a group. A group at `payment_version = 1, receipted_version = 1`
with an `open` attempt owes no receipt yet, but still needs payment recovery, so it stays queued.
- **`next_attempt_at`** = the earliest due time across both reasons: the attempt's `lease_until` (or its
  recovery backoff), and for an owed receipt `last_activity_at + 15 min`, or `now` once `funnel_ended_at`
  is stamped. So an **ended, owed group is immediately eligible**, including after an interrupted
  finalization. It's re-keyed on every activity and every attempt change.
- **Queue keys are removed only when neither reason remains.** Finalization removes them in its own
  transaction, which is safe because its condition already excludes an unresolved attempt. Resolving or
  closing an attempt removes them only if no receipt is owed; otherwise it re-keys the group for
  finalization. Escalating to `exception` drops the attempt reason, so an owed receipt can then be finalized.

**The terminal route is a GET.** Refreshes, revisits, prefetching and link scanners only stamp
`funnel_ended_at` (idempotent) and call `finalize_receipt`, which is a no-op once nothing is owed. It
never authorizes or initiates a payment, and never finalizes over an unresolved attempt.

**Transaction cancellation is classified, not swallowed.** `CancellationReasons` are inspected:
- `ConditionalCheckFailed` is expected (another caller won, a payment arrived, or there was activity):
  return quietly; the sweep revisits.
- `TransactionConflict` / throttling is transient: leave it queued and retry with backoff.
- `AccessDenied`, `ValidationException` or anything else is logged at ERROR **and** raised as a platform
  notification. A permissions fault must not look like ordinary contention.

## 7. Delivery: receipt ≠ email

**Receipt** (`RECEIPT#…`): immutable financial snapshot; never changes after creation.
**Delivery attempt** (`DELIVERY#…`, a typed record in the same table): recipient, `delivery_attempt_id`,
SES `MessageId`, reason (`initial` / `retry` / `resend` / `corrected_address`), timestamps and its own
status. Merchant resends and corrected addresses create **new** delivery attempts against the same snapshot.

```
claim:  token = new uuid
        Update delivery SET state = sending, claim_token = :token, lease_until = now + 2min,
                            next_attempt_at = now + 2min            # stays on the queue while sending
        CONDITION next_attempt_at <= now
              AND (state = pending OR (state = sending AND lease_until < now))
send:   SES SendEmail, tags: receipt_id, delivery_attempt_id, tenant, mode
record: Update SET state = submitted, ses_message_id, submitted_at, REMOVE queue keys
        CONDITION claim_token = :token                               # an expired holder can't write
fail:   Update SET state = pending, attempts += 1, next_attempt_at = now + backoff(attempts)
        (after N attempts: state = failed, REMOVE queue keys, notify the merchant)
        CONDITION claim_token = :token
```

- **An expired `sending` lease stays discoverable:** `next_attempt_at` equals `lease_until`, so the sweep
  finds it once the lease lapses.
- **Documented limitation:** if SES accepts and the Lambda dies before recording the `MessageId`, the lease
  lapses and the sweep re-sends. A duplicate is preferred over a missing receipt.
- **Ordering, on purpose:** a `UPD` delivery isn't claimable while its group's `CHECKOUT` delivery is still
  `pending`/`sending`. The claim transaction carries a `ConditionCheck` on that item. If the checkout
  delivery has **permanently failed**, the UPD sends anyway, because it lists the complete order and is
  the better document to reach the buyer. **The guarantee is submission order, not arrival order:**
  Junior Bay submits the checkout receipt before the updated receipt, except when checkout receipt
  submission has permanently failed. Recipient mail servers may deliver messages out of order.
- **Phase 1b delivery events:** an EventBridge destination on `jb-delivery`. The handler finds the attempt
  by its `delivery_attempt_id` tag, checks tenant and mode from the tags, and updates **that attempt only**.
  An old bounce for attempt 1 can't overwrite attempt 2's `Delivered`.

## 8. `ReceiptsTable`

**Separate from the orders table.** Measured: order items are keyed `PK=TENANT#{t}#{mode}`, `SK=<order_id>`
with no type prefix. `list_for_tenant` reads the whole partition and `scan_type` sweeps the whole table.
Also, **four writers rewrite the parent order wholesale** (`refunds.py`, the webhook's dispute/renewal paths,
`fee_reconciliation.py`), so group state stored on the order would be erased by a stale `put`.

| Record | PK | SK |
|---|---|---|
| Order group (incl. payments, attempt) | `TENANT#{tenant}#{mode}` | `GROUP#{full parent order_id}` |
| Receipt | `TENANT#{tenant}#{mode}` | `RECEIPT#{full parent order_id}#{CHECKOUT\|UPD<n>}` |
| Delivery attempt | `TENANT#{tenant}#{mode}` | `DELIVERY#{receipt key}#{n}` |

- Ids come from the **full internal order id plus revision**; the 8-character short ref is display only.
- **Retry queue = a sparse GSI by construction:** actionable items carry `GSI1PK = RECEIPT_QUEUE`,
  `GSI1SK = {next_attempt_at}#{key}`. Writers **remove** both when the item stops being actionable. The
  sweep queries `GSI1SK <= now` and never scans. Groups (queued while `receipt_owed OR
  unresolved_payment_attempt`, §6b) and deliveries share the queue.
- **Tenant and mode isolation:** a repository that requires `tenant_id` and `mode` for every read, write and
  resend. The resend handler takes the tenant from the authenticated token, never the body. The sweep
  re-reads each queued item by its full primary key before acting.

## 9. Phases

**Phase 0: deployment gate (before any code).**

| Check | Required |
|---|---|
| Current transformed size | measured baseline (local SAM CLI + samtranslator method, 2026-12-06) |
| ReceiptsTable + GSI | in the estimate |
| One shared IAM ManagedPolicy (`- !Ref`), incl. `TransactWriteItems` across the orders and receipts tables | in the estimate; cross-table permissions verified |
| `RECEIPTS_TABLE` env var on StripeWebhook, Upsell, PostCheckout, Orders | in the estimate |
| Headroom after Phase 1 | sufficient, or freeing budget becomes the first task |

No Streams, no SQS, no new Lambda. **Receipt reconciliation is its own module.** The webhook function's
scheduled entry runs fee reconciliation and receipt reconciliation as separate steps, each in its own
try/except, so a failure in one never stops the other.

**Phase 1: every confirmed payment is recorded and receipted**
1. Paid-only check on checkout; succeeded-only on upsells.
2. Group record, payment-level idempotency (§5), receipt #1 in the checkout transaction (§6a).
3. Upsell payment attempt (overwrite-protected, token-owned, §4a) + persisted PaymentIntent id +
   `record_upsell_payment` + attempt recovery with the outcome table and 24-hour escalation to a visible
   reconciliation exception, raised through the same notifications path the orphan-charge detector uses (§4).
4. `finalize_receipt` for UPD (§6b), called from `post_checkout` and the sweep.
5. Snapshot with every line, discounts, postage, tax and the per-payment list (§2).
6. Delivery attempts with claim tokens, queue, backoff, ordering, failed surfaced to the merchant (§7).
7. Merchant **Resend receipt** / corrected address = a new delivery attempt.
8. One real test-mode Klarna checkout in QA (§3). **DONE 2026-12-08 on dev:** session `payment_status=paid`, receipt #1
   with the bump line, delivered in 1 s. Found alongside (NOT a receipts defect, pre-existing): a Klarna buyer has
   no reusable payment method, so the one-click upsell returns `409 payment_method_unavailable` before any
   attempt is recorded, and the page puts the raw message on the button. Tracked separately.
9. Tests: §10, all of them.

**Phase 1b: delivery tracking** (§7 events, per attempt).
**Phase 2: "View your order":** a signed, expiring link (the tip-jar `mint_tip_manage_link` pattern) to a
read-only page showing the latest complete order. The emails get the button then, not before.
**Phase 3: refund receipts:** same model; a refund is a payment event and gets a receipt.
**Optional hardening:** `checkout.session.async_payment_succeeded` / `_failed` handlers.

## 10. Acceptance tests (all required before prod unless marked)

Journeys:
- [ ] `a0ENhCrD` shape: checkout + bump → 2 upsells → terminal → exactly 2 emails; #2 totals $93.22 and
      lists 3 payments with refs and dates
- [ ] Decline everything → exactly 1 email
- [ ] Abandoned funnel → #2 sent by the sweep after the quiet window
- [ ] Duplicate webhook → no second receipt, no second delivery
- [ ] SES failure → retry → submitted
- [ ] Resend → the snapshot isn't rebuilt

Integrity and concurrency:
- [ ] **Payment integrity:** lines, discounts, postage and tax reconcile exactly to the amount charged
- [ ] **Concurrent finalization:** terminal and sweep at once → one receipt
- [ ] **Concurrent payment:** upsell succeeds during assembly → no payment omitted
- [ ] **Late accept:** payment after #2 → `UPD2`
- [ ] **Unpaid completion:** `checkout.session.completed` with `payment_status != "paid"` → no paid receipt
- [ ] **Interrupted transaction:** Lambda dies after recording an upsell → obligation recovered
- [ ] **Concurrent email submission:** inline sender and sweep can't send the same delivery at once
- [ ] **Ambiguous SES submission:** accepted but `MessageId` unrecorded → re-sent after the lease (documented duplicate)
- [ ] **Retry exhaustion:** stops retrying, leaves the queue, visible to the merchant
- [ ] **Repeated terminal request:** refresh or revisit → nothing new
- [ ] **Tenant isolation:** a merchant can't read or resend another tenant's receipt
- [ ] **Environment isolation:** test-mode and live-mode receipts can't be confused
- [ ] **Corrected email address:** resend keeps the snapshot and records a new delivery attempt
- [ ] **Out-of-order delivery events:** an old bounce doesn't overwrite a newer delivery (Phase 1b)

Revision 3 additions:
- [ ] Checkout commits, Lambda crashes before email submission → receipt #1 immediately recoverable
- [ ] Receipt finalization commits, Lambda crashes before submission → initial delivery already exists
- [ ] Stripe charges an upsell, Lambda crashes before recording the order → payment and obligation recovered
- [ ] Same PaymentIntent processed twice → `payment_version` increments once
- [ ] An expired lease holder tries to update a delivery claimed by another invocation → rejected
- [ ] Funnel activity during quiet-window finalization → premature receipt prevented
- [ ] Ended group still owed after an interrupted finalization → immediately eligible next sweep
- [ ] Receipt #1 pending when #2 becomes ready → #2 waits for #1 (or sends if #1 permanently failed)

Revision 4 additions:
- [ ] An unresolved payment attempt can't be overwritten by another upsell request
- [ ] A group with no outstanding receipt but an unresolved payment attempt stays discoverable by the sweep
- [ ] An expired payment lease triggers recovery rather than treating the payment as failed
- [ ] A Stripe API outage during recovery doesn't close or discard the unresolved attempt
- [ ] An attempt still unresolved after 24 hours becomes a visible reconciliation exception, not dropped
- [ ] Recovery with a persisted `payment_intent_id` retrieves it directly; without one, a search miss
      inside the window keeps searching
- [ ] Each enabled payment method (card, Link, Klarna, Afterpay/Clearpay, Affirm, Zip) generates a receipt
      for the correct confirmed amount (test mode, per method enabled on the test account)
      — card + Klarna verified on dev 2026-12-08; Link, Afterpay/Clearpay, Affirm, Zip not yet run

Optional (with the hardening): `async_payment_succeeded` → receipt; `async_payment_failed` → none.

## 11. Review checklist (revision 3)

| Required change | Priority | Where |
|---|---|---|
| Atomically create checkout receipt and initial delivery | Critical | §6a |
| Atomically create updated receipt and initial delivery | Critical | §6b (3-operation transaction) |
| Recover successful but unrecorded Stripe payments | Critical | §4 (attempt + recovery; orphan detector stays as backstop) |
| Explicit payment-level idempotency | High | §5 |
| Lease ownership and queue refinements | High | §6b, §7 |
| Additional regression tests | High | §10 |
| Correct delivery guarantee terminology | Low | §1 |
| Delayed-payment handlers for unsupported methods | Optional | §3, §9 |

**Revision 4:**

| Change | Where |
|---|---|
| Recovery outcomes: direct retrieval by persisted PI id; a search miss isn't proof; errors retry; 24 hours → visible exception | §4 |
| Unresolved attempts can't be overwritten; an expired lease permits recovery only; recovery takes its own token | §4a |
| Queue eligibility = receipt owed OR unresolved attempt; never finalize over an unresolved attempt | §6b, §8 |
| Submission order, not arrival order | §7 |
| Five more acceptance tests (+2 implied by the recovery table) | §10 |

## 12. Non-goals

- No per-product emails, and no marketing content in receipts beyond the existing platform footer.
- Stored `order_id`s don't change (they're the webhook and carrier idempotency keys).
- No exactly-once promise for email submission or inbox delivery (§1).

## 13. As built (2026-12-08)

**Where it lives.** `src/stripe_link/domain/receipting/` (`writes.py` the write vocabulary, `model.py` the pure
rules, `service.py` the use cases against a `ReceiptStore` protocol); `repositories/receipts.py` (DynamoDB);
`receipt_gateways.py` (SES, notifications, Stripe); `upsell_recording.py` (ledger + customer side effects,
shared by the inline upsell and recovery); snapshot rendering in `domain/receipts.py`
(`snapshot_receipt_content`). Wired into the webhook (receipt #1, the sweep), upsell (attempts), post-checkout
(funnel end) and orders (history + `POST /orders/{order_id}/receipt/resend`, dashboard drawer "Receipts").
Tests: `tests/test_receipting.py` (every §10 item except the two below), `tests/test_receipt_wiring.py`,
`tests/test_upsell_handler.py::UpsellPaymentAttemptTests`.

**Capacity (measured, local):** app +3,771 B / +1 resource → 619,396 B / 321; data +1,244 B / +1 → 48,810 B / 48.
Both NORMAL.

**Deliberate differences from the text above:**

| Plan says | Built | Why |
|---|---|---|
| Per-field conditions (`payment_version = v`, `last_activity_at = a`, `claim_token = :t`, "no open attempt") | Every group/delivery write is conditional on `rev` = the revision it read | Optimistic concurrency subsumes all of them: ANY change since the read cancels the write. The individual checks run in Python against that exact image, where they are tested |
| `receipted_version` | `receipted_keys` (the payment keys each receipt covered) | An upsell can be recorded before its checkout's webhook arrives; a version number would then mark the upsell receipted by receipt #1. Owed = payments no receipt has covered |
| Receipt #1 only for `payment_status == "paid"` | `paid` **or** `no_payment_required` | A free / 100%-discounted order has nothing to confirm, and its receipt is how a free download link reaches the buyer. Only `unpaid` is refused |
| — | `finalize_receipt` waits (`awaiting_checkout`, rechecked every 5 min, up to 3 days) when upsells exist but receipt #1 does not | The buyer can click faster than the webhook; the update then lists the checkout as previously paid |
| — | MIGRATION: an upsell on a funnel whose checkout predates receipts seeds the group from the checkout order, marked already receipted | Otherwise the update waits 3 days for a receipt #1 that will never be written. Remove once no checkout is older than 3 days at deploy (`_seed_legacy_checkout`) |
| Terminal route finalizes | It finalizes; **the sweep sends** the update (≤ 5 min) | Sending inline would need SES plus five identity-table grants on PostCheckout |
| Upsell recorded with any status | Only `succeeded` writes an order; `processing` leaves the attempt open; a 4xx closes it; a **5xx leaves it open** | A 5xx says nothing about whether Stripe charged |
| — | Two quick "Add" clicks in an upsell carousel: the second gets 409 `payment_in_progress` | §4a: an unresolved attempt is refused, never replaced |

**Still open before prod:**
- [ ] One real test-mode Klarna checkout (§3) and the per-method check (§10 rev 4, last item): QA, not unit tests.
- [ ] Card brand/last-4 per payment (§2 "when Stripe provides them"): not captured yet. The session and the
      upsell PaymentIntent response carry only ids; it needs an expand on the charge.
- [ ] Phase 1b delivery events: SES tags (`delivery_attempt_id`, `tenant`, `mode`, `receipt`) are already sent.
