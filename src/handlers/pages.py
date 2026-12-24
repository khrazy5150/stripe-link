from decimal import Decimal

from stripe_link.common import error_response, json_response, parse_json_body, path_params, query_params, resolve_stripe_mode, tenant_id_from_event
from stripe_link.domain.documents import DocumentValidationError, validate_page_document
from stripe_link.entitlement_gate import require_capability
from stripe_link.ids import generate_short_url_code
import os

from stripe_link.domain.page_analytics import (attach_summaries, attribution_rows,
                                               summarize_by_source)
from stripe_link.domain.page_fields import (SERVER_OWNED_PAGE_FIELDS, carry_server_owned_fields,
                                            stored_server_owned_fields)
from stripe_link.domain.page_views import clicks_by_url
from stripe_link.repositories.page_views import page_views_repository
from stripe_link.repositories.documents import RepositoryError, orders_repository, pages_repository, sites_repository
from stripe_link.domain.sites import find_site_for_page


def handler(event, context, repository=None, tenant_repo=None, webinar_gate=None):
    repository = repository or pages_repository(mode=resolve_stripe_mode(event))
    method = (event or {}).get("httpMethod", "").upper()
    if method == "OPTIONS":
        return json_response({})
    if method == "POST":
        gate = require_capability(event, "landing_pages", tenant_repo)
        if gate is not None:
            return gate
        return create_page(event, repository, webinar_gate=webinar_gate)
    if method == "GET":
        page_id = path_params(event).get("page_id")
        if page_id:
            return get_page(event, repository, page_id)
        return list_pages(event, repository, mode=resolve_stripe_mode(event))
    if method == "DELETE":
        page_id = path_params(event).get("page_id")
        if not page_id:
            return error_response("page_id is required.", code="missing_page")
        return delete_page(event, repository, page_id)
    return error_response(f"Unsupported method '{method}'.", status_code=405, code="method_not_allowed")


# Fields the LISTING adds to each page and the table never holds. `attach_summaries` writes
# `analytics_summary` onto the very dicts it returns, and the page cards' status menu posts one of those
# dicts straight back to unpublish or archive it -- so the document arriving here carried a field the stored
# one could not have, every published page looked edited, and unpublishing was refused as a modification.
#
# Stripped on the way IN rather than patched into the comparison, because the comparison is not the only
# thing that would have been wrong: `repository.put` stores what it is given, so the alternative fix leaves
# derived analytics persisted inside the document they were derived from.
DERIVED_PAGE_FIELDS = {"analytics_summary"}


def strip_derived_fields(document: dict) -> dict:
    if not isinstance(document, dict):
        return document
    return {key: value for key, value in document.items() if key not in DERIVED_PAGE_FIELDS}


# How many times a save reads the stored page again when a server-owned field changed under it. Each
# reading is a complete save from what is stored at that moment, so this is not a retry of a failure: the
# Site save and a re-render request each change ONE attribute, once, and the next reading has it. Three is
# more than those two writers can use up between them; a page still changing after that is answered
# honestly rather than written over.
SAVE_READINGS = 3


def create_page(event, repository, webinar_gate=None):
    """Save a page as the browser sent it, except for the fields that are the server's
    (`domain.page_fields`, plans/WEBINAR_SALES.md §26.105 D).

    Those are taken from the STORED page before anything is checked, so the published-page rule compares
    like with like: a copy that lacks the page's Site link is still only a lifecycle change. And the write
    is conditional on them: a Site attaching, moving or detaching this page between the read and the
    write is not written over; the save is made again from what is stored now.
    """
    try:
        document = strip_derived_fields(parse_json_body(event))
        for _reading in range(SAVE_READINGS):
            # Each reading sets or removes every server-owned field from what is stored NOW, so nothing of
            # an earlier reading is left in the document.
            existing = existing_page_for_document(repository, document)
            carry_server_owned_fields(existing, document)
            assign_short_code(existing, document)
            validate_published_page_mutation(existing, document)
            validate_page_document(document)
            if _becomes_published(existing, document):
                refusal = (webinar_gate or webinar_publish_refusal)(document, repository, resolve_stripe_mode(event))
                if refusal:
                    return error_response(refusal["message"], status_code=409, code=refusal["code"],
                                          extra=refusal.get("extra"))
            if repository.put_if_fields_unchanged(document, fields=SERVER_OWNED_PAGE_FIELDS,
                                                  expected=stored_server_owned_fields(existing)):
                return json_response({"page": stamped_as_stored(repository, document)}, status_code=201)
        return error_response("This page was changed somewhere else while it was being saved. Nothing was "
                              "saved. Save again.", status_code=409, code="page_changed_elsewhere")
    except (DocumentValidationError, ValueError, RepositoryError) as exc:
        return error_response(str(exc), code="invalid_page")


