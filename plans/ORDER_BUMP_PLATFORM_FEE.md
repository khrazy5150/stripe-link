# Order bumps: collect the platform fee (A recorded, B1 on-page selection, C TEST cleanup)

Status 2026-12-10: **A SHIPPED PROD** (changeset executed 2026-12-10 00:31 UTC, verified with a prod TEST bump checkout, §A.2); deploying it
does not touch historical orders (A.1). **B1 APPROVED 2026-12-09 for dev implementation after A's prod verification** (§B1.13); nothing is built. **C waits on A in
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
  - The sweep restates the order and its ledger entry together.
  - Both the checkout webhook and the sweep log `PLATFORM FEE DISCREPANCY order=… direction=under|over cents=…`
    for any collected fee that differs from the expected one. Added 2026-12-09: only the sweep used to log
    (as "SHORTFALL"), so checkout bump orders were never reported, and a rounded subscription cent over
    would have been mislabelled.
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

**Dev smoke test (2026-12-09).** A real TEST checkout with an order bump, plus its one-click follow-on, on
`page_Q0B1krILNGN` (tenant d831c360; no shipping zones, so $0 shipping by design). Read-only verification
against Stripe's own balance transactions:

| Order | Gross | Stripe app fee | Order fee / expected / discrepancy | Net vs Stripe BT net | Ledger | Audit |
|---|---|---|---|---|---|---|
| checkout `a0ScPMcy…` (Whey + Shaker bump) | 5905 | 230 | 230 / 295 / **65 under** | 5474 = 5474 | fee −230, Stripe −201 | matched, 0 findings |
| one-click `…_upsell_1` | 2965 | 148 | 148 / 148 / 0 | 2701 = 2701 | fee −148, Stripe −116 | matched, 0 findings |

- The webhook recorded both orders as `estimate`, because the balance transaction was not attached yet.
- The sweep settled them at 394 s and 309 s.
- It logged `PLATFORM FEE DISCREPANCY order=order_cs_test_a0ScPMcy… direction=under cents=65 expected=295
  collected=230`. 65 = 5% of the $13.11 bump.

**Pre-existing, unrelated observation:** two old dev orders whose tenant has no usable Stripe key count as
`failed` on every sweep pass, with no per-order log line. It is a follow-up, not part of A.

**Prod changeset (audited, NOT executed):**
`arn:aws:cloudformation:us-west-2:150544707159:changeSet/samcli-deploy1796862310/696ba3bd-c363-4b75-af11-9ee007f38e8f`
- Code: `2ba14e31..182f71e0`. The only source changes are A's four files (domain and handler
  `fee_reconciliation.py`, `stripe_webhook.py`, `OrderDetailDrawer.vue`).
- 97 changes, all Modify:
  - 81 Lambda functions, `Code` only;
  - 7 schedule rules + 7 permissions + 1 IAM role + RestApi, all `ChangeSource: ResourceAttribute`
    re-evaluations of function ARNs, with no new values.

  It is a subset of the earlier audited prod changesets. No Add, Remove or Replacement=True. The data
  stack: no changes.
- `PaymentMethodSettingsEnabled = false`.
- Capacity: +0 bytes, +0 resources (620,192 bytes, NORMAL).
- After execution: the prod dashboard deploy (drawer "Estimated" hint), then prod verification.

### A.2 Production record (2026-12-10)

**Release.**
- The reviewed changeset `samcli-deploy1796862310/696ba3bd…` was executed. Result: `UPDATE_COMPLETE`.
- Only the 81 functions were updated. No create, delete, replace or failure.
- The 269 deployed `.py` files are byte-identical to `182f71e0`.
- `PaymentMethodSettingsEnabled=false`.
- The prod dashboard was deployed, and the drawer hint is in bundle `index-BdK9e7Cj.js`.
- Operational:
  - 7 schedule rules ENABLED;
  - the sweep's events permission is intact;
  - the sweep ran after the deploy;
  - 0 errors, timeouts or import errors in 83 prod log groups.

**Historical records untouched.** The 6 prod TEST bump orders and their 6 ledger entries were hashed before
and after. All 12 are byte-identical.

**Prod TEST bump checkout** (tenant 586173f0, `page_Eg2rPtBzmEh`). Treats + both bumps + $6.99 shipping,
then a one-click follow-on:

| Order | Gross | Stripe app fee | Fee / expected / discrepancy | Net vs BT | Ledger | Audit |
|---|---|---|---|---|---|---|
| `a0Ph2K8e…h3` | 6820 | 147 | 147 / 306 / **159 under** (5% of $31.90 bumps) | 6445 = 6445 | −147 / −228 | matched, 0 findings |
| `…_upsell_2` | 3725 | 186 | 186 / 186 / 0 | 3401 = 3401 | −186 / −138 | matched, 0 findings |

- **Estimate → confirmed.** At first read both orders were `fees_source: estimate` (306 expected). The sweep
  settled them at 318 s and 249 s.
- **Discrepancy log.** `PLATFORM FEE DISCREPANCY order=…h3 direction=under cents=159 expected=306 collected=147`.
- **Receipts.** Both deliveries `submitted` to SES with message ids (checkout, then the follow-on via the
  receipt queue).
- **Sale notification.** "New sale — … Freeze-Dried Beef Liver Dog Treats for USD 68.20", linked to the order.
- **Dashboard.** The drawer reads `order.fees`: Stripe $2.28, Platform $1.47, Net payout $64.45, with the
  "Estimated" hint only while `estimate`. Visual confirmation by the author is pending.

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
  - the webhook logs `PLATFORM FEE DISCREPANCY … direction=under` per order.

