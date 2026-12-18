"""Push a local Product (and its Prices) to the tenant's Stripe account.

POST /products/{product_id}/sync -- creates/updates the Stripe Product, creates any Prices
that don't have a stripe_price_id yet, records the returned ids + sync status on the document.
Local is the source of truth; Stripe Prices are immutable so amount changes are modeled as
new local prices (which get their own Stripe Price on the next sync).
"""

import copy
import time

from stripe_link.common import (
    error_response,
    json_response,
    path_params,
    query_params,
    resolve_stripe_mode,
    tenant_id_from_event,
)
from stripe_link.domain.stripe_products import (
    build_price_params, build_product_params, charged_unit_amount, price_create_key, price_differs,
    stripe_product_id_for)
from stripe_link.kms_secrets import KmsSecretCipher
from stripe_link.repositories.documents import RepositoryError, products_repository, stripe_keys_repository
from stripe_link.stripe_client import StripeApiError, stripe_request
from stripe_link.stripe_platform_secrets import checkout_credentials


def handler(
    event,
    context,
    *,
    repository=None,
    stripe_repo=None,
    secret_cipher=None,
    caller=stripe_request,
    credentials_fn=checkout_credentials,
    now_fn=lambda: int(time.time()),
    sleep_fn=time.sleep,
):
    event = event or {}
    # Internal async invoke (fire-and-forget from the product save handler, plans/SALES_FUNNELS.md P1.5):
    # a raw {internal_sync, tenant_id, product_id} payload with no httpMethod. Always a full sync; when Stripe
    # isn't connected it SKIPS (leaves sync status untouched) rather than recording a failure.
    internal = bool(event.get("internal_sync"))
    if internal:
        tenant_id = str(event.get("tenant_id") or "").strip()
        product_id = str(event.get("product_id") or "").strip()
        # The invoker sends the product's stripe_mode. An in-flight payload from before that was added
        # has no mode; "test" matches resolve_stripe_mode's fail-safe default so it can never touch live.
        mode = str(event.get("mode") or "").strip() or "test"
    else:
        method = event.get("httpMethod", "").upper()
        if method == "OPTIONS":
            return json_response({})
        if method != "POST":
            return error_response(f"Unsupported method '{method}'.", status_code=405, code="method_not_allowed")
        tenant_id = tenant_id_from_event(event)
        product_id = str(path_params(event).get("product_id") or "").strip()
        mode = resolve_stripe_mode(event)
    if not tenant_id:
        return {"skipped": "missing_tenant"} if internal else error_response("tenant_id is required.", code="missing_tenant")
    if not product_id:
        return {"skipped": "missing_product"} if internal else error_response("product_id is required.", code="missing_product")

    # MUST be mode-scoped: the mode is part of the sort key (_sk -> "PRODUCT#{mode}#{id}"), so an
    # unscoped repository reads a key products.py never wrote. That was a silent 404 on every sync.
    repository = repository or products_repository(mode=mode)
    stripe_repo = stripe_repo or stripe_keys_repository()
    secret_cipher = secret_cipher or KmsSecretCipher()

    try:
        product = repository.get(tenant_id, product_id)
        if not product:
            return {"skipped": "not_found"} if internal else error_response("Product not found.", status_code=404, code="not_found")

        stripe_keys = stripe_repo.get(tenant_id, mode=mode) or {}
        api_key, stripe_account = credentials_fn(tenant_id, mode, stripe_keys, secret_cipher)
        if not api_key:
            # Auto-sync before Stripe is connected is a no-op, not a failure — don't set a failed sync status.
            if internal:
                return {"skipped": "stripe_not_configured"}
            return error_response(
                f"No Stripe key configured for {mode} mode. Connect Stripe or add keys first.",
                code="stripe_not_configured",
            )

        if not internal and _is_check(event):
            drift = check_product_drift(product, api_key=api_key, stripe_account=stripe_account, caller=caller)
            product = _apply_drift_status(product, drift, int(now_fn()))
            repository.put(product)
            return json_response({"product": product, "drift": drift})

        # ONE SYNC OF A PRODUCT AT A TIME (§14.9). Saving a product starts a sync in the background and
        # the dashboard asks for one as well; unguarded, the two raced each other to create the Stripe
        # product. The second to arrive waits for the first and reports what it stored.
        owner = str(getattr(context, "aws_request_id", "") or "") or f"sync-{now_fn()}-{id(event)}"
        if not repository.take_lease(tenant_id, product_id, field=SYNC_LEASE, owner=owner, now=int(now_fn()),
                                     until=int(now_fn()) + SYNC_LEASE_SECONDS):
            if internal:
                return {"skipped": "sync_in_progress"}
            return _report_other_sync(repository, tenant_id, product_id, sleep_fn)
        product = {**product, SYNC_LEASE: {"owner": owner}}
        synced, result = run_product_sync(
            product, api_key=api_key, stripe_account=stripe_account, caller=caller, now=int(now_fn()),
        )
        # Written only while this worker still holds the lease, and the write gives it back. A product
        # saved again meanwhile has no lease: nothing is written over the newer document, and the sync
        # that save started adopts what this one created in Stripe.
        if not repository.put_if_lease(synced, field=SYNC_LEASE, owner=owner):
            if internal:
                return {"skipped": "superseded"}
            return _report_other_sync(repository, tenant_id, product_id, sleep_fn)
        synced = {key: value for key, value in synced.items() if key != SYNC_LEASE}
    except RepositoryError as exc:
        return {"skipped": "repository_error"} if internal else error_response(str(exc), code="repository_error")

    if internal:
        return {"sync": result}  # fire-and-forget: the async invoke discards this
    status_code = 200 if result.get("status") == "success" else 502
    return json_response({"product": synced, "sync": result}, status_code=status_code)