def stamped_as_stored(repository, document: dict) -> dict:
    """The page as `repository.put` used to answer it: with the mode the repository stores it under."""
    mode = getattr(repository, "mode", None)
    return {**document, "stripe_mode": mode} if mode is not None else document


def _becomes_published(existing: dict | None, document: dict) -> bool:
    return (isinstance(document, dict) and document.get("status") == "published"
            and (existing or {}).get("status") != "published")


def webinar_publish_refusal(document: dict, pages_repo, mode: str, *, repositories=None,
                            recording_check=None) -> dict | None:
    """Why this page may not be PUBLISHED, when it shows a webinar made in the builder, or None
    (plans/WEBINAR_SALES.md §8.2, §9.2).

    Publishing a webinar is two writes in a fixed order: the event is made active, which is refused
    unless its readiness checklist passes, and only then is its page published. This is what stops the
    second write being made without the first from the Landing Pages screen: a page whose registration
    form leads to a DRAFT webinar is refused, and one whose webinar is active is held to the same
    checklist, in the mode being published.

    Only the transition to published is asked, and only of events that carry a `status` -- the ones the
    builder made. An event configured by hand in the Events editor has none and publishes as it always
    has; a page that is already published can still be edited when, say, its last session has passed.

    `repositories` is `{offers, products, events, sites}` for tests. With none given the real ones are
    built, and only where their tables are configured, which is everywhere this is deployed.
    """
    offer_id = str((document or {}).get("offer_id") or "")
    tenant_id = str((document or {}).get("tenant_id") or "")
    if not offer_id or not tenant_id:
        return None
    if repositories is None:
        if not all(os.environ.get(name) for name in ("OFFERS_TABLE", "PRODUCTS_TABLE", "EVENTS_TABLE")):
            return None
        from stripe_link.repositories.documents import events_repository, offers_repository, products_repository
        repositories = {"offers": offers_repository(mode=mode), "products": products_repository(mode=mode),
                        "events": events_repository(), "sites": sites_repository(mode=mode)}
    from stripe_link.domain.events import is_draft
    from stripe_link.domain.funnels import offer_product_ids
    from stripe_link.domain.webinar_readiness import refusal_text, webinar_readiness

    offer = repositories["offers"].get(tenant_id, offer_id)
    if not offer:
        return None
    event_ids = []
    for product_id in offer_product_ids(offer):
        product = repositories["products"].get(tenant_id, product_id) or {}
        event_id = str((product.get("lead_capture") or {}).get("event_id") or "")
        if event_id and event_id not in event_ids:
            event_ids.append(event_id)
    for event_id in event_ids:
        scheduled = repositories["events"].get(tenant_id, event_id)
        if not scheduled or "status" not in scheduled:
            continue
        if is_draft(scheduled):
            return {"code": "webinar_is_draft",
                    "message": f"\"{scheduled.get('title') or 'This webinar'}\" is still a draft. Publish it "
                               "from the webinar itself, in Events: that checks it is ready, then publishes "
                               "this page."}
        # The page as it is being saved stands in for its stored copy, so its own state is what is read.
        pages = [row for row in pages_repo.list_for_tenant(tenant_id)
                 if str(row.get("page_id") or "") != str(document.get("page_id") or "")] + [document]
        import time
        from stripe_link.repositories.recording_probe import probe_recording
        result = webinar_readiness(scheduled, products=repositories["products"].list_for_tenant(tenant_id),
                                   offers=repositories["offers"].list_for_tenant(tenant_id), pages=pages,
                                   sites=repositories["sites"].list_for_tenant(tenant_id), mode=mode,
                                   now=int(time.time()), recording_check=recording_check or probe_recording)
        if not result["ready"]:
            return {"code": "webinar_not_ready", "message": refusal_text(result), "extra": {"readiness": result}}
    return None


