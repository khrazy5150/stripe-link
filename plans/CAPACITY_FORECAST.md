# Capacity forecast: planned infrastructure for `jb-stripe-link-stack-*` and `jb-stripe-link-data-*`

Companion to `plans/TRANSFORM_BUDGET.md` (§4). The plan is DONE only when the stack stays in **Normal**
(< 750,000 bytes and < 375 resources) after the committed features below, not merely after the next
deploy. **Update this file whenever a plan that adds infrastructure is approved.**

Drafted 2026-12-06 (Phase 0) from every plan in `plans/`, checked against `template.yaml`. Costs use the
measured unit costs below. Status headers in several plans are stale (REVIEWS, BNPL, SERVICES_IMPLEMENTATION,
LEAD_CAPTURE, MULTI_CALENDAR all have their core built); `template.yaml` was used instead of the header.

## Unit costs since Phase 6 (2026-12-07)

| Unit | App stack | Data stack |
|---|---|---|
| DynamoDB table | 0 resources; ~90 bytes more per reference than a `!Ref` (an import) | 1 resource, ~1 KB incl. its export |
| Route | 0 resources, ~260 bytes (its method); a permission (405 B, 1 resource) only if no existing pattern of its function covers it (§2f) | — |
| Lambda function + role | 2 resources; env now scoped per function (§2c) | — |

## Measured unit costs (dev processed template, 2026-12-06, AWS's byte count; superseded above for tables and routes)

| Unit | Bytes | Resources | Notes |
|---|---|---|---|
| Lambda function | 4,155 mean | 1 | 3,409 of it is the `Environment` block (82%) |
| IAM role | 3,137 mean (2,206 median) | 1 | one per function today |
| Lambda permission | 405 | 1 | one per route event |
| Route on a **new** path | ~1,580 | 1 | method 262 + CORS `OPTIONS` mock 885 + permission 405 + path key |
| Route on an **existing** path | ~670 | 1 | method + permission |
| DynamoDB table | 785 | 1 | plus an env var and a grant on each reader |
| Schedule rule | 307 | 1 | |
| **Typical feature** (function + role + 4 routes on new paths + table) | **~14,400** | **7** | |

## Committed and planned additions (this stack only)

Infrastructure that a plan places in a sibling stack (Attention, ai-image-generator, image-processing,
admin-site) is excluded; it doesn't count against this stack.

