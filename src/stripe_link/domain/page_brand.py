"""The brand a tenant picked for one page in the builder (its `brand_label` section).

Lives in the domain layer so a non-rendering caller (suggested ad copy, which needs a branded store's own
brand when its products name none) reads the same answer as the renderer without importing it.
"""
from __future__ import annotations

from typing import Any


def page_brand_label(page: dict[str, Any] | None) -> str:
    """The brand the TENANT chose for this page, from its `brand_label` section.

    One read, so the page's brand is the page's brand wherever it is asked for. `render_brand_label` puts
    this at the head of its own chain for the visible header; this is how the title suffix and og:site_name
    get the same answer (plans/SITE_AS_BUSINESS_IDENTITY.md §P3b, author 2026-11-03).
    """
    for section in ((page or {}).get("sections") or []):
        if isinstance(section, dict) and section.get("type") == "brand_label":
            if section.get("enabled") is False:
                return ""   # a hidden brand header is not a brand claim
            return str(section.get("label") or "").strip()
    return ""
