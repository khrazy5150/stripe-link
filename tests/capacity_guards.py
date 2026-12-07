"""Env-var and table-grant guards as pure functions, so they can be proven to FAIL.

`plans/TRANSFORM_BUDGET.md` Phase 1. The October guards lived inline in test methods, so the only way to
know they could fail was to break the template and watch -- and twice in October a guard passed because
its input had silently emptied. Here the guard is a function of (template text, reach analysis), the
tests feed it deliberately broken inputs (`test_capacity_guards.py`), and every entry point checks its
own premises before it is allowed to report "nothing wrong".

**Two reach models, on purpose, pointing in opposite directions.**

* `envreach` OVER-approximates (a function inherits everything its module reaches, transitively). That is
  the right bias for env vars: one kept unnecessarily costs bytes, one removed wrongly is an outage. So it
  judges env vars in both directions.
* It is the WRONG bias for IAM. Over-approximating there means granting tables a function never touches,
  which is a least-privilege regression, not a few bytes. Grants are judged by `callreach`, a call graph
  from each template entry point, in both directions -- and `envwatch.py` checks that graph against what
  the tests actually read (2026-12-06: 207 entry-point reads across 51 functions, no misses).
"""
from __future__ import annotations

import fnmatch
import re

import envreach


class GuardPremiseError(AssertionError):
    """The guard's input is not what it claims; refusing to report a clean result from it."""


class TemplateModel:
    """The parts of template.yaml the guards reason about. Built from text so a test can mutate it."""

    def __init__(self, template: str):
        self.template = template
        self.blocks = dict(re.findall(r"^  (\w+):\n((?:    .*\n|\n)*)", template, re.M))
        self.entries: dict[str, tuple[str, str]] = {}
        for name, body in self.blocks.items():
            match = re.search(r"Handler:\s*(handlers\.\w+)\.(\w+)", body)
            if match:
                self.entries[name] = (match.group(1), match.group(2))
        self.globals = envreach.global_env_names(template)
        self.own = {fn: envreach.function_env_names(template, fn) for fn in self.entries}
        self.declared = set(self.globals).union(*self.own.values()) if self.own else set(self.globals)
        self.env_to_table = dict(re.findall(r"^\s+(\w+_TABLE):\s*!Ref\s+(\w+)\s*$", template, re.M))
        self.tables = {name for name, body in self.blocks.items()
                       if re.search(r"^    Type: AWS::DynamoDB::Table\s*$", body, re.M)}
        # env var -> its single-line template value (resource names are never multi-line)
        self.env_values = dict(re.findall(r"^ {10}([A-Z][A-Z0-9_]*):[ \t]*(\S.*)$", template, re.M))
        # logical id -> FunctionName, so `!GetAtt ProductSyncFunction.Arn` compares with the name in an env var
        self.function_names = {name: re.sub(r'^!Sub\s+|"', "", m.group(1)).strip()
                               for name, body in self.blocks.items()
                               if (m := re.search(r"^      FunctionName:\s*(.+)$", body, re.M))}
        self.managed_policy_tables: dict[str, set[str]] = {}
        for name, body in self.blocks.items():
            if re.search(r"^    Type: AWS::IAM::ManagedPolicy\s*$", body, re.M):
                for table in re.findall(r"!GetAtt (\w+)\.Arn", body):
                    self.managed_policy_tables.setdefault(table, set()).add(name)

    def module(self, function: str) -> str:
        return self.entries[function][0]

    def available_env(self, function: str) -> set[str]:
        """What the function actually receives: `Globals` plus its own block. Nothing else."""
        return set(self.globals) | self.own.get(function, set())

    def granted_tables(self, function: str) -> set[str]:
        block = self.blocks.get(function, "")
        return {table for table in self.tables if granted(block, table, self.managed_policy_tables)}


