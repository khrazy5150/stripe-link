"""Who is allowed to call what, written down once.

`tenant_id` is read from the request today -- body, query string, or an `X-Tenant-Id` header -- and nothing
verifies the caller. Anyone who knows a tenant_id can act as that tenant (plans/API_AUTHENTICATION.md, and
the TODO entry it came from). The fix is an authorizer at the API, but the hard part is not the authorizer:
it is knowing WHICH routes must keep working without a token, because getting that wrong stops buyers
checking out.

So the boundary lives here, as data, per METHOD rather than per path -- several paths are both. `POST
/leads` is a stranger filling in a form on a published page; `GET /leads` returns those strangers' email
addresses to the tenant. Same path, opposite answers.

**Fail closed.** An unclassified route is PRIVATE. A new endpoint that nobody thought about is protected by
default and a test names it, rather than being quietly reachable by anyone.
"""
from typing import Any

PUBLIC = "public"
PRIVATE = "private"

# Reached WITHOUT a dashboard session, by a buyer, a visitor, Stripe, or a browser mid-OAuth. Each entry is
# (method, path) exactly as template.yaml declares it; "ANY" is spelled out rather than assumed.
PUBLIC_ROUTES: dict[tuple[str, str], str] = {
    # --- Stripe and platform webhooks: authenticated by SIGNATURE, not by a token ---
    ("POST", "/webhook/stripe-preview"): "Stripe signs it; the handler verifies that signature",
    ("POST", "/webhook/platform-billing"): "same, platform's own billing account",
    ("POST", "/webhook/shipping-tracking"): (
        "Shippo's tracking webhook; it echoes a URL token the handler checks against SSM and REJECTS ALL when "
        "unset, and the body can only set a carrier status on a shipment it already names by our id"),

    # --- The dashboard's BOOTSTRAP read, which happens before there is a session ---
    # `loadAppConfigApiBase` in dashboard/src/api/client.js fetches this with a bare `fetch()` and no
    # Authorization header, because it is how the dashboard learns where the API is in the first place.
    # Attaching the authorizer without this entry (2026-10-11) made it 401: the dashboard took its
    # `catch` path, CLEARED the cached config, and every config-derived URL resolved to "" -- surfacing
    # a day later as draft-preview links opening the dashboard instead of the page.
    #
    # It carries no tenant data -- hostnames, a favicon, feature flags, the platform fee, the platform's
    # sender addresses. Nothing writes it over the API (the PUT was removed 2026-12-06).
    ("GET", "/app-config/{config_key}"): "the dashboard's bootstrap read; it has no token yet",

    # --- Getting a session in the first place ---
    ("POST", "/auth/login"): "there is no token before login",
    ("POST", "/auth/refresh"): "the refresh token is the credential; an expired access token cannot renew itself",
    ("POST", "/auth/register"): "nor before registration",
    ("POST", "/auth/confirm"): "email confirmation, follows a link",
    ("POST", "/auth/forgot"): "password reset request",
    ("POST", "/auth/reset"): "password reset completion",
    ("POST", "/register"): "tenant registration",

    # --- A buyer purchasing from a published page ---
    ("GET", "/checkout"): "the published page's own checkout",
    ("POST", "/checkout"): "the published page's own checkout",
    # FOUND BY THE PHASE 1 MEASUREMENT, 2026-10-11, which is exactly what it was for: 323 token-less
    # calls in dev over 14 days, every one of them a buyer. The published page's shipping island fetches
    # its rate from here on load (`runtime/html.py:3871`) -- a rate baked into the page starts rotting
    # immediately, so the page has to ask. Enforcing with this private would have left every buyer with
    # no postage rate, and the shipping element is the ONLY thing that collects a postcode: checkout
    # would have silently charged $0 for postage, which has already cost one real $7.83 parcel.
    #
    # It is served by the CHECKOUT handler (`handlers/checkout.py:275`), whose own routes were public
    # from the start -- the route was simply never added beside them.
    ("GET", "/shipping-quote"): "the published page's shipping island asks for its own rate on load",
    ("GET", "/cart"): "a shopper's cart on a published page",
    ("POST", "/cart"): "a shopper's cart on a published page",
    ("PATCH", "/cart/items/{line_id}"): "changing a cart line",
    ("DELETE", "/cart/items/{line_id}"): "removing a cart line",
    ("POST", "/cart/checkout"): "cart checkout",
    # A registrant is not a signed-in user: what proves them is the attend token issued with their
    # registration, compared in constant time by `webinar_sales.verify_registrant`. The handler takes
    # the price from the session's frozen terms and never from the request.
    ("POST", "/checkout/registrant"): "a webinar registrant buying from the room, proven by their attend token",
    ("GET", "/cart/unsubscribe"): "abandoned-cart opt-out, from an emailed link",
    ("POST", "/upsell/charge"): "one-click upsell, off-session, from the funnel page",
    ("GET", "/upsell/session"): "the funnel page reading its own session",
    ("GET", "/pages/{page_id}/post-checkout/next"): "where the funnel sends the buyer next",
    ("GET", "/pages/{page_id}/extras"): "Buy Now on an offer with add-ons: sends the buyer to its Extras step",
    ("POST", "/prices/calculate"): "a published page pricing what it displays",
    ("POST", "/offers/resolve"): "a published page resolving what it displays",
    ("GET", "/download"): "a buyer collecting what they paid for",
    ("POST", "/downloads/lead"): "a visitor collecting a lead magnet",

    # --- A buyer managing what they already bought, by opaque-token link (no accounts by design) ---
    ("GET", "/purchase/manage"): "buyer self-service, reached from a link in their receipt",
    ("POST", "/purchase/manage"): "buyer self-service",
    ("GET", "/tips/manage"): "supporter cancelling a recurring tip",
    ("GET", "/booking/manage"): "the customer's own appointment page, linked from their confirmation",
    ("GET", "/services/appointments/manage"): "buyer managing their own appointment",
    ("POST", "/services/appointments/manage/cancel"): "buyer cancelling it",
    ("POST", "/services/appointments/manage/reschedule"): "buyer rescheduling it",
    ("POST", "/services/appointments/manage/schedule"): "buyer scheduling it",

    # --- A visitor booking in the first place ---
    ("GET", "/book/{service}"): "the public booking page",
    ("GET", "/services/{service_id}/availability"): "what a visitor can book",
    ("POST", "/services/appointments/reserve"): "holding a slot before paying",
    ("POST", "/services/appointments/checkout"): "paying for it",

    # --- Serving and resolving published pages ---
    ("GET", "/published/{code}"): "a published page",
    ("GET", "/published/{code}/{view}"): "a published page's funnel view",
    ("GET", "/preview/{code}"): "a preview reached by opaque code",
    ("GET", "/preview/{code}/{view}"): "a preview's funnel view",
    ("GET", "/routes/resolve"): "short-link resolution, called by the edge",
    ("GET", "/sabbath/closed"): (
        "the closed-for-the-Sabbath page the Cloudflare Worker serves in place of a shut store's page; it "
        "renders only the reopening time the resolver passed it, and reads no data"),
    ("GET", "/custom-domains/resolve"): "hostname resolution, called by the Cloudflare worker",
    ("GET", "/experiments/{experiment_id}/resolve"): "which variant this visitor sees",
    ("POST", "/experiments/{experiment_id}/view"): "recording that they saw it",
    ("GET", "/t/view"): "page-view tracking from a published page",
    ("POST", "/t/view"): "page-view tracking from a published page",
    ("GET", "/legal"): "platform legal pages",
    ("GET", "/legal/{page_id}"): "platform legal pages",
    ("GET", "/manifest"): "the PWA manifest",
    ("GET", "/health"): "liveness",

    # --- A stranger contributing something ---
    ("POST", "/leads"): "a visitor filling in a lead form -- the whole point is that they are anonymous",
    ("GET", "/review"): "the public review form",
    ("POST", "/review"): "a buyer leaving a review, from an emailed invite link",
    ("GET", "/report"): "abuse report form (plans/CREATOR_LINK_POLICY.md)",
    ("POST", "/report"): "abuse report submission",
    ("POST", "/support/contact"): "the public contact form",

    # --- A browser mid-OAuth, redirected back by the provider ---
    ("GET", "/stripe/connect/callback"): "Stripe redirects the browser here with a code",
    ("GET", "/calendar/callback"): "Google redirects the browser here with a code",
    ("GET", "/stripe/connect/start"): "begins the redirect; carries no secret of its own",
}

