# Post-purchase payment paths: one funnel engine, two ways to pay

**Status:** APPROVED 2026-12-08 (design agreed with the user in conversation). Phase 1 in progress.

## 1. Why

A buyer who paid the checkout with Klarna (or Affirm, Afterpay/Clearpay, Zip, Cash App Pay) reaches a
post-purchase offer with **nothing saved to charge**. Checkout saves a method for one-click reuse only for card
and Link (`handlers/checkout.py`, `payment_method_options[card|link][setup_future_usage]`), because the
session-wide flag makes Stripe reject the whole session when BNPL is offered. So every one-click "Yes" fails
with `409 payment_method_unavailable`, and the page wrote the raw server text on the button: *"No saved
payment method is attached to this customer."* (found on dev, 2026-12-08). The same dead end hits a card
that Stripe will not charge without the buyer (`authentication_required`).

Receipts also never said **how** each payment was made. With mixed methods (Klarna at checkout, a card for
the additional purchase) the buyer needs to see both.

## 2. Decisions (locked with the user, 2026-12-08)

- **One funnel engine, two payment paths, for every post-purchase offer.** Not a Klarna special case. The
  merchant configures nothing differently; the buyer sees the same offer.
- **The path is decided per offer, on the server**, by the same resolver the charge uses: is there a
  reusable, authorized method on the buyer's Stripe customer? Yes → **one-click**. No → **checkout
  fallback**.
- **The merchant's button text is kept as-is on both paths.** Only the line beneath it changes:
  - one-click: *"Charged to Visa •••• 4242"* (the actual method; generic *"Charged to your original payment
    method"* only when the label is unknown);
  - checkout: *"You'll confirm payment on the next screen. Your original purchase is already confirmed."*
- **Carousel offers on the checkout path:** the items the buyer picked go into **one** checkout session.
- **Countdown:** if the buyer leaves for checkout and the timer runs out meanwhile, that session's price is
  honoured. Returning from a cancel shows the offer expired only if the time is genuinely up.
- **Receipts keep their current design.** Each payment row gains its **payment method** as the row title
  (*"Klarna"*, *"Visa •••• 4242"*, *"Apple Pay · Visa •••• 4242"*), with the date and the reference
  beneath, amount on the right. A receipt written before methods were recorded omits the line (never
  "Unknown").
- Customer-facing wording follows the buyer-language rule: no "upsell", "downsell", "order bump", "funnel".

## 3. Phase 1: payment method on receipts

1. `domain/payment_methods.py` (pure): `summarize(details) -> {type, brand, last4, wallet}` from a Stripe
   charge's `payment_method_details` **or** a PaymentMethod object (same shape for `card`); `label(summary)`
   → the customer-facing name. Card brands map to their names (Visa, Mastercard, American Express, Discover,
   …); wallets prefix (`Apple Pay · Visa •••• 4242`); BNPL and others by name (Klarna, Affirm,
   Afterpay, Clearpay, Zip, Cash App Pay, Link). Unknown types → `""` (omitted, not guessed).
2. **Checkout (webhook):** the PaymentIntent fetch that already trues up the Stripe fee
   (`fetch_actual_fees`, `expand[]=latest_charge.balance_transaction`) carries `latest_charge.
   payment_method_details`. Read the method from the same response: **no extra Stripe call**. Stored on the
   order as `payment_method` (the summary).
3. **One-click (upsell handler):** `resolve_customer_payment_method` already fetched the PaymentMethod
   object it charges; return it, summarize it, store it on the upsell order. **No extra call.**
4. **Receipt snapshot:** `checkout_payment` / `upsell_payment` copy `order["payment_method"]` into the
   payment as `method`. Renderer: the row title is `label(method)` when present, the date and
   `Reference: …` beneath (`rows_table` notes become a list). Text part likewise.
5. Snapshots are immutable: receipts already written keep their method-less rows.

## 4. Phase 2: the two payment paths

### 4a. Deciding the path

`GET /upsell/session` (already called by the page on load) returns
`payment_path: "one_click" | "checkout"` and `charge_label` ("Visa •••• 4242"), computed by the SAME
resolver `POST /upsell/charge` uses. The page can never offer one-click when the charge would find nothing.

### 4b. `POST /upsell/checkout` (new route, on the Upsell function)

Same validation as `/upsell/charge`: the price is re-derived server-side from the offer's post-purchase plan
(never trusted from the page), plus the sequence, the postage delta for the parcel already being shipped,
fees, billing/suspension/Sabbath gates. Then:

- begins the **payment attempt** (the receipts guard) with `kind: "checkout"`; its lease runs to the
  session's `expires_at` (now + 30 min, Stripe's minimum), not the 90 s one-click lease;
