"""POST /checkout/registrant: a webinar registrant buys (plans/WEBINAR_SALES.md §6.2, §14.3).

A thin adapter on the checkout function. It parses the request, has the webinar domain decide whether
THIS registration may buy and at what price, and then hands the ordinary checkout pipeline a one-item
offer, so the fee, the tax, the payment methods, the Stripe session and -- after payment -- the order and
the receipt are computed by exactly the code every other sale uses.

Three things are different from GET /checkout, and each is the point:

* **The request is a POST with a JSON body.** It carries the registrant's credential, and a credential
  does not belong in a URL, an access log or a `Referer`. Nothing here logs the body or the token.
* **The price is the server's.** For a purchase from the room it is the session's frozen price; for the
  one offered right after registering, the product's own `post_registration` price. A price id from the
  browser is not read at all.
* **The answer is JSON**, `{"checkout_url": ...}`. The room opens it in a new tab so the session keeps
  playing; a redirect would have navigated the room away.
"""
from __future__ import annotations

import re

import logging
import time
from urllib.request import urlopen

from stripe_link import return_url_policy
from stripe_link.common import error_response, json_response, parse_json_body
from stripe_link.domain import webinar_sales
from stripe_link.domain.billing_status import BillingStatusError, assert_billing_in_good_standing
from stripe_link.domain.bnpl import checkout_payment_method_types
from stripe_link.domain.fees import build_fee_context
from stripe_link.domain.funnels import offer_product_ids
from stripe_link.domain.page_views import identifier_slug
from stripe_link.domain.platform_suspension import SuspendedError, assert_not_suspended
from stripe_link.domain.pricing import PricingError, resolve_offer
from stripe_link.domain.tax_status import calculates as tax_calculates
from stripe_link.kms_secrets import KmsSecretCipher
from stripe_link.repositories.documents import (events_repository, leads_repository, offers_repository,
                                                products_repository, stripe_keys_repository,
                                                tenant_profiles_repository)
from stripe_link.sabbath_gate import SabbathClosedError, assert_store_open
from stripe_link.stripe_platform_secrets import checkout_credentials

logger = logging.getLogger(__name__)

_SOURCES = {"room", "post_registration"}
_UNAVAILABLE = "This purchase is not available right now. Please try again shortly."


_EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s.]{2,}")


def _refused(refusal: webinar_sales.Refused):
    status = 403 if refusal.code in ("not_registered", "wrong_mode") else 409
    return error_response(refusal.message, status_code=status, code=refusal.code)


