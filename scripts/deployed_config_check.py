#!/usr/bin/env python3
"""Compare every DEPLOYED Lambda's environment and table grants with the template and the analysis.

plans/TRANSFORM_BUDGET.md Phase 1 ("independent check") and Phase 8. The static guards compare the template
with code analysis; this compares both with what AWS is actually running. It is how six page-serving
functions were found short of FONTS_BUCKET in October -- not from a failure, from a diff.

  .venv/bin/python scripts/deployed_config_check.py --env dev [--json] [--cloudtrail DAYS]

Read-only. For each function in the stack:

  env    deployed variable NAMES vs the template's (Globals + own block): any difference is DRIFT, meaning
         the template is not what is deployed; then vs the analysis: a required name absent is an outage.
  tables tables the deployed ROLE can touch (inline policies + attached managed policies, by ARN) vs the
         template's grants (drift), and vs the call-graph need (missing / excess, as the static guard).

--cloudtrail DAYS adds what the functions actually DID (CloudTrail event history, management events, at most
90 days): every AccessDenied a function received in any service, and every SSM parameter or KMS key it used
that the call-graph analysis does not predict (a need the analysis missed, which tightening a wildcard grant
would turn into an outage). S3 object reads and DynamoDB item reads are data events and are not in it.
AWS-managed keys (aws/lambda, aws/dynamodb, ...) are skipped: their key policy authorises the SERVICE, so the
role's grants play no part. Each finding carries its count and last-seen date; only those seen in the last
RECENT_DAYS are UNEXPLAINED, the rest is history (an incident since fixed still shows, but does not fail).

Exit 0 when nothing is unexplained: drift is always a finding; missing/excess are findings unless they
are already recorded in tests/capacity_guards.py.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "src")]

import boto3  # noqa: E402

import capacity_guards as cg  # noqa: E402
import envreach  # noqa: E402

REGION = "us-west-2"


def _stack_resources(cfn, stack: str) -> list[dict]:
    out = []
    for page in cfn.get_paginator("list_stack_resources").paginate(StackName=stack):
        out += page["StackResourceSummaries"]
    return out


def _policy_documents(iam, role: str) -> list[dict]:
    docs = []
    for page in iam.get_paginator("list_role_policies").paginate(RoleName=role):
        for name in page["PolicyNames"]:
            doc = iam.get_role_policy(RoleName=role, PolicyName=name)["PolicyDocument"]
            docs.append(json.loads(urllib.parse.unquote(doc)) if isinstance(doc, str) else doc)
    for page in iam.get_paginator("list_attached_role_policies").paginate(RoleName=role):
        for attached in page["AttachedPolicies"]:
            arn = attached["PolicyArn"]
            if ":aws:policy/" in arn:  # AWS-managed (logging, X-Ray): never grants our tables
                continue
            version = iam.get_policy(PolicyArn=arn)["Policy"]["DefaultVersionId"]
            doc = iam.get_policy_version(PolicyArn=arn, VersionId=version)["PolicyVersion"]["Document"]
            docs.append(json.loads(urllib.parse.unquote(doc)) if isinstance(doc, str) else doc)
    return docs


def _tables_in(docs: list[dict], physical_to_logical: dict[str, str]) -> set[str]:
    tables = set()
    for doc in docs:
        statements = doc.get("Statement", [])
        for st in statements if isinstance(statements, list) else [statements]:
            if st.get("Effect") != "Allow":
                continue
            resources = st.get("Resource", [])
            for arn in resources if isinstance(resources, list) else [resources]:
                match = re.search(r":table/([^/*]+)", str(arn))
                if match and match.group(1) in physical_to_logical:
                    tables.add(physical_to_logical[match.group(1)])
    return tables


def _events(cloudtrail, username: str, days: int) -> list[dict]:
    import datetime
    start = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
    out = []
    pages = cloudtrail.get_paginator("lookup_events").paginate(
        LookupAttributes=[{"AttributeKey": "Username", "AttributeValue": username}], StartTime=start)
    for page in pages:
        out += [json.loads(e["CloudTrailEvent"]) for e in page["Events"]]
    return out


def _template_form(value: str, env: str) -> str:
    """A deployed parameter name, written as the template writes it, to compare with the needs."""
    value = re.sub(rf"/{env}$", "/${Environment}", value)
    value = re.sub(rf"-{env}$", "-${Environment}", value)
    return re.sub(r"^/jb-", "/${ProjectPrefix}-", value)


RECENT_DAYS = 14
_FINDING_KEYS = ("denied", "unpredicted_ssm", "unpredicted_kms")


def cloudtrail_findings(env: str, days: int, model, physical: dict[str, str], session) -> dict:
    import datetime
    from botocore.config import Config
    # LookupEvents allows 2 requests/s per account and region; wait out a throttle rather than die on it
    cloudtrail = session.client("cloudtrail", config=Config(retries={"max_attempts": 30, "mode": "adaptive"}))
    needs = cg.service_needs(model)
    key_logical = {physical[k]: k for k in physical if k in model.blocks
                   and "AWS::KMS::Key" in model.blocks[k]}
    kms = session.client("kms")
    aws_managed: dict[str, bool] = {}

    def is_aws_managed(key_id: str) -> bool:
        if key_id not in aws_managed:
            try:
                aws_managed[key_id] = kms.describe_key(KeyId=key_id)["KeyMetadata"]["KeyManager"] == "AWS"
            except Exception:  # a deleted or foreign key is not one we can vouch for: report it
                aws_managed[key_id] = False
        return aws_managed[key_id]

    seen_at: dict[str, dict[str, list]] = {k: {} for k in _FINDING_KEYS}  # message -> [count, last eventTime]

    def note(kind: str, message: str, ev: dict) -> None:
        entry = seen_at[kind].setdefault(message, [0, ""])
        entry[0] += 1
        entry[1] = max(entry[1], ev.get("eventTime", ""))

    findings = {"observed": {}, "events": 0}
    import time
    started = time.monotonic()
    for n, fn in enumerate(sorted(model.entries), 1):
        if fn not in physical:
            continue
        events = _events(cloudtrail, physical[fn], days)
        # CloudTrail serves ~100 events/s; a 5-minute sweep logs ~2,000 a week, so this is slow. Say so.
        print(f"[{env} {n}/{len(model.entries)} {time.monotonic() - started:5.0f}s] {fn}: {len(events)} events",
              file=sys.stderr, flush=True)
        findings["events"] += len(events)
        need_ids = {(s, r) for s, r in needs[fn]}
        seen = set()
        for ev in events:
            source, name = ev.get("eventSource", ""), ev.get("eventName", "")
            error = ev.get("errorCode", "")
            params = ev.get("requestParameters") or {}
            if "AccessDenied" in error or "Unauthorized" in error:
                note("denied", f"{fn}: {source} {name} {error} {json.dumps(params)[:160]}", ev)
                continue
            raws = []
            if source == "ssm.amazonaws.com" and name in ("GetParameter", "GetParameters"):
                raws = [params.get("name")] + list(params.get("names") or [])
            elif source == "secretsmanager.amazonaws.com" and name == "GetSecretValue":
                # before 2026-12-03 the same secrets were read here; the name maps to the SSM parameter
                secret = str(params.get("secretId") or "")
                secret = re.sub(r"^arn:aws[a-z-]*:secretsmanager:[^:]+:\d+:secret:(.+)-[A-Za-z0-9]{6}$", r"\1", secret)
                raws = ["/" + secret.lstrip("/")] if secret else []
            if raws:
                for raw in raws:
                    if not raw:
                        continue
                    form = _template_form(raw, env)
                    seen.add(("ssm", raw))
                    if not any(s == "ssm" and (r == form or r == "?") for s, r in need_ids):
                        note("unpredicted_ssm", f"{fn} read {raw}; the analysis does not predict it", ev)
            elif source == "kms.amazonaws.com" and name in ("Decrypt", "Encrypt", "GenerateDataKey"):
                context = params.get("encryptionContext") or {}
                if "LambdaFunctionName" in context or "PARAMETER_ARN" in context:
                    continue  # Lambda decrypting its own environment; SSM decrypting a SecureString
                key = str(params.get("keyId") or "")
                arns = [r.get("ARN", "") for r in ev.get("resources") or []]
                key_id = next((a.rsplit("/", 1)[-1] for a in arns + [key] if ":key/" in a), key.rsplit("/", 1)[-1])
                if key_id and key_id not in key_logical and is_aws_managed(key_id):
                    continue
                logical = key_logical.get(key_id, key_id or "?")
                seen.add(("kms", logical))
                if not any(s == "kms" and (r == logical or r == "?") for s, r in need_ids):
                    note("unpredicted_kms", f"{fn} used KMS key {logical} ({name}); not predicted", ev)
        if seen:
            findings["observed"][fn] = sorted(f"{s}:{r}" for s, r in seen)
    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=RECENT_DAYS)).isoformat()
    for kind in _FINDING_KEYS:
        rows = sorted(seen_at[kind].items())
        findings[kind] = [f"{m} ({n}x, last {t[:10]})" for m, (n, t) in rows if t >= cutoff[:19]]
        findings[f"{kind}_history"] = [f"{m} ({n}x, last {t[:10]})" for m, (n, t) in rows if t < cutoff[:19]]
    return findings


def check(env: str, cloudtrail_days: int = 0) -> dict:
    session = boto3.Session(region_name=REGION)
    cfn, lam, iam = session.client("cloudformation"), session.client("lambda"), session.client("iam")
    stack = f"jb-stripe-link-stack-{env}"
    resources = _stack_resources(cfn, stack)
    physical = {r["LogicalResourceId"]: r["PhysicalResourceId"] for r in resources}
    # The tables live in the data stack (Phase 6). Both stacks are read, so this also works mid-migration,
    # when a table may still belong to the app stack or to no stack at all (then it is simply not mapped).
    data_resources = []
    try:
        data_resources = _stack_resources(cfn, f"jb-stripe-link-data-{env}")
    except cfn.exceptions.ClientError:
        pass
    table_names = {r["PhysicalResourceId"]: r["LogicalResourceId"]
                   for r in resources + data_resources if r["ResourceType"] == "AWS::DynamoDB::Table"}

    model = cg.TemplateModel((ROOT / "template.yaml").read_text(encoding="utf-8"))
    reachable = envreach.reach()
    cg.check_premises(model, reachable, min_functions=70)
    needs = cg.table_needs(model)
    if not table_names or len([f for f in model.entries if f in physical]) < 70:
        raise SystemExit("stack listing looks incomplete; refusing to report a clean result")

    findings = {"env_drift": [], "env_missing": [], "grant_drift": [], "grant_missing": [], "grant_excess": [],
                "known_grant_missing": [], "known_grant_excess": [], "not_deployed": []}
    for fn in sorted(model.entries):
        if fn not in physical:
            findings["not_deployed"].append(fn)
            continue
        config = lam.get_function_configuration(FunctionName=physical[fn])
        deployed_env = set((config.get("Environment") or {}).get("Variables", {}))
        template_env = model.available_env(fn)
        if deployed_env != template_env:
            findings["env_drift"].append({"function": fn, "only_deployed": sorted(deployed_env - template_env),
                                          "only_template": sorted(template_env - deployed_env)})
        for name in sorted(cg.required(model, reachable, fn) - deployed_env):
            findings["env_missing"].append(f"{fn} needs {name}; the deployed function does not have it")

        role = config["Role"].rsplit("/", 1)[-1]
        deployed_tables = _tables_in(_policy_documents(iam, role), table_names)
        template_tables = model.granted_tables(fn)
        if deployed_tables != template_tables:
            findings["grant_drift"].append({"function": fn, "only_deployed": sorted(deployed_tables - template_tables),
                                            "only_template": sorted(template_tables - deployed_tables)})
        if fn in cg.GRANT_EXEMPT_FUNCTIONS:
            continue
        for table in sorted(needs[fn] - deployed_tables):
            key = "known_grant_missing" if (fn, table) in cg.KNOWN_MISSING_GRANTS else "grant_missing"
            findings[key].append(f"{fn} reaches {table}; the deployed role is not granted it")
        for table in sorted(deployed_tables - needs[fn]):
            key = "known_grant_excess" if (fn, table) in cg.KNOWN_EXCESS_GRANTS else "grant_excess"
            findings[key].append(f"{fn} is granted {table}; no call path reaches it")
    findings["functions_checked"] = len([f for f in model.entries if f in physical])
    if cloudtrail_days:
        findings["cloudtrail"] = cloudtrail_findings(env, cloudtrail_days, model, physical, session)
    return findings


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", default="dev", choices=("dev", "prod"))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--cloudtrail", type=int, default=0, metavar="DAYS")
    a = ap.parse_args()
    result = check(a.env, min(a.cloudtrail, 90))
    unexplained = [k for k in ("env_drift", "env_missing", "grant_drift", "grant_missing", "grant_excess",
                               "not_deployed") if result[k]]
    trail = result.get("cloudtrail")
    if trail:
        unexplained += [f"cloudtrail.{k}" for k in _FINDING_KEYS if trail[k]]
    if a.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"jb-stripe-link-stack-{a.env}: {result['functions_checked']} functions checked")
        for key, value in result.items():
            if isinstance(value, list):
                print(f"  {key}: {len(value)}")
                for item in value:
                    print(f"    {item}")
        if trail:
            print(f"  cloudtrail: {trail['events']} events")
            for key in [k for base in _FINDING_KEYS for k in (base, f"{base}_history")]:
                print(f"    {key}: {len(trail[key])}")
                for item in trail[key]:
                    print(f"      {item}")
            print("    observed:")
            for fn, items in trail["observed"].items():
                print(f"      {fn}: {', '.join(items)}")
    print("UNEXPLAINED: " + (", ".join(unexplained) if unexplained else "none"))
    return 1 if unexplained else 0


if __name__ == "__main__":
    sys.exit(main())
