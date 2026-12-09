# Order bumps: collect the platform fee (A recorded, B1 on-page selection, C TEST cleanup)

Status 2026-12-09: **A built and on dev** (`0ab68c38`), accepted pending the dev smoke test; deploying it
does not touch historical orders (A.1). **B1 revision 2 is for review; nothing is built.** **C waits on A in
prod, dry run first.** Payment Method Settings Phases 4 and 5 are paused until this is resolved.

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

### A.1 Does the scheduled sweep correct historical orders? (clarified 2026-12-09)

**No. Deploying A does not execute Part C.**

- **The sweep only takes orders it is due to take.** `fee_reconciliation.due()` takes an order only when all of these hold:
  - its `fees_source` is still `estimate`;
  - it names a charge (a PaymentIntent or an invoice);
  - it is 180 s to 7 days old.

  An order already marked `balance_transaction` is never re-read.
- **The webhook path cannot reach old orders either.** It runs only on a new Stripe event. Events are deduplicated by event id, so a resend from Stripe's dashboard is not processed twice.
- **Measured read-only, 2026-12-09.**
  - All 11 bump orders (6 prod TEST, 5 dev TEST) are `fees_source: balance_transaction`, with no `platform_fee_expected`. So `due()` is false for every one, and they keep their old figures until C runs.
  - Prod has **no** order marked `estimate` in either mode.
  - Dev has two kinds of `estimate` order. Neither has a bump and neither can be reached:
    - test fixtures with no charge reference;
    - one unpaid checkout with no PaymentIntent (`a0eGI1o…`).
- **What A does change after deploy:** new orders only. Each new checkout, and each one-click purchase settled by the sweep, records the collected fee.
- **Ledger.** It is restated only beside an order the sweep corrects. The orphan/audit pass (`_audit_ledger`) reports and never writes.

## Temporary mitigation for the exposed live merchant (until B1)

**Decided 2026-12-09: no guard, no change to the merchant's configuration or bumps.**

- If they republish before B1 ships, the platform accepts the shortfall: about 5% of each bump line.
- After A their records are exact:
  - `platform_fee` is what Stripe collected;
  - the payout is correct;
  - the expected fee and the discrepancy are kept on the order;
  - the sweep logs `PLATFORM FEE SHORTFALL` per order.

**Measured exposure today: none reachable.**
- Tenant `b8018310…` has one live offer with bumps, `offer_aBMzdW076Ue`. Its page `page_8SuojxwXHcV` is a **draft**, and its link `0at33GTBiIy` returns 404.
- Their only published live page uses `offer_BzRQIv5tkpa`, which has no bumps.
- No live order has ever included a bump.

**Watch:** a weekly check of live published pages whose offer has bumps, and the `PLATFORM FEE SHORTFALL` log lines in live mode.

## B1. Bump selection on our page, before the Checkout Session (revision 2, for review; not built)

Direction approved 2026-12-09 with six revisions. Each is answered in its own section below:
1. promotional presentation → B1.1;
2. duplicates → B1.8;
3. subscriptions → B1.10;
4. shipping and the postcode defect → B1.5;
5. deployment and republishing → B1.9;
6. what must be preserved → B1.7 and B1.11.

### B1.0 What exists today (measured 2026-12-09)

| Env | Offer | Mode | Landing | Bumps |
|---|---|---|---|---|
| prod | `offer_1Zcbhhgv6Ab` (author, 586173f0) | live + test | one-time tiers | Puppy Dog Bowl; Bouncing Ball (surcharge $3.00) |
| prod | `offer_aBMzdW076Ue` (merchant b8018310) | live | **one-time tier (default) + monthly "Auto-Ship" subscription tier** | Bouncing Ball; Puppy Dog Bowl |
| dev | `offer_0M9d8EqfB9m` | live + test | one-time | two micro SD products |
| dev | `offer_7L4ozZoE7zh` | test | one-time | Protein Shaker Bottle (surcharge $3.00) |

- Every bump is a physical product with a one-time price, synced to Stripe.
- No configured bump has a recurring price.
- A bump is configured as `{product_id, price_id}`: a product price in the `order_bump` context. The dashboard derives one entry per product, so it cannot produce two entries for one product.

### B1.1 Buyer UI: keep the promotional nature

```
┌────────────────────────────────────────────────────┐
│  Freeze-Dried Beef Liver Dog Treats                │
│  ...existing price card / tiers...                 │
├────────────────────────────────────────────────────┤
│ ┌ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┐ │
│   ┌──────┐  ☐ Yes, add Puppy Dog Bowl              │
│ │ │ img  │    ~~$19.99~~  $15.54                 │ │
│   └──────┘    Non-slip stainless bowl, sized for   │
│ │             puppies up to 20 lb…                 │ │
│  ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─   │
│   ┌──────┐  ☐ Yes, add Bouncing Ball for Dogs     │
│ │ │ img  │    $16.36                             │ │
│   └──────┘    Short product description…           │
│ └ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┘ │
├────────────────────────────────────────────────────┤
│  Shipping to 90210   USPS Ground          $6.99    │  ← re-quoted when a box changes
│  Total                                   $36.30    │
│  [               Buy now               ]           │
└────────────────────────────────────────────────────┘
```

