"""Orders, and what stands between each one and a shipping label.

plans/ORDER_FULFILMENT.md. The fulfilment state is computed HERE, on the server, and travels with every
order -- never recomputed by the screen. One implementation means the table and the buy endpoint cannot
disagree about whether an order is eligible, which is the kind of disagreement a tenant discovers by
pressing a button and being told no.
"""
import os
import time
from datetime import datetime
from typing import Any, Callable

from stripe_link.common import (
    error_response,
    json_response,
    parse_json_body,
    path_params,
    query_params,
    resolve_stripe_mode,
    tenant_id_from_event,
)
from stripe_link.domain.address_validation import (
    needs_check,
    record_validation,
    suggested_correction,
)
from stripe_link.domain.carriers import carrier_options, service_has_tracking, tracking_url
from stripe_link.domain.shipment_notice import revision_for
from stripe_link.domain.shipping_promise import revised_sentence
from stripe_link.domain.fulfilment import (
    COVERS_ALL,
    EXTERNAL,
    PARTS,
    PENDING_STATUSES,
    PLATFORM,
    delivery_status,
    order_fulfilment_state,
    payment_gate,
    product_index,
    shipping_together,
)
from stripe_link.domain.receipting.model import is_confirmed_order
from stripe_link.domain.shipping_keys import resolve_for_mode
from stripe_link.domain.handover import handover_groups, orders_csv
from stripe_link.domain.order_reference import matches_reference, short_refs
from stripe_link.domain.shipment_notice import notify_buyer
from stripe_link.domain.shipping_quotes import order_variance
from stripe_link.domain.shipping_providers import ProviderError, provider_for
from stripe_link.domain.tracking import register as register_tracking
from stripe_link.shippo_tracking import platform_tracker
from stripe_link.kms_secrets import KmsSecretCipher
from stripe_link.domain.shipping import (
    ShipmentError,
    build_manual_shipment,
    label_readiness,
    manual_shipment_id,
)
from stripe_link.repositories.documents import (
    RepositoryError,
    orders_repository,
    products_repository,
    shipments_repository,
    shipping_config_repository,
    user_profiles_repository,
)


# The same encryption context the shipping handler uses, so one key decrypts under both.
SECRET_MODE = "shipping"
SECRET_FIELD = "provider.api_key_ref"


def handler(event, context, repository=None, products_repo=None, shipments_repo=None,
            shipping_config_repo=None, user_profiles_repo=None, mailer_send=None,
            secret_cipher=None, now_fn: Callable[[], int] = lambda: int(time.time()),
            receipts=None, receipt_deps=None):
    mode = resolve_stripe_mode(event)
    repository = repository or orders_repository(mode=mode)
    if receipts is None and os.environ.get("RECEIPTS_TABLE"):
        from stripe_link.repositories.receipts import DynamoReceiptStore

        receipts = DynamoReceiptStore()
    method = (event or {}).get("httpMethod", "").upper()
    if method == "OPTIONS":
        return json_response({})

    order_id = path_params(event).get("order_id")
    if method == "POST" and _is_validate_path(event):
        return validate_addresses(event, repository, mode, shipping_config_repo=shipping_config_repo,
                                  secret_cipher=secret_cipher, now_fn=now_fn)
    if method == "POST" and _is_resend_receipt_path(event):
        if not order_id:
            return error_response("An order id is required.", code="missing_order")
        return resend_order_receipt(event, receipts, order_id, mode, now_fn=now_fn, deps=receipt_deps)
    if method == "POST" and _is_refund_path(event):
        if not order_id:
            return error_response("An order id is required.", code="missing_order")
        return refund_order(event, repository, order_id, mode, now_fn=now_fn,
                            products_repo=products_repo)
    if method == "POST":
        if not order_id:
            return error_response("An order id is required.", code="missing_order")
        return mark_shipped(
            event, repository, order_id, mode,
            shipments_repo=shipments_repo, user_profiles_repo=user_profiles_repo,
            mailer_send=mailer_send, products_repo=products_repo, now_fn=now_fn)
    if method != "GET":
        return error_response(f"Unsupported method '{method}'.", status_code=405, code="method_not_allowed")

    if order_id:
        return get_order(event, repository, order_id, receipts=receipts, mode=mode)
    if str(query_params(event).get("format") or "").lower() == "csv":
        return export_orders(event, repository, mode, products_repo=products_repo,
                             shipments_repo=shipments_repo, shipping_config_repo=shipping_config_repo)
    return list_orders(event, repository, mode,
                       products_repo=products_repo, shipments_repo=shipments_repo,
                       shipping_config_repo=shipping_config_repo)


