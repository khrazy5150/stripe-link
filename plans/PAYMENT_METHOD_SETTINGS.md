# Payment Method Settings: Stripe's embedded component replaces the BNPL panel

**Status:** APPROVED FOR IMPLEMENTATION (revision 3 plus three implementation clarifications, 2026-12-08). Built phase
by phase; each phase's results are reported before the next starts. It supersedes the
toggle half of `plans/BNPL_PAYMENT_METHODS.md`. The sales-tax half of that screen stays as it is.

**The objective is less to maintain, not a bigger payment system.** Every item here either removes local payment
state or protects a guarantee we already make: a buyer is told they paid, and a tenant ships, only when the money
is confirmed.

**Production prerequisites. All must hold before the coordinated cutover (§13b) that exposes the component:**

1. Stripe confirms in writing that the Payment Method Settings component is supported in production for Standard
   accounts connected by OAuth (§12 Q1).
2. Stripe confirms in writing that pinning it to the platform-linked child configuration is a supported use
   (§12 Q2a). Q2c, whether the session *enforces* the selection, is asked but not a prerequisite: §10 explains why
   checkout safety does not rest on it.
3. Phase 0's blocked-method verification has passed in live mode (§8b). **Met 2026-12-08**, with the gaps listed there.
4. Phase 1's payment-confirmation gate is deployed to production (§8a).

---

## 1. Goal

Stripe becomes the only place a tenant's payment-method preferences live. Junior Bay keeps no switches, flags,
eligibility tables or explicit method lists, and synchronises nothing. A tenant who wants to change their methods
uses Stripe's own component, embedded in our dashboard and pinned to the configuration our checkouts use. Every
checkout path sends no method list and lets that configuration decide.

```
Junior Bay platform administrator ── platform defaults and Blocked methods (Stripe Dashboard, Connect settings)
            │
            ▼
Junior Bay's platform configuration (parent, Stripe-held)
            │
            ▼
Tenant's child configuration on their account   ◄── single source of truth
       │                                   │
       ▼                                   ▼
Embedded settings (reads and writes)   Dynamic checkout (uses it)

The tenant's own independent configuration (used by charges THEY create) stays separate and untouched.
```

## 2. Evidence (live, 2026-12-08, the author's own connected account, no payments)

| Finding | How it was shown |
|---|---|
| Account Sessions work at our pinned API version `2024-06-20` on a Standard OAuth account | live session created with `components[payment_method_settings][enabled]=true` |
| A Stripe sign-in is mandatory for tenants | `disable_stripe_user_authentication=true` refused: allowed only where the platform owns requirements collection |
| Test mode is impossible for live-created accounts | test-mode Account Session refused for "an account that was created in live mode" |
| Junior Bay's dynamic checkout uses the account's platform-child configuration | unpaid live sessions report `payment_method_configuration_details.id = pmc_1Ufrnx…`, parent `pmc_1SeCME…` |
| `setPaymentMethodConfiguration(id)` is honoured | the component GETs `/v1/payment_method_configurations/{id}`; pinned to ours vs the account's own showed different states (Amazon Pay, MB WAY, Pix, Satispay) |
| Unpinned, the component names no configuration | no `pmc_` in any request or response; display matched ours, but unproven |
| **An edit in the pinned component writes that configuration, and checkout follows it** | Bancontact off in the component: only the child configuration changed, an unpaid EUR session dropped Bancontact; restored: both configurations identical to the snapshot, Bancontact offered again |
| The badge reflects availability more than the switch | iDEAL and the Korean wallets: switched on, unavailable, shown **Disabled**; PromptPay the exception (on, unavailable, shown **Enabled**) |

How the platform-child configuration is recognised (read-only `GET /v1/payment_method_configurations` on the
connected account, both modes):

| Configuration | `parent` | `application` | `is_default` |
|---|---|---|---|
| Junior Bay's child (live) | `pmc_1SeCME…` | `ca_TbP9vs…` (our live Connect client ID) | true |
| Junior Bay's child (test) | `pmc_1SeCMF…` | `ca_TbP9X8…` (our test Connect client ID) | true |
| The account's own | null | null | true |