def registrant_checkout(event, *, stripe_repo=None, tenant_repo=None, sites_repo=None, secret_cipher=None,
                        opener=None, billing_config_loader=None, leads_repo=None, events_repo=None,
                        offers_repo=None, products_repo=None, sittings=None, now_fn=None):
    try:
        body = parse_json_body(event)
    except ValueError:
        return error_response("The request could not be read.", code="invalid_request")
    tenant_id = identifier_slug(body.get("tenant_id"))
    lead_id = identifier_slug(body.get("lead_id"))
    token = str(body.get("attend_token") or "")
    source = str(body.get("source") or "")
    offer_id = identifier_slug(body.get("offer_id"))
    return_url = str(body.get("return_url") or "").strip().split("?")[0].split("#")[0]
    # Which price the room was showing when the button was pressed. A claim: the server gives the
    # limited-time price only inside its window by its own clock, and refuses the claim outside it rather
    # than charge a price the buyer was not looking at (§6.2, §14.3).
    basis = webinar_sales.BASIS_FLASH if str(body.get("price_basis") or "") == webinar_sales.BASIS_FLASH \
        else webinar_sales.BASIS_REGULAR
    if not (tenant_id and lead_id and token and offer_id and return_url) or source not in _SOURCES:
        return error_response("The request is incomplete.", code="invalid_request")
    now = int((now_fn or time.time)())

    try:
        lead = (leads_repo or leads_repository()).get(tenant_id, lead_id)
        # The registration's own mode is the mode of the purchase. A request that names another is refused
        # rather than quietly served in the lead's: nobody holding a test link should be able to believe
        # they paid for real, and nobody should be able to make a live charge from a test registration.
        lead_mode = str((lead or {}).get("stripe_mode") or "").strip().lower()
        mode = str(body.get("mode") or lead_mode).strip().lower()
        webinar_sales.verify_registrant(
            lead, token, mode=mode if mode in ("test", "live") else "test",
            event_id=identifier_slug(body.get("event_id")),
            occurrence_id=identifier_slug(body.get("occurrence_id")))
        event_id = str(lead.get("event_id") or "")
        occurrence_id = str(lead.get("occurrence_id") or "")
        scheduled = (events_repo or events_repository()).get(tenant_id, event_id) if event_id else None
        if sittings is None:
            from stripe_link.repositories.sittings import sitting_store
            sittings = sitting_store()
        # From the event, or -- for a session booked under an earlier schedule -- from its own record.
        occurrence = webinar_sales.session_for(
            scheduled, occurrence_id,
            sittings.get(tenant_id, webinar_sales.sitting_key(mode, event_id, occurrence_id))
            if (scheduled and event_id and occurrence_id and mode in ("test", "live")) else None)
        if not scheduled or not occurrence:
            raise webinar_sales.Refused("not_registered", "We could not find your registration. Open the "
                                        "link in your confirmation email and try again.")

        offers_repo = offers_repo or offers_repository(mode=mode)
        products_repo = products_repo or products_repository(mode=mode)
        if sittings is None:
            from stripe_link.repositories.sittings import sitting_store
            sittings = sitting_store()

        if source == "room":
            # Freeze first (§14.2): nothing is charged from a session whose terms are not yet fixed.
            sitting = sittings.get(tenant_id, webinar_sales.sitting_key(mode, event_id, occurrence_id))
            if not webinar_sales.is_frozen(sitting) \
                    and webinar_sales.due_for_freezing(scheduled, occurrence, now=now):
                sitting = webinar_sales.freeze_session(
                    sittings, tenant_id=tenant_id, mode=mode, event=scheduled, occurrence=occurrence,
                    offers_repo=offers_repo, products_repo=products_repo, now=now)
            decision = webinar_sales.authorize_room_purchase(lead, scheduled, occurrence, sitting,
                                                            offer_id=offer_id, now=now, basis=basis)
            product = products_repo.get(tenant_id, decision["product_id"])
        else:
            offer = offers_repo.get(tenant_id, offer_id)
            products = {pid: found for pid in offer_product_ids(offer or {})
                        if (found := products_repo.get(tenant_id, pid))}
            decision = webinar_sales.authorize_post_registration(lead, scheduled, occurrence, offer, products,
                                                                offer_id=offer_id, now=now)
            product = products.get(decision["product_id"])
    except webinar_sales.Refused as refusal:
        return _refused(refusal)
    except Exception as exc:  # noqa: BLE001 - never the body, never the token: the type is the whole log line
        logger.error("registrant checkout could not be decided: %s", type(exc).__name__)
        return error_response(_UNAVAILABLE, status_code=500, code="checkout_error")

    # WHERE CHECKOUT RETURNS: this page's own address, in a state of its own (§17.11). `via` says which
    # words the confirmation needs -- a purchase from the room came from a tab that is still playing --
    # and the session id is what the confirmation shows the order by. Stripe fills the placeholder in,
    # so its braces are left as they are. The registrant's credential is NOT here and must never be:
    # this URL is handed to Stripe, and `return_url` was cut at its `?` above for the same reason.
    via = "room" if source == "room" else "page"
    success_url = f"{return_url}?purchase=done&via={via}&session_id={{CHECKOUT_SESSION_ID}}"
    cancel_url = f"{return_url}?purchase=cancelled&via={via}"
    if return_url_policy.refuse_return_urls(event, tenant_id, success_url=success_url, cancel_url=cancel_url,
                                            endpoint="registrant_checkout",
                                            sites_repos=[sites_repo] if sites_repo is not None else None):
        return error_response(return_url_policy.REFUSAL_MESSAGE, code="invalid_redirect_url")

    # Imported here, not at the top: `handlers.checkout` dispatches to this module, and the pipeline it
    # owns is what this path exists to reuse.
    from handlers.checkout import (StripeCheckoutError, build_checkout_payload,
                                   create_checkout_session_with_fallback)

    stripe_repo = stripe_repo or stripe_keys_repository()
    tenant_repo = tenant_repo or tenant_profiles_repository()
    secret_cipher = secret_cipher or KmsSecretCipher()
    opener = opener or urlopen
    page_id = str(lead.get("page_id") or "")
    # What the page says about itself (§26.42-43): its runtime, and where the button was pressed. Read
    # AFTER the purchase was authorized and priced; used only for the click stage and the order's label.
    try:
        runtime = max(0, int(body.get("rt") or 0))
    except (TypeError, ValueError):
        runtime = 0
    context = webinar_sales.engagement_context(decision["source"], engagement=body.get("engagement"),
                                               runtime=runtime)
    try:
        profile = tenant_repo.get(tenant_id, tenant_id)
        assert_billing_in_good_standing(profile)
        assert_not_suspended(profile)
        assert_store_open(profile, tenant_id=tenant_id, page_id=page_id, mode=mode)

        stripe_keys = stripe_repo.get(tenant_id, mode=mode) or {}
        api_key, stripe_account = checkout_credentials(tenant_id, mode, stripe_keys, secret_cipher)
        if not api_key:
            return error_response(_UNAVAILABLE, status_code=400, code="stripe_not_configured")

        def create(inline_price: bool):
            offer_doc, products_by_id, selected = webinar_sales.checkout_documents(
                decision, tenant_id=tenant_id, mode=mode, product=product, inline_price=inline_price)
            resolved = resolve_offer(offer_doc, products_by_id, selected)
            fee_context = build_fee_context(tenant_id=tenant_id, offer=offer_doc, products_by_id=products_by_id,
                                            resolved=resolved, tenant_repo=tenant_repo,
                                            billing_config_loader=billing_config_loader)
            bnpl_types = checkout_payment_method_types(
                (stripe_keys.get("payment_methods") or {}).get("bnpl"), resolved.get("currency"),
            ) if stripe_account else []
            payload = build_checkout_payload(
                tenant_id=tenant_id, offer=offer_doc, products_by_id=products_by_id, resolved=resolved,
                success_url=success_url, cancel_url=cancel_url, page_id=page_id, fee_context=fee_context,
                apply_application_fee=bool(stripe_account), bnpl_payment_method_types=bnpl_types,
                collect_tax=bool(stripe_account) and tax_calculates(
                    (stripe_keys.get("payment_methods") or {}).get("tax")),
                # VERIFIED ids, unlike the ones GET /checkout copies off a URL: this registration proved
                # its token a few lines up, and the session is the one it is registered for.
                registration=(lead_id, event_id, occurrence_id),
                mode=mode, secret_cipher=secret_cipher,
            )
            # THE LOCK (§6.2). A checkout opened at the limited-time price can be paid for half an hour
            # and no longer: Stripe expires the session itself, so an abandoned tab cannot buy at that
            # price tomorrow. Counted from the moment of sending, with a margin, because Stripe measures
            # its 30-minute minimum from its own creation time and refuses anything shorter.
            if decision.get("lock_seconds"):
                payload["expires_at"] = str(int((now_fn or time.time)()) + int(decision["lock_seconds"])
                                            + webinar_sales.FLASH_LOCK_MARGIN_SECONDS)
            # THE ADDRESS THAT REGISTERED is the one checkout starts with, so the receipt goes where the
            # confirmation went (author, 2026-12-17, §24.8). Left out when the payload already names a
            # Stripe customer -- Stripe refuses both -- or when the stored address is not one it would
            # accept, because a refused session sells nothing and a blank field costs one line of typing.
            email = str(((lead.get("fields") or {}).get("email")) or "").strip()
            if "customer" not in payload and _EMAIL.fullmatch(email):
                payload["customer_email"] = email
            payload["metadata[offer_source]"] = decision["source"]
            payload["metadata[price_basis]"] = decision["basis"]
            # WHERE THE BUTTON WAS PRESSED, frozen here (§26.43). Analytics only: it is worked out after
            # the decision above and nothing in that decision, the price or the lock reads it.
            if context:
                payload[f"metadata[{webinar_sales.ENGAGEMENT_CONTEXT}]"] = context
            return create_checkout_session_with_fallback(payload, api_key=api_key, stripe_account=stripe_account,
                                                         opener=opener, had_bnpl=bool(bnpl_types))

        try:
            session = create(False)
        except StripeCheckoutError as exc:
            # The frozen Stripe price was archived after the session froze (the tenant changed the
            # product's price). The frozen AMOUNT is still what this registrant was shown, so it is
            # charged as an inline price, which Stripe accepts (plans/evidence/webinar_p0_stripe_probe.md).
            if "inactive" not in str(exc).lower() or not decision["price"].get("stripe_price_id"):
                raise
            session = create(True)
        checkout_url = session.get("url")
        if not checkout_url:
            return error_response(_UNAVAILABLE, status_code=502, code="checkout_error")
    except BillingStatusError:
        return error_response("This store is not currently able to take orders.", status_code=402,
                              code="tenant_billing_hold")
    except SuspendedError:
        return error_response("This store is not currently able to take orders.", status_code=403,
                              code="tenant_suspended")
    except SabbathClosedError as exc:
        return error_response(str(exc) or "This store is closed right now.", status_code=409, code="store_closed")
    except (PricingError, StripeCheckoutError) as exc:
        logger.error("registrant checkout refused by the pipeline: %s", exc)
        return error_response(_UNAVAILABLE, code="checkout_error")
    except Exception as exc:  # noqa: BLE001
        logger.error("registrant checkout failed: %s", type(exc).__name__)
        return error_response(_UNAVAILABLE, status_code=500, code="checkout_error")

    # The server-side record of the click, and what a cancellation will use to expire what is still open
    # (§5.7, §6.2). After the session exists and best-effort: a statistic must not cost a sale.
    try:
        sittings.transact([webinar_sales.checkout_note(
            tenant_id, lead_id, session_id=str(session.get("id") or ""), source=decision["source"],
            basis=decision["basis"], now=now)])
        # WHERE THE BUTTON WAS PRESSED (§26.42). During the session it is the session's; after it, the page
        # says whether it was pressed in the replay or on the ended screen, which are different stages.
        for flag in webinar_sales.click_flags(decision["source"], engagement=str(body.get("engagement") or ""),
                                              runtime=runtime):
            if not lead.get(f"funnel_{flag}"):
                webinar_sales.count_once(sittings, tenant_id=tenant_id, mode=mode, event_id=event_id,
                                         occurrence_id=occurrence_id, lead_id=lead_id, flag=flag, now=now)
    except Exception as exc:  # noqa: BLE001
        logger.warning("registrant checkout not recorded on the registration: %s", type(exc).__name__)
    return json_response({"checkout_url": checkout_url})
