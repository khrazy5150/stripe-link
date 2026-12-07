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
# BASELINES. Each is a known defect found by Phase 1 (2026-12-06), recorded with its cause so the guard can
# be strict about everything ELSE today. They may only SHRINK: an entry that is no longer true fails the
# suite (`test_capacity_guards.py`), so a fix cannot leave a stale exemption behind it.
# --------------------------------------------------------------------------------------------------------

_SABBATH = "Sabbath gate (sabbath_site.tenant_settings) -- AccessDenied fails OPEN: the store sells while closed"
_IDENTITY = "sender_identity / Sabbath site lookup -- AccessDenied drops the business name, fails open"
_TIER = "mailer._tenant_shows_signature -- AccessDenied reads as a FREE tenant: paid tenants get the platform signature"
_OWNER = "user profile read (mailer identity / shipping seller email / publishing owner name) -- swallowed, branding lost"

# Grants a function's call paths need and its role lacks. FIX PENDING (plans/TRANSFORM_BUDGET.md Phase 1):
# every one is a silent wrong answer in AWS, because each read sits in a best-effort `except`.
KNOWN_MISSING_GRANTS: dict[tuple[str, str], str] = {
    ("BookingFunction", "PagesTable"): _IDENTITY,
    ("BookingFunction", "PlatformConfigTable"): _SABBATH,
    ("BookingFunction", "SitesTable"): _IDENTITY,
    ("CartCheckoutFunction", "PlatformConfigTable"): _SABBATH,
    ("CartCheckoutFunction", "UserProfilesTable"): _OWNER,
    ("CheckoutFunction", "PlatformConfigTable"): _SABBATH,
    ("CheckoutFunction", "UserProfilesTable"): _OWNER,
    ("EventsFunction", "TenantProfilesTable"): _TIER,
    ("OrdersFunction", "TenantProfilesTable"): _TIER,
    ("PagePublishFunction", "UserProfilesTable"): _OWNER,
    ("ShippingFunction", "TenantProfilesTable"): _TIER,
    ("SupportContactFunction", "TenantProfilesTable"): _TIER,
    ("SupportContactFunction", "UserProfilesTable"): _OWNER,
    ("UpsellFunction", "PagesTable"): _IDENTITY,
    ("UpsellFunction", "PlatformConfigTable"): _SABBATH,
    ("UpsellFunction", "SitesTable"): _IDENTITY,
    ("UpsellFunction", "UserProfilesTable"): _OWNER,
}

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

# Variables a function's OWN block declares that it cannot reach. Phase 2 removes them. 28 are
# TENANT_PROFILES_TABLE, generated in October from an analysis that credited a factory-calls-factory inside
# documents.py to the whole module (fixed in envreach.factory_envs); 3 are the custom-domain resolver's
# leftovers from before it stopped importing the publish pipeline (2026-10-25).
KNOWN_UNREAD_OWN: set[tuple[str, str]] = {
    *((fn, "TENANT_PROFILES_TABLE") for fn in (
        "AbuseReportsFunction", "AiVideoFunction", "AppConfigFunction", "CartFunction", "ConfigFunction",
        "CouponsFunction", "CustomersFunction", "DeleteTestDataFunction", "ExperimentsResolveFunction",
        "ExperimentsViewFunction", "LedgerFunction", "LegalFunction", "NotificationsFunction",
        "OfferResolveFunction", "OffersFunction", "PostCheckoutFunction", "PreferencesFunction",
        "ProductCategoriesFunction", "ProductSyncFunction", "ProductsFunction", "RefundsFunction",
        "ReviewsPublicFunction", "RoutesFunction", "RoutesResolveFunction", "ShippingTrackingFunction",
        "StripeKeysFunction", "TipManageFunction", "UserProfileFunction")),
    ("CustomDomainsResolveFunction", "APP_CONFIG_TABLE"),
    ("CustomDomainsResolveFunction", "FONTS_BUCKET"),
    ("CustomDomainsResolveFunction", "USER_PROFILES_TABLE"),
}

# `Globals` variables. The permanent rule: only a genuinely universal variable stays global, with its
# reason here. Everything in PHASE2_PENDING_GLOBALS is carried by functions that never read it, and Phase 2
# scopes it per function; the set may only shrink.
UNIVERSAL_GLOBALS: dict[str, str] = {}
PHASE2_PENDING_GLOBALS: set[str] = {
    "BILLING_CONFIG_BUCKET", "BILLING_CONFIG_KEY", "CLOUDFLARE_API_TOKEN_SECRET_NAME", "CLOUDFLARE_APEX_IPV4",
    "CLOUDFLARE_APEX_IPV6", "CLOUDFLARE_DNS_TOKEN_SECRET_NAME", "CLOUDFLARE_ZONE_ID", "COGNITO_USER_POOL_CLIENT_ID",
    "COGNITO_USER_POOL_ID", "CREATOR_HOSTING_DOMAIN", "CREATOR_SERVING_ENABLED", "CUSTOM_DOMAIN_TARGET_HOST",
    "DASHBOARD_URL", "DEBOUNCE_SECRET_NAME", "ELIGIBILITY_ENFORCEMENT", "ENVIRONMENT", "GOOGLE_OAUTH_SECRET_NAME",
    "MEDIA_BUCKET", "PAGES_BUCKET", "PAGES_DISTRIBUTION_DOMAIN", "PAGES_DISTRIBUTION_ID", "PAGES_PREVIEW_BUCKET",
    "PLATFORM_BILLING_MODE", "PLATFORM_BILLING_RETURN_URL", "PLATFORM_HOSTING_DOMAIN", "PLATFORM_SERVING_ENABLED",
    "PREVIEW_DISTRIBUTION_DOMAIN", "PREVIEW_DISTRIBUTION_ID", "PROJECT_PREFIX", "PUBLIC_API_BASE_URL",
    "PUBLIC_CHECKOUT_BASE_URL", "SHIPPO_TRACKING_SECRET_NAME", "SHIPPO_WEBHOOK_SECRET_NAME", "SILO",
    "SMS_ORIGINATION_SECRET_NAME", "STRIPE_CLIENT_ID", "STRIPE_CLIENT_ID_LIVE", "STRIPE_CLIENT_ID_TEST",
    "STRIPE_CONNECT_REDIRECT_URI", "STRIPE_KEYS_KMS_KEY_ID", "STRIPE_PLATFORM_SECRET_NAME", "TEMPLATES_BUCKET",
    "TRIAL_PERIOD_DAYS",
}