SYNC_LEASE = "sync_lease"
# Longer than a sync takes, short enough that a worker that died does not hold the product for long.
SYNC_LEASE_SECONDS = 60
_WAIT_FOR_OTHER_SYNC = (0.5, 1, 1, 1.5, 2, 2)       # seconds between looks: about eight in all


def _report_other_sync(repository, tenant_id, product_id, sleep_fn):
    """Another sync of this product is running, or finished while this one worked. Wait for it briefly
    and answer with what it stored, so the screen that asked shows the same thing it always did."""
    stored = repository.get(tenant_id, product_id) or {}
    for pause in _WAIT_FOR_OTHER_SYNC:
        if not stored.get(SYNC_LEASE):
            break
        sleep_fn(pause)
        stored = repository.get(tenant_id, product_id) or {}
    public = {key: value for key, value in stored.items() if key != SYNC_LEASE}
    if stored.get(SYNC_LEASE):
        return json_response({"product": public, "sync": {"status": "in_progress"}})
    sync = dict(public.get("sync") or {})
    status = str(sync.get("status") or "pending")
    result = {"status": status, "stripe_product_id": public.get("stripe_product_id")}
    if sync.get("error"):
        result["error"] = sync["error"]
    return json_response({"product": public, "sync": result}, status_code=502 if status == "failed" else 200)


def _is_check(event) -> bool:
    return str(query_params(event).get("check") or "").lower() in {"1", "true", "yes"}


def _apply_drift_status(product, drift, now):
    product = copy.deepcopy(product)
    sync = dict(product.get("sync") or {})
    sync["status"] = "success" if drift.get("in_sync") else "drift"
    sync["error"] = None if drift.get("in_sync") else f"{len(drift.get('differences', []))} difference(s) vs Stripe"
    sync["last_synced_at"] = sync.get("last_synced_at")  # a check does not re-push
    product["sync"] = sync
    return product


