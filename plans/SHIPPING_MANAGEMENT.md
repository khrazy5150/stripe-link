# Shipping Management — platform vs. external

**Status: COMPLETE. Implementation accepted and SHIPPED TO PRODUCTION 2026-12-15 01:10 UTC (release commit
`7d2519d2`, §9.19–9.20); the deployment report is accepted. The 24-hour post-deployment observation
is DONE and clean (§9.21, 2026-12-16). No further Shipping Management development is authorized.**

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

## 1. Summary

- **Approved:** the shared-rule architecture and the six stages (§7). The product checkbox ships last.
- **Principle (author):** `shipping_management` says **who fulfils**, never **what the buyer pays**. Free,
  flat-per-order and per-item pricing apply the same to platform and external products.
- **Decided in this revision:**
  - a per-zone **external shipping fallback** for box-priced and carrier-rated zones: free, flat per order or
    flat per item, exactly one (§4);
  - free shipping does not waive an add-on's own shipping charge (§4.4);
  - the field lives in the product's `fulfillment` block (§3.1);
  - the two-part fulfilment model and a "Partially shipped" status (§5.3);
  - label rate and cost binding, duplicate-purchase protection and mark-shipped guards are in scope (§5.5).
- **Decided in revision 3:** per-item becomes a fifth zone method; an incomplete configuration can be saved
  and is refused only at an affected checkout; the add-on rule is "does the method already account for it",
  not "did the number rise"; unsafe label outcomes are held for reconciliation (§9.1).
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
  straight into it. **This is the limitation the brief asked me to identify.** §4 closes it.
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
| D4 | `buy_label` trusts the client's `rate_id` and `amount`. Nothing ties the rate to this order, and the cost feeds the ledger. | `shipping.py:1841-1866` | Fix in Stage 4 (§5.5), as decided. |
| D9 | The shipment row is claimed with an unconditional write, so two concurrent label requests can both proceed to the carrier. | `shipping.py:1795-1825`, `repositories/documents.py:274` | Fix in Stage 4 (§5.5) with the existing conditional-write helper. |
| D10 | Checkout counts physical units from the buyer's quantity only. A price can also include several units (`price_quantity`); whether per-item shipping already counts those is not pinned by a test. | `checkout.py:1421`, `:1456` | Pin in Stage 0. If today's count is short, I report it before changing it, because it would alter existing per-item charges. |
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
- **Decided: inside `fulfillment`**, beside every other shipping field, where every gate already looks.
- `platform`: Junior Bay manages shipping. `external`: the merchant, a supplier or another system does.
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
- For an **order**, it comes from the line's snapshot. A line with no snapshot keeps its **legacy behaviour**:
  it is treated as it is today (platform-managed, sized from the live product). No mode is guessed and no
  record is rewritten.
- The module also owns the **physical unit count**: buyer quantity × the units the price includes, computed
  once per line, so a bundle or a multi-quantity add-on is never multiplied twice (D10).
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
| External items only | not required, and the postcode field is not shown | the external fallback (§4) |
| Mixed | **required** for the platform items | the quote, plus the external fallback |

- An external product cannot trigger a quote requirement by being physical, and cannot remove the requirement
  from platform items in the same sale. Both follow from one predicate.
- Destination mismatch, re-rating, tolerance and the label hold apply to the platform parcel only, and compare
  against the **base** quote amount, never the combined charge.

---

## 4. Shipping charges

"External" changes who posts the parcel. It never changes the price by itself.

### 4.1 Which rule prices what

| Zone method | Rule type | Platform items | External items |
|---|---|---|---|
| Free shipping | `free` | free | free |
| Flat rate per order | `flat` | one flat rate for the whole order | covered by the same flat rate |
| Flat rate per item | `per_item` (**new, Stage 3**) | counted per physical unit | counted per physical unit |
| Box-priced shipping | `flat_rate_box` | the packed box, platform items only | **external fallback** |
| Live carrier rates | `live` | the carrier quote, platform items only | **external fallback** |

- On free, flat and per-item rules the existing rule applies across every physical unit, whoever ships it.
  **No fallback is added there.**
- An offer that forces "calculated" shipping resolves to box-priced or carrier-rated, so the zone's fallback
  applies to it too.
- An offer with its own shipping table is priced by that table alone.

**The new zone method (decided).** Five mutually exclusive methods, so a dropshipping merchant does not need a
carrier-rated zone, or a table on every offer, to charge per item.

```json
{ "name": "United States", "rule": { "type": "per_item", "amount": 299 } }
```

- It reuses the existing per-item calculation (`resolve_amount`). No second engine.
- Precedence is unchanged: an offer's own table, then an offer override, then the zone.
- It counts physical units from the shared scope (§3.2), platform and external alike.
- Validation mirrors `flat`: an amount is required, and zero is allowed.
- It is not size-priced, so it needs no dimensions, no postcode and no external fallback.

### 4.2 The external shipping fallback

Stored on the zone, beside its existing `rule`:

```json
{
  "name": "United States",
  "rule": { "type": "live" },
  "external_shipping_fallback": { "kind": "per_item", "amount": 299 }
}
```

| `kind` | Meaning | `amount` |
|---|---|---|
| `free` | external items ship free | must be absent or 0 |
| `flat` | one charge per order that contains any external item | required, 0 or more |
| `per_item` | charged per external physical unit | required, 0 or more |

- **Naming.** The author's suggested `method: per_order | per_item` is adapted to names the shipping code
  already uses: `kind`, with `flat` (per order) and `per_item`. The existing function that turns a rule into
  an amount (`resolve_amount`, `shipping_charges.py:99-113`) is then reused unchanged. Amounts are cents.
- **One value, so the two flat models cannot both be on.** It is a single enum, not two switches.
- **Server validation** (`validate_shipping_zones`), which a direct API request cannot bypass:
  - an unknown `kind` is refused;
  - any key other than `kind` and `amount` is refused, so a request cannot smuggle in a second amount;
  - `flat` or `per_item` without an amount is refused;
  - `free` with a non-zero amount is refused;
  - a negative or non-integer amount is refused.
- **Zero is a choice.** `{ "kind": "flat", "amount": 0 }` and `{ "kind": "free" }` are both valid free shipping.
- **Unset is not free.** A zone with no fallback has not answered the question (§4.5).
- **Per-item uses physical units** from the shared scope (§3.2): three bottles is 3, and a two-pack bought
  twice is 4.
- The fallback may be stored on any zone but is only *used* while that zone is box-priced or carrier-rated, so
  switching a zone's method and back does not lose it.

### 4.3 Mixed sales on box-priced and carrier-rated zones

1. Pack and rate **only the platform-managed** physical items.
2. Count **only the external** physical units and apply the fallback.
3. Add the two into each shipping option the buyer is offered.
4. The buyer sees **one Shipping charge**.

