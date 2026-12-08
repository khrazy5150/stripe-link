# Infrastructure capacity: eliminate template duplication, fit both CloudFormation limits, and keep it that way

**Status: COMPLETE 2026-12-08 (REVISION 3, APPROVED 2026-12-06). Phases 0–2 DONE 2026-12-06 (results in §2a, §2b, §2c), dev + prod; the 17 missing grants FIXED dev + prod; Phase 3 DONE 2026-12-07 (§2d); Phase 4 DONE 2026-12-07 (§2e: 174 CORS mocks → 10, −145 KB, bytes NORMAL); Phase 5 DONE 2026-12-07 dev + prod (§2f: 230 route permissions → 107, −123 resources, BOTH limits NORMAL); Phase 6 DONE 2026-12-07 dev + prod (§2g: the 47 tables imported into a separate data stack, app 367 → 320 resources, NORMAL after the forecast); Phase 7 DONE 2026-12-07 (§2h: every deploy measures its changeset and refuses growth at Block; CI measures every push); Phase 8 DONE 2026-12-08 (§2i: validated dev + prod). **PLAN COMPLETE; receipts may resume (§7).**
Phases 1–2 of the October plan shipped (dev 2026-10-11; in prod by the 2026-12-06 deploys). The October plan
stopped once there was enough headroom, and by 2026-12-06 that headroom was gone again and a deploy was refused.
Revision 3 makes the **resource count** a first-class constraint alongside template size. It also allows
Phase 6 to implement structural partitioning, extends every safeguard to both limits, and adds negative tests,
IAM quota checks and a capacity forecast. **Receipts (`plans/CUSTOMER_RECEIPTS.md`) stay paused until this plan
is DONE (§8).**

## 1. Objective

> **Eliminate avoidable duplication in the transformed CloudFormation template, establish efficient
> infrastructure generation standards, and implement automated safeguards that prevent the problem from
> recurring.**

The stack is constrained by **two independent limits**, and the plan treats both as first-class:

| Limit (per stack, AWS, **not adjustable**) | Today | Headroom |
|---|---|---|
| Transformed template size: 1,000,000 bytes | 992,243 | **7,757 (0.8%)** |
| Template resources: 500 | 490 | **10 (2%)** |

A fix that clears one limit and leaves the other at the ceiling is the partial solution this plan exists to
avoid. **The goal is not that the next deploy succeeds.** The goal is an infrastructure architecture that
doesn't keep interrupting feature development: adequate measured headroom on both limits for receipts *and*
for the foreseeable planned features (§4, capacity forecast).

Recovered bytes and resources are **measured outcomes, not the completion criterion**. If Phase 2 alone
recovers 300 KB, Phases 3–8 still run. **Recovering enough headroom for receipts is not grounds for ending
early.**

Investigation phases don't mandate changes. If a configuration is already optimal, the phase documents why
and closes. **No byte or resource is saved at the cost of security, least privilege, tenant isolation or
maintainability.**

## 2. Baseline (measured 2026-12-06, deployed stacks, BEFORE Phase 2; the after is §2c)

`aws cloudformation get-template --stack-name jb-stripe-link-stack-<env> --template-stage Processed`, and
`aws service-quotas list-aws-default-service-quotas --service-code cloudformation` for the limits.

| | dev | prod |
|---|---|---|
| **AWS's byte count** (default-separator processed template + 115, proven in §2a) | **992,358** | **992,358** |
| Processed template, default separators, as `get-template` returns it | 992,243 | 992,243 |
| Same, compact separators (not what AWS counts) | 944,475 | 944,475 |
| Headroom to 1,000,000 bytes | **7,642 (0.76%)** | 7,642 |
| Resources declared in the processed template | **490** | **490** |
| Resources actually created (`list-stack-resources`) | 486 | 490 |
| Headroom to 500 resources (counting declared, the stricter reading) | **10 (2%)** | 10 |

Dev and prod are byte-identical because the processed template is the SAM output **before** conditions are
evaluated. 12 resources carry a `Condition`, which is why dev creates 4 fewer than it declares. **AWS
enforces the declared count** (proven in §2a).

**How CloudFormation counts bytes.** The working hypothesis from the 2026-12-06 refusal (default
separators) was **close but not exact**. §2a pins it to the byte: AWS's count is the default-separator
length **plus 115**.

### Where the bytes and the resources are

| Source | Bytes (compact) | Resources | First observation (to investigate, not conclude) |
|---|---|---|---|
| `Lambda::Permission` | 79,581 | **237 (48%)** | one per route event; 80 functions, e.g. Sites 19, Shipping 13, Services 11 |
| `Lambda::Function` | 317,875 | 81 | ~3 KB of every function is **43 `Globals` variables**; reach analysis says only **14%** of the 3,483 copies are read |
| `IAM::Role` | 240,556 | 81 | each SAM policy template expands to its own ~500 B statement, per table, per function |
| `DynamoDB::Table` | (in "other") | 47 | table-per-entity by design; every new entity adds one |
| `ApiGateway::RestApi` | 214,549 | 1 | 174 paths / 404 methods; **every path carries its own CORS `OPTIONS` mock** (174); integrations 128 KB. Large in bytes, **one** resource |
| Everything else | ~71,000 | 43 | CloudFront, buckets, rules, DNS, domain mappings |

### Which lever moves which limit

| Lever | Bytes | Resources | Separate services? |
|---|---|---|---|
| Env-var scoping (Phase 2) | **↓ large** | **0** | no |
| Shared managed IAM policies (Phase 3) | ↓ | **+1 per policy** | no |
| Shared roles for *identical* grant sets (Phase 3) | ↓ | −1 per role merged | no |
| CORS / route-definition consolidation (Phase 4) | ↓ | 0 (all inside the one `RestApi`) | no |
| Permission consolidation (Phase 5) | ↓ ~50 KB | **up to −157** (237 → 80) | no |
| Nested stacks (Phase 6) | ↓ per template | ↓ parent | no |
| Independent service stacks (Phase 6) | ↓ | ↓ | yes |

**What this shows:** Phases 2 and 4 together could recover hundreds of KB and **zero resources**. Phase 3 can
move the count either way. The only large resource lever short of restructuring is Phase 5, and Phase 5's
default is to **retain** today's precise permissions. **If Phase 5 retains, resource headroom can only come
from Phase 6.** That is why Phase 6 is no longer study-only.

**Measured unit cost of growth** (§2a): a typical feature, meaning one function with four routes and one
table, costs **7 resources and ~14,400 bytes**. At 10 resources of headroom, **the stack can absorb about one
more feature.**

## 2a. Phase 0 results (2026-12-06)

All probes were changesets on the dev stack, **created and deleted, never executed**. The stack's status
and resources were unchanged and no changesets were left behind. The probe padded one resource's
`Metadata` (or added no-op `WaitConditionHandle`s) on top of the deployed template.

**Bytes: exact rule, found by bisection.** Sizes are `len(json.dumps(processed))`, default separators:

| Probe size | Result |
|---|---|
| 993,000 … 999,800 (10 probes) | accepted |
| 999,810 … 999,880 (8 probes) | accepted |
| **999,885** | **accepted** |
| **999,886** | **refused**: "Transform AWS::Serverless-2016-10-31 returned fragment exceeding 1000000 bytes" |
| 999,887 … 999,900, 1,000,100 | refused |

