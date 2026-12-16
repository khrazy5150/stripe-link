import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from base64 import b64encode
from typing import Any, Callable
from urllib.request import Request, urlopen

from stripe_link.common import error_response, header_value, json_response
from stripe_link.domain.cart import mark_converted as mark_cart_converted
from stripe_link.domain.bnpl import apply_capability_statuses
from stripe_link.domain.booking import (
    appointment_line_from_purchase,
    appointment_price,
    appointment_service_id,
    appointment_service_name,
    appointment_total_amount,
    compensation_snapshot,
    group_purchased_service_lines,
    recurring_purchased_lines,
    no_booking_invoice_line,
)
from stripe_link.domain.booking_credits import (
    EntitlementError, build_entitlement, entitlement_id_for, refill,
)
from stripe_link.domain.documents import DocumentValidationError, validate_appointment, validate_coupon_redemption_document
from stripe_link.domain.downloads import digital_download_links
from stripe_link.domain.fees import cached_billing_config, calculate_price, settled_breakdown
from stripe_link.delegation import apply_delegation
from stripe_link.domain import cogs, shipping_scope
from stripe_link.domain.ledger import (
    dispute_entry_from_event,
    refund_entry as build_ledger_refund_entry,
    sale_entry,
    sale_entry_from_order,
)
from stripe_link.domain.purchase_lookup import order_contact_keys as _order_contact_keys
from stripe_link.domain.receipts import receipt_content, tip_renewal_content
from stripe_link.domain import webinar_sales
from stripe_link.domain.receipting.model import is_confirmed_checkout
from stripe_link.domain.receipting.service import record_checkout
from stripe_link.domain.shipping_charges import buyer_paid_shipping
from stripe_link.domain.shipping_quotes import agreed_shipping
from stripe_link.domain.shipping import (
    destination_address_from_invoice,
    destination_address_from_session,
)
from stripe_link.domain.silo_routing import event_belongs_here, resolve_event_silo, routing_log
from stripe_link.silo import current_silo
from stripe_link.domain.tips import manage_token_doc
from stripe_link.domain.reminders import plan_reminders
from stripe_link.domain.review_invites import plan_invite
from stripe_link.domain.refund_ledger import (build_refund_entry, initial_payment_aggregates, set_refund_aggregates,
                                              unconfirmed_payment_aggregates)
from stripe_link.mailer import send_email
from stripe_link.domain.invoicing import invoice_paid_tenant_email
from stripe_link.sender_identity import sending_identity, site_organization
from stripe_link.domain.coupon_grants import is_grant_code
from stripe_link.domain.coupon_redemptions import amounts_from_session, redemption_document
from stripe_link.repositories.documents import (
    RepositoryError,
    appointments_repository,
    booking_credits_repository,
    calendar_connections_repository,
    carts_repository,
    coupon_grants_repository,
    coupon_redemptions_repository,
    coupons_repository,
    customers_repository,
    dynamodb_safe_document,
    with_tenant_mode_keys,
    fulfillers_repository,
    invoices_repository,
    ledger_repository,
    notifications_repository,
    orders_repository,
    platform_config_repository,
    products_repository,
    refunds_repository,
    review_invites_repository,
    tip_tokens_repository,
    services_repository,
    sites_repository,
    stripe_keys_repository,
    tenant_profiles_repository,
    shipping_quotes_repository,
    user_profiles_repository,
    webhook_events_repository,
)
from stripe_link.domain.connect_sync import (
    business_profile_seed,
    compute_site_eligibility,
    connect_state_fields,
    seed_business_identity,
    site_domain_verified,
)
from stripe_link.kms_secrets import KmsSecretCipher
from stripe_link.stripe_client import stripe_request
from stripe_link.stripe_platform_secrets import checkout_credentials
from stripe_link.stripe_platform_secrets import get_platform_webhook_secret


SIGNATURE_TOLERANCE_SECONDS = 300


def _request_body(event: dict[str, Any]) -> str:
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        return base64.b64decode(body).decode("utf-8")
    return str(body)


def _webhook_kind(event: dict[str, Any]) -> str:
    """Always "preview": `/webhook/stripe-preview` is the only Connect route (docs/STRIPE_WEBHOOK_ENDPOINTS.md).
    The "stable" `/webhook/stripe` route was removed 2026-12-08: no secret was ever stored for it and nothing
    in Stripe pointed at it, so it could only answer 500. The kind still names the secret slot."""
    return "preview"


def _mode_from_livemode(stripe_event: dict[str, Any]) -> str:
    """A Stripe event's mode IS its `livemode` flag — the deployment no longer decides it
    (plans/STRIPE_MODE_DECOUPLING.md P3). One prod endpoint handles both test and live events."""
    return "live" if stripe_event.get("livemode") else "test"


def _parse_signature_header(signature_header: str) -> tuple[int, list[str]]:
    timestamp = 0
    signatures: list[str] = []
    for part in signature_header.split(","):
        key, _, value = part.partition("=")
        if key == "t":
            try:
                timestamp = int(value)
            except ValueError:
                timestamp = 0
        elif key == "v1" and value:
            signatures.append(value)
    return timestamp, signatures


def _signature_check(
    *,
    body: str,
    signature_header: str,
    secret: str,
    now_fn: Callable[[], int] = lambda: int(time.time()),
) -> dict[str, Any]:
    """`{ok, reason, age_seconds, signature_matched}` — WHY a signature failed, not merely that it did.

    The old version returned a bare bool and the caller logged
    `"secret mismatch or stale timestamp"`: one guessed message covering two problems with completely
    different fixes. Measured 2026-10-12, that guess left 16 dropped test-mode events a day in both silos
    with no way to tell which half was wrong without reasoning from retry counts.

    **The HMAC is computed even when the timestamp is stale**, which is the whole point:

    * `stale_timestamp` + `signature_matched: True` — **our secret is correct.** This is a late or
      retried delivery, and the 300s tolerance is what refused it. Nothing to fix in Secrets Manager;
      the question is why delivery is slow, or whether a first failure has left a pool of doomed retries.
    * `stale_timestamp` + `signature_matched: False` — the secret is wrong *and* it is a retry.
    * `secret_mismatch` — a fresh delivery our secret cannot verify. This is the one a redeploy or a
      Secrets Manager update fixes.

    **A stale signature is still rejected**, matched or not. The tolerance is replay protection, not a
    diagnostic, and knowing why we refused is not a reason to stop refusing.
    """
    timestamp, signatures = _parse_signature_header(signature_header)
    if not timestamp or not signatures:
        return {"ok": False, "reason": "malformed_signature_header",
                "age_seconds": 0, "signature_matched": False}

    signed_payload = f"{timestamp}.{body}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    matched = any(hmac.compare_digest(expected, signature) for signature in signatures)
    age = int(now_fn()) - timestamp

    if abs(age) > SIGNATURE_TOLERANCE_SECONDS:
        return {"ok": False, "reason": "stale_timestamp", "age_seconds": age,
                "signature_matched": matched}
    return {"ok": matched, "reason": "" if matched else "secret_mismatch",
            "age_seconds": age, "signature_matched": matched}


def _signature_is_valid(
    *,
    body: str,
    signature_header: str,
    secret: str,
    now_fn: Callable[[], int] = lambda: int(time.time()),
) -> bool:
    """The bool form, kept for `platform_billing_webhook` which has no use for the reason."""
    return bool(_signature_check(body=body, signature_header=signature_header,
                                 secret=secret, now_fn=now_fn)["ok"])


def _metadata_tenant_id(stripe_event: dict[str, Any]) -> str:
    data_object = ((stripe_event.get("data") or {}).get("object") or {})
    metadata = data_object.get("metadata") if isinstance(data_object, dict) else {}
    if not isinstance(metadata, dict):
        return ""
    return str(metadata.get("tenant_id") or metadata.get("client_id") or "").strip()


def _event_data_object(stripe_event: dict[str, Any]) -> dict[str, Any]:
    data_object = ((stripe_event.get("data") or {}).get("object") or {})
    return data_object if isinstance(data_object, dict) else {}


def _reloaded_webhook_secret(loader, kind: str, mode: str) -> str | None:
    """The signing secret, re-read from source. `None` if this loader cannot re-read.

    Injected loaders (tests, and any caller supplying its own) take `(kind, mode)` and hold no cache, so
    there is nothing stale for them to refresh -- a TypeError here means the question did not apply.
    """
    try:
        return loader(kind, mode, refresh=True)
    except TypeError:
        return None


def _signature_detail(check: dict[str, Any]) -> str:
    """One sentence naming the cause AND the fix, because the point of separating them is to act.

    `stale_timestamp` with a matching signature is the counter-intuitive one and gets said plainly: the
    secret is right, so nobody should go looking in Secrets Manager for a problem that is not there.
    """
    reason, age = check.get("reason"), int(check.get("age_seconds") or 0)
    if reason == "stale_timestamp" and check.get("signature_matched"):
        return (f"SECRET IS CORRECT -- delivery was {age}s old, past the {SIGNATURE_TOLERANCE_SECONDS}s "
                f"tolerance. A late or retried delivery, not a configuration problem.")
    if reason == "stale_timestamp":
        return (f"secret does not match AND the delivery was {age}s old "
                f"(past the {SIGNATURE_TOLERANCE_SECONDS}s tolerance)")
    if reason == "secret_mismatch":
        return "secret does not match this endpoint's signing secret (delivery was fresh)"
    return str(reason or "signature could not be verified")


def _reject(reason: str, *, kind: str = "", mode: str = "", stripe_event: Any = None,
            detail: str = "") -> None:
    """Say why a webhook was turned away, on ONE line, before returning the error.

    Every rejection below this point used to be silent. `error_response` does not log, and the signature
    check runs before the first structured log line, so a refused event left nothing behind but Lambda's
    own START/END/REPORT. The consequence, measured 2026-10-07: Stripe retried LIVE events against both
    deployments for nine days, counted 364 failures, disabled both endpoints, and the first anyone knew
    was an email from Stripe. CloudWatch held 2,021 invocations and not one line saying any of them had
    been refused.

    Shaped like `silo_routing` so both can be queried the same way, and carrying the event id so a line
    here can be matched against Stripe's own delivery log.
    """
    event = stripe_event if isinstance(stripe_event, dict) else {}
    print(json.dumps({"webhook_rejected": {
        "reason": reason,
        "kind": kind,
        "mode": mode,
        "event_id": str(event.get("id") or ""),
        "event_type": str(event.get("type") or ""),
        "livemode": bool(event.get("livemode")),
        "account": str(event.get("account") or ""),
        **({"detail": detail} if detail else {}),
    }}))


def handler(
    event,
    context,
    *,
    repository=None,
    checkout_sessions_table=None,
    orders_table=None,
    customers_repo=None,
    invoices_repo=None,
    notifications_repo=None,
    products_repo=None,
    refunds_repo=None,
    webhook_events_repo=None,
    orders_repo=None,
    # A chargeback is a financial event and appends a ledger entry (PRD Phase 5). Injectable like every
    # other repo here; `record_dispute_ledger_entry` builds its own from LEDGER_TABLE when this is None.
    ledger_repo=None,
    # Tests short-circuit the balance-transaction lookup the way `line_items_fetcher` does.
    actual_fees_fetcher=None,
    refunds_fetcher=None,
    user_profiles_repo=None,
    sites_repo=None,
    tip_tokens_repo=None,
    grants_repo=None,
    coupons_repo=None,
    redemptions_repo=None,
    webhook_secret_loader: Callable[[str, str], str | None] = get_platform_webhook_secret,
    now_fn: Callable[[], int] = lambda: int(time.time()),
    billing_config_loader: Callable[[], dict[str, Any]] | None = None,
    receipt_mailer: Callable[..., Any] | None = None,
    email_context_loader: Callable[..., dict[str, str]] | None = None,
    secret_cipher=None,
    line_items_fetcher: Callable[..., list[dict[str, Any]]] | None = None,
    # A post-purchase checkout settles onto the ORIGINAL order's receipt group (plans/POST_PURCHASE_PAYMENT_
    # PATHS.md §4c). Injectable so tests use the in-memory store; built from RECEIPTS_TABLE when None.
    receipts=None,
    receipt_deps=None,
    # Where a webinar session's sales are counted (plans/WEBINAR_SALES.md §9.3). Built from EVENTS_TABLE
    # when None; the in-memory store in tests.
    sittings=None,
):
    # THE SCHEDULED SWEEP, not a webhook. EventBridge delivers a bare event with no httpMethod, so this
    # must be answered before anything reads one -- and it shares this function rather than owning one
    # because the stack is at CloudFormation's 1MB transform limit, and because this IS the right home:
    # the sweep does exactly what this handler does to every other sale (read the charge's balance
    # transaction, replace the estimate), for the one sale path no webhook ever follows.
    # plans/FEE_RECONCILIATION.md Phase 1.
    if str((event or {}).get("source") or "") == "aws.events":
        return scheduled_sweeps(event, context)

    method = event.get("httpMethod", "")
    if method == "OPTIONS":
        return json_response({})
    if method != "POST":
        _reject("method_not_allowed", detail=str(method))
        return error_response("Method not allowed.", 405, code="method_not_allowed")

    kind = _webhook_kind(event)
    body = _request_body(event)

    # Derive the mode from the event's own `livemode`. Parse first (unverified) purely to read livemode and
    # pick the matching per-mode signing secret; the signature is verified against that secret below, so a
    # tampered body still fails.
    #
    # The event is then processed only if this deployment OWNS that mode -- test belongs to sandbox, live to
    # production (plans/SILO_MODEL.md, author 2026-09-26). The P3 note that used to sit here said one prod
    # endpoint should handle both; that was decided before the silo was a modeled concept, and it is what
    # put a sandbox tenant's orders in jb-orders-prod while their products, upsells and dashboard all lived
    # in dev. Stripe's test Connect endpoint now points at the sandbox stack; this guard is the same rule in
    # code, so a configuration that drifts again cannot silently refill the wrong table.
    try:
        stripe_event = json.loads(body)
    except json.JSONDecodeError as exc:
        _reject("invalid_json", kind=kind, detail=str(exc)[:120])
        return error_response(f"Invalid JSON body: {exc}", 400, code="invalid_json")
    if not isinstance(stripe_event, dict):
        _reject("payload_not_an_object", kind=kind)
        return error_response("Stripe webhook payload must be an object.", 400, code="invalid_json")

    mode = _mode_from_livemode(stripe_event)
    secret = webhook_secret_loader(kind, mode)
    if not secret:
        # The one rejection a redeploy can fix, and the one most likely to hit a whole mode at once.
        _reject("signing_secret_not_configured", kind=kind, mode=mode, stripe_event=stripe_event)
        return error_response(
            f"Stripe {kind} webhook signing secret is not configured for {mode}.",
            500,
            code="webhook_secret_not_configured",
        )

    signature_header = header_value(event, "Stripe-Signature")
    check = _signature_check(body=body, signature_header=signature_header, secret=secret, now_fn=now_fn)

    # THE OTHER MODE'S SECRET, when this one does not verify. The secret is decided by WHICH ENDPOINT
    # delivered the event; `mode` here is decided by the EVENT's `livemode`, and those are not the same
    # thing. A connected account that authorised through LIVE OAuth and then works in test mode produces
    # `livemode: false` events that the LIVE endpoint delivers, signed with the LIVE secret.
    #
    # Measured 2026-10-12: production verified 0 of 36 such events -- its only Connect source is a
    # live-mode endpoint carrying test traffic -- while dev saw every event twice, once from each
    # endpoint, passing the one it could match and rejecting its twin a second later.
    #
    # This does not weaken verification. Both candidates are OUR OWN endpoint secrets, and an event that
    # matches neither is still refused. It only stops us assuming which of our endpoints sent it.
    if not check["ok"] and check["reason"] == "secret_mismatch":
        other_mode = "live" if mode == "test" else "test"
        other = webhook_secret_loader(kind, other_mode)
        if other and other != secret:
            cross = _signature_check(body=body, signature_header=signature_header, secret=other,
                                     now_fn=now_fn)
            if cross["ok"]:
                # LOGGED, because a silent cross-mode match hides a real fact about the deployment: an
                # endpoint registered in one mode is carrying the other mode's traffic. The event's own
                # `mode` is unchanged below -- only the SECRET came from elsewhere, and routing must keep
                # following `livemode`.
                print(json.dumps({"webhook_secret_cross_mode": {
                    "kind": kind, "event_mode": mode, "secret_mode": other_mode,
                    "event_id": str(stripe_event.get("id") or ""),
                    "event_type": str(stripe_event.get("type") or "")}}))
                secret, check = other, cross
    if not check["ok"]:
        # A ROTATED secret is indistinguishable from a forged one here, so re-read Secrets Manager once
        # before refusing. The cache has no TTL and the sweeps keep this container warm for hours, so
        # without this an endpoint recreated in Stripe keeps failing against the old secret long after the
        # new one is saved -- and every failure counts toward Stripe disabling the endpoint again.
        # A STALE TIMESTAMP IS NOT A ROTATED SECRET. Re-reading Secrets Manager cannot help a delivery
        # that is simply too old, and doing it on every retry turns a pool of doomed retries into a pool
        # of doomed retries plus a GetSecretValue each. Only ask when the signature itself did not match.
        refreshed = (_reloaded_webhook_secret(webhook_secret_loader, kind, mode)
                     if signature_header and not check["signature_matched"] else None)
        if refreshed and refreshed != secret and _signature_is_valid(
                body=body, signature_header=signature_header, secret=refreshed, now_fn=now_fn):
            print(json.dumps({"webhook_secret_refreshed": {"kind": kind, "mode": mode,
                                                           "event_id": str(stripe_event.get("id") or "")}}))
            secret = refreshed
        else:
            # THE ONE THAT COST NINE DAYS. A stored secret that does not match the endpoint's own rejects
            # every event of that mode, identically and forever, and said nothing at all.
            _reject("invalid_signature", kind=kind, mode=mode, stripe_event=stripe_event,
                    detail=("no Stripe-Signature header" if not signature_header
                            else _signature_detail(check)))
            return error_response("Stripe webhook signature verification failed.", 400, code="invalid_signature")

    account_id = str(stripe_event.get("account") or "").strip()
    tenant_document = None
    if account_id:
        try:
            tenant_document = (repository or stripe_keys_repository()).find_by_connect_account_id(account_id, mode)
        except RepositoryError as exc:
            _reject("tenant_lookup_failed", kind=kind, mode=mode, stripe_event=stripe_event,
                    detail=str(exc)[:120])
            return error_response(str(exc), 500, code="repository_error")

    tenant_id = str((tenant_document or {}).get("tenant_id") or "").strip() or _metadata_tenant_id(stripe_event)
    event_type = stripe_event.get("type")
    event_id = str(stripe_event.get("id") or "").strip()

    # Idempotency: Stripe redelivers events; skip any we've already processed.
    events_repo = webhook_events_repo or (webhook_events_repository() if os.environ.get("WEBHOOK_EVENTS_TABLE") else None)
    if event_id and events_repo:
        try:
            if events_repo.get(event_id):
                return json_response({
                    "received": True,
                    "duplicate": True,
                    "webhook": {"event_id": event_id, "type": event_type, "tenant_id": tenant_id},
                })
        except RepositoryError:
            events_repo = None  # never block processing on the idempotency store

    # S3/S4: resolve which SILO owns this event, log it, and keep only what is ours.
    #
    # Every silo registers its own Connect endpoint in both modes, so every endpoint receives every event
    # and each deployment filters for itself. Routing is by SILO, not by mode: a sandbox tenant's LIVE
    # sale belongs in the sandbox silo's tables under ORDER#live#, not in production's
    # (plans/SILO_MODEL.md, author 2026-09-26).
    silo_resolution = resolve_event_silo(
        stripe_event,
        this_silo=current_silo(),
        holds_order=_order_holder(tenant_id, orders_repo),
    )
    print(json.dumps(routing_log(stripe_event, silo_resolution, this_silo=current_silo())))

    belongs, why_not = event_belongs_here(silo_resolution, current_silo(), mode)
    if not belongs:
        # 200, not an error: a foreign event is somebody else's, not a failure, and the silo that owns it
        # has its own copy from its own endpoint. A 4xx would make Stripe retry this forever.
        return json_response({"received": True, "processed": False, "reason": why_not,
                              "resolved_silo": silo_resolution.get("silo", "")})

    persistence = {}
    if event_type == "charge.refunded" and tenant_id:
        persistence = reconcile_charge_refunded(
            stripe_event, tenant_id=tenant_id, mode=mode, orders_repo=orders_repo, refunds_repo=refunds_repo,
            # The payload has no `charge.refunds` on this API version, so listing them needs the tenant's
            # own credentials -- the same ones the fee lookup resolves, threaded the same way.
            stripe_repo=repository, secret_cipher=secret_cipher, refunds_fetcher=refunds_fetcher, now_fn=now_fn,
        )
        _count_webinar_refund(persistence, tenant_id=tenant_id, orders_repo=orders_repo, sittings=sittings,
                              livemode=bool(_event_data_object(stripe_event).get("livemode")))
    elif event_type == "charge.dispute.created" and tenant_id:
        persistence = reconcile_dispute(stripe_event, tenant_id=tenant_id, mode=mode,
                                        orders_repo=orders_repo, ledger_repo=ledger_repo, now_fn=now_fn)
    elif (event_type == "checkout.session.completed" and tenant_id
          and str((_event_data_object(stripe_event).get("metadata") or {}).get("post_purchase") or "") == "checkout"):
        # NOT A NEW ORDER: the buyer paid for an additional purchase on the order they already have, because
        # nothing reusable was saved the first time (Klarna, Affirm...). The attempt written before they left
        # holds the order; this only confirms it was paid.
        persistence = settle_post_purchase_checkout(
            _event_data_object(stripe_event), tenant_id=tenant_id, mode=mode,
            actual_fees=_actual_fees_for_session(
                _event_data_object(stripe_event), tenant_id, repository=repository,
                secret_cipher=secret_cipher, fetcher=actual_fees_fetcher),
            receipts=receipts, deps=receipt_deps, now_fn=now_fn)
    elif event_type == "checkout.session.completed" and tenant_id:
        session = _event_data_object(stripe_event)
        session_metadata = session.get("metadata") or {}
        appointment_id = str(session_metadata.get("appointment_id") or "").strip()
        service_id = str(session_metadata.get("service_id") or "").strip()
        if appointment_id:
            persistence = persist_appointment_paid(
                stripe_event, tenant_id=tenant_id, appointment_id=appointment_id, mode=mode,
                notifications_repo=notifications_repo, now_fn=now_fn, billing_config_loader=billing_config_loader,
            )
        else:
            # Fetch the session's line items so an opted-in order bump is itemized on the order (P2). The
            # webhook event never carries line items; best-effort, so a failure just drops the itemization.
            session_line_items = _fetch_line_items_for_session(
                session, tenant_id,
                repository=repository,
                secret_cipher=secret_cipher,
                fetcher=line_items_fetcher,
            )
            # The REAL Stripe fee for this charge, so the order's payout is not a cent or two light
            # (PRD Phase 1 hygiene: "reconcile the estimated stripe_fee/net_payout to the actual value
            # from the charge's balance transaction"). Best-effort; the estimate stands on any failure.
            actual_fees = _actual_fees_for_session(
                session, tenant_id,
                repository=repository,
                secret_cipher=secret_cipher,
                fetcher=actual_fees_fetcher,
            )
            persistence = persist_checkout_session_completed(
                stripe_event,
                tenant_id=tenant_id,
                mode=mode,
                actual_fees=actual_fees,
                checkout_sessions_table=checkout_sessions_table,
                orders_table=orders_table,
                orders_repo=orders_repo,
                customers_repo=customers_repo,
                invoices_repo=invoices_repo,
                notifications_repo=notifications_repo,
                products_repo=products_repo,
                user_profiles_repo=user_profiles_repo,
            now_fn=now_fn,
                billing_config_loader=billing_config_loader,
                receipt_mailer=receipt_mailer,
                email_context_loader=email_context_loader,
                line_items=session_line_items,
            )
            # A paid service-offer purchase (pay_then_book) also creates an awaiting_schedule
            # appointment the customer schedules later (STORY-5.1 / STORY-6.2).
            if service_id and str(session_metadata.get("booking_flow") or "pay_then_book") == "pay_then_book":
                persist_service_purchase(
                    stripe_event, tenant_id=tenant_id, mode=mode,
                    order_id=str((persistence or {}).get("order_id") or ""),
                    invoices_repo=invoices_repo, notifications_repo=notifications_repo, now_fn=now_fn,
                )
        # Which recipient of a targeted campaign actually used their code. Best-effort and last: a
        # tenant's campaign view is worth nothing if counting a redemption can cost them the order.
        try:
            record_coupon_redemption(
                str(session_metadata.get("coupon_code") or ""),
                tenant_id=tenant_id, mode=mode, session=session,
                coupons_repo=coupons_repo, grants_repo=grants_repo, redemptions_repo=redemptions_repo,
                now_fn=now_fn,
            )
        except Exception as exc:  # noqa: BLE001 - never fail the webhook over a campaign statistic
            print(f"[webhook] coupon redemption not recorded: {type(exc).__name__}: {exc}")
        _count_webinar_purchase(session, persistence, tenant_id=tenant_id, mode=mode, sittings=sittings,
                                now=int(now_fn()))
    elif event_type and event_type.startswith("invoice.") and tenant_id:
        persistence = persist_invoice_event(
            stripe_event, tenant_id=tenant_id, event_type=event_type, mode=mode,
            invoices_repo=invoices_repo, notifications_repo=notifications_repo,
            # The same injected mailer the receipts use, so a test that forgets to pass one still cannot
            # reach SES -- the suite has emailed real people before.
            mailer_send=receipt_mailer,
            now_fn=now_fn, billing_config_loader=billing_config_loader,
        )
        # A recurring SERVICE renews here too, and this is the moment its booking credits come back
        # (plans/RECURRING_SERVICES.md §4b). Gated on `invoice.paid` specifically: an invoice that merely
        # EXISTS has not been paid for, and granting visits against an unpaid renewal is giving them away.
        if event_type == "invoice.paid":
            try:
                refresh_booking_credits(stripe_event, tenant_id=tenant_id, mode=mode, now_fn=now_fn)
            except Exception as exc:  # noqa: BLE001 - never fail the webhook over credits
                print(f"[webhook] booking credits not refreshed: {type(exc).__name__}: {exc}")
            # A renewal is another month of product to ship or another visit to schedule, so it becomes a
            # real ORDER -- persist_invoice_event above only tracks invoices we created, which a Stripe
            # cycle invoice never is, so every renewal used to land nowhere at all.
            renewal_order = persist_subscription_renewal(
                stripe_event, tenant_id=tenant_id, mode=mode,
                orders_repo=orders_repo, notifications_repo=notifications_repo,
                now_fn=now_fn, billing_config_loader=billing_config_loader,
                receipt_mailer=receipt_mailer, email_context_loader=email_context_loader,
            )
            if renewal_order.get("status") == "stored":
                persistence = {**(persistence or {}), "renewal_order": renewal_order}
        # A REPEATING TIP renews here, and this is the only moment the supporter hears from us about it.
        if tip_tokens_repo is None and os.environ.get("CARTS_TABLE"):
            tip_tokens_repo = tip_tokens_repository(mode=mode)
        renewal = notify_tip_renewal(
            stripe_event, tenant_id=tenant_id, event_type=event_type, mode=mode,
            tip_tokens_repo=tip_tokens_repo, mailer_send=receipt_mailer,
            context_loader=email_context_loader, now_fn=now_fn,
        )
        if renewal.get("status") == "sent":
            persistence = {**(persistence or {}), "tip_renewal": renewal}
    elif event_type == "tax.settings.updated" and tenant_document:
        persistence = reconcile_tax_settings_updated(
            stripe_event, mode=mode, tenant_document=tenant_document,
            stripe_keys_repo=(repository or stripe_keys_repository()), now_fn=now_fn,
        )
    elif event_type == "account.updated" and tenant_document:
        persistence = reconcile_account_updated(
            stripe_event, mode=mode, tenant_document=tenant_document,
            stripe_keys_repo=(repository or stripe_keys_repository()),
            user_profiles_repo=user_profiles_repo, sites_repo=sites_repo, now_fn=now_fn,
        )

    if event_id and events_repo:
        try:
            events_repo.put(dynamodb_safe_document({
                "schema_version": "2026-05-29",
                "document_type": "webhook_event",
                "event_id": event_id,
                "event_type": event_type or "",
                "tenant_id": tenant_id,
                "processed_at": int(now_fn()),
                "result": persistence,
                "payload": stripe_event,
            }))
        except RepositoryError:
            pass

    return json_response({
        "received": True,
        "webhook": {
            "kind": kind,
            "mode": mode,
            "event_id": stripe_event.get("id", ""),
            "type": stripe_event.get("type", ""),
            "api_version": stripe_event.get("api_version", ""),
            "livemode": bool(stripe_event.get("livemode")),
            "connect_account_id": account_id,
            "tenant_id": tenant_id,
            "tenant_status": "resolved" if tenant_id else "unknown",
            "persistence": persistence,
        },
    })