- creates a Stripe Checkout Session: `mode=payment`, the **same customer** (email prefilled), the offer's
  price(s) (carousel: every picked item, one session), postage as a fixed shipping option with **no address
  collection** (it ships with the original parcel, `shipping_address` copied from the original order),
  `payment_intent_data[application_fee_amount]` from the same fee context, metadata
  `{order_id, original_session_id, sequence, offer_id, post_purchase: "checkout", silo, mode}`, and
  `payment_method_options[card|link][setup_future_usage]=off_session` so a card paid here makes the NEXT
  offer one-click (Stripe shows its own consent text);
- `success_url` → `post-checkout/next` with `outcome=accept` and the step; `cancel_url` → back to the same
  offer page (where "No, thank you" still leads to the downsell);
- **idempotent per (order, sequence):** an open session for it is reused; a paid one refuses (`409
  already_purchased`); one-click and checkout cannot both charge the same sequence (the attempt guard).

### 4c. Recording it (webhook)

`checkout.session.completed` whose metadata says `post_purchase: "checkout"` is routed to
`record_upsell_payment` on the ORIGINAL order's receipt group, **never** to the checkout path (no receipt #1,
no new parent order, no second review invite). The order written is the same shape the one-click path
writes (`order_<session>_upsell_<n>`), with `payment_method` from the session's charge, then
`after_upsell_recorded` (ledger, customer history). Async methods: only `payment_status == "paid"` records.

### 4d. Receipts

Unchanged rules: at most two emails, no lost obligation, never two charges for one offer. A checkout
attempt blocks the update receipt while its session is open (`attempt_unresolved`); recovery retrieves the
session by id (strongly consistent): complete + paid → record; expired → attempt failed (nothing owed);
open → keep waiting until `expires_at`.

### 4e. The page

- The merchant's CTA text unchanged; the helper line per path (§2).
- Checkout path: click → `POST /upsell/checkout` → `window.location.assign(url)`.
- A server refusal is shown in plain words; never a raw system message.

## 5. Phase 3: hardening

- A one-click charge that fails because the buyer is needed (`authentication_required`, no usable method)
  answers `use_checkout`, and the page switches to the checkout path in place instead of erroring.
- Funnel stats record which path each additional purchase took (merchant-facing only).

## 6. Capacity

No new tables. Phase 2 adds one route (`POST /upsell/checkout`) on the existing Upsell function, and possibly
grants for the webhook to write upsell orders (it already holds Orders, Ledger, Customers, Receipts). Measure
`scripts/capacity_report.py --local` per phase and record it here.

## 7. Tests

- `payment_methods.summarize/label` for card, wallet card, Link, Klarna, Affirm, Afterpay, Cash App Pay,
  unknown, missing.
- Receipt #1 and the update show the method per payment; mixed Klarna + Visa; a legacy snapshot omits it.
- `/upsell/session` path: card saved → one_click + label; nothing saved → checkout.
- `/upsell/checkout`: price re-derived, idempotent reuse of an open session, refuses a paid sequence, attempt
  lease = expiry, metadata stamped, carousel = one session.
- Webhook: a fallback session records an additional purchase on the parent (one order, no receipt #1); a
  redelivery is a duplicate.
- Recovery: expired session → nothing owed; paid but webhook lost → recorded by the sweep.
- Customer-facing text contains none of the internal funnel words.
