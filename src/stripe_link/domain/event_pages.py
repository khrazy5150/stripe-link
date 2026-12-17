"""The published pages that show a scheduled event, and re-rendering them when the event changes.

A page is a pre-rendered artifact. What it says about its event -- the sittings on offer, the recording
that plays, the join link -- is read ONCE, at publish, and baked in (plans/AUTO_WEBINAR.md §1). Nothing
re-read it afterwards. So a tenant who uploaded their recording after publishing the registration page
kept a page that told every visitor "the host has not posted the link yet", and a tenant who added a
sitting kept a page that did not offer it, until they happened to re-save the page itself (found on a
real event, 2026-12-14). The Events screen gives no hint that a second save somewhere else is needed,
and it should not have to.

The page does not name its event. The chain is page -> offer -> product -> `lead_capture.event_id`, so
finding the pages means walking it backwards. All three are mode-scoped and the event is not, so the
walk is done once per mode: the same event is on the tenant's test page and their live one.

Same shape as the Collection cascade in `handlers/collections.py`, and it terminates for the same
reason: re-putting a page fires the publish stream, and nothing on the publish path writes an event.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable

from .funnels import offer_product_ids

logger = logging.getLogger(__name__)

MODES = ("test", "live")


def pages_showing_event(tenant_id: str, event_id: str, *, products_repo: Any, offers_repo: Any,
                        pages_repo: Any) -> list[str]:
    """PUBLISHED page ids whose offer carries a product that registers for this event.

    Drafts are skipped: a draft has no artifact to go stale and reads the event fresh when it publishes.
    """
    event_id = str(event_id or "").strip()
    if not tenant_id or not event_id:
        return []
    product_ids = {
        str(product.get("product_id") or "")
        for product in products_repo.list_for_tenant(tenant_id)
        if str(((product or {}).get("lead_capture") or {}).get("event_id") or "") == event_id
    }
    product_ids.discard("")
    if not product_ids:
        return []
    offer_ids = {
        str(offer.get("offer_id") or "")
        for offer in offers_repo.list_for_tenant(tenant_id)
        if product_ids.intersection(offer_product_ids(offer))
    }
    offer_ids.discard("")
    if not offer_ids:
        return []
    return [
        str(page.get("page_id") or "")
        for page in pages_repo.list_for_tenant(tenant_id)
        if str(page.get("offer_id") or "") in offer_ids
        and str(page.get("status") or "") == "published"
        and str(page.get("page_id") or "")
    ]


def _production_repositories(mode: str) -> tuple[Any, Any, Any]:
    from ..repositories.documents import offers_repository, pages_repository, products_repository

    return products_repository(mode=mode), offers_repository(mode=mode), pages_repository(mode=mode)


def republish_pages_for_event(tenant_id: str, event_id: str, *,
                              repositories_for: Callable[[str], tuple[Any, Any, Any]] | None = None,
                              now: int | None = None) -> list[str]:
    """Re-render every published page showing this event, in both modes. Returns `mode:page_id` for each.

    BEST-EFFORT, PER MODE AND PER PAGE. The event is already saved; a page that fails to re-render must
    not turn the tenant's save into an error they cannot act on, and must not stop the others.
    """
    repositories_for = repositories_for or _production_repositories
    stamp = int(now if now is not None else time.time())
    republished: list[str] = []
    for mode in MODES:
        try:
            products_repo, offers_repo, pages_repo = repositories_for(mode)
            page_ids = pages_showing_event(tenant_id, event_id, products_repo=products_repo,
                                           offers_repo=offers_repo, pages_repo=pages_repo)
        except Exception:  # noqa: BLE001 - the save stands; finding its readers is the best-effort half
            logger.exception("events: could not find %s pages showing %s", mode, event_id)
            continue
        for page_id in page_ids:
            try:
                page = pages_repo.get(tenant_id, page_id)
                if page:
                    page["updated_at"] = stamp
                    pages_repo.put(page)   # a MODIFY fires page_publish, which re-renders the artifact
                    republished.append(f"{mode}:{page_id}")
            except Exception:  # noqa: BLE001
                logger.exception("events: re-publish of %s page %s after %s changed failed",
                                 mode, page_id, event_id)
    return republished


def renew_horizon(event: Any, *, now: int, **_kwargs: Any) -> list[str]:
    """Placeholder replaced below in this module's horizon section."""
    return []
