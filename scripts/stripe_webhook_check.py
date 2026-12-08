#!/usr/bin/env python3
"""Stripe's webhook endpoints vs the registry (docs/STRIPE_WEBHOOK_ENDPOINTS.md). Read-only.

A signing secret belongs to the ENDPOINT, and Stripe never shows it again after creation, so the failure
this codebase keeps meeting is an endpoint nobody holds the secret for: it delivers alongside the right
one, and every one of its deliveries is refused as `invalid_signature`. It has happened three times
(2026-10-12 a live endpoint carrying test traffic; 2026-10-13 stripe-cart's per-tenant endpoints;
2026-12-06 a second, test-mode Connect endpoint on dev's URL). Each time the evidence was a log timeline,
found after the fact. This compares what Stripe has registered with what we expect, before that:

  * an endpoint Stripe has that the registry doesn't (a stray signer, or a dead host);
  * a registered endpoint Stripe doesn't have (events not arriving at all);
  * more than one endpoint on one URL (two signers, one stored secret);
  * a registered endpoint whose secret slots are empty in /jb/platform-stripe/<env>.

It cannot check that a stored secret is the RIGHT one -- Stripe does not return secrets. The webhook
function's own `invalid_signature` log line is the evidence for that.

Usage: scripts/stripe_webhook_check.py   (exit 1 if anything is reported)
The platform's keys are read from /jb/platform-stripe/prod; dev's parameter holds the same account's keys.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.request

import boto3

REGION = os.environ.get("AWS_REGION", "us-west-2")

# (livemode, url) -> (environment whose secret it is, the payload keys its secret fills, connect?)
# Keep in step with docs/STRIPE_WEBHOOK_ENDPOINTS.md.
REGISTRY: dict[tuple[bool, str], tuple[str, tuple[str, ...], bool]] = {
    (True, "https://dev.juniorbay.com/webhook/stripe-preview"):
        ("dev", ("whsec_preview_test", "whsec_preview_live"), True),
    (True, "https://prod.juniorbay.com/webhook/stripe-preview"):
        ("prod", ("whsec_preview_test", "whsec_preview_live"), True),
    (True, "https://prod.juniorbay.com/webhook/platform-billing"):
        ("prod", ("whsec_platform_billing_live",), False),
    (False, "https://dev.juniorbay.com/webhook/platform-billing"):
        ("dev", ("whsec_platform_billing_test",), False),
}


def _payload(ssm, env: str) -> dict:
    return json.loads(ssm.get_parameter(Name=f"/jb/platform-stripe/{env}", WithDecryption=True)["Parameter"]["Value"])


def _endpoints(api_key: str) -> list[dict]:
    out, after = [], ""
    while True:
        url = "https://api.stripe.com/v1/webhook_endpoints?limit=100" + (f"&starting_after={after}" if after else "")
        req = urllib.request.Request(url, headers={
            "Authorization": "Basic " + base64.b64encode(f"{api_key}:".encode()).decode()})
        page = json.load(urllib.request.urlopen(req, timeout=20))
        out += page["data"]
        if not page.get("has_more"):
            return out
        after = page["data"][-1]["id"]


def problems(endpoints: list[dict], payloads: dict[str, dict]) -> list[str]:
    found, seen = [], {}
    for e in endpoints:
        key = (bool(e["livemode"]), e["url"])
        seen.setdefault(key, []).append(e)
        mode = "live" if e["livemode"] else "test"
        if key not in REGISTRY:
            found.append(f"UNREGISTERED {mode} {e['id']} {e['url']} ({e.get('description') or 'no description'}): "
                         "a signer nobody holds the secret for, or a dead host")
        elif e.get("status") != "enabled":
            found.append(f"DISABLED {mode} {e['id']} {e['url']}: Stripe has stopped delivering")
        elif (e.get("application") is not None) != REGISTRY[key][2]:
            found.append(f"WRONG SCOPE {mode} {e['id']} {e['url']}: expected "
                         f"{'Connect' if REGISTRY[key][2] else 'platform account'} events")
    for key, (env, slots, _connect) in REGISTRY.items():
        mode = "live" if key[0] else "test"
        if key not in seen:
            found.append(f"MISSING {mode} {key[1]}: registered here, not in Stripe -- these events never arrive")
        elif len(seen[key]) > 1:
            found.append(f"DUPLICATE {mode} {key[1]}: {len(seen[key])} endpoints "
                         f"({', '.join(e['id'] for e in seen[key])}) -- at most one secret can match")
        empty = [s for s in slots if not str(payloads[env].get(s) or "")]
        if key in seen and empty:
            found.append(f"NO SECRET {mode} {key[1]}: {', '.join(empty)} empty in /jb/platform-stripe/{env} "
                         "-- every delivery answers 500")
    return found


def main() -> int:
    ssm = boto3.client("ssm", region_name=REGION)
    payloads = {env: _payload(ssm, env) for env in ("dev", "prod")}
    endpoints = _endpoints(payloads["prod"]["sk_test"]) + _endpoints(payloads["prod"]["sk_live"])
    if not endpoints:
        print("Stripe returned no endpoints at all -- refusing to call that healthy")
        return 1
    found = problems(endpoints, payloads)
    print(f"{len(endpoints)} Stripe webhook endpoints, {len(REGISTRY)} registered")
    for line in found:
        print("  " + line)
    print("OK" if not found else f"{len(found)} problem(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