def _order_holder(tenant_id: str, orders_repo):
    """"Do I already hold this order?" -- the S3 fallback for records written before stamping existed.

    Returns None when it cannot be asked, rather than a function that always says no: "I do not hold it"
    and "I could not look" are different answers, and only the first is evidence.
    """
    if not tenant_id or orders_repo is None:
        return None

    def holds(order_id: str) -> bool:
        try:
            return bool(orders_repo.get(tenant_id, order_id))
        except Exception:  # noqa: BLE001 - a lookup that fails must never decide a silo
            return False

    return holds


def _owner_user_profile(user_profiles_repo, tenant_id: str) -> dict[str, Any] | None:
    """The tenant owner's user_profile — the NAP seed target. Self-registered owners have user_id == tenant_id
    (auth.py), which covers today's accounts; if that's absent we don't guess (seeding the wrong user's profile
    would be worse than not seeding), so return None and skip the seed."""
    try:
        return user_profiles_repo.get(tenant_id, tenant_id)
    except RepositoryError:
        return None


def reconcile_tax_settings_updated(stripe_event, *, mode, tenant_document, stripe_keys_repo, now_fn):
    """Stripe `tax.settings.updated` → refresh the cached sales-tax status on the stripe_keys doc.

    `plans/TAX_STATUS_AND_THRESHOLDS.md`. The status has to be cached because CHECKOUT reads it and must
    never call Stripe in the buyer's path — and a cache nobody refreshes is a cache that is wrong. Stripe
    fires this event when an account changes its tax settings **or when new required settings are
    introduced**, which is the case polling would miss entirely: a tenant who was calculating tax
    yesterday can need a new field today without touching anything.

    Pushed rather than polled, and it shares `tax_status.apply_settings` with the Payments-screen read so
    the two can never refresh differently — the same reason `apply_capability_statuses` is shared.

    The tenant's `enabled` intent is preserved; only Stripe's half changes. If the account falls out of
    `active`, `tax_status.calculates` stops sending `automatic_tax` on the very next sale while the
    tenant's choice stays recorded, so nothing is silently turned off on their behalf.

    Requires **"Listen to events on Connected accounts"** on the webhook endpoint, which this integration
    already needs for `account.updated`.
    """
    from stripe_link.domain import tax_status

    settings = (stripe_event or {}).get("data", {}).get("object") or {}
    now = int(now_fn())
    payment_methods = dict(tenant_document.get("payment_methods") or {})
    tax, changed = tax_status.apply_settings(payment_methods.get("tax"), settings, now)
    if not changed:
        # Stripe re-sends and also fires on unrelated edits. A write per event would churn the doc and
        # race the Payments screen's own refresh for no gain.
        return {"tenant_id": str(tenant_document.get("tenant_id") or ""), "tax_refreshed": False}
    payment_methods["tax"] = tax
    stripe_keys_repo.put({**tenant_document, "payment_methods": payment_methods,
                          "mode": mode, "updated_at": now})
    return {
        "tenant_id": str(tenant_document.get("tenant_id") or ""),
        "tax_refreshed": True,
        "tax_status": tax.get("status"),
        # Whether we will actually ask Stripe to calculate after this change, which is the only part a
        # reader of the logs cares about.
        "tax_calculating": tax_status.calculates(tax),
    }


def reconcile_account_updated(
    stripe_event: dict[str, Any],
    *,
    mode: str,
    tenant_document: dict[str, Any],
    stripe_keys_repo,
    user_profiles_repo=None,
    sites_repo=None,
    now_fn: Callable[[], int] = lambda: int(time.time()),
) -> dict[str, Any]:
    """Handle Stripe `account.updated` (plans/SITE_OBJECT.md Phase 2.3): persist Connect verification state,
    auto-seed the business NAP (fill-empty-only), and recompute each of the tenant's Sites' indexing
    eligibility. account→tenant is already resolved (tenant_document = the stripe_keys doc)."""
    account = _event_data_object(stripe_event)
    tenant_id = str(tenant_document.get("tenant_id") or "").strip()
    now = int(now_fn())

    # 1) Connect verification state onto the stripe_keys doc (the account→tenant record). Fold in a BNPL
    #    capability refresh from the SAME event so the Payments screen no longer relies on polling: the
    #    account.updated payload carries account.capabilities + country (plans/BNPL_PAYMENT_METHODS.md P3).
    fields = connect_state_fields(account, now=now)
    updated_doc = {**tenant_document, **fields, "mode": mode, "updated_at": now}
    payment_methods = dict(updated_doc.get("payment_methods") or {})
    bnpl, bnpl_changed = apply_capability_statuses(payment_methods.get("bnpl"), account.get("capabilities"), now)
    account_country = str(account.get("country") or "").strip()
    country_changed = bool(account_country and payment_methods.get("account_country") != account_country)
    if bnpl_changed:
        payment_methods["bnpl"] = bnpl
    if country_changed:
        payment_methods["account_country"] = account_country
    if bnpl_changed or country_changed:
        updated_doc["payment_methods"] = payment_methods
    stripe_keys_repo.put(updated_doc)
    state = fields.get("connect_verification")
    connect_verified = state == "verified"
    connect_restricted = state == "restricted"
    result: dict[str, Any] = {"tenant_id": tenant_id, "connect_verification": state}
    if bnpl_changed:
        result["bnpl_refreshed"] = sorted(k for k in bnpl if bnpl[k].get("updated_at") == now)

    # 2) NAP auto-seed from Stripe business_profile — fill empty fields only, stamped with provenance.
    profiles_repo = user_profiles_repo or (user_profiles_repository() if os.environ.get("USER_PROFILES_TABLE") else None)
    if profiles_repo:
        seed = business_profile_seed(account)
        profile = _owner_user_profile(profiles_repo, tenant_id) if seed else None
        if profile:
            business, changed = seed_business_identity(profile.get("business"), seed)
            if changed:
                profiles_repo.put({**profile, "business": business, "updated_at": now})
                result["nap_seeded"] = sorted(business.get("sources", {}).keys())

    # 3) Recompute indexing eligibility across the tenant's Sites (Connect state changed).
    site_repo = sites_repo or (sites_repository(mode=mode) if os.environ.get("SITES_TABLE") else None)
    if site_repo:
        recomputed = []
        for site in site_repo.list_for_tenant(tenant_id):
            eligibility = compute_site_eligibility(
                site, connect_verified=connect_verified, connect_restricted=connect_restricted,
                domain_verified=site_domain_verified(site),
            )
            if eligibility != (site.get("indexing") or {}).get("eligibility"):
                indexing = {**(site.get("indexing") or {}), "eligibility": eligibility, "eligibility_updated_at": now}
                site_repo.put({**site, "indexing": indexing, "updated_at": now})
                recomputed.append(site.get("site_id"))
        if recomputed:
            result["sites_recomputed"] = recomputed

    return result


def mark_source_cart_converted(session, tenant_id, carts_repo, now) -> bool:
    """When a paid session carries metadata[cart_id] (a multi-line cart checkout), flag that cart converted so
    the abandonment sweep skips it. Best-effort — never fails the webhook (plans/LISTICLE_AND_CART.md D)."""
    if not carts_repo:
        return False
    cart_id = str((session.get("metadata") or {}).get("cart_id") or "").strip()
    if not cart_id:
        return False
    try:
        cart = carts_repo.get(tenant_id, cart_id)
        if not cart or cart.get("status") == "converted":
            return False
        carts_repo.put(mark_cart_converted(cart, now))
        return True
    except Exception:  # noqa: BLE001 - cart bookkeeping must never fail the payment webhook
        return False


def resolve_redeemed_coupon(code: str, *, tenant_id: str, mode: str, coupons_repo=None, grants_repo=None):
    """`(coupon, grant)` for a code that was just used. Either may be None.

    A GRANT code resolves through its grant to the campaign coupon it points at; a shared code resolves
    directly. Both end at the same coupon document, which is the thing carrying the tenant's cap.
    """
    code = str(code or "").strip().upper()
    if not code or not tenant_id:
        return None, None

    grant = None
    if is_grant_code(code):
        repo = grants_repo or (coupon_grants_repository(mode=mode) if os.environ.get("COUPON_GRANTS_TABLE") else None)
        grant = repo.get(tenant_id, code) if repo else None

    coupons = coupons_repo or (coupons_repository(mode=mode) if os.environ.get("COUPONS_TABLE") else None)
    if coupons is None:
        return None, grant
    if grant:
        return coupons.get(tenant_id, str(grant.get("coupon_id") or "")), grant
    for coupon in coupons.list_for_tenant(tenant_id) or []:
        if str(coupon.get("code") or "").strip().upper() == code:
            return coupon, None
    return None, None


def record_coupon_redemption(code: str, *, tenant_id: str, mode: str = "test", session=None,
                             coupons_repo=None, grants_repo=None, redemptions_repo=None,
                             now_fn: Callable[[], int] = lambda: int(time.time())) -> bool:
    """Record a coupon redemption as a durable event, then bump the counters it feeds.

    This is slice 1 of Option B (plans/COUPONS_COMPLETION.md). The counter it maintains,
    `coupon.redemption_count`, was read by `coupon_is_usable` and written by NOTHING -- so a tenant's
    `max_redemptions` never fired, a used-up coupon kept rendering a live ticket, and the buyer met a raw
    Stripe 500 instead of the branded "this offer has ended" page.

    Writing the counter alone would have been the wrong fix. Under Option B the Stripe Coupon is disposable
    and lives for one checkout, so Stripe's `times_redeemed` cannot enforce a tenant's cap at all: OUR
    number has to be the authoritative one, and a number you cannot audit is not worth being authoritative.
    Hence a ledger row first, counter second.

    **A redemption is a successful ORDER, not an attempted checkout.** This runs on
    `checkout.session.completed`, so an abandoned checkout costs the tenant nothing off their cap -- a
    distinction Stripe's own counter cannot express.

    Idempotent by construction: the redemption id is derived from the checkout session, so a replayed
    webhook loses the conditional write and the counters are left alone.
    """
    code = str(code or "").strip().upper()
    if not code or not tenant_id:
        return False

    session = session or {}
    session_id = str(session.get("id") or "").strip()
    if not session_id:
        # Without a session there is no idempotency key, and counting something twice is worse than not
        # counting it: a tenant's cap would close early and refuse buyers they meant to serve.
        return False

    coupon, grant = resolve_redeemed_coupon(
        code, tenant_id=tenant_id, mode=mode, coupons_repo=coupons_repo, grants_repo=grants_repo)
    if not coupon and not grant:
        return False

    now = int(now_fn())
    discount_amount, qualifying_amount, currency = amounts_from_session(session)
    customer_details = session.get("customer_details") or {}
    document = redemption_document(
        tenant_id=tenant_id,
        coupon_id=str((coupon or {}).get("coupon_id") or (grant or {}).get("coupon_id") or ""),
        code=code,
        checkout_session_id=session_id,
        stripe_mode=mode,
        now=now,
        discount_amount=discount_amount,
        qualifying_amount=qualifying_amount,
        currency=currency,
        payment_intent_id=str(session.get("payment_intent") or ""),
        customer_email=str(customer_details.get("email") or ""),
        grant_id=str((grant or {}).get("grant_id") or ""),
    )
    try:
        validate_coupon_redemption_document(document)
    except DocumentValidationError as exc:
        print(f"[webhook] coupon redemption rejected: {exc}")
        return False

    repo = redemptions_repo or (
        coupon_redemptions_repository(mode=mode) if os.environ.get("COUPON_REDEMPTIONS_TABLE") else None)
    if repo is None:
        return False
    if not repo.put_if_absent(document):
        # Already counted. Stripe retries until it gets a 2xx and can deliver an event twice on its own.
        return False

    # Counters AFTER the ledger row, and only when it was genuinely new. Atomic, because two orders landing
    # together on a read-modify-write is exactly how a cap of 500 lets a 501st buyer through.
    if coupon:
        _bump_redemption_counter(
            coupons_repo or (coupons_repository(mode=mode) if os.environ.get("COUPONS_TABLE") else None),
            tenant_id, str(coupon.get("coupon_id") or ""))
    if grant:
        _bump_redemption_counter(
            grants_repo or (coupon_grants_repository(mode=mode) if os.environ.get("COUPON_GRANTS_TABLE") else None),
            tenant_id, str(grant.get("grant_id") or ""))
    return True


def _bump_redemption_counter(repo, tenant_id: str, document_id: str) -> None:
    """Best-effort atomic +1. The ledger row is already written, so a failed counter is a stale cache and
    not a lost redemption -- recoverable by counting the ledger, which is the point of keeping one."""
    if repo is None or not document_id:
        return
    try:
        repo.increment_counter(tenant_id, document_id, "redemption_count")
    except Exception as exc:  # noqa: BLE001 - the durable record already landed
        print(f"[webhook] redemption counter not bumped for {document_id}: {type(exc).__name__}: {exc}")


def _claim_order(orders_table, order_record: dict[str, Any], *, tenant_id: str, mode: str) -> bool:
    """Write the order, returning whether THIS delivery is the one that wrote it.

    The conditional put is the idempotency claim: exactly one delivery wins, so the receipt, notification
    and ledger entry each fire once however many times Stripe retries. It is a RAW put rather than a
    repository call because the repository has no way to express that condition.

    Raw is why it broke. The mode retrofit moved these tables to PK/SK and converted the repositories, but
    a put that never goes through one keeps writing the old shape -- DynamoDB answered "Missing the key PK
    in the item" and the order of a live sale was lost. The guard had to move too: `order_id` used to be
    the sort key, so `attribute_not_exists(order_id)` meant "no such item"; now only PK says that.
    """
    from botocore.exceptions import ClientError

    item = with_tenant_mode_keys(order_record, tenant_id=tenant_id,
                                 document_id=order_record.get("order_id"), mode=mode)
    try:
        orders_table.put_item(
            Item=dynamodb_safe_document(item),
            ConditionExpression="attribute_not_exists(PK)",
        )
        return True
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False  # a concurrent delivery already claimed this order
        raise


def settle_post_purchase_checkout(session, *, tenant_id, mode, actual_fees=None, receipts=None, deps=None,
                                  now_fn=lambda: int(time.time())):
    """A post-purchase Checkout Session completed (plans/POST_PURCHASE_PAYMENT_PATHS.md §4c).

    Only a PAID session settles. One that completes with an asynchronous method still settling is left to the
    recovery sweep, which retrieves the session by id until it is paid or expires -- recording it here as paid
    would send a receipt for money that may never arrive.
    """
    from stripe_link.domain.receipting.model import parent_order_id
    from stripe_link.domain.receipting.service import settle_checkout_session

    metadata = session.get("metadata") or {}
    session_id = str(session.get("id") or "")
    original = str(metadata.get("original_session_id") or "")
    if not is_confirmed_checkout(session.get("payment_status")):
        return {"post_purchase": "awaiting_payment", "session_id": session_id}
    if receipts is None:
        from stripe_link.repositories.receipts import receipt_store

        receipts = receipt_store()
    if receipts is None or not original:
        print(f"[webhook] post-purchase checkout {session_id} not settled: "
              f"{'no receipts store' if receipts is None else 'no original_session_id'}")
        return {"post_purchase": "not_settled", "session_id": session_id}
    if deps is None:
        from stripe_link.receipt_gateways import production_deps

        deps = production_deps()
    outcome = settle_checkout_session(
        receipts, tenant_id=tenant_id, mode=mode, parent_order_id=parent_order_id(original),
        session_id=session_id, payment_intent_id=str(session.get("payment_intent") or ""),
        now=int(now_fn()), deps=deps, payment_method=(actual_fees or {}).get("payment_method"))
    return {"post_purchase": outcome, "session_id": session_id, "order_id": str(metadata.get("order_id") or "")}


