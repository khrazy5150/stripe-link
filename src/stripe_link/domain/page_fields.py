"""Which fields of a landing page only the server may write (plans/WEBINAR_SALES.md §26.105, Correction D).

A page document is saved whole by the browser: the editor holds a copy, changes it, and posts it back. Three
of its fields are not the editor's to hold:

- `short_code`: the page's shareable-link id, assigned once on the first save in a mode;
- `site_id`: which Site routes the page. `Site.pages` is the authority and this is its reverse edge,
  written by the Site save and by nothing else (`domain.sites.site_for_page`). Checkout chooses a Site's
  own shipping settings by it (`domain.sites.site_id_of_page`);
- `republish_requested_at`: when a re-render was last asked for (`domain.event_pages`).

An editor's copy can be older than what is stored, can lack a field the listing never gave it, or can
carry another page's values (a duplicate is the source page with a new id). Before this rule the stored
page became whatever the copy said, so an ordinary save could detach a page from its Site, attach it to
another, or withdraw a requested re-render, with nobody having asked for any of it.

The rule: on a save, each of these fields is what is STORED for that page, in that tenant and mode. What
the browser sent for them is not read. Everything else stays the browser's to set or remove.

Pure: no repository, no SDK. The handler supplies the stored page and writes the result.
"""
from __future__ import annotations

from typing import Any

# `short_code` is in the inventory by name; how a page first GETS one is `handlers.pages.assign_short_code`.
ASSIGNED_ONCE = ("short_code",)
# Carried from the stored page exactly as stored: present stays present, absent stays absent.
CARRIED = ("site_id", "republish_requested_at")
SERVER_OWNED_PAGE_FIELDS = ASSIGNED_ONCE + CARRIED


def carry_server_owned_fields(existing: dict[str, Any] | None, document: dict[str, Any]) -> dict[str, Any]:
    """Make `document`'s carried fields those of the stored page. Mutates and returns `document`.

    `existing` is the stored page for the SAME tenant, mode and page id, or None when there is none. A
    page with no stored copy is a new page (a first save, a duplicate, a copy into another mode) and
    starts with none of them, whatever it arrived with: it belongs to no Site until a Site attaches it.

    A stored field is copied as stored, including a value that reads as empty. Nothing here repairs,
    infers or normalises a Site link: what is stored is kept, right or wrong.
    """
    stored = existing if isinstance(existing, dict) else {}
    for field in CARRIED:
        if field in stored:
            document[field] = stored[field]
        else:
            document.pop(field, None)
    return document


def stored_server_owned_fields(existing: dict[str, Any] | None) -> dict[str, Any] | None:
    """What a save read for the server-owned fields, for the write to be conditional on.

    None when there is no stored page (the write must then create it). Otherwise every server-owned field
    the stored page HAS, by name; one it lacks is left out, which the write reads as "must still be absent".
    """
    if not isinstance(existing, dict):
        return None
    return {field: existing[field] for field in SERVER_OWNED_PAGE_FIELDS if field in existing}
