"""One short code belongs to one tenant, one page and one mode (plans/WEBINAR_SALES.md §21.6, §22).

Pure decisions about stored data that breaks that invariant: which copy of a page keeps a code two copies
share, and which gets a new one. No storage here; `scripts/short_code_isolation.py` reads and writes.
"""
from __future__ import annotations

from typing import Any

MODES = ("test", "live")
KEEP, RECODE, REVIEW = "keep", "recode", "review"


def _status(page: Any) -> str:
    return str((page or {}).get("status") or "")


def collisions(pages: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, dict[str, Any]]]:
    """`(tenant, short_code) -> {mode: page}` for every code held by more than one non-archived page."""
    held: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for page in pages:
        code = str(page.get("short_code") or "").strip()
        mode = str(page.get("stripe_mode") or "").strip().lower()
        if not code or mode not in MODES or _status(page) == "archived":
            continue
        held.setdefault((str(page.get("tenant_id") or ""), code), {})[mode] = page
    return {key: copies for key, copies in held.items() if len(copies) > 1}


def shared_within_a_mode(pages: list[dict[str, Any]]) -> dict[tuple[str, str, str], list[str]]:
    """`(tenant, mode, short_code) -> [page_id, ...]` for a code held by several PAGES of one mode.

    Not the copy-to-mode defect (that is `collisions`): the application never writes this, so it means a
    page document was written around `assign_short_code`. Reported, never decided here.
    """
    held: dict[tuple[str, str, str], list[str]] = {}
    for page in pages:
        code = str(page.get("short_code") or "").strip()
        mode = str(page.get("stripe_mode") or "").strip().lower()
        if not code or mode not in MODES or _status(page) == "archived":
            continue
        held.setdefault((str(page.get("tenant_id") or ""), mode, code), []).append(str(page.get("page_id") or ""))
    return {key: sorted(ids) for key, ids in held.items() if len(set(ids)) > 1}


def decide(copies: dict[str, dict[str, Any]], route: Any, usage: dict[str, int]) -> dict[str, Any]:
    """Which copy keeps the shared code. `usage[mode]` is how many stored references (registrations
    whose link carries the code) were made in that mode.

    The author's rule (2026-12-16): where one copy is published and the other a draft, the published copy
    keeps its code. Where both are published, the copy the link serves today keeps it -- but only when
    the stored references agree; if any reference was made in the other mode the usage is ambiguous and
    the decision goes back for review. Nothing is decided for a code whose route names another page.
    """
    published = [mode for mode in MODES if _status(copies.get(mode)) == "published"]
    serving = str((route or {}).get("stripe_mode") or "").strip().lower()
    page_ids = {str(page.get("page_id") or "") for page in copies.values()}
    if route and (len(page_ids) != 1 or str(route.get("target_page_id") or "") not in page_ids):
        return {"decision": REVIEW, "reason": "the route names a different page than the copies"}
    if len(published) == 1:
        keep = published[0]
        reason = "the only published copy keeps its code"
    elif len(published) == 2:
        if serving not in MODES:
            return {"decision": REVIEW, "reason": "both copies are published and the route names no mode"}
        if serving == "live":
            # The viewer is the TEST host, and the dashboard hands this link out only in test mode: a
            # shared link that serves the live copy is not what anybody was shown. Whether to keep what
            # it does or what it was meant to do is the owner's call.
            return {"decision": REVIEW,
                    "reason": "both copies are published and the link, handed out in test mode, serves the live copy"}
        other = "live" if serving == "test" else "test"
        if int(usage.get(other) or 0) > 0:
            return {"decision": REVIEW,
                    "reason": f"both copies are published and {usage[other]} stored reference(s) were made in "
                              f"{other} mode while the link serves {serving}"}
        keep = serving
        reason = "both copies are published; the link keeps serving the mode it serves today"
    else:
        if serving not in copies:
            return {"decision": REVIEW, "reason": "neither copy is published and the route names no copy"}
        keep = serving
        reason = "neither copy is published; the preview link keeps serving the mode it serves today"
    recode = [mode for mode in MODES if mode in copies and mode != keep]
    return {"decision": KEEP, "keep": keep, "recode": recode, "reason": reason}