Worked example (author's): the platform parcel rates at $8.25 and the buyer takes three external units at
$2.99 per item. Shipping is $8.25 + 3 × $2.99 = **$17.22**.

Internally the parts stay separate on the session and the order: base (parcel), external fallback, and
add-on shipping.

### 4.4 Add-ons, and never charging twice

**The rule (decided):** an add-on's own shipping charge applies unless **the selected shipping method already
accounts for the add-on**. It is decided from the method, never from whether the number went up. A carrier
quote that stays the same because the add-on fits the existing parcel has still accounted for it.

| Method pricing the sale | Accounts for the add-on? | Add-on's own charge |
|---|---|---|
| Free shipping | no | **applied** |
| Flat rate per order | no | **applied** |
| Flat rate per item (zone, or an offer's per-item table) | yes, when its physical units are in the count | skipped |
| Box-priced or carrier-rated, **platform** add-on | yes, when it is in the parcel calculation | skipped |
| Box-priced or carrier-rated, external add-on, fallback **free** | no | **applied** |
| Box-priced or carrier-rated, external add-on, fallback **flat per order** | no | **applied** |
| Box-priced or carrier-rated, external add-on, fallback **per item** | yes, when its units are priced | skipped |

- Free shipping plus an add-on with $3.00 additional shipping is "Shipping $3.00".
- "In the parcel calculation" is a fact, not an assumption: an unmeasured platform add-on that the packer
  dropped is not accounted for.
- **One authoritative function** in the domain answers this, returning the decision and its reason. Checkout,
  the extras page, cart, receipts and the ledger all read that answer. Today the logic exists twice, in
  `_shipping_prices_bumps` (`checkout.py:1225-1264`) and in the page's `postage_rule`
  (`order_bumps.py:272-321`), and the first of those compares amounts. Both are replaced by the one function.
- Quantities multiply as in B1 (`bump_postage_total`).
- Follow-on purchases price through the same functions and get the same fallback. Their flat-zone behaviour is
  mapped at the start of Stage 3.

### 4.5 When the fallback is not set (decided)

- **Saves are never refused** for a missing fallback. A merchant can create external products before
  configuring zones.
- **An actionable warning** appears when an external product exists and a box-priced or carrier-rated zone has
  no fallback. It names the zone and links to Shipping settings:
  > **Shipping configuration incomplete.** Your United States shipping zone uses live carrier rates, but no
  > shipping rate has been configured for externally managed products. *Configure shipping settings*
- It shows on the Shipping screen, in the product editor under the checkbox, and in the publish readiness check.
- **An affected checkout is refused** with a named 409 (`external_shipping_fallback_required`) instead of
  opening at $0. The quote endpoint reports the same reason, so the page can say so before Pay.
- **Affected means:** the sale holds at least one external physical unit, and its destination's zone is
  box-priced or carrier-rated with no fallback. **A platform-only sale is never affected.**
- An explicitly configured zero or `free` is valid free shipping and raises no warning.

### 4.6 Shipping settings UI

Based on the author's mockups.

**Shipping method (each zone).**

- One radio group with five choices: Free shipping / Flat rate per order / Flat rate per item / Box-priced
  shipping / Live carrier rates. It replaces today's dropdown.
- An amount field for the two flat methods: "Amount per order" or "Amount per item".
- For per item, a **calculation preview**: 1 item, 2 items, 3 items, 5 items with the resulting charge
  ($2.99, $5.98, $8.97, $14.95).

**External shipping fallback (box-priced and live carrier zones only).**

- Heading "External shipping fallback". Helper: "How shipping is charged for products managed outside Junior
  Bay."
- One radio group: Free shipping / Flat rate per order / Flat rate per item.
- An amount field for the two flat choices: "Shipping amount per order" or "Shipping amount per item".
- A preview with an external-quantity stepper and the resulting "External shipping charge".

**Status line under the fallback.**

| State | Shown |
|---|---|
| Flat or per-item set | "Shipping configured. External shipping: $2.99 per item." |
| Free chosen | "Free shipping configured." |
| Not set, and an external product exists | the warning in §4.5 |
| Not set, no external product | nothing |

Preview figures come from the same domain function checkout uses, so the screen and the charge cannot disagree.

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

- A line with no snapshot keeps its legacy behaviour. **No historical order is rewritten and no mode is
  guessed.**
- After Stage 3, editing a product no longer changes the fulfilment requirements of orders placed after that
  stage. Orders placed before it behave exactly as they do now.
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

### 5.3 Mixed orders: the two-part model (approved)

- **A shipment records what it covers:**
  - `covers`: `platform`, `external` or `all`;
  - `items`: the physical lines in it, as product id, price id and quantity.
- **The server sets both.** A purchased label covers the platform items in its parcel. "Mark shipped" covers
  the part still outstanding, or the part the merchant picks when both are.
- **A platform label never marks external items shipped.** The order is shipped only when every part it has
  is covered. Until then the status is **"Partially shipped"**, and the row says what is left.
- **Either order works.** Label first then manual, or manual first then label. Today "Already shipped" blocks
  a label after any shipment; that check becomes per part.
- A manual shipment for the external part gets its own shipment id, so it cannot overwrite the label's row.
- Readers that keep only the newest shipment (`orders.py:280-286`, `fee_reconciliation.py:550`) read all of an
  order's shipments instead. Existing shipment and tracking records are preserved as they are; one without
  `covers` reads as `all`.
- Missing dimensions on an external line never block the platform label. Missing dimensions on a platform line
  still do.
- The buyer gets one shipment email per part.

Deliberately not included: splitting a part further, per-line shipped quantities, back-orders, warehouse or
supplier features.

### 5.4 Other order-side effects

- **Overdue notice ("Order waiting to ship").** A mixed order with a promised ship date counts as shipped for
  this notice once the **platform** part ships, because the promise was made from the platform's handling
  time. External-only orders have no promise.
- **Ship-date promise on the page.** It should not be shown for an external-only sale, since the merchant's
  supplier sets the timing. To confirm against `shipping_promise.py` in Stage 3.
- **Label cost ledger and variance.** Unchanged, and they only ever see platform parcels.

### 5.5 Label and mark-shipped security (in scope, as decided)

**Buying a label.** The client sends the order, the parcel number and the chosen rate id. Nothing else it
sends is trusted.

| Check | How |
|---|---|
| Tenant, mode | as today |
| Order, payment status | as today (`is_confirmed_order`), plus refunded and cancelled |
| Fulfilment eligibility | the full state, including the product gate; an external-only order is refused |
| Parcel | re-packed on the server from the order's platform lines; the client's copy is ignored |
| Parcel number | must be one of the parcels the server packed |
| Destination | the order's address at purchase must equal the one the rates were quoted for |
| Rate | must be one of the rates the server itself returned for this order and parcel |
| Cost | taken from that stored rate, never from the request |

- **Where the quoted rates live:** on the shipment row itself, written as a `draft` when rates are fetched.
  The `draft` status already exists; no new table.
- **Duplicates and concurrency:** the row moves from `draft` to `purchasing` with a conditional write, so only
  one of two simultaneous requests reaches the carrier. The loser gets the existing label or a "purchase in
  progress" answer.
- **Stored rates are bound** to the tenant, the order, the fulfilment scope (platform), the parcel, the
  destination and a validity period. A rate is refused if any of these no longer matches, or if it has
  expired; the merchant re-quotes.
- **Ambiguous carrier responses.** If the carrier bought the label but Junior Bay timed out before hearing so,
  a retry must not buy a second one:
  - the row stays `purchasing` and keeps the same shipment id, which is the carrier idempotency key;
  - where the provider honours idempotency keys, the retry sends the same key and receives the original
    label (**Shippo documents none; see §9.13**);
  - where it does not, the provider is asked what it holds for that reference before anything is bought;
  - **if the outcome still cannot be determined, the purchase is held for reconciliation** and shown as such
    on the order. It is never blindly retried, and no new id is ever minted for the same parcel.
  - The second provider adapter's idempotency and lookup support is verified at the start of Stage 4.

**Mark shipped.**

- Refused on an unconfirmed, refunded or cancelled order, with the same messages the label path uses.
- Written with the conditional helper, so it cannot overwrite a purchased label or an earlier tracking record.
- Refused when the part it would cover is already shipped.

---

## 6. One Shipping charge, and "shipping" not "postage"

Folded in here because the external charge and the add-on charge are the same kind of thing: additional
shipping on top of a base rate.

- **One-time checkout.** Additional shipping (add-on charges that apply under §4.4, plus the external
  fallback under §4.3) is added into each shipping option's amount. The buyer sees one "Shipping" line.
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
| Free shipping | **Decided:** free does not waive an add-on's own charge. Free base + $3.00 additional reads "Shipping $3.00". |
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
| **3. External: pricing and snapshot** | Field validation; the per-item zone method; the zone fallback, its validation and the Shipping-screen controls (§4); the single add-on rule (§4.4); snapshot on every path (§5.1). | Per item becomes a zone method; the fallback setting appears on box-priced and carrier-rated zones. No product can be external yet. |
| **4. External: fulfilment, mixed orders, label security** | New states; two-part model (§5.3); label binding, duplicate protection and mark-shipped guards (§5.5, D1–D5, D7, D9); Orders screen. | "Awaiting a label" wording for existing orders; stricter label endpoint. |
| **5. Product editor** | "Shipping & Fulfillment" section, checkbox, helper text, info note. Size, weight and box controls hidden while external; their values kept and restored. | The feature becomes available. |

Stage 5 does not ship until Stages 0–4 are complete in production.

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
| Shipping configuration | zone rule type `per_item`; `external_shipping_fallback` on a zone (optional) | existing zones unchanged; absent = not set |
| Order line / follow-on `product` block | `shipping_management` snapshot | absent = legacy behaviour |
| Shipment | `covers`, `items`; quoted rates on the `draft` row | absent = `all` |
| Checkout session metadata | base shipping amount; external fallback amount; the external stamp | old sessions read as today |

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
- Added at the author's direction (§10 of the approval):

| Scenario | Stage |
|---|---|
| External-only order on free, flat-per-order and per-item shipping | 3 |
| Mixed order on carrier pricing × each fallback (free, per order, per item) | 3 |
| Mixed order on box pricing × each fallback | 3 |
| Several of the same product | 3 |
| A price that includes several units, alone and bought more than once | 0, 3 |
| A multi-quantity add-on, platform and external | 3 |
| Conflicting or malformed fallback settings refused, including by direct API | 3 |
| Fallback missing (checkout refused) versus explicitly free (charged $0) | 3 |
| Add-on shipping on every row of §4.4, with no component charged twice | 2, 3 |
| Free shipping plus an add-on charge → the add-on charge only | 2 |
| Partial fulfilment: label then manual, and manual then label | 4 |
| Product switched platform↔external after an order → that order unchanged | 3, 4 |
| An order placed before Stage 3 → unchanged behaviour | 3, 4 |
| Duplicate label purchase: double click, concurrent requests, retry after a carrier timeout | 4 |
| Label request with a foreign rate id, an altered parcel, an altered cost, a changed address | 4 |
| Mark shipped on unpaid, refunded and cancelled orders, and over an existing label | 4 |
| B1 unchanged: expected fee, receipts, shipping revenue, post-purchase funnel | 2, 3 |

- Added in revision 3, for the per-item zone method and the clarified rules:

| Scenario | Stage |
|---|---|
| Per-item zone: 1, 2, 3 and 5 units | 3 |
| Per-item zone with an offer table, and with each offer override (free, flat, calculated): precedence unchanged | 3 |
| Per-item zone, mixed platform and external units: all counted once, no fallback added | 3 |
| Per-item zone: buyer quantity, a multi-unit price, a multi-quantity add-on, and combinations | 0, 3 |
| Per-item zone: the add-on's own charge is skipped; flat and free zones: applied | 3 |
| Carrier quote unchanged by an add-on that fits the parcel: its own charge is still skipped | 3 |
| Unmeasured platform add-on dropped by the packer: its own charge is applied | 3 |
| Existing free, flat, box-priced and carrier zones, and existing offer tables: charges identical before and after | 0, 3 |
| The add-on decision is identical from checkout, the extras page, cart, the receipt and the ledger | 2, 3 |
| Fallback missing: platform-only sale unaffected; sale with an external unit refused | 3 |
| Label: carrier succeeds but the response is lost → retry returns the same label | 4 |
| Label: outcome undeterminable → held for reconciliation, nothing bought | 4 |
| Label: stored rate expired, or for another order, parcel or address → refused | 4 |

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

## 9. Decisions

### 9.1 Decided by the author (2026-12-10)

| # | Decision |
|---|---|
| 1 | Shipping management and shipping pricing are independent. |
| 2 | External fallback on box-priced and carrier-rated zones: free, flat per order or flat per item, mutually exclusive, enforced by the API. Explicit zero is free; unset is never free. Per-item counts physical units. |
| 3 | Mixed sales: parcel from platform items, fallback from external items, one Shipping charge. No fallback on free, flat or per-item rules. No component charged twice. |
| 4 | Free shipping does not waive an add-on's own shipping charge. |
| 5 | `fulfillment.shipping_management`, `platform` by default, physical products only, no migration. Size, weight and box controls hidden while external, values preserved. |
| 6 | Snapshot on every physical order line. Orders without one keep legacy behaviour. Nothing rewritten. |
| 7 | Two-part fulfilment and "Partially shipped". Shipments name the items they cover. |
| 8 | Label rate and cost binding, duplicate protection and mark-shipped guards are in this plan. |
| 9 | Stages 0–5 as proposed. The checkbox ships last. |
| 10 | Extended regression matrix (§8.1). No new free-shipping thresholds, supplier integrations or unrelated enhancements. |

### 9.2 Final clarifications (2026-12-10, revision 3)

| # | Decision |
|---|---|
| 11 | "Flat rate per item" is a native zone method, added in Stage 3. Five mutually exclusive methods. Existing calculation reused; offer override precedence preserved. The external fallback still applies only to box-priced and carrier-rated zones. |
| 12 | The `kind` / `amount` naming for the fallback is approved. |
| 13 | Incomplete configuration can be saved. Warn with a link when it matters, refuse only an affected checkout, never interfere with platform-only orders. |
| 14 | The add-on rule is "the selected method already accounts for the add-on", from one authoritative function used by checkout, extras, cart, receipts and ledger. |
| 15 | Stage 0 investigates quantity behaviour. A pre-existing defect is reported with a proposed correction first; existing merchant charges are not changed silently. |
| 16 | Label purchases survive ambiguous provider responses through idempotency or reconciliation, and hold when the outcome is unknown. Stored rates are bound to tenant, order, scope, parcel, destination and validity. |

Nothing is open. Stage 0 findings are reported before Stage 1 starts.

## 9.3 Stage 0 findings (2026-12-10, DEV)

**Built** (commit `56da0b5e`): `domain/shipping_scope.py`, and every inline "does it ship" test now calls it.
Behaviour-preserving: the four existing questions keep their own names and answers. Full suite green
(10,474 passed). Deployed to dev (`jb-stripe-link-stack-dev` UPDATE_COMPLETE): 624,870 bytes, 321 resources,
+0 / +0 against the deployed stack, NORMAL. The dev shipping-quote endpoint answers as before.

**Finding 1: a price that includes several units is shipped as one (pre-existing defect, NOT changed).**

Checkout and the shipping quote count the buyer's quantity only. The units a price includes ("3 Items" tier,
a 2-pack add-on) are ignored. The label side, reading the paid order, counts all of them.

| Sale, per-item shipping at $2.99 | Charged today | Things posted | Should be |
|---|---|---|---|
| 1 × single item | $2.99 | 1 | $2.99 |
| 3 × single item | $8.97 | 3 | $8.97 |
| 1 × "3 Items" tier | **$2.99** | 3 | $8.97 |
| 2 × "3 Items" tier | **$5.98** | 6 | $17.94 |
| 1 item + 3 × 2-pack add-on | **$11.96** | 7 | $20.93 |

- **Flat-rate and free shipping are unaffected.** They never count units.
- **Per-item shipping** (an offer's own table today, the new zone method in Stage 3) undercharges.
- **Box-priced and carrier-rated shipping** quote a parcel for fewer things than are posted, so the label costs
  more than the buyer paid. The variance is recorded at label time but nothing stops the sale.
- **An add-on's own shipping charge** is per price taken, not per thing inside it. That is the merchant's
  setting on the price and is correct as it stands.
- **Dev exposure:** 4 active offers of one tenant (2 test, 2 live-mode records in dev) sell tiers of up to 4
  units on a carrier-rated zone. **Prod was not scanned**: the read was blocked because Stage 0 is authorized
  for DEV only. A read-only prod scan needs the author's go-ahead.
- Pinned by `tests/test_shipping_scope.py::HowCheckoutCountsUnitsToday`, with the corrected figures in comments.

**Proposed correction (awaiting approval, nothing changed):**

- Checkout's unit count and the parcel quantity both use `shipping_scope.physical_units` (buyer quantity ×
  units the price includes, multiplied once).
- The server derives the included units from its own offer and price records, never from the page.
- Ship it inside Stage 1, which already changes carrier-rated checkout, so quotes, re-rating and the
  per-item count move together and pages are republished once.
- Effect on merchants: shipping rises on multi-unit prices under per-item, box-priced and carrier-rated
  rules, to what the parcel actually is. Flat and free are untouched. The affected offers are listed before
  release.

**Finding 2: the four "does it ship" tests disagree only on products that do not exist in dev.**

| Product | Packer / labels | Page composer | Checkout address | Config read / add-ons |
|---|---|---|---|---|
| physical, `requires_shipping: true` | ships | ships | ships | ships |
| digital, `requires_shipping: false` | no | no | no | no |
| physical, `requires_shipping: false` (dashboard writes this for a physical lead-capture product) | no | no | **yes** | **yes** |
| not typed physical, `requires_shipping: true` | ships | ships | **no** | ships |
| physical, no `requires_shipping` at all | **ships** | **no** | ships | ships |

- Dev holds 30 products: 24 physical/true and 6 digital/false. **None disagree.**
- **Proposal:** unify to the single classification of §3.2 in Stage 3, after the same read-only count on prod
  confirms no product would change. Until then each caller keeps its present answer.

**Not found:** any behaviour change. Nothing in Stage 0 alters a charge, a parcel, a page or an order.

## 9.4 Production scan (2026-12-10, read-only)

Nothing was written. Products, offers, pages, shipping settings and orders were read in both modes.

**Multi-unit shipping defect: no production offer is affected.**

- Shipping zones in production: two tenants, both **flat per order** ($3.00 and $6.99). No carrier-rated
  zone, no box-priced zone, no offer with a per-item table.
- One offer sells a multi-unit price: `offer_1Zcbhhgv6Ab` ("Freeze-Dried Beef Liver", tiers of 1 and 2),
  active, with a live and a test copy, on both a draft and a published page. Its zone is flat $6.99.
  - Before the correction: $6.99 for either tier. After: $6.99 for either tier. A flat rate never counts units.
- So the correction changes no charge in production today. It starts to matter the day a production tenant
  turns on carrier rates, box prices or per-item shipping.

**The three unusual product shapes: none exist in production.**

- 24 products: 13 live physical that ship, 5 live digital that do not, 6 test-mode physical that ship. Every
  one is either *physical + ships* or *not physical + does not ship*.
- Dev is the same: 30 products, none unusual.

**Historical orders hold enough to keep their present fulfilment behaviour.**

- 24 order records (1 live, 23 test).
- Checkout orders carry `line_items` with a product id on every line; six have a tier size (`unit_quantity`
  above 1) and eight have an add-on line. The label side already multiplies those.
- Twelve follow-on orders carry only a `product` block, which is what the label side already falls back to.
- No order is rewritten. An order without the new `shipping_unit_quantity` is packed exactly as before.

## 9.5 Intended classification of the unusual product shapes (documented now, enforced in Stage 3)

Behaviour is **not** unified until Stage 3. Until then each caller keeps its present answer (§9.3, Finding 2).
This is the classification Stage 3 implements, with the precedence between conflicting properties.

**Precedence, highest first:**

1. **`product_type` decides whether a product can ship at all.** Only `physical` can.
2. **Within physical, an explicit `requires_shipping: false` wins.** Absent or `true` means it ships.
3. **`shipping_management` is read only for a product that ships.** It chooses `platform` or `external`.

| Product shape | Class | Why | On create or edit (Stage 3) |
|---|---|---|---|
| physical, `requires_shipping: true` | `platform` or `external` | the ordinary case | allowed |
| not physical, `requires_shipping: false` | `none` | the ordinary case | allowed |
| physical, `requires_shipping: false` | `none` | rule 2. The dashboard writes this for a physical lead-capture product; it also fits collection in person | allowed. `shipping_management` is rejected on it |
| not physical, `requires_shipping: true` | `none` | rule 1. A download or a service has nothing to post | **rejected** |
| physical, no `requires_shipping` | ships | rule 2. Absent is not "no" | allowed, and saved as `true` so the record states it |
| no `product_type` | by rule 2 for an existing record | nothing to rank | **rejected** (a type is required) |
| `shipping_management: external` on a product that does not ship | `none` | rule 3 | **rejected** |

- **Existing records are not rewritten.** There are none of these shapes in dev or production, so the
  unification changes no product. A read-only count is repeated on production immediately before Stage 3 ships.
- **What changes for the shapes when Stage 3 lands** (today's disagreements, §9.3):
  - physical + `false`: checkout stops collecting an address and stops reading shipping settings for it.
  - not physical + `true`: the packer and labels stop including it.
  - physical + absent: the page composer starts treating it as shipping.

## 9.6 Stage 1 results (2026-12-10, DEV only)

**Built and deployed to dev** (commit `54c3ab6d`). Not deployed to production.

**1. Physical quantity, calculated once.**

- `shipping_scope.shipping_lines` restates purchase lines as things to post: buyer quantity × units the
  selected price includes. `pricing.price_units` reads the included units from the offer's tier, then the
  price. Never from the page.
- Used by: the shipping quote, checkout, the parcel packer, follow-on purchases and the label.
- Checkout stamps `metadata[physical_units]` for multi-unit prices. The order line records it as
  `shipping_unit_quantity`, a shipping-only field, so the label packs what the buyer was quoted for.
- **Unchanged:** Stripe line quantities, merchandise amounts, the platform fee, the add-on's own shipping
  charge (still per price taken), free and flat shipping, and the ledger's unit count (it reads
  `unit_quantity`, which is untouched).

| Sale, per-item shipping at $2.99 | Before | After |
|---|---|---|
| 1 × single item | $2.99 | $2.99 |
| 3 × single item | $8.97 | $8.97 |
| 1 × "3 Items" tier | $2.99 | **$8.97** |
| 2 × "3 Items" tier | $5.98 | **$17.94** |
| 1 item + 1 × 2-pack add-on | $5.98 | **$8.97** |
| 1 item + 3 × 2-pack add-on | $11.96 | **$20.93** |
| 2 × "3 Items" tier + 3 × 2-pack add-on | $14.95 | **$35.88** |

**2. A quote is required where it is required.**

- A carrier-rated or box-priced sale with a parcel and no usable quote is refused: HTTP 409
  `shipping_quote_required`. Nothing is created at Stripe. Checkout and cart checkout answer the same way.
- The quote endpoint returns `quote_required`. The page holds both Buy paths, shows the reason and moves the
  buyer to the shipping fields.
- Checkout re-packs and re-fingerprints the final products, quantities and destination. A quote for a
  different cart is re-rated for the real one; when it cannot be re-rated the sale is refused, not opened at zero.
- **Preserved:** flat and free zones never need a quote. Goods nobody measured still ship free and the
  tenant is told (the existing P0a decision).

**3. A different postcode at Stripe.**

- Stripe's address field carries a note naming the quoted postcode (carrier quotes only).
- The order records that a carrier priced it. If the buyer shipped to another postcode, the Orders screen
  says so, the label rates show the re-rated difference, and **the label waits for the tenant's
  acknowledgement**. Payment, receipt and Mark shipped are not held.

**Deviations from the plan text, for review:**

- The re-rate happens when the tenant opens the label rates, not in the payment webhook. The webhook function
  cannot read shipping settings, and a carrier call does not belong in the payment path. Detection at payment
  (both postcodes recorded) is unchanged.
- The label waits on **every** carrier-quoted order whose postcode changed, not only above tolerance. The
  label endpoint cannot yet verify the price it is handed (Stage 4 binds it), so it does not wave any
  difference through. Bulk label buying leaves such orders for individual purchase.
- Follow-on purchases now count things as well (previously lines). On a per-item rule, a follow-on item
  added to an order holding two or more of one price could come out free.

**Findings not changed:**

- Flat zones that disagree across destinations, with no country chosen, still open with no shipping charge.
  Existing behaviour; proposed for Stage 2 with the single Shipping charge.
- A flat quote names no carrier service, so checkout prices it from the zone again. Same number; no change needed.
- The offer checkout link ignores a `quantity` parameter (quantity comes from the offer or the cart). A quote
  asked for a different quantity is re-rated at checkout for the real cart. Existing behaviour.

**Dev verification** (test mode, measured fixtures `offer_S1shipFlask`, carrier-rated zone, real carrier rates):

| Cart | Things | Quoted | Stripe was told |
|---|---|---|---|
| 1 item | 1 | $5.98 | n/a |
| 3 single items | 3 | $6.36 | n/a |
| one 3-tier | 3 | $6.36 | $6.36 |
| 1 item + one 2-pack add-on | 3 | $6.41 | $6.41 |
| 1 item + three 2-pack add-ons | 7 | $7.14 | $7.14 |
| one 3-tier + three 2-pack add-ons | 9 | re-rated | $7.60 |

- No postcode: `quote_required: true`, no options.
- Checkout with no quote: 409, "Shipping needs your postal code", no session.
- Checkout with a quote for a smaller cart: re-rated to the real cart ($5.98 quoted, $6.36 charged).
- Stripe line quantities and amounts were the buyer's. The add-on's own charge was dropped where the carrier
  quote already held the add-on, as B1 requires.
- Unmeasured product on the same zone: still free, session opens.
- All seven probe sessions were unpaid and expired. All 16 published dev pages were republished and carry the guard.
- **Not exercised on dev:** a paid multi-unit order through to a bought label. That needs a test payment,
  which the author makes. Covered by tests.

**Regression:** 10,537 passed, 3 skipped (known), 1 deselected (known). New: `tests/test_shipping_stage1.py`
(60 tests, 24 sub-cases); the Stage 0 defect pins in `tests/test_shipping_scope.py` now hold the corrected
figures; eight tests that pinned the old silent zero now expect the refusal.

**Capacity:** 624,870 bytes, 321 resources, +0 / +0 against the deployed dev stack, NORMAL. No new function,
route, table or environment variable.

## 9.7 Decisions after Stage 1 (2026-12-10)

- **Production scan accepted.** No historical migration or financial correction is required.
- **Product classification (§9.5) approved**, with its validation rules, for Stage 3.
- **Stage 1 deviations approved:**
  - Re-rating happens when the merchant opens shipping rates. Carrier calls stay out of the payment
    confirmation path.
  - The label waits on every changed postcode **temporarily**. **Stage 4 requirement:** restore the original
    tolerance policy (hold only above tolerance) once server-side rate and cost binding exists.
  - Follow-on purchases count physical quantity.
- **Unmeasured products: behaviour preserved for now. Stage 3 investigation requirement:**
  - Missing measurements on a platform-managed product must not permanently be treated as intentional free
    shipping when carrier or box pricing needs them.
  - An externally managed product must not require measurements. It uses the zone's pricing or the external
    fallback.
  - Any proposed change to existing merchant behaviour is reported before it is implemented.
- **Recorded separately, not to be changed as part of this program:** the offer checkout link ignores a
  `quantity` parameter (quantity comes from the offer or the cart).
- **Outstanding before any production authorization:** one paid multi-unit TEST checkout on DEV, carried
  through to a bought label. The author makes the payment. The dev tenant's test-mode provider key is a
  provider test key, and a live key is withheld in test mode (`domain/shipping_keys.py`), so the label
  cannot incur a real charge.

## 9.8 Stage 2 results (2026-12-10, DEV only)

**Built and deployed to dev** (commit `1cf048c1`). Not deployed to production.

**1. One Shipping charge on one-time checkouts.**

- An add-on's own shipping charge is *additional shipping*. It is added to every shipping option
  (`shipping_charges.with_additional_shipping`), so the buyer reads one Shipping figure and no second line.
- Each option rises by the same amount and keeps its name. A free method is shown as "Shipping", because free
  shipping waives the rate, not the add-on's own charge. With no method at all, the additional amount is the
  Shipping charge.
- A method that already accounts for the add-on (a carrier quote that held it, a per-item rate) gets nothing
  added, as before.

**2. Subscriptions keep a line.** A subscription checkout has no shipping option to join. The add-on's
shipping stays a one-time line on the first invoice, now named "One-time shipping".

**3. The two amounts stay separate internally.**

- Session metadata: `bump_postage` (per unit) and `bump_postage_total` as before, plus
  `bump_postage_in_shipping` when it is inside the option (`bump_postage_line` when it is a line).
- Order record: `shipping_amount` is still the method's own rate, `bump_shipping_amount` the additional part.
  New: `shipping_charged_amount`, the single figure Stripe showed. Ledger, receipts and the quote variance
  read the same two fields they always did, so nothing downstream changed.
- Expected platform fee: shipping is counted once. Sessions from before Stage 2 read exactly as before.

**4. Wording.** "Postage" is "Shipping", "Additional shipping" or "One-time shipping" wherever a buyer or
merchant reads it: Stripe lines, receipts, the extras page, the cart drawer, the price form ("Additional
shipping charge for this bump"), Shipping settings, Reports, the order drawer, error messages.

- Also changed, for the same reason: the return-policy sentences ("Return shipping is on us."), the
  return-settings questions, and the order export's column heading ("Shipping cost").
- Field names, metadata keys and CSS hooks keep the old word. Nothing is migrated.

**5. Extras page.** Merchandise subtotal, Additional shipping and Current subtotal are separate rows, with
"Final shipping and applicable taxes are calculated at checkout." underneath. A subscription shows One-time
shipping and First payment subtotal.

**6. Destination-dependent flat rates.**

- When the tenant's rates differ by country and no country is known, checkout is refused (the same 409 as a
  missing quote, reason `destination`) instead of opening with no shipping charge.
- **Preserved:** explicit free shipping, rates that are the same in every country, an offer's own rate, no
  zones configured at all, downloads, and subscriptions (which charge no shipping option).
- **Consequence to know:** a page with the shipping element switched off, on a tenant whose rates differ by
  country, can no longer be bought from. The element is on by default and is what names the country.
  Production has no tenant in this position: both tenants with zones have a single flat zone.

**Dev verification** (test mode, unpaid sessions, all expired):

| Cart | Stripe lines | Stripe shipping |
|---|---|---|
| Flat $5.00, 1 item | item | Standard $5.00 |
| Flat $5.00, 1 item + one 2-pack add-on ($1.50 own shipping) | item, add-on | Standard **$6.50** |
| Flat $5.00, one 3-tier + three 2-pack add-ons | item, add-on ×3 | Standard **$9.50** |
| Carrier-rated, one 3-tier + three 2-pack add-ons, quoted | item, add-on ×3 | Ground $7.59 (nothing added) |
| Carrier-rated, no quote | refused, 409 | none |
| Subscription + add-on ($3.00 own shipping) | plan, add-on, **One-time shipping $3.00** | none |

- Every shipping option carried the shipping tax code. Stripe line quantities and amounts were the buyer's.
- Stamps were as designed (`in_shipping` on the flat carts, `line` on the subscription, neither on the quote).
- 18 published dev pages republished. The extras artifacts hold the three rows and no visible "postage".
- **Not exercised on dev:** the destination refusal (no dev tenant has rates that differ by country) and a
  paid order through receipt and ledger. Both are covered by tests; the paid run is the outstanding test in §9.7.

**Regression:** 10,588 passed, 3 skipped (known), 1 deselected (known). New: `tests/test_shipping_stage2.py`
(47 tests). Updated: tests that pinned the separate line, the old wording, and the old silent zero on
differing zones.

**Capacity:** 624,870 bytes, 321 resources, +0 / +0, NORMAL.

**Dev fixtures** (test mode): `offer_S1shipFlask` (carrier-rated) and `offer_S2shipFlat` (flat $5.00), each
with a published page, selling a measured product in tiers of 1 and 3 with a 2-pack add-on.

## 9.9 Decisions after Stage 2 (2026-12-10)

- **Stage 2 is approved on dev.** Paid end-to-end verification and browser verification remain outstanding.
- **Wording.** Every terminology change is approved, including return policies, return settings and the
  order export headings. "Postage" is not restored anywhere.
- **Refusing a checkout that needs a destination and has none is approved.**
- **Recorded requirement, not yet built: a merchant-facing page validation.**
  - The configuration: shipping rates differ by destination, and the page's shipping element is switched off.
    Nothing on that page can name the buyer's country, so every checkout from it is refused.
  - The merchant must be warned in the page editor, before a customer meets the refusal.
  - It is its own piece of work. It was deliberately left out of Stage 3 and has no stage assigned yet.
- **Dev verification of destination-dependent flat rates is required before production authorization**, on
  isolated test fixtures. Done in Stage 3 (§9.10).
- **The author runs both paid tests** (carrier-rated and flat-rate) on the supplied dev pages. Afterwards the
  following are verified: the Stripe payment and application fee amounts; the order's shipping breakdown; the
  receipt's merchandise and shipping totals; ledger reconciliation; nine physical units on the carrier-rated
  parcel; the Shippo TEST label and fulfilment record; no duplicate additional shipping; no platform fee
  discrepancy. The paid tests do not block Stage 3 development. They are prerequisites for production.
- **Stage 3 scope, as authorized:** per-item zones; one external fallback per zone; physical quantities;
  mixed-order pricing; the add-on rule; per-line snapshots on checkout, add-ons, follow-on purchases and
  renewals; product classification and validation; historical orders untouched.
- **Pricing rule restated by the author:** free, flat-per-order and flat-per-item zones apply their method to
  every physical product whoever ships it, with no fallback added. Box-priced and carrier-rated zones price
  the platform parcel and the external fallback separately, then show one charge.
- **Unmeasured products:** investigate and report a proposed correction and its merchant impact before any
  behaviour changes. Missing measurements on a platform product must not be read forever as intentional free
  shipping where the method needs them. External products must never need dimensions or weight.
- **The product editor's Shipping Management checkbox stays unavailable until Stage 5.** External products
  cannot be created through ordinary merchant API requests until pricing, fulfilment and label safeguards are
  complete. Controlled dev fixtures are allowed.
- Unchanged: no production deployment; Part C apply unauthorized; Payment Method Settings disabled in
  production with Phases 4 and 5 paused.

## 9.10 Stage 3 results (2026-12-10, DEV only)

**Built and deployed to dev** (commit `4af83f7f`, backend and dashboard). Not deployed to production.

**1. One classification.** `shipping_scope.classify` answers `none`, `platform` or `external` by the approved
precedence (§9.5). The four historical questions are now the same answer.

- The refused shapes are refused **on a save only** (`validate_product_shipping_class`, called by the products
  handler). The shared product validator also runs at publish time on stored records, so the rule was kept
  out of it: a record written earlier keeps publishing.
- A physical product saved with no answer is stored as `requires_shipping: true`.

**2. External is not yet a merchant's choice.** The products API answers 400
`shipping_management_unavailable` (`shipping_scope.EXTERNAL_SELECTABLE = False`). Verified on dev. The domain
accepts the value, so fixtures written directly to the table exercise the rules. No dashboard control exists.

**3. Zones.**

- New method `per_item`: the amount times every physical unit in the sale, whoever ships it.
- New `external_shipping_fallback: {kind: free | flat | per_item, amount}`, validated as one answer. Stored
  on any zone, used only on box-priced and carrier-rated zones.
- Free, flat and per-item zones never add it. An offer's own rate table is priced alone.
- Box-priced and carrier-rated zones: the packer takes platform lines only; the fallback is worked out for
  the external units and added to every option. Each option carries `external_amount`, and the session
  carries `shipping_external_amount`, so the parts stay separable.
- A sale with no platform parcel is priced by the fallback alone and needs no postcode.
- A cached carrier quote already holds the fallback; it is subtracted before the quote is reused, so asking
  twice does not add it twice.

**4. The fallback is not set.** `needs: external_fallback` from the quote endpoint (the page holds Buy and
says "Shipping is not available for this order yet."), and checkout answers 409
`external_shipping_fallback_required` with wording that does not ask for a postcode. A platform-only sale is
never affected. The Shipping screen shows the §4.5 warning, from the server, only when an external product
exists.

**5. One add-on rule.** `shipping_charges.add_on_shipping` decides from the method (§4.4 table).
`_shipping_prices_bumps` is gone; `order_bumps.postage_rule` is now a view of the same function. Pages decide
per add-on: the rule carries an `external` table and an `unpacked` table when the offer has such an add-on.

**6. Snapshots.** `ship_mgmt` (continuing in `ship_mgmt_2`..`_4` for a long cart) on the session and on the
subscription. The webhook writes `shipping_management` on each physical order line; a one-click purchase
writes it on its `product` block. The packer and the label gate read the line first and the product second.

**7. Shipping screen.** Five-way method choice, amount per order or per item, the 1 / 2 / 3 / 5 item preview,
the external fallback choice with its amount, preview and status line. The fallback round-trips on save.

**Dev verification** (test mode, unpaid sessions, all nine expired). The account-level zone was not touched;
four fixture Sites carry their own zones.

| Case | Result |
|---|---|
| **Destination-dependent flat rates** (US $7.00, CA $12.99) | quote: $7.00 for US, $12.99 for CA |
| ... no destination named | refused, 409, no session |
| ... destination US / CA | session opened at $7.00 / **$12.99**, address limited to that country |
| ... CA + one 2-pack add-on ($1.50 own shipping) | **$14.49**, one Shipping figure |
| **Per item $2.99**: 3-tier + three 2-packs + 1 external gadget | 10 units, **$29.90**; no add-on charge added |
| **Carrier + per-item fallback $2.99**: flask + 3 external gadgets | carrier $5.98 alone; **$14.95** with them; `shipping_external_amount` 897; gadget's own $2.00 skipped |
| ... external-only offer, no postcode | "Shipping" **$2.99**, no carrier call |
| **Carrier + flat fallback $5.00**: flask + 1 external gadget | $5.98 + $5.00 + gadget's own $2.00 = **$12.98** |
| **Account zone, no fallback**: flask + external gadget | quote `external_fallback`; checkout refused, 409 |
| ... external-only offer | refused, 409 |
| ... platform-only, quoted | opened at the carrier's $6.36, unaffected |
| ... platform-only, no quote | refused as in Stage 1 |

- Every session carried `ship_mgmt` with the right letter per line.
- 22 published dev pages republished. The extras pages show the external add-on with its own table, matching
  what checkout charged in each case.

**Deviations and limits to know.**

- **Renewals.** A cycle invoice names Stripe's price, not ours. The snapshot is applied only to a one-line
  renewal whose subscription names that price. Any other renewal reads the live product, as before.
- **Follow-on purchases** price through the same resolver and get the same fallback. When the fallback is
  missing they charge no shipping and record the reason, as every other follow-on failure does. They are not
  refused. Whether they should be is a Stage 4 question.
- **Previews** on the Shipping screen are computed in the browser with the same arithmetic, pinned by a test.
  They do not call the server.
- **The warning** is on the Shipping screen only. The publish check and the product editor follow with the
  checkbox in Stage 5; no merchant can have an external product before then.
- **Changes inside the approved rules** that a merchant could notice:
  - a physical product marked "not shipped" no longer collects an address;
  - an add-on with no measurements keeps its own shipping charge beside a carrier quote (it was dropped);
  - an offer that overrides a carrier zone with a flat or free rate now adds the add-on's own charge.
- The Shipping screen was built and deployed but not checked in a browser.

**Regression:** 10,720 passed, 3 skipped (known), 1 deselected (known). New: `tests/test_shipping_stage3.py`
(132 tests). Updated: the tests that pinned the four-way disagreement and the old page script.

**Capacity:** 624,955 bytes, 321 resources, NORMAL. No template file changed; the measurement reads +85 bytes
and +0 resources against the deployed stack.

**Dev fixtures** (test mode): external product `local_S3extGadget1` (no measurements); offers `offer_S3mixed`
and `offer_S3extOnly`; Sites `site_S3destFlat01`, `site_S3perItem001`, `site_S3livePerIt1`,
`site_S3liveFlat01`, each with a page of the matching name.

## 9.11 Unmeasured products: findings and a proposed correction (not built)

**What happens today.** "Unmeasured" means a platform product with no size of its own.

| Zone method | Every platform item unmeasured | Measured and unmeasured together |
|---|---|---|
| Free, flat, per item | charged as configured; size is never read | the same |
| Carrier-rated | **ships free**; the buyer is told nothing | the carrier rates the measured items only, one parcel per item with no box; the unmeasured item rides free |
| Box-priced | **ships free** | no box price exists; **checkout is refused** (since Stage 1) |

- The merchant is told on the Shipping and Products screens, and in a log line. Nothing is recorded on the
  order, so there is no count of how many orders shipped free for this reason.
- The page hides its shipping element when nothing on the offer is measured.
- A label cannot be bought for an order holding an unmeasured product until it is measured.
- A follow-on purchase of an unmeasured product charges no shipping.
- Product validation requires the measurement keys to exist but accepts null, so an external product needs
  no measurements. Verified on the dev fixture.

**Why it needs correcting.** Free shipping here is a default nobody chose, with no end date. It also behaves
three different ways for the same gap, depending on the zone and what else is in the cart.

**Proposed correction, for approval.**

1. **Record it.** When a sale ships free because of missing measurements, stamp the order. Show the count
   and the affected products on the Shipping screen. No change to any charge.
2. **Make it a choice.** On box-priced and carrier-rated zones, add one setting for platform products that
   have no measurements: free, flat per order, or flat per item. It is the external fallback's shape, and an
   explicit free stays valid.
3. **Price mixed carts with it.** Parcel price for the measured items plus the setting for the unmeasured
   ones, in one Shipping charge. This replaces both the silent free ride and the box-zone refusal.
4. **End the silent default.** Where the setting is unset, keep today's free behaviour for a stated notice
   period, with a warning naming the zone and the products. After it, an affected sale is refused with a
   merchant-fixable reason, as a missing external fallback is.

**Merchant impact.**

- **Production today: none.** Both tenants with zones use a flat rate per order, which never reads a size.
- **Dev:** the dev tenant has a carrier zone and about 28 unmeasured products; those sales ship free today
  and would show the warning.
- **Later:** a merchant who turns on carrier or box pricing with unmeasured products ships them free today
  without being asked. After step 4 they must measure the products or choose a rate.
- Externally managed products are outside all of this. They are never measured and never packed.

## 9.12 Decisions after Stage 3 (2026-12-10)

Stage 3 is approved on DEV, subject to the outstanding verification below.

1. **Unmeasured platform-managed products: no new fallback.** The correction proposed in §9.11 is replaced
   by this rule:
   - free, flat-per-order and flat-per-item pricing never need measurements;
   - a platform-managed product on a carrier-rated or box-priced configuration needs enough measurements to
     calculate a parcel;
   - an externally managed product never needs measurements;
   - a mixed parcel must not silently leave an unmeasured platform-managed product out of the calculation;
   - missing measurements are incomplete configuration, not intentional free shipping.

   Merchants can still save an incomplete product. The affected purchase is refused when the effective
   shipping method needs measurements. **This is built with the Stage 5 merchant warnings, not before**, so
   that checkout and follow-on purchases change together and the merchant is told first. No new setting, no
   counter, no schema. The production scan found no carrier-rated or box-priced zones, so no notice period
   is planned; **reconfirm that exposure before any production deployment.**
2. **Follow-on purchases** are held to the same shipping rules as the first checkout. One that cannot be
   priced is refused before payment, the original order is untouched, the buyer is told the offer is
   unavailable and continues, and the merchant gets an actionable diagnostic. Never a silent $0.
3. **Renewals:** every physical line of a newly created renewal order gets an immutable shipping management
   record. A change to the product affects future renewals. Historical orders are never rewritten and a
   missing historical classification is never guessed.
4. **Stage 4 authorized on DEV only**, including the postcode tolerance: the greater of $2.00 or 25% of the
   original comparable parcel rate.
5. **External shipping management stays unavailable** through the products API and the product editor until
   Stage 5. Controlled DEV fixtures are allowed.
6. No production deployment is authorized. Part C apply stays unauthorized. Payment Method Settings stays
   disabled in production with Phases 4 and 5 paused.

## 9.13 Stage 4 results (2026-12-10, DEV only)

Built and deployed to DEV (backend, then dashboard; published DEV pages republished for the follow-on
script). Nothing in production.

### What was built

| Area | Result |
|---|---|
| Two-part model | An order's physical lines are the `platform` part (the parcel we pack) and the `external` part. A shipment records `covers` (`platform`, `external` or `all`; absent means `all`, so every existing shipment keeps its meaning) and the `items` it covered. |
| Statuses | New `awaiting_shipment` (external-only, nothing to label) and `partially_shipped`. The state is computed over the fulfilment group, so a follow-on order reads as shipped when the group's label is bought. |
| External-only orders | Never need a size, can go to any country, cannot be rated or labelled (409 `external_fulfilment` at the endpoint, not only on screen), and are completed with Mark shipped. |
| Mixed orders | Only platform items are packed. A label covers the platform part and never marks external items shipped. Both sequences work: label then Mark shipped, or Mark shipped then label. |
| Label endpoint | Accepts the order, the parcel number and the rate id. The server re-packs the parcel, takes the cost from the rate it stored, and ignores any parcel, amount or currency in the request. It now applies the full product gate (payment, refund, cancellation, address, measurements). |
| Stored rates | Held on the shipment row as a `draft` for one hour, bound to tenant, order, shipment id, parcel, destination and expiry. Any mismatch is refused with a specific code and the merchant asks for rates again. |
| Duplicate purchase | `draft → purchasing → purchased` with conditional writes. Of two simultaneous requests one reaches the carrier; the other gets `purchase_in_progress`. A second click returns the first label. |
| Ambiguous carrier response | A timeout, network error, 5xx or unreadable reply leaves the row at `purchasing`, flagged for reconciliation. The next attempt asks the carrier what it holds for that rate: a found label is recorded as the label it always was; "still working" waits; "nothing" after 120 seconds releases the claim so the merchant can quote again; "cannot ask" stays held. Nothing is ever bought on a retry. |
| Mark shipped | Refuses unconfirmed, refunded and cancelled orders in the label path's words. Records the part under its own id (`shp_<order>_manual_<part>`), so it cannot overwrite a label. Refuses a part already shipped. Claims the record before emailing, so a double click sends one email. |
| Postcode tolerance | Restored: greater of $2.00 or 25% of the comparable parcel rate. The external fallback and an add-on's own shipping charge are excluded; what a follow-on purchase paid to join the parcel is included. Cheaper and within tolerance buy without acknowledgement; above tolerance needs it; a re-rate that cannot be compared like for like holds. |
| Follow-on purchases | Refused with 409 `offer_unavailable` before any payment when the first sale would have been refused. Buyer message: "This offer isn't available right now. Your order is confirmed — you can continue." A bell notice tells the merchant to set the external shipping fallback, and is withdrawn when the gap is gone. |
| Renewals | Every physical line is stamped at order creation from the product as it is that day, matched by Stripe price or product id. |
| Overdue | The ship-date promise is kept by the platform part shipping, not by the external part. |

### Correction to §5.5: Shippo has no idempotency key

§5.5 assumed Shippo honours idempotency keys. Its documentation for creating a label describes none. Duplicate
protection therefore rests on the conditional claim plus a lookup: `GET /transactions?rate=<rate id>`, with
each result's rate checked so an ignored filter cannot hand back some other label. Our shipment id is sent
as the transaction's `metadata`.

### Changes to existing behaviour (DEV)

- The label endpoint requires rates to be requested first and applies the product gate. Previously it
  trusted the screen.
- The sender address is fixed when rates are quoted.
- A follow-on purchase is also refused when the carrier cannot rate a real parcel or the quote needs
  something else checkout would need, not only when the external fallback is missing.
- A renewal line follows the product's current classification. Stage 3 let a one-line renewal keep the
  sign-up's record; that record is now only the fallback when the product is no longer in the catalogue.
- A follow-on order's row shows the group's shipped status.
- Carrier handover (manifest, pickup) now sees every purchased label, not only an order's newest row.
- Fixed on the way: a "ships alone" product's declared box was read from the wrong level (D5); an order of
  things that are not posted no longer reads "Ready to ship" (D7).

### Not done, or different from the plan

- Strict validation of unmeasured products: Stage 5 (§9.12 item 1).
- The plan's "Awaiting a label" wording is not used; the existing "Ready to ship" stays.
- A follow-on order whose own payment is unconfirmed is not checked separately; the gate reads the order
  named in the request and the group's first order.
- The return-label purchase was not rebuilt. A timeout there marks the row failed, so a return label can
  still be bought twice after a lost reply.
- An order with `payment_status: paid` and `status: cancelled` is not treated as cancelled. Cancellation is
  read from `payment_status`, as the existing gate always did.

### Verification

- Suite: 10,831 passed, 3 skipped, 1 deselected (the known video-gallery route test). `tests/test_shipping_stage4.py`
  adds 110 tests; `dashboard` lint and build pass.
- DEV, deployed code, TEST mode, nothing bought and nobody emailed: orders list returns the new fields;
  rates and purchase on an unmeasured order return 409 `needs_measurement`; an unpacked parcel number
  returns `no_such_parcel`; another tenant gets 404; Mark shipped returns `invalid_covers` and
  `nothing_to_ship`. All 22 published DEV pages carry the new follow-on script.
- **Not exercised on DEV:** no paid DEV order contains the measured fixtures, so no rates were stored, no
  label was bought, and the conditional writes have only been checked against the request the repository
  builds, not against DynamoDB.

### Capacity

One IAM policy added (the follow-on function writes the notice). Deployed changeset: 625,494 bytes, 321
resources, **Normal** (+624 bytes, +0 resources). No new function, route, table or environment variable.

### Outstanding before any production authorization

1. Paid carrier-rated multi-unit checkout through a Shippo TEST label.
2. Paid flat-rate checkout through receipt and ledger reconciliation.
3. Browser check of the Shipping settings screen and published extras pages.
4. Paid external-only and mixed-order fulfilment, both shipment sequences.
5. Multi-line subscription renewal snapshots on a real renewal.
6. Label timeout, concurrency and duplicate-purchase safeguards against real DynamoDB and Shippo TEST.
7. Postcode changes within and above tolerance on a paid order.
8. Reconfirm that production has no carrier-rated or box-priced zones (§9.12 item 1).

## 9.14 Decisions after Stage 4, corrective work and Stage 5 results (2026-12-10, DEV only)

### Decisions (author)

1. Stage 4 accepted on DEV. Stage 5 authorized on DEV only, after two fulfilment safeguards are corrected.
2. Every order contributing items to a shipment must pass the payment gate on its own. Cancellation
   prevents new fulfilment even when the payment still reads paid.
3. Ambiguous label purchases: the claim-and-reconcile approach is approved, but "the carrier lists nothing"
   is not proof that nothing was bought. Unresolved claims are kept until safely reconciled; where no
   definitive outcome exists, reconciliation is manual.
4. Return labels are not rebuilt in Stage 5 and are **not** protected by Stage 4. Recorded as a
   high-priority backlog item (`plans/TODO.md`).
5. Production deployment, Part C apply and Payment Method Settings phases 4–5 stay unauthorized.

### Stage 4 corrective work

| Safeguard | Result |
|---|---|
| Each order judged on its own money | `fulfilment.shipping_together` returns only the group members that pass the payment gate themselves. Rates, label purchase, Mark shipped and the Orders state all use it. A confirmed original order no longer carries an unconfirmed, refunded or cancelled follow-on: confirmed items ship, the rest are left out and the screen says how many. An order that cannot ship stands alone and is refused. |
| Cancellation | `payment_gate` reads both `payment_status` and `status`; `cancelled` / `canceled` / `refunded` on either refuses new fulfilment. |
| What a shipment carried | New shipment field `order_ids`. Absent means the whole group, so existing shipments and labels keep their meaning. An order confirmed after a shipment that names other orders is not shown as shipped by it and gets its own shipment. |
| Existing records | No shipment or label is rewritten. |

### Ambiguous label purchase: four outcomes

`find_label` now distinguishes `bought` (adopt the label), `pending` (wait), `failed` (every transaction the
carrier holds for that rate is an error: the only outcome that releases the claim) and `none` (unresolved).
An unresolved claim is never released automatically. After 120 seconds the merchant sees
`purchase_unresolved` and the row carries `reconciliation {needed, state, since, checks, reason}`. The
120-second automatic release from §9.13 is gone. Release is manual, by an operator who has confirmed in
the carrier account that no label exists: `scripts/reconcile_label_purchase.py` (lists by default;
`--release` is a conditional `purchasing → failed`).

Controlled integration tests (not end-to-end; no order, no payment):

- **Real `jb-shipments-dev`:** 24 simultaneous claims produced one winner; a re-quote over a claimed row
  was refused; 12 simultaneous recordings produced one; 16 simultaneous Mark-shipped claims produced one.
  Probe rows deleted.
- **Shippo TEST key, fault injection:** a reply lost after the request was sent is found by the lookup and
  returns the same transaction when asked again; a request never sent stays `none`; an unknown rate is a
  definite error; an errored transaction reads `failed`. **Buying the same rate twice sold a second
  label**, which confirms there is no carrier-side protection.

### Stage 5: what was built

| Area | Result |
|---|---|
| Product editor | "Shipping Management" on physical products: "Managed by Junior Bay" (default, and what every existing product is) or "Managed externally". External hides the measurement and box fields and shows "Product measurements are not required". Stored values are kept and reappear on switching back. |
| Saving | Never refused. `shipping_management` is written only for physical products that ship. |
| Measured | One definition (`shipping_scope.is_measured`): length, width, height and weight, or a ships-alone product with a declared box and packed weight. |
| Strict refusal | A platform-managed product without measurements cannot be bought where the effective rule is carrier-rated or box-priced: quote answers `needs: measurements`, the page holds Buy, checkout answers 409 `shipping_measurements_required`, a follow-on purchase is refused. Same buyer wording as the missing-fallback refusal. This replaces "unmeasured ships free" (P0a) on those zones. |
| Unaffected | Free, flat per order and flat per item zones; offer overrides free and flat; an explicit shipping table on the offer; externally managed products; digital products. |
| Consistency | One resolver input (`unmeasured_units`) used by the quote endpoint, checkout, cart checkout and follow-on purchases. |
| Merchant warnings | Product editor: the existing consequence line, reworded to say buyers cannot order. External product on a zone with no fallback: "Shipping configuration incomplete…" naming the zones. Page builder health list: both conditions, per page and its Site's rules. Shipping screen: zone notes reworded. |
| Feature flag | `EXTERNAL_SELECTABLE = True`. |

### Changes to existing behaviour (DEV)

- Unmeasured platform-managed products on carrier-rated or box-priced zones are refused instead of
  shipping free. On DEV this holds three published TEST pages (Nail Laser, Security Mini Cam, Microwave
  Cooking Pan), which is the rule working.
- An unmeasured **add-on** on such a zone is refused too. Before, its own shipping charge stood in for it.
- A follow-on refusal for missing measurements is logged but raises no bell notice (the fallback refusal
  does).
- Fulfilment groups exclude members that fail their own payment gate (above).
- An unresolved label purchase no longer frees itself after 120 seconds.

### Not done, or different from the request

- **Weight stays in pounds.** The mockup shows ounces. Stored weights, the packer, carrier rating and every
  existing product are in pounds, so changing the unit is a data and conversion change, not a label.
- **Subscriptions are exempt from the measurement hold.** A subscription checkout collects an address and
  charges no shipping option (as before Stage 5), so no method prices its parcel. Holding Buy would stop a
  sale checkout accepts. Whether subscriptions should charge shipping is a separate question.
- Return labels untouched (decision 4).
- No DEV fixture produces a multi-line subscription, so the renewal check remains automated only.

### Found: one Site's quote can be served to another (corrected in §9.15)

The quote cache id is tenant, mode and a fingerprint of offer, lines, parcels and destination. The Site is
not in it. Two pages of the same offer on Sites with different shipping rules share one row for 30
minutes. Reproduced on DEV 2026-12-10: after the flat $2.99-per-item Site quoted a flask to 80202, both
carrier-rated Sites returned $2.99 for every service to that postcode, and checkout would charge it.
Present since per-Site rules shipped (S5, 2026-11-04). Needs one tenant, one offer on two Sites with
different rules, and the same destination within 30 minutes. **Recommended:** put the Site id (or the
resolved rule) in the cache seed. Not done: it changes existing behaviour and was not in scope.
The runbook uses a different postcode per fixture page to stay clear of it.

### Verification

- **Automated:** 10,886 passed, 3 skipped, 1 deselected (known video-gallery route test).
  `tests/test_shipping_stage5.py` adds 43 tests; `tests/test_shipping_stage4.py` gains 11 for the
  corrective work. Dashboard lint and build pass (warning ceiling 54 → 56, deliberate).
- **Controlled integration:** DynamoDB and Shippo TEST, above.
- **DEV, deployed code, TEST mode, unpaid sessions (all expired):** unmeasured one-time physical pages
  answer `needs: measurements` and checkout 409 with a readable page; the measured carrier page prices
  per service; the flat page charges $5.00; digital pages and the subscription page are unchanged.
- **Browser:** no signed-in browser was available. The product editor component was rendered with the
  real stylesheet in headless Chrome in all four states, and the toggle kept its values. The published
  carrier fixture page was rendered. The Shipping screen, the extras step and the Orders controls were
  **not** exercised in a browser.
- **End-to-end (paid):** none yet. See the runbook in the Stage 5 report.

### Capacity

No infrastructure change. Deployed changeset: 625,494 bytes, 321 resources, **Normal** (+0, +0).

### Outstanding before any production authorization

1. The paid runbook: carrier-rated, flat-rate, external-only, both mixed sequences, postcode change
   within and above tolerance.
2. Signed-in browser check of Shipping settings, product editor, extras pages and Orders controls.
3. A real multi-line subscription renewal (needs a fixture or a decision that automated coverage is enough).
4. A decision on the cross-Site quote cache.
5. Reconfirm production exposure, including that no production zone is carrier-rated or box-priced and how
   many platform-managed products there are unmeasured.

## 9.15 Final correction before paid verification (2026-12-10, DEV only)

### Decisions (author)

1. Correct the cross-Site quote cache on DEV now. Different postcodes are not an acceptable workaround.
2. Stage 4 safeguards accepted. An unresolved label purchase stays unresolved until definitively
   reconciled; an empty provider lookup never releases a claim. Return labels stay a separate HIGH item.
3. Approved: pounds stay the unit; unmeasured platform-managed add-ons are refused where the method needs
   measurements; the three incomplete DEV TEST pages stay held; a follow-on measurement refusal is logged
   without a bell notice.
4. Subscription shipping keeps its existing behaviour for this release. No recurring shipping pricing in
   this project.
5. Multi-line renewal: automated coverage is acceptable for this release. No subscription functionality is
   built to produce a live fixture.
6. After this correction feature development is frozen. Only defects found in final verification are fixed.
7. No production deployment without explicit authorization. Part C apply stays unauthorized. Payment Method
   Settings stays disabled in production; its phases 4 and 5 stay paused.

### The quote cache now belongs to the rules that priced it

A quote row is found by an id derived from tenant, mode and a fingerprint. The fingerprint covered the
offer id, the lines, the parcels and the destination. It now also covers a **pricing context**
(`shipping_quotes.pricing_context`) and a version number:

| Input | How it is covered |
|---|---|
| Tenant, mode | `cache_id` seed (unchanged) |
| Effective Site | The Site whose override applies is named in the effective config (`effective_site`), and the config itself is the account's settings with that Site laid over them |
| Shipping configuration | A hash of the whole effective config: zones and rules, services, external fallback, boxes, ship-from address, carrier account for this mode. Only fields that cannot price a parcel are left out (`updated_at`, connection status, return address, the other Sites) |
| Offer's shipping settings | Hash of `offer.shipping` (override, table, eligibility) |
| Cart contents, physical quantities | The lines as things to post (unchanged), plus the platform/external unit split |
| Destination | Unchanged |

The same fingerprint is what checkout compares before charging a quote, so both halves are closed with one
change: the quote endpoint cannot find another Site's row, and a quote presented at a checkout whose rules
differ is priced again under that checkout's rules, never charged. A rule edited during a quote's half hour
has the same effect.

Old rows: the version is part of the fingerprint, so no row minted before this can match. It is not found
by the quote endpoint, and a buyer still holding its id is priced again at checkout. The quote endpoint
also checks the stored fingerprint before reading a row as carrier rates.

No new table, index, route or environment variable. The cache stays the quote row itself.

**Not included, deliberately:** the merchandise total. Only an offer's own shipping table reads it (a
free-above threshold), the two code paths derive it differently (catalogue prices against the resolved
subtotal with discounts), and putting it in would re-price every such buyer at the pay button. A price
edited inside a quote's half hour on an offer with a threshold table is the remaining case. Not a
cross-Site or cross-configuration reuse.