def granted(block: str, table: str, managed_policy_tables: dict[str, set[str]]) -> bool:
    """Whether a function's block grants `table`, in any of the three forms the template uses.

    SAM's `DynamoDB*Policy: TableName: !Ref T`; an explicit statement naming `:table/${T}` (written once
    a role's inline policy neared IAM's 10,240-byte limit); or a shared `AWS::IAM::ManagedPolicy` attached
    by `- !Ref P` whose statements name `!GetAtt T.Arn`.
    """
    if re.search(rf"TableName: !Ref {table}\b", block):
        return True
    if re.search(rf":table/\$\{{{table}\}}\"", block):
        return True
    return any(re.search(rf"^\s+- !Ref {policy}\s*$", block, re.M)
               for policy in managed_policy_tables.get(table, ()))


def check_premises(model: TemplateModel, reachable: dict[str, set[str]], *, min_functions: int = 1) -> None:
    """Raise unless the inputs are real. A guard over an empty input reports success for everything."""
    if len(model.entries) < min_functions:
        raise GuardPremiseError(f"found {len(model.entries)} functions (< {min_functions}): template parse broken")
    if not model.declared:
        raise GuardPremiseError("no environment variables declared anywhere: template parse broken")
    if not model.env_to_table:
        raise GuardPremiseError("no `*_TABLE: !Ref` declarations: table map is empty")
    if not reachable or not any(reachable.values()):
        raise GuardPremiseError("the reach analysis is empty")
    absent = sorted({module for module, _ in model.entries.values() if module not in reachable})
    if absent:
        # Without this, `required()` of an unknown module is the empty set and the function "needs nothing".
        raise GuardPremiseError(f"the reach analysis has no entry for handler modules: {absent}")


_AWS = "set by the Lambda runtime, not the template"
_DEFAULTED = "optional override; the code has a default when it is absent"
_LEGACY = "legacy or local-development fallback; the deployed path reads a declared or secret-store value"

# Names the code reads that the template deliberately does NOT declare. Every other literal `os.environ`
# read in src/ must be declared somewhere, or the guard reports it as ORPHANED -- see `orphaned_reads`.
OPTIONAL_ENV: dict[str, str] = {
    "AWS_REGION": _AWS, "AWS_DEFAULT_REGION": _AWS, "AWS_LAMBDA_FUNCTION_NAME": _AWS,
    "AI_IMAGE_MODEL": _DEFAULTED, "APP_CONFIG_CACHE_TTL_SECONDS": _DEFAULTED,
    "BILLING_CONFIG_CACHE_TTL_SECONDS": _DEFAULTED, "CART_ABANDON_AFTER_SECONDS": _DEFAULTED,
    "CART_RECOVERY_MAX_ATTEMPTS": _DEFAULTED, "DEFAULT_STRIPE_MODE": _DEFAULTED,
    "FEE_SETTLE_MIN_AGE_SECONDS": _DEFAULTED, "PUBLIC_SITE_URL": _DEFAULTED,
    "CHECKOUT_BASE_URL": _DEFAULTED, "SMS_CONFIGURATION_SET": _DEFAULTED,
    "SMS_ORIGINATION_IDENTITY": "superseded by the SMS origination secret (deploy/sms-origination-secrets.sh)",
    "AI_IMAGE_SERVICE_KEY": _LEGACY, "AI_IMAGE_SERVICE_KEY_SECRET_ARN": _LEGACY,
    "CLOUDFLARE_API_TOKEN": _LEGACY, "PLATFORM_STRIPE_SECRET_ARN": _LEGACY,
    "STRIPE_PLATFORM_SECRET_ARN": _LEGACY, "STRIPE_SECRET_KEY": _LEGACY, "STRIPE_WEBHOOK_SECRET": _LEGACY,
}