- **Look.** A visually distinct, accented panel: a dashed border in the page's accent colour. It is styled like an offer, not a form field.
- **Content.** It reuses what the merchant already configured, with **no new tenant fields**:

  | Element | Source |
  |---|---|
  | Image | the product's primary image (the image Stripe showed) |
  | Name | product name |
  | Offer copy | product description, trimmed to about 140 characters (the text Stripe showed) |
  | Price | the bump price's `unit_amount` |
  | Regular price, struck through | the bump price's `compare_at_unit_amount`, only when the merchant set one |

- **Label.** "Yes, add {product name}". Buyers never see "order bump" (`feedback_customer_vs_merchant_terminology`).
- **Never pre-ticked.**
  - A real `<input type="checkbox">` inside its `<label>`, keyboard reachable, with `autocomplete="off"`.
  - On `pageshow` (back-navigation from Stripe's cancel URL) the script re-reads every box. So the displayed total and the request always match what is actually ticked, even when the browser restores form state.
- **Updates on tick.**
  - The total updates.
  - For a physical bump the shipping element re-quotes, and Buy stays disabled while a quote is in flight (B1.5).
- **Cart (listicle) drawer:** the same panel above its checkout button.

### B1.2 Request

- **Single offer.** The CTA href gains `bumps=<price_id>,<price_id>`: **our** price IDs, never Stripe's.
- **Cart.** `POST /cart/checkout` gains `bumps: [price_id, …]`.
- **Quote.** `GET /shipping-quote` gains the same `bumps`, so the quote covers the parcel actually being bought.
- **Runtime marker.** A new runtime sends `bumps_ui=2` and carries `data-jb-checkout-runtime="2"` in the artifact. The republish procedure checks the marker (B1.9). The server never trusts it for pricing.

### B1.3 Server-side validation (checkout and cart): unchanged principle, prices are ours

- Every requested ID must be a checkout-stage opportunity of **this** offer.
- Each must be in the session's Stripe mode, on an active product, with a price in the `order_bump` context.
- Anything else is refused with 409 `bump_unavailable` and a buyer message: "One of the add-ons is no longer available. Please review your order." The page re-renders without it. So the buyer is never charged for something they didn't see, nor silently denied it.
- The browser never sends an amount. Price, fee and shipping are all resolved server-side from our records, as for every other line today.

### B1.4 Pricing and the platform fee

- **Bumps become ordinary resolved lines.**
  - `resolve_offer` folds in the chosen checkout-stage items at their `order_bump` price. `pricing.merge_resolved_offers` exists, unused, and is the starting point.
  - Lines keep `is_order_bump`.
- **Payment mode.**
  - `resolved.subtotal`, and therefore `build_fee_context` → `application_fee_amount`, **includes the bumps**.
  - After A, the order shows `platform_fee_discrepancy: 0`; that is the acceptance test.
- **Subscription mode:** see B1.10.
- **Line pricing.** Bump lines use inline `price_data` at the price's `unit_amount`, as landing lines already do. So a Stripe sync is no longer required for a bump to be offered.
- **Not changed:**
  - no platform fee is removed from bumps;
  - no manual capture;
  - coupons apply to all lines as Stripe applies them today;
  - the fee rule for discounted sales is unchanged.

### B1.5 Shipping: bumps in the quote, plus the missing-postcode defect

**This absorbs the HIGH item "carrier shipping charged as zero without a postcode"** (`plans/TODO.md`). That fix applies to every checkout, with or without bumps.

**One rule, enforced in two places.** A checkout whose shipping price depends on the parcel or the postcode needs a server-validated quote for **the final selected items** (landing lines + chosen bumps) and the destination. That covers a carrier-rated (`live`) zone and a box-priced zone.

- **Server (checkout and cart).**
  - Before creating the session, `shipping_quotes.validate` must pass on the quote named by `shipping_quote`. It checks:
    - the same tenant, mode and offer;
    - not expired (`QUOTE_TTL_SECONDS`, 30 min);
    - a fingerprint over the final items **including bumps** and their packed parcels;
    - the destination country and postcode;
    - the chosen service.
  - Missing, expired or mismatched → 409 `shipping_quote_required` with the reason. **Never** a session with an empty rate list, and never zero substituted for a missing carrier quote.
- **Page.** For such zones Buy is disabled until the shipping element holds a quote for the current selection: "Enter your zip code to see shipping". Ticking or unticking a physical bump invalidates the displayed quote and re-quotes.
- **Address collection.** `collect_shipping`, `shippable_units` and `collect_shipping_for` count a chosen physical bump. So a digital main item with a physical bump collects an address and needs a quote.
- **Preserved:**
  - **flat-rate zones** need no postcode and no quote, as today;
  - **free shipping**, including free-over-threshold, which now counts bump merchandise;
  - **digital-only orders** collect no address and need no quote;
  - **the destination rule.** Hosted Checkout cannot lock the address, so a buyer who types a different postcode on Stripe's page is **recorded, not blocked** (`agreed_shipping` → `destination_matches: false`) (existing rule in `shipping_quotes.agreed_shipping`).
- **`shipping_surcharge` is preserved wherever it is still meaningful.**
  - It is applied only when the session's shipping charge does **not** already include the bump's parcel: flat-rate, free, or no quote.
  - It is not applied when a carrier or box quote priced the parcel with the bump inside it. That avoids double postage.
  - Stored values are untouched. The dashboard field stays, with its help text updated: "Used only when shipping isn't calculated from the parcel."
- **One-click purchases after checkout.** `upsell.box_so_far` takes the ticked bumps from the order's lines, once. New session metadata `bumps_in_quote=1` tells it the original quote already contained them, so postage is never counted twice.

### B1.6 Webhook and records

- **Bump detection.** From new metadata `order_bump_price_ids` (our IDs), not Stripe optional price IDs.
  - Lines keep `is_order_bump`, so Reports' `bump_gross` and the receipts are unchanged.
  - The receipts' wording stays "additional purchases" / product names.
- **COGS.** Comes from `cogs.items_cogs` over the resolved lines. The legacy `bump_cogs` / `purchased_bumps` path runs only for legacy sessions, so a cost is never counted twice.
- **Postage.** `bump_shipping_amount` is the surcharge when it applied (B1.5), otherwise 0.
- **Legacy sessions keep working.** `order_bump_ids` / `order_bump_shipping` and Stripe optional-item parsing stay readable until the removal date in B1.9.

### B1.7 Preserved, explicitly

- **Dynamic payment methods.** No change.
  - Without BNPL enabled, checkout sends no `payment_method_types` and Stripe chooses.
  - With BNPL enabled, the existing list (card, link + the tenant's capability-active BNPL types for the currency) is built exactly as today.
  - Stripe still filters by the session's amount. A bump can raise the total into or out of a BNPL method's range, which is Stripe's decision for any total.
- **Tenant configurations.** No schema change and no migration. Bumps stay product prices in the `order_bump` context, and the surcharge stays.
- **Server-side price validation.** Every line, bumps included, is priced from our records. The browser sends IDs only.
- **Payment-confirmation gate.** `is_confirmed_checkout` stays the only gate. A bump line on an unconfirmed (async, e.g. Klarna) session is not fulfilled, emailed as paid or downloadable until the payment confirms, exactly like the main line.

### B1.8 Duplicates: prevent accidents, allow intent

**Prevented (accidental):**
- **On both pages at once.** After cutover the server never emits `optional_items`, so a bump can't be offered on our page and again on Stripe's.
- **The same selection twice.**
  - Repeated IDs in one request collapse to one, with quantity 1.
  - Two stored entries for the same product render once, the first.
  - Buy disables after the first click, so a double-click cannot open two sessions.
- **A stale selection.** A request naming a bump the offer no longer has is refused (B1.3), not silently kept.

**Allowed (intentional; revision 1 removed these filters):**
- **One-click offers of a product already on the order.** A merchant may offer more units of the same product after purchase; nothing in the post-purchase step filters them.
- **A bump for the same product as the landing item.** The dashboard deliberately supports "standard + order_bump" on one product ("a landing card that can also be bumped"). It is shown, because the merchant configured it.

### B1.9 Coordinated deployment and republishing

Published pages carry their own frozen checkout script. Today there is no version marker; B1.2 adds one.

1. **Before (dry run).**
   - A script lists every published page in every mode whose offer has a checkout-stage opportunity. Measured 2026-12-09:
     - prod: 1, `page_Eg2rPtBzmEh` (author, TEST);
     - dev: 4, `page_lZZey7IlxmI` live + test, `page_BERqs2UlMBC`, `page_Q0B1krILNGN`.
   - It prints the list and changes nothing.
2. **One release.** The server and the new runtime deploy together, dev first. From that release:
   - the server accepts `bumps`;
   - it never emits `optional_items`;
   - it enforces B1.5.
3. **Republish immediately.** The script re-puts each listed page doc (`sites._republish_page`), which fires the publish stream.
4. **Verify each page.** Fetch its public URL, confirm `data-jb-checkout-runtime="2"` and the panel, and record the result.
5. **Cached pages.**
   - Published artifacts are `max-age=0, s-maxage=300, must-revalidate`, and each publish invalidates the CDN. So a republished page is live in seconds, and within 5 minutes even if an invalidation fails.
   - A tab opened **before** republish runs the old script and sends no `bumps`. Its checkout has no add-ons and needs a quote under B1.5, as any checkout does. It can never charge for an unselected bump, and it loses only the chance to add one.
6. **Open Stripe Checkout Sessions** created before the release.
   - We set no `expires_at`, so Stripe expires them 24 h after creation. Until then their buyers still see Stripe's optional items.
   - A bump ticked there is recorded exactly by A, under-collected as today, and logged as `PLATFORM FEE SHORTFALL`.
   - **Not forced to expire.** `POST /checkout/sessions/{id}/expire` would break a buyer mid-payment.
   - The legacy webhook path handles them, including async payments that confirm days later.
7. **Watch.**
   - Zero sessions with `optional_items` created after the release.
   - `PLATFORM FEE SHORTFALL` only on sessions created before it.
   - Dev TEST checkouts with bumps: card, Link, Klarna, one subscription (B1.10), each with discrepancy 0 or the stated B1.10 residual.
8. **Remove the temporary code.** After 30 days with no legacy session, delete the legacy optional-item readers and their tests.
9. **Prod.**
   - The same steps, with an audited changeset (`--no-execute-changeset`) and the dashboard deploy for the help-text change.
   - The merchant's **draft** page gets the new runtime whenever they publish. Nothing is published for them.

### B1.10 Subscriptions: preserved, not removed (correction to revision 1)

**Revision 1 was wrong.**
- It would have hidden bumps on subscription offers.
- The exposed live merchant's offer has a monthly Auto-Ship tier with one-time bumps, and today checkout emits `optional_items` in subscription mode too.
- So that path is configured, although no subscription order with a bump has ever completed.

**B1 keeps it working:**
- **Line items.** On a subscription checkout, chosen **one-time** bumps become one-time `line_items` (`price_data` without `recurring`). Stripe puts them on the **first invoice only**; renewals carry the subscription alone.
  - To verify on dev before build: Stripe accepts one-time `price_data` lines in subscription-mode Checkout and puts them on the first invoice only.
- **Fee.** The `application_fee_percent` is computed exactly as today, from the recurring line (+ shipping in the denominator, per `FEE_APPLIES_TO_SHIPPING`). Renewals are therefore charged correctly. The bump on the first invoice pays the same percent, **as it does today** with optional items.
- **Residual shortfall.** Stripe has one percent for all invoices, so when shipping is charged the bump's fee is diluted by shipping. The shortfall is `bump × rate × shipping / (merchandise + shipping)`; it is zero with free shipping. A records it exactly. Closing it fully needs a different charge structure and is a separate decision.
- **Recurring bump prices.** None are configured anywhere (0 of 6 offers). They stay out of the panel. The dashboard shows a visible save-time warning ("Add-ons must be one-time prices"), so nothing is removed silently.

### B1.11 Phasing and tests (on approval)

1. **Postcode/quote rule (B1.5, server + page), first and on its own.** It is the HIGH pre-launch defect and independent of bumps.
   Tests:
   - live zone without a quote → 409;
   - expired quote → 409;
   - mismatched fingerprint → 409;
   - flat-rate, free and digital checkouts unchanged.
2. **Bumps, server:**
   - validation;
   - resolution and fee (payment and subscription);
   - the quote fingerprint with bumps;
   - the surcharge rule;
   - webhook detection, COGS and postage;
   - `box_so_far`.

   Tests:
   - each B1.3 refusal;
   - the fee includes bumps (payment mode);
   - the subscription percent is unchanged and the bump is on the first invoice only;
   - quote/checkout fingerprint agreement;
   - a physical bump on a digital item collects an address;
   - no `optional_items`;
   - no double postage, no double COGS;
   - a legacy session is still parsed;
   - the confirmation gate holds for an async bump order;
   - duplicate IDs collapse;
   - a same-product upsell is still offered.
3. **Runtime UI** (single offer and cart), the quote request and the marker.
   Tests:
   - the rendered panel uses the image, description and compare-at;
   - no buyer-facing "order bump";
   - never pre-ticked;
   - `pageshow` re-sync;
   - the href and body carry `bumps`;
   - Buy is disabled without a required quote.
4. **Dashboard:** the surcharge help text and the recurring-bump warning.
5. **Cutover:** B1.9.

**Retired tests**, each replaced in the same commit:
- `test_checkout_emits_order_bump_as_optional_item`;
- `test_checkout_skips_unsynced_order_bump`;
- `test_checkout_fee_is_on_base_subtotal_not_optional_bump`. Its replacement asserts the fee **includes** the bump.

**Capacity.** No new route, function, table or env var is expected; requests gain parameters. Measured when built.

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
