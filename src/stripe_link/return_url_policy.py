"""Decide where a tenant's checkout may return the buyer, applying `domain/return_urls`.

Shared by every public checkout endpoint (`/checkout`, `/cart/checkout`, booking, the post-purchase Checkout
fallback). Two kinds of host:

  - THE TENANT'S OWN (`allowed_hosts`): every Site the tenant owns, in either Stripe mode -- its platform
    hostname and its verified custom domain. Any path there is theirs.
  - SHARED (`shared_hosts`): the pages CDN, the preview CDN, the creator apex, the test-page viewer and the
    API this request arrived on (post-purchase navigation lives there). They serve every tenant, so the host
    proves nothing and the PATH must name something this tenant owns -- one of its pages, its preview
    folder, its creator username or its test-viewer route -- checked against our records (`_owns`).

The API host is `requestContext.domainName`, which API Gateway sets from the domain it routed the request by.
It is never read from `Host`, `X-Forwarded-Host` or any other header a client can send.

A refusal is logged with the host and the reason, never the full URL. A legitimate host this misses then shows
up in the logs as a named refusal, instead of passing as ordinary traffic.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from stripe_link.domain import return_urls
from stripe_link.domain.connect_sync import site_domain_verified

logger = logging.getLogger(__name__)

_SHARED_HOST_VARS = (("PAGES_DISTRIBUTION_DOMAIN", return_urls.HOST_PAGES_CDN),
                     ("PREVIEW_DISTRIBUTION_DOMAIN", return_urls.HOST_PREVIEW_CDN),
                     ("CREATOR_HOSTING_DOMAIN", return_urls.HOST_CREATOR),
                     ("TEST_SERVE_DOMAIN", return_urls.HOST_API))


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


def shared_hosts(event: dict[str, Any] | None, *, environ: dict[str, str] | None = None) -> dict[str, set[str]]:
    """`{host: {kinds}}` for the hosts every tenant is served from. A path there must be the tenant's own."""
    env = os.environ if environ is None else environ
    out: dict[str, set[str]] = {}
    for host, kind in [(_request_host(event), return_urls.HOST_API),
                       *((str(env.get(name) or ""), kind) for name, kind in _SHARED_HOST_VARS)]:
        for normal in return_urls.normalize_hosts([host]):
            out.setdefault(normal, set()).add(kind)
    return out


def allowed_hosts(event: dict[str, Any] | None, tenant_id: str, *, sites_repos: list[Any] | None = None,
                  environ: dict[str, str] | None = None, sites: list[dict[str, Any]] | None = None) -> set[str]:
    """The hosts that are this tenant's alone. A shared host is never one of them, whatever a Site says."""
    hosts: set[str] = set()
    for site in (_tenant_sites(tenant_id, sites_repos) if sites is None else sites):
        hosts |= return_urls.site_hosts(site, domain_verified=site_domain_verified(site))
    return return_urls.normalize_hosts(hosts) - set(shared_hosts(event, environ=environ))


def _owns(tenant_id: str, claim: tuple[str, str], sites: list[dict[str, Any]], *,
          pages_repos: list[Any] | None, routes_repo: Any | None) -> bool:
    """Whether what the path names belongs to this tenant. Unreadable records refuse; they never admit."""
    kind, value = claim
    try:
        if kind == return_urls.CLAIM_TENANT:
            return bool(value) and value == tenant_id
        if kind == return_urls.CLAIM_CREATOR:
            from stripe_link.domain.custom_domains import creator_username

            # Current handles, and retired ones: a retired username is never released to anyone else.
            names = {creator_username(site) for site in sites}
            for site in sites:
                names |= {str(h).strip().lower() for h in (site.get("hosting") or {}).get("retired_usernames") or []}
            return value in names - {""}
        if kind == return_urls.CLAIM_PAGE:
            if pages_repos is None:
                from stripe_link.repositories.documents import pages_repository

                pages_repos = [pages_repository(mode=mode) for mode in ("test", "live")]
            # Keyed by tenant: another tenant's page id is simply not found.
            return any(repo.get(tenant_id, value) for repo in pages_repos)
        if kind == return_urls.CLAIM_ROUTE:
            if routes_repo is None:
                from stripe_link.repositories.documents import routes_repository

                routes_repo = routes_repository()
            return bool(routes_repo.get(tenant_id, value))
    except Exception:  # noqa: BLE001 - fail closed: a return URL we cannot attribute is not handed to Stripe
        logger.warning("return-url policy: could not verify %s for %s", kind, tenant_id, exc_info=True)
    return False


def refuse_return_urls(event: dict[str, Any] | None, tenant_id: str, *, success_url: Any, cancel_url: Any,
                       endpoint: str, sites_repos: list[Any] | None = None,
                       environ: dict[str, str] | None = None, pages_repos: list[Any] | None = None,
                       routes_repo: Any | None = None) -> str:
    """"" when both return URLs are acceptable; otherwise the field and reason, e.g. "cancel_url:host_not_allowed"."""
    sites = _tenant_sites(tenant_id, sites_repos)
    owned = allowed_hosts(event, tenant_id, sites_repos=sites_repos, environ=environ, sites=sites)
    shared = shared_hosts(event, environ=environ)
    verified: dict[tuple[str, str], bool] = {}
    for field, url in (("success_url", success_url), ("cancel_url", cancel_url)):
        host = return_urls.host_of(url)
        reason = return_urls.refusal(url, owned | set(shared))
        if not reason and host not in owned:
            # A shared host: the path must name something this tenant owns.
            claims = [claim for claim in (return_urls.path_claim(kind, url) for kind in sorted(shared[host])) if claim]
            for claim in claims:
                if claim not in verified:
                    verified[claim] = _owns(tenant_id, claim, sites, pages_repos=pages_repos, routes_repo=routes_repo)
            if not any(verified[claim] for claim in claims):
                reason = "path_not_owned"
        if reason:
            print(json.dumps({"return_url_refused": {
                "endpoint": endpoint, "tenant_id": tenant_id, "field": field, "reason": reason, "host": host}}))
            return f"{field}:{reason}"
    return ""


REFUSAL_MESSAGE = "This checkout link points somewhere it cannot return to. Please start again from the product page."
