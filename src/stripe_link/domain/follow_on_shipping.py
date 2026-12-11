"""When a follow-on purchase's shipping cannot be priced, it is not sold. It is never sold with free shipping.

plans/SHIPPING_MANAGEMENT.md §9.12 (author, 2026-12-10). A purchase made after checkout is charged without
the buyer seeing a shipping step, so for a long time every way its shipping could fail to price ended the
same way: charge nothing and note why. That is the right answer to "the carrier was slow for an item that
rides in a box already going". It is the wrong answer to "this sale's shipping cannot be priced at all",
which the first sale is REFUSED for -- and the second sale was let through at $0.

So the follow-on purchase is held to what the first sale is held to. Nothing here touches the original
order: it is paid, its receipt is sent, and the buyer continues to the next step.
"""
from __future__ import annotations

from typing import Any

from stripe_link.domain.shipping_quotes import EXTERNAL_FALLBACK_NEEDED, quote_requirement

# The carrier was asked and did not answer with a price. At checkout that is a missing quote, and refused.
CARRIER_ERROR = "carrier_error"

# What the BUYER reads, on the offer's own button. It does not ask them to do anything, because nothing
# they can do fixes it, and it says the one thing they need to know: what they already bought is safe.
UNAVAILABLE_MESSAGE = "This offer isn't available right now. Your order is confirmed — you can continue."
UNAVAILABLE_CODE = "offer_unavailable"

# One notice per tenant and mode, not one per refused buyer: the fix is one setting, and forty copies of
# "set it" are forty things to dismiss.
NOTICE_ID = "notif_followon_shipping_fallback"


def refusal_reason(*, needs: str = "", has_parcel: bool = True, carrier_failed: bool = False) -> str:
    """Why a follow-on purchase must not be charged, or "" when it may be.

    The FIRST sale's own predicate (`shipping_quotes.quote_requirement`), plus the carrier failing to rate
    a parcel that exists -- which at checkout simply means no quote, and so the same refusal.

    A sale of things nobody measured still passes, as it does at checkout: that decision is being changed
    for both together, with the merchant warnings that have to come first (Stage 5), not here for one.
    """
    if carrier_failed and has_parcel:
        return CARRIER_ERROR
    return quote_requirement(needs=needs, has_parcel=has_parcel)


def is_refusal(quote: dict[str, Any] | None) -> bool:
    return bool((quote or {}).get("refused"))


def merchant_notice(*, tenant_id: str, product_name: str, country: str, now: int) -> dict[str, Any]:
    """The bell entry for the one refusal a merchant can fix: no external shipping fallback on the zone.

    Written when a buyer was actually turned away, so it is about lost sales and not about a setting that
    might matter one day. Withdrawn by the Shipping screen the moment the gap is gone
    (`handlers.shipping`), because a notice that outlives its cause teaches a tenant to ignore the bell.
    """
    where = f" to {country}" if country else ""
    return {
        "schema_version": "2026-05-29",
        "document_type": "notification",
        "tenant_id": tenant_id,
        "notification_id": NOTICE_ID,
        "type": "shipping",
        "severity": "warning",
        "title": "An additional offer could not be sold",
        "message": (f"{product_name or 'A product'} ships outside Junior Bay, and your shipping zone{where} "
                    "has no external shipping fallback, so its shipping could not be priced. Buyers were "
                    "told the offer is unavailable and their original order was not affected. Choose a "
                    "fallback (free, flat or per item) for that zone on the Shipping screen."),
        "status": "unread",
        "sort_priority": 80,
        "related": {"reason": EXTERNAL_FALLBACK_NEEDED},
        "action": {"label": "Open Shipping", "route": "shipping"},
        "created_at": int(now),
        "updated_at": int(now),
    }