# Paths that are public for one method and tenant-scoped for another. Documented because the same path
# answering differently by method is exactly where a reviewer's eye slides past a hole. A test DERIVES the
# real set from the table and asserts this matches, so it cannot quietly drift.
ASYMMETRIC = {
    "/leads": "POST is a stranger submitting a form; GET returns those strangers' email addresses",
}


def route_key(event: dict[str, Any]) -> tuple[str, str]:
    """`(METHOD, resource-path)` for an API Gateway event.

    Uses `resource` -- the TEMPLATED path (`/orders/{order_id}`) -- not `path`, which carries the actual
    id. Matching on the real path would need a router here and would let `/orders/anything` miss the table.
    """
    method = str((event or {}).get("httpMethod") or "").upper()
    resource = str((event or {}).get("resource") or (event or {}).get("path") or "")
    return method, resource


def classify(event: dict[str, Any]) -> str:
    """PUBLIC or PRIVATE. Anything not named public is private -- an endpoint nobody classified must not be
    reachable by everybody."""
    method, resource = route_key(event)
    if method == "OPTIONS":
        return PUBLIC  # a CORS preflight carries no credentials by definition
    return PUBLIC if (method, resource) in PUBLIC_ROUTES else PRIVATE


def bearer_token(event: dict[str, Any]) -> str:
    """The raw token the caller sent, or "". Header names are case-insensitive over the wire."""
    headers = (event or {}).get("headers") or {}
    for name, value in headers.items():
        if str(name).lower() == "authorization":
            raw = str(value or "").strip()
            return raw[7:].strip() if raw[:7].lower() == "bearer " else ""
    return ""


