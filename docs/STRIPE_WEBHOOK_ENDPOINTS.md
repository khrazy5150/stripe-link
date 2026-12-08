# Stripe webhook endpoints — which destination feeds which key

The signing secret belongs to the **endpoint**, so the only way to store one correctly is to know which
Stripe destination it came from. The names in the Stripe dashboard are free text and have twice been the
thing that made this hard, so this table is the mapping, keyed on the part that cannot drift: the **URL**.

## The mapping

| Stripe destination (name) | URL path | `kind` | Payload keys in `jb/platform-stripe/{env}` |
|---|---|---|---|
| `sandbox-connect-live-test` | `dev.juniorbay.com/webhook/stripe-preview` | `preview` | `whsec_preview_test` **and** `whsec_preview_live` (dev secret) |
| `production-connect-live-test` | `prod.juniorbay.com/webhook/stripe-preview` | `preview` | `whsec_preview_test` **and** `whsec_preview_live` (prod secret) |
| `production-billing-live` | `prod.juniorbay.com/webhook/platform-billing` | `platform_billing` | `whsec_platform_billing_live` |
| *(test mode)* | `dev.juniorbay.com/webhook/platform-billing` | `platform_billing` | `whsec_platform_billing_test`: **not stored** (sandbox SaaS billing unused; no delivery in 60 days) |

`kind` is not configuration. `/webhook/stripe-preview` is the only Connect route, so its kind is always
`preview` (`stripe_webhook.py`, `_webhook_kind`), and `/webhook/platform-billing` is a separate function
whose `WEBHOOK_KIND = "platform_billing"`. The "stable" `/webhook/stripe` route was **removed 2026-12-08**:
no `whsec_stable_*` secret was ever stored and nothing in Stripe pointed at it, so it could only answer 500.

**Exactly one Connect destination per stack: the live-registered one.** Anything else on the same URL is
a second signer whose secret nobody holds.

**Check it:** `scripts/stripe_webhook_check.py` (read-only) compares Stripe's endpoints in both modes with
this table, and reports:

* an unregistered endpoint;
* a missing one;
* two endpoints on one URL;
* an empty secret slot.

It cannot tell whether a stored secret is the right one, because Stripe never returns secrets. The
webhook function's `invalid_signature` log line is the evidence for that.

The two `checkout.juniorbay.com` destinations belong to **stripe-cart** and feed nothing here.

## Why one endpoint fills BOTH mode slots

A connected account that authorised through **live** OAuth and then works in test mode emits
`livemode: false` events, and the **live** endpoint delivers them, signed with the **live** secret. So one
Connect destination per stack carries both modes. Measured 2026-10-12: production verified 0 of 36 such
events before this was understood.

The lookup is keyed by the **event's** mode — `webhook_secret_loader(kind, mode)` — and an empty result
returns 500 *before* the cross-mode fallback can run. A secret stored only under `_live` therefore rejects
every test-mode event outright. Hence: one endpoint, both slots, same value.

Platform billing is the exception: those are the platform's **own** account events with
`PlatformBillingMode: live`, so it is genuinely live-only and `_live` alone is honest.

## Naming

Chosen and applied in Stripe 2026-11-09, after the old names cost time twice in one day:

    {environment}-{kind}-{modes}

* **environment first**, on every destination, because pointing one at the wrong stack is the failure that
  actually hurts — endpoint drift once put a sandbox tenant's orders in `jb-orders-prod` while their
  products, upsells and dashboard lived in dev. With every name prefixed, a prefix only ever means "which
  stack" and its absence never has to be interpreted.
* **modes spelled out** (`live-test`), because the old `sandbox-preview-live` read as the live endpoint
  when it was the sandbox one — worse than vague.
* **no `preview`**: it is a Stripe API-version word that says nothing about routing, and it collides with
  the pinned `2026-05-27.preview` API version, which is a different decision entirely.

Renaming a destination is safe: the description is metadata, and a signing secret is only issued at
creation — rotating one is a separate action. Confirm with a single test event after renaming.

## Storing a secret

`./deploy/platform-stripe-secret.sh [dev|prod]`, then `./deploy/deploy.sh [dev|prod]` — the deploy is what
repoints the stack, and nothing reads a new secret until it runs. See
[[project_platform_stripe_secret]] for the 2026-11-09 outage this came out of.

## Follow-up: retire the stripe-cart destinations (deferred 2026-11-09)

Two destinations still point at **stripe-cart**:

    https://checkout.juniorbay.com/webhooks/platform-billing
    https://checkout.juniorbay.com/we...c360-00e1-706a-6d3a-

They feed nothing in this codebase, and stripe-cart's deployment was deleted on 2026-11-03, so Stripe is
delivering to a host that is no longer served. Removing them is the right end state — the author raised
it and chose not to do it yet.

Two things to know before doing it:

* **Confirm nothing still answers at `checkout.juniorbay.com` first.** The dashboard shows both Active at
  0% errors, which is as consistent with "no deliveries attempted" as with "delivering fine", so the
  percentage is not evidence either way. Stripe has previously disabled this account's live Connect
  endpoints after repeated failures, so a dead endpoint left registered is not harmless.
* **Deleting is not reversible in the way a rename is.** Recreating a destination issues a NEW signing
  secret, so anything that genuinely depended on one would need its secret re-stored, not just the URL
  re-added.

## 2026-12-08: a second Connect destination on dev's URL

Found during capacity validation (`plans/TRANSFORM_BUDGET.md` §2i).

**What Stripe had.** A **test-mode** Connect endpoint, `we_1ThMzDEcxlWjis9i5kGbmGxy`, created 2026-06-12,
still pointed at `dev.juniorbay.com/webhook/stripe-preview` beside the registered live one,
`we_1UO3jeEcxlWjis9i0OIhqPSt`. Dev stores the live endpoint's secret in both slots, as designed.

**Why the test endpoint must be the stray.**

* Since the 2026-11-09 re-store, dev **accepted** live events (2026-11-18), which only the live endpoint
  can send.
* All 50 rejections were test mode, which is all a test endpoint can send.

**What it cost.**

* 16 events between 2026-11-14 and 2026-12-07 were each rejected 3 times as `invalid_signature`.
* Every one was **also** delivered by the live endpoint and processed, so nothing was lost.
* All three connected accounts are connected in live mode too, so the live endpoint covers them all.

**Fix:** delete `we_1ThMzD…` in Stripe.

## Also registered, also dead

`we_1TRUh2EcxlWjis9iUow3Lc7P` (test, platform account) delivers to
`https://api-dev.juniorbay.com/webhooks/platform-billing`. That is stripe-cart's URL shape (`/webhooks/`,
plural), on a custom domain that still exists in API Gateway with **no API mapped** (answers 403). It
feeds nothing here. It belongs with the deferred stripe-cart retirement above.