def literal_reads() -> dict[str, set[str]]:
    """variable -> modules that read it LITERALLY (`os.environ.get("X")`, `os.environ["X"]`).

    Deliberately the narrow, exact form -- not the bare-literal over-collection `envreach` uses -- because
    this list is checked against the template with no intersection to absorb noise.
    """
    out: dict[str, set[str]] = {}
    for module, path in envreach._source_modules().items():
        for name in envreach._ENV_CALL.findall(path.read_text(encoding="utf-8")):
            out.setdefault(name, set()).add(module)
    return out


def orphaned_reads(model: TemplateModel) -> list[tuple[str, str]]:
    """`(module, variable)` read literally in src/ but declared NOWHERE in the template, and not optional.

    The hole this closes: every other check intersects the code's reads with what the template declares,
    so a variable removed from EVERY function -- a `Globals` entry moved per-function and then forgotten
    everywhere -- stops being "required" anywhere and the guard falls silent. Proven by
    `test_capacity_guards.py::TestMutations::test_removing_a_variable_from_everywhere_fails`.
    """
    reads = literal_reads()
    if not reads:
        raise GuardPremiseError("found no literal os.environ reads in src/: the scan is broken")
    return sorted((module, name) for name, modules in reads.items()
                  if name not in model.declared and name not in OPTIONAL_ENV for module in modules)


def required(model: TemplateModel, reachable: dict[str, set[str]], function: str) -> set[str]:
    return envreach.required(model.module(function), reachable, model.declared)


def env_findings(model: TemplateModel, reachable: dict[str, set[str]], **premises) -> dict:
    """Both directions of the env-var guard.

    Pairs of `(function, variable)`:

    * `missing`: a function can reach a declared variable it is not given (a runtime outage);
    * `orphaned`: read in src/ but declared nowhere (see `orphaned_reads`);
    * `unread`: a function's OWN block declares a variable it cannot reach (dead bytes, and a sign the
      analysis and the template have drifted -- the custom-domain resolver kept three for six weeks);
    * `global_unread`: for each `Globals` variable, the functions that carry it without reaching it. The
      permanent rule is that only a genuinely universal variable stays global.
    """
    check_premises(model, reachable, **premises)
    missing, unread, global_unread = [], [], {}
    for function in sorted(model.entries):
        need = required(model, reachable, function)
        missing += [(function, name) for name in sorted(need - model.available_env(function))]
        unread += [(function, name) for name in sorted(model.own.get(function, set()) - need)]
        for name in model.globals - need:
            global_unread.setdefault(name, []).append(function)
    return {"missing": missing, "unread": unread, "orphaned": orphaned_reads(model),
            "global_unread": {name: sorted(fns) for name, fns in sorted(global_unread.items())}}


def table_needs(model: TemplateModel, entry_reach=None) -> dict[str, set[str]]:
    """function -> tables its ENTRY POINT can reach through calls (`callreach`), the IAM-grade model."""
    if entry_reach is None:
        import callreach
        entry_reach = callreach.entry_reach
    out = {}
    for function, (module, entry) in model.entries.items():
        reads = entry_reach(module, entry)
        out[function] = {model.env_to_table[name] for name in reads if name in model.env_to_table}
    return out


def grant_findings(model: TemplateModel, needs: dict[str, set[str]]) -> dict:
    """Both directions of the table-grant guard, judged by call-graph reach.

    * `missing`: an entry point can reach a table its role is not granted -- AccessDenied at the point of
      use, usually inside a best-effort `except` that turns it into a silent wrong answer;
    * `excess`: a role is granted a table no call path from its entry point reaches.
    """
    if not needs or not any(needs.values()):
        raise GuardPremiseError("the call-graph table reach is empty")
    if set(needs) != set(model.entries):
        raise GuardPremiseError("the call-graph reach does not cover every function in the template")
    missing, excess = set(), set()
    for function in sorted(model.entries):
        granted_now = model.granted_tables(function)
        missing |= {(function, table) for table in needs[function] - granted_now}
        excess |= {(function, table) for table in granted_now - needs[function]}
    return {"missing": missing, "excess": excess}