def assign_short_code(existing: dict | None, document: dict, code_fn=generate_short_url_code) -> None:
    """Give the page a stable snowflake short_code for its shareable test links, assigned the FIRST time it is
    SAVED (any status) and sticky across every later edit (plans/SALES_FUNNELS.md Phase B). The code keys both
    the {stage}-test.juniorbay.com viewer /preview/{code} (draft) and /published/{code} (published); the publish stream turns it
    into a code->page route. Assigning on save (not just publish) means a never-published draft already has a
    working preview link.

    Sticky, so re-publish / unpublish keep the same URL and lifecycle_only_change stays a no-op on it.
    """
    inherited = str((existing or {}).get("short_code") or "").strip()
    if inherited:
        # FORCED, not defaulted. A copy from the other mode arrives carrying the SOURCE's code, and
        # `setdefault` kept it: the destination's own link was replaced by its sibling's.
        document["short_code"] = inherited
        return
    # First save in THIS mode: always a code of its own, whatever the document arrived with. `existing`
    # is this mode's page, so "none" includes "this page exists in the other mode" -- which is exactly a
    # copy, and a copy that kept its source's code is how one link came to name two pages
    # (plans/WEBINAR_SALES.md §21.2). Snowflakes are unique by construction, so no registry check.
    document["short_code"] = code_fn()


def existing_page_for_document(repository, document: dict):
    tenant_id = str(document.get("tenant_id") or "").strip()
    page_id = str(document.get("page_id") or "").strip()
    if not tenant_id or not page_id:
        return None
    return repository.get(tenant_id, page_id)


def validate_published_page_mutation(existing: dict | None, incoming: dict) -> None:
    if not existing or existing.get("status") != "published":
        return
    incoming_status = incoming.get("status") or existing.get("status")
    if incoming_status in {"draft", "archived"} and lifecycle_only_change(existing, incoming):
        return
    raise DocumentValidationError("Published pages cannot be modified. Unpublish this page before editing.")


def lifecycle_only_change(existing: dict, incoming: dict) -> bool:
    # short_code is a system-assigned sticky field (the shareable-link id), not user content, so a
    # publish->draft flip that only differs by it still counts as lifecycle-only.
    ignored = {"status", "published_at", "archived_at", "updated_at", "short_code", "PK", "SK", "GSI1PK", "GSI1SK"}
    return comparable(strip_lifecycle_fields(existing, ignored)) == comparable(
        strip_lifecycle_fields(incoming, ignored)
    )