def persist_checkout_session_completed(
    stripe_event: dict[str, Any],
    *,
    tenant_id: str,
    mode: str = "test",
    checkout_sessions_table=None,
    orders_table=None,
    orders_repo=None,
    customers_repo=None,
    invoices_repo=None,
    notifications_repo=None,
    products_repo=None,
    ledger_repo=None,
    invites_repo=None,
    carts_repo=None,
    tip_tokens_repo=None,
    # The owner's profile carries the business identity -- the timezone and shipping cutoff the delivery
    # estimate is computed in (plans/THANK_YOU_PAGE.md P2).
    user_profiles_repo=None,
    now_fn: Callable[[], int] = lambda: int(time.time()),
    billing_config_loader: Callable[[], dict[str, Any]] | None = None,
    receipt_mailer: Callable[..., Any] | None = None,
    email_context_loader: Callable[..., dict[str, str]] | None = None,
    line_items: list[dict[str, Any]] | None = None,
    # The charge's REAL Stripe fee, when it could be read. Empty leaves the estimate in place.
    actual_fees: dict[str, int] | None = None,
    # The receipts store (plans/CUSTOMER_RECEIPTS.md §6a). Built from RECEIPTS_TABLE when the raw orders
    # table is: the two are written in one transaction, so one without the other is not a configuration.
    receipts=None,
    receipt_deps=None,
) -> dict[str, Any]:
    session = _event_data_object(stripe_event)
    if not session:
        return {"status": "skipped", "reason": "missing_session"}

    now = int(now_fn())
    checkout_sessions_table = checkout_sessions_table or dynamodb_table(os.environ.get("CHECKOUT_SESSIONS_TABLE", ""))
    orders_table = orders_table or dynamodb_table(os.environ.get("ORDERS_TABLE", ""))
    customers_repo = customers_repo or (customers_repository(mode=mode) if os.environ.get("CUSTOMERS_TABLE") else None)
    invoices_repo = invoices_repo or (invoices_repository(mode=mode) if os.environ.get("INVOICES_TABLE") else None)
    notifications_repo = notifications_repo or (notifications_repository(mode=mode) if os.environ.get("NOTIFICATIONS_TABLE") else None)
    products_repo = products_repo or (products_repository(mode=mode) if os.environ.get("PRODUCTS_TABLE") else None)
    ledger_repo = ledger_repo or (ledger_repository(mode=mode) if os.environ.get("LEDGER_TABLE") else None)
    invites_repo = invites_repo or (review_invites_repository(mode=mode) if os.environ.get("REVIEWS_TABLE") else None)
    carts_repo = carts_repo or (carts_repository(mode=mode) if os.environ.get("CARTS_TABLE") else None)
    if tip_tokens_repo is None and os.environ.get("CARTS_TABLE"):
        tip_tokens_repo = tip_tokens_repository(mode=mode)
    orders_repo = orders_repo or (orders_repository(mode=mode) if os.environ.get("ORDERS_TABLE") else None)

    # How the buyer paid travels with the fee facts (one Stripe read); it is not a fee, so it comes off here.
    actual_fees = dict(actual_fees or {})
    payment_method = actual_fees.pop("payment_method", None)
    fees = true_up_fees(fee_breakdown_from_session(session, billing_config_loader), actual_fees)
    # The checkout path is where an order bump's uncollected fee happens, so it reports the gap here, in the
    # same words as the sweep (one line, one writer of its wording).
    from stripe_link.domain.fee_reconciliation import platform_fee_discrepancy_line
    discrepancy = platform_fee_discrepancy_line(f"order_{session.get('id') or ''}", fees)
    if discrepancy:
        print(f"[stripe_webhook] {discrepancy}")
    session_record = checkout_session_record(stripe_event, session, tenant_id, now)
    # WHAT EACH LINE ACTUALLY SOLD, from the offer that sold it: the product behind the price, the tier
    # size, and the tenant's own label for it. One read, and only when the session names an offer. Best-effort: an order whose offer has been deleted records its lines exactly as
    # it did before, rather than failing over a descriptive field.
    tiers = {}
    offer_id = str((session.get("metadata") or {}).get("offer_id") or "")
    if offer_id and os.environ.get("OFFERS_TABLE"):
        try:
            from stripe_link.domain.pricing import offer_price_index
            from stripe_link.repositories.documents import offers_repository

            tiers = offer_price_index(offers_repository(mode=mode).get(tenant_id, offer_id))
        except Exception as exc:  # noqa: BLE001 - a label must never cost an order
            print(f"[webhook] tier labels unavailable for {offer_id}: {type(exc).__name__}: {exc}")
    order_record = order_record_from_session(session, tenant_id, now, fees, line_items=line_items,
                                             tiers=tiers)
    # WHEN IT WAS PAID, which is not `created_at`: that is the SESSION's creation, i.e. when the buyer
    # opened the checkout page. The completion event is stamped when the session completed, and a Stripe
    # retry hours later keeps that stamp, so the receipt's "paid at" survives a slow redelivery.
    order_record["paid_at"] = int(stripe_event.get("created") or now)
    if payment_method:
        order_record["payment_method"] = payment_method
    # THE DELIVERY PROMISE, computed once and stored on the order (plans/THANK_YOU_PAGE.md P2). Not
    # recomputed when the thank-you page is viewed: the buyer was told a date, and that date must not
    # quietly change because the tenant edited their cutoff next week. Best-effort -- a thank-you page
    # with no estimate is a page that says less, while a failed sale is a failed sale.
    attach_delivery_promise(order_record, tenant_id=tenant_id, mode=mode,
                            user_profiles_repo=user_profiles_repo)
    invoice_record = invoice_record_from_session(session, tenant_id, now, fees)
    customer_record = customer_record_from_session(session, tenant_id, now)
    # THE PAYMENT-CONFIRMATION GATE (plans/PAYMENT_METHOD_SETTINGS.md §8a). A session can complete before its
    # money arrives (a delayed method that slipped past the platform block). Its order is still recorded,
    # with Stripe's own status, but nothing that means "this was paid" happens: no receipt, no ledger sale,
    # no review invite, no service fan-out, no label. The tenant gets an alert instead of "New sale".
    confirmed = is_confirmed_checkout(session.get("payment_status"))
    notification_record = (notification_record_from_session(session, tenant_id, order_record, invoice_record, now)
                           if confirmed else
                           payment_unconfirmed_notification(session, tenant_id, order_record, invoice_record, now))

    # The same checkout session can arrive as two Stripe events under Connect (delivered to the platform AND
    # the connected account, each with its own event_id, within milliseconds), so the event-id dedup upstream
    # doesn't catch it and a read-then-write check races. Atomically CLAIM the session-derived order with a
    # conditional put: exactly one concurrent delivery writes it (attribute_not_exists), the loser gets
    # ConditionalCheckFailedException and returns as a duplicate — so every one-time side effect (the receipt
    # email above all, plus notification/invoice/ledger/review-invite) fires exactly once.
    order_id = str(order_record.get("order_id") or "")

    written = []
    if checkout_sessions_table:
        checkout_sessions_table.put_item(Item=dynamodb_safe_document(session_record))
        written.append("checkout_session")

    # RECEIPT #1 IS WRITTEN WITH THE ORDER (plans/CUSTOMER_RECEIPTS.md §6a): the order, the receipt group,
    # the immutable receipt and its first delivery commit together, so a Lambda that dies after the commit
    # leaves a delivery already queued and due. Only a CONFIRMED payment gets one (§3): a session that
    # completes unpaid still records its order, as before, but is never told it paid.
    if receipts is None and orders_table is not None:
        from stripe_link.repositories.receipts import receipt_store

        receipts = receipt_store()
    receipt_links: dict[str, Any] = {}
    if receipts is not None and confirmed:
        # Resolved BEFORE the claim, because the receipt is immutable and written by it. The manage link
        # mints a token row, so a redelivered event mints a spare one nobody is sent: harmless, and only
        # ever for a recurring tip.
        receipt_links = {"downloads": resolve_download_links(order_record, tenant_id, products_repo),
                         "manage_url": mint_tip_manage_link(session, order_record, tenant_id, tip_tokens_repo, now)}

    first_delivery = True
    receipt_record: dict[str, Any] = {}
    if receipts is not None and confirmed:
        receipt_record = record_checkout(receipts, tenant_id=tenant_id, mode=mode, order=order_record, now=now,
                                         links=receipt_links, deps=receipt_deps)
        if receipt_record["status"] == "recorded":
            written += ["order", "receipt"]
        else:
            first_delivery = False
    elif orders_table:
        if _claim_order(orders_table, order_record, tenant_id=tenant_id, mode=mode):
            written.append("order")
        else:
            first_delivery = False  # a concurrent delivery already claimed this order
    elif orders_repo and order_id:  # no raw table (unit tests): best-effort non-atomic probe
        try:
            first_delivery = orders_repo.get(tenant_id, order_id) is None
        except Exception:  # noqa: BLE001 - never block persistence on the dedup probe
            first_delivery = True

    if not first_delivery:
        return {
            "status": "duplicate",
            "session_id": session.get("id", ""),
            "order_id": order_id,
            "written": written,
            "receipt": {"status": "skipped", "reason": "duplicate_delivery"},
        }
    if invoice_record and invoices_repo:
        invoices_repo.put(invoice_record)
        written.append("invoice")
    if customer_record and customers_repo:
        # MERGED, not put. `customer_record_from_session` builds a whole record with `total_orders: 1`
        # and this was a plain put, so a repeat buyer's second purchase reset their lifetime value to
        # the price of that purchase and discarded the first transaction. Every repeat-customer figure
        # in the product was the most recent order wearing a cumulative name (found 2026-10-11).
        # An unconfirmed payment adds the buyer's contact and none of their money (§8a).
        if not confirmed:
            from stripe_link.domain.customers import without_spending

            customer_record = without_spending(customer_record)
        customers_repo.put(_merged_customer(customers_repo, tenant_id, customer_record))
        written.append("customer")
    if notification_record and notifications_repo:
        notifications_repo.put(notification_record)
        written.append("notification")
    if not confirmed:
        # One searchable token for operators, no buyer PII (§8a). Logged once: only the delivery that
        # claimed the order gets this far.
        print(f"[webhook] payment_unconfirmed tenant={tenant_id} session={session.get('id', '')} "
              f"status={session.get('payment_status') or ''}")

    # The books don't count money that hasn't arrived, and a buyer is not asked to review what they may
    # never have paid for.
    if confirmed and ledger_repo and record_sale_ledger_entry(order_record, ledger_repo, now):
        written.append("ledger_entry")

    if confirmed and plan_order_review_invite(order_record, tenant_id, products_repo, invites_repo, now):
        written.append("review_invite")

    if mark_source_cart_converted(session, tenant_id, carts_repo, now):
        written.append("cart_converted")

    if receipt_record:
        if receipt_links.get("manage_url"):
            written.append("tip_manage_token")
        receipt = _deliver_inline(receipts, tenant_id, mode, receipt_record.get("delivery_sk", ""), now,
                                  receipt_deps, receipt_mailer, email_context_loader)
    elif receipts is not None and not confirmed:
        receipt = {"status": "skipped", "reason": "payment_not_confirmed"}
    else:
        # No receipts table wired (unit tests that build their own tables): the pre-receipts behaviour.
        download_links = resolve_download_links(order_record, tenant_id, products_repo)
        manage_url = mint_tip_manage_link(session, order_record, tenant_id, tip_tokens_repo, now)
        if manage_url:
            written.append("tip_manage_token")
        receipt = send_order_receipt(
            order_record, tenant_id,
            mailer_send=receipt_mailer, context_loader=email_context_loader, download_links=download_links,
            manage_url=manage_url,
        ) if confirmed else {"status": "skipped", "reason": "payment_not_confirmed"}

    return {
        "status": "stored",
        "session_id": session.get("id", ""),
        "invoice_id": invoice_record.get("invoice_id") if invoice_record else "",
        "order_id": order_record.get("order_id", ""),
        "written": written,
        "receipt": receipt,
    }


