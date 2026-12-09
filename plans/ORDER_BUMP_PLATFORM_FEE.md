# Order bumps: collect the platform fee (A recorded, B1 on-page selection, C TEST cleanup)

Status 2026-12-09: **A built and on dev** (`0ab68c38`). **B1 is a proposal for review; nothing is built.**
**C waits on A in prod.** Payment Method Settings Phases 4 and 5 are paused until this is resolved.

## 0. The defect (investigation, 2026-12-09, `plans/TODO.md`)

- **Fee.** Checkout fixes `payment_intent_data[application_fee_amount]` when it creates the session, from the
  landing subtotal (`checkout.py`, `resolve_offer` resolves landing items only). Bumps are Stripe
  `optional_items` the buyer ticks afterwards, so **Stripe collects no platform fee on bump lines**.
- **Recording.** The webhook recomputed the policy fee from `amount_total − shipping` (bumps included), and the
  true-up kept it as "exact". So orders and the ledger recorded a fee nobody collected, and understated the
  tenant's payout by the same amount.
- **Evidence.** 6 of 6 prod TEST bump orders and 5 of 5 dev TEST bump orders; every order without a bump agrees.

## A. Record what Stripe collected (built, dev)

**Change.** `domain/fee_reconciliation.true_up` (the webhook's `true_up_fees` delegates to it):

| Field | Meaning |
|---|---|
| `platform_fee` | what Stripe **collected**, from the settled balance transaction; used for payout, ledger and reports |
| `platform_fee_expected` | our pricing's figure; set at the first estimate and never overwritten |
| `platform_fee_discrepancy` | expected − collected (positive = under-collected) |
| `platform_fee_source` | `expected` until Stripe states the fee, then `balance_transaction` |

- **Silence is never zero.** An unsettled or unexpanded balance transaction keeps the expected fee, with
  `fees_source: estimate` and `platform_fee_source: expected`.
- **A settled transaction with no application-fee line is a confirmed zero.** `fees_from_balance_transaction`
  now states `platform_fee` once the transaction itemizes its fees.
- **Idempotent.** A later empty answer does not undo a confirmed one.
- **Consistency.**
  - The ledger entry is built from the order's `fees`, so it carries the collected fee.
  - The sweep restates the order and its ledger entry together, and logs `PLATFORM FEE SHORTFALL` per corrected
    order.
  - The audit (`reconciliation.audit`) compares the ledger with the same balance transaction, so it agrees.
- **Displays.**
  - Order drawer: Platform / Net payout come from the order, plus a new "Estimated. These update once Stripe
    settles the payment." line while `fees_source` is `estimate`.
  - Reports read ledger totals.
  - The discrepancy is not shown to tenants: it is the platform's shortfall, not theirs to act on.
- **Not affected.** Booking appointments (`persist_appointment_paid`) record the policy fee with no true-up, as
  before. They have no bumps, so checkout's fee equals the policy fee.

**Tests.** `tests/test_platform_fee_collected.py`:
- true-up cases: bump, no bump, unsettled, missing platform answer, confirmed zero, idempotence;
- card, Link and Klarna, each with and without bumps, end to end through the webhook to the order, the ledger
  and the audit;
- one-click purchases trued up by the sweep, with and without a shortfall.

Five existing exact-dict tests gained the two provenance keys; their figures are unchanged.

Full suite: **10,232 passed, 3 skipped, 1 deselected** (video gallery).

**Dev.**
- Deployed `UPDATE_COMPLETE`, **+0 bytes, +0 resources** (620,192 bytes, 321 resources, NORMAL); dashboard
  deployed.
- Read-only replay of the new true-up against Stripe's real balance transactions:

| Env | Order | Stored fee / payout | Stripe collected | New fee / expected / discrepancy / payout |
|---|---|---|---|---|
| dev | 586173f0 `a01WyqiF` | 389 / 7131 | 148 | 148 / 389 / 241 / 7372 |
| dev | d831c360 ×4 | 295 / 5226–5409 | 230 | 230 / 295 / 65 / +65 each |
| prod TEST | 586173f0 ×4 ($68.20) | 306 / 6075–6286 | 147 | 147 / 306 / 159 / +159 each |
| prod TEST | 586173f0 `a0ENhCrD` | 162 / 3629 | 84 | 84 / 162 / 78 / 3707 |
| prod TEST | 586173f0 `a0L7075l` | 224 / 4780 | 147 | 147 / 224 / 77 / 4857 |

## Temporary mitigation for the exposed live merchant (until B1)

**Measured exposure: none reachable today.**
- Tenant `b8018310…` has one live offer with bumps (`offer_aBMzdW076Ue`). Its page `page_8SuojxwXHcV` is a
  **draft**: its main artifact is gone from the bucket, and its link `0at33GTBiIy` returns 404.
- Their only published live page uses `offer_BzRQIv5tkpa`, which has no bumps.
- A cart is tied to the offer of the page that created it.
- No live order has ever included a bump.

**Recommended (no merchant change):**
1. Deploy A to prod. If the merchant republishes before B1, their payout figures are then correct, and the only
   loss is the platform's ~5% fee on bump lines, logged per order as `PLATFORM FEE SHORTFALL`.
2. Watch for exposure: a live checkout session created with `optional_items` (a log query, or a weekly check of
   live published pages whose offer has bumps).

**Available only with your authorization:** a platform guard that stops emitting `optional_items` in live mode
until B1 ships. It would remove bumps from that merchant's checkout if they republish, so it changes their
buyers' experience and needs your approval, and ideally theirs.

## B1. Bump selection on our page, before the Checkout Session (proposal, not built)

### B1.1 Buyer UI

```
┌──────────────────────────────────────────────┐
│  Freeze-Dried Beef Liver Dog Treats   $29.31 │
│  ...existing price card / tiers...           │
├──────────────────────────────────────────────┤
│  Add to your order                           │
│  ┌───┐                                       │
│  │img│ ☐ Puppy Dog Bowl              +$15.54 │
│  └───┘   Short product description           │
│  ┌───┐                                       │
│  │img│ ☐ Bouncing Ball for Dogs      +$16.36 │
│  └───┘   Short product description           │
├──────────────────────────────────────────────┤
│  Shipping to 90210   USPS Ground   $6.99     │  ← re-quoted when a box changes
│  Total                              $36.30   │
│  [            Buy now            ]           │
└──────────────────────────────────────────────┘
```

- **Copy.** "Add to your order", product name, price as "+$x". Buyers never see "order bump"
  (`feedback_customer_vs_merchant_terminology`).
- **Never pre-ticked.** A real `<input type="checkbox">` with a `<label>`, keyboard reachable.
- Image and description come from the product; no new tenant fields.
- **Updates on tick.** The displayed total updates; for a physical bump the shipping element re-quotes, and Buy
  stays disabled while a quote is in flight.
- **Hidden when redundant.** A bump whose product is already the selected landing item is not shown.
- **Cart (listicle) drawer:** the same block above its checkout button.

### B1.2 Request

- **Single offer.** The CTA href gains `bumps=<price_id>,<price_id>`: **our** price IDs, never Stripe's.
- **Cart.** `POST /cart/checkout` gains `bumps: [price_id, ...]`.
- **Quote.** `GET /shipping-quote` gains the same `bumps`, so the quote covers the parcel actually being bought.

### B1.3 Server-side validation (checkout and cart)

- Every requested ID must be a checkout-stage opportunity of **this** offer.
- Each must be in the same Stripe mode, on an active product, with a price whose context is `order_bump`.
- Duplicate IDs collapse; quantity is 1 each.
- A bump whose product is already a purchased landing line is dropped.
- Anything else is refused with 409 `bump_unavailable` and a buyer message ("One of the add-ons is no longer
  available. Please review your order."). The page re-renders without it, so the buyer is never charged for
  something they didn't see, or denied it silently.
- The browser never sends an amount. Price, fee and shipping are all resolved server-side.

### B1.4 Pricing and the platform fee

- Chosen bumps become ordinary resolved lines (`resolve_offer` extended to fold in chosen checkout-stage items
  with the `order_bump` price context; `pricing.merge_resolved_offers` exists, unused, and is the starting point).
- So `resolved.subtotal`, and therefore `build_fee_context` → `application_fee_amount`, **includes the bumps**.
- After A, the order shows `platform_fee_discrepancy: 0`, which is the proof B1 works.
- Bump lines use inline `price_data` at the price's `unit_amount`, so a Stripe sync is no longer required for a
  bump. Postage moves into the shipping line (B1.5).
- No platform fee is removed from bumps; no manual capture.

### B1.5 Shipping recalculation

- **Quote and checkout fingerprint.** Chosen physical bumps join the quote's `items` and the packed parcels
  (`_quote_parcels`) on both sides.
  - The fingerprint (shipping_quotes.py) then matches on both sides; a mismatch re-quotes, as today.
  - The free-over-threshold rule counts bump merchandise.
- **Address collection.** `collect_shipping`, `shippable_units` and `collect_shipping_for` count a physical
  bump, so a digital main item with a physical bump still collects an address.
- **`shipping_surcharge` is retired for on-page bumps.**
  - Postage is quoted with the parcel, so folding it into the price would charge it twice.
  - Stored surcharge values are kept (no data migration) but ignored for new sessions.
  - The dashboard's "Extra postage for this bump" field is replaced by a note: "Postage for add-ons is now
    included in the shipping quote."
- **One-click purchases after checkout.** `upsell.box_so_far` stops adding ticked bumps separately when the
  session's quote already contained them (new session metadata `bumps_in_quote=1`); otherwise the bump would be
  counted twice.
- Interaction with the open HIGH item "carrier shipping without a quote": B1 makes the quote cover bumps;
  requiring a quote stays that item's work.

### B1.6 Webhook and records

- **Bump detection.** Bumps are detected from new metadata `order_bump_price_ids` (our IDs) instead of Stripe
  optional price IDs. Lines keep `is_order_bump`, so Reports' `bump_gross` and the receipts are unchanged.
- **COGS.** Comes from `cogs.items_cogs` over the resolved lines. The separate `bump_cogs`/`purchased_bumps` path
  applies only to legacy sessions, so a cost is never counted twice.
- **Postage.** `bump_shipping_amount` is 0 for new sessions; their postage is in `shipping_amount`.
- **Legacy sessions keep working.** The old `order_bump_ids` / `order_bump_shipping` metadata stays readable.

### B1.7 Dynamic payment methods

- No change. Checkout still sends no `payment_method_types`; Stripe chooses methods for the session's total and
  currency.
- A larger total can make a BNPL method eligible or ineligible; that is Stripe's decision, as for any total.

### B1.8 Duplicate offers

- **Never on the page and in Stripe at once.** After the cutover the server never emits `optional_items`, so a
  bump cannot be offered both on our page and again on Stripe's page.
- **Not a bump for something already being bought** (B1.1, B1.3).
- **One-click offers:** the post-purchase step skips a product already on the order (landing line or bump), so
  the buyer is not offered by one-click what they just added. This is a new filter in the funnel step
  resolution (`domain/funnels.py`).
- **Dashboard.** Configuration stays the same (a product price with the `order_bump` context). Saving an offer
  whose bump product is also its only landing product shows a warning (non-blocking, as today's sync hint).

### B1.9 Existing published pages and republishing

A published page carries its own frozen checkout script with no version marker. So:
- **Cutover in one release.** Deploy the server and the new runtime together. From that release the server
  never emits `optional_items`.
- **Republish immediately** every published page whose offer has bumps, re-putting the page doc as
  `sites._republish_page` does. Measured 2026-12-09:
  - prod: 1 (author's TEST `page_Eg2rPtBzmEh`);
  - dev: 4 (`page_lZZey7IlxmI` live and test, `page_BERqs2UlMBC`, `page_Q0B1krILNGN`).
  - The script lists them at run time; dry-run first.
- **Between deploy and republish**, an old cached page's checkout simply has no add-ons (they are optional). It
  can never charge for an unselected bump.
- The merchant's draft page gets the new runtime whenever they publish.

### B1.10 Out of scope, stated

- **Subscription checkouts with bumps.** `application_fee_percent` applies to renewals too, and a one-time bump
  folded into the first invoice changes the percentage. B1 offers bumps on one-time (payment-mode) checkouts;
  on a subscription offer the bump block is not rendered until a separate decision.
- Coupons apply to all lines as Stripe applies them today; the fee rule for discounted sales is unchanged.

### B1.11 Phasing and tests (on approval)

1. **Server:**
   - validation;
   - resolution and fee;
   - shipping (quote and checkout fingerprint);
   - webhook detection, COGS and postage;
   - the one-click filter.
   Tests: each B1.3 refusal, fee includes bumps (payment mode), quote/checkout fingerprint agreement, a physical
   bump on a digital item collects an address, no `optional_items`, no double postage, no double COGS, legacy
   session still parsed.
2. **Runtime UI** (single offer and cart) and the quote request. Tests: rendered block, no buyer-facing "order
   bump", never pre-ticked, href and body carry `bumps`.
3. **Dashboard:** surcharge note, duplicate-role warning.
4. **Cutover:** deploy, republish the listed pages, then verify with dev TEST checkouts (card, Link, Klarna),
   each with discrepancy 0.

Retired tests, each replaced in the same commit: `test_checkout_emits_order_bump_as_optional_item`,
`test_checkout_skips_unsynced_order_bump`, `test_checkout_fee_is_on_base_subtotal_not_optional_bump` (its
replacement asserts the fee **includes** the bump), and the surcharge-in-price tests that only guard the
optional-items path.

**Capacity.** No new route, function, table or env var is expected (the request gains a parameter). Measured
when built.

## C. TEST-mode correction (after A is in prod; dry run first; approval before executing)

- **Scope**, verified read-only on 2026-12-09:
  - 6 prod TEST orders (tenant 586173f0) and 5 dev TEST orders (586173f0 ×1, d831c360 ×4);
  - the live scope is zero.
- **Method.** A script re-runs `true_up` on each TEST order using Stripe's balance transaction, then rewrites the
  order's `fees` and restates its ledger entry, which is the sweep's own `reconcile_order` path.
- **Safety:**
  - **Mode guard.** It refuses any key that isn't `TENANT#…#test`.
  - **Idempotent.** It skips an order whose `platform_fee_source` is already `balance_transaction` with
    discrepancy recorded.
  - **Auditable.** It writes a JSON report of before and after per order, and stamps
    `fees.corrected_by: "order-bump-fee-2026-12"` on the order.
- **Order of operations.** `--dry-run` prints the table above and changes nothing. Execution waits for approval.
