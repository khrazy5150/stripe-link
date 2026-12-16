"""Multi-line cart checkout (plans/LISTICLE_AND_CART.md L2 Slice C).

POST /cart/checkout turns a whole server-side cart into ONE Stripe Checkout session with a line item per
cart line. It reuses the single-offer checkout's payload + session builders (handlers.checkout) so there is
one Stripe integration, and re-resolves every line's price server-side (domain.cart) — the client never
sets amounts. Returns the Stripe URL as JSON; the browser redirects to it.
"""
import logging
import os
import time
from urllib.request import urlopen

from handlers.checkout import (
    CouponUnavailable,
    _tenant_shipping_config,
    apply_order_bumps,
    bump_unavailable_response,
    shipping_quote_required_response,
    build_checkout_payload,
    collect_shipping_for,
    create_checkout_session_with_fallback,
    stripe_discount_materializer,
)
from stripe_link.common import error_response, json_response, parse_json_body, resolve_stripe_mode
from stripe_link.domain.billing_status import BillingStatusError, assert_billing_in_good_standing
from stripe_link.domain.shipping_quotes import ShippingQuoteRequired
from stripe_link.domain.platform_suspension import SuspendedError, assert_not_suspended
from stripe_link.sabbath_gate import (SabbathClosedError, assert_store_open,
                                      closed_response as sabbath_closed_response)
from stripe_link.domain import commerce_eligibility
from stripe_link.domain.bnpl import checkout_payment_method_types
from stripe_link.domain.tax_status import calculates as tax_calculates
from stripe_link.domain.cart import (CartError, CartPriceEnded, has_flash_line, reprice_ended_lines,
                                     resolved_items_for_checkout)
from stripe_link.domain.pricing import flash_checkout_expires_at
from stripe_link.domain.fees import build_fee_context
from stripe_link import return_url_policy
from stripe_link.domain import order_bumps
from stripe_link.domain.pricing import PricingError, load_offer_products, load_offer_services
from stripe_link.kms_secrets import KmsSecretCipher
from stripe_link.repositories.documents import (
    carts_repository,
    experiments_repository,
    offers_repository,
    pages_repository,
    products_repository,
    services_repository,
    sites_repository,
    stripe_keys_repository,
    tenant_profiles_repository,
)
from stripe_link.stripe_platform_secrets import checkout_credentials


logger = logging.getLogger(__name__)

