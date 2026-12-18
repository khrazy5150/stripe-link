"""Digital-download helpers (pure -- no I/O).

Digital products carry a `digital_asset` (file stored privately in the media bucket).
Buyers get a purchase-verified link `{api_base}/download?session_id&product_id&tenant_id`;
the serve endpoint checks the session's order is paid before issuing a short-lived
presigned URL.
"""

import re
from typing import Any
from urllib.parse import urlencode

from .categories import normalize_category

_SAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")

# Which order statuses still entitle the buyer to the file. A PARTIAL refund has not undone the purchase,
# and a completed order is a paid one that has been fulfilled -- taking the download away from either would
# punish the buyer for the tenant's bookkeeping. Shared, because the receipt link and the thank-you page
# both decide this and two copies would eventually disagree about who may download what.
DOWNLOADABLE_STATUSES = frozenset({"paid", "partially_refunded", "completed"})


# The category a tenant gives a product whose whole delivery IS a file (domain/categories.py, "Digital
# Download"). A course, a membership, software as a service or anything the tenant categorised otherwise
# may be delivered another way, and nothing here says it must carry a file.
DOWNLOAD_CATEGORY = normalize_category("Digital Download")


def has_file(product: dict[str, Any] | None) -> bool:
    """Is there a file to hand the buyer? The question `digital_download_links` asks before it links one."""
    asset = (product or {}).get("digital_asset")
    return isinstance(asset, dict) and bool(asset.get("bucket_key"))


def promises_file(product: dict[str, Any] | None) -> bool:
    """Is this a product whose buyer expects a FILE: a digital product the tenant called a download?

    Never true of a service, a physical product, or a digital product of any other category.
    """
    product = product or {}
    if str(product.get("product_type") or "").strip().lower() != "digital":
        return False
    return normalize_category(str(product.get("product_category") or "")) == DOWNLOAD_CATEGORY


def sanitize_filename(filename: str) -> str:
    name = _SAFE_FILENAME.sub("_", str(filename or "").strip()).strip("._") or "download"
    return name[:200]


def asset_bucket_key(tenant_id: str, owner_id: str, asset_id: str, filename: str, *, scope: str = "") -> str:
    """Where a downloadable file lives.

    `scope` is optional and defaults to empty, so every existing product asset keeps the exact key it has
    today — these are live objects and a changed key is a broken download. Page-owned files (a Page
    Ribbon's lead magnet) pass scope="page", which keeps the two namespaces from colliding on ids.
    """
    prefix = f"downloads/{tenant_id}"
    if scope:
        prefix = f"{prefix}/{scope}"
    return f"{prefix}/{owner_id}/{asset_id}/{sanitize_filename(filename)}"


def build_download_url(api_base: str, *, tenant_id: str, session_id: str, product_id: str) -> str:
    base = str(api_base or "").rstrip("/")
    if not base or not session_id or not product_id or not tenant_id:
        return ""
    query = urlencode({"session_id": session_id, "product_id": product_id, "tenant_id": tenant_id})
    return f"{base}/download?{query}"


def digital_download_links(order: dict[str, Any], product: dict[str, Any], api_base: str) -> list[dict[str, str]]:
    """One link per digital product on the order (currently the order carries a single product)."""
    asset = (product or {}).get("digital_asset")
    if not isinstance(asset, dict) or not asset.get("bucket_key"):
        return []
    url = build_download_url(
        api_base,
        tenant_id=str(order.get("tenant_id") or ""),
        session_id=str(order.get("session_id") or ""),
        product_id=str((product or {}).get("product_id") or ""),
    )
    if not url:
        return []
    return [{"label": str(asset.get("filename") or "Download"), "url": url}]