So **AWS's count = default-separator length + 115**, exactly. The 115 bytes are something AWS counts that
`get-template` doesn't return; it is a measured constant, re-checked by `--calibrate`. The changeset's own
processed template for the 999,800 probe measured exactly 999,800, so the measure itself is the right one.
The 2026-12-06 refusal (~1,000,217 + 115) is consistent with it. Compact JSON is off by ~48 KB and is not used.

**Resources: the declared count is enforced.** A template declaring 501 resources, of which only 497 would
have been created in dev (4 conditioned off), was refused: "Template format error: Number of resources,
501, is greater than maximum allowed, 500".

**Local estimate.** `scripts/capacity_report.py --calibrate` runs a local transform (samtranslator 1.94.0,
bundled with SAM CLI 1.132.0) of the deployed template. Against AWS's own result it is **+80 bytes
(+0.008%)**, with resources identical, in both dev and prod. All 80 bytes are non-ASCII characters: AWS
stores each as `?` (1 byte), while JSON writes `\u2014` (6), so the estimate errs high, the safe direction.
From source (`--local`), `sam build`'s `Metadata.SamResourceId` stamp (~8.5 KB over 161 resources) is
reproduced, and HEAD measures deployed +80 bytes. **Calibration target (0.5%) met with 60× margin.**

**`scripts/capacity_report.py`** reports both limits and the §4 status from the deployed stack, a proposed
changeset (`--changeset`) or a local transform (`--local`, labelled *estimated*). It refuses to report an
empty template as healthy, and `--fail-on block|review` sets the exit code for CI (Phase 7). The `--changeset`
path uses the same measurement the probes used; its first real use is Phase 7's deploy wiring.

