# CLAUDE.md

## Purpose

This repository contains two related codebases:

-   **stripe-cart** --- the legacy implementation and behavioral
    reference.
-   **stripe-link** --- the new JSON-first implementation and the only
    codebase that should be actively evolved.

Your goal is to migrate functionality from **stripe-cart** into
**stripe-link** while preserving user-visible behavior and improving the
architecture.

------------------------------------------------------------------------

## External services

`stripe-link` does **not** store or process media. Image *and video* upload are proxied to a separate
sibling repo, `../sam/image-processing`, whose API base is hardcoded as `IMAGE_UPLOAD_API_BASE` in
`template.yaml`. That dependency is nearly invisible from this codebase, so before building any media
bucket, CDN or transcode pipeline here, read **`docs/EXTERNAL_SERVICES.md`** — the capability may
already exist there. (Video already does.)

------------------------------------------------------------------------

## Execution Workflow

Before writing or modifying code:

1.  Inspect both repositories.
2.  Learn the architecture of `stripe-link`.
3.  Identify the equivalent implementation in `stripe-cart`.
4.  Search `stripe-link` for existing implementations before creating
    anything new.
5.  Form a migration plan.
6.  Implement the smallest practical change.
7.  Verify behavioral parity.
8.  Continue to the next feature.

Do not skip the repository discovery phase.

------------------------------------------------------------------------

## Primary Priorities

1.  Preserve user-visible behavior.
2.  Follow the architecture of `stripe-link`.
3.  Reuse existing implementations.
4.  Keep changes incremental.
5.  Leave the repository cleaner than you found it.

------------------------------------------------------------------------

## Repository Rules

-   Search before creating.
-   Extend before replacing.
-   Refactor before rewriting.
-   Keep business logic out of Vue components.
-   Presentation components should remain presentation-focused.
-   Avoid duplicate implementations.
-   Remove temporary migration code when it is no longer required.

------------------------------------------------------------------------

## Dashboard dialogs

New dashboard functionality never uses the browser's own `alert()`, `confirm()` or `prompt()`. They
cannot be styled, cannot show structured content, block the page, and do not look like Junior Bay.

-   **A question** (confirm, cancel, delete): the existing `components/shared/ConfirmDialog.vue`. To
    `await` an answer, use `composables/confirmation.js` (`createAsk`), which resolves true or false
    from that dialog. Do not create another modal or confirmation component; extend the existing one.
-   **Text the tenant must type:** the existing `components/shared/PromptDialog.vue`.
-   **Something to tell the tenant:** an inline `.field-error` / `.field-note` beside what it is about,
    or a toast (`ToastHost.vue`).
-   **The words of a question are a composable's**, not a template's, so they can be tested.
-   Ask BEFORE acting: nothing is saved, sent or navigated until the question is answered, and one
    answer runs the action once.
-   `tests/test_dashboard_dialogs.py` fails the build on a new native dialog anywhere in the dashboard.
    The few that predate the rule are listed there by file. Remove one when you change its screen; do
    not add to the list.

------------------------------------------------------------------------

## Architectural Direction

Junior Bay's long-term direction is **evolutionary Domain-Driven Design**, complemented by Clean
Architecture, on AWS serverless. The objective is a maintainable, extensible and scalable architecture
that supports the business. Architectural sophistication for its own sake is not the goal.

**Evolutionary, not a rewrite.**

-   There is no wholesale backend refactoring. This direction must never delay customer receipts or the
    product launch.
-   Modernize existing code progressively, when a legitimate business requirement already means
    changing it. Leave each touched area closer to these conventions than you found it.
-   Do not refactor working code solely for architectural purity.

**Conventions for new and modified code:**

-   **Explicit domain boundaries.**
    -   Business rules live in `src/stripe_link/domain/`, organized by business capability (orders,
        booking, shipping, fees...), not by technical layer.
    -   Handlers are thin adapters: they parse the request, call an application service, and shape the
        response.
-   **Infrastructure-independent business logic.**
    -   Domain code does not import boto3, Stripe or other SDKs directly. It reaches them through a
        repository or gateway.
    -   A few legacy exceptions remain (`domain/fees.py`, `sabbath.py`, `custom_domains.py`). Do not add
        more.
-   **Repository interfaces.**
    -   Define a `typing.Protocol` where a seam has, or clearly will have, more than one implementation,
        or where tests need a fake. Name it after the business concept (`ReceiptStore`), not the
        technology (`DynamoReceiptTable`).
    -   Implementations live in `src/stripe_link/repositories/`.
    -   Don't add a Protocol in front of a single call that nothing else will ever implement.
