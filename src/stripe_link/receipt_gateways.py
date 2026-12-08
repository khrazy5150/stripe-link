"""Production wiring for the receipts domain: SES, the notifications table, Stripe, the sender identity.

`domain/receipting/service.py` takes the outside world as plain callables (`Deps`); this is where the real
ones are built. Each import is lazy, so a function that never sends mail never loads the mailer.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from stripe_link.domain.receipting.service import Deps, PermanentDeliveryFailure

logger = logging.getLogger(__name__)

# How Stripe's PaymentIntent statuses read to recovery (plans/CUSTOMER_RECEIPTS.md §4). An upsell is
# confirmed OFF-session, so one that needs the buyer (requires_action) can never complete: it failed.
_FAILED = {"canceled", "requires_payment_method", "requires_action", "requires_confirmation"}


def send_receipt_email(**kwargs) -> dict[str, Any]:
    """The mailer, with "this address can never receive" told apart from a failure worth retrying."""
    from stripe_link.mailer import EmailError, send_email

    try:
        return send_email(**kwargs)
    except EmailError as exc:
        raise PermanentDeliveryFailure(str(exc)) from exc


def email_context(tenant_id: str, *, page_id: str = "", mode: str = "live") -> dict[str, str]:
    from handlers.stripe_webhook import load_tenant_email_context

    return load_tenant_email_context(tenant_id, page_id=page_id, mode=mode)


def notify(tenant_id: str, mode: str, record: dict[str, Any]) -> None:
    """Into the tenant's notifications, the path the orphan-charge detector uses. Logged either way."""
    level = logging.ERROR if record.get("severity") == "critical" else logging.WARNING
    logger.log(level, "RECEIPT NOTICE tenant=%s mode=%s %s: %s", tenant_id, mode, record.get("kind"), record.get("body"))
    if not os.environ.get("NOTIFICATIONS_TABLE"):
        return
    from stripe_link.repositories.documents import notifications_repository

    notifications_repository(mode=mode).put({"tenant_id": tenant_id, "document_type": "notification",
                                             "stripe_mode": mode, **record})


def find_upsell_payment(tenant_id: str, mode: str, attempt: dict[str, Any], *, stripe_repo=None,
                        secret_cipher=None, request=None) -> dict[str, Any]:
    """Look for an attempt's payment at Stripe. A persisted PaymentIntent id is retrieved directly
    (strongly consistent); otherwise search by the order id the charge was stamped with -- and a miss
    there is NOT proof, because Stripe's search index lags."""
    from stripe_link.stripe_client import stripe_request

    request = request or stripe_request
    if stripe_repo is None:
        from stripe_link.repositories.documents import stripe_keys_repository

        stripe_repo = stripe_keys_repository()
    if secret_cipher is None:
        from stripe_link.kms_secrets import KmsSecretCipher

        secret_cipher = KmsSecretCipher()
    from stripe_link.stripe_platform_secrets import checkout_credentials

    api_key, account = checkout_credentials(tenant_id, mode, stripe_repo.get(tenant_id, mode=mode) or {}, secret_cipher)
    if not api_key:
        return {"status": "error", "reason": "no_credentials"}
    session_id = str(attempt.get("checkout_session_id") or "")
    if session_id:
        return checkout_session_outcome(
            request("GET", f"/checkout/sessions/{session_id}", api_key=api_key, stripe_account=account,
                    params=[("expand[]", "payment_intent.latest_charge")]))
    pi_id = str(attempt.get("payment_intent_id") or "")
    if pi_id:
        intent = request("GET", f"/payment_intents/{pi_id}", api_key=api_key, stripe_account=account)
    else:
        order_id = str(attempt.get("order_id") or "")
        found = request("GET", "/payment_intents/search", api_key=api_key, stripe_account=account,
                        params={"query": f"metadata['order_id']:'{order_id}'", "limit": 5})
        intents = [i for i in (found or {}).get("data") or []
                   if str((i.get("metadata") or {}).get("order_id") or "") == order_id]
        if not intents:
            return {"status": "not_found"}
        # Succeeded wins: idempotency means at most one charge, but never let a stray failed one hide it.
        intent = next((i for i in intents if i.get("status") == "succeeded"), intents[0])
    status = str((intent or {}).get("status") or "")
    if status == "succeeded":
        return {"status": "succeeded", "payment_intent": intent}
    if status in _FAILED:
        return {"status": "failed", "payment_intent": intent}
    return {"status": "processing", "payment_intent": intent}


def checkout_session_outcome(session: dict[str, Any]) -> dict[str, Any]:
    """How a post-purchase Checkout Session ended, in recovery's vocabulary (plans/POST_PURCHASE_PAYMENT_PATHS
    .md §4d). Retrieved by id, so the answer is authoritative: paid -> succeeded; expired -> failed (the buyer
    never paid, nothing is owed); anything else -> still processing (open, or an async method settling)."""
    from stripe_link.domain.payment_methods import summarize

    session = session or {}
    status = str(session.get("status") or "")
    if status == "complete" and session.get("payment_status") in ("paid", "no_payment_required"):
        intent = session.get("payment_intent") if isinstance(session.get("payment_intent"), dict) else {
            "id": str(session.get("payment_intent") or "")}
        charge = intent.get("latest_charge") if isinstance(intent.get("latest_charge"), dict) else {}
        method = summarize(charge.get("payment_method_details"))
        return {"status": "succeeded", "payment_intent": intent, **({"payment_method": method} if method else {})}
    if status == "expired":
        return {"status": "failed", "reason": "checkout_expired"}
    return {"status": "processing"}


def after_upsell_recorded(order: dict[str, Any]) -> None:
    """What the inline upsell path does after recording: the ledger entry and the customer's history."""
    from stripe_link.upsell_recording import record_upsell_ledger_entry, update_customer_after_upsell_from_order

    record_upsell_ledger_entry(order)
    update_customer_after_upsell_from_order(order)


def delivery_deps() -> Deps:
    """What SENDING a receipt needs, and nothing else: a merchant resend has no payment to recover."""
    return Deps(mailer=send_receipt_email, email_context=email_context, notify=notify)


def production_deps() -> Deps:
    """Everything, for the sweep: delivery plus upsell payment recovery."""
    deps = delivery_deps()
    deps.find_upsell_payment = find_upsell_payment
    deps.after_upsell_recorded = after_upsell_recorded
    return deps