def get_order(event, repository, order_id, *, receipts=None, mode="test"):
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    order = repository.get(tenant_id, order_id)
    if not order:
        return error_response("Order not found.", status_code=404, code="not_found")
    return json_response({"order": order, "receipts": _receipt_history(receipts, tenant_id, mode, order)})


def _receipt_parent(order: dict) -> str:
    """Receipts belong to the CHECKOUT order; an upsell's order shows its parent's."""
    from stripe_link.domain.receipting.model import parent_order_id

    session_id = str(order.get("session_id") or "")
    return parent_order_id(session_id) if session_id else str(order.get("order_id") or "")


def _receipt_history(receipts, tenant_id, mode, order) -> list:
    """Each receipt sent for this order and every attempt to deliver it, so a failed one is visible
    (plans/CUSTOMER_RECEIPTS.md §7). Empty for orders that predate receipts. Never fails the order read."""
    if receipts is None:
        return []
    from stripe_link.domain.receipting.service import receipt_history

    try:
        return receipt_history(receipts, tenant_id=tenant_id, mode=mode, order_id=_receipt_parent(order))
    except Exception as exc:  # noqa: BLE001 - see docstring
        print(f"[orders] receipt history unreadable for {order.get('order_id')}: {type(exc).__name__}: {exc}")
        return []


def _is_resend_receipt_path(event) -> bool:
    path = str((event or {}).get("resource") or (event or {}).get("path") or "")
    return path.rstrip("/").endswith("/receipt/resend")


def resend_order_receipt(event, receipts, order_id, mode, *, now_fn, deps=None):
    """Merchant "Resend receipt", optionally to a corrected address: a NEW delivery of the SAME snapshot.

    The tenant is the authenticated one (`tenant_id_from_event` takes the verified identity on this private
    route), never one named in the body, and the store is keyed by it: another tenant's order is a 404.
    """
    from stripe_link.domain.receipting.service import ReceiptNotFound, deliver, receipt_history, resend_receipt

    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    if receipts is None:
        return error_response("Receipts are not available.", status_code=503, code="receipts_unavailable")
    try:
        body = parse_json_body(event) if (event or {}).get("body") else {}
    except ValueError as exc:
        return error_response(str(exc), code="invalid_json")
    to = str(body.get("email") or "").strip()
    if to and ("@" not in to or " " in to):
        return error_response("That email address does not look right.", code="invalid_email")
    order = orders_repository(mode=mode).get(tenant_id, order_id) if os.environ.get("ORDERS_TABLE") else None
    parent = _receipt_parent(order) if order else order_id
    now = int(now_fn())
    try:
        key = resend_receipt(receipts, tenant_id=tenant_id, mode=mode, order_id=parent, now=now, to=to)
    except ReceiptNotFound:
        return error_response("This order has no receipt to resend.", status_code=404, code="not_found")
    if deps is None:
        from stripe_link.receipt_gateways import delivery_deps

        deps = delivery_deps()
    status = deliver(receipts, tenant_id=tenant_id, mode=mode, delivery_key=key, now=now, deps=deps)
    return json_response({"resend": {"status": status},
                          "receipts": receipt_history(receipts, tenant_id=tenant_id, mode=mode, order_id=parent)},
                         status_code=202 if status != "submitted" else 200)


