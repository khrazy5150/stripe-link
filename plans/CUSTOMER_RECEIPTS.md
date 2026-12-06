# Customer receipts

**Status:** PLANNED 2026-12-06. Decisions locked with the author the same day: **at most two emails per
order** (checkout receipt + one "We've updated your order" sent when the funnel ENDS), plan first, then
Phase 1. The "View your order" page is Phase 2.

**Why now:** the author's own prod test order (Chewy Mart, `a0ENhCrD`, 2026-12-06). The buyer paid
**$93.22** in three charges and was emailed proof of **$39.35**. The one receipt listed one item against a
total that covered two. QA had focused on the merchant's side; this is the customer's.

| Charge | Amount | What the buyer received |
|---|---|---|
| Checkout: Dog Treats $16.82 + **Puppy Dog Bowl (bump) $15.54** + postage $6.99 | $39.35 | a receipt listing **only the treats** |
| Upsell 1: Polhide Itch Chews | $16.62 | **nothing** |
| Upsell 2: Dog Pee Pads | $37.25 | **nothing** |

---

## 1. The rule

**Every successful payment is covered by a receipt the buyer receives. Not every payment gets its own email.**

- **Email #1, immediately after checkout:** every line on the checkout charge (offer, bump marked "Order
  bump", postage, tax) and the total paid. Unchanged trigger: the `checkout.session.completed` webhook.
  Server-side, so closing the browser can't prevent it.
- **Email #2, "We've updated your order", ONCE when the funnel ends:** "Your additional purchases" (each
  accepted upsell/downsell, with what each charged), then "Your complete order" (every line so far),
  "Previously paid", "Additional payments", and "Total paid for your order". Sent **only if at least one
  upsell was accepted**. A buyer who declines everything gets exactly one email.

The model is Shopify's: accepted post-purchase offers are added to the original order, not presented as
new orders. Stripe's guidance applies too: confirmations come from server-side events, not from the buyer
reaching a page.

## 2. When does the funnel "end"? (measured, not assumed)

The server already sees every step. Accept and decline both go through
`GET /pages/{page_id}/post-checkout/next?outcome=…&session_id=…` (`handlers/post_checkout.py`), which works
out the next step. Every path to the end of the funnel is a redirect to the thank-you step
(`next_step_id == "thank_you"`, `{page_id}__thank_you`, or the `checkout=success` fallback). So:

1. **Terminal signal (normal case):** when `post_checkout` resolves to the thank-you step for a
   `session_id`, mark that order group's funnel **ended**. If it has accepted upsells, enqueue email #2.
   No new route; one keyed write on a path that's already a redirect.
2. **Quiet-window fallback (abandoned funnel):** the buyer closes the tab on upsell 2. The existing 5-minute
   `StripeWebhookFunction` sweep (FeeReconciliationSweep) sends email #2 for any order group with
   accepted upsells, no terminal signal, and no activity for **15 minutes**. Its first upsell charge is
   still covered, just later.
3. **Late accept after #2 was sent** (the buyer goes back and accepts again): the payment must still get a
   receipt, so it gets its own "updated order" email. That breaks the two-email limit only when the
   buyer's own action forces it. This edge case is documented here so it's handled deliberately.

## 3. Engineering requirements (the author's list) → design

