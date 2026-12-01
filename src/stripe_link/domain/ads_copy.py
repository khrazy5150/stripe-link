"""Suggested Google Search ad copy for one offer (plans/ADS_PRIMITIVE.md, Guided Promo Mode).

Lives here, beside `attention_copy`, for the reason written at the top of that module: this function holds
the provider adapter, the BYOK configuration and the usage counter, so generating in `../sam/attention`
would mean a second stack re-reaching all three. Attention owns the campaign and validates whatever the
tenant finally saves; this only proposes text, and every suggestion is edited and approved by the tenant
before anything reaches Google.

**Grounded in the offer, not a prompt box.** The prompt is built from the offer's semantic model (the same
derivation the page's SEO reads), its landing products' own descriptions and the place the tenant chose. A
tenant cannot type an instruction into it, and every field is capped and newline-collapsed so a product
description can say more only within its own budget.

**Google's limits are enforced in `parse`, never trusted to the model:** headlines 3-15 of at most 30
characters, descriptions 2-4 of at most 90, keywords at most 80. An answer that cannot fill the minimums
is `{}`, and the caller refunds the generation.
"""
from __future__ import annotations

import re
from typing import Any

MAX_FIELD = 300
MAX_PRODUCTS = 3
HEADLINE_LENGTH, MAX_HEADLINES, MIN_HEADLINES = 30, 15, 3
DESCRIPTION_LENGTH, MAX_DESCRIPTIONS, MIN_DESCRIPTIONS = 90, 4, 2
KEYWORD_LENGTH, MAX_KEYWORDS, MAX_NEGATIVES = 80, 20, 20
OBJECTIVES = {"traffic": "visits to the landing page", "leads": "enquiries from the landing page",
              "sales": "purchases on the landing page"}

SYSTEM = (
    "You are a direct-response copywriter writing Google Search ads for a small business. Every line sells: it "
    "names the product, says what it does for the buyer, or asks them to buy. You write concretely, in plain "
    "words a buyer uses, never filler such as \"View offer details\" or \"Learn more online\". You never invent "
    "prices, discounts, guarantees, awards, statistics, reviews, delivery times "
    "or medical, legal or financial claims. If the facts do not say it, you leave it out. You follow Google "
    "Ads editorial rules: no all-caps words, no repeated punctuation, no exclamation mark in a headline, no "
    "phone numbers, and no other company's trademark."
)


def _clean(value: Any, *, cap: int = MAX_FIELD) -> str:
    return " ".join(str(value if value is not None else "").split())[:cap].strip()


def usable(model: Any) -> bool:
    """An offer with no name gives the model nothing to be about, so it is declined before any spend."""
    primary = (((model or {}).get("facts") or {}).get("entities") or {}).get("primary") or {}
    return bool(_clean(primary.get("name")))