A Site with no shipping rules of its own prices as the account does and shares the account's quotes:
the rules, carrier and warehouse are identical.

### Verification of the correction

- **Automated:** `tests/test_shipping_quote_isolation.py`, 22 tests: every order of asking across per-item,
  flat and carrier Sites; Stripe told each Site's own amount; another Site's quote at checkout; a rule,
  ship-from address, box, service list, carrier account, fallback or offer setting changed under a quote;
  settings that do not price a parcel keep the quote; number types read back differently keep the quote;
  rows from before the correction.
- **DEV, deployed code, TEST mode, real Stripe sessions (unpaid, all expired):** offer `offer_S3mixed`,
  one flask, postcode 80202, on the four fixture Sites.
  - 16 orders of asking: per-item $2.99, flat $7.00, both carrier Sites the carrier's rates, four distinct
    quote ids, every time.
  - Stripe sessions: shipping $2.99, $7.00, $6.03 and $6.03 respectively, each on its own quote.
  - Another Site's quote at checkout: the per-item quote at a carrier Site was charged the carrier's rate
    ($6.02 to $6.03, asked afresh), at the flat Site $7.00; the carrier quote at the per-item Site $2.99;
    the flat quote at a carrier Site the carrier's rate. None was charged the other Site's price.
  - Mixed cart on the two carrier Sites: the $2.99-per-item and $5.00-per-order fallbacks differ by $2.01
    on every service; sessions match.
  - Fixture Site rule edited $7.00 → $7.25 under a live quote: new quote at $7.25; the earlier quote was
    charged $7.25; other Sites untouched. Restored to $7.00.
  - `jb-carts-dev`: 37 quote rows from before the correction, none sharing an id or fingerprint with rows
    minted since.