**Measured unit costs** (AWS's count, dev processed template):

| Unit | Bytes | Resources |
|---|---|---|
| Lambda function | 4,155 mean, **of which env block 3,409 (82%)** | 1 |
| IAM role | 3,137 mean (2,206 median) | 1 |
| Lambda permission | 405 | 1 |
| Route on a new path (method 262 + CORS `OPTIONS` mock 885 + permission + key) | ~1,580 | 1 |
| Route on an existing path | ~670 | 1 |
| DynamoDB table | 785 | 1 |

Two figures sharpen Phases 2 and 4. **Env blocks total 276 KB** across 81 functions. **The 174 CORS
`OPTIONS` mocks total 154 KB, 68% of the 225 KB API definition**, versus 230 real methods averaging 262 bytes.

**IAM quotas (Service Quotas + `get-account-summary`, for Phase 3):** managed policies per role **20**
(adjustable; it was 10 in older defaults); managed policy length 6,144 (fixed); role trust policy 2,048;
roles per account 1,000 (277 used); customer managed policies per account 1,500 (21 used). The inline policy
limit per role (10,240) is not in Service Quotas and is fixed.

**Capacity forecast:** `plans/CAPACITY_FORECAST.md`. Today plus planned additions comes to ~532 resources
and ~1,055,000 bytes (upper estimates). Reaching Normal after the forecast means removing **~157 resources**
and **~305 KB**. Resources are the harder of the two: the only non-structural lever of that size is Phase 5,
which retains by default.

## 2b. Phase 1 results (2026-12-06)

**Guards, each a pure function proven to fail** (`tests/capacity_guards.py`, `tests/test_capacity_guards.py`):

| Guard | Model | Directions |
|---|---|---|
| Env vars | `envreach` (module reach, deliberately over-approximating: a spare variable costs bytes) | **missing** (reachable, not given), **unread** (own block declares, cannot reach), **orphaned** (read in `src/`, declared nowhere, not in `OPTIONAL_ENV`), Globals not universal |
| Table grants | `callreach` (**new**: a call graph from each template `Handler:` entry point; a spare grant is a least-privilege regression, so module reach is the wrong model for IAM) | **missing** and **excess** |
| Runtime witness | `envwatch` (**new**, always on in the suite): records every `os.environ` read with the handler and entry point on the stack | reads the analysis misses, reads the call graph misses, undeclared, ungranted |
| Deployed config | `scripts/deployed_config_check.py`: each live Lambda's env names and its role's table ARNs | drift vs template; missing/excess vs analysis |

**Negative tests (all fail as required):** remove a required variable; add an unread variable; remove a
variable from *every* function; remove a required grant; add an ungranted table; attach an unneeded managed
policy; empty or partial analysis input (env and call graph); a handler missing from the analysis; an empty
template; a fabricated unaccounted runtime read. A synthetic source tree proves attribution through a
shared helper, a module-import-time read, and a factory that calls a factory.

**What the mutation tests found in the guards themselves.** The "remove from every function" mutation showed
the missing-variable guard goes **silent** when a variable is declared nowhere, because every check intersects
with declared names. That is exactly the botched Phase 2 move it exists to catch. Fixed with the `orphaned`
check plus `OPTIONAL_ENV` (21 names the template deliberately omits, each with a reason and re-checked).

**Defects found in the analysis.** `envreach` credited a factory-calls-factory inside `repositories/documents.py`
to the whole module, so ~72 importers appeared to reach `TenantProfilesTable`. Fixed: factory calls are now
attributed to the outer factory. This removed 28 phantom grant findings and exposed 28 unread declarations.

**Independent validation.**
- **Runtime:** 269 distinct reads, 207 under a known entry point across 51 of 81 functions. **0** reads the
  module analysis misses and **0** the call graph misses. Suite overhead is +8%.
- **Call graph blind spot measured:** unresolved `obj.method()` calls are its only under-approximation, and
  **no project class method reaches a table**, so it cannot hide a table read.
- **Deployed (dev and prod):** 81 functions each, **zero drift** in env names and in role table grants versus
  the template.

**Defects found in the template, all explained, recorded as shrink-only baselines in `capacity_guards.py`:**

| Finding | Count | Cause | Disposition |
|---|---|---|---|
| **Missing table grants** | **17 → 0** | Reads inside best-effort `except`, so AWS answers AccessDenied and the code silently does the wrong thing. **Sabbath gate** (`PlatformConfigTable`; Checkout, CartCheckout, Upsell, Booking): fails open, so **checkout sells while a store is closed for the Sabbath**. **Mailer tier check** (`TenantProfilesTable`; Events, Orders, Shipping, SupportContact): a paid tenant's email gets the free platform signature. **Sending identity / owner lookups** (`Sites`/`Pages`/`UserProfilesTable`; Booking, Upsell, Checkout, CartCheckout, PagePublish, SupportContact): business name or owner branding dropped. 8 of the 17 are also observed at runtime by `envwatch` | **FIXED 2026-12-06, dev + prod** (§2c), right after Phase 2 freed the room: as inline grants they cost 9,093 bytes against the 7,642 of headroom there was before |
| Excess table grants | 26 | Granted from module-level reasoning; no call path reaches them (e.g. `AppConfigReadPolicy` on functions that never read app_config; Calendar's 5 revocation-email grants, whose path actually runs in Booking) | Phase 3, each re-verified against the deployed role first |
| Unread own declarations | 31 | 28 × `TENANT_PROFILES_TABLE` (the analysis defect above); the custom-domain resolver's 3 leftovers from before it stopped importing the publish pipeline (2026-10-25) | **Done** (Phase 2): 0 |
| Globals carried by non-readers | 43 | Every remaining `Globals` variable; none is universal | **Done** (Phase 2): no `Globals` environment at all |
| `ManifestFunction` | 1 | names every table for the diagnostics endpoint, reads none | permanent exemption, re-checked by a test |

**Superseded and removed:** the per-module table-grant check in `test_table_grants.py`, which missed the Sabbath
read because the reader lives outside `domain/`, its hand-kept exemption list, and the duplicate env guard in
`test_env_var_grants.py`. One implementation each now.

## 2c. Phase 2 results (2026-12-06)

**One catalog, generated blocks.** Every variable is defined once in `template-env.yaml` (its value and why it
exists, 103 entries); `scripts/scope_env_vars.py` writes each function's `Environment.Variables` from it,
giving a function exactly `envreach.required(...)` -- its module reach -- and nothing else. `Globals` carries
no environment. `test_capacity_guards.py` fails if `template.yaml` is not what the generator would write, if
a catalog entry is unused, or if the template text parser disagrees with SAM's own processed template (it
did, once: multi-line values inside a function block produced ~150 phantom "missing" variables, which is why
that comparison exists).

**Proven on the processed template before deploying:** 989 (function, variable) pairs kept with identical
values, 3,032 removed, **none gained**, no resource other than the 81 functions changed.

| | before | after Phase 2 | after the 17 grants |
|---|---|---|---|
| AWS's byte count (dev = prod) | 992,358 | **770,923** (−221,435) | **780,016** (+9,093) |
| Byte headroom | 7,642 | 229,077 | **219,984 (22%)** |
| Resources declared | 490 | 490 | **490** (unchanged, as predicted) |
| Status | BLOCK | BLOCK (bytes MONITOR, resources BLOCK) | **BLOCK (bytes MONITOR, resources BLOCK)** |

**The 17 missing grants**, all read-only `DynamoDBReadPolicy`, inline (no resources), each with its reason in
the template. `KNOWN_MISSING_GRANTS` is empty and the comment beside it says never to add to it. The Sabbath
spot-check is now a regression test: all four gated sellers both reach and hold `PlatformConfigTable`.

**Validation.** Full suite: 9,973 passed (the one known video-gallery failure deselected); the runtime witness
saw 207 entry reads across 51 functions with **0 undeclared, 0 ungranted** (8 known-ungranted before).
Deployed both stacks via audited changesets (dev: 97 then 19 changes; prod: 106; **no Add, Remove or
Replace**; the only static changes were the 81 function environments and then the 9 role policies, the rest
dynamic `GetAtt ...Arn` re-evaluations). `deployed_config_check.py`, dev and prod, 81 functions each: **env
drift 0, env missing 0, grant drift 0, grant missing 0**, 26 known excess (Phase 3). IAM's policy simulator
allows `dynamodb:GetItem` on the Sabbath table for all four sellers in dev. Prod logs after the deploy: no
`KeyError`, `AccessDenied`, import error or timeout in any function that ran.

**Resources are now the binding limit**, exactly as §2a forecast: bytes are MONITOR at 78%, resources BLOCK at
98%. Phase 2 cannot move resources. Phase 5 (permission consolidation) is the only non-structural lever large
enough, so Phase 6 remains likely.

## 2d. Phase 3 results so far (2026-12-07)

**Step 1, the guard beyond DynamoDB.** `callreach` records an `@service` marker for every `boto3.client` /
`boto3.resource` / `SigV4Auth` it reaches; `capacity_guards.service_findings` pairs it with the resource env
var reached (`*_BUCKET` s3, `*_SECRET_NAME` ssm, `*_KMS_KEY_ID` kms, ...) and reports **missing / excess /
overbroad** per `(function, service, resource)`. Found: 0 missing, 12 excess, 21 overbroad.

**Evidence before tightening: 90 days of CloudTrail, both stacks** (`deployed_config_check.py --cloudtrail 90`;
prod 375,591 events, dev 440,134). Every SSM parameter and customer-managed KMS key any function used is one
the analysis predicts. What the run reported, and what each was:

| Reported | Was | Now |
|---|---|---|
| ~150 "unpredicted" KMS uses per stack | the AWS-managed `aws/lambda`, `aws/dynamodb`, `aws/secretsmanager` keys, authorised by key policy via the service, not by the role | the checker skips AWS-managed keys |
| 9–12 reads of `stripe-cart/<env>/platform/stripe` | the legacy secret, last read 2026-11-09 | history |
| StripeWebhook AccessDenied ×3,854 prod / ×6,221 dev | the 2026-11-03 platform-secret deletion, fixed | history |
| Coupons AccessDenied ×1 dev | 2026-09-23, one call | history |

The checker now stamps each finding with its count and last-seen date; only those seen in the last 14 days
are UNEXPLAINED. A 1-day prod pass after the change: UNEXPLAINED none.

**Not a grant problem, found on the way:** RemindersFunction reads `/jb/sms-origination/<env>` on every sweep
and it does not exist in either stack (`ParameterNotFound`, 8,252 reads in 90 days under Secrets Manager,
still today under SSM). `sms.py` then has no origination identity, so no SMS reminder can be sent. Unset
config, not a regression; left for a decision on SMS.

**Step 2, tightened (template):**

| Grant | Functions | Became |
|---|---|---|
| SSM `/jb/*/${Environment}` + `/${ProjectPrefix}-*-${Environment}` (the 2026-12-03 Secrets Manager move, converted mechanically; also matched the Cloudflare tokens and the image-service key) | CartCheckout, Checkout, Coupons, DeleteTestData, Invoices, PaymentMethods, ProductSync, PurchaseManage, Refunds, TipManage, Upsell | `/jb/platform-stripe/${Environment}` |
| SSM `/jb/<name>/*` (both environments: a dev function could read the prod secret) | Booking, Calendar, StripeWebhook (google-oauth); Reminders (sms-origination); Sites (debounce) | `/jb/<name>/${Environment}` |
| KMS `key/*` (with the `service: stripe-link` context condition, kept) | AiConfig, Orders, Shipping, StripeConnectCallback, StripeKeys | `StripeKeysEncryptionKey` |
| SES `*` | Calendar (the revocation email runs in Booking) | removed |
| DynamoDB read `AppConfigTable` / `UserProfilesTable` | CustomDomainsResolve / Pages: since Phase 2 neither function has the table's NAME, so the grant could not be used (Pages' owner-name read moved to PagePublish/PageRender, which hold both) | removed |

**Deployed dev + prod 2026-12-07** (dd0ca685). Prod changeset: 55 Modify, **no Add, Remove or Replace**; the
only static changes were the policies of exactly the 23 edited roles. IAM's policy simulator against the
deployed roles, both stacks, 34 cases each, 0 failures: every narrowed function is allowed its own parameter or
key and denied the sibling secret, the Cloudflare token and the other environment's parameter; Calendar is
denied SES. `deployed_config_check.py` both stacks: drift 0, missing 0, 24 known excess, UNEXPLAINED none.

`KNOWN_EXCESS_SERVICE_GRANTS` and `KNOWN_OVERBROAD_SERVICE_GRANTS` are empty; `KNOWN_EXCESS_GRANTS` 26 → 24.
Effect on the limits: −1.1 KB, ±0 resources (narrowing never removes a resource). Shared managed policies are
ruled out while resources bind: each adds one.