def build_prompt(model: dict, *, products: list[dict] | None = None, place: str = "", seller: str = "",
                 brand: str = "", objective: str = "traffic", price: str = "") -> str:
    """The BRAND (who made it) and the SELLER (the store) are given separately and labelled, because the
    first real suggestion fused them: it called a microwave pan a "Poliaxis Nutrition Pan" after the store
    that sold it, read from a legacy offer brand. `brand` is the products' own (semantic `facts.brand`,
    derived from Product Brand since 2026-11-29) or, for a branded store, the brand picked for the page."""
    facts = model.get("facts") or {}
    entities = facts.get("entities") or {}
    primary = entities.get("primary") or {}
    lines = [
        f"Write a Google Search ad that drives {OBJECTIVES.get(objective, OBJECTIVES['traffic'])}.",
        "Use only these facts about what is being advertised:",
        f"- What it is: {_clean(primary.get('name'))} ({_clean(primary.get('type'))})",
    ]
    secondary = [_clean(item.get("name")) for item in entities.get("secondary") or [] if isinstance(item, dict)]
    if any(secondary):
        lines.append(f"- Also included: {', '.join(name for name in secondary[:4] if name)}")
    if _clean(brand, cap=80):
        lines.append(f"- Brand (who makes it): {_clean(brand, cap=80)}")
    if _clean(seller, cap=80) and _clean(seller, cap=80).casefold() != _clean(brand, cap=80).casefold():
        lines.append(f"- Sold by (the store, NOT the product's brand or maker): {_clean(seller, cap=80)}")
    hierarchy = [_clean(level) for level in (facts.get("taxonomy") or {}).get("hierarchy") or []]
    if any(hierarchy):
        lines.append(f"- Category: {' > '.join(level for level in hierarchy if level)}")
    intent = facts.get("intent") or {}
    if _clean(intent.get("fulfillment")):
        lines.append(f"- Delivered as: {_clean(intent.get('fulfillment'))}")
    commerce = facts.get("commerce") or {}
    if commerce.get("purchase_model") == "recurring":
        lines.append("- Sold as a subscription")
    positioning = facts.get("positioning") or {}
    for field, label in (("problems", "Problems it solves"), ("transformations", "What changes for the buyer")):
        values = [_clean(value) for value in positioning.get(field) or []][:3]
        if any(values):
            lines.append(f"- {label}: {'; '.join(value for value in values if value)}")
    for product in (products or [])[:MAX_PRODUCTS]:
        description = _clean((product or {}).get("description"))
        if description:
            lines.append(f"- Product description: {description}")
    if _clean(price, cap=40):
        lines.append(f"- Price on the page: {_clean(price, cap=40)} (state it exactly, or not at all)")
    if _clean(place, cap=120):
        lines.append(f"- Where it is offered: {_clean(place, cap=120)}")
    lines.extend([
        "",
        f"Give 10 to {MAX_HEADLINES} headlines. Google rejects any over {HEADLINE_LENGTH} characters, so keep each "
        "to 15-28 characters. Google mixes any three, so each must stand on its own. Include: the product's "
        "plain name on its own; a \"Buy <product>\" line when it fits; the price when one is given (\"Only "
        "$49.19\"); several distinct buyer benefits taken from the facts; and a call to action. Never use a "
        "page or offer label (anything with \"Landing\", \"Page\" or \"Offer\").",
        # Models overshoot a stated maximum (Sonnet wrote 99-104 characters against 90, 2026-11-29, so every
        # description was dropped and the tenant got nothing). Asking for a target well under the limit, as
        # one or two short sentences, keeps the overshoot inside it.
        f"Give {MAX_DESCRIPTIONS} descriptions. Google rejects any over {DESCRIPTION_LENGTH} characters, so keep "
        "each to 60-80 characters: one or two short sentences. Count the characters. Lead with what the buyer "
        "gets (for example \"Grill fish, meat and vegetables at microwave speed with this pan.\"), and end at "
        "least two with a call to action.",
        "Give up to 10 exact-match keywords and up to 10 phrase-match keywords: what a buyer would type to find "
        "this, lowercase, including the place when it is a local service.",
        "Give up to 10 negative keywords: words in searches that are clearly not buyers of this, such as free, "
        "jobs, salary, diy or used, only where they fit.",
        "The store's name is not part of the product's name. Never join them (no \"<store> <product>\"), and "
        "never use the store's name in a keyword. It may appear once on its own, such as \"Shop at <store>\".",
    ])
    return "\n".join(lines)


def request_schema() -> dict[str, Any]:
    """No `maxItems` anywhere: Bedrock rejects it, silently degrading every call (see `attention_copy`)."""
    strings = {"type": "array", "items": {"type": "string"}}
    return {
        "type": "object",
        "properties": {
            "headlines": {**strings, "description": f"Ad headlines, each at most {HEADLINE_LENGTH} characters."},
            "descriptions": {**strings, "description": f"Ad descriptions, each at most {DESCRIPTION_LENGTH} characters."},
            "keywords": {**strings, "description": "Exact-match keywords."},
            "phrase_keywords": {**strings, "description": "Phrase-match keywords."},
            "negative_keywords": {**strings, "description": "Negative keywords."},
        },
        "required": ["headlines", "descriptions", "keywords", "phrase_keywords", "negative_keywords"],
        "additionalProperties": False,
    }


def _whole_sentences(text: str, length: int) -> str:
    """The longest run of WHOLE leading sentences that fits, or "" if even the first does not. A description
    is never cut mid-sentence: half a claim reads worse in an ad than no line at all."""
    kept = ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        candidate = f"{kept} {sentence}".strip()
        if len(candidate) > length:
            break
        kept = candidate
    return kept