-   **Dependency injection: lightweight, no framework.**
    -   The established pattern is a keyword-only parameter with a production default:
        `def revision_for(..., *, quotes_repo=None)`. When it is `None`, the function builds the real
        repository.
    -   Prefer this, or constructor injection for a service class, over patching module globals in tests.
-   **Independently testable application services.**
    -   A use case (e.g. "issue receipt for order") is a function or small class.
    -   It can be exercised with in-memory fakes, without AWS, moto or a handler event.
-   **Domain-owned data.**
    -   Each table has one owning domain, which is the only code that writes it. Other domains read
        through the owner's repository or service, never through the raw table.
    -   Tables live in the data stack (`template-data.yaml`, `plans/TRANSFORM_BUDGET.md` §2g). That
        stack is a deployment boundary, not a domain boundary: it holds many domains' tables, so
        ownership is expressed in code.

**Independent deployment stacks.** Evaluate each major *new* functional domain for its own stack. A
separate stack is justified when most of these hold:

-   it has its own data;
-   it has a distinct release cadence or risk profile (e.g. AI, marketplace, webinars);
-   it would otherwise push the app stack out of Normal capacity (`plans/CAPACITY_FORECAST.md`);
-   it talks to the rest mostly asynchronously.

Avoid unnecessary distributed-system complexity:

-   no synchronous Lambda-to-Lambda chains across stacks;
-   no duplicated business logic;
-   no new stack for a feature that is a few routes on an existing domain.

A domain stack may own its own tables. Existing tables stay where they are until a business reason
moves them. API routing across stacks is its own decision (one custom domain, several APIs, see
`TRANSFORM_BUDGET.md` §3 Phase 6), so raise it as an architecture question before building.

**Infrastructure capacity budget.** Each CloudFormation stack has two limits AWS will not raise:
1,000,000 transformed bytes and 500 resources (`plans/TRANSFORM_BUDGET.md` §4). The stricter of the two
measures sets the status:

| Status | Bytes | Resources | Policy |
|---|---|---|---|
| Normal | < 750,000 | < 375 | normal development |
| Monitor | 750,000 – 849,999 | 375 – 424 | flagged in the deploy report |
| Mandatory review | 850,000 – 899,999 | 425 – 449 | capacity review before adding infrastructure |
| Block | ≥ 900,000 | ≥ 450 | CI fails; `deploy.sh` refuses growth; needs an approved remediation plan |

-   Every infrastructure change states its measured impact on **both** limits:
    `scripts/capacity_report.py --local`, plus `--stack data` for tables.
-   Routes are `Metadata: Routes` on their function (`scripts/render_routes.py`), never SAM `Api` events.
-   Env vars are declared in `template-env.yaml`, and `scripts/scope_env_vars.py` writes them.
-   Tables go in `template-data.yaml`, referenced from the app by export.
-   When a plan adds infrastructure, update `plans/CAPACITY_FORECAST.md`.
-   Never weaken or delete a capacity guard or its negative tests to make a change fit.

These conventions sit under "Existing `stripe-link` architecture" in the Decision Priority below. Where
they conflict with an established pattern in code you are changing, follow the pattern, and propose the
modernization separately when it is worth it.

------------------------------------------------------------------------

## Decision Priority

When guidance conflicts, use this order:

1.  Existing `stripe-link` architecture
2.  The PRD
3.  `stripe-cart` behavior
4.  Engineering best practices

------------------------------------------------------------------------

## Clarification Policy

Do **not** stop for minor implementation details.

Continue working when the decision only affects:

-   formatting
-   naming
-   coding style
-   internal implementation details

Stop and ask for clarification when multiple reasonable implementations
would materially affect:

-   architecture
-   public APIs
-   data models
-   deployment
-   security
-   migration strategy
-   future extensibility
-   user-visible behavior

When asking a question:

-   explain the alternatives
-   explain the trade-offs
-   recommend the option you believe best fits the architecture

------------------------------------------------------------------------

## Migration Philosophy

Treat `stripe-cart` as the behavioral specification.

Treat `stripe-link` as the architectural specification.

The objective is **functional equivalence, not structural equivalence**.

Do not copy the legacy architecture simply because it exists.

Instead:

-   preserve behavior
-   modernize implementation
-   maintain clean separation of concerns
-   prefer JSON-first design

------------------------------------------------------------------------

## Definition of Done

A migration is complete when:

-   user-visible behavior matches the legacy implementation unless
    explicitly changed
-   no known regressions remain
-   existing code has been reused where practical
-   duplicate migration code has been removed
-   the implementation naturally fits the architecture of `stripe-link`

------------------------------------------------------------------------

## General Expectations

Think before editing.

Read more than you write.

Make small, reviewable changes.

When in doubt about an important architectural decision, ask instead of
guessing.