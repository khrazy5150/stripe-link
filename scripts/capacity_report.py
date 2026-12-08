#!/usr/bin/env python3
"""Infrastructure capacity report: both CloudFormation limits, for a deployed, proposed or local template.

The stack is bounded by two AWS limits, neither adjustable (plans/TRANSFORM_BUDGET.md):

  * the SAM transform may return at most 1,000,000 bytes, and
  * a template may declare at most 500 resources.

Usage:
  scripts/capacity_report.py --env dev                      # the DEPLOYED stack (confirmed)
  scripts/capacity_report.py --env dev --changeset NAME     # a PROPOSED changeset, before execute (confirmed)
  scripts/capacity_report.py --env dev --local              # template.yaml transformed locally (estimated)
  scripts/capacity_report.py --env dev --calibrate          # local transform of the deployed template vs AWS's
  add --stack data for the DATA stack (template-data.yaml: the tables, Phase 6); each stack has its own limits
  add --json for machine-readable output; --fail-on block|review sets the exit code (default: never fails)

HOW AWS COUNTS -- measured, not assumed (2026-12-06, dev, by changesets created and deleted, never executed):

  BYTES. Take the processed template as `get-template --template-stage Processed` returns it and serialise
  it with Python's DEFAULT separators (", " and ": "). AWS's count is exactly that length + 115. A probe at
  999,885 by that measure was accepted and one at 999,886 refused ("Transform AWS::Serverless-2016-10-31
  returned fragment exceeding 1000000 bytes"); the earlier compact-JSON measure is off by ~48 KB and must not
  be used. What the 115 bytes are is unknown -- it is a measured constant, and --calibrate is how to notice
  if it ever moves.

  RESOURCES. The DECLARED count is enforced, conditions notwithstanding: a template declaring 501, of which
  only 497 would have been created in dev, was refused ("Template format error: Number of resources, 501,
  is greater than maximum allowed, 500").

  LOCAL ESTIMATE. samtranslator (bundled with the SAM CLI) reproduced the deployed transform to within
  +80 bytes. All of that is non-ASCII text: AWS stores each such character as "?" (1 byte), while json.dumps
  writes "\\u2014" (6). The estimate therefore errs high, which is the safe direction.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BYTE_LIMIT = 1_000_000
RESOURCE_LIMIT = 500
AWS_BYTE_OVERHEAD = 115  # measured 2026-12-06; see the module docstring

# plans/TRANSFORM_BUDGET.md section 4. The stricter of the two measures sets the status.
STATUSES = ("NORMAL", "MONITOR", "REVIEW", "BLOCK", "OVER LIMIT")
BYTE_THRESHOLDS = (750_000, 850_000, 900_000, BYTE_LIMIT + 1)
RESOURCE_THRESHOLDS = (375, 425, 450, RESOURCE_LIMIT + 1)

REPO = Path(__file__).resolve().parent.parent
REGION = os.environ.get("AWS_REGION", "us-west-2")

# A packaged CodeUri has this exact shape (bucket + 32-hex key), so a local stub of the same length costs
# the same bytes as the real one.
_STUB_CODE_URI = "s3://aws-sam-cli-managed-default-samclisourcebucket-wg1xrieymmda/" + "0" * 32

_TRANSFORM = r"""
import json, sys
from samtranslator.translator.transform import transform
from samtranslator.yaml_helper import yaml_parse
import samtranslator

class _NoManagedPolicies:
    def load(self):
        return {}

template = yaml_parse(open(sys.argv[1]).read())
stub = sys.argv[3]
if stub:
    for name, res in template.get("Resources", {}).items():
        # `sam build` stamps every resource with Metadata.SamResourceId; ~8.5 KB that a raw template lacks.
        res.setdefault("Metadata", {}).setdefault("SamResourceId", name)
        props = res.get("Properties") or {}
        if isinstance(props.get("CodeUri"), str) and not props["CodeUri"].startswith("s3://"):
            props["CodeUri"] = stub
    globals_fn = template.get("Globals", {}).get("Function", {})
    if isinstance(globals_fn.get("CodeUri"), str) and not globals_fn["CodeUri"].startswith("s3://"):
        globals_fn["CodeUri"] = stub
json.dump({"version": samtranslator.__version__,
           "template": transform(template, {}, _NoManagedPolicies())}, open(sys.argv[2], "w"))
"""


def _aws(*args: str) -> str:
    return subprocess.run(["aws", *args, "--region", REGION], check=True, capture_output=True, text=True).stdout


def _body(raw: str):
    """A transformed stack's template comes back as JSON; a plain one (the data stack) as the YAML it was
    deployed as, which needs a CloudFormation-tag-aware parser -- SAM's own."""
    body = json.loads(raw)
    if not isinstance(body, str):
        return body
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        parse = "import json,sys; from samcli.yamlhelper import yaml_parse; json.dump(yaml_parse(sys.stdin.read()), sys.stdout)"
        out = subprocess.run([_sam_python(), "-I", "-c", parse], input=body, check=True, capture_output=True, text=True)
        return json.loads(out.stdout)


def measure(template: dict) -> dict:
    """AWS's two counts for a processed (post-transform) template."""
    resources = template.get("Resources")
    if not isinstance(resources, dict) or not resources:
        raise ValueError("processed template has no Resources -- refusing to report an empty template as healthy")
    return {"bytes": len(json.dumps(template)) + AWS_BYTE_OVERHEAD, "resources": len(resources)}


def status_of(value: int, thresholds: tuple) -> str:
    for status, ceiling in zip(STATUSES, thresholds):
        if value < ceiling:
            return status
    return STATUSES[-1]