**Measured exposure today: none reachable.**
- Tenant `b8018310…` has one live offer with bumps, `offer_aBMzdW076Ue`. Its page `page_8SuojxwXHcV` is a **draft**, and its link `0at33GTBiIy` returns 404.
- Their only published live page uses `offer_BzRQIv5tkpa`, which has no bumps.
- No live order has ever included a bump.

**Watch:** a weekly check of live published pages whose offer has bumps, and the `PLATFORM FEE DISCREPANCY` log lines in live mode.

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

1. **Before (dry run), and again immediately before prod.** The inventory is re-run in the same session as the
   prod deploy, and the republish list is the fresh one, not the list below.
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
   - A bump ticked there is recorded exactly by A, under-collected as today, and logged as `PLATFORM FEE DISCREPANCY … direction=under`.
   - **Not forced to expire.** `POST /checkout/sessions/{id}/expire` would break a buyer mid-payment.
   - The legacy webhook path handles them, including async payments that confirm days later.
7. **Watch.**
   - Zero sessions with `optional_items` created after the release.
   - `PLATFORM FEE DISCREPANCY direction=under` only on sessions created before it.
   - Dev TEST checkouts with bumps: card, Link, Klarna, one subscription (B1.10), each with discrepancy 0 or the stated B1.10 residual.