def _service_lines_from_metadata(metadata: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse the checkout metadata's service_lines JSON (STORY-2.3). Falls back to a single
    scheduled line built from the legacy singular fields when service_lines is absent."""
    raw = metadata.get("service_lines")
    if raw:
        try:
            lines = json.loads(raw) if isinstance(raw, str) else raw
            if isinstance(lines, list):
                return [line for line in lines if isinstance(line, dict) and line.get("service_id")]
        except (ValueError, TypeError):
            pass
    service_id = str(metadata.get("service_id") or "").strip()
    if not service_id:
        return []
    return [{
        "service_id": service_id,
        "price_id": str(metadata.get("service_price_id") or ""),
        "service_name": str(metadata.get("service_name") or "Service"),
        "unit_amount": 0,
        "booking_flow": str(metadata.get("booking_flow") or "pay_then_book"),
        "fulfillment_mode": "scheduled",
        "duration_minutes": 0,
    }]


def _no_booking_comp_snapshot(tenant_id: str, line: dict[str, Any], services_repo, fulfillers_repo,
                              mode: str = "test") -> dict[str, Any] | None:
    """Freeze the assigned fulfiller's compensation for a no_booking line (payout attribution).
    Best-effort: returns None when unassigned or the service/fulfiller can't be loaded."""
    fulfiller_id = str(line.get("default_fulfiller_id") or "")
    if not fulfiller_id:
        return None
    services_repo = services_repo or (services_repository(mode=mode) if os.environ.get("SERVICES_TABLE") else None)
    fulfillers_repo = fulfillers_repo or (fulfillers_repository() if os.environ.get("SERVICES_TABLE") else None)
    if not services_repo or not fulfillers_repo:
        return None
    try:
        service = services_repo.get(tenant_id, str(line.get("service_id") or ""))
        fulfiller = fulfillers_repo.get(tenant_id, fulfiller_id)
        if service and fulfiller:
            return compensation_snapshot(service, fulfiller)
    except Exception:  # noqa: BLE001
        pass
    return None


def _record_service_purchase_on_invoice(
    *, tenant_id, mode="test", session_id, appointment_ids, no_booking_lines, currency, now,
    invoices_repo, services_repo, fulfillers_repo,
) -> None:
    """Stamp the appointment fan-out set + no_booking line items onto the purchase's invoice
    (source.appointment_ids may be empty for a no_booking-only purchase). Best-effort."""
    invoices_repo = invoices_repo or (invoices_repository(mode=mode) if os.environ.get("INVOICES_TABLE") else None)
    if not invoices_repo:
        return
    try:
        invoice = invoices_repo.get(tenant_id, f"inv_{session_id}")
    except Exception:  # noqa: BLE001
        invoice = None
    if not invoice:
        return
    source = dict(invoice.get("source") or {})
    source["appointment_ids"] = list(appointment_ids)
    line_items = list(invoice.get("line_items") or [])
    for line in no_booking_lines:
        snapshot = _no_booking_comp_snapshot(tenant_id, line, services_repo, fulfillers_repo, mode)
        line_items.append(no_booking_invoice_line(line, currency, rule_snapshot=snapshot))
    try:
        invoices_repo.put({**invoice, "source": source, "line_items": line_items, "updated_at": now})
    except Exception:  # noqa: BLE001
        pass


def _emit_awaiting_schedule_notification(notifications_repo, appointment: dict[str, Any], tenant_id: str, now: int) -> None:
    customer = appointment.get("customer") or {}
    try:
        notifications_repo.put({
            "schema_version": "2026-05-29", "document_type": "notification", "tenant_id": tenant_id,
            "notification_id": f"notif_appt_{appointment['appointment_id']}", "type": "order", "severity": "success",
            "title": "New booking (awaiting schedule)",
            "message": f"{customer.get('name') or customer.get('email') or 'A customer'} purchased {appointment_service_name(appointment)} and needs to pick a time.",
            "status": "unread", "sort_priority": 100,
            "related": {"appointment_id": appointment["appointment_id"]}, "action": {"label": "View appointments", "route": "services"},
            "created_at": now, "read_at": None, "archived_at": None,
        })
    except Exception:  # noqa: BLE001
        pass


def _grant_booking_credits(lines, *, session, tenant_id, mode, customer, services_repo, credits_repo, now):
    """Open a booking-credit balance for each recurring service line in a purchase.

    Idempotent through the entitlement id, which is DERIVED from (subscription, service) rather than random:
    Stripe re-delivers webhooks, and the renewal event that refills this row arrives later with nothing but
    those two ids in common.
    """
    if not lines:
        return []
    subscription_id = str(session.get("subscription") or "")
    if not subscription_id:
        # Subscription mode is chosen by the resolved line, so this should not happen -- but granting
        # credits nobody can refill would strand the customer after one cycle.
        print("[webhook] recurring service purchase with no subscription id; no credits granted")
        return []
    credits_repo = credits_repo or (booking_credits_repository(mode=mode) if os.environ.get("BOOKING_CREDITS_TABLE") else None)
    services_repo = services_repo or (services_repository(mode=mode) if os.environ.get("SERVICES_TABLE") else None)
    if not credits_repo or not services_repo:
        print("[webhook] booking credits not granted: repository unavailable")
        return []

    granted = []
    for line in lines:
        service_id = str(line.get("service_id") or "")
        service = services_repo.get(tenant_id, service_id) if service_id else None
        if not service:
            print(f"[webhook] booking credits not granted: service '{service_id}' not found")
            continue
        entitlement_id = entitlement_id_for(subscription_id, service_id)
        if credits_repo.get(tenant_id, entitlement_id):
            continue                      # replayed webhook, or a second line for the same service
        try:
            credits_repo.put(build_entitlement(
                tenant_id=tenant_id, service=service, subscription_id=subscription_id,
                customer=customer, cycle_start=now, now=now,
            ))
            granted.append(entitlement_id)
        except EntitlementError as exc:
            print(f"[webhook] booking credits not granted for '{service_id}': {exc}")
    return granted


def refresh_booking_credits(
    stripe_event: dict[str, Any], *, tenant_id: str, mode: str,
    credits_repo=None, services_repo=None, now_fn: Callable[[], int] = lambda: int(time.time()),
) -> dict[str, Any]:
    """A paid renewal refills the cycle's credits (plans/RECURRING_SERVICES.md §4b).

    The balance RESETS rather than accumulating: unused visits do not roll over, which the plan settles
    deliberately -- rollover turns a balance into an account with a history.

    Re-reads the grant size from the service, so a tenant who changes "four cuts" to "six" sees it take
    effect on the next cycle rather than never.
    """
    invoice = _event_data_object(stripe_event)
    subscription_id = invoice_subscription_id(invoice)
    if not subscription_id:
        return {"status": "skipped", "reason": "not_a_subscription_invoice"}
    credits_repo = credits_repo or (booking_credits_repository(mode=mode) if os.environ.get("BOOKING_CREDITS_TABLE") else None)
    if not credits_repo:
        return {"status": "skipped", "reason": "credits_repo_unavailable"}
    services_repo = services_repo or (services_repository(mode=mode) if os.environ.get("SERVICES_TABLE") else None)

    now = int(now_fn())
    period = (invoice.get("lines") or {}).get("data") or [{}]
    period_start = int((period[0].get("period") or {}).get("start") or now)
    period_end = int((period[0].get("period") or {}).get("end") or 0)

    refreshed = []
    for entitlement in credits_repo.list_for_tenant(tenant_id) or []:
        if str(entitlement.get("subscription_id") or "") != subscription_id:
            continue
        service = (services_repo.get(tenant_id, str(entitlement.get("service_id") or ""))
                   if services_repo else None)
        # The FIRST invoice of a subscription arrives alongside the checkout that already granted this
        # cycle. Refilling it again would be harmless (a reset to the same number) but would also mask a
        # genuine double-grant, so it is skipped explicitly.
        if int(entitlement.get("cycle_start") or 0) >= period_start:
            continue
        credits_repo.put(refill(entitlement, service=service, cycle_start=period_start,
                                cycle_end=period_end, now=now))
        refreshed.append(entitlement.get("entitlement_id"))
    return {"status": "ok", "refreshed": refreshed}


def persist_service_purchase(
    stripe_event: dict[str, Any],
    *,
    tenant_id: str,
    mode: str,
    order_id: str = "",
    appointments_repo=None,
    credits_repo=None,
    invoices_repo=None,
    services_repo=None,
    fulfillers_repo=None,
    notifications_repo=None,
    now_fn: Callable[[], int] = lambda: int(time.time()),
) -> dict[str, Any]:
    """A paid service-offer purchase (pay_then_book): fan out 1..N awaiting_schedule appointments per
    the offer's service_booking_mode, and record no_booking service lines on the linked invoice.
    Idempotent on the checkout session id + group index (STORY-2.4)."""
    import secrets as _secrets

    session = _event_data_object(stripe_event)
    metadata = session.get("metadata") or {}
    # No appointment to schedule and no booking credits for money that has not arrived (§8a of
    # plans/PAYMENT_METHOD_SETTINGS.md). The order itself was recorded, and alerted on, by the order path.
    if not is_confirmed_checkout(session.get("payment_status")):
        return {"status": "skipped", "reason": "payment_not_confirmed"}
    purchased_lines = _service_lines_from_metadata(metadata)
    if not purchased_lines:
        return {"status": "skipped", "reason": "no_service_lines"}
    appointments_repo = appointments_repo or (appointments_repository(mode=mode) if os.environ.get("SERVICES_TABLE") else None)
    if not appointments_repo:
        return {"status": "skipped", "reason": "appointments_repo_unavailable"}

    session_id = str(session.get("id") or "").strip() or str(session.get("payment_intent") or "")
    now = int(now_fn())
    details = session.get("customer_details") or {}
    customer = {k: v for k, v in {"name": details.get("name"), "email": details.get("email"), "phone": details.get("phone")}.items() if v}
    currency = str(session.get("currency") or "usd").lower()
    payment_intent = str(session.get("payment_intent") or "")

    # A RECURRING service line grants booking credits instead of an appointment: the customer books each
    # visit later through the ordinary flow (plans/RECURRING_SERVICES.md §4b). Done before the fan-out
    # because `group_purchased_service_lines` deliberately excludes these -- booking a slot nobody chose,
    # once, for a subscription meant to produce many, is the wrong shape entirely.
    granted = _grant_booking_credits(
        recurring_purchased_lines(purchased_lines), session=session, tenant_id=tenant_id, mode=mode,
        customer=customer, services_repo=services_repo, credits_repo=credits_repo, now=now,
    )

    groups, no_booking_lines = group_purchased_service_lines(purchased_lines, metadata.get("service_booking_mode"))

    appointment_ids: list[str] = []
    for index, group in enumerate(groups):
        appointment_id = f"appt_svc_{session_id}_{index}"
        appointment_ids.append(appointment_id)
        if appointments_repo.get(tenant_id, appointment_id):
            continue  # idempotent on session id + group index
        lines = [appointment_line_from_purchase(line, currency) for line in group]
        appointment = {
            "schema_version": "2026-05-29",
            "document_type": "appointment",
            "tenant_id": tenant_id,
            "appointment_id": appointment_id,
            "services": lines,
            "duration_minutes": sum(int(line.get("duration_minutes") or 0) for line in lines),
            "status": "booked",
            "payment_status": "paid",
            "awaiting_schedule": True,
            "customer": customer,
            "source": "offer",
            "offer_id": str(metadata.get("offer_id") or ""),
            "page_id": str(metadata.get("page_id") or ""),
            "order_id": order_id,
            "payment_intent_id": payment_intent,
            "customer_manage_token": _secrets.token_urlsafe(24),
            "stripe_mode": mode,
            "created_at": now,
            "updated_at": now,
        }
        try:
            validate_appointment(appointment)
            appointments_repo.put(appointment)
        except Exception:  # noqa: BLE001 - never fail the webhook on booking side effects
            return {"status": "error", "reason": "appointment_save_failed"}
        if notifications_repo:
            _emit_awaiting_schedule_notification(notifications_repo, appointment, tenant_id, now)

    # Record the fan-out set + no_booking lines on the purchase's invoice (STORY-2.4 / STORY-2.5).
    _record_service_purchase_on_invoice(
        tenant_id=tenant_id, mode=mode, session_id=session_id, appointment_ids=appointment_ids,
        no_booking_lines=no_booking_lines, currency=currency, now=now,
        invoices_repo=invoices_repo, services_repo=services_repo, fulfillers_repo=fulfillers_repo,
    )

    return {
        "status": "awaiting_schedule" if appointment_ids else "fulfilled",
        "appointment_ids": appointment_ids,
        "no_booking_lines": len(no_booking_lines),
    }


def persist_appointment_paid(
    stripe_event: dict[str, Any],
    *,
    tenant_id: str,
    appointment_id: str,
    mode: str,
    appointments_repo=None,
    ledger_repo=None,
    notifications_repo=None,
    services_repo=None,
    fulfillers_repo=None,
    connections_repo=None,
    tenant_repo=None,
    mailer_send=None,
    billing_config_loader: Callable[[], dict[str, Any]] | None = None,
    now_fn: Callable[[], int] = lambda: int(time.time()),
) -> dict[str, Any]:
    """A paid booking's checkout session completed: mark the appointment booked/paid, drop the
    hold, append a ledger sale entry, route the calendar event to the delegate's calendar, email
    the delegate, and emit the booked notification."""
    session = _event_data_object(stripe_event)
    appointments_repo = appointments_repo or (appointments_repository(mode=mode) if os.environ.get("SERVICES_TABLE") else None)
    if not appointments_repo:
        return {"status": "skipped", "reason": "appointments_repo_unavailable"}
    appointment = appointments_repo.get(tenant_id, appointment_id)
    if not appointment:
        return {"status": "skipped", "reason": "appointment_not_found"}

    now = int(now_fn())
    if not is_confirmed_checkout(session.get("payment_status")):
        # NOT marked paid (plans/PAYMENT_METHOD_SETTINGS.md §8a): the appointment keeps the status it had, no
        # ledger sale, no delegate email, no "New booking". The tenant is alerted instead, once per session.
        print(f"[webhook] payment_unconfirmed tenant={tenant_id} session={session.get('id', '')} "
              f"status={session.get('payment_status') or ''}")
        alerted = False
        if notifications_repo:
            alert = payment_unconfirmed_notification(session, tenant_id, {}, {}, now)
            alert["related"] = {**alert.get("related", {}), "appointment_id": appointment_id}
            alert["action"] = {"label": "View appointments", "route": "services"}
            try:
                notifications_repo.put(alert)
                alerted = True
            except Exception:  # noqa: BLE001 - an alert must not fail the webhook
                pass
        return {"status": "skipped", "reason": "payment_not_confirmed", "appointment_id": appointment_id,
                "alerted": alerted}
    fees = fee_breakdown_from_session(session, billing_config_loader)
    payment_intent = str(session.get("payment_intent") or "").strip()
    amount_total = int(session.get("amount_total") or appointment_total_amount(appointment) or 0)
    currency = str(session.get("currency") or appointment_price(appointment).get("currency") or "usd")

    updated = {**appointment, "status": "booked", "payment_status": "paid", "updated_at": now}
    if payment_intent:
        updated["payment_intent_id"] = payment_intent
    updated.pop("hold_expires_at", None)  # confirmed booking outlives the reserve hold
    updated["reminders"] = plan_reminders(updated, now=now)
    appointments_repo.put(updated)

    # Route the calendar event to the assigned delegate's calendar + email them (best-effort).
    services_repo = services_repo or (services_repository(mode=mode) if os.environ.get("SERVICES_TABLE") else None)
    fulfillers_repo = fulfillers_repo or (fulfillers_repository() if os.environ.get("SERVICES_TABLE") else None)
    connections_repo = connections_repo or (calendar_connections_repository() if os.environ.get("CALENDAR_CONNECTIONS_TABLE") else None)
    tenant_repo = tenant_repo or (tenant_profiles_repository() if os.environ.get("TENANT_PROFILES_TABLE") else None)
    apply_delegation(
        updated, action="upsert", change="booked", appointments_repo=appointments_repo,
        services_repo=services_repo, fulfillers_repo=fulfillers_repo, connections_repo=connections_repo,
        tenant_repo=tenant_repo, mailer_send=mailer_send,
    )

    ledger_written = False
    ledger_repo = ledger_repo or (ledger_repository(mode=mode) if os.environ.get("LEDGER_TABLE") else None)
    if ledger_repo and amount_total and payment_intent:
        try:
            ledger_repo.append(sale_entry(
                tenant_id=tenant_id,
                entry_id=f"le_sale_{payment_intent}",
                occurred_at=now,
                mode=mode,
                currency=currency,
                gross=amount_total,
                stripe_fee=int(fees.get("stripe_fee") or 0),
                platform_fee=int(fees.get("platform_fee") or 0),
                idempotency_key=f"sale:{payment_intent}",
                order_id=appointment_id,
                customer=appointment.get("customer") if isinstance(appointment.get("customer"), dict) else None,
                stripe={"payment_intent_id": payment_intent},
                source="webhook",
                description=f"Booking: {appointment_service_name(appointment) or appointment_service_id(appointment)}",
                now_epoch=now,
            ))
            ledger_written = True
        except Exception:  # noqa: BLE001 - ledger must not fail the webhook
            pass

    if notifications_repo:
        try:
            notifications_repo.put(appointment_notification(updated, tenant_id, now))
        except Exception:  # noqa: BLE001 - notification must not fail the webhook
            pass

    return {"status": "booked", "appointment_id": appointment_id, "ledger_entry": ledger_written}


def appointment_notification(appointment: dict[str, Any], tenant_id: str, now: int) -> dict[str, Any]:
    customer = appointment.get("customer") or {}
    who = customer.get("name") or customer.get("email") or "A customer"
    service = appointment_service_name(appointment) or appointment_service_id(appointment) or "a service"
    return {
        "schema_version": "2026-05-29",
        "document_type": "notification",
        "tenant_id": tenant_id,
        "notification_id": f"notif_appt_{appointment.get('appointment_id', '')}",
        "type": "order",
        "severity": "success",
        "title": "New booking",
        "message": f"{who} booked {service} for {appointment.get('starts_at', '')}.",
        "status": "unread",
        "sort_priority": 100,
        "related": {"appointment_id": appointment.get("appointment_id", "")},
        "action": {"label": "View appointments", "route": "services"},
        "created_at": int(now),
        "read_at": None,
        "archived_at": None,
    }


INVOICE_EVENT_STATUS = {
    "invoice.paid": "paid",
    "invoice.payment_succeeded": "paid",
    "invoice.finalized": "open",
    "invoice.payment_failed": "open",
    "invoice.voided": "void",
    "invoice.marked_uncollectible": "uncollectible",
}


def persist_invoice_event(
    stripe_event: dict[str, Any],
    *,
    tenant_id: str,
    event_type: str,
    mode: str,
    invoices_repo=None,
    ledger_repo=None,
    notifications_repo=None,
    appointments_repo=None,
    billing_config_loader: Callable[[], dict[str, Any]] | None = None,
    mailer_send: Callable[..., Any] | None = None,
    now_fn: Callable[[], int] = lambda: int(time.time()),
) -> dict[str, Any]:
    """Sync a Stripe invoice.* event onto our Invoice doc; on paid, append a sale ledger entry and
    emit a notification. Only invoices we created (metadata.invoice_id) are tracked."""
    new_status = INVOICE_EVENT_STATUS.get(event_type)
    if not new_status:
        return {"status": "ignored", "event": event_type}
    stripe_invoice = _event_data_object(stripe_event)
    metadata = stripe_invoice.get("metadata") if isinstance(stripe_invoice.get("metadata"), dict) else {}
    invoice_id = str(metadata.get("invoice_id") or "").strip()
    if not invoice_id:
        return {"status": "skipped", "reason": "not_a_tracked_invoice"}

    invoices_repo = invoices_repo or (invoices_repository(mode=mode) if os.environ.get("INVOICES_TABLE") else None)
    if not invoices_repo:
        return {"status": "skipped", "reason": "invoices_repo_unavailable"}
    invoice = invoices_repo.get(tenant_id, invoice_id)
    if not invoice:
        return {"status": "skipped", "reason": "invoice_not_found"}

    now = int(now_fn())
    payment = dict(invoice.get("payment") or {})
    if stripe_invoice.get("hosted_invoice_url"):
        payment["hosted_invoice_url"] = stripe_invoice["hosted_invoice_url"]
    if stripe_invoice.get("invoice_pdf"):
        payment["invoice_pdf_url"] = stripe_invoice["invoice_pdf"]
    # `invoice.payment_intent` WAS REMOVED in API version 2025-03-31.basil, which allowed an invoice to
    # be settled by several payments.
    #
    # WE DO NOT SEND THAT VERSION -- outbound calls pin `2024-06-20`, deliberately pre-Basil, because
    # FEE_READ_API_VERSION needs `invoice.charge`, which Basil also removed. But an EVENT payload is
    # rendered at the ACCOUNT's version, not at the version we send, and this account is on
    # `2026-05-27.preview` (plans/TODO.md). So we request pre-Basil and receive post-Basil, and the field
    # is simply absent here. The ledger write below used to be gated on it, so the gate never fired: a
    # paid invoice recorded no revenue, raised no error, and showed nothing on the dashboard
    # (2026-11-09).
    payment_intent = str(stripe_invoice.get("payment_intent") or "").strip() or _invoice_payment_intent(stripe_invoice)
    if payment_intent:
        payment["payment_intent_id"] = payment_intent

    ledger_written = False
    if new_status == "paid":
        payment["paid_at"] = now
        amount_paid = int(stripe_invoice.get("amount_paid") or 0)
        currency = str(stripe_invoice.get("currency") or (invoice.get("amounts") or {}).get("currency") or "usd")
        payment["amount_paid"] = amount_paid
        ledger_repo = ledger_repo or (ledger_repository(mode=mode) if os.environ.get("LEDGER_TABLE") else None)
        # KEYED ON THE STRIPE INVOICE when there is no PaymentIntent to key on. The entry needs a stable
        # unique id, not specifically a PaymentIntent, and one invoice is paid once -- so the invoice id
        # is as idempotent as the PI was, and it still exists.
        ledger_key = payment_intent or str(stripe_invoice.get("id") or "").strip() or invoice_id
        if ledger_repo and amount_paid and ledger_key:
            try:
                fees = fee_breakdown_from_session({"amount_total": amount_paid, "currency": currency, "metadata": metadata}, billing_config_loader)
                ledger_repo.append(sale_entry(
                    tenant_id=tenant_id, entry_id=f"le_sale_{ledger_key}", occurred_at=now, mode=mode, currency=currency,
                    gross=amount_paid, stripe_fee=int(fees.get("stripe_fee") or 0), platform_fee=int(fees.get("platform_fee") or 0),
                    idempotency_key=f"sale:{ledger_key}", order_id=invoice_id,
                    customer=invoice.get("customer") if isinstance(invoice.get("customer"), dict) else None,
                    stripe={"payment_intent_id": payment_intent, "invoice_id": str(stripe_invoice.get("id") or "")},
                    source="webhook", description=f"Invoice {invoice_id}", now_epoch=now,
                ))
                ledger_written = True
            except Exception:  # noqa: BLE001 - the invoice must still be marked paid
                print(json.dumps({"invoice_ledger_write_failed": {
                    "invoice_id": invoice_id, "stripe_invoice_id": str(stripe_invoice.get("id") or ""),
                    "amount_paid": amount_paid}}))

    amounts = dict(invoice.get("amounts") or {})
    if new_status == "paid":
        # WHAT WAS ACTUALLY COLLECTED. This was never written, so a paid invoice read `amount_paid: 0`
        # beside a `total` of the full amount -- books that disagree with themselves on one record.
        collected = int(stripe_invoice.get("amount_paid") or 0)
        if collected:
            amounts["amount_paid"] = collected
            amounts["amount_due"] = max(0, int(amounts.get("total") or 0) - collected)

    updated = {**invoice, "status": new_status, "payment": payment, "amounts": amounts, "updated_at": now}
    if new_status in {"void"}:
        updated["voided_at"] = now
    invoices_repo.put(updated)

    # book_then_pay: a paid invoice marks its linked appointments paid, fanning out over the whole set
    # (STORY-2.5). source.appointment_ids[] may be empty (a no_booking-only purchase).
    source = invoice.get("source") or {}
    linked_ids = list(source.get("appointment_ids") or ([source["appointment_id"]] if source.get("appointment_id") else []))
    appointments_repo = appointments_repo or (appointments_repository(mode=mode) if os.environ.get("SERVICES_TABLE") else None)
    if new_status == "paid" and linked_ids and appointments_repo:
        for linked_appointment_id in linked_ids:
            try:
                appt = appointments_repo.get(tenant_id, linked_appointment_id)
                if appt and appt.get("payment_status") != "paid":
                    appointments_repo.put({**appt, "payment_status": "paid", "invoice_id": invoice_id, "updated_at": now})
            except Exception:  # noqa: BLE001 - appointment sync must not fail the webhook
                pass

    # RESOLVED HERE, not merely accepted. Two other paths in this module resolve it lazily and this one
    # did not, so the caller's default of None travelled all the way down and a paid invoice told the
    # tenant nothing -- while the orphan sweep, which does resolve its own, shouted that the same payment
    # was unaccounted for. The only notification about this money was the alarming, wrong one.
    notifications_repo = notifications_repo or (
        notifications_repository(mode=mode) if os.environ.get("NOTIFICATIONS_TABLE") else None)
    if new_status == "paid" and notifications_repo:
        try:
            notifications_repo.put(invoice_paid_notification(updated, tenant_id, now))
        except Exception:  # noqa: BLE001
            print(json.dumps({"invoice_paid_notify_failed": {"invoice_id": invoice_id}}))

    # AND BY EMAIL, because a dashboard notice is only read by someone who opens the dashboard, and a
    # tenant who raised an invoice is waiting on the money rather than watching a screen. Sent to their
    # own verified address through the one identity resolver, so it carries the same business name as
    # everything else they send. Best-effort and last: the money is already recorded, and a mail failure
    # must not cost us that.
    if new_status == "paid":
        try:
            identity = sending_identity(tenant_id, mode=mode)
            recipient = str(identity.get("reply_to") or "").strip()
            if recipient:
                content = invoice_paid_tenant_email(
                    updated, business_name=str(identity.get("business_name") or ""),
                    dashboard_url=_invoice_dashboard_url())
                (mailer_send or send_email)(
                    to=recipient, subject=content["subject"], html=content["html"],
                    text=content["text"], from_name=str(identity.get("business_name") or ""),
                    reply_to=recipient, tenant_id=tenant_id)
            else:
                print(json.dumps({"invoice_paid_email_skipped": {
                    "invoice_id": invoice_id, "reason": "tenant has no verified address"}}))
        except Exception as exc:  # noqa: BLE001 - see above
            print(json.dumps({"invoice_paid_email_failed": {
                "invoice_id": invoice_id, "error": f"{type(exc).__name__}: {exc}"}}))

    return {"status": new_status, "invoice_id": invoice_id, "ledger_entry": ledger_written}


def _invoice_payment_intent(stripe_invoice: dict[str, Any]) -> str:
    """The PaymentIntent behind an invoice, read from `payments` rather than the removed top-level field.

    API version 2025-03-31.basil deleted `invoice.payment_intent`, because an invoice may now be settled
    by SEVERAL payments. The replacement is `invoice.payments[].payment.payment_intent`, which arrives
    only when expanded -- so this returns "" on an ordinary webhook payload, and callers must not depend
    on getting one. It exists so that a payload which DOES carry it is still understood, rather than
    silently treated as unpaid the way the old field now always is.
    """
    payments = (stripe_invoice.get("payments") or {})
    rows = payments.get("data") if isinstance(payments, dict) else payments
    for row in (rows if isinstance(rows, list) else []):
        payment = (row or {}).get("payment") or {}
        candidate = payment.get("payment_intent")
        if isinstance(candidate, dict):
            candidate = candidate.get("id")
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return ""


def _invoice_dashboard_url() -> str:
    """Where the tenant goes to see the invoice. Empty when DASHBOARD_URL is unset, which drops the
    button rather than emitting a link to "/"."""
    base = str(os.environ.get("DASHBOARD_URL") or "").rstrip("/")
    return f"{base}/invoices" if base else ""


def invoice_paid_notification(invoice: dict[str, Any], tenant_id: str, now: int) -> dict[str, Any]:
    customer = invoice.get("customer") or {}
    who = customer.get("name") or customer.get("email") or "A customer"
    return {
        "schema_version": "2026-05-29",
        "document_type": "notification",
        "tenant_id": tenant_id,
        "notification_id": f"notif_invpaid_{invoice.get('invoice_id', '')}",
        "type": "paid_invoice",
        "severity": "success",
        "title": "Invoice paid",
        "message": f"{who} paid invoice {invoice.get('invoice_id', '')}.",
        "status": "unread",
        "sort_priority": 100,
        "related": {"invoice_id": invoice.get("invoice_id", "")},
        "action": {"label": "View invoices", "route": "invoices"},
        "created_at": int(now),
        "read_at": None,
        "archived_at": None,
    }


def record_sale_ledger_entry(order: dict[str, Any], ledger_repo, now: int) -> bool:
    """Best-effort append of a sale entry to the transaction ledger. Never fails the webhook."""
    try:
        entry = sale_entry_from_order(order, now_epoch=now)
        if not entry:
            return False
        ledger_repo.append(entry)
        return True
    except Exception:  # noqa: BLE001 - ledger recording must not break checkout persistence
        return False


def _refunds_for_charge(charge: dict[str, Any], tenant_id: str, *, repository=None, secret_cipher=None,
                        fetcher=None) -> list[dict[str, Any]]:
    """The refunds on this charge, from the payload if it carries them, else from Stripe.

    `charge.refunds` is NOT in the webhook payload on 2026-05-27.preview -- verified from the stored
    payload of evt_3UO4bm21lLbLd4Y513V9tcf9, whose charge has `amount_refunded: 145` and `refunded: true`
    and no `refunds` key at all. The ledger loop reads `charge.refunds.data`, so it iterated nothing, the
    reconciliation reported `ledger_written: 0` and returned 200, and a refunded live order kept its sale
    entry with no reversal. Replaying the event cannot fix that: the payload is the same every time.

    Same credential resolution as `_actual_fees_for_session`. Never raises -- a refund that cannot be
    listed leaves the ledger incomplete, which is bad, but failing the delivery would make Stripe retry
    an event that will never succeed and eventually disable the endpoint.
    """
    existing = ((charge.get("refunds") or {}).get("data")) or []
    if existing:
        return list(existing)
    if not int(charge.get("amount_refunded") or 0):
        return []
    charge_id = str(charge.get("id") or "").strip()
    if not charge_id:
        return []
    if fetcher is not None:
        try:
            return list(fetcher(charge_id) or [])
        except Exception:  # noqa: BLE001
            return []
    mode = "live" if charge.get("livemode") else "test"
    try:
        stripe_repo = repository or stripe_keys_repository()
        stripe_keys = stripe_repo.get(tenant_id, mode=mode) or {}
        api_key, stripe_account = checkout_credentials(
            tenant_id, mode, stripe_keys, secret_cipher or KmsSecretCipher())
        if not api_key:
            return []
        listed = stripe_request("GET", "/refunds", api_key=api_key, stripe_account=stripe_account,
                                params={"charge": charge_id, "limit": 100})
        return list((listed or {}).get("data") or [])
    except Exception:  # noqa: BLE001
        return []


def record_refund_ledger_entry(ledger_repo, *, tenant_id: str, order: dict[str, Any], refund: dict[str, Any], payment_intent: str, charge_id: str, now: int) -> bool:
    """Best-effort append of a refund entry. Idempotent (deterministic entry id per stripe refund)."""
    try:
        stripe_refund_id = str(refund.get("id") or "").strip()
        if not stripe_refund_id:
            return False
        customer = order.get("customer") if isinstance(order.get("customer"), dict) else None
        entry = build_ledger_refund_entry(
            tenant_id=tenant_id,
            entry_id=f"le_refund_{stripe_refund_id}",
            occurred_at=now,
            mode="live" if order.get("mode") == "live" else "test",
            currency=str(order.get("currency") or "usd"),
            refund_amount=int(refund.get("amount") or 0),
            # THE POSTAGE THAT WENT BACK WITH IT. Never passed before, so a refunded order left its
            # shipping revenue standing: `gross` fell, `shipping_revenue` did not, and shipping margin was
            # overstated for every refunded order that had postage on it.
            #
            # Only a refund of the WHOLE order reverses it, and that is a limit rather than a shortcut --
            # a partial refund cannot be attributed between goods and postage from the amount alone, and
            # `ledger.refund_entry` says so in its own words. Guessing a share would make the margin
            # quietly wrong instead of visibly incomplete.
            shipping_reversed=(
                int(order.get("shipping_amount") or 0)
                if int(refund.get("amount") or 0) >= int(order.get("amount_total") or 0) > 0
                else 0
            ),
            idempotency_key=f"refund:{stripe_refund_id}",
            order_id=str(order.get("order_id") or "") or None,
            customer=customer,
            stripe={"refund_id": stripe_refund_id, "charge_id": charge_id, "payment_intent_id": payment_intent},
            source="reconciliation",
            now_epoch=now,
        )
        ledger_repo.append(entry)
        return True
    except Exception:  # noqa: BLE001 - ledger recording must not break refund reconciliation
        return False


def reconcile_charge_refunded(
    stripe_event: dict[str, Any],
    *,
    tenant_id: str,
    mode: str = "test",
    orders_repo=None,
    refunds_repo=None,
    ledger_repo=None,
    stripe_repo=None,
    secret_cipher=None,
    refunds_fetcher=None,
    now_fn: Callable[[], int] = lambda: int(time.time()),
) -> dict[str, Any]:
    """Reflect a Stripe refund on the local order and append ledger rows.

    Resolves the order from the charge's PaymentIntent via the orders GSI (works for both our
    refunds and Stripe-dashboard refunds), dedupes each Stripe refund against the ledger, and
    sets the order's authoritative refund aggregates from charge.amount_refunded.
    """
    charge = _event_data_object(stripe_event)
    payment_intent = str(charge.get("payment_intent") or "").strip()
    charge_id = str(charge.get("id") or "").strip()

    orders_repo = orders_repo or (orders_repository(mode=mode) if os.environ.get("ORDERS_TABLE") else None)
    if not orders_repo:
        return {"status": "skipped", "reason": "orders_repo_unavailable"}
    order = orders_repo.find_by_payment_intent(payment_intent) if payment_intent else None
    if not order:
        return {"status": "skipped", "reason": "order_not_found"}
    order_id = str(order.get("order_id") or "")
    currency = str(order.get("currency") or "usd")

    now = int(now_fn())
    # The CHARGE's own livemode decides the mode, exactly as it does for the order this refund belongs to.
    refund_mode = "live" if charge.get("livemode") else "test"
    refunds_repo = refunds_repo or (refunds_repository(mode=refund_mode)
                                    if os.environ.get("REFUNDS_TABLE") else None)
    ledger_repo = ledger_repo or (ledger_repository(mode=refund_mode)
                                  if os.environ.get("LEDGER_TABLE") else None)
    refunds = _refunds_for_charge(charge, tenant_id, repository=stripe_repo, secret_cipher=secret_cipher,
                                  fetcher=refunds_fetcher)
    ledger_written = 0
    for refund in refunds:
        stripe_refund_id = str(refund.get("id") or "").strip()
        if not stripe_refund_id:
            continue
        # Ledger refund entries are idempotent by deterministic id, so record them regardless of
        # whether the refunds table already has this refund (e.g. our own execute path recorded it).
        if ledger_repo:
            record_refund_ledger_entry(ledger_repo, tenant_id=tenant_id, order=order, refund=refund, payment_intent=payment_intent, charge_id=charge_id, now=now)
        if refunds_repo:
            try:
                if refunds_repo.find_by_stripe_refund(stripe_refund_id):
                    continue  # our execute path or a prior delivery already recorded it
                refund_metadata = refund.get("metadata") if isinstance(refund.get("metadata"), dict) else {}
                initiated_by = "admin" if refund_metadata.get("refund_request_id") else "stripe_dashboard"
                refunds_repo.put(build_refund_entry(
                    refund_id=stripe_refund_id,
                    tenant_id=tenant_id,
                    order_id=order_id,
                    payment_intent_id=payment_intent,
                    charge_id=charge_id,
                    amount=int(refund.get("amount") or 0),
                    currency=currency,
                    reason=str(refund.get("reason") or ""),
                    initiated_by=initiated_by,
                    stripe_refund_id=stripe_refund_id,
                    status=str(refund.get("status") or "succeeded"),
                    created_at=now,
                ))
                ledger_written += 1
            except RepositoryError:
                continue

    total_refunded = int(charge.get("amount_refunded") or 0)
    updated = set_refund_aggregates(order, amount_refunded=total_refunded, refund_count=len(refunds), at=now)
    orders_repo.put(updated)
    return {
        "status": "reconciled",
        "order_id": order_id,
        "amount_refunded": total_refunded,
        "ledger_written": ledger_written,
    }


def reconcile_dispute(
    stripe_event: dict[str, Any],
    *,
    tenant_id: str,
    mode: str = "test",
    orders_repo=None,
    ledger_repo=None,
    now_fn: Callable[[], int] = lambda: int(time.time()),
) -> dict[str, Any]:
    """Flag the order as disputed when a chargeback is opened, and tell the LEDGER about it.

    Flagging the order was all this did. PRD Phase 5 names `dispute` as one of the four financial events
    that must append an entry, and without one a disputed order kept counting as revenue -- every report
    containing a chargeback overstated what the tenant actually earned.
    """
    dispute = _event_data_object(stripe_event)
    payment_intent = str(dispute.get("payment_intent") or "").strip()
    orders_repo = orders_repo or (orders_repository(mode=mode) if os.environ.get("ORDERS_TABLE") else None)
    if not orders_repo or not payment_intent:
        return {"status": "skipped", "reason": "no_pi_or_repo"}
    order = orders_repo.find_by_payment_intent(payment_intent)
    if not order:
        return {"status": "skipped", "reason": "order_not_found"}
    now = int(now_fn())
    order["payment_status"] = "disputed"
    order["updated_at"] = now
    orders_repo.put(order)
    recorded = record_dispute_ledger_entry(dispute, order, ledger_repo, now)
    return {"status": "disputed", "order_id": order.get("order_id", ""), "ledger_entry": recorded}


def record_dispute_ledger_entry(dispute: dict[str, Any], order: dict[str, Any], ledger_repo, now: int) -> bool:
    """Best-effort append of a dispute entry. Never fails the reconciliation.

    Idempotent on Stripe's dispute id, so a re-delivered `charge.dispute.created` overwrites the same row
    rather than reversing the sale twice.
    """
    try:
        repo = ledger_repo or (ledger_repository(mode="live" if order.get("mode") == "live" else "test")
                               if os.environ.get("LEDGER_TABLE") else None)
        if repo is None:
            return False
        entry = dispute_entry_from_event(dispute, order, now_epoch=now)
        if not entry:
            return False
        repo.append(entry)
        return True
    except Exception:  # noqa: BLE001 - ledger recording must not break dispute reconciliation
        return False


def _tip_manage_url(tenant_id, tip_tokens_repo, *, customer_id, email, subscription_id, live, now) -> str:
    """Mint one manage link. Shared by the first charge and every renewal, so both mint the same thing."""
    base_url = os.environ.get("PUBLIC_API_BASE_URL", "").rstrip("/")
    if not base_url or not customer_id or tip_tokens_repo is None:
        return ""
    token = secrets.token_urlsafe(24)
    tip_tokens_repo.put(manage_token_doc(
        tenant_id, token,
        email=email,
        stripe_customer_id=customer_id,
        subscription_id=subscription_id,
        mode="live" if live else "test",
        now=int(now),
    ))
    return f"{base_url}/tips/manage?t={token}"


def notify_tip_renewal(
    stripe_event,
    *,
    tenant_id,
    event_type,
    mode="test",
    tip_tokens_repo=None,
    mailer_send=None,
    context_loader=None,
    now_fn=lambda: int(time.time()),
) -> dict[str, Any]:
    """Tell a supporter their repeating tip was charged, with a FRESH cancel link.

    Every repeat charge gets one (author, 2026-09-14). Two reasons, and the second is the load-bearing one:
    a recurring charge nobody was told about is the most reliable way to produce a dispute, and the link in
    the first receipt is the one a supporter cannot find a year later — so the newest email always carries a
    working one, and the token's lifetime stops being the thing holding this up.

    Only `subscription_cycle`: the subscription's FIRST invoice is the checkout the supporter just completed,
    and it already produced a receipt carrying a link. Sending this too would be two emails for one charge.
    """
    if event_type != "invoice.payment_succeeded":
        return {"status": "ignored", "event": event_type}
    invoice = _event_data_object(stripe_event)
    if str(invoice.get("billing_reason") or "") != "subscription_cycle":
        return {"status": "skipped", "reason": "not_a_renewal"}

    # Session metadata never reaches the subscription, so checkout stamps subscription_data[metadata]; the
    # invoice carries it back under subscription_details (line metadata is the older shape, kept as a
    # fallback rather than an API round trip inside a webhook).
    details = invoice.get("subscription_details") if isinstance(invoice.get("subscription_details"), dict) else {}
    metadata = details.get("metadata") if isinstance(details.get("metadata"), dict) else {}
    if not metadata:
        lines = ((invoice.get("lines") or {}).get("data") or [])
        first = lines[0] if lines and isinstance(lines[0], dict) else {}
        metadata = first.get("metadata") if isinstance(first.get("metadata"), dict) else {}
    if str(metadata.get("tip") or "") != "1":
        return {"status": "skipped", "reason": "not_a_tip"}

    email = str(invoice.get("customer_email") or "").strip()
    if not email:
        return {"status": "skipped", "reason": "no_customer_email"}

    now = int(now_fn())
    try:
        manage_url = _tip_manage_url(
            tenant_id, tip_tokens_repo,
            customer_id=str(invoice.get("customer") or ""),
            email=email,
            subscription_id=invoice_subscription_id(invoice),
            live=bool(invoice.get("livemode")),
            now=now,
        )
        context = (context_loader or load_tenant_email_context)(
            tenant_id, page_id=str(metadata.get("page_id") or ""), mode=mode)
        content = tip_renewal_content(
            business_name=context.get("business_name", ""),
            amount=int(invoice.get("amount_paid") or 0),
            currency=str(invoice.get("currency") or "usd"),
            interval=str(metadata.get("tip_recurring") or "month"),
            manage_url=manage_url,
            support_email=context.get("support_email", ""),
        )
        (mailer_send or send_email)(
            to=email,
            subject=content["subject"],
            html=content["html"],
            text=content["text"],
            from_name=context.get("business_name", ""),
            reply_to=context.get("support_email", ""),
            tenant_id=tenant_id,
        )
        return {"status": "sent", "to": email, "manage_link": bool(manage_url)}
    except Exception as exc:  # noqa: BLE001 - a renewal notice must never fail the webhook
        return {"status": "failed", "error": str(exc)}


def mint_tip_manage_link(session, order, tenant_id, tip_tokens_repo, now) -> str:
    """The link a supporter uses to stop a RECURRING tip, minted when the subscription is created.

    We ask supporters for no account (plans/PAY_WHAT_YOU_WANT.md §5g), so this link is the whole of how one
    cancels. Only for repeating tips: a one-off has nothing to manage.

    Best-effort, like every other side effect here -- a webhook that raises gets retried and duplicates
    writes. A missing link costs the supporter the self-serve route, not the tip.
    """
    metadata = session.get("metadata") if isinstance(session.get("metadata"), dict) else {}
    if not metadata.get("tip_recurring") or session.get("mode") != "subscription":
        return ""
    base_url = os.environ.get("PUBLIC_API_BASE_URL", "").rstrip("/")
    customer_id = str((order.get("customer") or {}).get("stripe_customer_id") or "").strip()
    email = str((order.get("customer") or {}).get("email") or "").strip()
    if not base_url or not customer_id or tip_tokens_repo is None:
        return ""
    try:
        return _tip_manage_url(
            tenant_id, tip_tokens_repo,
            customer_id=customer_id, email=email,
            subscription_id=str(session.get("subscription") or ""),
            live=bool(session.get("livemode")), now=now,
        )
    except Exception:  # noqa: BLE001 - a missing manage link must not fail the webhook
        return ""


def resolve_download_links(order: dict[str, Any], tenant_id: str, products_repo) -> list[dict[str, str]]:
    """Download links for any digital product on the order (for the receipt). Best-effort."""
    try:
        product_id = str((order.get("product") or {}).get("product_id") or "")
        if not product_id or not products_repo:
            return []
        product = products_repo.get(tenant_id, product_id)
        if not product:
            return []
        return digital_download_links(order, product, os.environ.get("PUBLIC_API_BASE_URL", ""))
    except Exception:  # noqa: BLE001 - download links must not fail the webhook
        return []


def load_tenant_email_context(tenant_id: str, *, page_id: str = "", mode: str = "live") -> dict[str, str]:
    """What the receipt BODY says the business is called, and where a reply goes.

    `page_id` and `mode` name WHICH of the tenant's businesses sold this, through the one resolver every
    emitter shares (plans/SITE_AS_BUSINESS_IDENTITY.md §4). Without them a tenant running two Sites got
    one business's name on the other's receipt; with them a receipt is signed by the Site whose page the
    buyer actually bought from. The mode is not optional in practice -- a Site lives at
    `SITE#<mode>#<site_id>`, so a test-mode order resolved against live answers with nothing.

    Resolved from the same place the envelope is (`sending_identity`), because they were resolved
    from different places and it showed: the first real renewal receipt (prod, 2026-09-23) arrived From
    "Poliaxis Nutrition" — the mailer's choke point had done its job — with the subject "Your order
    receipt" and no business name in the card. The body was still reading `TenantProfile.business_name`
    and `platform_config.support.email`, which are empty on every tenant and in every environment. Fixing
    the envelope and leaving the body on dead fields fixed the half a recipient sees in the sender line and
    missed the half they read.

    TenantProfile is kept as a fallback rather than deleted: it is where a business name WOULD live if one
    were ever written there, and preferring it over an empty answer costs nothing.
    """
    identity = sending_identity(tenant_id, page_id=page_id, mode=mode)
    business_name = identity.get("business_name") or ""
    support_email = identity.get("reply_to") or ""
    if not business_name and os.environ.get("TENANT_PROFILES_TABLE"):
        profile = tenant_profiles_repository().get(tenant_id, tenant_id) or {}
        business_name = str(profile.get("business_name") or "").strip()
    if not support_email and os.environ.get("PLATFORM_CONFIG_TABLE"):
        config = platform_config_repository().get(tenant_id) or {}
        support_email = str(((config.get("support") or {}).get("email")) or "").strip()
    # The store's timezone, for the payment times a receipt prints (plans/CUSTOMER_RECEIPTS.md §2). From
    # the same Site that signs it; UTC when the business has said nothing that places it.
    from stripe_link.domain.store_timezone import store_timezone

    timezone = store_timezone(identity.get("organization") or {}) or "UTC"
    return {"business_name": business_name, "support_email": support_email, "timezone": timezone}


def send_order_receipt(
    order: dict[str, Any],
    tenant_id: str,
    *,
    mailer_send: Callable[..., Any] | None = None,
    context_loader: Callable[..., dict[str, str]] | None = None,
    download_links: list[dict[str, str]] | None = None,
    manage_url: str = "",
) -> dict[str, Any]:
    """Best-effort receipt email. Never raises -- Stripe would retry and duplicate writes."""
    email = str(((order.get("customer") or {}).get("email")) or "").strip()
    if not email:
        return {"status": "skipped", "reason": "no_customer_email"}
    try:
        context = (context_loader or load_tenant_email_context)(
            tenant_id, page_id=str((order.get("attribution") or {}).get("page_id") or ""),
            mode=str(order.get("stripe_mode") or order.get("mode") or "live"))
        content = receipt_content(
            order,
            business_name=context.get("business_name", ""),
            support_email=context.get("support_email", ""),
            download_links=download_links,
            manage_url=manage_url,
        )
        (mailer_send or send_email)(
            to=email,
            subject=content["subject"],
            html=content["html"],
            text=content["text"],
            from_name=context.get("business_name", ""),
            reply_to=context.get("support_email", ""),
            tenant_id=tenant_id,
        )
        return {"status": "sent", "to": email}
    except Exception as exc:  # noqa: BLE001 - receipt failure must not fail the webhook
        return {"status": "failed", "error": str(exc)}


def scheduled_sweeps(event, context, *, reconcile=None, receipts_sweep=None) -> dict[str, Any]:
    """The five-minute schedule: fee reconciliation and receipt reconciliation, as SEPARATE steps.

    Each in its own try/except (plans/CUSTOMER_RECEIPTS.md Phase 0), so a Stripe outage that breaks the fee
    pass cannot stop a receipt going out, and a receipts fault cannot stop fees being corrected.
    """
    if reconcile is None:
        from handlers.fee_reconciliation import handler as reconcile
    if receipts_sweep is None:
        receipts_sweep = run_receipt_sweep
    out: dict[str, Any] = {}
    for name, step in (("fees", lambda: reconcile(event, context)), ("receipts", receipts_sweep)):
        try:
            out[name] = step()
        except Exception as exc:  # noqa: BLE001 - see docstring
            print(f"[sweep] {name} step failed: {type(exc).__name__}: {exc}")
            out[name] = {"failed": f"{type(exc).__name__}: {exc}"}
    return out


def run_receipt_sweep(now: int | None = None) -> dict[str, Any]:
    """Recover payment attempts, finalize owed updates and submit due deliveries (domain/receipting)."""
    from stripe_link.domain.receipting.service import sweep
    from stripe_link.receipt_gateways import production_deps
    from stripe_link.repositories.receipts import receipt_store

    store = receipt_store()
    if store is None:
        return {"skipped": "no_receipts_table"}
    tally = sweep(store, now=int(now if now is not None else time.time()), deps=production_deps())
    print(f"[sweep] receipts: {tally}")
    return tally


def _deliver_inline(receipts, tenant_id: str, mode: str, delivery_key: str, now: int, deps=None,
                    receipt_mailer=None, email_context_loader=None) -> dict[str, Any]:
    """Submit receipt #1 now. Never raises: the delivery is queued either way, and the sweep retries it."""
    if not delivery_key:
        return {"status": "skipped", "reason": "no_customer_email"}
    from stripe_link.domain.receipting.service import deliver
    from stripe_link.receipt_gateways import delivery_deps

    if deps is None:
        deps = delivery_deps()
        if receipt_mailer:
            deps.mailer = receipt_mailer
        if email_context_loader:
            deps.email_context = email_context_loader
    try:
        return {"status": deliver(receipts, tenant_id=tenant_id, mode=mode, delivery_key=delivery_key,
                                  now=now, deps=deps)}
    except Exception as exc:  # noqa: BLE001 - see docstring
        print(f"[webhook] receipt delivery {delivery_key} left for the sweep: {type(exc).__name__}: {exc}")
        return {"status": "queued", "error": str(exc)}


def dynamodb_table(table_name: str):
    if not table_name:
        return None
    import boto3

    return boto3.resource("dynamodb").Table(table_name)


def checkout_session_record(stripe_event: dict[str, Any], session: dict[str, Any], tenant_id: str, now: int) -> dict[str, Any]:
    metadata = session.get("metadata") if isinstance(session.get("metadata"), dict) else {}
    return {
        "session_id": session.get("id", ""),
        "tenant_id": tenant_id,
        "stripe_event_id": stripe_event.get("id", ""),
        "stripe_account_id": stripe_event.get("account", ""),
        "mode": "live" if stripe_event.get("livemode") else "test",
        "status": session.get("status", ""),
        "payment_status": session.get("payment_status", ""),
        "amount_total": int(session.get("amount_total") or 0),
        "currency": session.get("currency") or "usd",
        "customer_id": session.get("customer", ""),
        "payment_intent_id": session.get("payment_intent", ""),
        "metadata": metadata,
        "raw": session,
        "created_at": int(session.get("created") or now),
        "updated_at": now,
    }


def fee_breakdown_from_session(
    session: dict[str, Any],
    billing_config_loader: Callable[[], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    metadata = session.get("metadata") if isinstance(session.get("metadata"), dict) else {}
    amount = int(session.get("amount_total") or 0)
    # POSTAGE IS NOT THE PLATFORM'S TO TAKE A CUT OF (the author, 2026-09-30: "No -- merchandise only").
    #
    # This recomputed the whole split from `amount_total`, so once a shipping line existed it reported a
    # platform fee the platform never charged: a $62.77 order with $5.98 postage recorded 314 against the
    # 284 Stripe actually took, and understated the tenant's payout by the difference. Checkout was always
    # right -- it sends `application_fee_amount` from the merchandise subtotal -- but the ORDER RECORD is
    # what the dashboard, the ledger and the tenant's own accounting read. Caught on a real dev order by
    # comparing the stored fees against the charge's balance transaction (2026-10-01).
    shipping = int((session.get("shipping_cost") or {}).get("amount_total") or 0)
    # ...nor postage folded into an add-on line (`bump_postage`, stamped only when it applied). Checkout
    # leaves it out of `application_fee_amount`, so the estimate must leave it out too or every such order
    # would show a discrepancy that is not one (plans/ORDER_BUMP_PLATFORM_FEE.md B1.6).
    #
    # `bump_postage` is PER UNIT; `bump_postage_total` is what was charged, quantities included. A session
    # older than the total (2026-12-10) could only ever hold one of each add-on, so its per-unit sum IS
    # its total.
    #
    # Since Stage 2 a one-time checkout charges it INSIDE the shipping option, so Stripe's shipping amount
    # already holds it and adding it again would understate the expected fee
    # (plans/SHIPPING_MANAGEMENT.md §6, the main regression risk named there).
    if not additional_shipping_in_rate(metadata):
        shipping += additional_shipping_total(metadata)
    return settled_breakdown(
        charged_amount=amount,
        shipping_amount=shipping,
        currency=session.get("currency") or "usd",
        product_type=metadata.get("product_type") or "physical",
        fee_handling="standard",
        pricing_model="recurring" if session.get("mode") == "subscription" else "one_time",
        tenant_plan=metadata.get("tenant_plan") or "free",
        billing_config=cached_billing_config(billing_config_loader),
    )


def plan_order_review_invite(order_record: dict[str, Any], tenant_id: str, products_repo, invites_repo, now: int) -> bool:
    """Plan a post-purchase review invite for a paid order (plans/REVIEWS.md P2). Idempotent — a re-delivered
    webhook won't overwrite an in-progress sequence (which would reset the already-sent steps). Best-effort."""
    if not invites_repo or order_record.get("status") != "paid":
        return False
    customer = order_record.get("customer") or {}
    order_product = order_record.get("product") or {}
    product_id = str(order_product.get("product_id") or "").strip()
    if not str(customer.get("email") or "").strip() or not product_id:
        return False
    invite_id = f"invite_{order_record.get('order_id', '')}"
    try:
        if invites_repo.get(tenant_id, invite_id):
            return False  # already planned for this order
        product = (products_repo.get(tenant_id, product_id) if products_repo else None) \
            or {"product_id": product_id, "name": order_product.get("name")}
        invite = plan_invite(tenant_id=tenant_id, invite_id=invite_id, order_id=order_record.get("order_id", ""),
                             product=product, customer=customer,
                             # Free: the order already records WHERE the buyer converted, so the invite
                             # can carry it and the sweep need not guess which of the tenant's businesses
                             # to sign as. Read from `attribution`, which is where every order builder
                             # puts it (see attribution_from_metadata) -- there is no top-level page_id.
                             page_id=str((order_record.get("attribution") or {}).get("page_id") or ""),
                             now=now)
        invites_repo.put(invite)
        return True
    except Exception:  # noqa: BLE001 — invites are an enhancement; never fail order persistence on them
        return False


STRIPE_LINE_ITEMS_URL = "https://api.stripe.com/v1/checkout/sessions/{}/line_items"


def fetch_session_line_items(session_id: str, *, api_key: str, stripe_account: str = "", opener=None) -> list[dict[str, Any]]:
    """GET a completed Checkout Session's line items from Stripe (price expanded), so a fulfilled order can
    itemize opted-in order bumps (plans/SALES_FUNNELS.md P2). The webhook event never carries line items.
    Best-effort — returns [] on ANY failure so a missing itemization never blocks order recording."""
    if not session_id or not api_key:
        return []
    opener = opener or urlopen
    # `data.price.product` too: an add-on chosen on our page is priced inline, and inline prices carry no
    # metadata of their own -- the marker and our price id ride on the PRODUCT (checkout.py, B1).
    url = STRIPE_LINE_ITEMS_URL.format(session_id) + "?limit=100&expand[]=data.price.product"
    headers = {
        "Authorization": f"Basic {b64encode((api_key + ':').encode('utf-8')).decode('ascii')}",
        "Stripe-Version": "2024-06-20",
    }
    if stripe_account:
        headers["Stripe-Account"] = stripe_account
    try:
        request = Request(url, headers=headers, method="GET")
        with opener(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))
        return data.get("data") or []
    except Exception:  # noqa: BLE001 - itemization is best-effort; never break fulfillment over it
        return []


STRIPE_PAYMENT_INTENT_URL = "https://api.stripe.com/v1/payment_intents/{}"
# The invoice route to the same charge. A subscription cycle invoice does not always carry a
# payment_intent, so an invoice-born order may have no PaymentIntent to ask about -- see
# `fetch_actual_fees_for_invoice`.
STRIPE_INVOICE_URL = "https://api.stripe.com/v1/invoices/{}"

# PRE-BASIL, AND IT HAS TO BE. Stripe's Basil release (2025-03-31) removed `charge` from the Invoice
# object -- along with `payment_intent`, which is the whole reason the invoice route exists. The invoice
# fee read below depends on `invoice.charge`, so this pin is load-bearing, not housekeeping: bump it past
# Basil and the expand returns nothing, the fee silently stays our rounded-up estimate, and the ledger
# audit starts reporting a cent every five minutes again with no way to resolve it.
#
# `tests/test_fee_read_api_version.py` fails if this moves, so the bump is a decision someone makes on
# purpose rather than a tidy-up. The modern replacement is /v1/invoice_payments (or expanding
# `payments.data.payment.payment_intent`), which is the work that has to happen FIRST if this ever moves.
FEE_READ_API_VERSION = "2024-06-20"


def fees_from_payment_intent(payment_intent: Any) -> dict[str, int]:
    """`{stripe_fee, platform_fee, net}` off an ALREADY-EXPANDED PaymentIntent, or `{}` when it does not carry one.

    Split out of `fetch_actual_fees` so a caller that has just created the PaymentIntent and expanded
    `latest_charge.balance_transaction` on the create call can read the real fee without a second round
    trip -- which is also the only chance an upsell gets, since it asks the instant the charge is made.
    """
    if not isinstance(payment_intent, dict):
        return {}
    charge = payment_intent.get("latest_charge")
    txn = charge.get("balance_transaction") if isinstance(charge, dict) else None
    # DELEGATED since 2026-10-11: the charge-listing reader in `domain/reconciliation.py` needs the same
    # split, and two copies of "which fee_details entry is Stripe's own" would eventually disagree. An
    # unsettled balance transaction still returns {} -- not an error, and not a reason to overwrite a
    # usable estimate with nothing.
    #
    # `platform_fee` is KEPT since 2026-12-09: it is what Stripe collected, which for an order bump is not
    # what checkout's policy figure says (see `domain/fee_reconciliation.true_up`).
    from stripe_link.domain.fee_reconciliation import fees_from_balance_transaction

    fees = fees_from_balance_transaction(txn)
    return {key: value for key, value in fees.items() if key in ("stripe_fee", "platform_fee", "net")}


def fees_from_invoice(invoice: Any) -> dict[str, int]:
    """`{stripe_fee, platform_fee, net}` off an ALREADY-EXPANDED invoice, or `{}` when it does not carry one.

    The invoice's own `charge` rather than its `payment_intent`: that is the field a cycle invoice always
    has once it is paid, and it is the whole reason this route exists.
    """
    if not isinstance(invoice, dict):
        return {}
    charge = invoice.get("charge")
    txn = charge.get("balance_transaction") if isinstance(charge, dict) else None
    from stripe_link.domain.fee_reconciliation import fees_from_balance_transaction

    fees = fees_from_balance_transaction(txn)
    return {key: value for key, value in fees.items() if key in ("stripe_fee", "platform_fee", "net")}


def _fetch_fees(url: str, *, api_key: str, stripe_account: str, opener, parse, subject: str
                ) -> dict[str, int]:
    """One GET, one parse. Shared so the PaymentIntent and invoice routes cannot drift on headers,
    timeout, or on what a failure does."""
    opener = opener or urlopen
    headers = {
        "Authorization": f"Basic {b64encode((api_key + ':').encode('utf-8')).decode('ascii')}",
        # PINNED, and deliberately older than the webhook endpoint's version. These are OUR outbound
        # reads, so the version is ours to choose, and on this one `invoice.charge` still exists -- which
        # is what makes the invoice route work without touching the endpoint's version at all.
        "Stripe-Version": FEE_READ_API_VERSION,
    }
    if stripe_account:
        headers["Stripe-Account"] = stripe_account
    try:
        request = Request(url, headers=headers, method="GET")
        with opener(request, timeout=15) as response:
            return parse(json.loads(response.read().decode("utf-8")))
    except Exception as exc:  # noqa: BLE001 - the estimate stands; a true-up is an improvement
        # LOGGED, not merely swallowed. The estimate standing is the correct outcome either way, which is
        # exactly why a broken call here is invisible: the order records, the ledger records, and the
        # numbers look plausible because an estimate IS plausible. A bare `return {}` meant nobody could
        # tell a settling delay from a 401 (2026-10-04).
        print(f"[fees] true-up unavailable for {subject}: {type(exc).__name__}: {exc}")
        return {}


def fetch_actual_fees_for_invoice(invoice_id: str, *, api_key: str, stripe_account: str = "",
                                  opener=None) -> dict[str, int]:
    """What Stripe actually charged, reached through the INVOICE rather than a PaymentIntent.

    A subscription cycle invoice does not always carry a payment_intent, and `order_record_from_invoice`
    OMITS `payment_intent_id` when it is absent -- it must, because that field is a GSI key and an empty
    string fails the whole write. The consequence went unnoticed until 2026-10-19: such an order could
    never be trued up, so its fee stayed our rounded-UP estimate forever, and once Stripe settled the
    charge the ledger audit reported the one-cent gap every five minutes with no way to resolve it.

    Same contract as `fetch_actual_fees`: `{stripe_fee, platform_fee, net}`, or `{}` when it cannot be known.
    """
    if not invoice_id or not api_key:
        return {}
    return _fetch_fees(STRIPE_INVOICE_URL.format(invoice_id) + "?expand[]=charge.balance_transaction",
                       api_key=api_key, stripe_account=stripe_account, opener=opener,
                       parse=fees_from_invoice, subject=invoice_id)


def fetch_actual_fees(payment_intent_id: str, *, api_key: str, stripe_account: str = "",
                      opener=None) -> dict[str, int]:
    """What Stripe ACTUALLY charged, off the charge's balance transaction.

    PRD Phase 1 hygiene / Phase 5: *"reconcile the estimated `stripe_fee`/`net_payout` to the actual value
    from the charge's balance transaction"*. The PRD called `platform_fee` "already exact"; for an order bump it
    is not, so it is read here too (2026-12-09). Our `stripe_fee` is computed
    from the configured rate and rounds UP where Stripe rounds down, so a stored payout was a cent or two
    light on every single order -- small, systematic, and exactly the kind of drift that makes a tenant
    stop trusting a report.

    Returns `{stripe_fee, platform_fee, net}` in minor units, or `{}` when it cannot be known. **Best-effort**: an order
    must still record with the estimate rather than not record at all, so every failure is an empty dict.
    """
    if not payment_intent_id or not api_key:
        return {}
    return _fetch_fees(STRIPE_PAYMENT_INTENT_URL.format(payment_intent_id)
                       + "?expand[]=latest_charge.balance_transaction",
                       api_key=api_key, stripe_account=stripe_account, opener=opener,
                       parse=fees_from_payment_intent, subject=payment_intent_id)


def payment_facts_from_payment_intent(payment_intent: Any) -> dict[str, Any]:
    """The fee facts of `fees_from_payment_intent`, plus HOW the buyer paid (`payment_method`, the summary
    `domain/payment_methods.summarize` makes of the charge's `payment_method_details`).

    The method rides the SAME expanded GET the fee true-up already makes, so a receipt can say "Klarna" or
    "Visa •••• 4242" for no extra Stripe call (plans/POST_PURCHASE_PAYMENT_PATHS.md §3). Unlike the fee, the
    method is known the moment the charge exists -- an unsettled balance transaction still names it.
    """
    from stripe_link.domain.payment_methods import summarize

    facts: dict[str, Any] = dict(fees_from_payment_intent(payment_intent))
    charge = payment_intent.get("latest_charge") if isinstance(payment_intent, dict) else None
    method = summarize(charge.get("payment_method_details")) if isinstance(charge, dict) else {}
    if method:
        facts["payment_method"] = method
    return facts


def fetch_payment_facts(payment_intent_id: str, *, api_key: str, stripe_account: str = "",
                        opener=None) -> dict[str, Any]:
    """`fetch_actual_fees` plus the payment method, from the one GET. `fetch_actual_fees` keeps its own
    `{stripe_fee, platform_fee, net}`-or-`{}` contract, which the fee sweep depends on."""
    if not payment_intent_id or not api_key:
        return {}
    return _fetch_fees(STRIPE_PAYMENT_INTENT_URL.format(payment_intent_id)
                       + "?expand[]=latest_charge.balance_transaction",
                       api_key=api_key, stripe_account=stripe_account, opener=opener,
                       parse=payment_facts_from_payment_intent, subject=payment_intent_id)


def true_up_fees(fees: dict[str, Any], actual: dict[str, int] | None) -> dict[str, Any]:
    """Replace estimated fees with Stripe's, Stripe's own fee AND the platform fee it actually collected.

    Delegates to `domain/fee_reconciliation.true_up`, which documents the three platform figures and why the
    platform fee is no longer assumed exact (order bumps). Kept here because the webhook, the upsell path and
    the sweep all import it by this name.

    **Every result says which it is**: `fees_source` is `estimate` until Stripe answers, and
    `platform_fee_source` says the same of the platform fee, so a report can tell Stripe's figures from ours.
    """
    from stripe_link.domain.fee_reconciliation import true_up

    return true_up(fees, actual)


def _fetch_line_items_for_session(session, tenant_id, *, repository=None, secret_cipher=None, fetcher=None) -> list[dict[str, Any]]:
    """Resolve the tenant's Stripe creds for the session's mode and fetch its line items (best-effort). A
    `fetcher` override (tests) short-circuits the Stripe call. Never raises — a failure (incl. no keys table)
    just drops the itemization."""
    if fetcher is not None:
        try:
            return list(fetcher(session) or [])
        except Exception:  # noqa: BLE001
            return []
    session_id = str(session.get("id") or "")
    if not session_id:
        return []
    mode = "live" if session.get("livemode") else "test"
    try:
        stripe_repo = repository or stripe_keys_repository()
        stripe_keys = stripe_repo.get(tenant_id, mode=mode) or {}
        api_key, stripe_account = checkout_credentials(tenant_id, mode, stripe_keys, secret_cipher or KmsSecretCipher())
    except Exception:  # noqa: BLE001 - can't load creds -> skip itemization, keep the order
        return []
    return fetch_session_line_items(session_id, api_key=api_key, stripe_account=stripe_account)


def _actual_fees_for_session(session, tenant_id, *, repository=None, secret_cipher=None, fetcher=None):
    """The real Stripe fee for this session's charge, and how it was paid (`payment_method`), or {}.

    Same credential resolution as the line-item fetch, kept beside it for that reason. Never raises: the
    estimate stands when the actual cannot be had, which is also what happens for a payment method whose
    balance transaction has not settled yet.
    """
    if fetcher is not None:
        try:
            return dict(fetcher(session) or {})
        except Exception:  # noqa: BLE001
            return {}
    payment_intent = str(session.get("payment_intent") or "")
    if not payment_intent:
        return {}
    mode = "live" if session.get("livemode") else "test"
    try:
        stripe_repo = repository or stripe_keys_repository()
        stripe_keys = stripe_repo.get(tenant_id, mode=mode) or {}
        api_key, stripe_account = checkout_credentials(
            tenant_id, mode, stripe_keys, secret_cipher or KmsSecretCipher())
    except Exception:  # noqa: BLE001
        return {}
    return fetch_payment_facts(payment_intent, api_key=api_key, stripe_account=stripe_account)


def bump_postage_from_metadata(raw: Any) -> dict[str, int]:
    """`{stripe_price_id: surcharge}` from the session's `order_bump_shipping` stamp. `{}` when absent.

    Tolerant by design: this decides how an amount is CLASSIFIED (postage vs merchandise), never whether
    the order is recorded, so a malformed pair is skipped rather than raised. An older session predating
    the stamp simply has no postage to attribute.
    """
    out: dict[str, int] = {}
    for pair in str(raw or "").split(","):
        stripe_price_id, _, amount = pair.partition(":")
        stripe_price_id = stripe_price_id.strip()
        if not stripe_price_id:
            continue
        try:
            surcharge = int(amount)
        except (TypeError, ValueError):
            continue
        if surcharge > 0:
            out[stripe_price_id] = surcharge
    return out


def additional_shipping_total(metadata: dict[str, Any] | None) -> int:
    """What the add-ons' own shipping came to on this session, quantities included. 0 when none applied.

    `bump_postage` is PER UNIT; `bump_postage_total` is what was charged. A session older than the total
    (2026-12-10) could only ever hold one of each add-on, so its per-unit sum IS its total.
    """
    metadata = metadata or {}
    try:
        total = int(metadata.get("bump_postage_total"))
    except (TypeError, ValueError):
        total = sum(bump_postage_from_metadata(metadata.get("bump_postage")).values())
    return max(0, total)


def additional_shipping_in_rate(metadata: dict[str, Any] | None) -> bool:
    """Whether the add-ons' own shipping was charged inside the shipping option the buyer chose (one-time
    checkouts since Stage 2), rather than as a line of its own or inside the add-on's price."""
    return str((metadata or {}).get("bump_postage_in_shipping") or "") == "1"


def bump_postage_collected(line_items: list[dict[str, Any]] | None, surcharges: dict[str, int]) -> int:
    """How much POSTAGE the buyer paid inside the bump lines they actually took.

    Counted off what Stripe says was bought, not off what was offered: a bump is optional, so the offered
    surcharge is only collected when the box was ticked. Multiplied by quantity, because the surcharge is
    per unit and so is the parcel growth that justified it.
    """
    if not surcharges:
        return 0
    total = 0
    for line in line_items or []:
        if not line.get("is_order_bump"):
            continue
        surcharge = (surcharges.get(str(line.get("stripe_price_id") or ""))
                     or surcharges.get(str(line.get("price_id") or "")))
        if surcharge:
            total += surcharge * max(1, int(line.get("quantity") or 1))
    return total


def _is_postage_line(line: dict[str, Any]) -> bool:
    """The add-ons' postage, charged as its own line since 2026-12-09 (checkout.build_checkout_payload)."""
    price = line.get("price") if isinstance(line.get("price"), dict) else {}
    product = price.get("product") if isinstance(price.get("product"), dict) else {}
    meta = product.get("metadata") if isinstance(product.get("metadata"), dict) else {}
    return str(meta.get("bump_postage") or "") == "1"


def postage_line_total(line_items: list[dict[str, Any]] | None) -> int | None:
    """What the buyer paid on the separate postage line, before tax. None when the session had no such
    line -- a legacy session folded the postage into the add-on's own price instead."""
    lines = [line for line in line_items or [] if isinstance(line, dict) and _is_postage_line(line)]
    if not lines:
        return None
    return sum(int(line.get("amount_subtotal") or 0) for line in lines)


def order_line_items_from_stripe(line_items: list[dict[str, Any]] | None, bump_price_ids: set[str],
                                 currency: str, tiers: dict[str, dict[str, Any]] | None = None,
                                 bump_postage: dict[str, int] | None = None,
                                 bump_local_price_ids: set[str] | None = None,
                                 physical_units: dict[str, int] | None = None,
                                 shipping_management: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Normalize Stripe line items into the order's line_items, flagging which were pre-purchase order bumps
    (their Stripe price id was offered as an optional_item). plans/SALES_FUNNELS.md P2.

    WHICH TIER SOLD, when the offer sells several. A tiered offer prices 1 / 2 / 3 of a thing as three
    Prices of the same product, so every one of them arrives here as `quantity: 1` under the product's
    name and the order could not say which the buyer chose. The pointer back was always present and
    always discarded: we stamp our own `price_id` into each Stripe Price's metadata, and this fetch
    already expands `data.price` -- so the identifying key was sitting in the payload, unread.

    `tiers` is the offer's own `selectable_prices`, which carry both the size and the tenant's words for
    it (`domain/pricing.offer_price_tiers`). Absent for an order whose offer has since been deleted, in
    which case a line simply says no more than it used to.

    TWO KINDS OF ADD-ON LINE. A legacy session offered bumps as Stripe `optional_items`, recognised by their
    Stripe price id in `bump_price_ids`. From B1 an add-on is chosen on our page and priced inline; its
    PRODUCT carries `metadata.order_bump = "1"` and our price id, which must also be one the session named
    in `bump_local_price_ids` (plans/ORDER_BUMP_PLATFORM_FEE.md B1.6). Both stay readable.
    """
    items = []
    tiers = tiers or {}
    bump_local_price_ids = bump_local_price_ids or set()
    # POSTAGE ON ITS OWN LINE is shipping, not something sold: left out of the items (a packing slip or a
    # product report must not list "Postage"), and then no add-on line has postage inside it.
    itemized_postage = postage_line_total(line_items) is not None
    for line in line_items or []:
        if itemized_postage and _is_postage_line(line):
            continue
        price = line.get("price") if isinstance(line.get("price"), dict) else {}
        stripe_price_id = str(price.get("id") or "")
        product = price.get("product") if isinstance(price.get("product"), dict) else {}
        product_meta = product.get("metadata") if isinstance(product.get("metadata"), dict) else {}
        # OUR id for this price, from the metadata `build_price_params` stamps on every Price it creates --
        # or, for an inline add-on, from its product. Recorded whether or not a tier is known: it is the only
        # durable key from a Stripe line back to the catalogue, and a report that wants to group by price
        # needs it even when nothing is tiered.
        local_price_id = str((price.get("metadata") or {}).get("price_id") or product_meta.get("price_id") or "")
        chosen_bump = (str(product_meta.get("order_bump") or "") == "1"
                       and bool(local_price_id) and local_price_id in bump_local_price_ids)
        legacy_bump = bool(stripe_price_id) and stripe_price_id in bump_price_ids
        postage = (bump_postage or {}).get(stripe_price_id, 0) if legacy_bump else (
            (bump_postage or {}).get(local_price_id, 0) if chosen_bump and not itemized_postage else 0)
        tier = tiers.get(local_price_id) or {}
        items.append({
            "name": line.get("description") or "",
            "amount_subtotal": int(line.get("amount_subtotal") or 0),
            "amount_total": int(line.get("amount_total") or 0),
            "quantity": int(line.get("quantity") or 1),
            "currency": str(line.get("currency") or currency or "usd"),
            "stripe_price_id": stripe_price_id,
            "is_order_bump": legacy_bump or chosen_bump,
            **({"price_id": local_price_id} if local_price_id else {}),
            # WHICH PRODUCT this line sold. Without it a ledger entry can only be attributed to the
            # order's PRIMARY product, and with the whole order's gross against it that is not an
            # approximation but a wrong answer: Creatine Gummies read as $2,700.55 earned where its own
            # lines total $320.38, while a bump that had genuinely sold $28.90 read as zero because it is
            # never primary (measured 2026-10-06).
            **({"product_id": tier.get("product_id") or product_meta.get("product_id")}
               if tier.get("product_id") or product_meta.get("product_id") else {}),
            # The UNITS this one line represents -- 2, for a "2 Items" tier that Stripe calls quantity 1.
            # Written only when the offer says so, because a 1 nobody chose is indistinguishable from the
            # Stripe quantity already on the line.
            **({"unit_quantity": tier["quantity"]} if int(tier.get("quantity") or 1) > 1 else {}),
            # ...and the same fact for a line the offer's tiers do not describe -- a 2-pack add-on, a
            # fixed price that holds several. Checkout stamped it from the price (`physical_units`), so the
            # label packs what the buyer was quoted for. Under its OWN name: `unit_quantity` also feeds
            # the ledger's unit count, and a shipping correction must not move a report
            # (plans/SHIPPING_MANAGEMENT.md Stage 1).
            **({"shipping_unit_quantity": (physical_units or {})[local_price_id]}
               if int(tier.get("quantity") or 1) <= 1
               and int((physical_units or {}).get(local_price_id) or 0) > 1 else {}),
            # WHO SHIPS IT, as checkout priced it (`shipping_scope.snapshot_metadata`). Only a physical line
            # has one, and a session from before Stage 3 has none -- that line keeps reading the product.
            **({"shipping_management": (shipping_management or {})[local_price_id]}
               if (shipping_management or {}).get(local_price_id) else {}),
            **({"tier_label": tier["label"]} if tier.get("label") else {}),
            # HOW MUCH OF THIS LINE IS POSTAGE. An order bump's shipping surcharge is folded into the
            # price Stripe charges, so it arrives inside this line's total -- and it is ALSO recorded as
            # shipping revenue. Counted in both places a product report over-states merchandise by
            # exactly the surcharge, which is how a reconciliation came out $1.50 heavy (2026-10-06).
            **({"shipping_amount": postage * max(1, int(line.get("quantity") or 1))} if postage else {}),
        })
    return items


def persist_subscription_renewal(
    stripe_event: dict[str, Any],
    *,
    tenant_id: str,
    mode: str = "test",
    orders_table=None,
    orders_repo=None,
    notifications_repo=None,
    products_repo=None,
    ledger_repo=None,
    customers_repo=None,
    now_fn: Callable[[], int] = lambda: int(time.time()),
    billing_config_loader: Callable[[], dict[str, Any]] | None = None,
    receipt_mailer: Callable[..., Any] | None = None,
    email_context_loader: Callable[..., dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Record a subscription RENEWAL as an order, with its notification, ledger entry and receipt.

    `persist_invoice_event` deliberately tracks only invoices WE created (`metadata.invoice_id`), which is
    right for standalone invoicing and silently dropped every renewal: Stripe creates the cycle invoice, so
    it carries no such id. The money moved, the application fee was taken, and the app recorded nothing --
    no order to fulfil, no ledger entry, no notification (found 2026-09-22 from a real renewal).

    Scoped to `billing_reason == "subscription_cycle"`. The FIRST invoice of a subscription is
    `subscription_create`, and that purchase is already an order via checkout.session.completed -- counting
    it here too would double every new subscription.
    """
    invoice = _event_data_object(stripe_event)
    if not invoice:
        return {"status": "skipped", "reason": "missing_invoice"}
    if str(invoice.get("billing_reason") or "") != "subscription_cycle":
        return {"status": "skipped", "reason": "not_a_renewal"}
    metadata = invoice_subscription_metadata(invoice)
    # A repeating TIP is also a subscription, and it already has its own renewal path that emails the
    # supporter. A tip is a donation, not something to fulfil, so it must not become an order as well.
    if str(metadata.get("tip") or "").strip():
        return {"status": "skipped", "reason": "tip_renewal"}

    now = int(now_fn())
    orders_table = orders_table or dynamodb_table(os.environ.get("ORDERS_TABLE", ""))
    orders_repo = orders_repo or (orders_repository(mode=mode) if os.environ.get("ORDERS_TABLE") else None)
    notifications_repo = notifications_repo or (notifications_repository(mode=mode) if os.environ.get("NOTIFICATIONS_TABLE") else None)
    products_repo = products_repo or (products_repository(mode=mode) if os.environ.get("PRODUCTS_TABLE") else None)
    ledger_repo = ledger_repo or (ledger_repository(mode=mode) if os.environ.get("LEDGER_TABLE") else None)
    customers_repo = customers_repo or (customers_repository(mode=mode)
                                        if os.environ.get("CUSTOMERS_TABLE") else None)

    fees = fee_breakdown_from_invoice(invoice, metadata, billing_config_loader)
    catalog = _catalog(products_repo, tenant_id)
    order_record = order_record_from_invoice(
        invoice, tenant_id, now, fees, _catalog_names(catalog),
        shipping=catalog_shipping_by_stripe_id(catalog))
    order_id = str(order_record.get("order_id") or "")
    if not order_id:
        return {"status": "skipped", "reason": "missing_invoice_id"}

    # Same atomic claim as a checkout order: exactly one delivery writes it, so the receipt, notification
    # and ledger entry each fire once however many times Stripe retries.
    written: list[str] = []
    first_delivery = True
    if orders_table:
        if _claim_order(orders_table, order_record, tenant_id=tenant_id, mode=mode):
            written.append("order")
        else:
            first_delivery = False
    elif orders_repo:
        try:
            first_delivery = orders_repo.get(tenant_id, order_id) is None
        except Exception:  # noqa: BLE001 - never block persistence on the dedup probe
            first_delivery = True
        if first_delivery:
            orders_repo.put(order_record)
            written.append("order")

    if not first_delivery:
        return {"status": "duplicate", "order_id": order_id, "written": written,
                "receipt": {"status": "skipped", "reason": "duplicate_delivery"}}

    notification = notification_record_from_renewal(order_record, tenant_id, now)
    if notification and notifications_repo:
        notifications_repo.put(notification)
        written.append("notification")
    if ledger_repo and record_sale_ledger_entry(order_record, ledger_repo, now):
        written.append("ledger_entry")

    # THE CUSTOMER. Nothing here touched `customers` at all, so a subscriber never appeared on the
    # Customers screen and one already there stopped growing after signup -- for a business whose
    # revenue IS renewals, a customer list of people who once signed up (found 2026-10-11, from a
    # Dashboard reading "Customers 0" beside eight orders).
    #
    # Best-effort: the money is recorded and the subscription is live. A customer aggregate that will
    # not write is a reporting problem, and must not turn a renewal already banked into a failure
    # Stripe keeps retrying.
    if customers_repo:
        try:
            renewal_customer = customer_record_from_invoice(invoice, tenant_id, now)
            if renewal_customer:
                customers_repo.put(_merged_customer(customers_repo, tenant_id, renewal_customer))
                written.append("customer")
        except Exception as exc:  # noqa: BLE001 - see comment
            print(f"[webhook] renewal customer not recorded for {order_id}: "
                  f"{type(exc).__name__}: {exc}")

    receipt = send_order_receipt(
        order_record, tenant_id,
        mailer_send=receipt_mailer, context_loader=email_context_loader,
        download_links=resolve_download_links(order_record, tenant_id, products_repo),
    )
    return {"status": "stored", "order_id": order_id, "written": written, "receipt": receipt}


def fee_breakdown_from_invoice(
    invoice: dict[str, Any],
    metadata: dict[str, Any],
    billing_config_loader: Callable[[], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The renewal's fee split. Priced as `recurring`, which is what it is.

    Subscriptions charge no postage today, so `shipping_cost` is absent and the exemption is a no-op --
    but it is applied here anyway, so the day recurring shipping ships it does not need remembering.
    """
    shipping = int((invoice.get("shipping_cost") or {}).get("amount_total") or 0)
    return settled_breakdown(
        charged_amount=int(invoice.get("amount_paid") or invoice.get("amount_due") or 0),
        shipping_amount=shipping,
        currency=invoice.get("currency") or "usd",
        product_type=metadata.get("product_type") or "physical",
        fee_handling="standard",
        pricing_model="recurring",
        tenant_plan=metadata.get("tenant_plan") or "free",
        billing_config=cached_billing_config(billing_config_loader),
    )


def notification_record_from_renewal(order_record: dict[str, Any], tenant_id: str, now: int) -> dict[str, Any]:
    """The tenant's notification for a renewal. Says RENEWAL in as many words: the thing a tenant must not
    have to work out is whether this is a new customer or an existing one billing again."""
    items = order_record.get("line_items") or []
    what = str((items[0] or {}).get("name") or "Subscription") if items else "Subscription"
    amount = int(order_record.get("amount_total") or 0)
    currency = str(order_record.get("currency") or "usd").upper()
    email = str((order_record.get("customer") or {}).get("email") or "")
    return {
        "tenant_id": tenant_id,
        "notification_id": f"notif_{order_record.get('order_id')}",
        "document_type": "notification",
        "type": "subscription_renewed",
        "title": f"Subscription renewed — {what}",
        "body": f"{email or 'A customer'} was billed {amount / 100:.2f} {currency} for {what}. "
                f"This renewal needs fulfilling like any other order.",
        "order_id": order_record.get("order_id"),
        "read": False,
        "created_at": now,
        "updated_at": now,
    }


def invoice_subscription_metadata(invoice: dict[str, Any]) -> dict[str, Any]:
    """The SUBSCRIPTION's metadata as seen from one of its invoices.

    Stripe puts it in different places depending on API version, and a renewal invoice we did not create
    carries none of its own -- so look in each place rather than trusting one.
    """
    # The account is on 2026-05-27.preview, which moved subscription_details UNDER `parent` (verified from
    # a stored webhook payload, 2026-09-24). Looking only at the old top-level key returned {} for every
    # renewal -- so a subscription's silo stamp, which S1b writes to subscription_data.metadata precisely so
    # renewals inherit it, was never found. Check the current place first, then the legacy ones.
    parent = invoice.get("parent")
    if isinstance(parent, dict):
        parent_details = parent.get("subscription_details")
        if isinstance(parent_details, dict) and isinstance(parent_details.get("metadata"), dict):
            if parent_details["metadata"]:
                return parent_details["metadata"]
    details = invoice.get("subscription_details")
    if isinstance(details, dict) and isinstance(details.get("metadata"), dict):
        return details["metadata"]
    lines = ((invoice.get("lines") or {}).get("data") or []) if isinstance(invoice.get("lines"), dict) else []
    for line in lines:
        if isinstance(line, dict) and isinstance(line.get("metadata"), dict) and line["metadata"]:
            return line["metadata"]
    return {}


def invoice_subscription_id(invoice: dict[str, Any]) -> str:
    """The subscription this invoice bills, across API versions.

    `invoice.subscription` is gone on 2026-05-27.preview, so every renewal order was stored with an empty
    `subscription_id` -- nothing could tie a renewal back to the subscription that produced it.
    """
    direct = str(invoice.get("subscription") or "").strip()
    if direct:
        return direct
    parent = invoice.get("parent")
    if isinstance(parent, dict):
        details = parent.get("subscription_details")
        if isinstance(details, dict):
            return str(details.get("subscription") or "").strip()
    return ""


def catalog_names_by_stripe_id(products_repo, tenant_id: str) -> dict[str, str]:
    """stripe product/price id -> the tenant's OWN product name. Best effort; {} is a fine answer.

    A renewal invoice has no product name of ours on it, only Stripe's generated `description`. When Stripe
    cannot name the product either it falls back to the amount, which is how a receipt came to read
    "1 x $197.92 (at $197.92 / day)" (prod, 2026-09-24).
    """
    return _catalog_names(_catalog(products_repo, tenant_id))


def _catalog(products_repo, tenant_id: str) -> list[dict[str, Any]]:
    """The tenant's products, or `[]`. Read ONCE per renewal, for the line names and for who ships each
    line. Best effort: neither a nicer name nor a shipping record may cost the order its write."""
    if not products_repo or not tenant_id:
        return []
    try:
        return [p for p in (products_repo.list_for_tenant(tenant_id) or []) if isinstance(p, dict)]
    except Exception:  # noqa: BLE001
        return []


def _stripe_ids(product: dict[str, Any]) -> list[str]:
    return [key for key in (str(product.get("stripe_product_id") or "").strip(),
                            *[str((price or {}).get("stripe_price_id") or "").strip()
                              for price in (product.get("prices") or [])]) if key]


def _catalog_names(products: list[dict[str, Any]]) -> dict[str, str]:
    index: dict[str, str] = {}
    for product in products:
        name = str(product.get("name") or "").strip()
        if not name:
            continue
        for key in _stripe_ids(product):
            index[key] = name
    return index


def catalog_shipping_by_stripe_id(products: list[dict[str, Any]] | None) -> dict[str, str]:
    """stripe product/price id -> `platform` | `external`, for the products that are posted.

    WHO SHIPS A RENEWAL is decided when the renewal's order is CREATED, from the product as it is that
    day (plans/SHIPPING_MANAGEMENT.md §9.12). A subscription runs for years, and a merchant who moves a
    product to a supplier in March means the April box to come from the supplier: that is an intentional
    change to future orders. What it must never do is reach back -- so the answer is written onto each
    line of the new order here, and that order keeps it whatever the product says later.
    """
    index: dict[str, str] = {}
    for product in products or []:
        kind = shipping_scope.classify(product)
        if kind not in shipping_scope.MANAGEMENT:
            continue
        for key in _stripe_ids(product):
            index[key] = kind
    return index


def order_line_items_from_invoice(invoice: dict[str, Any], names: dict[str, str] | None = None,
                                  metadata: dict[str, Any] | None = None,
                                  shipping: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """The renewal's line items, in the same shape a checkout order carries.

    Built from the INVOICE's own lines rather than from subscription metadata, because subscriptions
    created before renewals were recorded have no metadata at all -- and the lines are what has to be
    fulfilled either way. An invoice line calls its total `amount`, where a session line has
    `amount_total`/`amount_subtotal`; normalising here keeps every downstream reader (fulfilment, receipts,
    shipping) on one shape.
    """
    currency = str(invoice.get("currency") or "usd")
    lines = ((invoice.get("lines") or {}).get("data") or []) if isinstance(invoice.get("lines"), dict) else []
    items = []
    for line in lines:
        if not isinstance(line, dict):
            continue
        price = line.get("price") if isinstance(line.get("price"), dict) else {}
        # 2026-05-27.preview replaced `line.price` with `line.pricing.price_details`, so both ids came back
        # empty on every renewal -- which broke more than the receipt line: download links and fulfilment
        # resolve a product through them too.
        pricing = line.get("pricing") if isinstance(line.get("pricing"), dict) else {}
        price_details = pricing.get("price_details") if isinstance(pricing.get("price_details"), dict) else {}
        price_id = str(price.get("id") or price_details.get("price") or "")
        product_id = str(price.get("product") or price_details.get("product") or "")
        amount = int(line.get("amount") or 0)
        # Best name first. Our catalogue knows the current name; the subscription's own metadata carries the
        # name as it was SOLD (our checkout writes product_name there, verified on a live subscription); and
        # Stripe's description is the last resort, because it restates the amount when Stripe has no name
        # either -- which is how a receipt came to read "1 x $197.92 (at $197.92 / day)".
        catalog_name = (names or {}).get(product_id) or (names or {}).get(price_id) or ""
        sold_as = str((metadata or {}).get("product_name") or "").strip() if len(lines) == 1 else ""
        # WHO SHIPS IT, recorded on EVERY physical line of the new order (plans/SHIPPING_MANAGEMENT.md
        # §9.12). First the catalogue as it is today, matched on the ids the invoice line itself carries
        # -- Stripe's price and product -- so a renewal of any number of lines is covered, and a product
        # the merchant has since moved to another way of shipping renews the way they now ship it.
        #
        # Only where the catalogue cannot say (the product was deleted, or would not read) does the
        # SIGN-UP's own record answer, and that can be matched only where there is nothing to match: one
        # line, and the subscription's own price. A line neither can speak for gets no record, and is
        # classified when it is read, as every older order is. Nothing is guessed.
        managed = (shipping or {}).get(price_id) or (shipping or {}).get(product_id) or ""
        if not managed and len(lines) == 1 and price_id not in (names or {}) and product_id not in (names or {}):
            managed = shipping_scope.snapshot_from_metadata(metadata).get(
                str((metadata or {}).get("price_id") or "")) or ""
        items.append({
            "name": catalog_name or sold_as or line.get("description") or "",
            "amount_subtotal": amount,
            "amount_total": amount,
            "quantity": int(line.get("quantity") or 1),
            "currency": str(line.get("currency") or currency),
            "stripe_price_id": price_id,
            "stripe_product_id": product_id,
            "is_order_bump": False,
            **({"shipping_management": managed} if managed else {}),
        })
    return items


def order_record_from_invoice(invoice: dict[str, Any], tenant_id: str, now: int, fees: dict[str, Any],
                              names: dict[str, str] | None = None,
                              shipping: dict[str, str] | None = None) -> dict[str, Any]:
    """A subscription RENEWAL as an order.

    A renewal is not a bookkeeping event, it is a thing the tenant has to do: another month of creatine to
    ship, another massage to schedule. So it becomes a real order -- same table, same notification, same
    receipt -- and not a separate "subscription payment" record the fulfilment screens would never show.

    `order_id` is derived from the INVOICE id, which makes it idempotent for free: Stripe can deliver
    invoice.paid more than once, and both deliveries compute the same id and race for one conditional put.
    """
    metadata = invoice_subscription_metadata(invoice)
    renewal_costs = cogs.from_metadata(metadata)
    subscription_id = invoice_subscription_id(invoice)
    renewal_destination = destination_address_from_invoice(invoice)
    invoice_id = str(invoice.get("id") or "")
    amount = int(invoice.get("amount_paid") or invoice.get("amount_due") or 0)
    email = str(invoice.get("customer_email") or "")
    phone = str(invoice.get("customer_phone") or "")
    record = {
        "tenant_id": tenant_id,
        "order_id": f"order_{invoice_id}",
        "schema_version": "2026-05-29",
        "document_type": "order",
        "session_id": "",
        "invoice_id": invoice_id,
        "subscription_id": subscription_id,
        # Distinguishable from a first purchase without changing how anything reads an order: the fulfilment
        # screens want every one of these, the revenue reports want them counted once, and a renewal that
        # looked identical to a checkout would make "how many new customers" unanswerable.
        "line_item_type": "subscription_cycle",
        "billing_reason": str(invoice.get("billing_reason") or ""),
        "status": "paid",
        "amount_total": amount,
        # Same liability, read from the invoice's own field (renewals price through Invoices, not Sessions).
        "tax_amount": int(invoice.get("tax") or 0),
        # COST OF GOODS for a renewal, from the stamp mirrored onto the SUBSCRIPTION at sign-up -- the
        # only metadata a Stripe-generated cycle invoice carries. A renewal has no order bumps (those are
        # ticked once, on the hosted page), so the subscription's stamp is the whole answer.
        #
        # The figure is the cost at SIGN-UP, not at this cycle. That staleness is real and is the same one
        # `plans/SMART_PRICING.md` §6 handles by notifying on cost drift; a slightly stale cost is a far
        # better answer than a permanently blank Profit row for every subscription business.
        "costs": {"cogs": int(renewal_costs["cogs"]),
                  "unknown_lines": int(renewal_costs["unknown_lines"]),
                  "known": bool(renewal_costs["known"])},
        "currency": str(invoice.get("currency") or "usd"),
        "mode": "live" if invoice.get("livemode") else "test",
        "stripe_mode": "live" if invoice.get("livemode") else "test",
        "customer": {
            "name": str(invoice.get("customer_name") or ""),
            "email": email,
            "phone": phone,
            "stripe_customer_id": str(invoice.get("customer") or ""),
        },
        "contact_keys": _order_contact_keys({"customer": {"email": email, "phone": phone}}),
        "line_items": order_line_items_from_invoice(invoice, names, metadata, shipping),
        "attribution": attribution_from_metadata(metadata),
        # Where this cycle's parcel goes. A renewal has no session of its own, so it comes off the
        # invoice -- never from customer_address, which is BILLING and is frequently set when shipping is
        # not (see destination_address_from_invoice).
        **({"shipping_address": renewal_destination} if renewal_destination else {}),
        # A subscription's shipping arrives on each INVOICE, not on a session -- same `shipping_cost` shape,
        # so the same reader serves both paths.
        **buyer_paid_shipping(invoice),
        # The SUBSCRIPTION's metadata, carried onto the order exactly as a checkout order carries the
        # session's. Without it a renewal lands unstamped: S1b puts `silo` on subscription_data.metadata
        # precisely so the renewals a subscription generates can be attributed to the silo that SOLD it,
        # and this builder read that metadata for attribution while dropping the rest. The silo travels
        # with the subscription rather than being re-derived here -- a renewal is processed by whichever
        # silo owns the webhook, which says nothing about where the sale was made.
        "metadata": metadata,
        "fees": fees,
        # A STRING, matching order_record_from_session and the table's AttributeDefinitions: created_at is
        # a string by convention. It used to be the range key of CreatedAtIndex, which declared it as S;
        # that index spanned both modes, nothing queried it, and it was dropped with the mode retrofit
        # (plans/STRIPE_MODE_STORAGE.md). The type stays stable so stored orders stay comparable.
        # with "Type mismatch for Index Key created_at Expected: S Actual: N" -- the second way this record
        # took down every renewal on prod (2026-09-22), found only after fixing the first.
        "created_at": str(int(invoice.get("created") or now)),
        "updated_at": now,
    }
    # payment_intent_id is a GSI KEY (PaymentIntentIndex), and DynamoDB refuses an empty string for one --
    # the whole PutItem fails with ValidationException. A subscription cycle invoice does not always carry
    # a payment_intent, so this must be OMITTED rather than written as "". Setting it blindly took down
    # every renewal on prod (found 2026-09-22): the handler 500'd, the dedup row was never written, and
    # Stripe retried the same failure forever.
    payment_intent = str(invoice.get("payment_intent") or "").strip()
    if payment_intent:
        record["payment_intent_id"] = payment_intent
    return record


def attach_delivery_promise(order_record, *, tenant_id, mode, user_profiles_repo=None,
                            quotes_repo=None, sites_repo=None, pages_repo=None) -> None:
    """Put `delivery_estimate` on the order, in place. Silent when it cannot be known.

    Reads, none of which may cost a sale: the stored quote for the transit days of the service the buyer
    chose, and the SELLING BUSINESS's working day for whose afternoon the cutoff falls in. An order that
    shipped nothing, or one whose quote has expired, simply carries no estimate -- and the renderer then
    shows no element, which is the honest outcome rather than a gap to fill.

    The working day is the SITE's where the order names one (plans/SHIPPING_PER_SITE.md §S1), falling back
    to the account's. Two shops under one account can keep different hours, and before this both were told
    the first one's -- so a buyer from the second was promised a day that business does not ship on.
    """
    try:
        from stripe_link.domain.shipping_promise import promise_for
        from stripe_link.domain.store_timezone import working_day

        quote_ref = order_record.get("shipping_quote")
        if not isinstance(quote_ref, dict) or not order_record.get("shipping_address"):
            return                      # nothing shipped: no parcel, no promise, no element
        quote = {}
        quote_id = str(quote_ref.get("quote_id") or "")
        if quote_id:
            repo = quotes_repo or (shipping_quotes_repository(mode=mode)
                                   if os.environ.get("CARTS_TABLE") else None)
            if repo is not None:
                quote = repo.get(tenant_id, quote_id) or {}
        # The OWNER's profile is the ACCOUNT-LEVEL answer, and `_owner_user_profile` already knows how to
        # find it (and when not to guess). Nothing anywhere means the defaults -- UTC and 15:00 -- so the
        # estimate is still made, just in a day that may not be the tenant's.
        repo = user_profiles_repo or (user_profiles_repository()
                                      if os.environ.get("USER_PROFILES_TABLE") else None)
        owner = (_owner_user_profile(repo, tenant_id) or {}) if repo is not None else {}
        # WHICH business sold it. `site_organization` is the same page -> Site walk the sender identity
        # uses, and it never raises: a Site that cannot be read costs the override, not the estimate.
        organization = site_organization(
            tenant_id, page_id=str((order_record.get("attribution") or {}).get("page_id") or ""),
            mode=mode, sites_repo=sites_repo, pages_repo=pages_repo)
        tz_name, cutoff_hour = working_day(organization, owner.get("business"))
        promise = promise_for(order_record, quote, tz_name=tz_name, cutoff_hour=cutoff_hour)
        if promise:
            order_record["delivery_estimate"] = promise
    except Exception as exc:  # noqa: BLE001 - a missing estimate must never cost a sale
        print(f"[delivery] estimate not attached for {order_record.get('order_id')}: "
              f"{type(exc).__name__}: {exc}")


def order_record_from_session(session: dict[str, Any], tenant_id: str, now: int, fees: dict[str, Any],
                              line_items: list[dict[str, Any]] | None = None,
                              tiers: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    metadata = session.get("metadata") if isinstance(session.get("metadata"), dict) else {}
    details = customer_details(session)
    product_name = metadata.get("product_name") or "Checkout"
    created = int(session.get("created") or now)
    session_id = session.get("id", "")
    # Legacy sessions name their bumps by STRIPE price id (optional_items); B1 sessions by OUR price id.
    bump_price_ids = {pid for pid in str(metadata.get("order_bump_ids") or "").split(",") if pid}
    bump_local_price_ids = {pid for pid in str(metadata.get("order_bump_price_ids") or "").split(",") if pid}
    in_rate = additional_shipping_in_rate(metadata)
    bump_postage = {**bump_postage_from_metadata(metadata.get("order_bump_shipping")),
                    **bump_postage_from_metadata(metadata.get("bump_postage"))}
    resolved_line_items = order_line_items_from_stripe(
        line_items, bump_price_ids, session.get("currency") or "usd", tiers,
        # Charged inside the shipping option: no line holds it, so no line is told it does.
        {} if in_rate else bump_postage,
        bump_local_price_ids=bump_local_price_ids,
        # `{our price id: things it holds}`. The same tolerant `id:int` parser the postage stamp uses.
        physical_units=bump_postage_from_metadata(metadata.get("physical_units")),
        shipping_management=shipping_scope.snapshot_from_metadata(metadata))
    # POSTAGE THAT CAME IN THROUGH A BUMP LINE. An order bump is ticked on Stripe's hosted page after
    # `shipping_options` are fixed, so its parcel cost cannot be charged as shipping -- it is folded into
    # the bump's own price instead (domain/stripe_products.charged_unit_amount). Recorded separately here
    # rather than added to `shipping_amount`, which means one specific thing: what Stripe reported for the
    # shipping LINE. The fee split is computed from that figure and must keep agreeing with the
    # `application_fee_amount` checkout actually sent, so widening it would re-break the mismatch fixed on
    # 2026-10-01. The ledger adds the two together for `shipping_revenue`, which is where the question
    # "did postage pay for itself?" is actually asked.
    #
    # Since 2026-12-09 that postage is its own Stripe line instead, so what was collected is that line.
    #
    # Since Stage 2 a one-time checkout charges it inside the shipping option the buyer chose. Stripe then
    # reports ONE shipping amount; the stamped total is the additional part and the rest is the method's
    # own rate. The order keeps them apart exactly as before -- `shipping_amount` the base,
    # `bump_shipping_amount` the additional -- so the ledger, receipts and the quote variance read the
    # same two fields they always did.
    itemized_postage = postage_line_total(line_items)
    paid_shipping = buyer_paid_shipping(session)
    if in_rate:
        bump_shipping = min(additional_shipping_total(metadata), int(paid_shipping.get("shipping_amount") or 0))
        if bump_shipping:
            paid_shipping = dict(paid_shipping, shipping_amount=paid_shipping["shipping_amount"] - bump_shipping,
                                 shipping_charged_amount=paid_shipping["shipping_amount"])
    else:
        bump_shipping = (itemized_postage if itemized_postage is not None
                         else bump_postage_collected(resolved_line_items, bump_postage))
    # WHAT THE GOODS COST US. The bump price ids are passed because an order bump is ticked after the
    # session was created: checkout stamped what each bump WOULD cost, and only now do we know which the
    # buyer took. A bump with no stamped cost makes the whole sale's margin unknowable, which is the point
    # of tracking `unknown_lines` rather than just summing what we happen to have.
    #
    # LEGACY bumps only. A B1 add-on was a resolved line at checkout, so `cogs.items_cogs` already counted
    # it in the stamped total; passing it here too would count its cost twice, or mark it unknown.
    purchased_bumps = [(item.get("stripe_price_id"), item.get("quantity"))
                       for item in resolved_line_items
                       if item.get("is_order_bump") and item.get("stripe_price_id") in bump_price_ids]
    sale_costs = cogs.from_metadata(metadata, purchased_bumps=purchased_bumps)
    shipping_address = destination_address_from_session(session)
    record = {
        "tenant_id": tenant_id,
        "order_id": f"order_{session_id}",
        "schema_version": "2026-05-29",
        "document_type": "order",
        "session_id": session_id,
        "line_item_type": "checkout",
        "status": "paid" if session.get("payment_status") == "paid" else session.get("payment_status", "completed"),
        "amount_total": int(session.get("amount_total") or 0),
        "currency": session.get("currency") or "usd",
        # `mode` is the legacy order field (read by refunds/downloads); `stripe_mode` is the standardized field
        # the orders repository filters on (orders are written raw, bypassing the repo's stamping) — keep both.
        "mode": "live" if session.get("livemode") else "test",
        "stripe_mode": "live" if session.get("livemode") else "test",
        "customer": {
            "name": details.get("name", ""),
            "email": details.get("email", ""),
            "phone": details.get("phone", ""),
            "stripe_customer_id": session.get("customer", ""),
        },
        # How a customer finds this order later without knowing its id: they type the email or phone they
        # bought with (plans/PURCHASE_SELF_SERVICE.md §5). Written from day one so that if the lookup ever
        # needs an index, the backfill covers history ONLY -- a GSI indexes nothing that lacks its key.
        "contact_keys": _order_contact_keys({
            "customer": {"email": details.get("email", ""), "phone": details.get("phone", "")}
        }),
        # The subscription this order started, so "stop future charges" can act without a second lookup.
        "subscription_id": str(session.get("subscription") or ""),
        # WHERE it goes. Checkout has collected this from buyers of physical goods all along and the order
        # record dropped it, so no order ever written here could be shipped: a label needs a destination,
        # and nothing knew one (plans/SHIPPING_PROVIDERS.md P0). Absent for digital orders, which is why
        # it is only written when there is one -- an empty address block on every download is noise.
        **({"shipping_address": shipping_address} if shipping_address else {}),
        **({"bump_shipping_amount": bump_shipping} if bump_shipping else {}),
        # ...and that it was its OWN line, so a receipt shows it as postage and a product report does not
        # look for it inside the add-on's amount (domain/ledger, domain/receipting/model).
        # True as well when it was inside the shipping option: either way it is NOT inside an add-on line.
        **({"bump_postage_itemized": True} if itemized_postage or (in_rate and bump_shipping) else {}),
        # What the buyer PAID for shipping. Not computed here: the buyer chose the service level, so the
        # amount only exists once Stripe reports it (plans/SHIPPING_CHARGES.md). Absent for digital orders
        # rather than zero -- a stored 0 would claim shipping was offered and declined.
        **paid_shipping,
        # TAX COLLECTED, which is the tenant's LIABILITY rather than their income. Never captured until
        # now, so `ledger.summarize`'s `tax_liability` was structurally zero for every tenant -- a figure
        # that looks authoritative and is always wrong (plans/TODO.md). Zero is the TRUE answer until a
        # tenant enables Stripe Tax; the point is that it is now read rather than assumed.
        "tax_amount": int((session.get("total_details") or {}).get("amount_tax") or 0),
        # DISCOUNTS, so a receipt's lines add up to what was charged (plans/CUSTOMER_RECEIPTS.md §2). Absent
        # rather than zero when there was none, like every other optional money field here.
        **({"discount_amount": int((session.get("total_details") or {}).get("amount_discount") or 0)}
           if int((session.get("total_details") or {}).get("amount_discount") or 0) else {}),
        # WHAT WE QUOTED, beside what Stripe collected (plans/LIVE_SHIPPING_RATES.md phase 5). The quote
        # row itself is a TTL'd cache; this is the durable record of what this buyer agreed to, and the
        # baseline any later shipping-cost variance is measured against. Absent when no quote priced the
        # sale, rather than a block of empty strings claiming one.
        **agreed_shipping(metadata, shipping_address),
        # COST OF GOODS, frozen at the sale. `ledger.sale_entry` has accepted a `cogs` argument since the
        # ledger was written and nothing ever supplied one, so `profit` has been revenue-minus-fees
        # wearing the word "profit" -- and `Reports.vue` showed it (plans/MONEY_ACROSS_SILOS.md P2).
        #
        # `known` travels WITH the amount and is the more important half: absent costs are not zero costs,
        # and a margin computed over products nobody has costed is the inflated-margin lie in a nicer
        # font. Every order written before this shipped reports `known: false`, correctly.
        "costs": {"cogs": int(sale_costs["cogs"]),
                  "unknown_lines": int(sale_costs["unknown_lines"]),
                  "known": bool(sale_costs["known"])},
        "product": {
            "product_id": metadata.get("product_id", ""),
            "price_id": metadata.get("price_id", ""),
            "name": product_name,
        },
        # Itemized purchase incl. any opted-in pre-purchase order bumps (empty when line items couldn't be
        # fetched — the primary product above + amount_total still record the sale). plans/SALES_FUNNELS.md P2.
        "line_items": resolved_line_items,
        "has_order_bumps": any(item.get("is_order_bump") for item in resolved_line_items),
        "fees": fees,
        "attribution": attribution_from_metadata(metadata),
        "metadata": metadata,
        # Paid aggregates only for a CONFIRMED payment. Stamped unconditionally, an unpaid session's order
        # said `payment_status: "paid"` beside `status: "unpaid"`, and every reader that checks
        # payment_status first -- downloads, the post-purchase download links, fulfilment -- treated money
        # that had not arrived as paid (plans/PAYMENT_METHOD_SETTINGS.md §8a, found building Phase 1).
        **(initial_payment_aggregates(int(session.get("amount_total") or 0))
           if is_confirmed_checkout(session.get("payment_status"))
           else unconfirmed_payment_aggregates(session.get("payment_status"))),
        "created_at": str(created),
        "updated_at": now,
    }
    # payment_intent_id is the hash key of PaymentIntentIndex, so DynamoDB refuses it as NULL or "" and
    # fails the WHOLE PutItem. A SUBSCRIPTION session carries `"payment_intent": null` -- the key is
    # present, so `.get("payment_intent", "")` returns None, not the default -- which took down every
    # subscription purchase on prod (2026-09-20, 09-22, 09-23, Stripe retrying each one to no avail): no
    # order, and therefore no notification, no ledger entry and no receipt, because all three come after
    # this write. Omit it, exactly as `order_record_from_invoice` does for a renewal. Every reader already
    # goes through `str(order.get("payment_intent_id") or "")`, so an absent key costs them nothing.
    payment_intent = str(session.get("payment_intent") or "").strip()
    if payment_intent:
        record["payment_intent_id"] = payment_intent
    # ...and a subscription session names its FIRST INVOICE instead, which is then the only route to the
    # charge. Dropping it left every subscription sign-up with neither reference, so `charge_reference`
    # returned None and the order kept our estimate forever: a Coffee Club order recorded a 150 platform
    # fee while Stripe had collected 165, and no sweep could ever say so (found 2026-12-09). Omitted when
    # absent, like the PaymentIntent, so a payment-mode order is unchanged.
    first_invoice = session.get("invoice")
    if isinstance(first_invoice, dict):
        first_invoice = first_invoice.get("id")
    first_invoice = str(first_invoice or "").strip()
    if first_invoice:
        record["invoice_id"] = first_invoice
    return record


def invoice_record_from_session(session: dict[str, Any], tenant_id: str, now: int, fees: dict[str, Any]) -> dict[str, Any]:
    metadata = session.get("metadata") if isinstance(session.get("metadata"), dict) else {}
    details = customer_details(session)
    email = details.get("email") or "unknown"
    amount = int(session.get("amount_total") or 0)
    currency = session.get("currency") or "usd"
    session_id = session.get("id", "")
    product_name = metadata.get("product_name") or "Checkout"
    created = int(session.get("created") or now)
    return {
        "schema_version": "2026-05-29",
        "document_type": "invoice",
        "tenant_id": tenant_id,
        "invoice_id": f"inv_{session_id}",
        "status": "paid" if session.get("payment_status") == "paid" else "open",
        "customer": {
            "name": details.get("name", ""),
            "email": email,
            "phone": details.get("phone", ""),
            "stripe_customer_id": session.get("customer", ""),
        },
        "line_items": [
            {
                "description": product_name,
                "quantity": 1,
                "unit_amount": amount,
                "product_id": metadata.get("product_id", ""),
                "price_id": metadata.get("price_id", ""),
            }
        ],
        "amounts": {
            "currency": currency,
            "subtotal": amount,
            "total": amount,
            "amount_due": 0 if session.get("payment_status") == "paid" else amount,
            "amount_paid": amount if session.get("payment_status") == "paid" else 0,
            "stripe_fee": fees.get("stripe_fee", 0),
            "platform_fee": fees.get("platform_fee", 0),
            "net_payout": fees.get("net_payout", 0),
        },
        "stripe": {
            "checkout_session_id": session_id,
            "payment_intent_id": session.get("payment_intent", ""),
        },
        "attribution": attribution_from_metadata(metadata),
        "created_at": created,
        "updated_at": now,
    }


def customer_record_from_session(session: dict[str, Any], tenant_id: str, now: int) -> dict[str, Any]:
    metadata = session.get("metadata") if isinstance(session.get("metadata"), dict) else {}
    details = customer_details(session)
    stripe_customer_id = str(session.get("customer") or "").strip()
    email = details.get("email") or ""
    customer_id = stripe_customer_id or (email.lower() if email else "")
    if not customer_id:
        return {}
    amount = int(session.get("amount_total") or 0)
    session_id = session.get("id", "")
    return {
        "schema_version": "2026-05-29",
        "document_type": "customer",
        "tenant_id": tenant_id,
        "customer_id": customer_id,
        "contact": {
            "name": details.get("name", ""),
            "email": email or "unknown",
            "phone": details.get("phone", ""),
        },
        "summary": {
            "total_orders": 1,
            "lifetime_value": amount,
            "currency": session.get("currency") or "usd",
            "last_order_at": int(session.get("created") or now),
        },
        "product_affinity": [
            {
                "product_id": metadata.get("product_id", ""),
                "product_name": metadata.get("product_name", ""),
            }
        ],
        "transaction_history": [
            {
                "transaction_id": session_id,
                "type": "checkout",
                "created_at": int(session.get("created") or now),
                "amount": amount,
                "currency": session.get("currency") or "usd",
                "attribution": attribution_from_metadata(metadata),
            }
        ],
        "updated_at": now,
    }



def _merged_customer(customers_repo, tenant_id: str, incoming: dict[str, Any]) -> dict[str, Any]:
    """`incoming` folded into whatever is already stored for this customer.

    A failed read returns `incoming` unchanged rather than raising: losing a customer's history is bad,
    and losing the SALE because their history could not be read is worse. The merge is idempotent, so a
    read that fails once and succeeds on the retry does not double-count.
    """
    from stripe_link.domain.customers import merge_customer

    customer_id = str((incoming or {}).get("customer_id") or "").strip()
    if not customer_id:
        return incoming
    try:
        existing = customers_repo.get(tenant_id, customer_id)
    except Exception as exc:  # noqa: BLE001 - see docstring
        # `print`, because this module has no `logger` -- and using one silently turned a handled
        # AttributeError into a NameError raised from inside the handler, which took the whole checkout
        # down instead of degrading. Caught by the suite, not by review.
        print(f"[webhook] customer history unreadable for {customer_id}: {type(exc).__name__}: {exc}")
        return incoming
    return merge_customer(existing, incoming)


def customer_record_from_invoice(invoice: dict[str, Any], tenant_id: str, now: int) -> dict[str, Any]:
    """A customer record for a SUBSCRIPTION RENEWAL.

    The renewal path wrote an order and a ledger entry and touched `customers` not at all, so a
    subscriber never appeared in Customers and one who was already there stopped growing after signup.
    For a business whose revenue IS renewals, that made the customer list a list of people who once
    signed up (found 2026-10-11).

    Deliberately mirrors `customer_record_from_session`: same keys, same shape, so `merge_customer` sees
    one kind of thing. The identity comes from the Stripe customer id first -- a renewal always has one,
    and it is stable across a buyer changing their email.
    """
    metadata = invoice_subscription_metadata(invoice)
    stripe_customer_id = str(invoice.get("customer") or "").strip()
    email = str(invoice.get("customer_email") or "")
    customer_id = stripe_customer_id or (email.lower() if email else "")
    if not customer_id:
        return {}
    amount = int(invoice.get("amount_paid") or invoice.get("amount_due") or 0)
    created = int(invoice.get("created") or invoice.get("period_end") or now)
    return {
        "schema_version": "2026-05-29",
        "document_type": "customer",
        "tenant_id": tenant_id,
        "customer_id": customer_id,
        "contact": {
            "name": str(invoice.get("customer_name") or ""),
            "email": email or "unknown",
            "phone": str(invoice.get("customer_phone") or ""),
        },
        "summary": {
            "total_orders": 1,
            "lifetime_value": amount,
            "currency": invoice.get("currency") or "usd",
            "last_order_at": created,
        },
        "product_affinity": [
            {
                "product_id": metadata.get("product_id", ""),
                "product_name": metadata.get("product_name", ""),
            }
        ],
        "transaction_history": [
            {
                # The INVOICE id, which is what makes a redelivered renewal recognisable as one it has
                # already counted.
                "transaction_id": str(invoice.get("id") or ""),
                "type": "subscription_cycle",
                "created_at": created,
                "amount": amount,
                "currency": invoice.get("currency") or "usd",
                "attribution": attribution_from_metadata(metadata),
            }
        ],
        "updated_at": now,
    }


def notification_record_from_session(
    session: dict[str, Any],
    tenant_id: str,
    order_record: dict[str, Any],
    invoice_record: dict[str, Any],
    now: int,
) -> dict[str, Any]:
    metadata = session.get("metadata") if isinstance(session.get("metadata"), dict) else {}
    details = customer_details(session)
    amount = int(session.get("amount_total") or 0)
    currency = str(session.get("currency") or "usd").upper()
    product_name = metadata.get("product_name") or "Checkout"
    customer_name = details.get("name") or details.get("email") or "Customer"
    return {
        "schema_version": "2026-05-29",
        "document_type": "notification",
        "tenant_id": tenant_id,
        "notification_id": f"notif_{session.get('id', '')}",
        "type": "order",
        "severity": "success",
        "title": "New sale",
        "message": f"You made a sale — {customer_name} purchased {product_name} for {currency} {(amount / 100):.2f}.",
        "status": "unread",
        "sort_priority": 100,
        "related": {
            "invoice_id": invoice_record.get("invoice_id", ""),
            "order_id": order_record.get("order_id", ""),
            "customer_id": order_record.get("customer", {}).get("stripe_customer_id", ""),
            "page_id": metadata.get("page_id", ""),
            "offer_id": metadata.get("offer") or metadata.get("offer_id") or "",
        },
        "action": {
            "label": "View order",
            "route": "orders",
        },
        "created_at": int(session.get("created") or now),
        "read_at": None,
        "archived_at": None,
    }


def payment_unconfirmed_notification(
    session: dict[str, Any],
    tenant_id: str,
    order_record: dict[str, Any],
    invoice_record: dict[str, Any],
    now: int,
) -> dict[str, Any]:
    """The operational alert that replaces "New sale" when a checkout completed but its payment did not
    (plans/PAYMENT_METHOD_SETTINGS.md §8a). Same id as the sale notification, so a session gets one or the
    other, once. Actionable by design: it tells the tenant what not to do until Stripe confirms."""
    record = notification_record_from_session(session, tenant_id, order_record, invoice_record, now)
    details = customer_details(session)
    amount = int(session.get("amount_total") or 0)
    currency = str(session.get("currency") or "usd").upper()
    customer_name = details.get("name") or details.get("email") or "A customer"
    return {
        **record,
        "type": "payment_unconfirmed",
        "severity": "warning",
        "title": "Payment not confirmed",
        "message": (f"{customer_name} completed checkout for {currency} {(amount / 100):.2f}, but the payment "
                    "hasn't been confirmed. Don't ship or deliver until it is."),
    }


def customer_details(session: dict[str, Any]) -> dict[str, str]:
    details = session.get("customer_details") if isinstance(session.get("customer_details"), dict) else {}
    return {
        "name": str(details.get("name") or ""),
        "email": str(details.get("email") or session.get("customer_email") or ""),
        "phone": str(details.get("phone") or ""),
    }


def _sitting_store(sittings):
    if sittings is not None:
        return sittings
    if not os.environ.get("EVENTS_TABLE"):
        return None
    from stripe_link.repositories.sittings import sitting_store
    return sitting_store()


def _count_webinar_purchase(session, persistence, *, tenant_id, mode, sittings, now):
    """Record a paid webinar order on the registration and the session's counters.

    Idempotent by the order's own record under the sitting, so it runs on a redelivery too -- including
    one whose order was stored by a first delivery that died before reaching this line. Best-effort and
    last: a statistic must never cost the order or its receipt.
    """
    metadata = (session or {}).get("metadata") or {}
    if not webinar_sales.attribution_fields(metadata):
        return
    try:
        if not is_confirmed_checkout(session.get("payment_status")):
            return
        store = _sitting_store(sittings)
        order_id = str((persistence or {}).get("order_id") or "")
        if store is None or not order_id:
            return
        webinar_sales.record_paid_order(
            store, tenant_id=tenant_id, mode=mode,
            attribution={**metadata, "offer_id": metadata.get("offer_id") or metadata.get("offer") or ""},
            order_id=order_id, amount=int(session.get("amount_total") or 0),
            currency=str(session.get("currency") or "usd"),
            product_id=str(metadata.get("product_id") or ""), now=now)
    except Exception as exc:  # noqa: BLE001
        print(f"[webhook] webinar purchase not counted: {type(exc).__name__}: {exc}")


def _count_webinar_refund(persistence, *, tenant_id, orders_repo, sittings, livemode):
    """Carry a refund to the session that sold the order. Stripe reports the refunded TOTAL, so a
    redelivery, and a second partial refund, both converge on the right figure."""
    try:
        if (persistence or {}).get("status") != "reconciled":
            return
        mode = "live" if livemode else "test"
        orders_repo = orders_repo or (orders_repository(mode=mode) if os.environ.get("ORDERS_TABLE") else None)
        order = orders_repo.get(tenant_id, str(persistence.get("order_id") or "")) if orders_repo else None
        if not order or not webinar_sales.attribution_fields(order.get("attribution")):
            return
        store = _sitting_store(sittings)
        if store is None:
            return
        webinar_sales.record_order_refund(store, tenant_id=tenant_id, mode=mode, order=order,
                                          refunded_total=int(persistence.get("amount_refunded") or 0))
    except Exception as exc:  # noqa: BLE001
        print(f"[webhook] webinar refund not counted: {type(exc).__name__}: {exc}")


def attribution_from_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    return {
        "offer_id": metadata.get("offer") or metadata.get("offer_id") or "",
        "page_id": metadata.get("page_id") or "",
        "funnel_id": metadata.get("funnel_id") or "",
        "order_bump_ids": compact_csv(metadata.get("order_bump_ids") or ""),
        "post_checkout_entry": metadata.get("post_checkout_entry") or "",
        # WHICH POST SENT THEM (plans/ATTENTION_PRIMITIVE.md §8). Beside `page_id` rather than at the top
        # level of the order, because it answers the same question one step further out: the page is WHERE
        # they converted, the source is WHAT BROUGHT THEM to it. Putting it here also means all three order
        # builders -- checkout, subscription renewal and upsell -- carry it from one change.
        "source": metadata.get("src") or "",
        # A WEBINAR'S SALE (plans/WEBINAR_SALES.md §6.3): which moment sold it -- right after registering,
        # in the room, on the replay -- at which price, and for which registration and session. Present
        # only on an order the registrant checkout made, where the server set and verified every one.
        **webinar_sales.attribution_fields(metadata),
    }


def compact_csv(value: str) -> list[str]:
    return [item.strip() for item in str(value or "").split(",") if item.strip()]