`is_default` is true on both, so it cannot discriminate. **`application` is the identity.** The platform's own
`GET` list does not contain the parent (`pmc_1SeCME…` is not listed among the platform's configurations), so the
parent cannot be discovered from our side and must not be hardcoded either.

## 3. Current state (measured 2026-12-08)

- **No tenant uses the switches.** `jb-stripe-keys-v2-dev`: 4 docs, 3 carry a `payment_methods.bnpl` map, 0 with
  any method enabled. `-prod`: 5 docs, 3 maps, 0 enabled. So every checkout today is already dynamic, and
  removing the switches changes no live behaviour.
- **No published page shows installment messaging.** All 33 dev and 22 prod published HTML objects were scanned.
  None contains the messaging `<div id="sl-bnpl-message">` or the Stripe.js init. The class name appears only in
  the shared CSS block, which is inert. **No republish is needed for behaviour.**
- **The `bnpl` entitlement** is granted by one plan in each environment (`plan_key=premium`, label "Basic",
  $19), and is checked only on `PUT /payment-methods {method}`.
- **An unconfirmed checkout still triggers paid-only effects** (§8a). Receipts and downloads are correctly
  withheld today, but the sale ledger entry, the review invite, the "New sale" notification, service booking,
  appointment payment and label purchase are not.
  - This exists today: no delayed method is on now, but any `payment_status=unpaid` completion would hit it.
  - The component would make it reachable, so it is fixed first, in Phase 1.

## 4. Configuration discovery (server-side, fails closed)

`resolve_platform_configuration(account_id, mode, *, gateway=None)` in a new
`stripe_link/domain/payment_method_settings.py`. It reaches Stripe only through the injected gateway (the
established `*, gateway=None` pattern) and does not import an SDK.

1. Call `GET /v1/payment_method_configurations?application=<our Connect client ID for mode>` with the platform key
   and `Stripe-Account: <account_id from the tenant's stripe_keys doc>`.
   - If the `application` filter turns out not to be honoured at `2024-06-20`, list (`limit=100`, every page) and
     filter client-side. Phase 0 settled it: the filter **is** honoured (§8b results).
2. **Candidates** are entries with:
   - `application == client_id` (exact string match);
   - `active == true`;
   - `livemode == (mode == "live")`;
   - a non-null `parent`.
3. **Exactly one candidate** → its ID.
4. **Zero or more than one → `None`.** The same applies to any Stripe error, a missing client ID, or a page that
   could not be read completely.

**Never a fallback, enforced in code and in tests:**
- The tenant's independent configuration (`application: null`) is **never** a candidate, even when it is the
  only configuration on the account.
- `None` is **never** replaced by the unpinned component, by the first or default entry, or by a remembered ID.
- When discovery returns `None`, the screen shows the automatic card with no Advanced section and a neutral
  "Customization isn't available for this account right now."

The browser never supplies a configuration ID or an account ID. Both are derived from the authenticated tenant.
Nothing is cached: discovery runs only when a tenant opens Advanced settings, which costs one Stripe read, and
storing the ID would be exactly the local state this plan removes.

The Connect client ID is already a stack parameter (`STRIPE_CLIENT_ID_LIVE` / `_TEST` in `template-env.yaml`).
It is scoped onto `PaymentMethodsFunction` by `scripts/scope_env_vars.py`.

## 5. Backend: reuse `PaymentMethodsFunction` and `/payment-methods`

No new function and no new route path. The handler shrinks to two concerns: sales tax and payment-method
settings.

| Request | Today | After |
|---|---|---|
| `GET /payment-methods?mode=` | BNPL toggles, capability poll, country cache, tax | `{mode, connected, tax, settings: {available, reason}}`. `available` is true only in live mode with a connected account. **It never creates a session and never runs discovery.** The only Stripe call is the existing tax read. |
| `PUT /payment-methods {tax_enabled}` | sales tax | unchanged |
| `PUT /payment-methods {method, enabled}` | BNPL toggle, capability request | **410** (D3): code `payment_method_toggles_removed`, message "Payment methods are now managed on the updated Payments screen. Refresh the dashboard to continue." No Stripe call, no write. Deleted one release later. |
| `POST /payment-methods {action: "settings_session", mode}` | (none) | new; see below |

`POST` already reaches this function: the handler accepts `{"PUT", "POST"}`. The route needs `POST
/payment-methods` added to the function's `Metadata: Routes` list (one entry, through `scripts/render_routes.py`).

**`settings_session`**, in order:

1. Tenant from the Cognito token (`tenant_id_from_event`). Never from the body.
2. `mode` must be `live`. Otherwise 409 `test_mode_unavailable`, without calling Stripe.
3. Load that tenant's `stripe_keys` for **that mode**. A missing `connect_account_id` gives 409
   `stripe_not_connected`.
4. Run `resolve_platform_configuration`. `None` gives 409 `configuration_unavailable`, and **no Account Session
   is created**.
5. `POST /v1/account_sessions` with `account=<acct>` and **only**
   `components[payment_method_settings][enabled]=true`. No other component, no `features`, and no
   `disable_stripe_user_authentication` (refused anyway).
6. Respond `{client_secret, expires_at, configuration_id, publishable_key}` with `Cache-Control: no-store`.

**Platform publishable key.** Connect.js needs the platform's publishable key. The tenant's stored
`publishable_key` belongs to their own account and is the wrong key. The platform key is added to the existing
platform secret (`jb/platform-stripe/<env>`, fields `publishable_key_live` / `publishable_key_test`) by
`deploy/platform-stripe-secret.sh`. It costs no CloudFormation bytes, and the function can already read that
parameter.

**Stripe errors** are mapped to named codes and logged as `code + Stripe request ID` only. The client secret
never appears in a log line, an exception message, a notice or DynamoDB.

The capability is no longer plan-gated (D1). `require_capability(event, "bnpl", …)` and the `bnpl` entry in
`domain/entitlements.py` are removed. The screen is available on every plan, like sales tax.

### 5a. Kill switch: `PAYMENT_METHOD_SETTINGS_ENABLED` (added 2026-12-08, kept permanently)

An operational switch on Account Session creation, and nothing else.
- **Where.** Stack parameter `PaymentMethodSettingsEnabled`, rendered only onto `PaymentMethodsFunction` as
  `PAYMENT_METHOD_SETTINGS_ENABLED` (`template-env.yaml`, `scripts/scope_env_vars.py`). No new resource and no
  feature-flag service.
- **Fails closed.** Only `true` (case and surrounding space ignored) enables. Missing, empty, `false`, `1`, `yes`,
  or anything else disables.
- **When disabled:**
  - `settings_session` answers 503 `settings_disabled` before the mode check, the stripe_keys read, discovery
    or any Stripe call;
  - the GET reports `settings: {available: false, reason: "settings_disabled"}` in both modes;
  - sales tax, the BNPL toggles and checkout are unaffected; checkout never reads the switch (a test pins
    `domain/payment_method_settings.py` as its only reader).
- **Initial values.** `deploy/deploy.sh` preserves the value already on the stack when
  `PAYMENT_METHOD_SETTINGS_ENABLED` is not exported. A stack without one starts `true` in dev and `false`
  everywhere else.
- **Turning it on in prod** needs, at least, Stripe's written answers to §12 Q1 and Q2a, the coordinated
  cutover (§13b), and the remaining production prerequisites. Command, once approved:
  `PAYMENT_METHOD_SETTINGS_ENABLED=true DEPLOY_EXTRA_ARGS=--no-execute-changeset ./deploy/deploy.sh prod`.
- **Turning it off (incident):** `PAYMENT_METHOD_SETTINGS_ENABLED=false ./deploy/deploy.sh <env>`.
- **What disabling does NOT do.** It prevents **new** Account Sessions only. A session already issued is not
  revoked. Stripe has no revoke call, so a browser holding a client secret can keep using the component until
  that session expires (observed on dev, 2026-12-09: `expires_at` 124 seconds after creation). It cannot be renewed: Connect.js's refresh calls this endpoint, which now refuses.
  Changes the tenant already made in Stripe stay made; to undo them, use the tenant's Stripe Dashboard or
  the platform's Blocked settings (§8b), which this switch does not touch.

**Kill switch verified on dev (2026-12-09, commit `9022a208`):** `true` → 200 with the pinned live child, GET
`available: true`. Redeployed with `false` → `settings_session` 503 `settings_disabled` (log shows the refusal and
no Stripe call), GET `available: false, reason: settings_disabled`, tax PUT 200 and tax and BNPL fields unchanged.
Then restored to `true`. Measured on the dev changeset: +459 bytes, +0 resources.

#### Phase 2 results (dev, 2026-12-08, commit `ef6ed8c6`, no payments)

**As built.** `domain/payment_method_settings.py` (discovery, `open_settings_session`, availability; the
`PaymentMethodSettingsGateway` Protocol), `repositories/payment_method_settings.py` (Stripe gateway), and the
`settings_session` branch in `handlers/payment_methods.py`. Deviations from the text above, all additive:
- **The GET keeps the BNPL fields** (`methods`, `account_country`) beside the new `settings` block. The prod
  dashboard still reads them, and they are removed with the cutover (13b), not in an independent phase.
- **Two refusals the plan did not name:** 503 `settings_not_configured` (the platform publishable key is missing;
  checked before discovery, so nothing is created) and 502 `session_unavailable` (Stripe refused the Account
  Session; logged as code + `request_id`).
- **`StripeApiError.request_id`** now carries Stripe's `Request-Id` header, the only Stripe identifier logged.
- **The client ID is mode-specific only:** the legacy `STRIPE_CLIENT_ID` is never consulted, so a live discovery
  cannot run against the test client ID.

**Measured.** +417 bytes and +0 resources on the real dev changeset (619,733 bytes, 321 resources, NORMAL). The plan
estimated about +190: the route and env entries landed, but the function-description trim and policy rewording
belong to the cutover.

**Verified on dev** (dev Lambda invoked with authorizer claims; client secrets redacted before printing):

| Check | Result |
|---|---|
| Author's account, live | 200, `no-store`, `configuration_id` `pmc_1UfrnxIExt4nzuRIsO7X6F41` (the Phase 0 live child), `pk_live_` platform key |
| Second connected account (`acct_1TA08M…`), live | 200, its own child `pmc_1ThISx21lLbLd4Y5Vivc0Smy` |
| Test mode | 409 `test_mode_unavailable`, no Stripe call |
| Body names another tenant and account | ignored; the caller's own account and configuration |
| Unknown tenant | 409 `stripe_not_connected` |
| GET live / test | `settings` `{available: true}` / `{available: false, reason: test_mode_unavailable}`; tax and BNPL fields unchanged |
| Log lines | `settings_session opened tenant=… configuration=…` or `refused … code=…`; no secret text |
| API Gateway | `POST /payment-methods` 401 without a token (as GET and PUT); an unrouted verb 403 |

**Tests.** `tests/test_payment_method_settings.py` (36): every discovery fail-closed case in §11, the exact
session body, test-mode, not-connected, configuration-unavailable creating no session, cross-tenant refusal,
secret absent from logs and `repr`, the GET shape. Full suite: 10,214 passed, 3 skipped, 1 deselected (the known
video-gallery test).

#### Phase 2 production record (2026-12-09, changeset from `2ba14e31`, switch OFF)

Executed the audited changeset (`samcli-deploy1796800612`): `UPDATE_COMPLETE`, +876 bytes, +0 resources (620,192
bytes, 321 resources, NORMAL). No dashboard deploy (nothing in it depends on this release).

| Check | Result |
|---|---|
| Switch | stack parameter `false`; `PAYMENT_METHOD_SETTINGS_ENABLED=false` on `jb-payment-methods-api-prod` |
| `settings_session`, author's tenant (live and test) | 503 `settings_disabled`, `no-store`; refused before any Stripe call |
| GET | `settings: {available: false, reason: settings_disabled}` in both modes; tax and BNPL blocks intact |
| Merchant preferences | author's BNPL and tax flags byte-identical before and after; the other live merchant untouched |
| Unauthenticated | 401 for GET/PUT/POST without a token, with a forged token, and through `prod.juniorbay.com` |
| Infrastructure | 7 rules ENABLED, each target permitted; public API 400 on an empty body; unsigned `/webhook/stripe-preview` 400 `invalid_signature`; webhook endpoint audit clean for prod |
| Platform block | 4 child configurations (`acct_1UfTxh…`, `acct_1TA08M…`, live and test): the 8 present blocked methods all `overridable: false`, none on |
| TEST checkout (author paid) | `order_cs_test_a0eA8itG…` paid $23.81 plus a one-click additional purchase $37.25, both `paid`; "New sale" notification; both receipts submitted to SES |
| Logs since the purchase | no errors in checkout, upsell, payment-methods; webhook only the pre-existing fee-reconciliation alert below |

**Pre-existing, not caused by this release:** the fee-reconciliation sweep has reported, every 5 minutes since
before the release, "LEDGER DISAGREES WITH STRIPE … 4 of 10 charges disagree; worst `py_3Uke6L…`: the ledger is
ahead of Stripe on platform_fee by 159 cents", for the author's earlier TEST order `order_cs_test_a02KFP…`.

## 6. Dashboard

The two cards follow the author's mockups (2026-12-08). Copy is final unless the review changes it.

**LIVE card**
- Header "Payment methods" with a `LIVE` chip. Below it: ✓ **Automatically managed**, *Recommended for most
  businesses.*
- Body: "Stripe automatically presents eligible payment methods based on your customers' location, currency and
  purchase details."
- A collapsed **Advanced settings** disclosure. Subtitle: "Optional customization. Requires Stripe sign-in."
- Opened, the disclosure explains before it loads anything:
  - "You'll sign in to Stripe to change these settings. Your changes apply to checkouts on your Junior Bay
    pages."
  - "Enabling a payment method does not guarantee its availability. Stripe determines eligibility based on your
    account, the customer's location, currency and purchase details. Some methods may require additional
    approval."

**TEST card**
- Header "Payment methods" with a `TEST` chip. Below it: ⚗ **Automatically managed**, *Test payment
  configuration.*
- Body: "Test checkouts use Junior Bay's test payment settings."
- Footnote: "Live payment preferences are not reflected in test mode. Customization is available in Live mode."
- No disclosure, no Connect.js and no request to `settings_session`.

**Loading only on demand (safeguard 4)**
- Nothing related to the component happens until the tenant **opens** Advanced settings. That includes the
  Connect.js import, the `settings_session` request and the discovery read.
- Connect.js is loaded by a dynamic `import('@stripe/connect-js')`, so it is a separate chunk and the main
  dashboard bundle doesn't change. Closing and reopening the disclosure reuses the mounted component. Navigating
  away unmounts it.
- `fetchClientSecret` calls `settings_session` each time Connect.js asks, including on expiry. Nothing is stored
  in Pinia, `localStorage` or the URL.
- `setPaymentMethodConfiguration(configuration_id)` is called before mount. If that method is missing from the
  loaded Connect.js, **the component is not mounted** (it fails closed).

**Isolation of failure (safeguard 4)**
- **Separate store and component.** The settings component has its own store (`paymentMethodSettings.js`) and
  its own child component (`PaymentMethodSettings.vue`). Its state can't block or blank the tax card, the Stripe
  connection card, or any other part of the Payments screen.
- **What a failure looks like.** A failed chunk import, a refused session, `configuration_unavailable`,
  `setOnLoadError`, or a load that times out after 20s all have the same result:
  - the disclosure shows "Stripe settings couldn't load. Your checkout is unaffected. Try again later." with a
    Retry button;
  - a **sanitised** diagnostic goes to the console (see below), never the raw error or response.
- **Sanitised frontend diagnostics.**
  - One function, `describeSettingsError(err)`, builds every console line and every message shown on screen.
  - It keeps an allowlist only: our error `code`, Stripe's error `type`, the HTTP status, and a Stripe request ID
    (`req_…`).
  - It never logs:
    - the response body;
    - the `client_secret` (or anything matching `_secret_`);
    - the publishable key;
    - the configuration or account IDs;
    - Connect.js error objects as they arrive.
  - `fetchClientSecret` hands the secret straight to Connect.js. It is never assigned to reactive state, a
    variable that outlives the call, or an error message.
  - Tests:
    - feed the sanitiser an error that embeds a fake `…_secret_…` string, a response body and an account ID,
      and assert none of them appears in its output;
    - a static check asserts the settings component calls `console.*` only through `describeSettingsError`.
- **Checkout can't depend on it.** No checkout path reads anything the dashboard or this endpoint writes; it
  writes nothing at all. A test pins that.

**Removed from `StripeKeys.vue` and `stores/paymentMethods.js`:** the BNPL card, its status labels, the country
info popover, the toggle action, `accountCountry`, and the `.bnpl-*` styles. One exception: `.bnpl-switch` is
reused by the tax switch, so it is renamed to a neutral class.

**CSP.** The dashboard distribution's response-headers policy (`DashboardNoIndexHeadersPolicy`) sets only
`X-Robots-Tag`, and `dashboard/index.html` has no CSP meta tag. Nothing blocks Connect.js today, so **no CSP
change is required**. The plan records the allowances a future CSP must carry:
- `script-src https://connect-js.stripe.com https://js.stripe.com`
- `frame-src https://connect-js.stripe.com https://js.stripe.com`
- `connect-src https://api.stripe.com`
- `img-src https://*.stripe.com`

It also adds a test asserting there is still no CSP, so introducing one fails loudly until those allowances are
added. The blocked IBM Plex font requests seen in testing came from inside Stripe's own frames under Stripe's
policy. They are cosmetic and outside our control.

## 7. Checkout: every path dynamic

| Path | Change |
|---|---|
| `checkout.py` (one-step) | Drop `checkout_payment_method_types`, `bnpl_payment_method_types`, `LINK_CURRENCIES`, the explicit-list block and its comment |
| `cart_checkout.py` | Drop the same import and argument |
| `create_checkout_session_with_fallback` | Drop the "without link" and "without list" rungs and `_payload_without_payment_method_type`. **Keep both tax rungs.** `had_bnpl` goes. |
| upsell checkout fallback | already dynamic (5b3896e2); unchanged |
| `booking.py` | already list-free; unchanged (it calls the ladder for tax only) |

**Kept on purpose:**
- `payment_method_options[card|link][setup_future_usage]=off_session`. A top-level flag 400s a BNPL session, and
  per-method scoping is what lets one-click upsells coexist with dynamic methods.
- `automatic_tax`, `application_fee_amount` / `application_fee_percent`, metadata and receipts.

**A comment to rewrite, not delete:** the Link note (now in the payload builder) moves beside the per-method
options. It records why a standalone `link` method hides the card (receipt "Stripe Link") and that
dynamic-plus-Link was chosen deliberately.

**Recurring checkouts:** Stripe filters methods that can't do subscriptions out of a `mode=subscription`
session, so dynamic methods need no guard. This replaces the deleted `has_recurring` check, and a regression test
pins that a subscription payload carries no method list.

## 8. Payment lifecycle protections

### 8a. The payment-confirmation gate (Phase 1; safeguard 2)

Every effect that means "this was paid" happens only when the payment is confirmed. A dashboard notice alone is
not enough; the gate sits in the application code that performs each effect.

```
checkout.session.completed
        │
        ▼
verify actual payment status — is_confirmed_checkout(session.payment_status)
        │                                                │
   confirmed ("paid", "no_payment_required")       unconfirmed (anything else)
        │                                                │
        ▼                                                ▼
normal order processing                          preserve the order record (status = Stripe's payment_status)
paid receipt                                     no paid receipt
fulfilment permitted                             fulfilment blocked
                                                 operational alert raised
```

**One predicate, reused.** The predicate is `is_confirmed_checkout` (`domain/receipting/model.py`), which
already decides receipts. No second definition is added. Order-time effects check it on the session; later
actions (label purchase) check the stored order's status against the same confirmed set.

*As built:* a stored order is read with `is_confirmed_order`, beside it in the same module. It is the checkout's
confirmed set plus the statuses only a confirmed payment can later move to (`completed`, `partially_refunded`,
`refunded`, `disputed`, `cancelled`), as an **allowlist**: an absent or unknown status is refused. The fulfilment
row (`order_gate`) and `buy_label` both use it, so the Label button and the endpoint cannot disagree.

*Correction found while building:* the table below said downloads were already refused. They were not. Every
checkout order was stamped `payment_status: "paid"` with `amount_paid` and `refundable_amount` at the full amount,
**before** checking the session, so an unpaid order read as paid by every reader that checks `payment_status`
first (downloads, post-purchase download links, fulfilment). Fixed at the source. Dev and prod held no unpaid
orders when it was fixed (every stored status was `paid` or `completed`), so no data needed correcting.

| Effect on `checkout.session.completed` | Today, when unconfirmed | After |
|---|---|---|
| Order record | stored, `status = payment_status` | **unchanged** (preserved) |
| Paid receipt and first delivery | withheld (`payment_not_confirmed`) | unchanged; covered by test |
| Paid aggregates on the order (`payment_status`, `amount_paid`, `refundable_amount`) | **stamped `paid` / full amount** (found building Phase 1) | Stripe's status, 0 paid, 0 refundable (`unconfirmed_payment_aggregates`) |
| Digital download | **allowed**: the endpoint and the post-purchase links read `payment_status` first, which said `paid` | refused, because the aggregates no longer lie; covered by test |
| Sale ledger entry (`record_sale_ledger_entry`) | **written** | withheld (the books don't count money that hasn't arrived) |
| Review invite (`plan_order_review_invite`) | **planned** | withheld |
| "New sale" notification | **written** | replaced by the operational alert below |
| Pay-then-book service purchase (`persist_service_purchase`, booking credits) | **created** | withheld |
| Appointment checkout (`persist_appointment_paid`) | **marks the appointment paid** | withheld; the appointment keeps its current status |
| Shipping label purchase (`buy_label`) | **allowed** | refused, 409 `payment_not_confirmed`: "This order's payment hasn't been confirmed. Don't ship it yet." |
| Customer totals (`total_orders`, `lifetime_value`, history, products bought) | **counted** | contact kept, no spending added (`customers.without_spending`); refunds still don't reduce these, as before |
| Orders screen "Paid" column | **showed the unpaid total** | the list carries `payment_confirmed` (same predicate); an unconfirmed order shows $0 paid and "Payment not confirmed ($X due)", and group sums skip it |
| The rest of the fulfilment gate at the label endpoint | **not enforced** (the endpoint trusted the screen) | `buy_label` refuses with 409 `order_not_eligible` whatever the Orders row refuses: refunded, cancelled, no address, unlabelable country, undeliverable. Confirmed payment is necessary, never sufficient. |
| Overdue-fulfilment alerts | only for `paid` orders | unchanged |
| Coupon redemption record | recorded | unchanged (it records that a code was used, not that money arrived) |
| Post-purchase checkout settlement | already `awaiting_payment` | unchanged |

**The operational alert:**
- **Tenant side:** a notification of type `payment_unconfirmed`, titled "Payment not confirmed". The body reads:
  "{customer} completed checkout for {amount}, but the payment hasn't been confirmed. Don't ship or deliver
  until it is."
  - This is actionable, so it meets the notices-only-when-actionable rule.
  - It is written once per session, with the same idempotency as the order.
- **Platform side:** one structured log line, `[webhook] payment_unconfirmed tenant=… session=… status=…`, with
  no buyer PII. It gives operators a single searchable token. No new infrastructure is added; a CloudWatch
  metric filter on that token is a later, separate decision.

With delayed methods blocked (8b), this path should be unreachable. It exists so that if it is ever reached,
whether through a Stripe change, an unblocked method or a misconfiguration, nothing is shipped, booked or booked
as revenue for money that may never arrive. Handling `checkout.session.async_payment_succeeded` / `_failed` (and
so turning these orders paid later) is the separate delayed-payment project (D2).

**Production (2026-12-09).** Phase 1 shipped to prod in one combined release with post-purchase payment paths
Phases 1–2 (changeset built from `4f208604`, every built source file byte-identical to it; +0 bytes, +0 resources;
321 resources, 619,316 bytes). The deployed webhook, shipping and orders code was read back from Lambda and matches
that commit. Test-mode smoke tests through the prod app passed: card with order bumps and two one-click offers;
Link; Klarna with the checkout fallback for both offers (after republishing the Dec 6 test page, whose old script
predated the fallback). Receipts and updated receipts submitted for every order; no webhook errors; no live-mode
order touched. The synthetic unpaid-event test was NOT run in prod; the gate's proof is the dev rehearsal plus the
deployed-code match.

### 8b. Blocking delayed-notification methods (Phase 0; safeguard 3)

**Which methods.** Phase 0 takes the list from Stripe's per-method documentation: every method whose Checkout
completion can be `unpaid`. It is expected to include:
- bank debits (`us_bank_account`, `sepa_debit`, `bacs_debit`, `au_becs_debit`, `acss_debit`);
- bank transfers (`customer_balance`);
- vouchers (`oxxo`, `boleto`, `multibanco`, `konbini`);
- possibly `pix` and `promptpay`.

The confirmed list is in the Phase 0 results below.

**Who blocks them.** The author sets each to **Blocked** for connected accounts in the Stripe Dashboard
(Connect → payment method settings), in live and in test.

**Positive baseline first, wherever feasible.** A method's absence after blocking proves the block only if the
method was demonstrably *eligible* before it. So for each delayed method the account can accept:

1. The author switches the method **on** in the pinned component.
2. An unpaid live session is created in a matching currency (for example USD for `us_bank_account`, EUR for
   `sepa_debit`). The method must be **present** in the returned `payment_method_types`. Expire the session.
3. The author sets the method to **Blocked** at platform level, and leaves the tenant switch **on**.
4. Run the three checks below. Absence now proves the platform block overrides the tenant's own choice.
5. The author switches the tenant setting back off. The configuration must match its pre-test snapshot, except
   for the lock the block adds.

**What isn't feasible to baseline:** a method the account can't accept (no capability, wrong country). It can
show no positive baseline, so its absence proves nothing at checkout. For those, checks 1 and 2 below are
recorded, and the plan states the gap per method instead of claiming it is covered.

**The three checks, each recorded with IDs and timestamps:**
1. **The configuration.** A read-only `GET` of the tenant's child configuration shows each blocked method as
   `display_preference.value = off`, or as unavailable, and the platform lock is visible where Stripe exposes it.
2. **The component.** The pinned component no longer lists the method, or lists it as not changeable.
3. **Actual checkout.** An unpaid live session in the same currency as the baseline. The method must be
   **absent** from `payment_method_types`, and the session is expired unpaid.

**If any check fails, the rollout stops.** That includes a blocked method still offered at checkout, or Stripe
saying blocking doesn't apply to Standard accounts. It stays stopped until Stripe confirms another control or the
delayed-payment project ships. The Phase 1 gate keeps orders safe in the meantime, but it isn't a substitute for
the block.

#### Phase 0 results (2026-12-08, live and test, account `acct_1UfTxh…`)

**Classification.** Taken from the "Confirmation" line in each method's detail panel in the pinned component.
That line is Stripe's own statement of when the payment is confirmed, so it is authoritative for this purpose.

| Method | Confirmation | Decision |
|---|---|---|
| ACH Direct Debit (`us_bank_account`) | 4–5 days | Blocked |
| Canadian pre-authorized debit (`acss_debit`) | 4–5 days | Blocked |
| SEPA Direct Debit (`sepa_debit`) | 7 business days | Blocked |
| Bacs Direct Debit (`bacs_debit`) | 3 business days | Blocked |
| Bank transfers (`customer_balance`) | 0–3 business days | Blocked |
| Multibanco | 1 business day | Blocked |
| OXXO, Boleto, Konbini (vouchers) | not viewed / not on this account | Blocked |
| AU/NZ BECS Direct Debit | not on this account | Blocked |
| Pay by Bank | not shown in the component | Blocked |
| Pix | Immediate | Allowed |
| PromptPay | Immediate | Allowed |

**Blocked at platform level:** the 12 methods above, in **live and test** (the author set them in Stripe Dashboard
→ Connect → Payment methods).

**Check 1, the configuration: passed.** Snapshots of all four configurations before and after the block:
- Junior Bay's child configuration (live `pmc_1UfrnxIExt4nzuRI…`, test `pmc_1UfrnyIExt4nzuRI…`): exactly 8 methods
  changed, and the only change is `display_preference.overridable` going `true → false`. They are `us_bank_account`,
  `acss_debit`, `sepa_debit`, `bacs_debit`, `customer_balance`, `multibanco`, `oxxo`, `pay_by_bank`. The other 4
  blocked methods aren't in this US account's configuration at all.
- The tenant's own independent configuration (`application` null): **unchanged**, live and test.

**Check 2, the component: passed.** The author confirmed every blocked method's section is gone from the pinned
component. Pix and PromptPay remain, as intended.

**Check 3, actual checkout: passed.** Unpaid live sessions after the block, each using the child configuration
`pmc_1Ufrnx…`, each expired unpaid:

| Currency | `payment_method_types` returned |
|---|---|
| USD | card, klarna, link, affirm, cashapp |
| EUR | card, bancontact, eps, link |
| CAD | card, link |
| GBP | card, link |
| MXN | card, link |

No blocked method appears in any of them.

**Gaps, stated per method instead of claimed as covered:**
- **No positive checkout baseline.** The plan asked for one wherever feasible. It wasn't feasible here: switching any
  delayed method on in the component asks for per-method extra verification ("You need to finish onboarding to Junior
  Bay Corporation": proof of liveness, a business support email). Account `requirements` are all empty, so this is
  per-method KYC, not an account problem. Checkout absence is therefore consistent with the block but doesn't prove
  it on its own. The configuration lock (check 1) is the direct evidence.
- **Boleto, Konbini, AU/NZ BECS** aren't in this US account's configuration, so none of the three checks can see them.
  They're blocked at platform level for accounts in countries that do offer them.
- **OXXO**'s Confirmation line wasn't viewed. It is blocked as a voucher.
- **Pay by Bank** isn't shown in the component, but its lock is visible in check 1.
- **Test mode** got check 1 only, because the component refuses test mode for live-created accounts.

**Also settled in Phase 0:**
- **Discovery (Q3 in part).** `GET /v1/payment_method_configurations?application=<ca_…>` works at our pinned
  `2024-06-20` and returns exactly the child configuration, in live and test.
- **Publishable keys.** `deploy/platform-stripe-secret.sh` now asks for `publishable_key_live` and
  `publishable_key_test`, and both are stored in the dev and prod secrets.
- **Stripe questions** Q1–Q5 were sent by the author. Answers are pending; Q1 and Q2a remain production prerequisites.

### 8c. Manual recovery for an unexpected delayed payment (runbook; no lifecycle code)

**When it applies.** With 8b in place this should never happen. The runbook exists for the case that it does: an
order recorded unconfirmed by the §8a gate whose payment later **succeeds** or **fails** at Stripe. No code is
built for it. The delayed-payment project (D2) will replace the runbook.

**Where the case surfaces:**
- the tenant's "Payment not confirmed" notice;
- the platform log token `[webhook] payment_unconfirmed`;
- later, Stripe's `checkout.session.async_payment_succeeded` or `_failed` event. Our webhook doesn't act on it,
  but it does store it as a `webhook_event` row with its `event_type`, so an operator can find it.

**What the existing tools can and cannot do (checked 2026-12-08):**
- **Receipts.** `POST /orders/{id}/receipt/resend` re-sends an **existing** receipt snapshot only. An order that
  was never confirmed has no snapshot, so **no existing tool issues a first receipt later**.
- **The ledger.** The sale ledger entry is written only by the webhook's order path. There is no operator entry
  point for it.

**A status update is not reconciliation.** Changing an order from `unpaid` to `paid` corrects one field. It does
not perform the effects the gate withheld, and it must never be recorded or reported as the order being
reconciled. The procedure is complete only when every applicable effect below is accounted for: done, deliberately
not applicable, or escalated. No recovery subsystem is built. If a step can't be done safely by hand, the answer is
escalation or a verified refund, not new code.

**Procedure** (rehearse once on dev with a test-mode delayed method before first live use; record each run, step
by step, in the order's notes):

1. **Verify identity, read only, and stop on any mismatch.** Run
   `scripts/check_unconfirmed_order.py --env <env> --tenant <tenant_id> --mode <test|live> --order <order_id> --by <name>`.
   It reads the order, the tenant's `stripe_keys` document and, with the platform key from SSM (never in the
   shell), the Checkout Session and PaymentIntent at the pinned `2024-06-20`. It prints PASS/FAIL for each row
   below and **writes nothing**. Exit 1 is a mismatch (stop), exit 2 is "not settled yet". When every row passes,
   it prints the conditional `update-item` for step 2, the balance-transaction figures for the ledger note, and the
   effect checklist for this order.

   | Check | Must match |
   |---|---|
   | Tenant | the order's `tenant_id` owns the `stripe_keys` doc whose `connect_account_id` the event arrived on |
   | Account | the PaymentIntent and the Checkout Session are on that same connected account, in that mode |
   | Order | `order_id == "order_" + session_id`, and the session's `payment_intent` is the PaymentIntent checked |
   | Payment | the PaymentIntent is `succeeded`; its charge has a balance transaction; the application fee was collected |
   | Currency | PaymentIntent `currency` == order `currency` |
   | Amount | `amount_received` == order `amount_total` (a partial or different amount is a mismatch) |

   If the event was `_failed`, go to step 5.
2. **Account for every effect BEFORE releasing the order.** The status update in step 3 is what releases it:
   downloads and label purchase follow it the moment it lands. So it comes last, and only when every row below
   that applies is **done**, or **not applicable** with a reason. An **escalated** row is not accounted for until
   it is resolved; until then the order stays unpaid and unreleased. Record each row, with who and when, in the
   order's notes. `scripts/check_unconfirmed_order.py` prints this checklist for the order, then the step 3
   command beneath it.

   | Effect withheld by the gate | Applies when | How it is accounted for |
   |---|---|---|
   | Buyer receipt | always | **no tool issues a first receipt** (resend needs an existing snapshot). The tenant confirms to the buyer directly, or Stripe's own customer email covers it if switched on. Record which one. |
   | Sale ledger entry | always | **no operator entry point.** Record the figures from Stripe's balance transaction (the script prints them) on the order for the tenant's reconciliation, and flag them to the tenant. Not a code path. |
   | Customer totals (orders, lifetime value) | always | **not counted by the gate, and no operator entry point.** Record on the order notes and flag to the tenant, as for the ledger. |
   | Review invite | a product with reviews enabled | not re-created; record as skipped (harmless) |
   | Download access | a digital product | released by step 3; verified in step 4 |
   | Label purchase, shipping | a physical product | released by step 3, and only if the order also passes the fulfilment gate (not refunded or cancelled, has a shippable address); verified in step 4 |
   | Pay-then-book appointment and booking credits | a service purchase | **escalate.** Creating appointments and credits by hand risks double-granting. |
   | Appointment marked paid | an appointment checkout | **escalate**, same reason |

3. **Release: the conditional status update**, only after step 2 is complete. Condition: `status = "unpaid"`, the
   same `session_id` and the same `payment_intent_id`. It sets `status` and `payment_status` to `paid`,
   `amount_paid` and `refundable_amount` to the order total, and `manual_confirmation = {by, at,
   payment_intent_id, reason}`. A second run is refused, and re-running step 1 afterwards fails its Order row,
   so the same order can't be reconciled twice.
4. **Verify the release and tell the tenant.** Open the buyer's download link if there is one. Check the Orders
   row is shippable, or that it shows the reason it isn't. Tell the tenant what was done, what wasn't, and what
   they must do (ship, confirm to the buyer, note the ledger and customer figures). Their "Payment not
   confirmed" notice stays as history.
5. **If complete reconciliation can't be done safely:** any identity mismatch, an escalated effect that can't be
   resolved, or any doubt. **Do not run step 3.**
   - **Escalate** to the author.
   - Or arrange a **verified refund**: refund the exact PaymentIntent for its full amount on the tenant's
     account, confirm the refund at Stripe, and let the existing `charge.refunded` reconciliation record it.
     A refunded order is refused by the fulfilment gate and by downloads, so it is never released. Then tell
     the tenant and the buyer.
   - Leaving a confirmed payment half-reconciled is not an option, and neither is releasing one.
6. **A failed payment:**
   - mark the order `status = "payment_failed"` using the same conditional update and audit field (the script
     prints it);
   - tell the tenant not to ship;
   - nothing else to undo, because the gate withheld every paid-only effect.

**Rehearsal record (dev, test mode, 2026-12-09).** Delayed methods stay blocked, so the delayed state was produced
with 3D Secure. A real test Checkout Session was created on the dev tenant (`cs_test_a0OgQEjE…`, $45.94, physical,
sandbox-stamped). The buyer paused at the 3DS window, where the PaymentIntent existed but was `requires_action`. A signed
`checkout.session.completed` with `payment_status: unpaid` was delivered to dev's webhook. 3DS was then completed, and
Stripe's real event arrived. This is what was observed:

| Step | Observed on deployed dev |
|---|---|
| Unpaid completion | order stored `status`/`payment_status` `unpaid`, `amount_paid` 0, `refundable_amount` 0, PaymentIntent kept; alert "Payment not confirmed" (warning); log token present; 0 ledger entries, 0 receipt rows, no review invite |
| Gates while unpaid | download endpoint 403 `not_purchased`; Orders row `not_shippable` with "This order's payment hasn't been confirmed. Don't ship it yet." |
| Stripe's real paid event | dev: its own, a duplicate, order unchanged; prod: declined (sandbox stamp), nothing written |
| Step 1 script | 6/6 PASS on real Stripe data (PI succeeded, fee collected, usd, 4594); printed balance txn gross 4594 / fee 527 / net 4067 |
| Status update | applied; a second run refused with `ConditionalCheckFailedException`; re-running step 1 now FAILs the Order row, so a second reconciliation is refused |
| After update | order `paid`, `amount_paid` and `refundable_amount` 4594, `manual_confirmation` recorded; download passes the payment check; Orders row's payment reason gone (only the product-size reason remains) |
| Effects | receipt: none issued, as documented; ledger: figures above, no entry point, as documented; review invite: skipped; shipping: allowed |

This rehearsal ran under the earlier ordering, which put the status update before the effects. It was reordered
afterwards so the update releases the order last (step 3). For this order no effect needed escalation (physical,
no service, no appointment).

Not rehearsed on deployed code: the label endpoint's own 409. The tenant has no test-mode shipping configuration, so
the endpoint refuses earlier ("Shipping config not found"). The 409 is covered by unit tests, and the deployed Orders
row uses the same predicate.

**After any occurrence:** find out how the method got past the 8b block (a Stripe change, a new method, a
misconfiguration) and fix the block first. Repeated occurrences are the signal to bring the delayed-payment
project forward, not to automate this runbook piecemeal.

## 9. Cleanup inventory

| Remove | Size | Note |
|---|---|---|
| `src/stripe_link/domain/bnpl.py` | 127 lines | method table, eligibility, capability fold, messaging types |
| `handlers/payment_methods.py`: toggle, capability request, Account Link, country cache | ~150 of 294 lines | tax functions stay verbatim |
| `handlers/checkout.py`: list block, ladder rungs, `LINK_CURRENCIES`, helper | ~45 lines | |
| `handlers/cart_checkout.py` | ~6 lines | |
| `handlers/stripe_webhook.py`: capability and country fold on `account.updated` | ~15 lines | Connect verification-state sync stays |
| `runtime/publishing.py`: `_bnpl_messaging_config` and threading | ~30 lines | |
| `runtime/html.py`: `_RENDER_BNPL`, messaging div and script, CSS, `conversion:itemChanged` hook | ~90 lines | |
| `domain/documents.py`: `payment_methods.bnpl` and `account_country` validation | ~20 lines | see the data step below |
| `domain/entitlements.py` `"bnpl"` capability and the plan gate (D1) | ~5 lines | plan records that still carry `bnpl: true` are ignored, and cleared from the admin site's plan editor |
| `dashboard/src/components/StripeKeys.vue` BNPL card and styles | ~80 lines | |
| `dashboard/src/stores/paymentMethods.js` toggle half | ~50 of 96 lines | tax half stays |
| Tests that test only removed code | ~580 lines | each kept guarantee is re-homed first (§11) |
| `plans/BNPL_PAYMENT_METHODS.md` | | marked superseded, not deleted |

Roughly 600 lines of application code and 580 of tests are removed. Roughly 300 + 350 are added, the gate in
§8a included.

**Data.** The stored `payment_methods.bnpl` maps (3 dev, 3 prod, none enabled) and `account_country` are inert
once nothing reads them. The order of removal:

1. The validator keeps **accepting** them, so the tax `PUT` (which re-validates the whole document) can't break.
2. `scripts/strip_bnpl_flags.py` (dry-run by default, writes a JSON backup first) removes them from the six
   docs.
3. The validator branch is then deleted, and the script is deleted with it. It is temporary migration code.

**Published pages.** No page carries the messaging element (§3), so no republish is required. The inert
`.sl-bnpl-message` CSS disappears from each page the next time it is published.

**Preserved and regression-tested** (§11):
- sales tax;
- receipts and their payment-method labels (`domain/payment_methods.py`, unchanged);
- fee reconciliation, application fees and fulfilment;
- one-click upsells and the checkout fallback;
- booking and cart.

## 10. Security and isolation

- **Tenant.** The account ID comes only from the authenticated tenant's `stripe_keys` doc. The body carries no
  tenant, account or configuration identifier. Tests prove that tenant A's token can't obtain a session for, or
  discover the configuration of, tenant B's account, even when the body names B.
- **Mode.** The doc is read with `mode=live`. Test mode never creates a session. The platform key and Connect
  client ID are both chosen by mode. Discovery requires `livemode` to match. A test feeds a test-mode
  configuration into a live discovery and expects `None`.
- **Scope.** The session enables exactly one component, and a test asserts the full request body.
- **Secrets.**
  - The client secret is returned once with `no-store`.
  - It is never logged, persisted or put in a notice.
  - It lives for about two minutes; Connect.js refetches.
  - A log-capture test asserts it never appears in output, on both the success and the error path.
- **Plan gate.** None (D1). The endpoint sits behind the Cognito authorizer like the rest of `/payment-methods`.
- **Selection is not authorization.** These are two different controls, and only one is established.
  - **What the Account Session enforces (Stripe, server-side):**
    - it is bound to one connected account (the tenant's, chosen by us);
    - it enables one component;
    - it requires the tenant's own Stripe sign-in.

    Platform **Blocked** methods are expected to stay locked whatever the tenant does; §8b verifies that at
    checkout and §12 Q3 asks Stripe to confirm it.
  - **What `setPaymentMethodConfiguration` does (Connect.js, client-side):**
    - it **selects** which of the account's configurations the component displays and edits;
    - it is a browser-side instruction, and the 2026-12-08 tests show only that it is honoured.

    Nothing establishes that the session **restricts** the tenant to that configuration. A modified client, or
    a future component version, might be able to address the account's other configurations, including the
    tenant's independent one.
  - **What this plan therefore claims:** pinning makes the component show and edit the configuration our
    checkouts use. It does **not** claim the tenant is confined to it.
  - **Why the residual risk is acceptable:** any configuration the tenant could reach belongs to their own
    account, and they can already edit all of them in their full Stripe Dashboard. So the session grants nothing
    beyond the tenant's existing rights, and checkout safety rests on the platform block (§8b) and the
    confirmation gate (§8a), not on the pin.
  - §12 Q2c asks Stripe to confirm or deny the restriction. The plan's wording changes only if Stripe confirms
    it.

## 11. Tests

**Rule for deleting a test (safeguard 5).** A BNPL test file is deleted only after every guarantee it holds that
outlives BNPL has a replacement test, written in the same commit. The mapping is recorded in the commit message.

| Guarantee in the BNPL tests that outlives BNPL | Where it lives afterwards |
|---|---|
| `setup_future_usage` stays scoped to card and link, never top-level | checkout payload tests (one-step, cart, upsell fallback) |
| subscription sessions carry no method list | checkout payload tests |
| tax ladder rungs drop `automatic_tax` and still create the session | `test_checkout_handler.py` |
| `account.updated` keeps syncing Connect verification state | `test_connect_sync.py` (BNPL assertions removed, the rest kept) |
| the Payments GET always returns the tax block, even when Stripe errors | `test_payment_methods.py` (rewritten around tax and settings) |
| tenant and mode isolation on `/payment-methods` | `test_payment_methods.py` |

**New tests:**
- **Discovery (fails closed):**
  - exactly one match;
  - zero matches;
  - two matches;
  - only the independent configuration present (no fallback);
  - an `application` mismatch;
  - an inactive configuration;
  - a livemode mismatch;
  - a partial page;
  - a Stripe error;
  - a missing client ID.
- **Session action:**
  - test mode gives 409 with no Stripe call;
  - not connected;
  - configuration unavailable creates no Account Session;
  - the request body contains only the one component;
  - the response shape and `no-store`;
  - the secret never reaches logs;
  - cross-tenant refusal.
- **Old toggle:** `PUT {method, enabled}` gives 410 `payment_method_toggles_removed`, with no Stripe call and no
  write.
- **GET:**
  - the new shape;
  - no session, discovery or capability call;
  - the tax block unchanged.
- **Confirmation gate (§8a):**
  - unconfirmed: one parametrised test per effect in the table (ledger, review invite, notification type,
    service purchase, appointment, label purchase);
  - confirmed: each effect still happens;
  - `no_payment_required` counts as confirmed;
  - the alert is idempotent across redelivery.
- **Checkout payloads** (one-step, cart, subscription, upsell fallback, booking):
  - no `payment_method_types[*]` key;
  - fee, metadata and tax fields unchanged.
- **Render and publish:**
  - no messaging div or script;
  - no `js.stripe.com` on an ordinary page;
  - the publish path never reads BNPL config.
- **Dashboard:**
  - the static test that `StripeKeys.vue` has no `bnpl` toggle;
  - `connect-js` is referenced only through a dynamic `import()`;
  - the TEST card never calls `settings_session`;
  - the settings store is separate from the tax store.
  - `describeSettingsError` strips secrets, response bodies and IDs (§6);
  - console output goes only through `describeSettingsError`.
- **Guards:**
  - the dashboard still has no CSP (§6);
  - no handler writes a `payment_method_types[` key.

**Cutover checks** (13b): `strip_bnpl_flags.py --dry-run` reports a fixture with one enabled entry and exits non-zero; the backend-first
order is pinned by the runbook, not by code.

**Kept untouched and run in full:** the receipt suites (`test_post_purchase_checkout.py`, `test_upsell_handler.py`,
`test_payment_method_labels.py` and the receipting tests), the fulfilment and shipping tests, and the full suite
(with the known video-gallery deselect).

**Live verification on dev** (with the author's account, after each deploy, no payments):

1. Open Advanced settings and check the pinned ID in the network trace.
2. Confirm that nothing loads before the disclosure opens.
3. Repeat the Bancontact off/on cycle through the real dashboard with three unpaid EUR sessions (§2).
4. Confirm the TEST card makes no session request.

## 12. Questions for Stripe support (Q1 and Q2a are production prerequisites)

1. **Is the Payment Method Settings embedded component generally available, and supported in production, for
   Standard accounts connected by OAuth?**
2. **Configuration pinning, in three parts:**
   - (a) Is selecting the platform-linked child configuration with `setPaymentMethodConfiguration` an officially
     supported production use? **(prerequisite)**
   - (b) Which configuration does the component use when no configuration is set?
   - (c) Is the selection **enforced** by the Account Session, so the session can read or edit only that
     configuration? Or is it a client-side display choice, under which the account's other configurations
     (including the tenant's independent one) remain reachable through the same session? Is there a server-side
     parameter that restricts the session to one configuration? (§10, "Selection is not authorization".)
3. Does the platform's "Allow connected accounts to customize" setting govern edits made through this component,
   and do **Blocked** methods stay hidden from Standard accounts and excluded from their checkouts?
4. Is there any test-mode route for accounts that were created in live mode?
5. Why does PromptPay show "Enabled" when the configuration reports it unavailable? Does the badge mean the
   switch is on, or that the method can be used?

## 13. Phases, deployment and rollback

**Development.** Each phase is a separate commit on `main`, deployed to dev and verified there.

**Production.** Phases 0–2 reach prod independently. **Phases 3, 4 and 5 reach prod together, in one coordinated
cutover** (13b), so the new interface is never exposed while an obsolete BNPL flag could still override checkout.
Prod deploys use the audited changeset flow (`DEPLOY_EXTRA_ARGS=--no-execute-changeset ./deploy/deploy.sh prod`).
The existing BNPL path stays untouched in prod until the cutover.

### 13a. Phases

| Phase | Content | Reaches prod | Rollback |
|---|---|---|---|
| **0. Prerequisites** (no code) | send §12 to Stripe; add the platform publishable keys to the platform secret; probe the `application` list filter at `2024-06-20`; **block delayed-notification methods** and run the three-way verification (§8b) in live and test | independently | **a safety control, not rolled back** (13c) |
| **1. Confirmation gate** | §8a: the gated effects, label refusal, alert, tests; the §8c runbook command written and rehearsed on dev | independently, as soon as reviewed | **a safety control, not rolled back** (13c) |
| **2. Discovery and session** (backend) ✅ complete 2026-12-09 (prod, switch off) | `payment_method_settings.py`, `settings_session`, the `POST` route entry, the platform publishable key read; the old toggle path untouched | independently (additive, unreachable from any UI) | `git revert` |
| **3. Component** (dashboard) | LIVE/TEST cards, the on-demand disclosure, the isolated store and component, sanitised diagnostics, failure handling; the old BNPL card removed from view | **cutover only**, last step | 13c |
| **4. Dynamic everywhere** (backend) | §7 checkout and ladder; messaging removal from publish and render | **cutover only**, first step | 13c |
| **5. Retire toggle writes** (backend) | the toggle `PUT` answers 410 (D3); no code path writes `payment_methods.bnpl` any more | **cutover only**, with Phase 4 | 13c |
| **6. Delete** (one release after the cutover) | the 410 branch; `bnpl.py`; the webhook fold; the dashboard store toggle half; the `bnpl` entitlement and gate (D1); the validator after `strip_bnpl_flags.py` has run on dev and prod; tests per §11; mark `BNPL_PAYMENT_METHODS.md` superseded | after one release | revert the code; restore the six docs from the script's JSON backup if wanted |

### 13b. The coordinated production cutover (Phases 4, 5, then 3)

**Before the window** (all required):
- the four production prerequisites at the top of the plan hold;
- Phases 0–2 are in prod;
- Phases 3–5 have passed dev verification as one set.

**In the window, in this order:**

1. **Recheck the BNPL flags** with `strip_bnpl_flags.py --dry-run` against prod, read only. It must report zero
   `enabled: true` entries.
   - If any tenant has a switch on, **stop**. That tenant's explicit list is live behaviour; tell them before
     their checkout changes.
   - Re-run this check immediately before step 2, not hours earlier.
2. **Deploy the backend: Phases 4 and 5 in one audited changeset.**
   - Checkout becomes fully dynamic for everyone, so no flag can override it from then on.
   - Toggle writes are retired. The old dashboard card, still live for these minutes, now gets the 410 and
     its refresh message instead of writing a flag.
3. **Verify, without payments:**
   - one unpaid live session on the author's account, then expired. What proves dynamic checkout is the
     **outgoing request**: the `POST /v1/checkout/sessions` body, read from Stripe's request log for that
     request ID (Stripe Dashboard → Developers → Logs, which records the parameters sent), has **no**
     `payment_method_types[...]` key. The **returned** session legitimately lists `payment_method_types`, because
     Stripe resolves them from the configuration. That list is not a failure; it is used only to confirm the
     session reports the platform-child configuration in `payment_method_configuration_details`. A unit test
     pins the same thing on the payload builder for every checkout path;
   - a toggle `PUT` returns 410;
   - the tax `PUT` still works.
4. **Deploy the dashboard: Phase 3.** The component becomes visible only now, after checkout can no longer be
   overridden by a local flag.
5. **Verify on the author's account:**
   - Advanced settings loads the pinned configuration;
   - nothing loads before the disclosure is opened;
   - the TEST card makes no session request.

If step 3 fails, the dashboard deploy (step 4) doesn't happen and the backend is rolled back (13c). The old
dashboard card keeps working, because the old backend accepts its writes again.

### 13c. Rollback rules

- **The safety controls stay in place on any rollback.** The platform block of delayed-payment methods (Phase 0)
  and the payment-confirmation gate (Phase 1) are independent safety improvements, not part of the component.
  Rolling back the component, the cutover, or any later phase **never** reverts either of them.
  - Reverting either one would restore known unsafe behaviour: paid-only effects on unconfirmed payments, or
    delayed methods reachable at checkout.
  - It needs the author's **explicit approval**, a written reason, and **compensating protections** in place
    first. An example: the block stays while the gate is fixed, or the gate stays while a method is unblocked
    for the delayed-payment project.
- **Rolling back the component alone** (Phase 3 misbehaves after the cutover): redeploy the dashboard with the
  Advanced section hidden, leaving the automatic card in place.
  - Checkout stays dynamic and toggle writes stay retired.
  - The old BNPL card does **not** come back: with checkout dynamic it would show switches that change nothing.
- **Rolling back the whole cutover** (Phases 3–5): first the dashboard (Advanced hidden), then a revert of the 4
  and 5 commits.
  - This brings back the old flag-driven list. That is safe only because no tenant has a flag on (re-run the
    13b step-1 check).
  - If any flag turned on in the meantime, the rollback needs the author's approval, like any change to live
    checkout behaviour.
- **Rolling back Phase 2:** a plain revert. Nothing in prod calls it before the cutover.

**Out of scope, recorded:**
- delayed-payment lifecycle support (the separate project under D2);
- a CloudWatch metric filter or alarm on `payment_unconfirmed`;
- the earlier "Manage in Stripe Dashboard" footer, which would have been inaccurate, because a tenant's
  own-dashboard edits change their own configuration, not ours.

## 14. CloudFormation impact

| Change | Bytes | Resources |
|---|---|---|
| `POST /payment-methods` route (rendered OpenAPI entry) | ≈ +330 | 0 (a Lambda permission is per function, already present) |
| `STRIPE_CLIENT_ID_LIVE` / `_TEST` scoped onto `PaymentMethodsFunction` | ≈ +110 | 0 |
| Shorter function `Description` (capability text removed) | ≈ −150 | 0 |
| Policy comments and wording | ≈ −100 | 0 |
| Confirmation gate (code only; `ShippingFunction` already reads orders) | 0 | 0 |
| **Net** | **≈ +190** | **0** |

The current local measurement is 321 / 500 resources, NORMAL (about 619 KB / 1 MB). The figures above are
estimates; Phases 2 and 3 each report the measured `scripts/capacity_report.py --local` delta as required. No
table changes (`--stack data` is unaffected), and no `CAPACITY_FORECAST.md` change, since no infrastructure is
added.

## 15. Decisions (approved 2026-12-08)

- **D1. No plan gate.** Payment-method customization is a standard commerce capability on every plan. The `bnpl`
  entitlement and its gate are removed.
- **D2. Block delayed-payment methods at platform level before launch.** Their lifecycle support is a separate
  project. The §8a gate protects orders regardless.
- **D3. 410 for one release.** The old switch action answers 410 with a refresh-the-dashboard message for one
  release, then is deleted.