| Requirement | Today | Design |
|---|---|---|
| Server-side payment confirmation | ✅ webhook for checkout; upsells charged by our server | unchanged; email #2 is triggered by `post_checkout`/sweep, never the browser |
| Idempotency | ⚠️ Stripe event dedup only; nothing records a receipt was sent | receipt record created with a **conditional put** (`attribute_not_exists`) keyed by a deterministic `receipt_id`; a retried webhook finds it and skips |
| Unique receipt ID | refs exist: `a0ENhCrD`, `-U1`, `-U2` | `receipt_id` = `rcpt_<order short ref>` for #1, `rcpt_<ref>-UPD<n>` for #2; each lists the payment ids it covers |
| Shared order ID | upsell orders carry the parent's `session_id` | the **order group** = parent `order_id`; email #2 is built from the group |
| Immutable receipt snapshot | ❌ built at send time, discarded | the receipt record stores the lines, amounts, recipient and subject **as sent**; resend re-sends the snapshot and never rebuilds it |
| Persistent email queue | ❌ a failed send is logged and lost | **transactional outbox:** the receipt record (`status=pending`) is written in the SAME `TransactWriteItems` as the order it covers. An inline attempt follows; the 5-minute sweep retries `pending`/`failed` with backoff up to N attempts, then `status=failed` (surfaced to the merchant) |
| Delivery tracking | ⚠️ `jb-delivery` sends counts to CloudWatch only; no per-message record | store the SES `MessageId` and tag each send `receipt_id`. **Phase 1b:** add an EventBridge destination to `jb-delivery` and a rule on an existing function that marks the receipt `delivered`/`bounced`/`complained` |
| Resend receipt | ❌ | merchant action on the order drawer: re-sends the stored snapshot to the same or a corrected address, charges nothing, logs the resend on the record |
| Secure order link | ❌ | **Phase 2:** signed, expiring link (the tip-jar manage-link pattern, `mint_tip_manage_link`) to a read-only "View your order" page showing the latest complete order. Until it exists, the button is omitted, not stubbed |

**Outbox without streams:** the textbook outbox drains through a DynamoDB stream. There are no streams in
this stack, and the template is ~3 KB from CloudFormation's 1 MB transform limit
(memory: transform budget). The equivalent here is "write it atomically, try immediately, sweep the
stragglers". It needs no stream, no queue and no new function.

## 4. Where the receipt records live

**A new `ReceiptsTable`, not the orders table.** Measured: order items are keyed `PK=TENANT#{t}#{mode}`,
`SK=<order_id>` with no type prefix. `list_for_tenant` reads the whole partition, and `scan_type` sweeps
read the whole table. A receipt item in that table would show up as an order on the dashboard and in
fee reconciliation. Keys: `PK=TENANT#{tenant}#{mode}`, `SK=<receipt_id>`, plus a sparse GSI on
`status=pending|failed` so the sweep never scans the table.

Cross-table `TransactWriteItems` (order + receipt) is supported by DynamoDB.

**Budget:** the table, one shared `ManagedPolicy` grant (`- !Ref ReceiptsAccessPolicy`, the pattern from
2026-12-06) and env vars on ~4 functions (StripeWebhook, Upsell, PostCheckout, Orders). **Measure the
transform before writing code.** If it doesn't fit, freeing budget is step zero, not an afterthought.

## 5. Phases

**Phase 1: every payment has a receipt** (this plan's first build)
1. Email #1 lists every `line_items` entry (bump labelled "Order bump"), plus postage and tax, so the lines
   add up to the total. The data is already on the order: `is_order_bump`, `shipping_amount`,
   `tax_amount`.
2. `ReceiptsTable` + outbox write + inline send + sweep retry + idempotent conditional put.
3. Email #2 built from the order group; terminal signal in `post_checkout`; 15-minute quiet-window
   fallback in the 5-minute sweep; the late-accept case from §2.3.
4. Snapshot stored per receipt; SES `MessageId` recorded.
5. Merchant **Resend receipt** on the order drawer (re-sends the snapshot).
6. Tests: the `a0ENhCrD` shape end to end (checkout+bump → 2 upsells → terminal → exactly 2 emails; the
   second sums to $93.22), abandoned funnel, decline-all (1 email), duplicate webhook (no second email),
   SES failure → retry → sent, and resend doesn't rebuild.

**Phase 1b: delivery tracking.** EventBridge destination on `jb-delivery` and a rule that updates the
receipt by `receipt_id` tag. Merchant sees Delivered / Bounced / Complained on the order.

**Phase 2: "View your order".** Signed link plus a read-only page showing the latest complete order. Then
add the button to both emails.

**Phase 3: refund receipts.** Same model: a refund is a payment event and gets a receipt.

## 6. Non-goals

- No per-product emails, and no marketing content in receipts beyond the existing platform footer.
- The stored `order_id`s don't change (they're the webhook and carrier idempotency keys).
- Subscription renewal receipts keep their current path. They can move onto the outbox later; they're
  already one email per payment.