def list_orders(event, repository, mode, *, products_repo=None, shipments_repo=None, shipping_config_repo=None):
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    params = query_params(event)
    everything = repository.list_for_tenant(tenant_id)
    _stamp_references(everything)
    orders = filter_orders(everything, params)
    orders.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)

    context = fulfilment_context(tenant_id, mode, products_repo, shipments_repo, shipping_config_repo)
    states = fulfilment_states(everything, context)
    for order in orders:
        order["fulfilment"] = states(order)
        # The Status column is the DELIVERY story, derived once here so the table, the drawer and the CSV
        # cannot each tell a different one.
        order["delivery"] = delivery_status(order)
        # Whether the money arrived, decided by the one predicate (plans/PAYMENT_METHOD_SETTINGS.md §8a), so the
        # Paid column never shows an unconfirmed amount as paid.
        order["payment_confirmed"] = is_confirmed_order(order)
        # What the buyer was charged for postage against what the label actually cost
        # (plans/LIVE_SHIPPING_RATES.md phase 5). Derived from the two halves already loaded rather than
        # read per order: the durable record is `shipping_actual`, but a list of forty orders must not
        # become forty extra lookups to render a badge most of them never show. Absent when there is
        # nothing to compare, which is most orders.
        # Against the LABEL, which is the shipment that has a cost. The newest shipment of a two-part order
        # can be the one the tenant recorded by hand, and that one cost us nothing to compare.
        costed = [shipment for shipment in context["shipments_by_order"].get(str(order.get("order_id") or ""), [])
                  if (shipment.get("cost") or {}).get("amount") is not None]
        variance = order_variance(order, max(costed, key=lambda s: int(s.get("updated_at") or 0))
                                  if costed else None)
        if variance:
            order["shipping_variance"] = variance
        suggestion = suggested_correction(order)
        if suggestion:
            order["address_suggestion"] = suggestion
    _attach_fulfilment_groups(orders, context)
    return json_response({
        "orders": orders,
        "count": len(orders),
        # The TENANT gate, once, for a banner -- not repeated on forty rows.
        "shipping_readiness": context["readiness"],
        "shipping_configured": context["configured"],
        "carriers": carrier_options(),
        # What a carrier would actually accept as one handover: ONE carrier, ONE ship date. Grouped on the
        # server so the toolbar cannot offer a batch the carrier will reject.
        "handover_groups": [
            {k: v for k, v in group.items() if k != "shipments"}
            for group in handover_groups(context["all_shipments"])
        ],
    })


def _attach_fulfilment_groups(orders, context) -> None:
    """Mark which orders ship together, and what boxes that takes. In place.

    plans/FULFILMENT_GROUPS.md. An upsell is its own ORDER because it is its own charge, and the screen
    offered a label per order -- three boxes to one address on a funnel that collected postage for one.
    The buyer was charged $0 for those upsells precisely BECAUSE they ride along, so the screen was
    undoing a promise the pricing had already made.

    The PARENT carries the group; the others carry a pointer to it. Nothing new is stored and nothing is
    recomputed on write: this is a view over orders the tenant already has.
    """
    try:
        from stripe_link.domain.fulfilment_groups import group_orders, group_parcels
        from stripe_link.domain.shipping import tenant_boxes

        boxes = tenant_boxes(context.get("config") or {})
        by_id = {str(o.get("order_id") or ""): o for o in orders}
        for members in group_orders(orders):
            parent = members[0]
            if len(members) < 2:
                continue        # an order that ships alone needs no grouping and gains no row
            parent["fulfilment_group"] = {
                "order_ids": [str(o.get("order_id") or "") for o in members],
                # As few boxes as the items allow -- the packer's job, and the reason a tenant should not
                # be the one deciding. Each parcel is one label.
                "parcels": group_parcels(members, products_by_id=context["products_by_id"],
                                         boxes=boxes, index=context["index"]),
            }
            for child in members[1:]:
                row = by_id.get(str(child.get("order_id") or ""))
                if row is not None:
                    row["ships_with"] = str(parent.get("order_id") or "")
    except Exception as exc:  # noqa: BLE001 - a grouping failure must never cost a tenant their order list
        print(f"[fulfilment] groups not attached: {type(exc).__name__}: {exc}")