### Dashboard lint

The two extra warnings were introduced by Stage 5: the two "Shipping Management" radios were bound with
`v-model="form.shipping_management"`, which writes to a prop (`vue/no-mutating-props`). They now emit the
choice and `Products.vue` writes the form. Back to 54 warnings; the ceiling is 54 again. The 54 that remain
are older and untouched.

### Subscription shipping: limitations (unchanged behaviour)

- A subscription checkout collects a shipping address and charges **no shipping option**. Zones, carrier
  rates, box prices and the external fallback are not applied to it, at sign-up or on renewals.
- An add-on's own shipping charge appears as a "One-time shipping" line on the first invoice only.
- For that reason an unmeasured product sold on a subscription is not held by the Stage 5 rule: nothing
  prices its parcel. It still needs measurements before a label can be bought.
- Whether shipping recurs per cycle, and how a percentage platform fee treats it, are undecided and out of
  this project.

### Multi-line subscription renewal

Automated only. `ASeveralLineRenewalAsStripeSendsIt` (`tests/test_shipping_stage4.py`, 7 tests) runs
invoices in the shape Stripe sends them through `order_record_from_invoice`: mixed classifications across
lines with quantities; two-part fulfilment; a deleted product among several lines (not guessed, the other
lines unaffected); the one-line fallback to the sign-up's record; last month's order unchanged and
fulfilled as sold after the products are swapped; the same invoice delivered twice.