def run_product_sync(product, *, api_key, stripe_account, caller, now):
    """Returns (updated_product, result). Never raises for Stripe errors -- records them on
    the document's sync block and in the result so the caller can surface them."""
    product = copy.deepcopy(product)
    call = lambda method, path, data=None: caller(  # noqa: E731
        method, path, api_key=api_key, stripe_account=stripe_account, data=data,
    )
    try:
        product_params = build_product_params(product)
        existing_id = str(product.get("stripe_product_id") or "").strip()
        if existing_id:
            stripe_product = call("POST", f"/products/{existing_id}", product_params)
        else:
            stripe_product, existing_id = _create_or_adopt_product(product, product_params, call)
        stripe_product_id = stripe_product.get("id")
        product["stripe_product_id"] = stripe_product_id

        # Snapshot existing Stripe prices so we can compare amounts and archive the leftovers.
        stripe_prices = {}
        if existing_id:
            try:
                stripe_prices = {str(sp.get("id")): sp for sp in _list_stripe_prices(stripe_product_id, api_key, stripe_account, caller)}
            except StripeApiError:
                stripe_prices = {}

        created_prices = 0
        replaced_prices = 0
        for price in product.get("prices") or []:
            existing_price_id = str(price.get("stripe_price_id") or "").strip()
            if not existing_price_id:
                new = _create_or_adopt_price(price, stripe_product_id, stripe_prices, api_key, stripe_account, caller)
                price["stripe_price_id"] = new.get("id")
                created_prices += 1
            elif existing_price_id not in stripe_prices:
                # Referenced Stripe price is gone (deleted upstream) -- recreate it.
                new = _create_or_adopt_price(price, stripe_product_id, stripe_prices, api_key, stripe_account, caller)
                price["previous_price_id"] = existing_price_id
                price["stripe_price_id"] = new.get("id")
                created_prices += 1
            elif price_differs(price, stripe_prices[existing_price_id]):
                # Amount/currency/recurring changed -- Stripe prices are immutable, so create a new
                # one and archive the old (below). previous_price_id keeps the lineage.
                new = _create_or_adopt_price(price, stripe_product_id, stripe_prices, api_key, stripe_account, caller)
                price["previous_price_id"] = existing_price_id
                price["stripe_price_id"] = new.get("id")
                replaced_prices += 1
            # else: unchanged -- leave the Stripe price as-is.

        # Point the Stripe product at the current default's price BEFORE archiving anything,
        # since Stripe won't let you archive a product's active default price.
        default_local = str(product.get("default_price_id") or "").strip()
        if default_local:
            match = next(
                (p for p in (product.get("prices") or [])
                 if p.get("price_id") == default_local and p.get("stripe_price_id")),
                None,
            )
            if match:
                call("POST", f"/products/{stripe_product_id}", {"default_price": match["stripe_price_id"]})

        # Archive every Stripe price that no longer maps to a local price (replaced + removed).
        kept = {str(p.get("stripe_price_id") or "") for p in (product.get("prices") or []) if p.get("stripe_price_id")}
        archived_prices = 0
        for stripe_price_id, stripe_price in stripe_prices.items():
            if stripe_price.get("active") and stripe_price_id not in kept:
                try:
                    call("POST", f"/prices/{stripe_price_id}", {"active": False})
                    archived_prices += 1
                except StripeApiError:
                    pass  # best-effort; a stuck archive must not fail the sync

        product["sync"] = {"status": "success", "last_synced_at": now, "error": None}
        return product, {
            "status": "success",
            "stripe_product_id": stripe_product_id,
            "prices_created": created_prices,
            "prices_replaced": replaced_prices,
            "prices_archived": archived_prices,
        }
    except StripeApiError as exc:
        product["sync"] = {"status": "failed", "last_synced_at": now, "error": exc.message}
        return product, {"status": "failed", "error": exc.message, "stripe_code": exc.stripe_code}
    except OSError:
        # No answer at all: a timeout or a dropped connection. Stripe may have done what was asked. It
        # is recorded as a failure, and the next sync finds whatever this one created (below).
        message = "Stripe did not answer. Nothing is lost: syncing again continues from here."
        product["sync"] = {"status": "failed", "last_synced_at": now, "error": message}
        return product, {"status": "failed", "error": message, "stripe_code": None}


def _create_or_adopt_product(product, params, call):
    """Create the Stripe product under an id derived from ours, or take the one an earlier attempt
    created. Returns `(stripe product, the id it already had or "")`.

    Stripe refuses a second create with the same id, which is what makes a lost answer harmless: the
    retry is refused, reads the product, and carries on from it. A product found under our id that
    does not carry our tenant and product id is somebody else's and is left alone; this product then
    gets an id of Stripe's choosing, as every product did before.
    """
    chosen = stripe_product_id_for(product)
    if not chosen:
        return call("POST", "/products", params), ""
    try:
        return call("POST", "/products", {**params, "id": chosen}), ""
    except StripeApiError as refused:
        if int(refused.status_code or 0) != 400:
            raise
        try:
            found = call("GET", f"/products/{chosen}")
        except StripeApiError:
            raise refused from None
        metadata = found.get("metadata") or {}
        if not found.get("id") or found.get("deleted"):
            raise refused from None
        if (str(metadata.get("product_id") or "") != str(product.get("product_id") or "")
                or str(metadata.get("tenant_id") or "") != str(product.get("tenant_id") or "")):
            return call("POST", "/products", params), ""
        return call("POST", f"/products/{chosen}", params), chosen


