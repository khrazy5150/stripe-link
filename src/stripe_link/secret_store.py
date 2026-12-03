"""Read a platform secret: one SSM Parameter Store SecureString (migrated from Secrets Manager, 2026-12-03).

Every reader used to open its own Secrets Manager client. They now share this one transport and keep their
own parsing, caching and failure rules, which are deliberate and documented where they live (an unreadable
Stripe platform secret is "not configured", a missing Google credential is a named error, and so on).

Why SSM: Secrets Manager charged $0.40 a month per secret (24 secrets, ~$9.60/month) for features this
platform never used -- no rotation, and no code writes a secret at run time. A standard SecureString is free
to store and to read at this volume, and is encrypted with the AWS-managed `aws/ssm` KMS key, whose key
policy already lets account principals decrypt through SSM, so callers need only `ssm:GetParameter`.

Names are the old secret names with a leading slash: `jb/platform-stripe/dev` -> `/jb/platform-stripe/dev`,
`jb-cloudflare-api-token-dev` -> `/jb-cloudflare-api-token-dev`. `parameter_name` also accepts the old form,
and an old Secrets Manager ARN, so a stale configuration still finds its value.
"""
from __future__ import annotations

import os
import re
from typing import Any

_ARN = re.compile(r"^arn:aws[a-z-]*:secretsmanager:[^:]+:\d+:secret:(?P<name>.+)-[A-Za-z0-9]{6}$")


def parameter_name(ref: str) -> str:
    """The SSM parameter for a secret reference: a parameter name, an old secret name, or an old secret ARN."""
    ref = str(ref or "").strip()
    match = _ARN.match(ref)
    if match:
        ref = match.group("name")
    return ref if ref.startswith("/") else f"/{ref}"


def _region() -> str:
    return os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-west-2"


def read_secret(ref: str, *, client: Any = None) -> str:
    """The decrypted value. Raises whatever SSM raises (missing, denied, throttled): each caller decides what
    an unreadable secret means for it, exactly as it did with Secrets Manager."""
    if client is None:
        import boto3

        client = boto3.client("ssm", region_name=_region())
    response = client.get_parameter(Name=parameter_name(ref), WithDecryption=True)
    return str(response["Parameter"]["Value"])