# --------------------------------------------------------------------------------------------------------
# SERVICE GRANTS: everything that is not a table (plans/TRANSFORM_BUDGET.md Phase 3, step 1).
#
# The table guard found 17 reads that AWS refused inside a best-effort `except`. The same failure is
# possible for every other service a function touches, so the same two-directional check runs over them.
# A capability is `(service, resource)`:
#
# * NEED: the entry point reaches a client for the service (`@svc` from callreach) AND the env var naming the
#   resource (`*_BUCKET`, `*_SECRET_NAME`, ...). A client with no reachable resource variable needs `?`, met by
#   any grant of that service. Services with no resource of ours (SES, SMS, Bedrock) need `*`.
# * GRANT: each statement in the function's `Policies`, its actions by IAM prefix and its resources reduced to
#   a logical id (`!Ref X`, `!GetAtt X.Arn`, `${X}`) or a name pattern (an SSM parameter path, a function
#   name, a literal bucket), so `parameter/jb/*/${Environment}` covers `/jb/debounce/${Environment}`.
# --------------------------------------------------------------------------------------------------------

# AWS client name -> IAM action prefix
CLIENT_SERVICES = {"s3": "s3", "ssm": "ssm", "kms": "kms", "lambda": "lambda", "cloudfront": "cloudfront",
                   "sesv2": "ses", "ses": "ses", "pinpoint-sms-voice-v2": "sms-voice",
                   "bedrock-runtime": "bedrock", "cognito-idp": "cognito-idp"}
# Services whose calls name no resource we declare: SES identities, the SMS origination number (a secret),
# Bedrock models. The need is "some grant of the service".
UNSCOPED_SERVICES = {"ses", "sms-voice", "bedrock"}
# env-var suffix -> the service its value names
RESOURCE_SUFFIXES = (("_BUCKET", "s3"), ("_SECRET_NAME", "ssm"), ("_KMS_KEY_ID", "kms"), ("_FUNCTION", "lambda"),
                     ("_DISTRIBUTION_ID", "cloudfront"), ("_USER_POOL_ID", "cognito-idp"))
# Resource variables the suffix rule cannot classify, with why.
RESOURCE_ENV_OVERRIDES = {
    # a Lambda FUNCTION URL, called with a SigV4 signature for "lambda"; the grant names the function ARN
    "MEDIA_ENGINE_API_URL": ("lambda", "MediaEngineFunctionArn"),
}
_TRACKED_PREFIXES = set(CLIENT_SERVICES.values()) | {"sesv2"}


def _resource_id(service: str, expr: str, function_names: dict[str, str]) -> str | None:
    """A template resource expression (from a policy) reduced to what an env value reduces to."""
    expr = expr.strip().strip("-").strip()
    if expr.strip("\"'") == "*":
        return "*"
    ref = re.match(r"^!(?:Ref|GetAtt)\s+(\w+)(?:\.Arn)?$", expr)
    if ref:
        return function_names.get(ref.group(1), ref.group(1)) if service == "lambda" else ref.group(1)
    text = expr.removeprefix("!Sub").strip().strip("\"'")
    if service == "s3":
        match = re.search(r"\$\{(\w+)(?:\.Arn)?\}", text) or re.search(r":s3:::([^/]+)", text)
        return match.group(1) if match else None
    if service == "ssm":
        match = re.search(r":parameter(/.+)$", text)
        return match.group(1) if match else None
    if service == "kms":
        match = re.search(r":key/(.+)$", text)
        return match.group(1) if match else None
    if service == "lambda":
        match = re.search(r":function:([^:]+)$", text)
        return match.group(1) if match else None
    if service in ("cloudfront", "cognito-idp"):
        match = re.search(r"/\$\{(\w+)\}$", text)
        return match.group(1) if match else None
    return text or None


