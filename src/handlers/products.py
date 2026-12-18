import logging
import os

from stripe_link.common import error_response, json_response, parse_json_body, path_params, query_params, resolve_stripe_mode, tenant_id_from_event
from stripe_link.domain import shipping_scope
from stripe_link.domain.product_index import product_index_entry
from stripe_link.category_usage import record_category_usage
from stripe_link.domain.documents import (
    DocumentValidationError,
    order_product_document,
    product_stripe_sync_gate,
    validate_product_document,
    validate_product_shipping_class,
)
from stripe_link.domain.refund_policy import apply_to_product
from stripe_link.repositories.documents import (
    RepositoryError,
    platform_config_repository,
    products_repository,
)

logger = logging.getLogger(__name__)


def handler(event, context, repository=None, sync_invoker=None, config_repository=None):
    repository = repository or products_repository(mode=resolve_stripe_mode(event))
    method = (event or {}).get("httpMethod", "").upper()
    if method == "OPTIONS":
        return json_response({})
    product_id = path_params(event).get("product_id")
    resource = (event or {}).get("resource") or ""
    if method == "PATCH" and product_id and resource.endswith("/status"):
        return update_product_status(event, repository, product_id)
    if method == "POST":
        return create_product(event, repository, sync_invoker=sync_invoker,
                              config_repository=config_repository)
    if method == "GET":
        if product_id:
            return get_product(event, repository, product_id)
        return list_products(event, repository)
    return error_response(f"Unsupported method '{method}'.", status_code=405, code="method_not_allowed")


def create_product(event, repository, sync_invoker=None, config_repository=None):
    try:
        document = parse_json_body(event)
        if isinstance(document, dict):
            # The sync's own mark (handlers/product_sync.py), never an editor's to send back: a save
            # carrying a copy of it would hold the product against the sync that save starts.
            document.pop("sync_lease", None)
        resolve_refund_policy(document, config_repository=config_repository)
        shipping_scope.normalize_product(document)
        # NOT YET A MERCHANT'S CHOICE (plans/SHIPPING_MANAGEMENT.md, Stage 5 ships last). Refused here, at
        # the one door a merchant's request comes through, and not in the validator -- so the pricing and
        # fulfilment rules can be exercised against fixtures before any product can be sold this way.
        if (not shipping_scope.EXTERNAL_SELECTABLE and isinstance(document, dict)
                and isinstance(document.get("fulfillment"), dict)
                and document["fulfillment"].get("shipping_management") == shipping_scope.EXTERNAL):
            return error_response("Shipping outside Junior Bay is not available yet.",
                                  code="shipping_management_unavailable")
        validate_product_document(document)
        # On a save only: the publish path validates STORED products with the same validator, and a record
        # written before this rule must keep publishing (plans/SHIPPING_MANAGEMENT.md §9.5).
        validate_product_shipping_class(document)
        document = order_product_document(document)
        saved = repository.put(document)
        record_category_usage(saved)
        # Auto-sync to Stripe in the background (plans/SALES_FUNNELS.md P1.5): one Save, no separate Sync
        # button. Fire-and-forget so the save stays fast; the async sync updates the product's sync status.
        _trigger_async_sync(saved, sync_invoker)
        return json_response(
            {
                "product": order_product_document(saved),
                "stripe_sync": product_stripe_sync_gate(saved),
            },
            status_code=201,
        )
    except (DocumentValidationError, ValueError, RepositoryError) as exc:
        return error_response(str(exc), code="invalid_product")


def resolve_refund_policy(document, *, config_repository=None) -> None:
    """Read the tenant's config, then hand the decision to the domain.

    The I/O half of plans/REFUND_POLICY.md step 5; `domain/refund_policy.apply_to_product` is the rule, and
    lives there so the AI generation path applies the identical one.
    """
    if not isinstance(document, dict):
        return
    tenant_id = str(document.get("tenant_id") or "").strip()
    config = {}
    if tenant_id and str((document.get("refund_policy") or {}).get("source") or "") not in {
            "product_override", "tip_jar_default"}:
        try:
            config = (config_repository or platform_config_repository()).get(tenant_id) or {}
        except (RepositoryError, ValueError):
            # Fall back to the platform default rather than to no policy: an unreadable config must not decide
            # what a storefront promises, and it must not block the save either.
            logger.warning("refund policy: tenant config unreadable, using platform default",
                           extra={"tenant_id": tenant_id})
            config = {}
    apply_to_product(document, config)


def _trigger_async_sync(product, sync_invoker=None):
    invoke = sync_invoker or _default_sync_invoker
    try:
        invoke(
            str(product.get("tenant_id") or ""),
            str(product.get("product_id") or ""),
            str(product.get("stripe_mode") or "test"),
        )
    except Exception:  # noqa: BLE001 - a sync trigger failure must never fail the product save
        logger.warning("Failed to trigger async product sync for %s", product.get("product_id"), exc_info=True)


def _default_sync_invoker(tenant_id, product_id, mode="test"):
    """Fire-and-forget the product-sync Lambda (InvocationType=Event). No-ops without the function configured
    (unit tests) or missing ids; the sync itself skips gracefully when Stripe isn't connected."""
    function_name = os.environ.get("PRODUCT_SYNC_FUNCTION", "")
    if not function_name or not tenant_id or not product_id:
        return
    import json

    import boto3

    boto3.client("lambda").invoke(
        FunctionName=function_name,
        InvocationType="Event",
        Payload=json.dumps({
            "internal_sync": True,
            "tenant_id": tenant_id,
            "product_id": product_id,
            "mode": mode,  # the sync Lambda needs it: mode is part of the product's sort key
        }).encode("utf-8"),
    )


def get_product(event, repository, product_id: str):
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    product = repository.get(tenant_id, product_id)
    if not product:
        return error_response("Product not found.", status_code=404, code="not_found")
    return json_response({"product": order_product_document(product)})


def list_products(event, repository):
    """The product list. `?view=index` returns the slim projection (~34% of a document).

    Products are the payload that reaches the 6MB response ceiling FIRST: documents average ~3.1KB, larger
    than offers, and tenants usually have more of them. Both the Products screen and the Offers screen
    load the whole catalogue. See plans/OFFER_ITEM_VISIBILITY.md §7.
    """
    tenant_id = str(query_params(event).get("tenant_id") or "").strip() or tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    products = repository.list_for_tenant(tenant_id)
    if str(query_params(event).get("view") or "").strip().lower() == "index":
        return json_response({"products": [product_index_entry(product) for product in products]})
    return json_response({"products": [order_product_document(product) for product in products]})


def update_product_status(event, repository, product_id: str):
    try:
        body = parse_json_body(event)
    except ValueError as exc:
        return error_response(str(exc), code="invalid_product_status")
    status = str(body.get("status") or "").strip()
    if status not in {"active", "archived"}:
        return error_response("Product status must be one of: active, archived.", code="invalid_product_status")
    tenant_id = tenant_id_from_event(event, body)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    product = repository.get(tenant_id, product_id)
    if not product:
        return error_response("Product not found.", status_code=404, code="not_found")
    product["status"] = status
    product.pop("active", None)
    if body.get("updated_at") is not None:
        product["updated_at"] = body.get("updated_at")
    try:
        saved = repository.put(product)
        return json_response({"product": order_product_document(saved)})
    except RepositoryError as exc:
        return error_response(str(exc), code="invalid_product_status")
