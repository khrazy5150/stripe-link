# Transform budget: eliminate template duplication, and keep it eliminated

**Status: REVISION 2026-12-06 — PLAN, awaiting final approval.** Phases 1–2 of the October plan shipped
(dev 2026-10-11; in prod by the 2026-12-06 deploys). The October plan stopped once there was enough
headroom; by 2026-12-06 that headroom was gone again, and a deploy was refused. **Receipts
(`plans/CUSTOMER_RECEIPTS.md`) are paused until this plan is DONE (§8).**

## 1. Objective

> **Eliminate avoidable duplication in the transformed CloudFormation template, establish efficient
> infrastructure generation standards, and implement automated safeguards that prevent the problem from
> recurring.**

Recovered bytes are a **measured outcome, not the completion criterion**. If Phase 2 alone recovers
300 KB, Phases 3–8 still run. **Recovering enough headroom for receipts is not grounds for ending early.**

Investigation phases don't mandate changes. If a configuration is already optimal, the phase documents
why and closes. **No byte is saved at the cost of security, least privilege, tenant isolation or
maintainability.**

## 2. Baseline (measured 2026-12-06, deployed stacks)

`aws cloudformation get-template --stack-name jb-stripe-link-stack-<env> --template-stage Processed`

| | dev | prod |
|---|---|---|
| Processed template, **default JSON separators** (CloudFormation's count, see below) | **992,243** | **992,243** |
| Same, compact separators | 944,475 | 944,475 |
| Headroom to the 1,000,000-byte limit | **7,757 (0.8%)** | 7,757 |
| Resources | 490 | 490 |

Dev and prod are byte-identical: the processed template is the SAM output **before** conditions are
evaluated.

**How CloudFormation counts (measurement reconciled).** The refusal on 2026-12-06 read "fragment exceeding
1000000 bytes". Compact JSON makes the deployed template 944 KB, which can't explain a refusal; default
separators (`", "`, `": "`) put the deployed template at 992,243 and the refused variant at **~1,000,217**,
which matches the refusal to within 0.02%. **Working rule: measure with default separators.**
Earlier local measurements, including "~3 KB headroom" and "930 KB", used compact output and a stubbed
CodeUri; they are relative indicators only. Phase 0 confirms the rule with a second data point.

| Source | Bytes (compact) | Count | First observation (to investigate, not conclude) |
|---|---|---|---|
| `Lambda::Function` | 317,875 | 81 | ~3 KB of every function is **43 `Globals` variables**; reach analysis says only **14%** of the 3,483 copies are read |
| `IAM::Role` | 240,556 | 81 | each SAM policy template expands to its own ~500 B statement, per table, per function |
| `ApiGateway::RestApi` | 214,549 | 1 | 174 paths / 404 methods; **every path carries its own CORS `OPTIONS` mock** (174); integrations 128 KB |
| `Lambda::Permission` | 79,581 | 237 | one per route, each scoped to one method + path |
| Everything else | ~71,000 | 90 | tables, CloudFront, buckets, rules |

## 3. Phases

| # | Phase | Objective | Completion criteria |
|---|---|---|---|
| 0 | **Baseline** | Exact processed sizes, dev + prod; reconcile measurement | Default-separator rule confirmed by a second data point (a deliberate oversize changeset in dev, refused and deleted, or the next real refusal). A script, `scripts/transform_budget.py`, reports processed size from (a) the deployed stack and (b) a local transform, calibrated to agree within 0.5% |
| 1 | **Harden dependency analysis** | Per-function env and IAM guards that fail CLOSED, independently verified | `envreach` covers **every** env var, not only tables. Guards assert their own premises (non-empty inputs, expected counts) so they can't pass vacuously. **Independent check:** compare each deployed Lambda's actual env + role against the analysis (the October method that caught `FONTS_BUCKET`). Every discrepancy explained before Phase 2 |
| 2 | **Environment variables** | No inherited variable a function doesn't read | All 43 remaining `Globals` variables scoped per function (generated, like tables). Only genuinely universal ones stay global, each with its reason written beside it. Each deployed function's env matches the analysis exactly |
| 3 | **IAM policies** | Consolidate redundant grants without weakening least privilege or tenant isolation | Grants repeated across many functions become shared `AWS::IAM::ManagedPolicy` resources (`- !Ref`, the `AppConfigReadPolicy` pattern). **No function gains an action or resource it didn't have**: a before/after diff of every role's effective permissions proves it. A policy shared by functions with different needs is split, never widened |
| 4 | **API Gateway** | Investigate and eliminate avoidable route-definition duplication | Investigated: the 174 per-path CORS mocks (alternatives: a gateway-level CORS response, a single `OPTIONS /{proxy+}`, or answering OPTIONS in a function, each judged against the authorizer, the bootstrap read and `Gateway 401 needs CORS`), repeated `responses`/`consumes`/`produces`, integration URI repetition, and the `DefinitionBody`/OpenAPI-include route. Each change or each retention is documented. **No route's auth, CORS or behaviour changes**, proven by a before/after diff of methods × auth × CORS |
| 5 | **Lambda permissions** | Investigate safe consolidation without broadening invocation access | Today: one permission per route. Candidate: one per function, `SourceArn` covering only the routes integrated with that function. **Retention is the default** unless the consolidated `SourceArn` grants nothing beyond what the per-route set grants; any wildcard that lets an unintegrated path invoke a function is rejected |
| 6 | **Architectural capacity** | A documented long-term path past the ceiling | Evaluate **nested stacks** (`AWS::Serverless::Application` / `AWS::CloudFormation::Stack`): own limit per child, one deploy, the shared RestApi and tables passed as parameters; costs (deploy time, cross-stack refs, changeset review across children, rollback behaviour). Compare with separate stacks (Attention's model). Output: when partitioning becomes necessary (at which budget level) and the first boundary to cut (the October analysis and 2026-12-06 suggest the scheduling cluster). **No implementation in this plan** |
| 7 | **Permanent safeguards** | Never again learn about the ceiling from a refused deploy | Every `deploy.sh` run prints processed size and headroom; a test computes the local estimate and fails CI above the threshold in §4; budget policy written into CLAUDE.md / the deploy README |
| 8 | **Validation** | Prove it in both environments | Full suite green; deploy dev; smoke-test every route family (bootstrap read unauthenticated, an authorized read, checkout, upsell, webhook, a sweep); deployed env + IAM + API methods match the analysis; prod via audited changeset (`--no-execute-changeset`, every Remove/Replace read); re-run the deployed-config check on prod |

**Order and increments:** each phase lands in small deployable steps, every deploy strictly smaller, the
suite green throughout. Phase 1 precedes 2 and 3 for the October reason: **a missing env var or grant is a
runtime failure, not a deploy failure**, so the guard exists before the change it guards.

## 4. Permanent rules (the part that keeps it fixed)

- **Environment variables:** a new variable is declared on the functions that read it, never in `Globals`
  unless it's genuinely universal and its reason is written beside it. The guard fails both ways: missing
  where read, present where not read.
- **IAM:** a grant needed by more than a handful of functions uses a shared managed policy. New grants
  follow the established patterns, and the effective-permission diff runs in tests.
- **API routes:** growth is measured; each new route's transformed cost is visible in the deploy report.
- **Tests verify their premises:** every guard asserts its inputs are non-empty and of the expected
  shape, so a parse that silently empties can't turn a guard green (this happened twice in October).
- **Deployment:** every deploy reports processed size and remaining capacity.

**Budget policy** (internal thresholds, measured with default separators; AWS's limit is 1,000,000):

| Transformed size | Policy |
|---|---|
| < 750,000 | normal development |
| 750,000 – 850,000 | monitor growth; the deploy report flags it |
| 850,000 – 900,000 | mandatory capacity review before adding infrastructure |
| > 900,000 | **block** further growth without an approved remediation plan (the CI test fails) |

## 5. Why now

Junior Bay hasn't launched; every transaction so far is a test. Changes touching 81 functions' env and IAM
can be validated end to end without risking a merchant. After launch, the same change carries real
consequence. The debt is cheapest to pay now.

## 6. Two problems, kept distinct

1. **Infrastructure inefficiency:** SAM generates thousands of redundant declarations. Fixed by Phases 1–5.
2. **Architectural capacity:** even a perfectly optimized template has a ceiling. Addressed by Phase 6 as a
   documented strategy and trigger, not an immediate migration.

## 7. Sequencing

Finish, validate and close this plan, **then** resume receipts. Receipts become the first feature built
under the new standards: scoped variables, shared policies, a measured cost in the deploy report.

## 8. DONE means all of these

- [ ] Every known source of infrastructure duplication has been investigated (all five in §2).
- [ ] All justified optimizations have been implemented.
- [ ] Any remaining inefficiencies have documented reasons for retention.
- [ ] Dependency and security guards have been independently validated.
- [ ] Permanent transform budget safeguards are operational.
- [ ] A long-term infrastructure capacity strategy is documented.
- [ ] Dev and production deployments are verified.
- [ ] No known capacity-related technical debt remains without an explicit justification.

---

# History: October 2026 (Phases 1–2)

## The stack WAS 99.4% of the way to CloudFormation's ceiling — Phase 1 + 2 DONE 2026-10-11

```
                        before        after
transformed          993,953      861,615 bytes
headroom               6,047      138,385 bytes   (23x)
used                   99.4%        86.2%
```

**Phase 1** built the reach analysis (`tests/envreach.py`) and its guard (`tests/test_env_var_grants.py`)
before changing anything, because a missing env var is a runtime failure. **Phase 2** moved all 42 table
names out of `Globals` onto the functions that reach them. Both deployed to dev; **prod not yet**.

Four things the plan did not predict:

1. **The estimate of "median 2 table vars" was too optimistic and the first honest run said median 53** —
   because `repositories/documents.py` reads 39 table names, one inside each factory, and 72 modules
   import it. Attributing a factory's variables to its *callers* fixed it. The plan had already recorded
   this exact error against an earlier estimate; it is easy to make twice.
2. **One diagnostic endpoint set the floor for the whole stack.** `runtime_manifest` names every table,
   bucket and distribution and lived in `stripe_link/common.py`, which every handler imports.
   `handlers/manifest.py` was its only caller, always. Moving it took the median reach from 37 to 8 and
   the projected saving from ~195KB to ~312KB.
3. **Two sibling guards silently lost their input.** `test_table_grants.py` and `test_app_config_grants.py`
   both built their table map from `Globals`; the moment the names left, the maps emptied and the IAM
   checks had nothing to check. Both now read the whole template, and their premise tests assert the
   inverse — that no table name has crept *back* into `Globals`.
4. **The new guard was failing open.** `available` was every name declared anywhere in the template, so a
   variable set on one function counted as available to all 74. It reported nothing while six
   page-serving functions were genuinely short of `FONTS_BUCKET` — found by comparing the *deployed*
   Lambdas against the analysis, a check that does not share the guard's blind spot. Fixed, after which
   it names exactly those six.

**What it unblocked immediately:** the Cognito authorizer, refused by CloudFormation that same morning
and deployed to dev that afternoon (`plans/API_AUTHENTICATION.md`).

**What remains, if ever needed:** the other 42 non-table variables are still global, worth a further
~156KB. The plan's caution about them stands — they are read by name deep in domain modules — and at
138KB of headroom there is no reason to take that risk yet.

---

## Original analysis (2026-10-09)



**Status: NOT BUILT. Measured 2026-10-09.** Supersedes the guesses in
`plans/SHIPPING_BEYOND_THE_FIRST_SALE.md` ("derived table names ~146KB, collapsed IAM ~100KB"), which
were estimates. These are measurements.

## The number

```
TRANSFORMED template   993,953 bytes
limit                1,000,000 bytes
headroom                 6,047 bytes   (99.4% used)
```

Read it from the deployed stack, not from `template.yaml`:

```
aws cloudformation get-template --stack-name jb-stripe-link-stack-dev --template-stage Processed
```

The source template is 218KB. **The transform is 4.5× that**, which is why reading the source tells you
nothing about the budget and why every estimate before this one was wrong.

A new route was refused on 2026-10-05. One was accepted on 2026-10-09 (`POST /orders/{order_id}/refund`),
because the webhook IAM consolidation and the dropped `OrdersTable.CreatedAtIndex` bought room in
between. **Roughly one more route fits. Not two.**

## Where the bytes are

| resource | count | bytes | share |
|---|---|---|---|
| `Lambda::Function` | 74 | 415,478 | **42%** |
| `IAM::Role` | 74 | 206,162 | 21% |
| `ApiGateway::RestApi` | 1 | 202,238 | 20% |
| `Lambda::Permission` | 219 | 77,481 | 8% |
| `DynamoDB::Table` | 46 | 31,476 | **3%** |

### Tables are not the problem, and never were

**All 46 tables are 3% of the template.** Deleting every one would buy 31KB — a fifth of what a single
real fix buys — and they are all read by live code. The phrase "slim table names" in the older plan
invited the wrong conclusion twice; deleting tables from AWS buys *nothing at all*, since the limit is on
template text.

### Dead functions are not the problem either

14 of 72 functions had zero invocations in 30 days. But they are `registration-api`, `booking-api`,
`custom-domains-api`, `reviews-public`, `support-contact`, `routes-resolve` and similar — **features
nobody has used yet on a pre-launch stack**, plus `delete-test-data`, which is dev-only by design.
Deleting them means deleting the product. At ~9KB each (function + role + permissions), even the
genuinely droppable ones total 20–30KB.

## The actual problem: 84 environment variables on every function

```
Globals:
  Function:
    Environment:
      Variables:      # 84 of them
```

Every one of the 74 functions carries all 84 — **4,887 bytes each, 362,538 bytes in total, 36% of the
entire template.** `jb-support-contact` is carrying the names of all 46 tables and every config value it
will never read.

What the 84 are: 42 table names, 20 other config, 10 urls/hosts, 7 secrets/arns, 5 buckets. ~58 bytes each.

### What each function actually needs

Measured by following the repository factories each handler calls, transitively through the domain
modules it imports:

```
TABLE env vars per handler — median 2, max 22 (stripe_webhook), min 0
heaviest: stripe_webhook 22, page_publish 14, checkout 12, ai_generate 10
```

Assuming ~40% of the non-table config is also needed, that is **~22 variables per function instead of 84**:

```
estimated saving   ~267,000 bytes  (27% of the template)
template becomes   ~727,000 bytes
headroom becomes   ~273,000 bytes   (from 6,047)
```

**Two earlier estimates in this analysis were wrong and are recorded so nobody repeats them:** counting
only `os.environ.get` calls in the handler file gives a median of 1 and wildly overstates the win, because
handlers reach env vars through imports. Counting every factory *named* in an imported module gives a
median of 39 and understates it, because `documents.py` DEFINES all 53 factories — importing it is not
calling them. The defining module has to be excluded from the walk.

## Why this is tractable

**The analysis already exists.** `tests/test_table_grants.py` computes which handler reaches which table,
transitively through domain modules and repository factories, and fails the build when a grant is
missing. It found exactly what `OrdersFunction` needed within minutes of the refund route being added.
The same walk generates the per-function env list, and the same test shape guards it.

**It is incremental.** One function at a time; every deploy strictly smaller; the suite green throughout.
No big-bang, and it can stop at any point having banked the savings so far.

**The order is obvious.** The heaviest functions are also the ones whose needs are best understood:
`stripe_webhook`, `page_publish`, `checkout`, `ai_generate`. Converting the ten largest first should bank
over 100KB.

## The risk, stated plainly

**A missing env var is a RUNTIME failure, not a deploy failure.** A function that loses
`PUBLIC_CHECKOUT_BASE_URL` deploys perfectly and breaks the first buyer who reaches it.

This is the same class of defect as everything found on 2026-10-07/08, and the mitigation is the same:
extend `test_table_grants.py` to env vars BEFORE converting anything, so the guard exists before the
change it guards. A conversion that outruns its test is how this becomes an outage.

Non-table config (`PUBLIC_CHECKOUT_BASE_URL`, `PAGES_DISTRIBUTION_DOMAIN`, the Stripe client ids) needs
the same treatment and is harder to attribute statically — it is read by name deep in domain modules. The
honest approach for those is to keep them in `Globals` at first and convert only the 42 table names,
which alone is the bulk of the win.

## Phasing

1. **Extend the grant test to env vars.** No template change. The test must be able to say, for every
   function, the exact set it reaches — and fail when the template gives it fewer.
2. **Move the 42 table names out of `Globals`**, per function, heaviest first. Measure the transformed
   size after each deploy; stop early if the numbers disappoint.
3. **Reassess.** If step 2 lands near its estimate, the ceiling stops being a design constraint and the
   remaining items (non-table config, the 219 permissions, the 202KB RestApi body) can wait.

## It now blocks the API authorizer, which is a security boundary

**Measured 2026-10-11.** `plans/API_AUTHENTICATION.md` Phase 2 was attempted in full and CloudFormation
refused the changeset: `Transform AWS::Serverless-2016-10-31 returned fragment exceeding 1000000 bytes`.
The authorizer adds +3,623 source bytes (60 public routes each gaining `Auth: Authorizer: NONE`), ~16,300
transformed, against 6,047 of headroom.

That plan's assumption — "it costs no CloudFormation resources (it is method properties, not new
resources)" — is true and measures the wrong thing. The ceiling is on template TEXT, and 60 methods each
gaining a `security` entry in the RestApi swagger body is text.

**This moves the env-var work from cleanup to prerequisite.** Until it lands, `api_auth.py` keeps
reporting `"enforced": false` and a caller who knows a `tenant_id` is that tenant.

## What this unblocks

Every integration currently queued behind "no new routes": the CJ Dropshipping webhook
(`plans/TEXTABLE_VOUCHER.md` has no such need, but `plans/MCP_SERVER.md` and any supplier callback do),
`/shipping/bump-postage` as a real endpoint rather than a body key on `rate-preview`, and the next
twenty features that each want one route.
