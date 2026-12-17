"""Whether a render may write, given what is stored NOW (plans/WEBINAR_SALES.md §14.6).

A page is rendered from the image a stream record carries. By the time the render writes, the tenant
may have edited, unpublished or removed the page: writing then puts old HTML over new, or puts a page
back that its owner took down. So the render reads the stored page -- at the start of the record and
again immediately before it writes -- and compares it with the image it holds.

| Stored page is...          | Artifacts written            | Deletions                                   |
|----------------------------|------------------------------|---------------------------------------------|
| identical to the image     | yes                          | performed                                   |
| different from the image   | no: a later record renders   | only if the stored page is not published    |
| absent or archived         | never                        | always                                      |

"Newer" is never asked: `updated_at` is whole seconds stamped by a browser, and several paths re-put a
page with a fresh stamp over older content. Identical-or-not is the only question that has an answer.

Pure. The caller does the reads and the writes.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

SAME = "same"
CHANGED = "changed"
GONE = "gone"

_KEYS = frozenset({"PK", "SK", "GSI1PK", "GSI1SK", "GSI2PK", "GSI2SK", "GSI3PK", "GSI3SK"})


def normalized(value: Any) -> Any:
    """A document as comparable plain data: storage keys dropped, numbers as numbers (a stream image
    and a table read spell the same number differently), sets as sorted lists."""
    if isinstance(value, dict):
        return {str(key): normalized(item) for key, item in value.items() if key not in _KEYS}
    if isinstance(value, (list, tuple)):
        return [normalized(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((normalized(item) for item in value), key=repr)
    if isinstance(value, bool):
        return value
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def compare(image: Any, stored: Any) -> str:
    """What the stored page is, relative to the image a record was rendered from."""
    if not isinstance(stored, dict) or not stored or str(stored.get("status") or "") == "archived":
        return GONE
    return SAME if normalized(image) == normalized(stored) else CHANGED


def is_published(stored: Any) -> bool:
    return isinstance(stored, dict) and str(stored.get("status") or "") == "published"


def may_write(state: str) -> bool:
    return state == SAME


def may_delete(state: str, stored: Any) -> bool:
    """A deletion the record asks for (the page was removed, archived or unpublished) is performed unless
    the page has since been published again: that later change has its own record."""
    return state != CHANGED or not is_published(stored)