def fulfilment_context(tenant_id, mode, products_repo=None, shipments_repo=None, shipping_config_repo=None):
    """Everything the gates need, fetched once per request.

    Best-effort throughout: a tenant who sells downloads has no shipping config and no measured products,
    and their Orders screen must still load. A missing table makes rows un-shippable, never un-listable.
    """
    products: list[dict[str, Any]] = []
    shipments: dict[str, dict[str, Any]] = {}
    by_order: dict[str, list[dict[str, Any]]] = {}
    everything: list[dict[str, Any]] = []
    config: dict[str, Any] = {}
    try:
        repo = products_repo or products_repository(mode=mode)
        products = repo.list_for_tenant(tenant_id) or []
    except Exception:  # noqa: BLE001 - see docstring
        products = []
    try:
        repo = shipments_repo or shipments_repository(mode=mode)
        for shipment in repo.list_for_tenant(tenant_id) or []:
            key = str(shipment.get("order_id") or "")
            # A `draft` is rates held for a purchase, not a parcel (plans/SHIPPING_MANAGEMENT.md §5.5). It
            # is nobody's shipment and no reader here should meet it.
            if not key or str(shipment.get("status") or "") in PENDING_STATUSES:
                continue
            # EVERY shipment, because an order can ship in two parts (§5.3)...
            by_order.setdefault(key, []).append(shipment)
            everything.append(shipment)
            # ...and the newest, for the cells that show one carrier and one tracking link.
            if int(shipment.get("updated_at") or 0) >= int((shipments.get(key) or {}).get("updated_at") or 0):
                shipments[key] = shipment
    except Exception:  # noqa: BLE001
        shipments, by_order, everything = {}, {}, []
    try:
        # ACCOUNT-LEVEL on purpose (plans/SHIPPING_PER_SITE.md §S5). This is the tenant's Orders screen —
        # one list across every business — so a readiness summary scoped to one Site would be answering a
        # question nobody asked here. The per-Site override applies where a parcel is actually priced or
        # bought, which is `quote_rates` / `buy_label`.
        repo = shipping_config_repo or shipping_config_repository()
        config = repo.get(tenant_id) or {}
    except Exception:  # noqa: BLE001
        config = {}

    return {
        "products_by_id": {str(p.get("product_id") or ""): p for p in products if p.get("product_id")},
        "index": product_index(products),
        "shipments": shipments,
        "shipments_by_order": by_order,
        "all_shipments": everything,
        "readiness": label_readiness(config, stripe_mode=mode) if config else [],
        "configured": bool(config),
        # The boxes a group packs into come from here. Returned rather than re-read: the config is already
        # loaded above, and a second fetch per request to answer the same question is waste.
        "config": config,
    }


def fulfilment_states(orders, context):
    """A function giving each order its fulfilment state, read across the orders it ships with.

    The parcel belongs to the GROUP -- an order and its follow-on purchases, one box to one address -- and
    so does every shipment recorded for it, which is keyed on the group's first order. An order judged on
    its own would call a follow-on purchase "Ready to ship" forever, because the label that carried it is
    filed under its parent. Grouped over EVERY order the tenant has, not the filtered page, so searching
    for one order does not change what it is waiting for.
    """
    from stripe_link.domain.fulfilment_groups import group_orders

    by_order = context.get("shipments_by_order") or {}
    membership: dict[str, list] = {}
    try:
        for members in group_orders(orders):
            for member in members:
                membership[str(member.get("order_id") or "")] = members
    except Exception as exc:  # noqa: BLE001 - a grouping failure must never cost a tenant their order list
        print(f"[fulfilment] states not grouped: {type(exc).__name__}: {exc}")
        membership = {}

    def state_for(order):
        order_id = str(order.get("order_id") or "")
        members = membership.get(order_id) or [order]
        shipments = [shipment for member in members
                     for shipment in by_order.get(str(member.get("order_id") or ""), [])]
        return order_fulfilment_state(
            order,
            products_by_id=context["products_by_id"],
            index=context["index"],
            shipments=shipments,
            group=members if len(members) > 1 else None,
        )

    return state_for


def _register_tracking(shipment, mode, *, secrets_client=None, now=0):
    """Ask the carrier to report on a HAND-TYPED tracking number, using the PLATFORM's Shippo key.

    This used to resolve the TENANT's key -- their config, their cipher, their provider -- and it was both
    more code and wrong. A tracker registered with a tenant's key reports to a webhook on their own Shippo
    account, and someone who posts at their local counter and types the number in has no Shippo account at
    all, so the path that needed this most was the one it could never serve.

    One platform account registers every parcel and every event comes back to one endpoint
    (src/stripe_link/shippo_tracking.py). `{}` covers a tracking number Shippo will not take, a carrier it
    cannot third-party track, and tracking being switched off -- the parcel is already gone and the buyer
    already told, so none of those is an error here.
    """
    try:
        return register_tracking(platform_tracker(mode, secrets_client=secrets_client), shipment, now=now)
    except Exception as exc:  # noqa: BLE001 - logged rather than guessed at; never fails the shipment
        print(f"[tracking] registration skipped for {shipment.get('shipment_id')}: "
              f"{type(exc).__name__}: {exc}")
        return {}


