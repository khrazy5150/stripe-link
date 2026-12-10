# Shipping Management — platform vs. external

**Status: PLAN FOR REVIEW (2026-12-10). Nothing here is built. No code, merchant configuration, order or
production data was changed by this investigation.**

This plan covers three pieces of work that turn out to share one foundation:

1. **Shipping Management** — a product the merchant ships outside Junior Bay (`shipping_management: external`).
2. **Postcode / carrier-quote protection** — the pre-launch HIGH item in `plans/TODO.md` (a carrier-rated
   checkout charges zero shipping when the buyer skips the postcode).
3. **One Shipping charge** — the requirement approved 2026-12-10 (one "Shipping" charge on one-time
   checkouts, and "shipping" instead of "postage" everywhere).

Out of scope, as instructed: supplier integrations, dropship forwarding, FBA, 3PL, tracking sync, new pricing
engines, a fulfilment redesign. Part C, Payment Method Settings phases 4–5 and the platform fee policy are
untouched.

---

## 1. Recommendation in brief

- **Build these as coordinated stages on one shared rule, not as one release and not as separate projects.**
  Every one of them needs the same answer to the same question: *which lines of this sale does Junior Bay put
  in a parcel?* Today that answer is spread over three slightly different tests (§3.2). If postcode protection
  and external shipping each add their own test, they will disagree.
- **Postcode protection goes first.** It is a pre-launch defect, it does not depend on the new field, and the
  external feature must plug into its rule ("a quote is required") rather than work around it.
- **The product checkbox ships last.** Until the pricing, order and label sides all understand `external`, no
  product can be set to it. The backend stages are therefore invisible to merchants and safe to release one at
  a time.
- **Four decisions are yours** before implementation (§9). The two that matter most:
  - how an external product is charged when the merchant's shipping is priced by parcel size or by carrier
    (today it would silently be free);
  - how far to go on mixed orders, where the current model has no notion of a partly shipped order.
- **CloudFormation impact: none expected.** No new Lambda, route, table, index or environment variable (§8).

---

## 2. What the investigation found

### 2.1 Product side