def _value_id(service: str, value: str) -> str | None:
    """An env var's template VALUE reduced to the resource it names."""
    value = value.strip()
    ref = re.match(r"^!Ref\s+(\w+)$", value)
    if ref:
        return ref.group(1)
    quoted = re.search(r"!Sub\s+\"([^\"]+)\"", value)
    if quoted:
        text = quoted.group(1)
    elif value.startswith("!"):
        return None
    else:
        text = value.strip("\"'")
    if not text:
        return None
    return ("/" + text.lstrip("/")) if service == "ssm" else text


def _statements(policies: str):
    """(actions, resource expressions) for each statement in a `Policies:` section's text."""
    items = re.split(r"^(?=        - )", policies, flags=re.M)
    for item in items:
        for template, bucket in re.findall(r"(S3ReadPolicy|S3CrudPolicy):\s*\n\s+BucketName:\s*!Ref (\w+)", item):
            yield {"s3"}, [f"!Ref {bucket}"]
        for chunk in re.split(r"^(?=\s*(?:- )?Effect:)", item, flags=re.M)[1:]:
            if not re.search(r"Effect:\s*Allow", chunk):
                continue
            key, actions, resources = None, set(), []
            for line in chunk.split("\n"):
                header = re.match(r"^\s*(?:- )?(Effect|Action|Resource|Condition|Sid|NotAction|NotResource):\s*(.*)$",
                                  line)
                if header:
                    key, rest = header.group(1), header.group(2)
                else:
                    rest = line
                if key == "Action":
                    actions |= {m for m in re.findall(r"\b([a-z0-9-]+):[A-Za-z*]+", rest)}
                elif key == "Resource" and rest.strip() and not rest.strip().startswith("#"):
                    rest = rest.strip()
                    if rest.startswith("[") and rest.endswith("]"):
                        resources += [r.strip() for r in rest[1:-1].split(",")]
                    else:
                        resources.append(rest)
            yield actions, resources


def service_grants(model: TemplateModel, function: str) -> set[tuple[str, str]]:
    block = model.blocks.get(function, "")
    policies = re.search(r"^      Policies:\n((?:        .*\n|\s*\n)*)", block, re.M)
    if not policies:
        return set()
    out = set()
    for actions, resources in _statements(policies.group(1)):
        for prefix in actions & _TRACKED_PREFIXES:
            service = "ses" if prefix == "sesv2" else prefix
            for expr in resources:
                rid = _resource_id(service, expr, model.function_names)
                if rid:
                    out.add((service, rid))
    return out


def resource_env(model: TemplateModel) -> dict[str, tuple[str, str]]:
    """env var -> (service, resource) for every variable that names an AWS resource."""
    out = dict(RESOURCE_ENV_OVERRIDES)
    for name, value in model.env_values.items():
        if name in out:
            continue
        for suffix, service in RESOURCE_SUFFIXES:
            if name.endswith(suffix):
                rid = _value_id(service, value)
                if rid:
                    out[name] = (service, rid)
    return out


def service_needs(model: TemplateModel, entry_reach=None) -> dict[str, set[tuple[str, str]]]:
    """function -> (service, resource) its ENTRY POINT can use: a client AND the variable naming the target."""
    if entry_reach is None:
        import callreach
        entry_reach = callreach.entry_reach
    resources = resource_env(model)
    out = {}
    for function, (module, entry) in model.entries.items():
        reads = entry_reach(module, entry)
        clients = {CLIENT_SERVICES[r[1:]] for r in reads if r.startswith("@") and r[1:] in CLIENT_SERVICES}
        needs = {resources[name] for name in reads if name in resources and resources[name][0] in clients}
        for service in clients:
            if service in UNSCOPED_SERVICES:
                needs.add((service, "*"))
            elif not any(s == service for s, _ in needs):
                needs.add((service, "?"))
        out[function] = needs
    return out


def _covers(grant: str, need: str) -> bool:
    # `?` (a client with no resource variable) and `*` (an unscoped service) are met by any grant of the service
    return grant == "*" or need in ("?", "*") or grant == need or fnmatch.fnmatchcase(need, grant)