def handler(
    event,
    context,
    *,
    carts_repo=None,
    offers_repo=None,
    products_repo=None,
    services_repo=None,
    stripe_repo=None,
    tenant_repo=None,
    pages_repo=None,
    sites_repo=None,
    experiments_repo=None,
    coupons_repo=None,
    grants_repo=None,
    secret_cipher=None,
    opener=None,
    billing_config_loader=None,
):
    method = (event or {}).get("httpMethod", "POST").upper()
    if method == "OPTIONS":
        return json_response({})
    if method != "POST":
        return error_response(f"Unsupported method '{method}'.", status_code=405, code="method_not_allowed")

    try:
        body = parse_json_body(event)
    except ValueError as exc:
        return error_response(str(exc), code="checkout_error")

    tenant_id = str(body.get("tenant_id") or "").strip()
    cart_id = str(body.get("cart_id") or "").strip()
    success_url = str(body.get("success_url") or "").strip()
    cancel_url = str(body.get("cancel_url") or "").strip()
    # A cart could not take a coupon at ALL until now: this handler called build_checkout_payload without
    # a coupon_code, so the parameter defaulted to "" and every cart paid full price however the buyer
    # arrived (found 2026-09-23). A cart is exactly where a discount matters most.
    coupon_code = str(body.get("coupon") or body.get("coupon_code") or "").strip()
    page_id = str(body.get("page_id") or "").strip()
    if not tenant_id or not cart_id:
        return error_response("tenant_id and cart_id are required.", code="invalid_cart")
    if not success_url or not cancel_url:
        return error_response("success_url and cancel_url are required.", code="missing_redirect_url")
    if return_url_policy.refuse_return_urls(event, tenant_id, success_url=success_url, cancel_url=cancel_url,
                                            endpoint="cart_checkout",
                                            sites_repos=[sites_repo] if sites_repo is not None else None):
        return error_response(return_url_policy.REFUSAL_MESSAGE, code="invalid_redirect_url")

    mode = resolve_stripe_mode(event)
    carts_repo = carts_repo or carts_repository(mode=mode)
    offers_repo = offers_repo or offers_repository(mode=mode)
    products_repo = products_repo or products_repository(mode=mode)
    if services_repo is None:
        try:
            services_repo = services_repository(mode=mode)
        except Exception:  # noqa: BLE001 - services table optional
            services_repo = None
    stripe_repo = stripe_repo or stripe_keys_repository()
    tenant_repo = tenant_repo or tenant_profiles_repository()
    secret_cipher = secret_cipher or KmsSecretCipher()
    opener = opener or urlopen

    try:
        # One read, two questions: is this tenant paid up, and have we shut them down?
        # (plans/ADMIN_SITE.md §1c -- a suspension must stop links already in the wild.)
        _profile = tenant_repo.get(tenant_id, tenant_id)
        assert_billing_in_good_standing(_profile)
        assert_not_suspended(_profile)
        # And the closure the TENANT chose (plans/TODO.md "Sabbath mode"). AFTER the platform's own
        # refusals: a suspended store reported as merely observing the Sabbath would tell a shopper to
        # come back on Sunday to a shop we closed. Off unless switched on; fails OPEN.
        assert_store_open(_profile, tenant_id=tenant_id, page_id=page_id, mode=mode)

        page = None
        # Transactions are only allowed from a published page (same guard as the single-offer checkout): a draft
        # or unknown page_id cannot start a cart checkout even if the API is called directly.
        if page_id:
            pages_repo = pages_repo or pages_repository(mode=mode)
            page = pages_repo.get(tenant_id, page_id)
            if not page or page.get("status") != "published":
                return error_response(
                    "This page is not published. Transactions are only available on published pages.",
                    status_code=403, code="page_not_published",
                )

            # Published is not authorized — same rule and same Phase 1 as the single-offer checkout
            # (plans/COMMERCE_ELIGIBILITY.md). Measures only; the cart still checks out.
            eligibility = commerce_eligibility.guard(
                path="cart_checkout", tenant_id=tenant_id, page_id=page_id, stripe_mode=mode,
                sites_repo=sites_repo if sites_repo is not None else (
                    sites_repository(mode=mode) if os.environ.get("SITES_TABLE") else None),
                experiments_repo=experiments_repo if experiments_repo is not None else (
                    experiments_repository(mode=mode) if os.environ.get("EXPERIMENTS_TABLE") else None),
            )
            if eligibility["refuse"]:
                return error_response(
                    "This page is not authorized to take payments.",
                    status_code=403, code="page_not_eligible",
                )

        cart = carts_repo.get(tenant_id, cart_id)
        if not cart or not (cart.get("line_items") or []):
            return error_response("Cart not found or empty.", status_code=404, code="not_found")
        offer = offers_repo.get(tenant_id, cart.get("offer_id") or "")
        if not offer:
            return error_response("Offer not found.", status_code=404, code="not_found")

        products_by_id = load_offer_products(tenant_id, offer, products_repo)
        order_bumps.load_products(tenant_id, offer, products_by_id, products_repo)
        services_by_id = load_offer_services(tenant_id, offer, services_repo)
        # A line priced by a sale or flash sale is charged at that price only while THIS page is running
        # it (plans/WEBINAR_SALES.md §20.4). When it is not, nothing is charged: the cart is moved to
        # today's prices, saved, and handed back with the reason, so what the buyer pays next is what
        # they are looking at.
        page_for_prices = page if (page and str(page.get("offer_id") or "") == str(offer.get("offer_id") or "")) else None
        try:
            items = resolved_items_for_checkout(cart, offer, products_by_id, services_by_id,
                                                page=page_for_prices, now=int(time.time()))
        except CartPriceEnded as ended:
            # The cart is only SAID to be corrected once it has been: if the save fails the refusal still
            # stands, but with the plain reason, and the failure is logged under its own name.
            body_out = {"error": "offer_ended", "message": str(ended)}
            try:
                if reprice_ended_lines(cart, offer, products_by_id, services_by_id,
                                       page=page_for_prices, now=int(time.time())):
                    cart["updated_at"] = int(time.time())
                    carts_repo.put(cart)
                    body_out["message"] = f"{ended} Your cart now shows the current prices."
                    body_out["cart"] = {"cart_id": cart.get("cart_id"), "offer_id": cart.get("offer_id"),
                                        "line_items": cart.get("line_items") or [],
                                        "total_amount": int(cart.get("total_amount") or 0),
                                        "item_count": int(cart.get("item_count") or 0),
                                        "currency": cart.get("currency") or "usd"}
            except Exception as exc:  # noqa: BLE001 - the refusal stands whether or not the cart was put right
                body_out.pop("cart", None)
                body_out["message"] = str(ended)
                logger.error("cart %s not repriced after an ended sale: %s: %s", cart_id,
                             type(exc).__name__, str(exc)[:200])
            return json_response(body_out, status_code=409)
        # subtotal + currency feed the platform-fee calc (build_fee_context) just like resolve_offer's output.
        resolved = {
            "items": items,
            "subtotal": sum(int(i["unit_amount"]) * int(i["quantity"]) for i in items),
            "currency": items[0]["currency"] if items else "usd",
        }
        # The add-ons ticked on the page, as ordinary lines (plans/ORDER_BUMP_PLATFORM_FEE.md B1).
        resolved, fee_resolved = apply_order_bumps(offer, products_by_id, resolved, body.get("bumps"))

        stripe_keys = stripe_repo.get(tenant_id, mode=mode) or {}
        api_key, stripe_account = checkout_credentials(tenant_id, mode, stripe_keys, secret_cipher)
        if not api_key:
            return error_response(f"{mode} Stripe keys are not configured.", status_code=400, code="stripe_not_configured")

        fee_context = build_fee_context(
            tenant_id=tenant_id, offer=offer, products_by_id=products_by_id,
            resolved=fee_resolved, tenant_repo=tenant_repo, billing_config_loader=billing_config_loader,
        )
        bnpl_types = checkout_payment_method_types(
            (stripe_keys.get("payment_methods") or {}).get("bnpl"), resolved.get("currency"),
        ) if stripe_account else []
        payload = build_checkout_payload(
            tenant_id=tenant_id, offer=offer, products_by_id=products_by_id, resolved=resolved,
            success_url=success_url, cancel_url=cancel_url, page_id=page_id,
            fee_context=fee_context, apply_application_fee=bool(stripe_account),
            bnpl_payment_method_types=bnpl_types,
            # A cart owes the same tax a single-product checkout does. Same gate, same stripe_keys doc
            # already in hand (plans/TAX_STATUS_AND_THRESHOLDS.md).
            collect_tax=bool(stripe_account) and tax_calculates(
                (stripe_keys.get("payment_methods") or {}).get("tax")),
            coupon_code=coupon_code,
            mode=mode,
            coupons_repo=coupons_repo,
            grants_repo=grants_repo,
            discount_materializer=stripe_discount_materializer(api_key, stripe_account, opener),
            # SHIPPING. This handler passed none of it, so `shipping_config` defaulted to None, zones
            # could not be read, and a cart collected an address and charged NOTHING for postage however
            # many physical items it held -- while the single-offer path beside it quoted and charged
            # correctly (author, 2026-10-01). The four parameters are the same four `/checkout` takes.
            shipping_config=_tenant_shipping_config(tenant_id) if collect_shipping_for(
                offer, products_by_id, extra_items=resolved.get("items")) else None,
            attribution_source=str(body.get("src") or ""),
            ship_to_country=str(body.get("ship_to_country") or "").strip().upper()[:2],
            shipping_quote_id=str(body.get("shipping_quote") or "").strip()[:64],
            shipping_service=str(body.get("shipping_service") or "").strip()[:64],
            secret_cipher=secret_cipher,
        )
        payload["metadata[cart_id]"] = cart_id  # tie the resulting order back to the cart (attribution)
        # The same 31-minute lock every flash price has (domain/pricing.py).
        if has_flash_line(items):
            payload["expires_at"] = str(flash_checkout_expires_at(int(time.time())))

        stripe_response = create_checkout_session_with_fallback(
            payload, api_key=api_key, stripe_account=stripe_account, opener=opener, had_bnpl=bool(bnpl_types),
        )
        checkout_url = stripe_response.get("url")
        if not checkout_url:
            return error_response("Stripe did not return a checkout URL.", status_code=502, code="checkout_error")
        return json_response({"url": checkout_url})
    except CouponUnavailable:
        # Same answer the single-offer path gives: refusing is honest, and charging full price to somebody
        # who arrived with a code promising otherwise is the worse outcome.
        return error_response(
            "This coupon is no longer available.", status_code=410, code="coupon_unavailable",
        )
    except order_bumps.BumpUnavailable as exc:
        return bump_unavailable_response(exc)
    except ShippingQuoteRequired as exc:
        return shipping_quote_required_response(exc)
    except CartError as exc:
        return error_response(str(exc), code="invalid_cart")
    except BillingStatusError as exc:
        return error_response(str(exc), status_code=402, code="tenant_billing_hold")
    except SabbathClosedError as exc:
        return sabbath_closed_response(exc)
    except SuspendedError as exc:
        # 403, not 402: this is not a bill the merchant can settle, and a shopper must not be invited to
        # retry. The message is the reason the platform recorded, so support is not guessing either.
        return error_response(
            "This store is not currently able to take orders.", status_code=403, code="tenant_suspended")
    except PricingError as exc:
        return error_response(str(exc), code="checkout_error")
    except Exception as exc:  # noqa: BLE001 - surface a clean error, never a 500 stack to the shopper
        return error_response(str(exc), status_code=500, code="checkout_error")
