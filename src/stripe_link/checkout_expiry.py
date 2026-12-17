"""Closing one open Stripe Checkout Session on a tenant's account, for a cancelled webinar session
(plans/WEBINAR_SALES.md §5.7, §23.11). The Stripe half of `domain.session_notices.work_expiry`: used by
the request that cancels and by the sweep that finishes what that request could not.

It never alters a completed order and never refunds. What it adds to "expired or not" is one fact the
tenant needs: whether a payment went through AFTER the cancellation began.
"""
from __future__ import annotations

from typing import Any


def expire_checkout(tenant_id: str, mode: str, session_id: str, cancelled_at: int = 0, *, request=None,
                    credentials=None) -> Any:
    """`expired`; `left` for a session that is no longer open (lapsed, or completed before the
    cancellation); or `{amount_total, currency, paid_at, payment_intent}` for a paid one the tenant
    must review: paid at or after `cancelled_at`, or paid at a time Stripe does not give (`paid_at`
    0, which claims nothing about when). Raises when Stripe cannot be asked: the caller keeps the
    checkout as outstanding and asks again.

    The tenant's Stripe credentials are read here and nowhere earlier: once per checkout that is still
    outstanding, so a sweep with no such work never touches the keys table, the key or the secret.
    """
    from stripe_link.stripe_client import StripeApiError, stripe_request

    request = request or stripe_request
    api_key, stripe_account = (credentials or _credentials)(tenant_id, mode)
    if not api_key:
        raise RuntimeError("stripe_not_configured")
    common = {"api_key": api_key, "stripe_account": stripe_account}
    try:
        request("POST", f"/checkout/sessions/{session_id}/expire", **common)
        return "expired"
    except StripeApiError as exc:
        status = int(exc.status_code or 0)
        if status == 404:
            return "left"
        if status != 400:
            raise                     # Stripe's own trouble, a rate limit, a key problem: ask again later
    # Not open any more. Lapsed, or paid -- and if paid, when: read, never guessed. A failure to read
    # raises, so the question is asked again instead of being answered "left".
    session = request("GET", f"/checkout/sessions/{session_id}", **common) or {}
    if str(session.get("status") or "") != "complete" or str(session.get("payment_status") or "") != "paid":
        return "left"
    intent = str(session.get("payment_intent") or "")
    paid_at = 0
    if intent:
        charge = (request("GET", f"/payment_intents/{intent}", params={"expand[]": "latest_charge"}, **common)
                  or {}).get("latest_charge")
        paid_at = int((charge or {}).get("created") or 0) if isinstance(charge, dict) else 0
    if paid_at and cancelled_at and paid_at < int(cancelled_at):
        return "left"                 # an order completed before the cancellation: not this function's
    # Paid during the cancellation -- or paid at a time Stripe does not say (a subscription has no
    # payment intent here), which is reported as needing review and NOT as having completed during
    # the cancellation: `paid_at` stays 0 and every reader words it accordingly.
    return {"amount_total": int(session.get("amount_total") or 0), "currency": str(session.get("currency") or ""),
            "paid_at": paid_at, "payment_intent": intent}


def _credentials(tenant_id: str, mode: str) -> tuple[str, str]:
    from stripe_link.kms_secrets import KmsSecretCipher
    from stripe_link.repositories.documents import stripe_keys_repository
    from stripe_link.stripe_platform_secrets import checkout_credentials

    keys = stripe_keys_repository().get(tenant_id, mode=mode) or {}
    return checkout_credentials(tenant_id, mode, keys, KmsSecretCipher())