def service_findings(model: TemplateModel, needs: dict[str, set[tuple[str, str]]]) -> dict:
    """Both directions, as `grant_findings`: a need no grant covers is `missing`; a grant no need uses is
    `excess`; and a WILDCARD grant whose every use is one named resource is `overbroad` -- it passes the
    other two checks while handing the role everything else the pattern matches (2026-12-06: a Stripe
    function's `parameter/jb-*-<env>` also matched the Cloudflare API token)."""
    if not needs or not any(needs.values()):
        raise GuardPremiseError("the call-graph service reach is empty")
    if set(needs) != set(model.entries):
        raise GuardPremiseError("the call-graph reach does not cover every function in the template")
    missing, excess, overbroad = set(), set(), set()
    for function in sorted(model.entries):
        grants = service_grants(model, function)
        for service, rid in needs[function]:
            if not any(s == service and _covers(g, rid) for s, g in grants):
                missing.add((function, service, rid))
        for service, g in grants:
            served = [rid for s, rid in needs[function] if s == service and _covers(g, rid)]
            if not served:
                excess.add((function, service, g))
            elif "*" in g and service not in UNSCOPED_SERVICES and all(r not in ("?", "*") for r in served):
                overbroad.add((function, service, g))
    return {"missing": missing, "excess": excess, "overbroad": overbroad}


# --------------------------------------------------------------------------------------------------------
# BASELINES. Each is a known defect found by Phase 1 (2026-12-06), recorded with its cause so the guard can
# be strict about everything ELSE today. They may only SHRINK: an entry that is no longer true fails the
# suite (`test_capacity_guards.py`), so a fix cannot leave a stale exemption behind it.
# --------------------------------------------------------------------------------------------------------


# Grants a function's call paths need and its role lacks. EMPTY: the 17 found in Phase 1 were each a
# silent wrong answer in AWS (a read inside a best-effort `except`), and were granted 2026-12-06
# (plans/TRANSFORM_BUDGET.md §2b). Never add to this: grant the table instead.
KNOWN_MISSING_GRANTS: dict[tuple[str, str], str] = {}

# Functions whose code NAMES tables without accessing them, so the call graph's "needs" is not a need.
GRANT_EXEMPT_FUNCTIONS: dict[str, str] = {
    "ManifestFunction": "runtime_manifest lists every table NAME for the diagnostics endpoint; it reads none",
}

# Grants no call path from the entry point reaches. Phase 3 re-verifies each against the deployed role
# before anything is removed; most came from module-level reasoning (e.g. AppConfigReadPolicy on 23 functions).
KNOWN_EXCESS_GRANTS: set[tuple[str, str]] = {
    ("CalendarFunction", "AppConfigTable"), ("CalendarFunction", "NotificationsTable"),
    ("CalendarFunction", "PagesTable"), ("CalendarFunction", "SitesTable"),
    ("CalendarFunction", "UserProfilesTable"),
    ("CartCheckoutFunction", "AppConfigTable"), ("CheckoutFunction", "AppConfigTable"),
    ("CustomDomainsResolveFunction", "AppConfigTable"),
    ("DownloadServeFunction", "AppConfigTable"), ("DownloadServeFunction", "SitesTable"),
    ("DownloadServeFunction", "UserProfilesTable"),
    ("DownloadsUploadFunction", "AppConfigTable"), ("DownloadsUploadFunction", "SitesTable"),
    ("DownloadsUploadFunction", "UserProfilesTable"),
    ("ExperimentsFunction", "AppConfigTable"), ("ExperimentsResolveFunction", "AppConfigTable"),
    ("PagesFunction", "UserProfilesTable"),
    ("PlatformBillingWebhookFunction", "AppConfigTable"), ("PlatformBillingWebhookFunction", "PagesTable"),
    ("PlatformBillingWebhookFunction", "SitesTable"),
    ("PostCheckoutFunction", "AppConfigTable"),
    ("RemindersFunction", "AppConfigTable"), ("RemindersFunction", "TenantProfilesTable"),
    ("RoutesResolveFunction", "AppConfigTable"), ("TipJarProvisionFunction", "AppConfigTable"),
    ("UpsellFunction", "AppConfigTable"),
}