def _create_or_adopt_price(price, stripe_product_id, stripe_prices, api_key, stripe_account, caller):
    """Create one Stripe price, or take the one an earlier attempt created for the same price of ours
    at the same amount, currency and interval.

    The idempotency key returns the original to a retry within a day. After that the `lookup_key`
    refuses the duplicate; the price holding it is then found and used. An archived price keeps its
    `lookup_key` (probed 2026-12-17), so a price set back to an earlier amount finds its old Stripe
    price and reactivates it instead of being refused.
    """
    params = build_price_params(price, stripe_product_id)
    key = price_create_key(price, params)
    if not key:
        return caller("POST", "/prices", api_key=api_key, stripe_account=stripe_account, data=params)
    try:
        made = caller("POST", "/prices", api_key=api_key, stripe_account=stripe_account,
                      data={**params, "lookup_key": key}, idempotency_key=key)
    except StripeApiError as refused:
        if int(refused.status_code or 0) != 400:
            raise
        try:
            listing = caller("GET", "/prices", api_key=api_key, stripe_account=stripe_account,
                             params={"lookup_keys[]": key, "limit": 5})
        except StripeApiError:
            raise refused from None
        made = next((row for row in listing.get("data") or []
                     if str(row.get("lookup_key") or "") == key
                     and str(row.get("product") or "") == str(stripe_product_id)), None)
        if made is None:
            raise refused from None
    made_id = str(made.get("id") or "")
    # An idempotent replay answers with the price as it was when first created; the snapshot of the
    # product's prices says whether it has been archived since.
    known = stripe_prices.get(made_id)
    if made.get("active") is False or (known is not None and not known.get("active")):
        caller("POST", f"/prices/{made_id}", api_key=api_key, stripe_account=stripe_account, data={"active": True})
        if known is not None:
            known["active"] = True
    return made


def _list_stripe_prices(stripe_product_id, api_key, stripe_account, caller):
    listing = caller(
        "GET", "/prices",
        api_key=api_key, stripe_account=stripe_account,
        params={"product": stripe_product_id, "limit": 100},
    )
    return listing.get("data") or []


def check_product_drift(product, *, api_key, stripe_account, caller):
    """Read-only comparison of the local product vs its Stripe counterpart. Never mutates Stripe."""
    stripe_product_id = str(product.get("stripe_product_id") or "").strip()
    if not stripe_product_id:
        return {"in_sync": False, "differences": [{"field": "product", "issue": "not_synced"}]}

    differences = []
    try:
        stripe_product = caller("GET", f"/products/{stripe_product_id}", api_key=api_key, stripe_account=stripe_account)
    except StripeApiError as exc:
        return {"in_sync": False, "differences": [{"field": "product", "issue": f"stripe_error: {exc.message}"}]}

    if str(stripe_product.get("name") or "") != str(product.get("name") or ""):
        differences.append({"field": "name", "local": product.get("name"), "stripe": stripe_product.get("name")})
    local_active = str(product.get("status") or "active").lower() != "archived"
    if bool(stripe_product.get("active")) != local_active:
        differences.append({"field": "active", "local": local_active, "stripe": stripe_product.get("active")})

    try:
        stripe_prices = {str(p.get("id")): p for p in _list_stripe_prices(stripe_product_id, api_key, stripe_account, caller)}
    except StripeApiError:
        stripe_prices = {}
    for price in product.get("prices") or []:
        stripe_price_id = str(price.get("stripe_price_id") or "")
        if not stripe_price_id:
            differences.append({"field": "price", "price_id": price.get("price_id"), "issue": "not_synced"})
        elif stripe_price_id not in stripe_prices:
            differences.append({"field": "price", "price_id": price.get("price_id"), "issue": "missing_in_stripe"})
        elif int(stripe_prices[stripe_price_id].get("unit_amount") or 0) != charged_unit_amount(price):
            # `charged_unit_amount`, not `unit_amount`: an order bump's postage surcharge is part of what
            # Stripe charges, so comparing the bare amount would report permanent drift on every bump.
            differences.append({
                "field": "price_amount", "price_id": price.get("price_id"),
                "local": charged_unit_amount(price), "stripe": stripe_prices[stripe_price_id].get("unit_amount"),
            })

    return {"in_sync": not differences, "differences": differences}