**Actual multi-line renewal end-to-end verification remains outstanding.** No Stripe invoice was paid:
our checkout sells one-line subscriptions, so no DEV fixture can produce one.

### Regression and capacity

10,915 passed, 3 skipped, 1 deselected. Dashboard lint and build pass. Deployed changeset: 625,494 bytes,
321 resources, **Normal** (+0, +0).

### Next

Feature development is frozen. The author runs the seven paid TEST scenarios and the signed-in browser
checks; each is verified afterwards (charge, application fee, shipping breakdown, snapshots, receipt,
ledger, fulfilment scope, stored rates, label records, Shippo TEST credentials). Then: production exposure
reconfirmed, a consolidated verification report and a production deployment plan.

## 9.16 Defects found in final verification (2026-12-11, DEV only)

Paid tests 1 and 2 (carrier-rated and flat-rate, each through a Shippo TEST label) passed on every check.

**Paid test 3 (external-only) found one defect, corrected on DEV.** A product whose price has no synced
Stripe Price is charged with an inline line. An inline add-on line carries our price and product ids; an
inline **main** line carried none. The order line therefore had no price id, no product id and no record
of who ships it, and the externally shipped product read "Needs info: not in your catalogue" under the
platform part instead of "Awaiting shipment". The money was right: $15.00 + $2.99 charged, $0.75 fee, one
receipt, one ledger entry.

