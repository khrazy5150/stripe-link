"""Where a checkout may send the buyer afterwards (plans/TODO.md, HIGH security item found 2026-12-10).

Every checkout endpoint takes `success_url` and `cancel_url` from the request, because the published page is
what knows its own address and its funnel's next step. Until this existed nothing checked them, so a link
could send a buyer through a real merchant's real checkout and on to any site at all.

The rule: an `https` URL whose host is one of the hosts this tenant's pages are legitimately served from.
The caller assembles that set (`allowed_hosts`), because it needs the tenant's Sites and the platform's
configuration; this module decides from it and does no I/O.
"""
from __future__ import annotations

from typing import Any, Iterable
from urllib.parse import urlsplit

MAX_URL_LENGTH = 2000  # what Stripe accepts comfortably; the post-purchase fallback already used it


def host_of(url: Any) -> str:
    """The URL's host, lowercased, or "" when it has none. A port or user-info makes it unusable here."""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return ""
    if parts.username or parts.password or parts.port:
        return ""
    return (parts.hostname or "").lower().rstrip(".")


def site_hosts(site: dict[str, Any] | None, *, domain_verified: bool) -> set[str]:
    """The hosts one Site serves pages on: its platform hostname, and its custom domain once verified.

    `www.` and the bare domain are both accepted for a custom domain. A buyer's browser reports whichever it
    loaded, and one of the two normally redirects to the other.
    """
    hosting = (site or {}).get("hosting") or {}
    hosts: set[str] = set()
    platform = str(hosting.get("platform_hostname") or "").strip().lower()
    if platform:
        hosts.add(platform)
    custom = str(hosting.get("custom_domain") or "").strip().lower().rstrip(".")
    if custom and domain_verified:
        bare = custom[4:] if custom.startswith("www.") else custom
        hosts.update({bare, f"www.{bare}"})
    return hosts


def normalize_hosts(hosts: Iterable[Any]) -> set[str]:
    return {str(h or "").strip().lower().rstrip(".") for h in hosts if str(h or "").strip()}


def refusal(url: Any, allowed_hosts: Iterable[str]) -> str:
    """Why this return URL is refused, or "" when it is acceptable."""
    text = str(url or "").strip()
    if not text:
        return "missing"
    if len(text) > MAX_URL_LENGTH:
        return "too_long"
    if not text.lower().startswith("https://"):
        return "not_https"
    host = host_of(text)
    if not host:
        return "no_host"
    if host not in normalize_hosts(allowed_hosts):
        return "host_not_allowed"
    return ""