def mark_shipped(event, repository, order_id, mode, *, shipments_repo=None, user_profiles_repo=None,
                 mailer_send=None, quotes_repo=None, secrets_client=None, products_repo=None,
                 now_fn=lambda: int(time.time())):
    """The manual path: the tenant posted it themselves and is telling the buyer so.

    The tracking number is OPTIONAL -- USPS First-Class Mail carries none. What is NOT optional is honesty
    about it, which `shipment_tracking_content` handles.

    **Guarded on the server** (plans/SHIPPING_MANAGEMENT.md D3, §5.5). This endpoint used to accept anything:
    an order whose payment had not arrived, a refunded one, and -- because it always wrote the first label's
    shipment id -- a record that replaced a bought label. Now:

      - it refuses an unconfirmed, refunded or cancelled order, in the words the label path uses;
      - it records WHICH PART of the order went, under an id of its own, so a label's row is never touched;
      - it refuses a part that has already gone;
      - the record is claimed with a conditional write BEFORE the buyer is emailed, so a double click
        sends one email, not two.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    order = repository.get(tenant_id, order_id)
    if not order or str(order.get("tenant_id") or tenant_id) != tenant_id:
        return error_response("Order not found.", status_code=404, code="not_found")

    body = parse_json_body(event)
    carrier = str(body.get("carrier") or "").strip()
    service = str(body.get("service") or "").strip()
    number = str(body.get("tracking_number") or "").strip()
    pasted_url = str(body.get("tracking_url") or "").strip()
    if number and not carrier:
        return error_response("Choose a carrier so the tracking number becomes a link.",
                              code="carrier_required")

    refused = payment_gate(order)
    if refused:
        return error_response(" ".join(refused), status_code=409,
                              code="payment_not_confirmed" if not is_confirmed_order(order)
                              else "order_not_eligible")

    repo = shipments_repo or shipments_repository(mode=mode)
    from handlers.shipping import _fulfilment_group_for

    whole_group = _fulfilment_group_for(order, tenant_id, repository)
    whole_ids = {str(o.get("order_id") or "") for o in whole_group}
    try:
        recorded = [row for row in (repo.list_for_tenant(tenant_id) or [])
                    if str(row.get("order_id") or "") in whole_ids
                    and str(row.get("tenant_id") or tenant_id) == tenant_id]
    except RepositoryError as exc:
        return error_response(str(exc), code="shipments_unreadable")
    # Each order on its own money: only the orders that may ship with this one are recorded as shipped.
    group = shipping_together(order, whole_group, recorded)
    parent = group[0]
    parent_id = str(parent.get("order_id") or order_id)
    member_ids = {str(o.get("order_id") or "") for o in group}
    try:
        products = (products_repo or products_repository(mode=mode)).list_for_tenant(tenant_id) or []
    except Exception:  # noqa: BLE001 - a line that recorded who ships it needs no product to say so
        products = []
    state = order_fulfilment_state(
        parent, products_by_id={str(p.get("product_id") or ""): p for p in products if p.get("product_id")},
        index=product_index(products), shipments=recorded, group=group)

    # WHICH PART. The server decides: whatever has not gone, or the one the tenant picked when both are
    # still here. The request cannot mark a part shipped that the order does not have.
    parts, outstanding = state.get("parts") or {}, list(state.get("outstanding") or [])
    wanted = str(body.get("covers") or "").strip().lower()
    if wanted not in ("", COVERS_ALL, *PARTS):
        return error_response("A shipment covers the platform part, the external part, or all of an order.",
                              code="invalid_covers")
    if not state.get("can_mark_shipped"):
        return error_response("This order has already been marked shipped.", status_code=409,
                              code="already_shipped")
    if wanted in PARTS:
        if wanted not in parts:
            return error_response("This order has nothing to ship that way.", status_code=409,
                                  code="nothing_to_ship")
        if wanted not in outstanding:
            return error_response("That part of the order has already shipped.", status_code=409,
                                  code="already_shipped")
        covers = wanted
    else:
        covers = outstanding[0] if len(outstanding) == 1 else COVERS_ALL
    if covers in (PLATFORM, COVERS_ALL) and any(
            str(row.get("status") or "") == "purchasing" for row in recorded):
        # A label is being bought for this parcel right now. Recording it by hand as well would leave two
        # records of one box, and the one that cost money would be the one that looks redundant.
        return error_response(
            "A label purchase for this order is in progress. Wait for it to finish before marking it "
            "shipped.", status_code=409, code="purchase_in_progress")
    items = [item for part in (PARTS if covers == COVERS_ALL else (covers,))
             for item in (parts.get(part) or {}).get("items") or []]

    now = int(now_fn())
    link = tracking_url(carrier, number, custom_url=pasted_url)
    try:
        shipment = build_manual_shipment(
            order=parent, carrier=carrier, service=service, tracking_number=number,
            tracking_url=link, shipped_at=int(body.get("shipped_at") or now), now=now)
        shipment["shipment_id"] = manual_shipment_id(parent_id, covers)
    except ShipmentError as exc:
        return error_response(str(exc), code="invalid_shipment")
    shipment["covers"] = covers
    shipment["order_ids"] = sorted(member_ids)
    if items:
        shipment["items"] = items

    # WHAT THE BUYER WAS TOLD, CORRECTED. The date on their thank-you page was computed from a guess
    # about when this would ship; now it has, that guess is a fact (plans/THANK_YOU_PAGE.md P4). Stored on
    # the SHIPMENT, never over the order's own `delivery_estimate`: support answering "but you said the
    # 12th" needs both the promise and the correction, and a field that quietly becomes the new truth
    # loses the thing that was actually promised.
    revised = revision_for(parent, shipment, tenant_id, mode, quotes_repo=quotes_repo)
    # The promise was made from OUR handling time. Items the tenant's supplier posts were never part of it.
    if revised and covers != EXTERNAL:
        shipment["delivery_revision"] = revised
    else:
        revised = {}
    note = str(body.get("note") or "").strip()[:400]
    if note:
        shipment["tenant_note"] = note

    try:
        # CLAIMED FIRST. Only a part nobody has recorded can be recorded, and only once.
        if not repo.put_if_absent(shipment):
            return error_response("That part of the order has already been marked shipped.",
                                  status_code=409, code="already_shipped")
    except RepositoryError as exc:
        return error_response(str(exc), code="shipment_not_saved")

    # One email per part, naming what is in it when the order has more than one part.
    notified = notify_buyer(
        parent, shipment, tenant_id,
        has_tracking=service_has_tracking(carrier, service),
        user_profiles_repo=user_profiles_repo, mailer_send=mailer_send,
        arrival_line=revised_sentence(revised), tenant_note=note,
        items=", ".join(dict.fromkeys(str(i.get("name") or "") for i in items if i.get("name")))
        if len(parts) > 1 else "")
    if notified.get("sent"):
        shipment["notified_at"] = now
    elif notified.get("error"):
        shipment["notify_error"] = str(notified["error"])[:300]
    shipment.update(_register_tracking(shipment, mode, secrets_client=secrets_client, now=now))

    saved = shipment
    try:
        # Onto the row just claimed, and only while it is still what was claimed.
        repo.put_if_status(shipment, allowed=("shipped",))
    except RepositoryError as exc:
        # The parcel IS recorded as shipped; only the notice outcome and the tracker were not added.
        print(f"[fulfilment] {shipment['shipment_id']} recorded, follow-up write failed: {exc}")

    return json_response({"shipment": saved, "notification": notified}, status_code=201)


def filter_orders(orders, params):
    """Filter by status, and by a search box that matches a person OR an order reference.

    The reference has to be searchable or removing the full id from the screen would leave a tenant
    holding a number they cannot look up.
    """
    status = str(params.get("status") or "").strip()
    needle = str(params.get("customer") or "").strip().lower()
    filtered = []
    for order in orders:
        order_customer = order.get("customer") or {}
        haystack = f"{order_customer.get('name', '')} {order_customer.get('email', '')}".lower()
        order_status = order.get("payment_status") or order.get("status")
        if status and order_status != status:
            continue
        if needle and needle not in haystack and not matches_reference(order, needle):
            continue
        filtered.append(order)
    return filtered


def export_orders(event, repository, mode, *, products_repo=None, shipments_repo=None,
                  shipping_config_repo=None):
    """The same list the screen shows, as CSV.

    Built from the same joined data rather than from what the browser happens to be holding, so an export
    says the same thing as the screen -- including the fulfilment columns, which is most of why a tenant
    exports at all.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    params = query_params(event)
    everything = repository.list_for_tenant(tenant_id)
    _stamp_references(everything)
    orders = filter_orders(everything, params)
    orders.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
    context = fulfilment_context(tenant_id, mode, products_repo, shipments_repo, shipping_config_repo)
    states = fulfilment_states(everything, context)
    for order in orders:
        order["fulfilment"] = states(order)
        order["delivery"] = delivery_status(order)
    stamp = time.strftime("%Y-%m-%d", time.gmtime())
    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "text/csv; charset=utf-8",
            "Content-Disposition": f'attachment; filename="orders-{stamp}.csv"',
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,Authorization,X-Tenant-Id,X-Client-Id,X-Environment,X-Stripe-Mode",
            "Access-Control-Allow-Methods": "OPTIONS,GET,POST,PUT,PATCH,DELETE",
        },
        "body": orders_csv(orders),
    }