# Variables a function's OWN block declares that it cannot reach. Emptied by Phase 2 (2026-12-06): every
# Environment block is now generated from template-env.yaml by scripts/scope_env_vars.py. It stays as a
# baseline slot, so a future exception has to be written down here with its reason.
KNOWN_UNREAD_OWN: set[tuple[str, str]] = set()

# `Globals` variables. The permanent rule: only a genuinely universal variable stays global, with its
# reason here. Everything in PHASE2_PENDING_GLOBALS is carried by functions that never read it, and Phase 2
# scopes it per function; the set may only shrink.
UNIVERSAL_GLOBALS: dict[str, str] = {}
PHASE2_PENDING_GLOBALS: set[str] = set()  # emptied by Phase 2 (2026-12-06): Globals has no Environment


# --- service grants (Phase 3, step 1: found 2026-12-06) --------------------------------------------------

# Never add to this: grant the service instead.
KNOWN_MISSING_SERVICE_GRANTS: set[tuple[str, str, str]] = set()

_SM_LEFTOVER = ("the 2026-12-03 Secrets Manager -> SSM move converted `secret:${ProjectPrefix}-*` mechanically; "
                "nothing these functions run reads a `/jb-...` parameter, and the pattern ALSO matches the "
                "Cloudflare API/DNS tokens and the image-service key")
_PRJ = "/${ProjectPrefix}-*-${Environment}"
KNOWN_EXCESS_SERVICE_GRANTS: dict[tuple[str, str, str], str] = {
    ("CalendarFunction", "ses", "*"): "the revocation email runs in Booking (`_client_for`), like Calendar's tables",
    **{(fn, "ssm", _PRJ): _SM_LEFTOVER for fn in (
        "CartCheckoutFunction", "CheckoutFunction", "CouponsFunction", "DeleteTestDataFunction",
        "InvoicesFunction", "PaymentMethodsFunction", "ProductSyncFunction", "PurchaseManageFunction",
        "RefundsFunction", "TipManageFunction", "UpsellFunction")},
}

_ALL_JB = "every `/jb/<name>/<env>` secret (Google OAuth, Shippo, Debounce, SMS) for a function that reads one"
_ANY_KEY = "every KMS key in the account, for a function that uses only StripeKeysEncryptionKey"
_CROSS_ENV = "`/jb/<name>/*` matches BOTH environments' parameter: a dev function can read the prod secret"
KNOWN_OVERBROAD_SERVICE_GRANTS: dict[tuple[str, str, str], str] = {
    **{(fn, "ssm", "/jb/*/${Environment}"): _ALL_JB for fn in (
        "CartCheckoutFunction", "CheckoutFunction", "CouponsFunction", "DeleteTestDataFunction",
        "InvoicesFunction", "PaymentMethodsFunction", "ProductSyncFunction", "PurchaseManageFunction",
        "RefundsFunction", "TipManageFunction", "UpsellFunction")},
    **{(fn, "kms", "*"): _ANY_KEY for fn in (
        "AiConfigFunction", "OrdersFunction", "ShippingFunction", "StripeConnectCallbackFunction",
        "StripeKeysFunction")},
    ("BookingFunction", "ssm", "/jb/google-oauth/*"): _CROSS_ENV,
    ("CalendarFunction", "ssm", "/jb/google-oauth/*"): _CROSS_ENV,
    ("StripeWebhookFunction", "ssm", "/jb/google-oauth/*"): _CROSS_ENV,
    ("RemindersFunction", "ssm", "/jb/sms-origination/*"): _CROSS_ENV,
    ("SitesFunction", "ssm", "/jb/debounce/*"): _CROSS_ENV,
}