- Cause: `build_checkout_payload` sent no `product_data.metadata` for an inline main line. Older than this
  program; it also cost such a line its tier, its units and its per-product ledger attribution.
- Fix: the two keys an inline add-on already sends (`price_id`, `product_id`), read by the existing
  `order_line_items_from_stripe`. No webhook change. A synced price is sent exactly as before.
- Reach: the DEV fixture was written straight to the table and never synced. In production a line is
  priced inline when a product has no `stripe_price_id` or its `stripe_mode` disagrees with the key in
  use. How many production products are in that state is part of the exposure check before release.
- Not changed: orders already stored without line ids, including the first test 3 order. No historical
  order is rewritten.
- Verified: 4 tests (`AnInlinePricedLineStillSaysWhatItSold`); suite 10,919 passed, 3 skipped, 1
  deselected; DEV session's line carries both ids. Capacity unchanged (625,494 bytes, 321 resources).

**Paid test 3, re-run after the fix: passed.** $15.00 + $2.99 charged, $0.75 fee; the line names its
price and is recorded as shipped externally; Awaiting shipment; a rate request is refused
(`external_fulfilment`); Mark shipped wrote one manual shipment covering the external part and the order
reads Shipped.

**Mark shipped's email showed markup, corrected on DEV.** The notice printed
`write to <a href="mailto:…" style="…">…</a>.` The layout helpers escape their input; the shipping notice
(`receipts.shipment_tracking_content`) escaped first and passed an anchor in, so every line was escaped
twice (an apostrophe in a product name would have printed as `&#x27;`). Older than this program, and it
affected label notices as well as manual ones. Now plain text goes in, and the mail link is built by a
layout helper (`email_layout.contact_line`). 7 tests (`tests/test_shipment_notice_html.py`). Three other
emails escape a name or date inside `paragraph` the same way (cancellation, calendar access, invoice
paid); they print no markup and are left alone under the freeze.

The 404 after test 3's payment was the placeholder return address in the direct link the runbook
supplied, not the product. The corrected link returns to the fixture page.

### Paid TEST scenarios 4 and 5 (2026-12-11, DEV, TEST mode)

Both passed. Buyer postcode 80204, platform fee 5% of merchandise, one receipt and one ledger sale entry each,
shipping charged once, labels bought with the Shippo TEST key (`test: true`, one transaction per rate).