**Step 3, the 24 excess table grants (2026-12-07).** Each function still carries the table's name (module
reach says reachable, the call graph says not), and DynamoDB item reads are data events CloudTrail does not
show, so each was re-proven with the call graph's one blind spot CLOSED: every unresolved `obj.m()` edged to
every project function or method named m (a deliberate over-approximation). 23 stayed unreachable; the 24th
(Calendar -> SitesTable) reached only through `response.read()` in the Google Calendar HTTP client colliding
with `handlers.sabbath.read`, i.e. not a call. All 24 removed: 13 app_config (9 `- !Ref AppConfigReadPolicy`,
4 inline), Calendar's other 4 (the revocation email runs in Booking), the Downloads serve/upload Sites +
UserProfiles pairs (only LeadDownload mails), PlatformBillingWebhook Pages + Sites, Reminders TenantProfiles.
Several carried comments that were once true (Experiments' "site_serving_origin reaches platform_config" no
longer holds). `KNOWN_EXCESS_GRANTS` is empty. `tests/test_app_config_grants.py` is retired: it judged by
IMPORTS (the model §2b rejects for IAM) and so demanded 13 of these grants; the call-graph guard covers every
real app_config reader (19 functions, all granted, ManifestFunction exempt). Effect: −8.3 KB vs deployed,
±0 resources.

**Shared roles: measured, declined (user, 2026-12-07).** Grouping the 81 functions by their policy set
(statement order normalised) gives 74 distinct sets. Only 4 groups are identical: Health, Manifest,
OfferResolve, Geocode and SabbathClosed (logs only); Events + EventReminders; TenantAvatar + Registration;
ExperimentsView + ExperimentsResolve. **At most −7 resources** (490 → 483, still BLOCK), about one feature's
worth. The cost: a function's grants would live outside its own block, so `capacity_guards`,
`deployed_config_check` and the simulator would all need to resolve shared roles, and any one function's new
need splits the role back out (+1 again). Least privilege makes roles nearly unique, which is why the saving
is so small. Not worth it; the resource lever is Phase 5.

**PHASE 3 DONE 2026-12-07.** Every table, SSM, KMS and SES grant matches a call path; all service and table
baselines are empty; −10.9 KB, ±0 resources. Bytes 769,406 (MONITOR), resources 490 (BLOCK).

## 2e. Phase 4 results (2026-12-07)

**The 174 CORS mocks → 10.** SAM's `Cors:` wrote an identical 885-byte OPTIONS mock onto every path. Proven
first in a throwaway REST API (deleted): an OPTIONS on a path with no OPTIONS method of its own falls through
to a greedy `OPTIONS /{proxy+}` (explicit, parameterised and nested paths alike), every real method still
reaches its own integration, and an undefined method still 403s. So `Cors:` is gone and the RestApi's
`DefinitionBody` (with `MergeDefinitions: true`) holds ONE catch-all mock, byte-identical to SAM's.

**Two traps, both found before deploying:**

1. **`Method: ANY` paths.** ANY matches OPTIONS, so their preflight would reach the Lambda through Cognito
   and 401. The 9 ANY paths (8 Services, 1 AI video) keep their own mock.
2. **A SAM bug, still in samtranslator 1.118:** with `MergeDefinitions`, an ANY event is filed under the key
   `any`, not `x-amazon-apigateway-any-method`, and API Gateway **drops an `any` key without an error**
   (proven by importing one into a throwaway API: the path came out with no method). All 9 routes would
   have silently vanished. The 9 ANY integrations are therefore declared in the body by hand (one anchor
   per function); the events stay, so SAM still writes their invoke permissions. Every future is safe:
   if SAM is fixed its key wins with the same integration; if API Gateway ever honoured `any` it would be
   the same route twice; strict import would fail the deploy loudly.

