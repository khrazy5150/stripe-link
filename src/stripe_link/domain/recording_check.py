"""Is a webinar's recording where its event says it is (plans/WEBINAR_SALES.md §25.13).

The rules, with no network in them: which addresses the platform may check at all, and what an answer
means. The request itself is `repositories/recording_probe.py`.

Only a recording on Junior Bay's own CDN is ever checked from the server. A tenant may also link a
recording that lives somewhere else, and the server does NOT fetch that: a request to an address a
tenant typed is a request the tenant aims (at a private address, at somebody else's server). Such a
recording is published with a warning that the platform has not checked it.

Four answers, and the difference between the last two matters to the person reading the checklist:

  OK           the address answers with video.
  MISSING      it is not there (403/404/410, or it has moved). Still being processed, or removed.
               Permanent until somebody does something.
  NOT_VIDEO    something answers, and it is not a video.
  UNAVAILABLE  the check itself got no usable answer (timeout, 5xx, throttled). TEMPORARY: nothing is
               known about the recording, and asking again is the fix.
"""
from __future__ import annotations

from typing import Any, Callable
from urllib.parse import urlsplit

OK = "ok"
MISSING = "missing"
NOT_VIDEO = "not_video"
UNAVAILABLE = "unavailable"
STATES = (OK, MISSING, NOT_VIDEO, UNAVAILABLE)
TEMPORARY = (UNAVAILABLE,)

# The CDN the image service publishes to, by both of its names (docs/EXTERNAL_SERVICES.md). An exact
# list on purpose: not a suffix match, not a configured value, nothing a document can widen.
PLATFORM_HOSTS = ("images.juniorbay.com", "images.juniorbay.net")

# What a check may cost: the first kilobyte, and four seconds.
PROBE_BYTES = 1024
PROBE_TIMEOUT_SECONDS = 4

# url -> one of STATES. The seam the readiness checklist is given; tests pass a function.
RecordingCheck = Callable[[str], str]


def is_platform_recording(url: Any) -> bool:
    """Whether this address is one the server may check: https, one of our CDN's hosts, and nothing
    else in the authority (no port, no user)."""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return False
    if parts.scheme != "https" or parts.username or parts.password:
        return False
    try:
        if parts.port is not None:
            return False
    except ValueError:
        return False
    return (parts.hostname or "").lower() in PLATFORM_HOSTS and bool(parts.path.strip("/"))


def judge(status: int, content_type: str = "") -> str:
    """What an HTTP answer to a ranged request for the recording means."""
    status = int(status or 0)
    if status in (200, 206):
        kind = str(content_type or "").split(";")[0].strip().lower()
        return OK if kind.startswith("video/") else NOT_VIDEO
    if status in (403, 404, 410) or 300 <= status < 400:
        # A redirect is never followed: the recording is not at the address the event holds.
        return MISSING
    return UNAVAILABLE