- All shipping fields live in the product's `fulfillment` block: `requires_shipping`, `weight_lb`,
  `dimensions` (the declared box), `item_dimensions` (the product's own size and bare weight), `compressible`,
  `ships_alone`. Validated in `validate_product_document` (`src/stripe_link/domain/documents.py:954-1008`).
- The validator checks named keys only and passes unknown ones through. A product saved with a new field is
  accepted today, and an old product without it stays valid. `schemas/Product.schema.json` is documentation
  only: nothing enforces it at runtime.
- A product save is a **full replace** (`POST /products`, `src/handlers/products.py:42-60`). The dashboard
  rebuilds the document from an allow-list (`buildProductDocument`, `dashboard/src/stores/products.js:466-580`),
  so a new field is dropped on the next edit unless it is added to the form defaults, the hydrator and the
  builder (`Products.vue:1160`, `:1280-1355`).
- The section in the mockups is `dashboard/src/components/products/ProductVariantsField.vue` ("Size & Weight"
  `:34-62`, "Shipping Box" `:67-114`, missing-size banner `:43-46`).
- Copy paths:
  - Test↔live copy clones the whole document, so the field carries over (`composables/environmentCopy.js:27-35`).
  - There is **no product "Duplicate" action** and no product import. Only pages duplicate.
  - AI-generated products are built from a literal (`domain/ai_provision.py:101-152`). Absent means `platform`,
    so nothing needs adding there.
- Nothing existing means "the merchant ships this themselves". The nearest flag, `requires_shipping: false`,
  also switches off address collection, shipping charges and return-of-goods, so it cannot be reused.

### 2.2 Pricing and parcels

Four zone rule types exist, plus an offer's own table:

| Rule | Price depends on item size | Needs a postcode | External-only sale today | Mixed sale today |
|---|---|---|---|---|
| `free` | no | no | correct (free) | correct |
| `flat` | no | no | correct (flat rate) | correct |
| offer `per_item` / `flat` table | no (counts units) | no | correct | correct |
| `flat_rate_box` (box price) | **yes** | no | **charged $0** | external item adds nothing |
| `live` (carrier rate) | **yes** | **yes** | **charged $0** | external item adds nothing |

- Every parcel in the system is built by one pair of functions: `packable_items`
  (`domain/shipping.py:355-402`) and `pack` (`domain/shipping_packing.py:326-409`). Checkout quotes, box
  prices, follow-on purchases, the dashboard previews and labels all go through them. One exclusion there
  reaches every caller.
- **An unmeasured item is dropped silently** (`shipping_packing.py:225-227`) and **switches off box packing for
  the rest of the cart** (`all(item_dims)`, `:381`). So an external product without dimensions must be filtered
  out *before* packing, or it degrades the platform items' parcel.
- **No parcel means no charge.** A size-priced zone with nothing to pack returns no shipping option, and
  checkout opens with shipping at $0, logging "checkout shipping not charged" (`handlers/checkout.py:1583-1607`).
  This is the same hole as the skipped-postcode defect. An external product on a size-priced zone would fall
  straight into it. **This is the limitation the brief asked me to identify** (decision 1, §9).
- Add-on shipping (`shipping_surcharge`) is dropped whenever the zone is size-priced, on the assumption that
  the parcel already priced the add-on (`_shipping_prices_bumps`, `checkout.py:1225-1264`). For an external
  add-on that assumption is false: it is in no parcel, so its charge would be lost.
- Address collection keys on `product_type == "physical"` (`checkout.py:1419`, `:1452`), so **a physical
  external add-on on a digital main item still collects an address**. No change needed.
- Subscriptions collect an address but charge no shipping option (`checkout.py:1546`). Unchanged by this plan.

### 2.3 Quotes and the existing protections

- The quote endpoint mints a quote for any priced answer. The page sends only the quote id and service, never
  an amount. At checkout the cart is re-packed and compared to the quote's fingerprint; a changed cart or an
  expired quote is re-rated once (`_shipping_from_quote`, `checkout.py:1043-1115`).
- Country drift is closed already (the session is narrowed to the quoted country).
- Label-time variance is recorded (larger of $2 or 25%, `shipping_quotes.py:279-301`) but holds nothing.
- Destination mismatch is recorded on the order (`agreed_shipping`, wired at `stripe_webhook.py:3271`) and
  **nothing reads it**.
- Not built anywhere: refusing a carrier-rated checkout that has no quote, re-rating when the postcode
  differs, and holding a label for review.
- To confirm with a test in Stage 1, not yet proven: a flat or free quote is minted with no parcels, so at
  checkout its fingerprint may never match for measured products, sending every flat quote down the re-rate
  path. That path re-prices with a merchandise amount of 0, which could lose a "free above $X" threshold.

### 2.4 Orders and fulfilment

- **Fulfilment is order-level. There is no item-level or partial fulfilment.**
  - Any purchased or shipped shipment marks the whole order, and its group of follow-on orders, as shipped
    (`domain/fulfilment.py:129`, `:182`).
  - The Orders list keeps only the newest shipment per order (`handlers/orders.py:280-286`).
  - "Mark shipped" always writes shipment number 1 (`build_manual_shipment`, `domain/shipping.py:687`).
  - A shipment records no line items.
  - Multi-parcel labels exist (one shipment per parcel), but the first one bought flips the order to shipped.
- **No order line records how it ships.** Every gate re-reads the *live* product each time the Orders screen
  loads (`fulfilment.py:134-162`). Changing a product today changes how its past orders are judged.
- Line fields differ by path:
  - Checkout, add-ons, cart and subscription sign-up share one builder (`order_line_items_from_stripe`,
    `stripe_webhook.py:2692-2766`) and carry `product_id`.
  - Renewal lines carry no `product_id` (`:3023-3032`).
  - One-click follow-on orders have **no line items at all**, only a `product` block (`upsell.py:758-814`).
    The post-purchase fallback reuses that same draft.
- "Needs info" is `product_gate`: any shippable line whose live product has no size. "+ Add package info"
  opens the product editor.
- "Awaiting shipment" does not exist. The drawer shows "Not a shippable product" for every order without a
  shipment, which is the known defect in `plans/TODO.md`.
- Overdue notices fire only when a ship date was promised, which happens only when a carrier quote priced the
  sale. An external-only order never has one, so no change is needed. A mixed order does (§5.4).
- Refunds decide "return required" from `requires_shipping`, which stays true for external products. Unchanged.

### 2.5 Defects found on the way

These are in code this work touches. Three matter to the brief's "a direct API call must not bypass" rule.

| # | Finding | Where | Proposed handling |
|---|---|---|---|
| D1 | `buy_label` re-checks payment and the order gate but **not** the product gate, and stores the client's `parcel` as sent. | `handlers/shipping.py:1803-1825` | Fix in Stage 4: the server re-packs and refuses anything else. Required by the brief. |
| D2 | `buy_label` accepts any `parcel_index`, which creates a fresh shipment id and sidesteps the double-buy check. | `shipping.py:1793` | Fix in Stage 4: bound it to the parcels the server packed. |
| D3 | `mark_shipped` has no server guard: no payment check, no refund check, and it can overwrite a purchased label's row. | `handlers/orders.py:332-397` | Fix in Stage 4. "Unconfirmed payment" is one of the required scenarios. |
| D4 | `buy_label` trusts the client's `rate_id` and `amount`. Nothing ties the rate to this order, and the cost feeds the ledger. | `shipping.py:1841-1866` | Pre-existing and wider than this feature. Recommend a separate decision (§9, decision 4). |
| D5 | The "ships alone in its own box" exception in the label gate reads the box at the wrong level, so it never applies. | `fulfilment.py:155-156` | One-line fix with a test, Stage 4. |
| D6 | "Is this physical?" is asked three different ways (`requires_shipping`, `product_type`, either). | §2.2, `checkout.py:1171` vs `:1419` | Replaced by the shared rule in Stage 0, behaviour-preserving. |
| D7 | An order whose lines all need no shipping, but which has an address, reads "Ready to ship". | `fulfilment.py:149` | Falls out of the new state logic, Stage 4. |
| D8 | A dashboard product edit drops `ai_context` and `provision`, because the builder is an allow-list over a full replace. | `stores/products.js:466` | Not this feature. Flagged; I recommend a separate small fix. |

---

## 3. Design

### 3.1 The field

```json
"fulfillment": { "shipping_management": "external" }
```

- Values `platform` and `external`. Absent means `platform`. **No migration, no backfill.**
- **I recommend placing it inside `fulfillment`**, beside every other shipping field, where every gate already
  looks. The brief shows it at the top level of the product; that also works. This is decision 3 (§9).
- Server validation: an enum check in `validate_product_document`, and it is only accepted on a physical
  product. Anything else is a 400.
- `requires_shipping` stays `true` for an external product. It is still a physical thing going to an address:
  the address is collected, shipping can be charged, and a refund can still require the goods back.
- Dimensions are never cleared by the setting. The dashboard keeps sending them, the server keeps storing
  them, and every reader ignores them while the product is external.

### 3.2 One shared rule: the shipping scope

A small pure module, `src/stripe_link/domain/shipping_scope.py`, becomes the only place that classifies a line:

| Class | Meaning | Address | Charged shipping | In a parcel | Label |
|---|---|---|---|---|---|
| `none` | digital, service, lead capture | no | no | no | no |
| `platform` | physical, Junior Bay ships | yes | yes | **yes** | yes |
| `external` | physical, merchant ships | yes | yes | **no** | **no** |

- For a **checkout**, the class comes from the live product.
- For an **order**, it comes from the line's snapshot. A line with no snapshot is `platform`, never the live
  product's current value. That is what keeps history fixed.
- `packable_items` takes only `platform` lines. That single change removes external items from quotes, box
  prices, follow-on rating, dashboard previews and labels at once.
- The existing three "is it physical" tests are replaced by this module (D6).

Everything else in the plan asks this module a question:

- *Does this sale need an address?* Any `platform` or `external` line.
- *Does it need a carrier quote?* The destination's rule is `live` **and** there is at least one `platform` line.
- *Can a label be bought?* At least one `platform` line, all of them measured.
- *What is still unshipped?* §5.

### 3.3 How the two features meet (brief §9)

| Sale on a carrier-rated zone | Postcode and quote | Shipping charged |
|---|---|---|
| Platform items only | **required**; checkout refused without a usable quote | the quote |
| External items only | not required, and the postcode field is not shown | the external rule (§4) |
| Mixed | **required** for the platform items | the quote, plus the external rule |

- An external product cannot trigger a quote requirement by being physical, and cannot remove the requirement
  from platform items in the same sale. Both follow from one predicate.
- Destination mismatch, re-rating, tolerance and the label hold apply to the platform parcel only, and compare
  against the **base** quote amount, never the combined charge.

---

## 4. Shipping charges for external products

"External" changes who posts the parcel. It does not make shipping free.

- **Free, flat and per-item rules need no change.** They never read a dimension. A per-item rule keeps counting
  external units.
- **Box-priced and carrier-rated rules cannot price an external item.** There is no parcel to price. This is
  the limitation.

### 4.1 Options for the limitation

| Option | What it is | For | Against |
|---|---|---|---|
| **A. One rule on the Shipping screen (recommended)** | A single setting: "Products you ship yourself: Free / Flat amount per item". Used only where the destination's rule is priced by size or carrier. Stored in the existing shipping configuration. | One place. Reuses the existing `free`/`flat` rule shape. Mixed sales work: parcel price plus this. No new engine. | One rate for all external products. |
| B. An amount on each product | A shipping amount field under the checkbox. | Most precise for dropshipped items with different costs. | Confusing: it would apply only on size-priced zones, or double-charge on flat ones. More UI on every product. |
| C. No new setting | Require a flat or free override on any offer holding an external product. | No schema change. | The override replaces the whole offer's shipping, so platform items in the same sale lose their carrier rate. Does not cover add-ons or follow-on purchases. |

**Recommended: A**, with B left as a later refinement if merchants ask for it.

### 4.2 Never a silent zero

With option A, three layers stop the brief's "silent free-shipping fallback":

- **Saving a product as external** when the merchant has a size-priced zone and no rule chosen is refused with
  a named error, and the dashboard asks for the choice there and then.
- **Saving shipping settings** that introduce a size-priced zone while external products exist is refused the
  same way.
- **Checkout** is the last line: an external item on a size-priced zone with no rule returns a named 409
  (`external_shipping_rule_required`) instead of opening a session at $0. "Free" is only ever the merchant's
  explicit choice.

### 4.3 Add-ons

- An external add-on is in no parcel, so its additional shipping charge is **always added**, on every zone
  type. `_shipping_prices_bumps` and the page's shipping rule (`postage_rule`, `order_bumps.py:272-321`) get a
  per-add-on answer instead of the per-offer one they have now.
- Quantities multiply as they do today (the `bump_postage_total` path fixed in B1).
- Follow-on purchases (one-click and fallback) price through the same parcel functions, so an external
  follow-on item needs the same rule. Their exact flat-zone behaviour is mapped at the start of Stage 3.

---

## 5. Orders and fulfilment

### 5.1 Snapshot at purchase

Each physical line gets `shipping_management` when the order is written.

| Path | Where it is written | Source |
|---|---|---|
| Standard checkout, cart, add-ons (any quantity), subscription sign-up | `order_line_items_from_stripe` | stamped on the session at creation, so it is the value checkout priced with |
| One-click follow-on purchase | `upsell_order()` | the product already loaded there; written on the `product` block, which fulfilment reads as the single line |
| Post-purchase fallback | inherits the `upsell_order()` draft | same |
| Renewal | `order_record_from_invoice` | copied from the subscription's metadata, as the cost-of-goods figure already is |

- Absent on a line means `platform`. **No historical order is rewritten.**
- The exact carrier for the stamp (per-line Stripe product metadata, or a session metadata list) is settled at
  the start of Stage 3 with a test per path. Session metadata values are capped at 500 characters, so a long
  cart needs the per-line form.
- Side effect, and an improvement: order gates stop re-reading the live product for this question.

### 5.2 External-only orders

| Today | After |
|---|---|
| "Needs info" when the product has no size | **"Awaiting shipment"**, never "Needs info" |
| "+ Add package info" | not shown |
| Label button and "Get rates" | not shown; the API refuses too |
| — | a small "External shipping" marker |
| "Mark shipped" | unchanged: carrier, service, tracking number or link, note, buyer email |
| Refunds, cancellations, payment confirmation gate | unchanged |

- A new fulfilment state `awaiting_shipment` in `order_fulfilment_state`, with `eligible: false` and no
  measurement list. The screen already renders what the server says, so the dashboard change is small.
- Not auto-fulfilled. The order stays "Awaiting shipment" until the merchant marks it shipped.
- The drawer's "Not a shippable product" banner reads the same state, which also fixes the known drawer defect
  for physical orders.

### 5.3 Mixed orders: the minimum safe change

The model cannot say "partly shipped" today. The smallest change that is safe:

- **A shipment records which part of the order it covers:** `platform`, `external` or `all`. Two parts at
  most. This is not item-level fulfilment.
- **The server sets it.** A purchased label covers `platform`. "Mark shipped" covers whatever is still
  outstanding, or the part the merchant picks when both are.
- **The order is shipped when every part it has is covered.** Until then the status is **"Partially shipped"**,
  and the row says what is left ("1 item you ship yourself").
- A manual shipment for the external part gets its own shipment id, so it can no longer overwrite the label's
  row.
- Readers that keep only the newest shipment (`orders.py:280-286`, `fee_reconciliation.py:550`) read all of an
  order's shipments instead.
- Missing dimensions on an external line never block the platform label. Missing dimensions on a platform line
  still do.
- The buyer gets one shipment email per part, as today's email already describes a single shipment.

What this deliberately does not do: split a part further, track quantities shipped per line, or model
back-orders. If you want any of that, it needs the separate approval the brief describes.

### 5.4 Other order-side effects

- **Overdue notice ("Order waiting to ship").** A mixed order with a promised ship date counts as shipped for
  this notice once the **platform** part ships, because the promise was made from the platform's handling
  time. External-only orders have no promise.
- **Ship-date promise on the page.** It should not be shown for an external-only sale, since the merchant's
  supplier sets the timing. To confirm against `shipping_promise.py` in Stage 3.
- **Label cost ledger and variance.** Unchanged, and they only ever see platform parcels.

---

## 6. One Shipping charge, and "shipping" not "postage"

Folded in here because the external charge and the add-on charge are the same kind of thing: additional
shipping on top of a base rate.

- **One-time checkout.** Additional shipping (add-ons not already priced by the parcel, plus external items
  under §4) is added into each shipping option's amount. The buyer sees one "Shipping" line.
- **Subscription checkout.** Unchanged: the separate one-time line stays, renamed "Shipping".
- **Internally the two figures stay separate.** The session keeps the base amount and the additional amount in
  metadata. Existing field names are kept (`shipping_surcharge`, `bump_shipping_amount`, `bump_postage*`).
- **Wording.** "Postage" becomes "Shipping" or "Additional shipping" wherever a buyer or merchant reads it.
  "Extra postage for this bump" becomes "Additional shipping charge for this bump".
- **Extras step.** Merchandise subtotal, additional shipping and current subtotal on separate rows, with a
  line saying final shipping and applicable taxes are calculated at checkout.

The checklist from `plans/TODO.md`, answered:

| Item | Finding |
|---|---|
| Flat rate | Works: the option becomes base + additional. The Extras step cannot show the base before the destination is known, hence the explanatory line. |
| Free shipping | **Decision 2 (§9).** I recommend the honest figure: free base + $3.00 additional reads "Shipping $3.00". |
| Several methods | Each option rises by the same amount. The chosen method and its base stay recorded. |
| Carrier-rated | A held quote already includes platform add-ons, so nothing is added for them. External add-ons are added. |
| Subscriptions | Separate line stays. The first-invoice percent fee still applies to it (the proposed exception in `ORDER_BUMP_PLATFORM_FEE.md`). No policy change. |
| Taxes | The add-on line uses the shipping tax code `txcd_92010001`. Stage 2 must confirm the shipping options carry the same code. No prod checkout collects tax today. |
| External products | Answered by §4: the add-on's charge is always added. |
| Platform fee | **Main regression risk.** The expected fee today adds `bump_postage_total` to Stripe's shipping amount. Once the amount is inside the option, adding it again would double-count and understate the expected fee. The `bump_postage_line` marker distinguishes old sessions from new. Needs tests for both, with quantities. |
| Receipts | Already one figure. Wording check only. |
| Ledger | `shipping_revenue` already sums both. Base and additional stay recoverable from the order. |

---

## 7. Implementation sequence

Each stage is its own release with its own approval. Nothing reaches a merchant until Stage 5.

| Stage | What | Visible change |
|---|---|---|
| **0. Shared scope** | `shipping_scope.py`; the three "physical" tests and `packable_items` call it. No product is external yet. | None. Behaviour-preserving, proven by the existing suite. |
| **1. Postcode / quote protection** | Named 409 when a carrier-rated sale with platform items has no usable quote; Pay disabled until quoted; postcode-mismatch re-rate; label held for review above tolerance. Confirm the flat-quote re-rate finding (§2.3). | Carrier-rated checkouts only. 0 prod tenants had a carrier-rated zone on 2026-12-09. |
| **2. One Shipping charge + wording** | §6. | Buyers see one Shipping line; "postage" disappears. |
| **3. External: pricing and snapshot** | Field validation; the external rule (§4); add-on handling; snapshot on every path (§5.1). | None yet (no product can be external). |
| **4. External: orders, labels, mixed** | New states; label and mark-shipped enforcement (D1–D3, D5, D7); shipment coverage (§5.3); Orders screen. | "Awaiting a label" wording fix for existing orders. |
| **5. Product editor** | "Shipping & Fulfillment" section, checkbox, helper text, info note, the rule prompt. | The feature becomes available. |

Stage 4's mixed-order part can be split off if you want external-only first. In that case Stage 5 must wait
for it, because a mixed order becomes possible the moment one product is external.

### 7.1 Files affected

| Area | Files |
|---|---|
| Domain | new `domain/shipping_scope.py`; `shipping.py`, `shipping_charges.py`, `shipping_quotes.py`, `order_bumps.py`, `fulfilment.py`, `fulfilment_groups.py`, `fulfilment_overdue.py`, `documents.py` |
| Handlers | `checkout.py`, `cart_checkout.py`, `upsell.py`, `stripe_webhook.py`, `shipping.py`, `orders.py`, `fee_reconciliation.py` |
| Pages | `runtime/html.py`, `runtime/publishing.py`, `runtime/upsell_pages.py` |
| Dashboard | `Products.vue`, `products/ProductVariantsField.vue`, `stores/products.js`, `Shipping.vue`, `Orders.vue`, `orders/OrderDetailDrawer.vue`, `orders/MarkShippedModal.vue` |
| Schemas (documentation) | `Product.schema.json`, `Shipment.schema.json`, the shipping configuration schema |
| Infrastructure | none |

### 7.2 Schema changes

| Document | Change | Existing data |
|---|---|---|
| Product | `fulfillment.shipping_management` (optional enum) | absent = `platform` |
| Shipping configuration | one optional external rule (option A) | absent = not chosen |
| Order line / follow-on `product` block | `shipping_management` snapshot | absent = `platform` |
| Shipment | `covers` (`platform` / `external` / `all`) | absent = `all` |
| Checkout session metadata | base shipping amount; the external stamp | old sessions read as today |

---

## 8. Tests, deployment, capacity

### 8.1 Test strategy

- Domain rules are tested as pure functions with in-memory fakes, per the repository conventions.
- The 20 required scenarios map to stages:

| Required scenario | Stage |
|---|---|
| Existing physical product without the field → platform | 0 |
| Digital-only order unchanged | 0 |
| Platform product without / with dimensions → Needs info / label workflow | 0, 4 |
| External with flat rate → charged; with free → none | 3 |
| External under carrier-rated → no silent free fallback | 3 |
| External add-on, multiple quantities → shipping, fees, quantities | 2, 3 |
| Physical external add-on on a digital main → address collected | 3 |
| Setting changed after purchase → snapshot unchanged | 3 |
| External without dimensions → Awaiting shipment, no warning | 4 |
| Mixed → only platform items in the parcel | 4 |
| Mixed, external dimensions missing → platform label available | 4 |
| Mixed, platform dimensions missing → label blocked | 4 |
| Partial shipment of a mixed order → not fully shipped | 4 |
| External order manually marked shipped → recorded | 4 |
| Direct API label attempt on external → refused | 4 |
| Unconfirmed payment → safeguards hold | 4 |
| Saved dimensions retained while external; restored on switch back | 5 |

- Added from the architecture found:
  - an unmeasured external item does not switch off box packing for platform items;
  - a renewal and a one-click follow-on order each carry the snapshot;
  - a manual shipment cannot overwrite a purchased label;
  - `parcel_index` outside the packed parcels is refused;
  - the expected platform fee is identical before and after the combined charge, with quantities, for both
    old-style and new-style sessions;
  - label variance compares against the base amount;
  - test and live products, orders and shipments stay isolated;
  - a product edit in the dashboard round-trips the new field.
- Each money-touching stage ends with a paid TEST checkout in dev that you make, verified against Stripe, the
  order, the ledger, the receipt and the fee sweep, as in B1.

### 8.2 Deployment

- Dev first for every stage. Prod by audited changeset
  (`DEPLOY_EXTRA_ARGS=--no-execute-changeset ./deploy/deploy.sh prod`), executed only on your approval.
- Backend before dashboard in every stage, so a new screen never talks to an old API.
- Published pages embed the shipping rule, so Stages 1–3 need the affected pages republished. The existing
  republish script pattern from B1 applies, dry run first.
- Rollback is a forward correction where practical. Every new field is optional and read with a default, so a
  rollback leaves no unreadable data.
- No data migration at any stage.

### 8.3 CloudFormation impact

Measured today with `scripts/capacity_report.py --local`:

| | Now | Expected after | Limit |
|---|---|---|---|
| Transformed bytes | 624,955 (62.5%) | no change | 1,000,000 |
| Resources | 321 (64.2%) | no change | 500 |
| Status | NORMAL | NORMAL | |

- No new Lambda, route, table, index, schedule or environment variable is planned.
- All new behaviour sits behind existing routes: product save, shipping settings save, checkout, quote, label
  and order actions.
- Each stage re-measures and reports both numbers.

---

## 9. Decisions needed before implementation

1. **Charging external products on size-priced or carrier-rated zones.** Recommended: option A (§4.1), one rule
   on the Shipping screen, with checkout refusing instead of charging zero when it is unset.
2. **Free shipping plus an add-on charge.** Recommended: show the real figure ("Shipping $3.00"). The
   alternative is that a free-shipping zone also waives add-on charges.
3. **Where the field lives.** Recommended: `fulfillment.shipping_management`. The alternative is the product's
   top level, as written in the brief.
4. **Mixed orders and label hardening.**
   - Approve the two-part coverage model in §5.3, or ship external-only first and hold the product checkbox
     until mixed is done.
   - Whether to also bind `rate_id` and label cost to the server's own quote (D4). It is pre-existing and
     outside the brief, but it sits in the endpoint being hardened.

## 10. Regression watch-list

| Brief item | Where the risk is | Guard |
|---|---|---|
| Existing physical products, digital products | Stage 0 replaces three predicates | existing suite unchanged; new equivalence tests |
| Flat, free, box, per-item, carrier shipping | the parcel filter and the combined charge | per-rule tests with and without external lines |
| Add-on shipping, quantities | per-add-on rule replaces per-offer | B1's quantity tests kept and extended |
| Subscriptions, first invoice and renewal | renewal snapshot only | no charge-path change in subscription mode |
| Platform fee, Stripe fee sweep, net payout | expected-fee double count (§6) | old- and new-session tests; dev payment check |
| Ledger, receipts | shipping must stay separate from merchandise | base and additional both recorded; receipt snapshot tests |
| Label purchases | server re-pack could differ from the client's parcel | compare on the dev orders that already have labels before enforcing |
| Manual fulfilment | new guards on mark shipped | guards mirror the label endpoint's existing ones |
| Refunds, cancellations, payment confirmation | none changed | existing gate kept first in every path |
| Tenant and test/live isolation | no new keys or tables | isolation tests on the new reads |