def _stamp_references(orders) -> None:
    """Give every order its short reference, computed across the WHOLE set.

    Across the whole set rather than per order, because uniqueness is a property of the set: two orders
    that would share a prefix both get a longer one. Done before filtering, so a search result shows the
    same reference the full list did.
    """
    mapping = short_refs([str(o.get("order_id") or "") for o in orders])
    for order in orders:
        reference = mapping.get(str(order.get("order_id") or ""))
        if reference:
            order["short_ref"] = reference


def _is_refund_path(event) -> bool:
    """`resource` is the TEMPLATE for a parameterised route, so match on its tail either way.

    Reading the ACTUAL path would work here too, but `resource` is what API Gateway sends and the refunds
    handler was broken for three months by assuming otherwise (`/refunds/{id}/{action}` arrives with the
    literal "{action}"). Checking both is the honest version.
    """
    path = str((event or {}).get("resource") or (event or {}).get("path") or "")
    return path.rstrip("/").endswith("/refund")


def refund_order(event, repository, order_id, mode, *, now_fn=None, products_repo=None,
                 requests_repo=None, refunds_repo=None, stripe_repo=None, secret_cipher=None,
                 caller=None, credentials_fn=None):
    """Refund an order the TENANT chose to refund, from the Orders screen.

    Until now the only route to a refund was the customer finding their purchase-management page and
    asking, which the tenant then approved. That is the wrong default: most customers email or phone,
    and the tenant had no way to act on it without talking them through finding a link.

    **It creates a REQUEST and executes it, rather than calling Stripe directly.** The request is the
    audit trail -- the Refunds screen, the ledger entry, the reconciliation and the notification all hang
    off it -- and a second path to the money that skipped it would leave refunds that no report could
    see. `initiated_by` is what distinguishes this from the customer's ask.

    **It is born approved.** The approve step exists to decide a CLAIM, and a tenant clicking "Issue
    refund" on their own order has decided. Routing it through `new` would make them answer their own
    request on another screen.

    **The return gate does not apply.** `can_release_refund` holds money back until goods come back; the
    person it protects is the tenant, and they are the one asking. Forcing them to mark a return received
    before refunding their own customer would be the software arguing with its owner.
    """
    from handlers.refunds import _approve, _execute
    from stripe_link.stripe_client import stripe_request
    from stripe_link.stripe_platform_secrets import checkout_credentials
    from stripe_link.domain.purchase_lookup import refund_request_doc
    from stripe_link.ids import generate_id
    from stripe_link.repositories.documents import (refund_requests_repository, refunds_repository,
                                                    stripe_keys_repository)

    now = int((now_fn or time.time)())
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")

    try:
        order = repository.get(tenant_id, order_id)
    except RepositoryError as exc:
        return error_response(str(exc), code="repository_error")
    if not order:
        return error_response("Order not found.", status_code=404, code="not_found")

    body = parse_json_body(event) if (event or {}).get("body") else {}
    request = refund_request_doc({**order, "tenant_id": tenant_id},
                                 reason=str((body or {}).get("reason") or "Refunded by the seller"),
                                 now=now, request_id=f"rr_{generate_id()}")
    request["initiated_by"] = "tenant"

    requests_repo = requests_repo or refund_requests_repository()
    try:
        requests_repo.put(request)
    except RepositoryError as exc:
        return error_response(str(exc), code="repository_error")

    # THE SAME RULEBOOK AS THE REFUNDS SCREEN, by calling the same function. `_approve` decides whether
    # these goods have to come back and records the policy as it stands right now, landing the request at
    # `approved` or at `return_pending`.
    #
    # Skipping it and forcing `approved` was the first version of this, and it was wrong for a physical
    # order: it would have put the money back while the goods were still with the buyer, removing a
    # protection that exists for the SELLER. A download has nothing to return, so for that case the two
    # steps collapse to one click, which is what this screen is for.
    _approve(requests_repo, request, tenant_id, {}, now,
             orders_repo=repository, products_repo=products_repo, mode=mode)

    if str(request.get("status") or "") != "approved":
        # Approved, but the money waits. Say so plainly and leave the release on the Refunds screen,
        # which is where marking a return received already lives.
        return json_response({
            "refund_request": request,
            "refund": {"status": "awaiting_return"},
            "message": "Refund approved. These items must come back before the money goes out — "
                       "mark the return received on the Refunds screen to release it.",
        })

    return _execute(
        request, tenant_id, now,
        requests_repo=requests_repo,
        orders_repo=repository,
        refunds_repo=refunds_repo or refunds_repository(mode=mode),
        stripe_repo=stripe_repo or stripe_keys_repository(),
        secret_cipher=secret_cipher if secret_cipher is not None else KmsSecretCipher(),
        caller=caller or stripe_request,
        credentials_fn=credentials_fn or checkout_credentials,
    )