def _fit(values: Any, length: int, limit: int, *, lower: bool = False, exclude: set[str] | None = None,
         sentences: bool = False) -> list[str]:
    """Clean, drop what is too long (cutting a headline mid-word is worse than losing it), dedupe, cap.
    With `sentences`, a too-long line first keeps whatever whole sentences fit."""
    out, seen = [], set(exclude or ())
    for value in values if isinstance(values, (list, tuple)) else []:
        text = _clean(value, cap=MAX_FIELD)
        if sentences and len(text) > length:
            text = _whole_sentences(text, length)
        text = text.lower() if lower else text
        key = text.casefold()
        if not text or len(text) > length or key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) == limit:
            break
    return out


def parse(answer: Any, *, seller: str = "", brand: str = "") -> dict[str, Any]:
    """The suggestion the dashboard places in the draft form, or `{}` when it cannot fill Google's minimums.

    A keyword naming the store is dropped whatever the model was told: nobody searches a shop's name to find
    a product it happens to stock, and it is the exact conflation the prompt forbids."""
    if not isinstance(answer, dict):
        return {}
    store = _clean(seller, cap=80).casefold()
    if store and store != _clean(brand, cap=80).casefold():  # a branded store's name IS its brand: keep it
        answer = {**answer, **{field: [value for value in answer.get(field) or [] if store not in str(value).casefold()]
                               for field in ("keywords", "phrase_keywords") if isinstance(answer.get(field), list)}}
    headlines = _fit(answer.get("headlines"), HEADLINE_LENGTH, MAX_HEADLINES)
    descriptions = _fit(answer.get("descriptions"), DESCRIPTION_LENGTH, MAX_DESCRIPTIONS, sentences=True)
    keywords = _fit(answer.get("keywords"), KEYWORD_LENGTH, MAX_KEYWORDS, lower=True)
    phrase = _fit(answer.get("phrase_keywords"), KEYWORD_LENGTH, MAX_KEYWORDS, lower=True, exclude=set(keywords))
    positives = {term.casefold() for term in keywords + phrase}
    negatives = _fit(answer.get("negative_keywords"), KEYWORD_LENGTH, MAX_NEGATIVES, lower=True, exclude=positives)
    if len(headlines) < MIN_HEADLINES or len(descriptions) < MIN_DESCRIPTIONS or not (keywords or phrase):
        return {}
    return {"headlines": headlines, "descriptions": descriptions, "keywords": keywords,
            "phrase_keywords": phrase, "negative_keywords": negatives}


def rejection(answer: Any) -> str:
    """Why `parse` returned nothing, as counts only (never the copy), for the log. Without it a refused
    answer looks exactly like a provider that said nothing (2026-11-29: every description was too long)."""
    if not isinstance(answer, dict):
        return f"answer is {type(answer).__name__}, not an object"
    def counts(field, length):
        values = answer.get(field) if isinstance(answer.get(field), list) else []
        return f"{field} {sum(len(_clean(v, cap=MAX_FIELD)) <= length for v in values)}/{len(values)} within {length}"
    return "; ".join((counts("headlines", HEADLINE_LENGTH), counts("descriptions", DESCRIPTION_LENGTH),
                      counts("keywords", KEYWORD_LENGTH), counts("phrase_keywords", KEYWORD_LENGTH)))


def landing_price(expanded: dict, offer: dict, model: dict) -> str:
    """The one price a single-item offer shows on its page, formatted ("$49.19"), or "" when one figure could
    mislead: a bundle, a discount or sale price applied on top, a subscription, or anything not in USD. Read
    from `expand_offer`, the same resolver the page renders from, so the ad never states another number."""
    items = expanded.get("items") or []
    if len(items) != 1 or str((offer.get("discount") or {}).get("mode") or "none") != "none":
        return ""
    if ((model.get("facts") or {}).get("commerce") or {}).get("purchase_model") == "subscription":
        return ""
    price = ((items[0].get("pricing") or {}).get("single_unit_price")) or {}
    amount = int(price.get("unit_amount") or 0)
    if str(price.get("currency") or "").lower() != "usd" or amount <= 0:
        return ""
    return f"${amount // 100:,}.{amount % 100:02d}"
