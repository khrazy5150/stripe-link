"""Ask Junior Bay's CDN whether a recording is there (plans/WEBINAR_SALES.md §25.13).

One bounded request: the first kilobyte, four seconds, no redirect followed, and only to a host on the
allowlist in `domain/recording_check.py`. The recording is never downloaded. Anything that is not our
CDN is refused before a socket is opened; the caller is expected not to ask (`is_platform_recording`),
and this refuses anyway.
"""
from __future__ import annotations

from typing import Any
from urllib import error, request

from stripe_link.domain.recording_check import (
    MISSING, PROBE_BYTES, PROBE_TIMEOUT_SECONDS, UNAVAILABLE, is_platform_recording, judge,
)


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any):  # noqa: D102 - returning None refuses the redirect
        return None


def _open(req: request.Request, timeout: float):
    return request.build_opener(_NoRedirect).open(req, timeout=timeout)  # noqa: S310 - allowlisted https host


def probe_recording(url: str, *, opener: Any = None, timeout: float = PROBE_TIMEOUT_SECONDS) -> str:
    """One of `recording_check.STATES` for a recording on the platform's CDN. Raises ValueError for any
    other address: this function does not fetch what a tenant typed."""
    if not is_platform_recording(url):
        raise ValueError("Only a recording on the platform's CDN is checked.")
    req = request.Request(str(url).strip(), method="GET",
                          headers={"Range": f"bytes=0-{PROBE_BYTES - 1}", "User-Agent": "juniorbay-readiness"})
    try:
        with (opener or _open)(req, timeout) as response:
            status = int(getattr(response, "status", 0) or response.getcode())
            content_type = str(response.headers.get("Content-Type") or "")
            response.read(PROBE_BYTES)          # never more, whatever the server chose to send
    except error.HTTPError as exc:
        return judge(exc.code)
    except (error.URLError, TimeoutError, OSError):
        return UNAVAILABLE
    if getattr(response, "url", None) and not is_platform_recording(response.url):
        return MISSING
    return judge(status, content_type)