| Plan | Status | Adds here | Est. resources | Est. bytes |
|---|---|---|---|---|
| CUSTOMER_RECEIPTS | **Phase 1 built 2026-12-08, MEASURED** (local): app +3,771 B / +1 resource (the shared `ReceiptsAccessPolicy`; 1 route `POST /orders/{order_id}/receipt/resend` on an existing function; `RECEIPTS_TABLE` on 5 functions, the 5th an env-reach artefact on PlatformBillingWebhook), data +1,244 B / +1 (ReceiptsTable + KEYS_ONLY GSI1 + 2 exports). Still to come: Phase 1b SES→EventBridge rule, Phase 2 view-order route | 1 (+1–2 later) | 3.8 K (+1–3 K later) |
| WEBINAR_SALES | **P1 built 2026-12-15, MEASURED** (local, `capacity_report.py --local`): app **+4,934 B / +0 resources**, to 632,054 B (63.2%) and 321 resources, NORMAL. One route `POST /checkout/registrant` on the existing CheckoutFunction; four IAM statements (Checkout and StripeWebhook: Get/Query/Put/Update/ConditionCheck on Events and Leads; EventReminders: read Offers and Products; Events: UpdateItem on Leads); `EVENTS_TABLE`/`LEADS_TABLE` on 7 functions and `OFFERS_TABLE`/`PRODUCTS_TABLE` on 1, most of them env-reach over-approximations. No table: sittings share EventsTable. StripeWebhook role inline policy measured at 4,813 B of 10,240 before the change (dev). **P1 review 2026-12-15 (§18: confirmation state, analytics, refund history): +0 B / +0 resources over three deploys, MEASURED by the deploy** — it reuses `GET /upsell/session` and `/purchase/manage`. **P2 CLOSED 2026-12-16 (§19, §20: the clock and four pricing corrections): +351 B / +0 resources in total, MEASURED by the deploys** — to 632,320 B and 321 resources, NORMAL; the only growth is one `dynamodb:PutItem` statement on the cart checkout role (carts table), data stack unchanged at 48,810 B / 48 resources. **P3 will add** one SNS topic + subscription (decision J); later phases add no tables. **P3A (mode isolation foundation) built and deployed to DEV 2026-12-16, MEASURED: +0 B / +0 resources, no template or permission change; app 632,320 B and 321 resources, NORMAL; data stack 48,810 B and 48 resources (§22.3).** **P3A corrections (registration authorization) deployed to DEV 2026-12-16, MEASURED: +1,088 B / +0 resources, to 633,408 B and 321 resources, NORMAL; one read-only grant (leads function on the routes table) (§22.10).** **P3A CLOSED 2026-12-16 (§22.14): total +1,088 B / +0 resources. P3B authorized; its forecast (one SNS topic and alarms, §10, decision J) is measured when built.** **P3B built and deployed to DEV 2026-12-16, MEASURED by the deploy: +7,320 B / +4 resources, to 640,728 B and 325 resources, NORMAL (one SNS topic, its subscription, two alarms; three routes on the events function; grants in §23.7). Data stack unchanged at 48,810 B / 48 resources.** **P3B corrections (conditional acceptance) deployed to DEV 2026-12-17, MEASURED by the deploy: +1,393 B / +0 resources, to 642,121 B and 325 resources, NORMAL. No resource: three grants and three environment variables on the existing sweep function so it can finish a cancellation's checkout expiry (§23.18). A further +62 B / +0 for the narrowed KMS grant and wording (§23.19), to 642,183 B, then +296 B / +0 for the operator notification (one `sns:Publish` grant and one variable on the sweep, §23.20), to 642,479 B. Data stack unchanged.** **P3B CLOSED by the author 2026-12-17 (§23.26), P3 closed: final app stack 642,479 B and 325 resources, NORMAL; P3B in total +9,071 B / +4 resources; data stack 48,810 B / 48 resources. P4 (the whole journey) authorized; it is expected to add no resource, measured when built.** **P4 built and deployed to DEV 2026-12-17, MEASURED by the deploy: +0 B / +0 resources; app 642,479 B and 325 resources, NORMAL; data stack unchanged (§24.5).** **P5 (the Webinar Builder) built and deployed to DEV 2026-12-17, MEASURED by the deploy: +2,689 B / +0 resources, to 645,168 B and 325 resources, NORMAL. One route on the existing events function (`GET /events/{event_id}/readiness`); read grants on the offers, products and events tables, with their environment variables, on the pages function (the publish gate). No table, function or alarm; data stack unchanged at 48,810 B / 48 resources (§25.8). The step-1 draft correction (§25.12) deployed to DEV 2026-12-17, MEASURED by the deploy: +0 B / +0 resources. The step-2 recording correction (§25.13: shared recording card, `duration_seconds`, the bounded CDN readiness check inside the existing events and pages functions) deployed to DEV 2026-12-17, MEASURED by the deploy: +0 B / +0 resources; app 645,168 B / 325 resources, data 48,810 B / 48, both NORMAL. P6 (management and analytics) is not authorized and not forecast here beyond the plan's "no tables".** | +4 built (P3B, measured) | +17.8 K built through P5 (measured) |
| IDENTITY_VERIFICATION | planned | VerificationsTable (may share CartsTable instead) | 0–1 | 1–2 K |
| DIGITAL_MARKETPLACE | design draft | 2 tables, vault S3 bucket, 15-min provisioning rule, 1 route; maybe 1 function (+role) | 5–7 | 6–14 K |
| GOOGLE_MERCHANT_CENTER | design draft | ListingSnapshots table + stream (the rest is in Attention) | 1–2 | 2 K |
| INVENTORY_COST_BASIS | planned | InventoryLotsTable | 1 | 1–2 K |
| SHIPPING_WALLET | planned | ShippingWalletTable, 1 route | 2 | 3 K |
| GET_STARTED_WIZARD | planned | 1 route (on Sites) | 1 | 1–2 K |
| LEAD_CAPTURE (deferred parts) | deferred | 4 routes | 4 | 3–6 K |
| SERVICES Phase C | design; low likelihood | SMS sender target, Scheduler role, phone pool | 0–4 | 0–8 K |
| MULTI_CALENDAR P4 | inferred | 1 webhook route, 1 renewal rule | 0–2 | 0–2 K |
| BUSINESS_PROFILE_AND_GBP P2/P3 | deferred, inferred | GBP OAuth routes (2), sync rule, maybe function | 0–5 | 0–12 K |
| SAAS_BILLING_PAYWALL (deferred) | inferred | takedown sweep rule | 0–1 | 0–1 K |
| **Total** | | | **~16–42** | **~21–63 K** |

Most other plans (SALES_FUNNELS follow-ups, OFFER_MODEL_REDESIGN, SITE_OBJECT, SITE_COLLECTIONS,
REPORTING and about 20 more) state or imply **no new routes or tables**; they are logic only.

## What the forecast says today (2026-12-07, after Phase 6, deployed dev and prod)

The table rows above (ReceiptsTable, VerificationsTable, the 2 marketplace tables, ListingSnapshots,
InventoryLots, ShippingWallet: up to 7) now land in the **data** stack, so the app's share of the upper
estimate is ~35 resources.

| Stack | Today (AWS count) | + forecast (upper) | Normal ceiling | Headroom after forecast |
|---|---|---|---|---|
| App, bytes | 615,935 | ~680,000 | 750,000 | ~70,000 |
| App, resources | 320 | ~355 | 375 | ~20 |
| Data, bytes | 47,566 | ~55,000 | 750,000 | ample |
| Data, resources | 47 | ~54 | 375 | ample |

**Both stacks stay Normal after the forecast.** The app's resources are still the tighter measure. The next
boundary, if one is ever needed, is a service-domain split (`plans/TRANSFORM_BUDGET.md` §2g).

### History: the forecast on 2026-12-06 (Phase 0, before Phases 2–6)

| | Today (AWS count) | + forecast (upper) | Normal ceiling | Must remove to reach Normal after forecast |
|---|---|---|---|---|
| Bytes | 992,358 | ~1,055,000 | 750,000 | **~305,000** |
| Resources | 490 | ~532 | 375 | **~157** |

**Resources are the harder of the two.** The only non-structural lever of that size is Phase 5's
permission consolidation (237 → 80, −157), which is retained by default. Phase 6 must therefore be ready
to supply the resource headroom if Phase 5 retains. The bytes look reachable by optimization: 276 KB of
function env blocks (only ~14% of variables read) plus 154 KB of per-path CORS `OPTIONS` mocks.
