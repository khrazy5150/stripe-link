"""How a payment was made, in the buyer's words (plans/POST_PURCHASE_PAYMENT_PATHS.md §3).

Pure: no Stripe calls. Two Stripe shapes carry the same facts -- a charge's `payment_method_details` and a
saved PaymentMethod object -- and both put a card's brand and last four under `card`. `summarize` reduces
either to a small dict that is safe to store (brand and last four are what every card receipt prints);
`label` turns that into what a receipt or an offer page says: "Visa •••• 4242", "Apple Pay · Visa •••• 4242",
"Klarna".

An unknown method labels as "" and the caller leaves the line out. A receipt that names the wrong method is
worse than one that names none.

LINK has two shapes, and which one a payment takes is Stripe's choice, not ours (verified on dev 2026-12-08):
under dynamic payment methods Link is its own method (`type: link`) and Stripe hides the card behind it from
everyone, the merchant included -- so it labels "Stripe Link". Where Stripe runs Link as a card wallet, the
card is known and it labels "Link · Visa •••• 4242". Checkout keeps dynamic methods on purpose: future
payment-method compatibility outranks receipt specificity (decided with the user 2026-12-08).
"""
from __future__ import annotations

from typing import Any

_BRANDS = {
    "visa": "Visa",
    "mastercard": "Mastercard",
    "amex": "American Express",
    "american_express": "American Express",
    "discover": "Discover",
    "diners": "Diners Club",
    "jcb": "JCB",
    "unionpay": "UnionPay",
    "cartes_bancaires": "Cartes Bancaires",
    "eftpos_au": "eftpos",
    "interac": "Interac",
}

_WALLETS = {
    "apple_pay": "Apple Pay",
    "google_pay": "Google Pay",
    "samsung_pay": "Samsung Pay",
    "amazon_pay": "Amazon Pay",
    "link": "Link",
}

_METHODS = {
    "klarna": "Klarna",
    "affirm": "Affirm",
    "afterpay_clearpay": "Afterpay",
    "zip": "Zip",
    "cashapp": "Cash App Pay",
    "link": "Stripe Link",
    "amazon_pay": "Amazon Pay",
    "us_bank_account": "Bank account",
}


def summarize(details: Any) -> dict[str, str]:
    """`{type, brand, last4, wallet}` from a charge's `payment_method_details` or a PaymentMethod; `{}` when
    there is nothing to say. Only the keys that have values are kept."""
    if not isinstance(details, dict):
        return {}
    kind = str(details.get("type") or "").strip()
    if not kind:
        return {}
    summary = {"type": kind}
    card = details.get("card") if kind == "card" else None
    if isinstance(card, dict):
        brand = str(card.get("brand") or "").strip().lower()
        last4 = str(card.get("last4") or "").strip()
        wallet = card.get("wallet") if isinstance(card.get("wallet"), dict) else {}
        if brand:
            summary["brand"] = brand
        if last4:
            summary["last4"] = last4
        if wallet.get("type"):
            summary["wallet"] = str(wallet["type"])
    return summary


def label(summary: Any, *, currency: str = "") -> str:
    """The customer-facing name of a payment method, or "" when it cannot be named honestly."""
    if not isinstance(summary, dict):
        return ""
    kind = str(summary.get("type") or "")
    if kind == "card":
        if str(summary.get("brand") or "") == "link":
            # A Link card-wallet payment funded by something other than a card: Stripe says brand "link"
            # and has no card to name.
            return "Stripe Link"
        brand = _BRANDS.get(str(summary.get("brand") or ""), "Card")
        last4 = str(summary.get("last4") or "")
        card = f"{brand} •••• {last4}" if last4 else brand
        wallet = _WALLETS.get(str(summary.get("wallet") or ""))
        return f"{wallet} · {card}" if wallet else card
    if kind == "afterpay_clearpay":
        # The same Stripe method trades as Clearpay in the UK.
        return "Clearpay" if str(currency or "").lower() == "gbp" else "Afterpay"
    return _METHODS.get(kind, "")