def overall_status(m: dict) -> str:
    return max(status_of(m["bytes"], BYTE_THRESHOLDS), status_of(m["resources"], RESOURCE_THRESHOLDS),
               key=STATUSES.index)


def deployed(stack: str, changeset: str | None = None) -> dict:
    args = ["cloudformation", "get-template", "--stack-name", stack, "--template-stage", "Processed",
            "--query", "TemplateBody", "--output", "json"]
    if changeset:
        args += ["--change-set-name", changeset]
    return measure(_body(_aws(*args)))


def _sam_python() -> str:
    explicit = os.environ.get("CAPACITY_SAM_PYTHON")
    if explicit:
        return explicit
    sam = shutil.which("sam")
    if sam:
        real = Path(os.path.realpath(sam))
        for candidate in (real.parent / "python", real.parent.parent / "libexec" / "bin" / "python"):
            if candidate.exists():
                return str(candidate)
    raise SystemExit("no Python with samtranslator found: install the SAM CLI or set CAPACITY_SAM_PYTHON")


def local_transform(template_path: Path, stub_code_uri: bool = True) -> tuple[dict, str]:
    with tempfile.TemporaryDirectory() as tmp:
        script, out = Path(tmp, "transform.py"), Path(tmp, "out.json")
        script.write_text(_TRANSFORM)
        subprocess.run([_sam_python(), "-I", str(script), str(template_path), str(out),
                        _STUB_CODE_URI if stub_code_uri else ""], check=True)
        result = json.loads(out.read_text())
    return result["template"], result["version"]


def report(stack: str, source: str, m: dict, baseline: dict | None) -> str:
    def block(title, used, limit, unit):
        return [f"{title}:", f"  Used:        {used:>11,}{unit}", f"  Limit:       {limit:>11,}{unit}",
                f"  Headroom:    {limit - used:>11,}{unit}", f"  Utilization: {used / limit:>11.2%}"]
    lines = ["INFRASTRUCTURE CAPACITY REPORT", "=" * 44, f"Stack:  {stack}", f"Source: {source}", ""]
    lines += block("Transformed template", m["bytes"], BYTE_LIMIT, " bytes") + [""]
    lines += block("CloudFormation resources", m["resources"], RESOURCE_LIMIT, "") + [""]
    if baseline:
        lines.append(f"Change vs deployed: {m['bytes'] - baseline['bytes']:+,} bytes, "
                     f"{m['resources'] - baseline['resources']:+,} resources")
    lines.append(f"Status: {overall_status(m)}  (bytes {status_of(m['bytes'], BYTE_THRESHOLDS)}, "
                 f"resources {status_of(m['resources'], RESOURCE_THRESHOLDS)})")
    lines.append("=" * 44)
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--env", default="dev", choices=("dev", "prod"))
    ap.add_argument("--stack", default="app", choices=("app", "data"),
                    help="app = template.yaml; data = template-data.yaml, the tables (Phase 6). Each stack has "
                         "its own 500-resource and 1 MB limits")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--changeset", help="report a proposed changeset (created, not yet executed)")
    mode.add_argument("--local", nargs="?", const="", help="transform locally (default: the stack's own template)")
    mode.add_argument("--calibrate", action="store_true", help="local transform of the deployed template vs AWS")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--fail-on", choices=("review", "block"), help="exit 2 at or above this status")
    a = ap.parse_args()
    stack = f"jb-stripe-link-{'stack' if a.stack == 'app' else 'data'}-{a.env}"
    if a.local == "":
        a.local = str(REPO / ("template.yaml" if a.stack == "app" else "template-data.yaml"))

    if a.calibrate:
        original = _aws("cloudformation", "get-template", "--stack-name", stack, "--template-stage", "Original",
                        "--query", "TemplateBody", "--output", "text")
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
            f.write(original)
        try:
            local, version = local_transform(Path(f.name), stub_code_uri=False)
        finally:
            os.unlink(f.name)
        aws_m, local_m = deployed(stack), measure(local)
        error = (local_m["bytes"] - aws_m["bytes"]) / aws_m["bytes"]
        result = {"stack": stack, "samtranslator": version, "aws": aws_m, "local": local_m,
                  "byte_error": local_m["bytes"] - aws_m["bytes"], "relative_error": error,
                  "resources_match": local_m["resources"] == aws_m["resources"]}
        print(json.dumps(result, indent=2) if a.json else
              f"{stack}: AWS {aws_m['bytes']:,} B / {aws_m['resources']} res; local (samtranslator {version}) "
              f"{local_m['bytes']:,} B / {local_m['resources']} res; error {result['byte_error']:+,} B "
              f"({error:+.4%}); resources {'match' if result['resources_match'] else 'DIFFER'}")
        return 0 if abs(error) <= 0.005 and result["resources_match"] else 2

    baseline = None
    if a.changeset:
        m, source = deployed(stack, a.changeset), f"changeset {a.changeset} (proposed, confirmed)"
        baseline = deployed(stack)
    elif a.local:
        template, version = local_transform(Path(a.local))
        m, source = measure(template), f"{a.local} (estimated, local samtranslator {version})"
        try:
            baseline = deployed(stack)
        except Exception:  # noqa: BLE001 - a stack not yet created has no baseline, which is not an error
            baseline = None
    else:
        m, source = deployed(stack), "deployed stack (confirmed)"

    status = overall_status(m)
    if a.json:
        print(json.dumps({"stack": stack, "source": source, **m, "status": status,
                          "baseline": baseline}, indent=2))
    else:
        print(report(stack, source, m, baseline))
    if a.fail_on and STATUSES.index(status) >= STATUSES.index(a.fail_on.upper()):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
