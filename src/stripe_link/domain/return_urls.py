"""Where a checkout may send the buyer afterwards (plans/TODO.md, HIGH security item found 2026-12-10).

Every checkout endpoint takes `success_url` and `cancel_url` from the request, because the published page is
what knows its own address and its funnel's next step. Until this existed nothing checked them, so a link
could send a buyer through a real merchant's real checkout and on to any site at all.

The rule: an `https` URL whose host is one of the hosts this tenant's pages are legitimately served from.
The caller assembles that set (`allowed_hosts`), because it needs the tenant's Sites and the platform's
configuration; this module decides from it and does no I/O.

SHARED HOSTS ARE NOT TENANT HOSTS (2026-12-10). The pages CDN, the preview CDN, the creator apex, the API
and the test-page viewer serve EVERY tenant, so on those the host proves nothing: tenant B's page is one path
away from tenant A's. There the PATH must name something the tenant owns (`path_claim`), and the caller
verifies the claim against our records. A path that names nothing is refused.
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
    """The hosts that are one Site's own: its platform hostname (and any it was renamed from), and its custom
    domain once verified.

    `www.` and the bare domain are both accepted for a custom domain. A buyer's browser reports whichever it
    loaded, and one of the two normally redirects to the other.
    """
    hosting = (site or {}).get("hosting") or {}
    hosts: set[str] = set()
    platform = str(hosting.get("platform_hostname") or "").strip().lower()
    if platform:
        hosts.add(platform)
    # A hostname the Site moved FROM stays reserved to it for good and redirects to the current one
    # (custom_domains.note_renames), so a buyer whose tab predates the rename still returns somewhere that
    # is this tenant's. Measured 2026-12-10: paid test sessions that month still named one.
    for retired in hosting.get("retired_hostnames") or []:
        if str(retired or "").strip():
            hosts.add(str(retired).strip().lower())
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


# ---- shared hosts: what a path claims ---------------------------------------------------------------------

HOST_PAGES_CDN = "pages_cdn"      # /[test/]{page_id}[__step][/view]/index.html
HOST_PREVIEW_CDN = "preview_cdn"  # /preview/[test/]{tenant_id}/{page_id}/...
HOST_CREATOR = "creator"          # /{username}[/...]
HOST_API = "api"                  # /pages/{page_id}/..., and the test viewer's /published|preview/{code}

CLAIM_PAGE = "page"        # a page id; the tenant must own that page
CLAIM_TENANT = "tenant"    # a tenant id; it must be this tenant's
CLAIM_CREATOR = "creator"  # a creator username; one of this tenant's Sites must serve under it
CLAIM_ROUTE = "route"      # a test-viewer short code; the tenant must own that route


def path_claim(kind: str, url: Any) -> tuple[str, str] | None:
    """What a URL on a shared host claims to be: `(claim, value)`, or None when it names nothing ownable.

    Strict about the path, because a browser normalizes what we would otherwise read literally:
    `/page_mine/../page_theirs/` is THEIR page by the time it loads. So a dot segment, an empty segment, a
    backslash or any percent-encoding is no claim at all. Every legitimate path here is made of plain ids.
    """
    try:
        path = urlsplit(str(url or "").strip()).path
    except ValueError:
        return None
    if "%" in path or "\\" in path:
        return None
    segments = path.strip("/").split("/") if path.strip("/") else []
    if any(seg in ("", ".", "..") for seg in segments):
        return None
    if kind == HOST_PAGES_CDN:
        if segments[:1] == ["test"]:
            segments = segments[1:]
        # A funnel step's artifact is `{page_id}__{step}`; it belongs to whoever owns the page.
        return (CLAIM_PAGE, segments[0].split("__")[0]) if segments and segments[0].split("__")[0] else None
    if kind == HOST_PREVIEW_CDN:
        if segments[:1] != ["preview"]:
            return None
        segments = segments[2:] if segments[1:2] == ["test"] else segments[1:]
        return (CLAIM_TENANT, segments[0]) if segments else None
    if kind == HOST_CREATOR:
        return (CLAIM_CREATOR, segments[0].lower()) if segments else None
    if kind == HOST_API:
        if segments[:1] == ["pages"] and len(segments) >= 3:
            return CLAIM_PAGE, segments[1]
        if segments[:1] in (["published"], ["preview"]) and len(segments) >= 2:
            return CLAIM_ROUTE, segments[1]
    return None


def path_mode(kind: str, url: Any) -> str:
    """The Stripe mode a CDN path states, for the two shared hosts whose paths carry it: `/test/...` on the
    pages CDN and `/preview/test/...` on the preview CDN are test, anything else there is live. "" for a
    host kind whose path says nothing about the mode, and for a path that is no claim at all."""
    if kind not in (HOST_PAGES_CDN, HOST_PREVIEW_CDN) or path_claim(kind, url) is None:
        return ""
    segments = urlsplit(str(url or "").strip()).path.strip("/").split("/")
    marker = segments[0] if kind == HOST_PAGES_CDN else (segments[1] if len(segments) > 1 else "")
    return "test" if marker == "test" else "live"