def _is_validate_path(event) -> bool:
    path = str((event or {}).get("resource") or (event or {}).get("path") or "")
    return path.rstrip("/").endswith("/validate-addresses")


# One request, a bounded batch. Each address is a provider call, so this is the number the screen can ask
# for without turning a page load into a minute of waiting.
VALIDATION_BATCH = 20


def validate_addresses(event, repository, mode, *, shipping_config_repo=None, secret_cipher=None,
                       now_fn=lambda: int(time.time())):
    """Ask the carrier whether these addresses are deliverable, and write the answers down.

    Batched and bounded on purpose. Validating on every render would be one network call per row per
    load; validating one row per request would be twenty requests for a page of twenty. This is one
    request that checks the orders which have no current verdict, and stops.

    An order already known undeliverable is NOT re-checked -- the tenant has to fix the address, and
    asking the carrier the same question again costs money and changes nothing.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")

    config = (shipping_config_repo or shipping_config_repository()).get(tenant_id) or {}
    # The carrier key lives in a per-mode slot now (domain/shipping_keys.py). This path opens a
    # credential, so it has to resolve one -- reading the flat field alone stopped finding it.
    config = resolve_for_mode(config, tenant_id, resolve_stripe_mode(event),
                              secret_cipher if secret_cipher is not None else KmsSecretCipher())
    provider_config = dict(config.get("provider") or {})
    name = str(provider_config.get("name") or "")
    if not name:
        return error_response("Set up a shipping provider before checking addresses.",
                              code="no_provider")

    orders = [o for o in repository.list_for_tenant(tenant_id) if needs_check(o)][:VALIDATION_BATCH]
    if not orders:
        return json_response({"checked": 0, "orders": []})

    secret_ref = str(provider_config.get("api_key_ref") or "")
    try:
        cipher = secret_cipher if secret_cipher is not None else KmsSecretCipher()
        api_key = cipher.decrypt(
            secret_ref, tenant_id=tenant_id, mode=SECRET_MODE, field=SECRET_FIELD,
        ) if secret_ref else ""
        provider = provider_for(name, api_key)
    except ProviderError as exc:
        return error_response(str(exc), status_code=502, code="provider_error")

    now = int(now_fn())
    checked = []
    for order in orders:
        address = order.get("shipping_address") or {}
        try:
            result = provider.validate_address(address)
        except ProviderError as exc:
            # UNKNOWN, never undeliverable: a provider outage must not turn a tenant's whole list
            # unshippable.
            result = {"valid": None, "messages": [str(exc)[:200]]}
        except Exception:  # noqa: BLE001 - one bad address must not stop the batch
            result = {"valid": None, "messages": []}
        order["address_validation"] = record_validation(address, result, now=now)
        try:
            repository.put(order)
        except RepositoryError:
            pass
        checked.append({"order_id": order.get("order_id"),
                        "address_validation": order["address_validation"],
                        "suggestion": suggested_correction(order)})

    # A count per verdict, so the screen can say what happened rather than just vanishing.
    tally: dict[str, int] = {}
    for entry in checked:
        key = str(entry["address_validation"].get("status") or "unknown")
        tally[key] = tally.get(key, 0) + 1
    return json_response({
        "checked": len(checked),
        "summary": tally,
        "suggestions": sum(1 for entry in checked if entry["suggestion"]),
        "orders": checked,
    })