def comparable(value):
    """Normalise numbers so a document compares equal to itself across the storage round trip.

    `existing` comes back from DynamoDB, where every number is a Decimal; `incoming` is JSON straight from
    the browser, where every number is a float. Decimal('0.563') != 0.563 -- the float is really
    0.5629999999999999449, so the two never match -- while Decimal('0.5') == 0.5 does, because 0.5 is exact
    in binary. Compared raw, an UNCHANGED page therefore looks edited whenever it carries a fraction that
    is not a negative power of two, and unpublishing it is refused as a modification.

    Image crop rects are the first fractions to reach these documents (they only became storable once
    dynamo_safe started converting floats to Decimal at the repository boundary), which is why a page with
    a cropped image could not be unpublished while every other page could.
    """
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {key: comparable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [comparable(item) for item in value]
    return value


def strip_lifecycle_fields(document: dict, ignored: set[str]) -> dict:
    return {
        key: value
        for key, value in document.items()
        if key not in ignored
    }


def get_page(event, repository, page_id: str, views_repo=None, sites_repo=None, orders_repo=None):
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    page = repository.get(tenant_id, page_id)
    if not page:
        return error_response("Page not found.", status_code=404, code="not_found")
    # Per-link clicks, resolved to URLs here rather than in the dashboard (plans/SOCIAL_MEDIA_PAGES.md §11).
    # On the single-page read, not the listing: it is one query per page, and the listing would need one per
    # row. The Site is loaded because a social_links section may be INHERITING its profiles, and those links
    # are rendered and clicked like any other -- resolving only the page document would leave them out.
    # Best-effort throughout: numbers are decoration on a page, never the reason a tenant cannot open it.
    try:
        if os.environ.get("PAGE_VIEWS_TABLE"):
            site = None
            if os.environ.get("SITES_TABLE"):
                site = find_site_for_page(
                    sites_repo or sites_repository(mode=resolve_stripe_mode(event, {})), tenant_id, page_id)
            totals = (views_repo or page_views_repository()).link_totals_for_page(page_id)
            page = {**page, "link_clicks": clicks_by_url(page, totals, (site or {}).get("organization"))}
    except Exception as exc:  # noqa: BLE001
        print(f"link clicks unavailable for {page_id}: {type(exc).__name__}: {exc}")
    # WHO SENT THEM AND WHAT IT EARNED (plans/ATTENTION_PRIMITIVE.md §8, A2). Arrivals come from the
    # counters the beacon writes; conversions and revenue are the same fold over paid orders that the page
    # cards already use, keyed on the post instead of the page. Attached on the SINGLE-page read for
    # `link_clicks`' reason -- it is one counter query plus one orders read per page, and the listing
    # would need them per row.
    #
    # Best-effort, and ABSENT rather than empty when it fails: a page whose attribution could not be read
    # must not claim nobody ever came from anywhere.
    try:
        if os.environ.get("PAGE_VIEWS_TABLE"):
            mode = resolve_stripe_mode(event, {})
            arrivals = (views_repo or page_views_repository()).source_totals_for_page(page_id)
            orders = (orders_repo or orders_repository(mode=mode)).list_for_tenant(tenant_id)
            rows = attribution_rows(arrivals, summarize_by_source(orders, page_id))
            if rows:
                page = {**page, "attribution": rows}
    except Exception as exc:  # noqa: BLE001
        print(f"attribution unavailable for {page_id}: {type(exc).__name__}: {exc}")
    return json_response({"page": page})


def list_pages(event, repository, orders_repo=None, views_repo=None, mode="test"):
    tenant_id = str(query_params(event).get("tenant_id") or "").strip() or tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    pages = repository.list_for_tenant(tenant_id)
    # Conversions and revenue are DERIVED from paid orders, not counted -- the same fold the A/B results
    # use. `analytics_summary` has been read by the page cards since they were built and written by
    # nothing, so every card showed zeros. Best-effort: a listing must not fail because orders are
    # unreadable, and pages without numbers are exactly what the cards showed before.
    try:
        orders = (orders_repo or orders_repository(mode=mode)).list_for_tenant(tenant_id)
        views = {}
        if os.environ.get("PAGE_VIEWS_TABLE"):
            views = (views_repo or page_views_repository()).totals_for_pages(
                [str(p.get("page_id") or "") for p in pages if p.get("page_id")])
        attach_summaries(pages, orders, views)
    except Exception as exc:  # noqa: BLE001 - analytics are decoration on a listing, never its failure mode
        # Logged, not swallowed silently. A missing IAM grant fails exactly like "this tenant has no
        # orders", and an invisible AccessDenied is how the favicon bug survived a deploy.
        print(f"page analytics unavailable for {tenant_id}: {type(exc).__name__}: {exc}")
    return json_response({"pages": pages})


def delete_page(event, repository, page_id: str):
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    page = repository.get(tenant_id, page_id)
    if not page:
        return error_response("Page not found.", status_code=404, code="not_found")
    if page.get("status") == "published":
        return error_response(
            "Published pages must be archived before deletion.",
            status_code=409,
            code="published_page_requires_archive",
        )
    deleted = repository.delete(tenant_id, page_id)
    return json_response({"deleted": True, "page": deleted})