8. **Remove the temporary code, only when proven unused.** Delete the optional-item session parsing
   (`checkout.order_bump_optional_items`, the webhook's Stripe-optional-price detection) only when all of
   these hold:
   - 30 days have passed with no session created with `optional_items`;
   - no open or async-pending legacy session remains (Stripe query);
   - a code search confirms no supported checkout or recovery path still builds or reads them.

   Checked 2026-12-09:
   - cart recovery rebuilds the cart on our page, not a Stripe session;
   - Stripe `after_expiration` recovery is unused;
   - a recovered cart never restores a ticked add-on.

   **Kept permanently:** readers of the stored ORDER fields (`purchased_bumps`, `bump_shipping_amount`,
   `is_order_bump`), because historical orders carry them and refunds, Reports and receipt resends read them.
9. **Prod.**
   - The same steps, with an audited changeset (`--no-execute-changeset`) and the dashboard deploy for the help-text change.
   - The merchant's **draft** page gets the new runtime whenever they publish. Nothing is published for them.

### B1.10 Subscriptions: preserved, and nothing under-collected (revised 2026-12-09)

**Revision 2 claimed a residual shortfall "diluted by shipping". That was wrong.** Subscription Checkouts
charge **no shipping**:
- Stripe: "Only Checkout Sessions in payment mode support shipping options"
  (docs.stripe.com/payments/during-payment/charge-shipping).
- Our checkout matches that deliberately: it collects an address in subscription mode but prices postage in
  payment mode only (`checkout.py`, "PAYMENT MODE ONLY"). So `fee_context.shipping_amount` is 0 and the
  percent's denominator is merchandise alone.

**Mechanism.**
- Stripe takes `subscription_data[application_fee_percent]` "of the final invoice amount, including any
  bundled invoice items" (docs.stripe.com/connect/subscriptions).
- One-time prices in subscription mode "will be on the initial invoice only"
  (Checkout Session create, `line_items`).
- We send the percent as `fee(recurring line) / recurring line`, rounded to 2 decimals (Stripe rejects
  more).

**Worked example.** Live merchant b8018310: tier `free`, physical 5% (deployed prod
`global_billing_config.json`); Auto-Ship $14.74/month; Puppy Dog Bowl bump $15.54; Bouncing Ball bump
$13.36; flat-rate US shipping $3.00 (not charged on a subscription, see above); no tax. Percent sent:
74 / 1474 = 5.0204% → **5.02%**. Stripe's own rounding of percent × invoice is undocumented; half-up is
assumed.

| Invoice | Total | Expected (5%) | Collected (5.02%) | Discrepancy |
|---|---|---|---|---|
| First: Auto-Ship + Bowl | $30.28 | 151 | 152 | **−1** (over) |
| First: Auto-Ship + Bowl + Ball | $43.64 | 218 | 219 | **−1** (over) |
| Every renewal: Auto-Ship | $14.74 | 74 | 74 | 0 |

The same figures hold **today** with `optional_items`, so subscription bumps were never part of the defect.

For contrast, the **payment-mode** one-time tier ($19.87 + Bowl, $3 shipping) expects 177. Today Stripe
collects 99, a shortfall of 78. B1 collects 177.

**Cause and magnitude.**
- The only residual is Stripe's two-decimal percent: at most ±0.005% of an invoice, ±1–2¢ on these
  amounts, in either direction.
- It is **inherent to Stripe**, which has no `application_fee_amount` for subscription invoices.
- It is not correctable by implementation and not worth correcting.
- A records it exactly, as an `over` or `under` discrepancy.

**B1 behaviour (unchanged from today):**
- Chosen one-time bumps become one-time `line_items` on the first invoice.
- The percent is computed from the recurring line only, so renewals are exact.
- Bumps pay the recurring line's fee class, the same single-class rule `build_fee_context` applies to every
  order.
- No quote is required on a subscription session (B1.5), because no postage is charged.
- `shipping_surcharge` on a physical bump still applies there, because it is the only postage a subscription
  charges.

**A constraint for later, not B1.** If subscription shipping is ever charged, one percent per subscription
cannot exclude postage on every invoice. Shipping $3.00 would have made the percent 74 / 1774 = 4.17%, and
the first invoice would collect 139 instead of 151 (Bowl) or 194 instead of 218 (both). That is a Stripe
limitation, and it is a decision for the subscription-shipping work.

**Recurring bump prices:** none configured (0 of 6 offers). They stay out of the panel, with a visible
dashboard warning.

### B1.12 Destination changed on Stripe's page after a carrier quote (proposed policy)

**What happens today.**
- The quote is for the postcode the buyer typed on our page.
- Allowed countries are already narrowed to the declared country.
- Hosted Checkout lets the buyer type any address in that country, and Stripe charges the quoted amount.
- The webhook records `shipping_quote.destination_matches: false`, but **nothing reads it**. The only later
  signal is the label-cost variance, after the label is bought, and that is one-directional.
- So a changed destination is effectively treated as correct. Exposure: carrier-rated (`live`) zones only;
  0 prod tenants have one. Flat-rate and box-priced zones don't depend on the postcode within a country.

**Can it be prevented without a custom payment form?** Not on hosted Checkout:
- "The full embedded page and full hosted page don't support dynamically customizing shipping options"
  (docs.stripe.com/payments/checkout/custom-shipping-options).
- `permissions[update_shipping_details]` is for `elements` sessions only.
- Customer prefill does not cover shipping.
- Real prevention means moving to Stripe's embedded or Elements Checkout with server-side shipping updates.
  That is not a custom form, but it is an architecture change (page-hosted payment UI, client secrets,
  return flow, CSP, interplay with Payment Method Settings). It is recommended **not** for B1, and recorded
  as the long-term fix.

**Proposed policy (hosted Checkout kept):**
1. **Deter.** Carrier-quoted sessions set `custom_text[shipping_address][message]`: "Shipping was quoted for
   ZIP {code}. Shipping to a different ZIP code may change the postage." It is shown beside Stripe's address
   field, in buyer language.
2. **Detect at payment.** In the webhook, when the session was carrier-quoted and the collected postcode
   differs from the quoted one, re-rate the same parcels and service to the actual address, server-side
   (the quote pipeline the page already uses). Record `shipping_quote.requote = {postal_code, amount,
   difference, rated_at}`, or `requote_failed`.
3. **Decide.**

   | Re-rated difference | Result |
   |---|---|
   | Within the existing threshold (max $2.00, 25% of the quote), or cheaper | Accepted. Recorded as a destination change, no hold. |
   | Above the threshold | The order is marked `shipping_review_required`. |
   | Re-rating failed | The order is marked `shipping_review_required`. |

   When the order is marked `shipping_review_required`:
   - **Label purchase is held** until the merchant chooses: ship and absorb the difference, contact the
     buyer, or refund.
   - The payment, receipt and digital delivery are **not** held; only the postage decision is.
4. **Tell the merchant.** An actionable dashboard notice and an order-drawer line:
   - "Quoted for 80202 ($8.10), shipping to 80205 (re-rated $12.40, +$4.30)."
   - It clears when they decide.
   - Nothing is shown when the postcodes match (`feedback_notices_only_when_actionable`).
5. **Never silent.** Every changed destination is recorded with both postcodes and the re-rated figure,
   whatever the outcome.

This lands with B1 phase 1 (the quote rule), since it is the same quote's validity. It needs the user's
approval of the threshold reuse and the label hold.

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

### B1.13 Approval and implementation safeguards (2026-12-09)

**Approved:**
- the plan as revised;
- the subscription percentage rounding limitation is accepted;
- one-time subscription add-ons and renewal behaviour are preserved;
- the destination tolerance max($2.00, 25% of the quote);
- the label-purchase hold above it or on a failed re-rate;
- the deployment, republish and legacy-cleanup safeguards.

**Order of work (revised by the author 2026-12-10, "fix the fees first").** Dev only.
1. The bump changes (B1.11 phase 2–4) come FIRST, because they are what makes Stripe collect the fee.
2. The postcode/carrier-quote rule + B1.12 follow.

Waiting adds no exposure: no prod merchant has a carrier-rated zone. Each dev stage is reported with its test results before any prod
deploy.

**Safeguards the build must meet:**
- **The hold is enforced in the backend.** The label-purchase handler refuses a `shipping_review_required`
  order until it is resolved; the dashboard only reflects that.
- **Merchant acceptance is recorded explicitly.** Who decided, when, the choice, and the accepted extra
  postage in cents.
- **The buyer is never charged the difference automatically.**
- **Carrier failure never blocks the rest.** Re-rating is best-effort and isolated: a carrier error or
  timeout marks `requote_failed` and holds only the label. Payment confirmation, receipts, digital delivery
  and webhook retries/recovery proceed unchanged.
- **Quotes are compared on every relevant destination attribute.** Country, postcode, and the state/region
  and residential flag where the carrier rate uses them. Services are compared as equivalent services: the
  same carrier service token, or the documented equivalent when the carrier renames one. A different speed
  is never treated as equivalent.
- **The existing gates are preserved.** `is_confirmed_checkout` and the fulfilment eligibility checks are
  unchanged.

**Future, not a commitment.** Stripe's embedded Checkout or Elements with server-side shipping updates could
*prevent* destination changes. It is recorded as a possible shipping improvement only; no architectural
migration is planned.

### B1.14 DEV progress

**Stage 1: bumps, server (built 2026-12-10, not deployed).**
- `domain/order_bumps.py` validates and resolves `bumps`. Checkout, cart checkout and `/shipping-quote` accept it; a refusal is 409 `bump_unavailable`.
- Payment-mode fee includes the bumps. The subscription percent is unchanged (recurring line only).
- No `optional_items`. Bump lines are inline `price_data`, with product metadata `order_bump=1` and `price_id`.
- Metadata is `order_bump_price_ids`, `bump_postage` and `bumps_in_quote`.
- The surcharge applies unless a carrier/box price covered the parcel or the rate rises with the bump. A free-threshold crossing keeps it.
- Webhook:
  - `expand[]=data.price.product`;
  - detects both legacy and B1 lines;
  - legacy-only `purchased_bumps` for COGS;
  - the fee estimate excludes `bump_postage`.
- `upsell.box_so_far` honours `bumps_in_quote`.
- Tests: `tests/test_order_bumps.py` (41) and 2 cart tests. The three retired checkout tests were replaced. Full suite: 10,295 passed, 3 skipped, 1 deselected.
- **Found, not changed (for the postcode stage):** a flat-zone quote from the endpoint is fingerprinted with no parcels, while checkout computes them. So checkout always re-quotes flat zones (the amount is the same). This must be fixed before the quote becomes mandatory.

**Stage 2: page, cart drawer, dashboard (built and DEPLOYED DEV 2026-12-10, `e3919f04`).**
- Panel: rendered below the price cards and in the cart drawer above Checkout. It shows the image, "Yes, add {name}", the price with the compare-at price struck through, and the description trimmed to 140 characters.
  - A real checkbox, never pre-ticked, `autocomplete=off`.
  - Only add-ons that `order_bumps.offered` accepts are shown, including a same-product bump.
- Script:
  - publishes `__jbAddonIds` / `__jbAddonTotal`;
  - fires `sl:addons-changed`, also on `pageshow`;
  - the CTA href and the cart body carry `bumps` + `bumps_ui=2`;
  - the CTA label and the shipping totals include the add-ons;
  - a physical add-on re-quotes, and Buy waits (`__jbShipPending`).
- Publish loads checkout-stage products. A physical add-on on a digital item renders the shipping element.
- Marker: `<main data-jb-checkout-runtime="2">`.
- Dashboard: the surcharge note ("Used only when shipping isn't calculated from the parcel...") and a recurring-bump-price warning.
- Tests:
  - `tests/test_order_addons_runtime.py` (23);
  - the dashboard test updated;
  - inline scripts pass `node --check`;
  - full suite: 10,321 passed, 3 skipped, 1 deselected (including the 2 cart tests).
- Capacity: the template is unchanged.
  - The app deploy reported +0 bytes / +0 resources: 321 resources, ~620 KB, NORMAL.
  - Data stack: +0.
- Dev deploy (backend + runtime + dashboard) was followed immediately by `scripts/republish_bump_pages.py --env dev --apply`.
  - It republished 4 pages: `page_BERqs2UlMBC` test, `page_lZZey7IlxmI` live + test, `page_Q0B1krILNGN` test.
  - `--verify`: all 4 artifacts carry the marker and the panel. No box is pre-ticked.
- Server smoke (TEST session created, not paid) on `page_Q0B1krILNGN` with the Protein Shaker Bottle:
  - Stripe accepted the inline line (1011 + 300 surcharge; this session charges no shipping), with product metadata `order_bump=1`.
  - No `optional_items`. `order_bump_price_ids` and `bump_postage` were stamped.
  - A non-add-on ID returned 409.
- **Prod exposure rechecked 2026-12-10 (read-only).**
  - 2 prod shipping configs (586173f0, b8018310), both flat-rate only: no `live` / `flat_rate_box` zones and no site overrides.
  - 3 prod offers with bumps; none has a per-offer shipping override.
  - So in prod the surcharge keeps applying exactly as today, and the bump release does not depend on the postcode stage.

**Superseded for single offers by B1.15 (2026-12-09).** The author moved the buyer-facing selection off the landing page. The landing panel is removed; the cart drawer panel stays.

### B1.15 The Extras step (approved 2026-12-09)

The landing page stays about the main product. Buy Now on an offer with add-ons goes to a generated page of its own, before the Checkout Session exists. The server half of B1 (stage 1) is unchanged: the step only chooses which `bumps` to send.

**Approved decisions.**
1. A static generated page plus an API redirect.
2. The postage line follows the checkout surcharge rule.
3. No Extras step for tip jars. Subscription offers keep one-time add-ons.

**How it works.**
- **Publish** writes `{page_id}__extras` (`upsell_pages.synthesize_extras_page`, section `order_extras`) when `order_bumps.extras_offered` is non-empty. That is everything `offered` returns, except for listicles (they keep the cart drawer) and tip jars.
  - The page reuses the post-purchase card grid and inherits the landing theme. It is `noindex` (`page_type="funnel_step"`).
  - An offer that loses its add-ons has the artifact deleted.
  - Nothing new for the merchant to configure.
- **Site routing.** `attach_funnel_slugs` attaches `/extras` (`funnel_role: extras`) and retires it with the add-ons.
  - `/extras` is now a reserved slug, and Site validation accepts the role.
  - A tenant's own page at a funnel slug (no `funnel_role`) is never overwritten. Checked 2026-12-09: no Site in dev (19) or prod (15) uses `/extras`.
  - The resolver maps the role to `{base}__extras` and honours `funnel_page`, so each page on a Site gets its own step.
- **Landing.** The CTA carries `data-checkout-extras-url` (`{api}/pages/{page_id}/extras`) only when the step exists. `checkoutHref` sends Buy Now there, plus `origin`, except for a tip card or mid-funnel. Offers without add-ons go straight to checkout exactly as before.
- **Router** `GET /pages/{page_id}/extras` (public, on `PostCheckoutFunction`):
  - re-reads the offer and products and lists the add-ons still for sale as `avail`;
  - picks the host with the post-purchase open-redirect guard (`_next_page_url`), and adds `funnel_page`;
  - forwards only the parameters `/checkout` reads for a product sale (`EXTRAS_FORWARD`);
  - with nothing left for sale, 303s straight to `PUBLIC_CHECKOUT_BASE_URL`.
- **The page** (`render_order_extras_script`):
  - whole-card checkbox labels, never pre-ticked, toggled by a second tap;
  - "Your selected product" from a publish-time map of the landing prices, by `price_id`;
  - a live total, and "First payment" for a subscription;
  - **Continue** sends the forwarded parameters plus `bumps`/`bumps_ui=2` to the checkout URL baked at publish;
  - **No thanks** clears every box and sends none.

**The five safeguards.**
1. *Stale pages.* The page hides any card not in `avail`. `/checkout` still refuses an ineligible ID (409).
2. *Untrusted parameters.*
   - The destination is never read from the request: the checkout URL is baked at publish, and the host is chosen by the router's guard.
   - Parameters are forwarded by name and re-validated by `/checkout` as before.
   - Found, not changed: `/checkout` checks only that `success_url`/`cancel_url` are present, not their host. That is pre-existing, the Extras step neither widens nor narrows it, and it is worth its own item.
3. *Cancel restores the choice.* `cancel_url` carries `jb_price`, and the landing script re-selects that card. Quantity rides on the card.
4. *Postage and totals.*
   - `order_bumps.postage_rule` mirrors `_shipping_prices_bumps` per destination:
     - per-item offer options, or a `live`/`flat_rate_box` zone: "Shipping calculated at checkout";
     - flat, free or no shipping: "+ $X postage", included in the total.
   - With no destination known and zones that disagree, it promises nothing. A subscription always adds the postage.
   - A forwarded shipping quote whose parcel no longer matches is re-quoted by `/checkout` (`REQUOTE` → `_requote`), so a quote cannot go stale when a physical add-on is chosen.
5. *Noindex*, like every funnel step.

**Deliberately unchanged.**
- The shipping element still appears on a digital product's page when a physical add-on exists. Hiding the only postcode field is the expensive mistake (2026-10-06).
- The post-purchase upsell and downsell sequence.
- The server-side bump implementation.

**DEV status (2026-12-10): deployed and republished.**
- Tests:
  - `tests/test_order_extras.py` (47);
  - 2 landing-panel tests in `tests/test_order_addons_runtime.py` were revised;
  - `api_auth.PUBLIC_ROUTES` lists the new public route;
  - inline scripts pass `node --check`;
  - a DOM-stub harness passed 22/22 behaviour checks: selection, toggle, totals, postage modes, subscription, stale cards, nothing left, "No thanks", direct visit.
- Full suite: 10,367 passed, 3 skipped, 1 deselected.
- Capacity: the dev changeset measured +313 bytes, +0 resources (the permission widened to `GET /pages/*/*`). 321 resources, 620,505 bytes, NORMAL. The data stack is unchanged.
- Republish:
  - `republish_bump_pages.py --env dev --apply` re-put 4 pages: `page_BERqs2UlMBC` test, `page_lZZey7IlxmI` live + test, `page_Q0B1krILNGN` test.
  - `--verify`: all 4 OK (marker, CTA routes to the Extras step, no landing panel, the Extras artifact exists and is noindex).
- Live checks:
  - The router 303'd to `https://sun-core-test.jbay.be/extras?…&funnel_page=…&avail=price_P9G72FeF8th` and dropped an unknown parameter.
  - `/extras` serves on both platform hosts.
  - Two pages on one Site each get their own step through `funnel_page`.
- No dev page existed for a subscription offer with add-ons or for a listicle (cart drawer). Merchant configuration was not changed to make one.

**DEV test offers (authorized 2026-12-10, tenant 586173f0, TEST mode, new documents only).**
- Created through the deployed handlers, so validation, Stripe sync and publish all ran. All 5 products synced.
  - `offer_0bugJUyonOy` "Coffee Club (DEV TEST)": $18/month recurring coffee + a one-time mug add-on ($12, compare-at $18, $3 postage). Page `page_0bugJUyonP0`, path `extras`.
  - `offer_0bugJUyonOz` "Trail Kit (DEV TEST)": a listicle of bottle $20 + lunch box $25, with a carabiner add-on ($6, compare-at $9, $1.50 postage). Page `page_0bugJUzNzf6`, path `cart_drawer`.
- Not attached to any Site (isolation). They serve from their CDN artifact URLs. `--verify` passed for both.
- **Subscription add-on bills once.** An unpaid TEST session was created and expired:
  - `mode=subscription`;
  - the coffee is the only `recurring` line (1800/month);
  - the mug and its $3 postage are ONE `one_time` line (1500), with metadata `order_bump=1`, `bump_postage=price_…:300`.
  - Stripe bills `one_time` lines in a subscription Checkout on the first invoice only. To confirm on the real subscription after the author's test payment: its items and the upcoming invoice must hold the 1800 line alone, and `application_fee_percent` must come from the recurring line.

**Widened invoke permission, checked against the DEPLOYED API (2026-12-10).**
- The policy on `jb-post-checkout-dev` is `…/*/GET/pages/*/*`.
- Of 242 deployed routes, it admits exactly 2: `GET /pages/{page_id}/extras` and `GET /pages/{page_id}/post-checkout/next`. Both integrate `jb-post-checkout-dev` itself.

**Postage as its own line, itemized total, recurring commitment (author's review, 2026-12-10; DEV deployed).**
- *Why.* Folding the add-on's postage into its price showed a $6.00 carabiner as $7.50 on Stripe's page ("the illusion of bait-and-switch pricing"). The drawer never mentioned the $1.50 at all.
- **Checkout.** The add-on line is charged at its own price. The postage goes on one separate line:
  - named "Postage" ("One-time postage" in a subscription);
  - `one_time`, so in a subscription it bills on the first invoice only;
  - `tax_code=txcd_92010001` (shipping);
  - product metadata `bump_postage=1`, plus session metadata `bump_postage_line=1`;
  - indexed after every other line, including a paid trial's.

  The fee base is unchanged: postage stays out of `application_fee_amount` and the subscription percent.
- **Webhook.** The postage line is left out of the order's `line_items`, so no "Postage" item reaches a packing slip or product report. `bump_shipping_amount` is that line's pre-tax amount, and the order is stamped `bump_postage_itemized`.
  - Receipts add it to shipping.
  - The ledger no longer looks for postage inside add-on lines.
  - Legacy orders with folded postage are read as before.
- **Extras page.** The total is now itemized: product, each add-on at its own price, and "Postage"/"One-time postage". For a subscription it reads "First payment before tax", followed by "Then $18.00/month, before applicable tax."
- **Cart drawer.** "Yes, add Carabiner Clip $6.00 (plus $1.50 shipping)".
- **Rule fix found while doing this.** `postage_rule` said a carrier (`live`) zone was "calculated at checkout". But with no postcode quote, Stripe charges no shipping and checkout KEEPS the add-on's charge. That is exactly the $1.50 the author saw at checkout on Trail Kit.
  - A carrier zone is now `unless_quoted`. The page resolves it by whether a quote is held: `shipping_quote` on the Extras step, `window.__jbShipQuote` in the drawer.
  - With no destination, "at checkout" is promised only when every zone is a box price.
  - A test pins the page rule to `_shipping_prices_bumps` for this case.
- **Verified.** Full suite: 10,400 passed. Capacity: +0 bytes, +0 resources. All 6 dev pages republished and `--verify` OK. Unpaid TEST sessions, created through the deployed `/checkout` and then expired:
  - Coffee Club with mug: coffee 1800 recurring; mug 1200 one_time; "One-time postage" 300 one_time; total 3300.
  - Trail Kit with carabiner: carabiner 600; "Postage" 150; payment mode.

**More than one of an add-on (author's design, 2026-12-10; DEV deployed).**
- **Merchant.** A new price setting, `allow_multiple`, on `order_bump` prices only. It is ON by default: absent means allowed, and only `false` is stored, so existing bumps validate unchanged. The dashboard shows it as an "Allow multiple quantities" checkbox beside Price context.
  - *Release note:* existing bumps, including b8018310's live one, will offer a stepper after the prod release unless the merchant unticks it. Their stored configuration is not touched.
- **Buyer.** Selection stays a single tick. Once ticked, and only where allowed, the add-on reveals "Quantity (−) n (+)" and an "Add-on subtotal", for 1–10 units. Unticking resets the count to 1.
  - Applies to both the cart drawer and the Extras step. On the Extras step the stepper sits inside the card's label, and clicks on it are cancelled so they never toggle the card.
  - The drawer now shows "Merchandise subtotal", "Additional postage" (the add-ons' own postage, per unit × quantity, where checkout adds it), and "Checkout — $total".
- **Request.** `bumps=price_id:quantity`. A bare id means 1, which is what every page published earlier sends.
  - `order_bumps.requested` refuses a malformed quantity or one outside 1–`MAX_BUMP_QUANTITY` (10).
  - `resolve` refuses more than one of a one-per-order add-on. It never quietly cuts the count to 1.
- **Downstream.** Unchanged, because they already read the line's quantity: `line_amount` (so the fee covers every unit), the Stripe line quantity, the postage line (per-unit surcharge × quantity), the shipping-quote parcel, COGS, and the webhook.
- **Verified.** Full suite: 10,421 passed. Dashboard: lint and build OK, deployed to sandbox. Capacity: +0 bytes, +0 resources. All 6 dev pages republished, `--verify` OK, and every inline script on the live Trail Kit and Coffee Club Extras pages passes `node --check`.
  - Stub-DOM run of the Extras step: Coffee $18.00, mug × 3 $36.00, One-time postage $9.00, "First payment before tax $63.00". It sends `pr_mug:3`, and re-ticking starts at 1.

#### Checked against the author's first dev payments (2026-12-09)

Two TEST payments made before postage became its own line (the folded format). Read from Stripe and from the dev tables.

| | Trail Kit + carabiner (payment) | Coffee Club + mug (subscription) |
|---|---|---|
| Charged | $27.50 | $33.00 first invoice |
| Platform fee Stripe collected | 130 | 165 |
| Expected (5% of merchandise) | 130 | 150 |
| Order record | settled, 130, discrepancy 0 | **estimate, 150, never trued up** |
| Ledger | gross 2750, fee −130, shipping revenue 150 | gross 3300, fee −150, shipping revenue 300 |
| Receipt | sent | sent |
| "New sale" notification | written | written |

Subscription: `application_fee_percent` 5.0; the only recurring item is coffee at $18.00/month; the first invoice holds the mug (one-time) and coffee; the upcoming invoice is $18.00 alone. The mug and its postage do not recur. The TEST subscription was cancelled after the check.

**Defect found and fixed (dev): a subscription sign-up could never be trued up.**
- A subscription Checkout Session has no PaymentIntent, only its first invoice. `order_record_from_session` dropped the invoice, so `charge_reference` found nothing and the order kept our estimate for good.
- It now stores `invoice_id` when the session names one. A payment-mode order is unchanged.
- Read-only preview on the order above: it becomes 165 collected, 150 expected, discrepancy −15.
- This affected every subscription sign-up, with or without add-ons. Orders written before the fix stay estimates.
- Tests: `tests/test_renewal_fee_trueup.py` (`ASubscriptionSignUpNamesItsFirstInvoiceTests`).

**PROPOSED EXCEPTION to the merchandise-only fee policy (pending review; not yet approved or disclosed).**
- *The policy.* The platform fee is charged on merchandise only (`fees.FEE_APPLIES_TO_SHIPPING = False`, the author, 2026-09-30).
- *What Stripe does.* A subscription has no `application_fee_amount`. It has one `application_fee_percent`, which Stripe applies to the whole total of every invoice.
- *Where they part.* We set the percent from the recurring line, so every renewal is exact. The first invoice also carries one-time add-ons and their postage, and the same percent applies to all of it.
  - Coffee Club: 5.00% × $33.00 = 165, against 150 expected on $30.00 of merchandise. The 15¢ is 5% of the $3.00 postage.
- *Scope.* Only the first invoice, and only when a subscription offer has a physical add-on with its own postage. Payment mode is exact. Renewals are exact.
- *Decision (author, 2026-12-10).* No automatic application-fee refund. Keep recording the collected fee, the expected fee and the discrepancy on each order.
- *Before it becomes policy:* review of the exposure below, and wording for merchant disclosure.

**Production exposure, read-only (2026-12-10).** DynamoDB reads of prod orders, products and offers. Nothing written.
- **Money already affected: none.** Prod holds 21 orders, and none is a subscription sign-up or a renewal, in test or live.
- **Configurations that could trigger it today: none.** It needs one tenant to have both a recurring price and an add-on with a postage surcharge.
  - b8018310 has the only recurring price (live, $14.74/month) and two add-ons, neither with a surcharge.
  - 586173f0 has the only surcharged add-ons ($3.00, test and live) and no recurring price.
- **What it would cost if configured.** The tenant's fee rate × the add-on's postage, once per sign-up that takes the add-on. At 5% and $3.00 postage that is 15¢.
- **Not measured: tax.** If a tenant collects tax through Stripe, the percent may apply to the tax on each invoice too. No prod order has recorded tax; Stripe's treatment was not verified.

**Part C dry-run report: a separate category (2026-12-10).**
- `scripts/correct_order_bump_fees.py` now lists subscription sign-ups whose fee is still an estimate, with what Stripe collected on the first invoice beside it.
- Report only. The category is never written, with or without `--apply`.
- dev/test: 2. The Coffee Club order above (recorded 150, collected 165, discrepancy −15) and one older order whose invoice cannot be read.
- prod/test: 0. Prod live: 0 (from the exposure audit; the script reads TEST only).
- Tests: `tests/test_correct_order_bump_fees.py` (13 pass).

**Allow multiple quantities (confirmed 2026-12-10).** On by default, order_bump prices only. The price's own `quantity` (units the price includes) stays a separate number from the buyer's quantity; a test now pins three 2-packs as quantity 3, price quantity 2.

#### The author's dev payments in the new format (2026-12-10, TEST)

| | Whey funnel: checkout | Whey funnel: upsell | Trail Kit ×3 + clip ×3 | Coffee Club + mug (subscription) |
|---|---|---|---|---|
| Charged | $59.05 | $29.65 | $82.50 | $33.00 first invoice |
| Merchandise | $56.05 | $29.65 | $78.00 | $30.00 |
| Postage, own line | $3.00 | none | $4.50 (3 × $1.50) | $3.00 "One-time postage" |
| Stripe collected | 280 | 148 | 390 | 165 |
| Expected | 280 | 148 | 390 (**recorded 405**, see below) | 150 |
| Order after true-up | 280, discrepancy 0 | 148, discrepancy 0 | 390, recorded discrepancy 15 | 165, discrepancy −15 |
| Ledger | matches order | matches order | matches order | matches order |
| Receipt | sent | updated receipt sent | sent | sent |
| "New sale" notification | yes | (same order) | yes | yes |

- **Quantities.** Stripe, the order, the ledger and the receipt all show bottle × 3 and clip × 3; the postage line is $4.50.
- **Receipts.** Merchandise subtotal and shipping are separate: $56.05 + $3.00, $78.00 + $4.50, $30.00 + $3.00.
- **Subscription.** `application_fee_percent` 5.0. Recurring item: coffee $18.00/month only. First invoice: mug (one-time), postage (one-time), coffee. Upcoming invoice: $18.00 alone. The order stored its `invoice_id` and the sweep trued it up within minutes, which is the fix above working. The TEST subscription was cancelled.
- **Post-purchase.** The upsell charged the saved payment method, became its own order and ledger entry, and joined the same receipt. The downsell was not exercised.

**Defect found and fixed (dev): the expected fee ignored add-on quantity in postage.**
- The webhook prices the fee it expected from session metadata. `bump_postage` holds postage per unit, so with three clips only $1.50 of the $4.50 left the fee base: expected 405 against 390 collected, a false 15¢ under-collection.
- Stripe was charged correctly; only the recorded expectation was wrong. It could not occur before quantities existed.
- Checkout now also stamps `bump_postage_total`, and the webhook uses it. A session without it reads the per-unit sum, which is its total.
- The Trail Kit order above was stamped before the fix and keeps its recorded 405.
- **Confirmed by a second payment after the fix (2026-12-10):** same basket, expected 390, collected 390, discrepancy 0; ledger fee −390.
- Tests: `tests/test_bump_quantity.py` (`TheExpectedFee`).

**Exposure audit completed (2026-12-10, read-only).** Stripe, GET only, both prod connected accounts in both modes.
- Subscriptions carrying a platform fee percent: 0 live. 2 test, both cancelled (tenant 586173f0).
- No prod tenant's checkout collects tax today (`tax_calculates` is false for all four key rows), so the percent cannot reach tax. Stripe's docs do not say whether the percent includes tax ("final invoice amount", "subscription invoice total").

#### B1 scope frozen; prod changeset PREPARED, not executed (2026-12-10)

- **Source:** `95ce27ba`. Working tree clean; the 272 built `.py` files are byte-identical to it. Prod runs `182f71e0`.
- **Changeset:** `arn:aws:cloudformation:us-west-2:150544707159:changeSet/samcli-deploy1796932847/def0c7dd-6432-4727-ae35-d5820174703e` on `jb-stripe-link-stack-prod`. `CREATE_COMPLETE`, `AVAILABLE`.
- **Changes (90):** 81 functions (code; 4 also environment), 4 roles (routes-table read policy), 1 invoke permission (replaced: `GET /pages/*/*`), the REST API body (adds `GET /pages/{page_id}/extras`) with its deployment and stage. No table, bucket, distribution or DNS change. Data stack: no change.
- **Parameters:** all 41 identical to the running stack. `PaymentMethodSettingsEnabled=false`.
- **Capacity:** +4,678 bytes, +0 resources. 624,870 bytes, 321 resources, NORMAL.
- **Inventory (re-run at execution):** 1 published page, `page_Eg2rPtBzmEh` (586173f0, TEST).
- Approved and executed 2026-12-10.

#### B1 production release record (2026-12-10)

- **Executed** the reviewed changeset at 20:34:50 UTC: `UPDATE_COMPLETE`, 90 changes, no failure or rollback event. Source `95ce27ba`. `PaymentMethodSettingsEnabled=false`.
- **Dashboard** deployed (`index-CCuJ2DCI.js`, carries "Allow multiple quantities").
- **Republished** `page_Eg2rPtBzmEh` (586173f0, TEST), the whole fresh inventory, about two minutes after the stack update. `--verify` OK: marker, CTA routes to the Extras step, no add-on panel on the landing page, Extras artifact present and noindex.
- **Invoke permission** on `jb-post-checkout-prod` is `*/GET/pages/*/*`. Of 242 deployed routes it admits exactly 2, both integrating that function: `GET /pages/{page_id}/extras` and `GET /pages/{page_id}/post-checkout/next`.
- **A page opened before the release** (the pre-release artifact's own checkout link, replayed after the deploy): 303 to a session with the main product and shipping only, no Stripe optional items. Expired.
- **Return URLs.**
  - Accepted: the Site host, the tenant's own page on the pages CDN, its own post-checkout route on the API host.
  - Refused (400 `invalid_redirect_url`): foreign success host, foreign cancel host, `http`, another page on the shared CDN, a dot-segment path, a foreign URL sent with forged `X-Forwarded-Host` / `Forwarded` / `Origin`.
- **Add-ons (unpaid TEST probe, expired).** Treats 2931 + Bowl × 2 3108 + Ball 1336 + "Postage" 300, with `bump_postage_total=300`. An add-on the offer does not have, and a quantity of 11, are refused (409).
- **Operations.** The sweep ran 9 s after the update. 9 schedule rules ENABLED. The webhook processed 5 `checkout.session.expired` events. 0 error lines in 83 prod log groups.
- **Records.** Products (24), offers (10), orders (21) and ledger (22) are byte-identical before and after. Two documents changed, both by the republish: the page itself, and its own Site, which gained the `/extras` route.

**The author's paid prod TEST checkout (2026-12-10).** Extras step, both add-ons, then two follow-on purchases.

| | Checkout | Follow-on 1 | Follow-on 2 |
|---|---|---|---|
| Charged | $55.71 | $16.62 | $37.25 |
| Merchandise | $45.72 | $16.62 | $37.25 |
| Add-on shipping line / flat-rate shipping | $3.00 / $6.99 | none | none |
| Expected fee | 229 | 83 | 186 |
| Stripe collected | 229 | 83 | 186 |
| Order after the sweep | 229, discrepancy 0 | 83, discrepancy 0 | 186, discrepancy 0 |
| Ledger | matches (shipping revenue 999) | matches | matches |

- No Stripe optional items on the session. Initial receipt and one consolidated update sent, all three payments receipted. "New sale" notification written.
- **B1 production verification is complete.**
- Follow-up recorded, not built: one Shipping charge and "shipping" wording (`plans/TODO.md`, Shipping Management investigation).

**Next:**
1. Nothing further in B1. Scope is frozen.
3. Then the postcode rule, which includes the flat-quote reuse finding.

## C. TEST-mode correction (after A is in prod; dry run first; approval before executing)

- **Inventory refreshed 2026-12-10, after A in prod** (read-only, Stripe balance transactions):
  - **HISTORICAL (inaccurate, to correct):** 11 orders, all TEST, the same as 2026-12-09.
    - 6 prod (586173f0): 306→147 ×4 (payout +159 each), 162→84 (+78), 224→147 (+77).
    - 5 dev: 586173f0 389→148 (+241), d831c360 ×4 295→230 (+65 each).
    - Each also has its ledger entry at the old fee.
  - **ACCURATE under A (no action):** dev `a0ScPMcy` and prod `a0Ph2K8e`, the two smoke-test orders.
  - **Live:** 0 bump orders.
- **Scope**, first verified read-only on 2026-12-09:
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
- **Dry run done 2026-12-10** (`scripts/correct_order_bump_fees.py`, 9 tests).
  - dev: 5 to correct + 1 skipped (`a0ScPMcy`, already accurate);
  - prod: 6 to correct + 1 skipped (`a0Ph2K8e`).
  - The figures are identical to the inventory, and the ledger entries are restated to the same collected fee.
  - Prod orders and ledger were re-hashed after the dry run: unchanged.
  - `--apply` waits for approval.
- **Order of operations.** `--dry-run` prints the table above and changes nothing. Execution waits for approval.