| | Test 4 (per-item fallback Site) | Test 5 (flat fallback Site) |
|---|---|---|
| Merchandise | $35.00 | $35.00 |
| Shipping | $9.35 = UPS Ground $6.36 + $2.99 external | $13.36 = UPS Ground $6.36 + $5.00 external fallback + $2.00 add-on's own shipping |
| Total charged | $44.35 | $48.36 |
| Application fee | $1.75 | $1.75 (discrepancy 0 after true-up) |
| Order of fulfilment | label first, then Mark shipped | Mark shipped first, then label |
| In-between state | "Partially shipped" recomputed from records | "Partially shipped" seen on screen, with the right "Still to ship" list |
| Label | UPS Ground $6.36, platform part only | UPS Ground $6.36, platform part only (Medium box, 3.35 lb, 3 items) |
| Final state | Shipped | Shipped |

Observation, not corrected under the freeze: once both parts are shipped, a mixed order's row shows only the
latest shipment's carrier and tracking, and its status wording follows that shipment ("In transit" after a
manual entry, "Label purchased" after a label). Both shipments are stored and both notices were sent.

Still outstanding: Tests 6 and 7 (postcode tolerance) and the signed-in browser checks.

### Defect found in Test 6: every order with an add-on asked for a postcode acknowledgement (2026-12-11)

Test 6 (quoted 60601, paid 60602, Flask + Brush 2-pack, UPS Ground Saver $9.86) was refused at the label
step with `shipping_review_required`, although the re-rate to 60602 was also $9.86. `comparable_quote`
treated any platform-shipped add-on as "not in the quote", which was true before the add-ons step
re-quoted with the chosen add-ons in the box and has not been since. Checkout already stamps
`bumps_in_quote` when the paid quote held them; the comparison now honours it. Orders without the stamp
are held as before. Deployed to DEV (625,494 bytes, 321 resources, NORMAL, +0/+0), commit 79b757f8.
The corrected rule gives the Test 6 order: difference $0.00, limit $2.46, no acknowledgement needed.

### Defect found in Test 7: a label beyond the postcode limit could not be bought from Orders (2026-12-11)

Test 7 (quoted 60601 at $7.40, paid to 96813, re-rated $10.68) was correctly held by the server, but the
row button and the bulk button never sent `accept_shipping_review`; only the several-parcel path did. The
tenant was told to review the rate and given nowhere to do it. Corrected in `Orders.vue` only: the rate
lookup keeps the server's review, the row says what the difference is (and asks for nothing when it is
within the limit), and the existing buy dialog shows the difference and sends the acknowledgement for the
orders the server asked about. The row button opens that dialog when a review is required. No backend
change. Dashboard deployed to DEV.

### Paid TEST scenarios 6 and 7 (2026-12-11 and 2026-12-14, DEV, TEST mode)

Both passed after the corrections above. One receipt and one ledger sale entry each, shipping charged once,
fee 5% of merchandise, labels on the Shippo TEST key (`test: true`, one transaction per rate).

| | Test 6 (within the limit) | Test 7 (beyond the limit) |
|---|---|---|
| Cart | 3 Flasks + Brush 2-pack, $56.00 | 1 Flask, $20.00 |
| Quoted / paid to | 60601 / 60602 | 60601 / 96813 |
| Buyer paid for shipping | $9.86, UPS Ground Saver | $7.71, UPS Ground Saver |
| Buyer's service re-rated | $9.86, difference $0.00, limit $2.46 | $23.07, difference $15.36, limit $2.00 |
| Acknowledgement | not asked, none recorded | asked in the buy dialog, recorded on the shipment |
| Label bought | UPS Ground Saver $9.86 | USPS Ground Advantage $10.68 (tenant's shortfall $2.97) |
| Application fee | $2.80 | $1.00 |

Also seen and corrected during these two:
- A carrier refusal (a made-up Honolulu address) left the order unshipped with no carrier transaction, and
  the row printed the stored error record whole. It now prints the carrier's message (commit 414d5481).
- The buy dialog first stated the server's comparison (the buyer's service re-rated, +$15.36) as the
  tenant's cost. It now states what the label being bought costs against what the buyer paid (+$2.97),
  and names the buyer's-service figure separately.

All seven paid scenarios have now passed. Still outstanding: the signed-in browser checks not already
evidenced by screenshots, the production-exposure reconfirmation, the final report and deployment plan.

Raised by the author, deferred until after release: rating at the buyer's real address (the quote is on a
typed postal code; Stripe collects the address afterwards). Believed to need Stripe's embedded Checkout;
to be confirmed against Stripe's documentation and designed separately. And: a mixed order's row shows
only the latest shipment's carrier and tracking.

## 9.17 Production exposure reconfirmed and release preparation (2026-12-14, read-only)

Production runs commit 165dfa89 (app stack last updated 2026-12-10 20:34 UTC): the B1 release. None of
Shipping Management Stages 0-5 is in production. Every commit since is this project's.

Read-only scan of production, 2026-12-14:

| Question | Finding |
|---|---|
| Shipping configurations | 2 tenants, both enabled, one US zone each, both FLAT ($3.00 and $6.99) |
| Carrier-rated, box-priced or per-item zones | none |
| Per-Site shipping overrides (cross-Site cache exposure) | none; the defect cannot occur in production today |
| Physical products | 19 (13 live, 6 test); 14 measured, 5 unmeasured (corrected in §9.18: this row first said all 19 were unmeasured); none with `shipping_management` set |
| Products with a price lacking a Stripe price | none |
| Offers with their own shipping rule | none (8 live, 2 test) |
| Shipment records | 0: no label has been bought or order marked shipped through the platform |
| Stored quotes | 9, all pre-isolation; the new code will not reuse them |
| Carrier connection | one tenant connected with live and test keys; b8018310 not configured (left unchanged) |

Local capacity at HEAD: 625,579 bytes, 321 resources, NORMAL. The only template change since production is
one write-only policy on the notifications table. No new Lambda, route, table or environment variable.

Not verified end to end, stated as such: a several-line subscription renewal (automated fixtures only);
return-label purchases (not protected by Stage 4, HIGH backlog); recurring shipping pricing (unchanged).

Release order when authorized: audited changeset (`--no-execute-changeset`), review, execute, backend
before dashboard, then an unpaid live probe session per tenant (expired afterwards) to confirm the flat
rates are unchanged. No production data is modified by the release. NOT AUTHORIZED as of this date.

## 9.18 Final corrections and the production behaviour-change review (2026-12-14)

### Decisions (author, 2026-12-14)

- All seven paid TEST scenarios are accepted as passed.
- The mixed-order carrier and tracking display is corrected first, on DEV only, as a presentation
  correction. No change to the shipment model.
- The distinction between the re-rated cost of the buyer's service and the shortfall of the label bought is
  accepted. Tolerance, acknowledgement and payment behaviour stay as they are.
- Rating against the real delivery address, and Stripe Embedded Checkout, stay on the backlog as a separate
  investigation. No checkout architecture change in this release.
- The author reviews in the browser: Shipping settings, the product editor (external hides measurements
  without deleting them; switching back restores them), the mixed-order presentation and the corrected
  acknowledgement dialog.
- No production changeset is created or executed until this review is approved.
- Unchanged: several-line renewal verification is an accepted limitation; return-label protection is a
  separate HIGH backlog item; Part C apply, Payment Method Settings Phases 4 and 5 and automatic fee refunds
  are unauthorized; feature development is frozen.

### Correction: each part of a two-part order answers for itself (commit `6121e9a0`, DEV)

The Carrier cell and the drawer showed the order's newest shipment. On a two-part order, recording the
supplier's part therefore hid the parcel's carrier, tracking and label. Also found: a bought label keeps its
carrier on the chosen rate, not on the shipment, so the Carrier column was blank for every label we sold.

- `fulfilment.order_fulfilment_state` adds, to each part that has gone, the shipment that took it: carrier
  name, tracking number and link, label link, ship date, label cost and that shipment's own state.
- Orders row: one line per part ("Junior Bay", "External") with carrier, tracking and state, or "Not shipped
  yet". The rate picker stays beneath while a parcel of ours is still to buy. The Label link and the Rate
  column read the parcel's shipment, not the newest one.
- Drawer: a block per part with items, state, carrier, tracking (with Copy), ship date, label cost and
  Download label. Other records (an earlier attempt, a return) are listed under "Other shipment records".
- The order's own status, once both parts have gone, is that of the part furthest behind. Before, one
  delivered part made the whole order read "Delivered".
- A one-part order reads exactly as before, apart from the carrier name now being filled in.

Checked against the paid DEV order of Test 5: Junior Bay part "UPS Ground", tracking, label, $6.36, "Label
purchased"; External part "USPS Ground Advantage", "In transit" (marked shipped by hand); order status
"Label purchased". Regression: 10,948 passed, 3 skipped (known), 1 deselected (known). Dashboard lint and
build pass. No infrastructure change.

### Production behaviour-change review

**Method.** Production offers, products, services, shipping configurations, orders, shipments and pages were
read once (read-only) on 2026-12-14. The production code (`165dfa89`) and the release candidate were then
run side by side on that snapshot with AWS access disabled, so nothing could be written:

| Comparison | Cases | Result |
|---|---|---|
| Stripe Checkout payload, every offer × every price choice × add-on combinations (none, each, all, two of each) × destination (none, US) | 100 | Shipping charged is identical in all 100. 56 payloads are byte-identical. 36 differ only in where an add-on's own shipping is shown (below). 8 differ only by two added metadata keys |
| Follow-on purchase shipping, every upsell and downsell × quantity 1 to 3 | 39 | identical |
| Public shipping quote, every offer × 4 destinations × with and without add-ons | 52 | identical apart from one added field, `quote_required: false` |
| Orders list, all 24 production orders | 24 | identical: status, eligibility, reasons, measurements asked for |

**Shipping rates are preserved.** $6.99 flat (tenant 586173f0) and $3.00 flat on each of three services
(tenant b8018310) come out of both versions for every case. A flat rate never counts units, never needs a
quote and never needs measurements.

**The physical products remain purchasable.** Correction to §9.17: of the 19 physical products, 14 are
measured and 5 are not (the earlier scan read the wrong field). All five unmeasured products are sold by an
offer (one main product, two add-ons, one upsell and downsell product, one in both modes) and every one of
them is inside the comparison above with an identical charge. The Stage 5 refusal of unmeasured products
applies only on carrier-rated and box-priced zones; production has none. It starts to matter the day one of
these tenants switches a zone to carrier rates or box prices, and the Shipping screen then warns first.

**What a buyer will see differently.**

- One Shipping line. Offer `offer_1Zcbhhgv6Ab` has one add-on with its own $3.00 shipping. Today Stripe
  shows "Shipping $6.99" and a separate "Postage $3.00" line; after the release it shows "Shipping $9.99".
  Two of that add-on: $6.99 + $6.00 becomes $12.99. The total is unchanged in every case. Subscriptions keep
  the separate line, renamed "Shipping".
- "Postage" reads "Shipping" or "Additional shipping" on pages, receipts and emails.
- No other production offer changes in any way at checkout.

**What a merchant will see differently.**

- Shipping screen: five-way method choice per zone, an external shipping fallback per zone, per-item
  preview, and warnings. With today's configurations it shows no warning and no missing fallback.
- Product editor: the Shipping Management choice (Junior Bay or external). Every existing product reads as
  Junior Bay-managed, which is what it is today.
- Orders: the label purchase is protected against a double purchase and requires rates first; two-part
  orders; the postcode acknowledgement; the failed-label message. No production order is affected: all 24
  read identically, and production has no shipment record.
- The Carrier column now names the carrier of a bought label (it was blank).

**Existing orders and shipments.** No order is rewritten. All 24 orders produce the same Orders row under
both versions (14 Ready to ship, 9 Needs info, 1 Not Shippable). There are no production shipment records,
so there is no historical shipment to be compatible with; one written without `covers` is read as covering
the whole order, as before.