def note_capability_decision(event: dict[str, Any], *, capability: str, tenant_id: str,
                             granted: bool) -> None:
    """Record that a plan-gated decision was made, and whether anything had proved who was asking.

    This is a MARKER, not a gate, and the distinction is the whole design (author, 2026-09-29): `ai_builder`
    must not become responsible for solving the authorization gap. It records the one event that matters --
    **a capability GRANTED to a caller nobody verified** -- so "is enforcement safe yet?" is a count rather
    than an argument.

    Only grants are logged. A refusal on an unproven identity is harmless: the caller was told no, and a
    forged tenant_id gains nothing by being refused more precisely.

    Never raises; a measurement must not be able to fail a request.
    """
    try:
        if not granted:
            return
        _, authoritative = resolved_tenant(event)
        if authoritative:
            return
        import json as _json

        print(_json.dumps({"capability_gate": {
            "phase": "A1", "capability": str(capability), "tenant": str(tenant_id),
            "resource": str((event or {}).get("resource") or ""),
            "authoritative": False, "enforced": False,
        }}))
    except Exception:  # noqa: BLE001 - see docstring
        pass


def claims_from_token(token: str) -> dict[str, Any]:
    """A JWT's payload, decoded without checking its signature.

    Safe where the caller MINTED the token itself moments earlier -- `auth.refresh_session` reads the claims
    of the token Cognito just handed it, which is reading its own output, not trusting a stranger's. Anywhere
    a token arrives from outside, verify it; `unverified_claims` below exists only to MEASURE that gap.
    """
    import base64
    import json

    parts = str(token or "").split(".")
    if len(parts) != 3:
        return {}
    payload = parts[1]
    payload += "=" * (-len(payload) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(payload).decode("utf-8")) or {}
    except Exception:  # noqa: BLE001 - an undecodable token is simply no claims
        return {}


def unverified_claims(event: dict[str, Any]) -> dict[str, Any]:
    """The token's payload, decoded WITHOUT checking its signature.

    **Not a security control, and never to be used as one.** It exists to measure the gap before anything
    is enforced: how many real requests carry a token at all, and does the identity in it match the
    tenant_id the request asks for. Anyone can mint one of these; that is the entire point of verifying.
    """
    import base64
    import json

    token = bearer_token(event)
    parts = token.split(".")
    if len(parts) != 3:
        return {}
    payload = parts[1]
    payload += "=" * (-len(payload) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
    except Exception:  # noqa: BLE001 - a malformed token is a measurement, not an error
        return {}


def verified_claims(event: dict[str, Any]) -> dict[str, Any]:
    """Claims an AUTHORIZER put there, which is the only kind worth trusting.

    API Gateway writes `requestContext.authorizer.claims` only after it has verified the token's signature
    and expiry, so anything here has been checked by something that can actually check it. Contrast
    `unverified_claims`, which decodes the raw header and is a measurement rather than a control.

    Empty today, on every request, because no authorizer is attached yet (plans/API_AUTHENTICATION.md Phase
    2). The function exists NOW so that authoritative resolution is a code path rather than a future
    refactor: the day the authorizer lands, this starts returning claims and everything downstream of it
    becomes real without being rewritten.
    """
    authorizer = ((event or {}).get("requestContext") or {}).get("authorizer") or {}
    claims = authorizer.get("claims")
    return claims if isinstance(claims, dict) else {}


def resolved_tenant(event: dict[str, Any]) -> tuple[str, bool]:
    """`(tenant_id, authoritative)` — who the caller IS, and whether anything proved it.

    `authoritative` is False for every request today. It is not decoration: it is the difference between a
    capability check and a security boundary, and it is what makes "is enforcement safe yet?" a number
    somebody can read rather than a judgement call.
    """
    tenant = caller_tenant(verified_claims(event))
    return (tenant, True) if tenant else ("", False)


def caller_tenant(claims: dict[str, Any]) -> str:
    """The tenant a set of claims speaks for.

    `custom:client_id` is what `auth.py` puts on the Cognito user and is authoritative when present. It is
    absent from an ACCESS token (only an id token carries custom attributes), so `sub` is the fallback --
    and today that is exactly right: every user_profile in dev and prod has `user_id == tenant_id`
    (6 of 6, measured 2026-09-25). That equality is a property of the data, not a guarantee of the schema,
    so it is written here once where a real user->tenant lookup can replace it.
    """
    claims = claims or {}
    for field in ("custom:client_id", "custom:tenant_id"):
        value = str(claims.get(field) or "").strip()
        if value:
            return value
    return str(claims.get("sub") or "").strip()
