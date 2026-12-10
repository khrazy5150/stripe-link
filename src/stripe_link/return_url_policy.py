"""Assemble the hosts a tenant's checkout may return the buyer to, and apply `domain/return_urls`.

Shared by every public checkout endpoint (`/checkout`, `/cart/checkout`, booking, the post-purchase Checkout
fallback). The hosts are:
  - the API host this request arrived on: post-purchase funnel navigation (`/pages/{id}/post-checkout/next`)
    lives there. Read from `requestContext.domainName`, which API Gateway sets, not from a header;
  - the platform's own serving hosts: the pages CDN (artifact URLs), the preview CDN, the creator apex and
    the test-page viewer;
  - every Site the tenant owns, in either Stripe mode: its platform hostname and its verified custom domain.

A refusal is logged with the host and the reason, never the full URL. A legitimate host this list misses then
shows up in the logs as a named refusal, instead of passing as ordinary traffic.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from stripe_link.domain import return_urls
from stripe_link.domain.connect_sync import site_domain_verified

logger = logging.getLogger(__name__)

_PLATFORM_HOST_VARS = ("PAGES_DISTRIBUTION_DOMAIN", "PREVIEW_DISTRIBUTION_DOMAIN", "CREATOR_HOSTING_DOMAIN",
                       "TEST_SERVE_DOMAIN")


def _request_host(event: dict[str, Any] | None) -> str:
    return str(((event or {}).get("requestContext") or {}).get("domainName") or "").strip().lower()


def _tenant_sites(tenant_id: str, sites_repos: list[Any] | None) -> list[dict[str, Any]]:
    if sites_repos is None:
        if not os.environ.get("SITES_TABLE"):
            return []
        from stripe_link.repositories.documents import sites_repository

        sites_repos = [sites_repository(mode=mode) for mode in ("test", "live")]
    sites: list[dict[str, Any]] = []
    for repo in sites_repos:
        try:
            sites.extend(repo.list_for_tenant(tenant_id) or [])
        except Exception:  # noqa: BLE001 - an unreadable Site list narrows the set; it never widens it
            logger.warning("return-url policy: sites unreadable for %s", tenant_id, exc_info=True)
    return sites


def allowed_hosts(event: dict[str, Any] | None, tenant_id: str, *, sites_repos: list[Any] | None = None,
                  environ: dict[str, str] | None = None) -> set[str]:
    env = os.environ if environ is None else environ
    hosts = {_request_host(event)} | {str(env.get(name) or "") for name in _PLATFORM_HOST_VARS}
    for site in _tenant_sites(tenant_id, sites_repos):
        hosts |= return_urls.site_hosts(site, domain_verified=site_domain_verified(site))
    return return_urls.normalize_hosts(hosts)


def refuse_return_urls(event: dict[str, Any] | None, tenant_id: str, *, success_url: Any, cancel_url: Any,
                       endpoint: str, sites_repos: list[Any] | None = None,
                       environ: dict[str, str] | None = None) -> str:
    """"" when both return URLs are acceptable; otherwise the field and reason, e.g. "cancel_url:host_not_allowed"."""
    hosts = None
    for field, url in (("success_url", success_url), ("cancel_url", cancel_url)):
        if hosts is None:
            hosts = allowed_hosts(event, tenant_id, sites_repos=sites_repos, environ=environ)
        reason = return_urls.refusal(url, hosts)
        if reason:
            print(json.dumps({"return_url_refused": {
                "endpoint": endpoint, "tenant_id": tenant_id, "field": field, "reason": reason,
                "host": return_urls.host_of(url)}}))
            return f"{field}:{reason}"
    return ""


REFUSAL_MESSAGE = "This checkout link points somewhere it cannot return to. Please start again from the product page."