**Old stored quotes.** Nine rows, all from before the pricing context existed. The fingerprint now carries
a version, so none can match: the quote endpoint does not find them and a buyer holding one is priced again
at checkout. They also expire on their own (half an hour, then the table's TTL).

**Published pages.** A published page freezes its script. The frozen scripts send the same parameters the
new server reads (`bumps`, `ship_to_country`, `shipping_quote`, `shipping_service`) and read fields the new
quote answer still carries, so every published page keeps working without being republished.

| Page | Mode | Sells | Republish |
|---|---|---|---|
| 6 live published pages | live | downloads, services, tips | not needed: nothing in them ships |
| `page_Eg2rPtBzmEh` (offer `offer_1Zcbhhgv6Ab`) | test | physical, with add-ons and follow-on offers | recommended: its add-on step still says "Postage" and "Order total before shipping & tax", while Stripe will show one Shipping line |
| `page_x5tFIbq3gct` (offer `offer_Vr0MQr1P5gB`) | test | physical | optional: no visible "postage"; gains only the hold-Buy guard, which a flat rate never triggers |
| Live page for `offer_aBMzdW076Ue` | live | physical | draft, not published; it picks up the new renderer when its merchant publishes |

No live published page sells a physical product today. Republishing uses `scripts/republish_bump_pages.py`
(inventory first, then `--apply`, then `--verify`); it re-puts the page document with a fresh `updated_at`
and changes nothing a merchant configured.

**Merchant configurations.** The release contains no migration and no script that writes. Shipping
configurations, products, offers and pages are read with defaults for the new optional fields. A field is
written only when its merchant saves that screen. Merchant b8018310's configuration is untouched.

**Free-shipping threshold and the quote cache (§9.15).** The merchandise total is not part of the quote
fingerprint, so a price edited inside a quote's half hour could keep a free-above threshold decision that is
no longer right. Only an offer's own shipping table has such a threshold. No production offer has its own
shipping rule (all 10 read `shipping: null`), and neither zone has a threshold. Not exposed.

**Subscriptions.** Unchanged: an address is collected and shipping is not charged on the subscription
itself. One production price is a subscription (`offer_aBMzdW076Ue`) and its payload is byte-identical.

**Not verified, stated as such.** A several-line renewal end to end; return labels (not protected); the
browser checks listed under Decisions, which are the author's.

### Deployment procedure (NOT AUTHORIZED; nothing below has been run)

1. Preconditions: this review approved; the author's browser checks done; the release candidate is the
   commit the full suite ran on.
2. Backend changeset, not executed: `DEPLOY_EXTRA_ARGS=--no-execute-changeset ./deploy/deploy.sh prod`.
   Expected content: Lambda code updates and one write-only DynamoDB policy on the notifications table. No
   new function, route, table or environment variable. Capacity is read from the changeset.
3. Audit the changeset together. Anything beyond step 2's list stops the release.
4. Execute the changeset (`aws cloudformation execute-change-set`).
5. Dashboard: `./deploy/deploy-dashboard.sh prod`, after the backend, so a new screen never calls an old API.
6. Pages: `python scripts/republish_bump_pages.py --env prod` (inventory), then `--apply` for the TEST-mode
   page above, then `--verify`.
7. Probes, described as what they are. Two Stripe Checkout Sessions are created in **Stripe TEST mode**
   through the public checkout route, one per tenant, on the two TEST-mode offers above. Each creates a
   session object and, when expired, an expiry event in that merchant's connected account's test-mode logs.
   The shipping options are read back ($6.99; $3.00 on three services) and the session is expired at once.
   No payment is made, no order, receipt or ledger entry is written, and no live-mode object is created.
   The live offers are covered by the offline comparison instead, because a live-mode session would be
   activity on a merchant's live account.
8. Read back: stack status, the dashboard build, and the Orders list for both tenants (unchanged rows).

### Rollback

Preferred: a forward correction. Every new field is optional and read with a default, so nothing written by
the new code is unreadable by the old.

If the backend has to go back: deploy `165dfa89` by the same audited-changeset path, then the dashboard
built from that commit (dashboard after backend again). Two things to know first:

- **Orders taken in between.** A session created by the new code that included an add-on with its own
  shipping carries that amount inside the shipping option and is marked `bump_postage_in_shipping`. The old
  fee check does not know the marker and would add the add-on's shipping a second time when it works out the
  expected fee, so such an order would be reported as a fee discrepancy. List those orders before rolling
  back; one production add-on can produce them.
- **Shipment records written in between.** The new code holds rates as a `draft` shipment and records which
  part a shipment `covers`. The old Orders screen would show a draft as the order's shipment. Check for
  draft rows before rolling back.

Pages republished under the new renderer keep working against the old backend (the fields they read are
absent, which they treat as "no quote required"), so a rollback does not need pages republished again.

## 10. Regression watch-list

| Brief item | Where the risk is | Guard |
|---|---|---|
| Existing physical products, digital products | Stage 0 replaces three predicates | existing suite unchanged; new equivalence tests |
| Flat, free, box, per-item, carrier shipping | the parcel filter and the combined charge | per-rule tests with and without external lines |
| Add-on shipping, quantities | per-add-on rule replaces per-offer | B1's quantity tests kept and extended |
| Subscriptions, first invoice and renewal | renewal snapshot only | no charge-path change in subscription mode |
| Platform fee, Stripe fee sweep, net payout | expected-fee double count (§6) | old- and new-session tests; dev payment check |
| Ledger, receipts | shipping must stay separate from merchandise | base and additional both recorded; receipt snapshot tests |
| Label purchases | server re-pack could differ from the client's parcel; stricter rate binding | compare on the dev orders that already have labels before enforcing |
| Post-purchase funnel | follow-on orders gain a snapshot and the fallback | B1's funnel payment test repeated in dev |
| Manual fulfilment | new guards on mark shipped | guards mirror the label endpoint's existing ones |
| Refunds, cancellations, payment confirmation | none changed | existing gate kept first in every path |
| Tenant and test/live isolation | no new keys or tables | isolation tests on the new reads |

### 9.19 Production changeset built for audit (2026-12-14) — NOT EXECUTED

The behaviour-change review (§9.18) was approved and a changeset authorized for audit only.

- **Release source:** `7d2519d2` (clean tree, equal to `origin/main`). Its `src/` is identical to `6121e9a0`, the
  commit the final regression ran on and DEV runs.
- **Production today:** `165dfa89`. Two deployed function packages were downloaded and are file-for-file identical
  to that commit's `src/`.
- **Changeset:** `arn:aws:cloudformation:us-west-2:150544707159:changeSet/samcli-deploy1797296684/64907ac6-07c4-461b-b954-acbc664e4246`
  on `jb-stripe-link-stack-prod`, `CREATE_COMPLETE` / `AVAILABLE`. The data stack had no changes.
- **Content:** 82 modifications, no additions, removals or replacements. 81 functions change `Code` only (one shared
  package, file-for-file identical to the release commit). `UpsellFunctionRole` gains one policy: PutItem,
  UpdateItem, BatchWriteItem on the Notifications table.
- **Unchanged:** all 41 parameters and their values (`PaymentMethodSettingsEnabled=false`), every function's
  environment variables, outputs, conditions, and every bucket, distribution, DNS record and queue.
- **Capacity:** 625,494 bytes, 321 resources, NORMAL; +624 bytes, +0 resources.

Execution waits for explicit authorization, which in turn waits for the signed-in DEV browser checks. A stack
update by anything else before then makes this changeset stale; build a new one rather than executing it.

### 9.20 Production release record (2026-12-15 UTC) — SHIPPED

Authorized by the author after the changeset audit (§9.19) and all six signed-in DEV browser checks.

- **Backend:** the audited changeset `…changeSet/samcli-deploy1797296684/64907ac6-07c4-461b-b954-acbc664e4246` was
  executed at 01:10 UTC; `UPDATE_COMPLETE`. Before execution it was still `AVAILABLE`, the stack untouched since
  12-10, and offers, products, shipping configurations and orders unchanged since the review. Afterwards the
  deployed template equals the audited one, two function packages equal the release commit `7d2519d2` file for
  file, and all 41 parameters are unchanged (`PaymentMethodSettingsEnabled=false`, platform and creator serving
  `true`). 81 functions and one role updated in place; the data stack was not touched.
- **Capacity:** 625,494 bytes, 321 resources, NORMAL.
- **Dashboard:** `app.juniorbay.com` serves `index-CZIPHTx7.js`, the bundle checked on DEV.
- **Pages:** only TEST `page_Eg2rPtBzmEh` republished (the inventory listed exactly that page). Artifacts dated
  01:13 UTC, all structural checks pass, no buyer-visible "postage". No other page was touched.
- **Probes (Stripe TEST mode, unpaid, expired at once):** 586173f0 "Shipping" $6.99; b8018310 Ground, 2-day and
  Overnight at $3.00 each. Both sessions re-read as `expired`, `unpaid`, no payment intent. Both expiry webhooks
  were received and routed.
- **Data:** offers, products, shipping configurations, orders, shipments, ledger, receipts, notifications and
  appointments are item-for-item identical before and after. The one difference is the republished page's
  `updated_at`.
- **Orders list:** the deployed function returns the 24 orders exactly as the review predicted (14 ready, 9 needs
  info, 1 not shippable).
- **Runtime, first 24 minutes:** 24 invocations across 10 functions, 0 errors, 0 throttles, no error or
  permission-denied log lines. Four order sweeps ran with nothing examined, corrected, failed or orphaned. Every
  15-minute schedule ran at least once on the new code.

Not exercised in production: a paid order, a label purchase, an external or two-part order, and the signed-in
dashboard screens. Rollback rules are §9.18's: forward fix preferred, assess new records first, author approval.

### 9.21 Post-deployment observation — DONE 2026-12-16 01:20 UTC, clean

The author accepted the deployment report and set a 24-hour observation period. At its end, one read-only
verification, reported with production functionality exercised by real activity kept apart from what was verified
only on DEV or by automated tests:

- CloudFormation stack status.
- Lambda errors, throttles and permission failures since 2026-12-15 01:10 UTC.
- Scheduled reconciliation (order sweep) results.
- The daily domain-health run.
- Any naturally occurring checkout or fulfilment activity.
- `PaymentMethodSettingsEnabled` still `false`.

No production transaction is to be manufactured and no label bought. The author inspects the signed-in production
dashboard separately.

**Result (read-only, window 2026-12-15 01:10 UTC → 2026-12-16 01:20 UTC). Nothing was written to production, no
session, transaction or label was created.**

| Check | Result |
|---|---|
| CloudFormation | `jb-stripe-link-stack-prod` is `UPDATE_COMPLETE`. Last update 01:10:01 UTC on 12-15; newest stack event is that deployment's own completion at 01:11:06. No pending change sets. All 81 functions were last modified at 01:10, the deployment minute |
| Lambda | 1,576 invocations across 14 of the 81 functions. **0 errors, 0 throttles** |
| Logs | The 14 active log groups scanned for `AccessDenied`, `Traceback`, `Task timed out`, `[ERROR]`, `ImportModuleError`: **no match** |
| Order sweep | Ran every 5 minutes (582 sweep log lines). Examined, corrected, failed, checked and orphans all sum to **0** |
| Domain health | The daily run executed once, at 23:10 UTC on 12-15, in 0.7 s, without error |
| Payment Method Settings | `PaymentMethodSettingsEnabled=false`. 41 parameters, and the stack has not been updated since the deployment, so none can have changed. Platform and creator serving `true` |
| Data | No order, shipment, ledger entry, receipt, notification, shipping configuration, product, offer, cart or lead was created or changed after 01:10 UTC. Orders still number 24, as recorded in §9.20 |

**Naturally occurring activity: none that touches shipping.** The only traffic besides the schedules was custom-domain
resolution (576), the AI job reaper (290), legal page reads (16), two app-config reads, one page view and the
domain-health run. The 2 checkout calls, 4 orders-list calls, 1 page render and 2 webhook events (`checkout.session
.expired`) in the window are the release's own probes at 01:15 UTC (§9.20), not buyers.

**What production has actually exercised, and what it has not:**

- **Exercised by real production execution:** the new code loading and running in all 14 invoked functions; every
  schedule (order sweep, cart recovery, reminders, review invites, event reminders, domain health); the orders list
  on the 24 existing orders and two unpaid test-mode checkout sessions, both from the release probes.
- **Not exercised in production by anyone:** a paid order, live-mode checkout, an external or two-part order, the
  external shipping fallback, per-item pricing, a label purchase or its duplicate protection, mark-shipped guards,
  the "Partially shipped" status, a post-purchase add-on's own shipping line, and a receipt or notification written
  by the new code. These are verified **only on DEV and by the automated suite** (§9.14–§9.18).

**Limits of this verification.** The item-for-item fingerprints taken at release (and the saved parameter list) were
in a session scratch folder that had been cleared, so the data check is by timestamp, not by hash: it finds anything
created or stamped after the deployment, and would miss an edit that changed an item without touching any timestamp.
The parameter check rests on the stack's unchanged update time rather than a value-by-value comparison. Only log
groups of functions that were invoked were scanned; the other 67 had no invocations and so nothing to scan.

Observation closed. No rollback consideration arises.

Backlog, documented and not authorized: return-label purchase protection (HIGH), rating against the actual
delivery address, the free-shipping threshold cache limitation, subscription shipping limitations. Part C apply,
Payment Method Settings Phases 4 and 5 and automatic fee refunds remain unauthorized.