`tests/test_api_cors_preflight.py` fails if `Cors:` returns, `MergeDefinitions` goes, the catch-all goes, an
ANY route lacks its mock or its hand-declared integration (with the event's own function and auth), the body
declares a non-ANY route, or the preflight headers drift from the gateway's 401 headers; each rule has a
mutation test, and the guard rejects the pre-change template on every rule. `test_cors_preflight.py` now
reads its header and method lists from the catch-all.

**Proof of no behaviour change (dev, before and after the deploy):** the live API's matrix from API Gateway
itself (path × method × auth type × authorizer × integration × integration-response headers, 404 methods
before): all **230 real methods identical**, 165 mocks gone, 1 catch-all added, the 10 kept mocks identical,
stage method settings (the `/report` throttle) and gateway responses identical. **340 live probes** (an
OPTIONS on every path, and an unauthenticated call on every Cognito-protected method, which the authorizer
answers before any Lambda): **0 differences** in status or any of the three CORS headers. Undefined methods
and paths answer exactly as prod's old API does.

**Measured where AWS enforces it:** 769,291 → **624,490 bytes (−145 KB)**, ±0 resources. Bytes are now
**NORMAL**; resources (490) still BLOCK.

**Prod (2026-12-07):** the audited changeset held 4 changes (RestApi body, Stage deployment id, the
Deployment Add/Remove SAM always makes). After execution the live matrix showed no non-OPTIONS method gone
or changed and only `OPTIONS /{proxy+}` new, the catch-all answered 200, and the 340 prod probes showed **0
differences**.

**Investigated and retained:** the other 80 KB of the body is 230 real methods at ~262 B each, SAM's minimum
(an empty `responses`, the auth, the integration URI); the URI repeats once per method by necessity. An
OpenAPI include (`AWS::Include` / `DefinitionUri`) moves bytes out of the source file, not out of the
processed template that AWS counts, so it buys nothing.

## 2f. Phase 5 results (2026-12-07)

**230 per-route permissions → 107. Resources 490 → 367, bytes 624,525 → 576,882: both limits NORMAL.**

**Why SAM could not do it.** A SAM `Api` event always writes its own `AWS::Lambda::Permission`
(samtranslator 1.118 `Api._get_permissions`, no opt-out). So routes are no longer events: each function
declares them as `Metadata: Routes` (`- GET /shipping`, `- POST /auth/refresh public`), beside the code
that serves them, and `scripts/render_routes.py` writes both what the events used to: each method into the
RestApi's DefinitionBody, exactly as SAM wrote it, and each function's invoke permissions. `--check` runs
in the suite, like the env-var catalog. `MergeDefinitions` went with the events (transform identical
without it), and with it the SAM `any`-key bug of Phase 4: the generator writes
`x-amazon-apigateway-any-method` itself.

**The equivalence rule, made precise.** SAM's permission for a route is `<api>/*/<METHOD><path>` with every
`{param}` as `*`, and in an ArnLike pattern `*` also matches `/`. So the old permissions were NOT exact:
18 cross-function matches already existed (Pages' `GET /pages/*` admits PostCheckout's
`GET /pages/{page_id}/post-checkout/next`; Services' ANY `/services/*` admits seven Booking routes). The
ceiling for each function is therefore what its own SAM-style patterns admit among the template's routes;
a consolidated pattern may admit nothing beyond it. A greedy set cover under that ceiling needs **107
patterns for 76 functions** (61 need one). One per function (76, −154) would have let functions be invoked
from other functions' routes and was declined; an IAM invoke role for API Gateway (−229) loses per-function
scoping entirely and was declined for the same reason.

**Guard (`tests/test_api_routes.py`), independent of the generator's own matching:** every route is in the
API with its own function and auth; every route is admitted by its function's permissions; no permission
admits a route beyond its function's ceiling; no SAM `Api` event exists. Each rule has a mutation test.
`tests/template_routes.py` is the one route parser; the seven tests that scraped `Path:`/`Method:` now use it.

**Proof (local transform):** all 240 methods of the processed API definition byte-identical; the only
removals were SAM's 9 `any` keys, which API Gateway was already dropping. Every other resource identical
apart from the added Metadata; the 7 schedule permissions untouched.

**Proof (dev, before and after the deploy):**

| Check | Result |
|---|---|
| Live resource policy of every function: which live API methods it admits (ArnLike) | **identical per function**, nothing gained or lost; 230 → 107 statements; every integrated method admitted by its own function |
| API matrix (path × method × auth × integration × headers), stage settings, gateway responses | 0 differences |
| 341 OPTIONS + unauthenticated probes | 0 differences |
| 137 `test-invoke-method` calls (all GET/ANY and public routes plus one route of each POST-only function: every function; placeholder ids, no identity, non-JSON body) | 0 differences, 0 permission refusals |
| 32 live public GETs on the real stage | 0 differences, no gateway 500 |

The changeset held nothing else: 76 functions (Metadata only), RestApi body, Deployment swap; the schedule
rules, their permissions and ProductsFunctionRole appeared only as CloudFormation's dynamic re-evaluation of
a modified function's `Arn` (policies identical, no replacement).

**Prod (2026-12-07):** the audited changeset had the same shape as dev's (231 removals read: the 230
per-route API permissions, no schedule permission among them, and the old Deployment). After execution:
per-function admitted methods identical (230 → 107 statements), API matrix, 341 probes, 137 test-invokes and
32 live public GETs all **0 differences**; deployed **576,882 bytes / 367 resources, NORMAL on both**.

**Cost of a route now:** 0 resources and ~260 bytes (its method), plus a permission only if no existing
pattern of its function already covers it within the ceiling.

## 2g. Phase 6 results (2026-12-07)

**The 47 tables now live in their own stack, `jb-stripe-link-data-<env>`, imported rather than recreated.
App stack 367 → 320 resources (bytes 576,882 → 615,935); data stack 47 resources and 47,566 bytes. Both
are NORMAL, and the app stays NORMAL after the forecast (`plans/CAPACITY_FORECAST.md`). Dev and prod.**

**Decision (with the user, 2026-12-07).** After Phase 5 the stack had 367 resources, and the forecast's
10–36 more would have taken it to 377–403, past the 375 Normal ceiling. So §3 required a split. Four
options were put to the user:

- a **separate data stack**: chosen;
- a **nested** data stack: one deploy, but table changes ride with every app deploy, and the migration
  needs an extra import;
- a **split by service domain**: several APIs under one custom domain, touching routing, auth, CORS and
  the dashboard's URLs;
- **accepting Monitor**.

The chosen boundary is stateful/stateless (option (c) in §3), which leaves the API, routes, authorizer
and CORS untouched. So the routing spikes for options (a) and (b) were not run. They stay the next
boundary if the app stack ever needs one (§4 trigger).

**Shape.**

- **The data template.** `template-data.yaml` is plain CloudFormation, with no Transform. It holds the
  tables verbatim, with their parameters (`Environment`, `ProjectPrefix`, `MoneyTableSuffix`). Each table
  exports its name as `${ProjectPrefix}-data-${Environment}:<LogicalId>`. There are two attribute
  exports: `:AppConfigTable:Arn` and `:PagesTable:StreamArn`.
- **How the app refers to a table.** `template.yaml` names a table only as
  `!ImportValue {Fn::Sub: "${ProjectPrefix}-data-${Environment}:OrdersTable"}`. An ARN uses the Sub-list
  form `!Sub ["…table/${OrdersTable}", {OrdersTable: !ImportValue …}]`. That is 878 references, and the
  env catalog uses the same form.
- **Deploy order.** `deploy.sh` deploys the data stack first, and the app's changeset cannot even be
  created until every export it imports exists.
  - The script never creates the data stack implicitly. A brand-new environment opts in with
    `DATA_STACK_CREATE=1`.
  - An audited run (`--no-execute-changeset`) stops after a data changeset. Its last line is
    `DEPLOY STOPPED … The app was NOT deployed`, not `DEPLOY OK`. Execute the data changeset, then run
    the script again for the app.
- **Protection.** Every table has `DeletionPolicy: Retain`, `UpdateReplacePolicy: Retain` and
  `DeletionProtectionEnabled: true` (commit 37e7567f, deployed before the move). Even deleting the data
  stack cannot take a table with it.

**CloudFormation facts the migration rests on.** Each was proven in a dev spike, or found on the way:

| Fact | Consequence |
|---|---|
| A resource owned by another stack cannot be imported | The app must release the tables first. |
| Retain, then removal from the template, gives `DELETE_SKIPPED` | The table keeps its TableId, stream and data. |
| An IMPORT changeset cannot add Outputs, nor set stack tags | The import is followed by a normal update that adds the exports and tags. |
| A template over 51,200 bytes cannot be sent inline | It must go by S3. `deploy.sh` passes `--s3-bucket` (the SAM-managed bucket). |
| CloudFormation rejects YAML anchors and aliases ("YAML aliases are not allowed"); SAM had been resolving them for the app | The three `Document*` anchors were expanded. The result parses identically, and `tests/test_data_stack.py` refuses an anchor. |
| A property rewritten to a different expression with the same resolved value is not touched at execution | This holds even when the changeset says `Replacement: True` (the stream EventSourceMapping kept its UUID). |
| An export in use cannot be deleted; the update rolls back | A table cannot be removed out from under the app. |

**Procedure, per environment.** Every changeset was created with `--no-execute-changeset`, read, then
executed.

1. **Release.** Deploy an *interim* app template: the final `template.yaml` with every import written out
   as the literal name or ARN it will resolve to. This is needed because no export exists yet.
   - Before deploying, the interim template, transformed locally with every reference resolved, was
     compared with the deployed one. It differed only in the RestApi Deployment hash.
   - Changeset: 47 table Removes, plus Modifies on 167 resources, each resolving to its deployed value.
   - Execution: **47 `DELETE_SKIPPED`, no other resource event.** The tables then belonged to no stack,
     with deletion protection on, confirmed for each table before execution.
2. **Import.** Create an IMPORT changeset for `jb-stripe-link-data-<env>`, using `template-data.yaml`
   without its Outputs, via S3. It showed **47 Import**, each logical id matched to its physical table.
   Result: `IMPORT_COMPLETE`.
3. **Exports.** Run `deploy.sh`'s data step, with the full template. The changeset was 47 Modify, tags
   only, no recreation. Result: 49 exports, drift **IN_SYNC**.
4. **Final app.** Run `deploy.sh`. The changeset held the same 167 Modifies as step 1, and no
   Add/Remove. CloudFormation **touched no resource**: the stack went from UPDATE_IN_PROGRESS to
   UPDATE_COMPLETE with no resource events.

**Proof.** Both environments were compared before step 1 and after step 4:

| Check | Dev | Prod |
|---|---|---|
| Every `jb-*-<env>` table (55, including the 8 outside this stack): TableId, creation time, stream ARN, GSI names, deletion protection | 0 differences | 0 differences |
| Every function's env (81) and role policy (81); the stream mapping's UUID, source and state | 0 differences | 0 differences |
| 137 `test-invoke-method` calls (every function) | 0 differences | 0 differences |
| 32 live public GETs (they read the tables) | 0 differences | 0 differences |
| `deployed_config_check.py` (reads table names from both stacks) | no unexplained findings | no unexplained findings |
| Capacity, app / data | 615,935 B, 320 res / 47,566 B, 47 res | same |

**Cost.** The app lost the 47 tables but grew 39 KB. Each of the 878 references is about 87 bytes longer
as an import than as a `!Ref`. A new table now costs:

- the app stack: 0 resources, and about 90 bytes per reference to it;
- the data stack: 1 resource and about 1 KB, including its export.

**Guards.**

- `tests/test_data_stack.py`, with mutation tests, checks that:
  - no table is in the app;
  - every table exports its name;
  - every import names a real export;
  - nothing references a table directly (no `!Ref`, `!GetAtt` or `${}`);
  - the data template has no Transform and no YAML anchor.
- `tests/template_tables.py` is the one place the import spelling is known. The capacity and grant guards
  ask it, not the template.
- `capacity_report.py --stack {app,data}` measures either stack. The deployed data stack's body is YAML,
  which the script now parses. Before, `--local` swallowed that parse error as "no baseline".

**Operating rules.**

- **Adding a table:** add it to `template-data.yaml` with its export, and reference it from the app only
  by import. The guard enforces this.
- **Removing a table:** first remove every app reference and deploy the app, then remove the table from
  the data stack. It stays retained and protected, so deleting the data itself is a deliberate manual
  step.
- **Never `sam deploy` the data template.** It is deployed by `aws cloudformation deploy`, through
  `deploy.sh`.

## 2h. Phase 7 results (2026-12-07)

**Neither ceiling can be met by surprise any more.** Every deploy measures the proposed deployment with
AWS's own figure, and CI measures every push. Both refuse at Block.

**`deploy.sh`.** The app changeset is now always created first, with `--no-execute-changeset`.

- **Report.** `capacity_report.py --changeset` reports it from the changeset's processed template, which
  is confirmed, not estimated.
- **Execute or stop.** The script then executes it and waits, printing the failed events if the update
  does not complete. An audited run (`DEPLOY_EXTRA_ARGS=--no-execute-changeset`) stops after the report,
  as before.
- **Refused changeset.** If the changeset cannot be created (the transform limit refuses it), the local
  estimate is printed, so the refusal comes with numbers.
- **Data stack.** It is plain CloudFormation, so its local measure is exact. It is reported before its own
  deploy.
- **Gate.** At **Block**, a deployment that grows either measure is refused, and its changeset is deleted.
  - One that shrinks still goes out, because the remediation has to be deployable.
  - `CAPACITY_OVERRIDE=1` is for growth an approved remediation plan allows.
  - If the report itself fails, the script refuses too: an unmeasured changeset is not executed.
- **Proven in dev** with two real deploys:
  - a temporary Output was added: confirmed +130 bytes, executed, UPDATE_COMPLETE;
  - then removed: −130 bytes, executed, UPDATE_COMPLETE.
  - An audited prod run also went through the new flow (no changes on either stack).

**CI (`.github/workflows/capacity.yml`), on every push to main and every pull request.**

- **Budget.** The local estimate of both stacks fails at Block. Bytes are judged at
  `estimate × 1.005`, the calibration margin.
- **Guards.** The template guards run too:
  - capacity guards, with their Phase 1 negative tests;
  - routes, CORS, the auth table;
  - the data-stack split, backups, GSI keys and env grants.
- **No AWS credentials and no SAM CLI:** `aws-sam-translator==1.94.0` + PyYAML, pinned to the calibrated
  version.
- **First runs.**
  - The first run failed: samtranslator resolves `AWS::Region` even with no credentials, and my local dry
    run had inherited a region from the shell. The job now sets `us-west-2`, the deployed region, so ARN
    lengths match the calibration.
  - It is green since: app 616,015 B / 320 res and data 47,566 B / 47 res, the same figures as local;
    149 guard tests passed.

**`capacity_report.py` fixes made on the way:**

- **Margin.** A local estimate carries the 0.5% margin in its status (`judged_bytes`), and the report
  prints the judged figure beside the estimate.
- **Missing stack only.** A deployed baseline is "absent" only when the stack does not exist. Any other
  failure raises instead of becoming "no baseline", which is how Phase 6's YAML-parse bug hid.
  `--no-baseline` is the explicit opt-out for CI.
- **Data-stack overstatement.** The local transform stamped `sam build`'s `SamResourceId` onto the data
  stack too, overstating it by 2,363 bytes. Now only a template with a Transform is stamped, and the data
  estimate matches the deployed stack to the byte.
- **Gate tests.** `fails()` / `grows()` are unit-tested: growth at Block fails, shrinking is allowed, a
  missing baseline counts as growth, and `--fail-on` ignores the baseline.

**Policy written down:** CLAUDE.md ("Infrastructure capacity budget") and `deploy/README.md`, which is new.

## 2i. Phase 8 results: validation (2026-12-08 UTC)

**The plan is DONE (§8).** Both stacks are NORMAL in both environments:

| | Bytes | Resources |
|---|---|---|
| App stack | 615,935 | 320 |
| Data stack | 47,566 | 47 |

The full suite is green: 10,016 passed. The one test deselected is the known video-gallery failure.

**Real traffic, every function, dev and prod.** The window ran from the Phase 5 cutover to validation,
about 3h45m, and was compared with an equal window before it.

- **Lambda metrics:** 0 errors and 0 throttles, before and after.
  - Dev: 882 → 1,059 invocations. Prod: 783 → 751.
  - 80 of 81 functions were invoked in each environment, the probes included.
- **Logs.** A Logs Insights scan of all 81 log groups looked for tracebacks, AccessDenied, missing
  resources, KeyError, `[ERROR]` and timeouts. It found **0** in both environments.
  - The scan was proven able to find errors: over the 14 days before the cutover it found the Sabbath
    missing-grant read fixed in Phase 2, and a 2026-12-04 SES SendRawEmail denial in Leads. That denial
    predates the commit that granted SendRawEmail (92ca0b0a) by ten minutes and has not recurred.
- **Scheduled sweeps** (event reminders, reminders, cart recovery, review invites, the AI job reaper,
  fee reconciliation) ran on schedule, about 15 times each, with no errors. Invoked directly in dev,
  review-invites scanned 4 records through the imported table names.

**Smoke test per route family (dev, real gateway unless noted):**

| Family | Call | Result |
|---|---|---|
| Bootstrap read, unauthenticated | `GET /app-config/app_config`, no token | 200, config document |
| Authorizer | `GET /orders`, no token | 401 **with** `Access-Control-Allow-Origin` |
| Authorized read | the orders function, invoked with the claims the authorizer verifies | 200, **4 orders, matching a direct table count** (0 in test mode, also matching) |
| Checkout | `POST /checkout`, test mode, no buyer email | 303 to a Stripe **test** Checkout Session: tenant profile, billing standing, offer and product reads, KMS-decrypted keys, Stripe call |
| Upsell | `GET /upsell/session` and `POST /upsell/charge`, made-up ids | Stripe's own refusals (`No such checkout.session`, `No such customer`): reached Stripe with the tenant's keys, and could charge nothing |
| Webhook | `/webhook/stripe-preview`, unsigned, then signed with the dev test secret (unhandled event type) | 400 `invalid_signature`, then 200 accepted as `preview`/`test`, nothing persisted |
| Sweep | cart-recovery, review-invites and reminders, invoked | 200 each, with their summaries |

**Analysis vs deployed, dev and prod.**

- `deployed_config_check.py`: env drift, missing env, grant drift, missing grants and excess grants all
  **0**. UNEXPLAINED: none.
- `render_routes.py --check` and `scope_env_vars.py --check`: current.
- The API matrix and per-function invoke permissions were last proven identical after Phase 6. Phase 7
  changed no API.

**Prod.** Nothing was pending. The audited run (§2h) found no changes on either stack, and the checks
above were re-run on prod.

**Found, not capacity-related, left for follow-up:**

1. **`POST /webhook/stripe` (the "stable" endpoint) answers 500 "not configured" in both environments.**
   Neither secret has ever held a `stable` key; Stripe delivers to `/webhook/stripe-preview`. A 30-day
   log search found no caller except this validation, so it is a dead route. **Removed 2026-12-08**, dev + prod
   (route, method and permission; −310 bytes).
2. **A second Stripe endpoint delivers test-mode Connect events to the dev URL with a different signing
   secret.** 14 events on 2026-12-06/07 (a test purchase) were each rejected 3 times as
   `invalid_signature`. **Each was also delivered once with the right secret and processed** (its
   `silo_routing` line), so nothing was lost. This is the duplicate-signer pattern of 2026-10-12. Stripe
   may email "not responding" about, or disable, the stray endpoint. **Identified 2026-12-08** as the
   test-mode `we_1ThMzD…`; deleting it is the fix (docs/STRIPE_WEBHOOK_ENDPOINTS.md), and
   `scripts/stripe_webhook_check.py` now reports any such drift.

## 3. Phases

| # | Phase | Objective | Completion criteria |
|---|---|---|---|
| 0 | **Baseline & measurement** | Exact sizes and counts for dev and prod; reconcile the measurement; establish the forecast | **Bytes:** the default-separator rule is tested by a second data point (a deliberate oversize changeset in dev, refused and deleted, or the next real refusal). **Resources:** establish whether AWS enforces the declared or the created count (a dev changeset that declares 501 with one resource conditioned off, refused or accepted, then deleted). `scripts/capacity_report.py` reports both measures from three sources, each labelled: the **deployed** stack (confirmed), the **proposed** deployment's changeset (confirmed, before execute), and a **local** transform (estimated). The local estimate is calibrated against the deployed stack within 0.5%. Measured unit costs (function, role, route, permission, table). The **capacity forecast** (§4) is drafted |
| 1 | **Harden dependency analysis** | Env and IAM guards per function that fail CLOSED, proven by negative tests and an independent runtime check | `envreach` covers **every** env var, not only tables. Guards assert their own premises (non-empty inputs, expected counts) so they can't pass vacuously. **Negative (mutation) tests**, every one of which must make the guard fail or attribute correctly: remove a required variable → fails; add an unread variable → fails; remove a required IAM grant → fails; add an ungranted IAM grant → fails; empty the analysis input → fails; a variable read through a shared helper (e.g. `platform_config`) → attributed to every function that imports it; a variable read at module import time → attributed. **Independent of the analysis:** each function's existing handler tests run with `os.environ` limited to that function's *declared* set, so a variable the analysis wrongly dropped fails a real code path. Tests exercise the conditional paths that matter (checkout, upsell, webhook branches, sweeps), not just cold start. Plus the October check: each deployed Lambda's env and role compared against the analysis, every discrepancy explained before Phase 2 |
| 2 | **Environment variables** | No inherited variable a function doesn't read | All 43 remaining `Globals` variables scoped per function (generated, like tables). Only genuinely universal ones stay global, each with its reason written beside it. Each deployed function's env matches the analysis exactly. Expected effect: bytes ↓, **resources unchanged** |
| 3 | **IAM policies** | Consolidate redundant grants where it is a net benefit, without weakening least privilege or tenant isolation | Candidates: shared `AWS::IAM::ManagedPolicy` (`- !Ref`, the `AppConfigReadPolicy` pattern), and **shared roles** for functions whose effective permissions are identical. **Before/after diff of every role**, covering actions and resources, conditions, explicit denies, managed-policy attachments and permission boundaries. **No function gains anything it didn't have**; a policy shared by functions with different needs is split, never widened. **Quota check** (verified against Service Quotas in Phase 0, not assumed): managed policies per role (20, §2a), managed policy size (6,144 chars), inline policy size per role (10,240 chars), roles and managed policies per account. **Every change reports its effect on both limits**, and a consolidation that saves bytes but costs resources must justify itself against the forecast |
| 4 | **API Gateway** | Investigate and eliminate avoidable route-definition duplication | Investigated: the 174 per-path CORS mocks (alternatives: a single `OPTIONS /{proxy+}`, or answering OPTIONS in a function; a gateway-level CORS *response* covers error responses such as the authorizer's 401 (see `Gateway 401 needs CORS`) and **does not replace preflight handling**). Also investigated: repeated `responses`/`consumes`/`produces`, integration URI repetition, and the `DefinitionBody`/OpenAPI-include route. **Measured where AWS enforces the limit:** moving the definition into another file only hides the duplication from the source unless the *processed* template shrinks. Each change or retention is documented. **No route's auth, CORS or behaviour changes**, proven by a before/after diff of methods × auth × CORS |
| 5 | **Lambda permissions** | Investigate safe consolidation without broadening invocation access. This is the largest non-structural **resource** lever | Today there is one permission per route event (237 across 80 functions). Candidate: one per function (−157 resources). **Retention is the default** unless equivalence is demonstrated: a matrix of route × function proves the set of `(method, path)` able to invoke each function is identical under both models, and any wildcard that lets an unintegrated path invoke a function is rejected. To verify: SAM `Api` events always emit their own permission, so consolidation probably means moving the integrations into the API definition (interacts with Phase 4, measured in both limits). If it retains, Phase 6 must supply the resource headroom |
| 6 | **Architectural capacity: investigate, then implement if required** | Both limits have adequate headroom for the forecast, structurally if optimization can't do it | **Investigate** with a **feasibility spike in dev** (a throwaway child stack, deleted afterwards), demonstrating the following. **Routing:** SAM `Api` events probably can't attach to a `RestApi` in another template (passing its id as a parameter is not enough), so the options are (a) the child owns its own `RestApi`, mounted on the same custom domain with a `BasePathMapping` so public URLs don't change; (b) the child declares raw `Method`/`Integration` resources against the parent's API, which costs resources and requires the parent's `Deployment` to be redone after each child change; (c) split **stateful from stateless** (the 47 tables in a data stack). **Authorizer** (including the 401-with-CORS), **CORS**, **permissions**, **deployment ordering**, **rollback** of a failed child, and **changeset review** across parent and children. **Migration of existing resources:** moving a live resource between stacks uses Retain, then remove, then resource import. Tables hold data and are never replaced; each move gets an audited changeset. Being pre-launch makes this the cheapest it will ever be. **Decide:** if Phases 1–5 leave either limit outside "Normal" (§4) after the forecast, a partitioning approach is chosen **with the user** (an architecture and deployment decision) and **implemented within this plan**. If they don't, the trigger level and first boundary are documented, and Phase 6 closes as not required *yet*. Either way, the spike's findings are written up |
| 7 | **Permanent safeguards** | Never again learn about either ceiling from a refused deploy | `deploy.sh` prints the **capacity report** (§4) for the **proposed** deployment before executing, from the changeset's processed template, plus the local estimate when the changeset can't be created. CI computes the local estimate of **both** measures and fails above the block thresholds, with the calibration margin applied to bytes. The budget policy is written into CLAUDE.md and the deploy README. The negative tests from Phase 1 stay in the suite permanently |
| 8 | **Validation** | Prove it in both environments | Full suite green. Deploy dev and smoke-test every route family (bootstrap read unauthenticated, an authorized read, checkout, upsell, webhook, a sweep). Deployed env, IAM and API methods match the analysis; capacity report shows both measures in "Normal". Prod via audited changeset (`--no-execute-changeset`, every Remove/Replace read), then re-run the deployed-config check on prod |

**Order and increments:** each phase lands in small deployable steps with the suite green throughout. **Every
infrastructure change states its measured impact on both limits and why it is worth it.** A step may
temporarily *increase* one measure, for example a guard, a managed policy or nested-stack scaffolding, when
that improves the whole; what is not allowed is an unmeasured or unexplained change. Phase 1 precedes 2 and
3 for the October reason: **a missing env var or grant is a runtime failure, not a deploy failure**, so the
guard exists, and is proven to fail, before the change it guards.

## 4. Permanent rules (the part that keeps it fixed)

- **Environment variables:** a new variable is declared on the functions that read it, never in `Globals`
  unless it's genuinely universal and its reason is written beside it. The guard fails both ways: missing
  where read, present where not read.
- **IAM:** shared managed policies or shared roles are used **where they give a net infrastructure benefit
  without weakening security or exhausting another quota**. That is a judgement made each time, measured in
  both limits and the IAM quotas, not a blanket convention. The effective-permission diff runs in tests.
- **API routes** are declared as `Metadata: Routes` on their function, never as SAM `Api` events (each event
  is a permission resource); `scripts/render_routes.py` renders them. Growth is measured; each new route's cost in bytes *and* resources is visible in
  the capacity report.
- **Tests verify their premises:** every guard asserts its inputs are non-empty and of the expected shape,
  so a parse that silently empties can't turn a guard green (this happened twice in October). Negative tests
  prove each guard can fail.
- **Every infrastructure change has a measured, justified capacity impact.** Not "strictly smaller": just
  never unmeasured.
- **Deployment:** every deploy reports both measures for the proposed deployment before it executes.

**Budget policy** (internal thresholds; **the stricter of the two measures sets the stack's status**):

| Status | Transformed bytes | Resources | Policy |
|---|---|---|---|
| Normal | < 750,000 | < 375 | normal development |
| Monitor | 750,000 – 849,999 | 375 – 424 | the deploy report flags it |
| Mandatory review | 850,000 – 899,999 | 425 – 449 | capacity review before adding infrastructure |
| **Block** | ≥ 900,000 | ≥ 450 | further growth needs an approved remediation plan; CI fails |
| AWS hard ceiling | 1,000,000 | 500 | deploy refused |

**Estimated vs confirmed.** A local estimate is labelled as an estimate. Because 0.5% calibration error is
~5,000 bytes near the ceiling, CI compares `estimate × (1 + calibration error)` against the thresholds. The
deploy report shows the confirmed figure from the changeset next to it.

**Capacity report** (printed by every deploy, for the *proposed* template):

```
INFRASTRUCTURE CAPACITY REPORT
====================================
Stack: jb-stripe-link-stack-dev   (proposed deployment)

Transformed template:              [confirmed: changeset]
  Used:          992,358 bytes
  Limit:       1,000,000 bytes
  Headroom:        7,642 bytes
  Utilization:     99.24%

CloudFormation resources:
  Used:              490
  Limit:             500
  Headroom:           10
  Utilization:       98.0%

Change vs deployed:   +0 bytes, +0 resources
Status: CRITICAL (block threshold exceeded on both)
====================================
```

**Capacity forecast.** An inventory of planned infrastructure additions, drawn from `plans/` (receipts
first; then the approved and planned features such as Business Profile, Site, SaaS billing paywall, identity
verification, refund policy II, marketplace, webinars and the Get Started wizard). Each entry carries an
estimated cost in resources and bytes using Phase 0's measured unit costs. "Adequate headroom" means **the
stack is still in Normal on both measures after the forecast's committed features**, not merely after the
next deploy. The forecast lives beside this plan and is updated when a plan is approved.

## 5. Why now

Junior Bay hasn't launched; every transaction so far is a test. Changes touching 81 functions' env and IAM,
or moving resources between stacks, can be validated end to end without risking a merchant. After launch, the
same change carries real consequence, and a table migration would carry real data. The debt is cheapest to
pay now.

## 6. Two problems, kept distinct

1. **Infrastructure inefficiency:** SAM generates thousands of redundant declarations. Fixed by Phases 1–5,
   mostly in bytes.
2. **Architectural capacity:** even a perfectly optimized template has two ceilings, and 237 of today's 490
   resources come from one SAM convention. Addressed by Phase 6, **implemented in this plan if Phases 1–5
   can't reach Normal on both measures for the forecast**.

## 7. Sequencing

Finish, validate and close this plan, **then** resume receipts. Receipts become the first feature built
under the new standards: scoped variables, justified IAM, and a measured cost in both limits in the capacity
report.

## 8. DONE means all of these

- [x] Every known source of infrastructure duplication has been investigated (all sources in §2). *(env §2c, IAM §2d, API §2e, permissions §2f, structure §2g)*
- [x] All justified optimizations have been implemented.
- [x] Any remaining inefficiencies have documented reasons for retention. *(shared roles declined §2d; per-method integration URI §2e; one permission per function declined §2f)*
- [x] Dependency and security guards have been independently validated. *(deployed-config check, 90 days of CloudTrail, envwatch; §2b, §2d)*
- [x] Permanent transform budget safeguards are operational. *(§2h)*
- [x] A long-term infrastructure capacity strategy is documented. *(§4, CAPACITY_FORECAST.md, CLAUDE.md: domain-stack criteria and budget)*
- [x] Dev and production deployments are verified. *(§2i)*
- [x] No known capacity-related technical debt remains without an explicit justification.
- [x] Both transformed template size and resource count have adequate, measured headroom. *(app 616 KB / 320, data 48 KB / 47)*
- [x] CI enforces both capacity budgets against proposed infrastructure changes. *(.github/workflows/capacity.yml)*
- [x] Dependency guards have passed deliberate negative tests. *(§2b; every guard since has its mutation tests)*
- [x] IAM consolidation has been evaluated against applicable IAM quotas. *(§2a quotas, §2d)*
- [x] The nested-stack investigation has demonstrated technical feasibility or documented why it is unsuitable. *(§2g: a nested data stack was weighed and declined for the separate stack; the import migration was proven in spikes and then in prod. The API-splitting spikes were not needed for this boundary and remain the next step if the app ever needs one.)*
- [x] Structural partitioning has been implemented if optimization alone cannot establish adequate capacity. *(§2g)*
- [x] Sufficient capacity exists for receipts and foreseeable planned features, not merely the next
      deployment, supported by the capacity forecast (§4).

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
