import re
from decimal import Decimal
from typing import Any

from stripe_link.domain.sites import SITE_ID_PATTERN, SITE_PAGE_LABEL_MAX, is_site_id

from stripe_link.domain.business_types import BUSINESS_TYPES
from stripe_link.domain.cart import CART_STATUSES, MAX_CART_LINES, MAX_LINE_QTY
from stripe_link.domain.composition import ELEMENTS, supported_goals
from stripe_link.domain.funnels import POST_REGISTRATION_IMAGE_SOURCES
from stripe_link.domain.semantic_schema import OFFER_SEMANTIC_MODEL_SCHEMA, check_schema
from stripe_link.domain.stripe_products import ORDER_BUMP_CONTEXT
from stripe_link.domain import tips
from stripe_link.domain.section_theme import SECTION_TONES

# How many claims one badge row may carry.
MAX_TRUST_BADGES = 7


class DocumentValidationError(ValueError):
    pass


SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
HEX_COLOR_PATTERN = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
# Advanced Color Settings overrides accept common CSS color forms (hex, rgb/rgba, hsl/hsla) — preset tokens
# aren't all hex (social presets use rgba), so restricting overrides to hex would reject valid colors.
CSS_COLOR_PATTERN = re.compile(
    r"^(#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})|(?:rgb|rgba|hsl|hsla)\([0-9.,%\s/]+\))$"
)
FONT_FAMILY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,79}$")
HTTP_URL_PATTERN = re.compile(r"^https?://[^\s\"'<>]+$")
# A bare host (no scheme, no path): the dashboard builds `https://{host}/preview/{code}` from it.
HOSTNAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9]$")
# The legal section types ARE the element catalog keys, so derive them from composition_rules.json rather
# than keeping a second copy here. The two had been identical by hand-maintenance alone, and the drift bites
# late and confusingly: adding an element made it composable and renderable but not *storable*, which
# surfaced only as a 400 from /pages/render. Empty means the rules file failed to load (composition.py
# degrades rather than raising at import) — accept any type then instead of rejecting every page; the
# renderer already falls back to an empty section for a type it doesn't know.
SUPPORTED_PAGE_SECTION_TYPES = set(ELEMENTS.keys())
# schema.org itemCondition values we support, keyed by the tenant-facing value stored on the product.
# Structured data may only state a condition the tenant chose — see product_json_ld().
PRODUCT_CONDITIONS = {
    "new": "https://schema.org/NewCondition",
    "refurbished": "https://schema.org/RefurbishedCondition",
    "used": "https://schema.org/UsedCondition",
    "damaged": "https://schema.org/DamagedCondition",
}
SUPPORTED_PAGE_TEMPLATES = {"universal_bundle"}
# The goal enum comes from composition_rules.json — the composer's source of truth — so the goals a page may
# store can never drift from the goals the composer understands. Empty means the rules file failed to load
# (composition.py degrades rather than raising at import); accept any string then instead of rejecting every
# page. See plans/LANDING_PAGE_GOAL_COMPOSITION.md.
SUPPORTED_PAGE_GOALS = set(supported_goals())
SUPPORTED_THEME_PRESETS = {
    "techno-green",
    "rose-minimalist",
    "midnight-luxe",
    "trust-blue",
    "coral-sunrise",
    "clean-slate",
    "royal-velvet",
    "fire-sale",
    "natural-calm",
    "cyber-pulse",
    # Socialite palettes (plans/SOCIALITE_PARITY.md)
    "linkedin-blue",
    "instagram-gradient",
    "tiktok-dark",
    "youtube-red",
    "twitter-dark",
    "professional-gray",
}
SUPPORTED_FONT_SERVICES = {"system", "junior-bay"}
SUPPORTED_FONT_FALLBACKS = {"system", "sans-serif", "serif", "monospace"}
SUPPORTED_APP_CONFIG_ENVIRONMENTS = {"dev", "prod"}
# THE ONE TIER NAME THAT STAYS IN CODE, and only because it cannot not be: something has to be the
# answer when a tier is unknown, retired or missing, and making THAT configurable is circular -- if the
# config cannot be read, which tier do you fall back to? Everything else about tiers is data. A new
# rung is a row, not a deploy.
DEFAULT_PLATFORM_FEE_TIER = "free"
SUPPORTED_PLATFORM_FEE_CLASSES = {"physical", "digital", "tip_jar"}
SUPPORTED_STRIPE_FEE_RATE_TYPES = {"domestic_card", "international_card"}
OFFER_UI_ONLY_FIELDS = {"intentLabel", "image", "productSummary"}
PRODUCT_FIELD_ORDER = [
    "schema_version",
    "document_type",
    "tenant_id",
    "product_id",
    "stripe_product_id",
    "stripe_mode",
    "canonical",
    "status",
    "name",
    "description",
    "selling_point",
    "images",
    "product_intent",
    "product_type",
    "product_category",
    "sku",
    "condition",
    "refund_policy",
    "variants",
    "stripe_metadata",
    "prices",
    "default_price_id",
    "fulfillment",
    "sync",
    "created_at",
    "updated_at",
    "tags",
]


def require_object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DocumentValidationError(f"{label} must be an object.")
    return value


def order_product_document(document: dict[str, Any]) -> dict[str, Any]:
    document = canonical_product_document(document)
    ordered: dict[str, Any] = {}
    for field in PRODUCT_FIELD_ORDER:
        if field in document:
            ordered[field] = document[field]
    for field, value in document.items():
        if field not in ordered and field != "tags":
            ordered[field] = value
    if "tags" in document:
        ordered["tags"] = document["tags"]
    return ordered


def canonical_product_document(document: dict[str, Any]) -> dict[str, Any]:
    canonical = dict(document)
    if "status" not in canonical:
        canonical["status"] = "archived" if canonical.get("active") is False else "active"
    canonical.pop("active", None)

    prices = []
    for price in canonical.get("prices") or []:
        if not isinstance(price, dict):
            prices.append(price)
            continue
        clean_price = dict(price)
        clean_price.pop("product_id", None)
        clean_price.pop("stripe_mode", None)
        clean_price.pop("active", None)
        metadata = clean_price.get("metadata")
        if isinstance(metadata, dict) and metadata.get("items") == str(clean_price.get("quantity")):
            metadata = dict(metadata)
            metadata.pop("items", None)
            if metadata:
                clean_price["metadata"] = metadata
            else:
                clean_price.pop("metadata", None)
        prices.append(clean_price)
    if "prices" in canonical:
        canonical["prices"] = prices
    return canonical


def product_stripe_sync_gate(document: dict[str, Any]) -> dict[str, str]:
    if not document.get("canonical"):
        return {"status": "skipped", "reason": "document not canonical"}
    return {"status": "ready"}


def require_fields(document: dict[str, Any], fields: list[str]) -> None:
    missing = [field for field in fields if document.get(field) in ("", None, [])]
    if missing:
        raise DocumentValidationError(f"Missing required field(s): {', '.join(missing)}.")


def require_string(document: dict[str, Any], field: str, label: str | None = None) -> str:
    value = document.get(field)
    field_label = label or field
    if not isinstance(value, str) or not value.strip():
        raise DocumentValidationError(f"{field_label} must be a non-empty string.")
    return value


def optional_string(document: dict[str, Any], field: str, label: str | None = None, *, max_length: int | None = None) -> None:
    value = document.get(field)
    if value is not None and not isinstance(value, str):
        raise DocumentValidationError(f"{label or field} must be a string.")
    if max_length is not None and isinstance(value, str) and len(value) > max_length:
        raise DocumentValidationError(f"{label or field} must be at most {max_length} characters.")


def validate_gtin(value: Any) -> None:
    """A GTIN (UPC-12 / EAN-13 / ISBN-13 / ITF-14 / GTIN-8) with a valid mod-10 check digit, when present.
    An invalid GTIN makes Google reject the whole merchant listing, so reject it here rather than emit it
    (plans/ON_PAGE_SEO_REQUIREMENTS.md SEO-06). Empty/absent is fine — the field is optional."""
    if value is None:
        return
    if not isinstance(value, str):
        raise DocumentValidationError("Product gtin must be a string.")
    if not value.strip():
        return  # blank/whitespace treated as absent
    digits = "".join(ch for ch in value if ch.isdigit())
    if len(digits) not in (8, 12, 13, 14):
        raise DocumentValidationError("Product gtin must be 8, 12, 13, or 14 digits (UPC/EAN/ISBN/ITF-14/GTIN-8).")
    body, check = digits[:-1], int(digits[-1])
    total, weight = 0, 3
    for digit in reversed(body):
        total += int(digit) * weight
        weight = 1 if weight == 3 else 3
    if (10 - (total % 10)) % 10 != check:
        raise DocumentValidationError("Product gtin check digit is invalid — verify the barcode number.")


def optional_bool(document: dict[str, Any], field: str, label: str | None = None) -> None:
    value = document.get(field)
    if value is not None and not isinstance(value, bool):
        raise DocumentValidationError(f"{label or field} must be boolean.")


def validate_font_settings(fonts: Any, label: str) -> None:
    if fonts is None:
        return
    if not isinstance(fonts, dict):
        raise DocumentValidationError(f"{label} must be an object.")
    if fonts.get("service") is not None:
        require_enum(fonts, "service", SUPPORTED_FONT_SERVICES, f"{label}.service")
    for role in ["body", "heading", "accent"]:
        font = fonts.get(role)
        if font is None:
            continue
        if not isinstance(font, dict):
            raise DocumentValidationError(f"{label}.{role} must be an object.")
        family = font.get("family")
        if family is not None and (not isinstance(family, str) or not FONT_FAMILY_PATTERN.match(family)):
            raise DocumentValidationError(f"{label}.{role}.family must be a safe font family.")
        if font.get("fallback") is not None:
            require_enum(font, "fallback", SUPPORTED_FONT_FALLBACKS, f"{label}.{role}.fallback")


def validate_thank_you_page(value: Any, label: str) -> None:
    if not isinstance(value, dict):
        raise DocumentValidationError(f"{label} must be an object.")
    has_page_id = value.get("page_id") not in (None, "")
    has_url = value.get("url") not in (None, "")
    if has_page_id == has_url:
        raise DocumentValidationError(f"{label} must define exactly one of page_id or url.")
    if has_page_id:
        require_string(value, "page_id", f"{label}.page_id")
    if has_url:
        url = require_string(value, "url", f"{label}.url")
        if not HTTP_URL_PATTERN.match(url):
            raise DocumentValidationError(f"{label}.url must be an HTTP(S) URL.")
    # Editable thank-you copy + optional sections (SALES_FUNNELS.md P3.5) — overrides the synthesized terminus's
    # defaults. Only meaningful for a page_id (self-hosted) terminus; harmless on a url terminus.
    for field in ("headline", "subheadline", "message", "next_steps_title", "footer_headline",
                  "footer_message", "home_button_text", "download_button_text", "download_url"):
        optional_string(value, field, f"{label}.{field}", max_length=300)
    optional_string(value, "headline_icon", f"{label}.headline_icon", max_length=16)
    for field in ("enable_celebration", "enable_next_steps", "enable_footer", "show_home_button", "enable_download"):
        optional_bool(value, field, f"{label}.{field}")
    if value.get("next_steps") is not None:
        cards = value.get("next_steps")
        if not isinstance(cards, list) or len(cards) > 6:
            raise DocumentValidationError(f"{label}.next_steps must be an array of at most 6 cards.")
        for index, card in enumerate(cards):
            if not isinstance(card, dict):
                raise DocumentValidationError(f"{label}.next_steps[{index}] must be an object.")
            optional_string(card, "icon", f"{label}.next_steps[{index}].icon", max_length=16)
            optional_string(card, "title", f"{label}.next_steps[{index}].title", max_length=120)
            optional_string(card, "desc", f"{label}.next_steps[{index}].desc", max_length=300)


# The customer-facing copy for the synthesized post-purchase pages (upsell_pages.DEFAULT_UPSELL_SCAFFOLD).
# Blank overrides fall back to the runtime defaults, so every field is optional here.
UPSELL_SCAFFOLD_TEXT_FIELDS = (
    "headline", "subheadline", "accept_label", "decline_label", "price_label",
    "downsell_headline", "downsell_note",
    "carousel_headline", "carousel_subheadline", "carousel_add_label", "carousel_dismiss_label",
    "carousel_proceed_label", "downsell_carousel_headline",
)


def validate_upsell_scaffold(value: Any, label: str) -> None:
    """The per-page post-purchase copy overrides (SALES_FUNNELS.md P3.5). All fields optional — a blank field
    falls back to the runtime default (upsell_pages.upsell_scaffold)."""
    if not isinstance(value, dict):
        raise DocumentValidationError(f"{label} must be an object.")
    for field in UPSELL_SCAFFOLD_TEXT_FIELDS:
        optional_string(value, field, f"{label}.{field}", max_length=300)
    optional_bool(value, "countdown_enabled", f"{label}.countdown_enabled")
    optional_bool(value, "savings_badge", f"{label}.savings_badge")
    if value.get("countdown_minutes") is not None:
        minutes = whole_number(value.get("countdown_minutes"))
        if minutes is None or not (1 <= minutes <= 60):
            raise DocumentValidationError(f"{label}.countdown_minutes must be an integer from 1 to 60.")


def validate_funnel_steps(value: Any, label: str) -> None:
    if not isinstance(value, list) or not value:
        raise DocumentValidationError(f"{label} must be a non-empty array.")
    step_ids: set[str] = set()
    targets: list[tuple[str, str]] = []
    for index, step in enumerate(value):
        step_label = f"{label}[{index}]"
        if not isinstance(step, dict):
            raise DocumentValidationError(f"{step_label} must be an object.")
        step_id = require_string(step, "step_id", f"{step_label}.step_id")
        if step_id in step_ids:
            raise DocumentValidationError(f"Duplicate funnel step id '{step_id}'.")
        step_ids.add(step_id)
        require_string(step, "page_id", f"{step_label}.page_id")
        for field in ["on_accept", "on_decline"]:
            if step.get(field) is not None:
                targets.append((f"{step_label}.{field}", require_string(step, field, f"{step_label}.{field}")))
    for target_label, target in targets:
        if target != "thank_you" and target not in step_ids:
            raise DocumentValidationError(f"{target_label} target '{target}' must reference a funnel step_id or thank_you.")


def validate_page_post_checkout(value: Any) -> None:
    if value is None:
        return
    if not isinstance(value, dict):
        raise DocumentValidationError("Page post_checkout must be an object.")
    has_funnel_id = value.get("funnel_id") not in (None, "")
    has_inline_config = "thank_you_page" in value or "funnel_steps" in value
    if has_funnel_id and has_inline_config:
        raise DocumentValidationError("Page post_checkout must use either funnel_id or inline configuration, not both.")
    if has_funnel_id:
        require_string(value, "funnel_id", "Page post_checkout.funnel_id")
        return
    if not has_inline_config:
        raise DocumentValidationError("Page post_checkout must define thank_you_page or funnel_id.")
    if "thank_you_page" not in value:
        raise DocumentValidationError("Page post_checkout.thank_you_page is required for inline configuration.")
    validate_thank_you_page(value.get("thank_you_page"), "Page post_checkout.thank_you_page")
    if "funnel_steps" in value:
        validate_funnel_steps(value.get("funnel_steps"), "Page post_checkout.funnel_steps")
    if "upsell_scaffold" in value:
        validate_upsell_scaffold(value.get("upsell_scaffold"), "Page post_checkout.upsell_scaffold")


def require_positive_int(document: dict[str, Any], field: str, label: str | None = None) -> int:
    value = document.get(field)
    field_label = label or field
    if isinstance(value, bool):
        raise DocumentValidationError(f"{field_label} must be a positive integer.")
    if isinstance(value, Decimal):
        if value <= 0 or value != value.to_integral_value():
            raise DocumentValidationError(f"{field_label} must be a positive integer.")
        return int(value)
    if not isinstance(value, int) or value <= 0:
        raise DocumentValidationError(f"{field_label} must be a positive integer.")
    return value


def optional_non_negative_int(document: dict[str, Any], field: str, label: str | None = None) -> None:
    value = document.get(field)
    if value is None:
        return
    if isinstance(value, bool):
        raise DocumentValidationError(f"{label or field} must be a non-negative integer.")
    if isinstance(value, Decimal):
        if value < 0 or value != value.to_integral_value():
            raise DocumentValidationError(f"{label or field} must be a non-negative integer.")
        return
    if not isinstance(value, int) or value < 0:
        raise DocumentValidationError(f"{label or field} must be a non-negative integer.")


def whole_number(value: Any) -> int | None:
    """`value` as an int if it IS a whole number, else None.

    `isinstance(x, int)` is the wrong question for anything that may have come back out of DynamoDB, which
    hands every number over as a `Decimal`. Any validator used on a read-modify-write path therefore has to
    ask about the VALUE rather than the Python type that carried it -- otherwise it refuses to re-validate
    a document the software itself has just written. The Approve button in the dashboard did exactly that,
    answering "Review rating must be an integer from 1 to 5" about a review rated 5 (reported 2026-10-14),
    and the same trap was sitting unexercised in the cart (a second add-to-cart) and in experiments.

    Bools are excluded deliberately: `True` is an `int` in Python and is not a quantity.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else None
    return value if isinstance(value, int) else None


def real_number(value: Any) -> float | None:
    """`value` as a float if it IS a number, else None — the float-allowing sibling of `whole_number`.

    Same trap, different type check: `isinstance(x, (int, float))` is False for the `Decimal` DynamoDB
    hands back, so any validator using it refuses to re-validate a document the software itself wrote.
    Found by hitting it (2026-10-15): a page carrying a `rating` element could not be saved a second time,
    because `rating.value` allows fractions and so was missed by the integer sweep that fixed the rest.
    `organization.geo` had it too, and a Site with coordinates is saved from the Sites editor every time.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    return None


def require_int_in_range(document: dict[str, Any], field: str, low: int, high: int,
                        label: str | None = None) -> int:
    """A whole number between `low` and `high`, as a VALUE rather than as a Python type.

    `isinstance(x, int)` is the wrong question for anything that may have come back out of DynamoDB, which
    hands every number over as a `Decimal`. A review stored with `rating: 5` reads back as `Decimal('5')`,
    and the bare isinstance check then refused to re-validate a document it had itself just written: the
    Approve button in the dashboard returned "Review rating must be an integer from 1 to 5" about a review
    rated 5 (reported 2026-10-14). `require_positive_int` beside this already knew; this did not.

    Bools are excluded deliberately -- `True` is an `int` in Python and a rating of `True` is not a rating.
    """
    number = whole_number(document.get(field))
    if number is None or not (low <= number <= high):
        raise DocumentValidationError(f"{label or field} must be an integer from {low} to {high}.")
    return number


def optional_non_negative_number(document: dict[str, Any], field: str, label: str | None = None) -> None:
    value = document.get(field)
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise DocumentValidationError(f"{label or field} must be a non-negative number.")
    if Decimal(str(value)) < 0:
        raise DocumentValidationError(f"{label or field} must be a non-negative number.")


def require_percent_number(document: dict[str, Any], field: str, label: str | None = None) -> None:
    field_label = label or field
    if field not in document:
        raise DocumentValidationError(f"{field_label} must be provided.")
    optional_non_negative_number(document, field, field_label)
    if Decimal(str(document[field])) > 100:
        raise DocumentValidationError(f"{field_label} must be no more than 100.")


def require_fee_rate(document: dict[str, Any], field: str, label: str | None = None) -> None:
    value = document.get(field)
    field_label = label or field
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise DocumentValidationError(f"{field_label} must be a number between 0 and 1.")
    if Decimal(str(value)) < 0 or Decimal(str(value)) > 1:
        raise DocumentValidationError(f"{field_label} must be a number between 0 and 1.")


def validate_price_fee_breakdown(breakdown: Any, label: str) -> None:
    if breakdown is None:
        return
    if not isinstance(breakdown, dict):
        raise DocumentValidationError(f"{label} must be an object.")
    for field in ["tenant_keyed_amount", "stripe_fee", "platform_fee", "net_payout"]:
        if field not in breakdown:
            raise DocumentValidationError(f"{label}.{field} must be provided.")
        optional_non_negative_int(breakdown, field, f"{label}.{field}")


def validate_stripe_fee_schedule(schedule: Any, label: str) -> None:
    if schedule is None:
        return
    if not isinstance(schedule, dict):
        raise DocumentValidationError(f"{label} must be an object.")
    if schedule.get("document_type") != "stripe_fee_schedule":
        raise DocumentValidationError(f"{label}.document_type must be 'stripe_fee_schedule'.")
    require_string(schedule, "effective_date", f"{label}.effective_date")
    rates = schedule.get("rates")
    if not isinstance(rates, dict):
        raise DocumentValidationError(f"{label}.rates must be an object.")
    for rate_name in sorted(SUPPORTED_STRIPE_FEE_RATE_TYPES):
        rate = rates.get(rate_name)
        if not isinstance(rate, dict):
            raise DocumentValidationError(f"{label}.rates.{rate_name} must be an object.")
        if "percentage" not in rate:
            raise DocumentValidationError(f"{label}.rates.{rate_name}.percentage must be provided.")
        optional_non_negative_number(rate, "percentage", f"{label}.rates.{rate_name}.percentage")
        if Decimal(str(rate["percentage"])) > 100:
            raise DocumentValidationError(f"{label}.rates.{rate_name}.percentage must be no more than 100.")
        if "fixed_cents" not in rate:
            raise DocumentValidationError(f"{label}.rates.{rate_name}.fixed_cents must be provided.")
        optional_non_negative_int(rate, "fixed_cents", f"{label}.rates.{rate_name}.fixed_cents")


def validate_global_billing_config(document: dict[str, Any]) -> None:
    require_object(document, "Global billing config document")
    require_fields(
        document,
        [
            "schema_version",
            "document_type",
            "effective_date",
            "canonical",
            "platform_fees",
            "payment_processing",
            "created_at",
            "updated_at",
        ],
    )
    if document.get("document_type") != "global_billing_config":
        raise DocumentValidationError("Global billing config document_type must be 'global_billing_config'.")
    if document.get("canonical") is not True:
        raise DocumentValidationError("Global billing config canonical must be true.")
    require_string(document, "effective_date", "Global billing config effective_date")
    optional_non_negative_int(document, "created_at", "Global billing config created_at")
    optional_non_negative_int(document, "updated_at", "Global billing config updated_at")

    platform_fees = require_object(document.get("platform_fees"), "Global billing config platform_fees")
    if platform_fees.get("unit") != "percent":
        raise DocumentValidationError("Global billing config platform_fees.unit must be 'percent'.")
    tiers = require_object(platform_fees.get("tiers"), "Global billing config platform_fees.tiers")
    # EVERY tier present must be complete, rather than a fixed list of names having to be present.
    # The old check named four tiers, which meant adding a rung was a code change -- and worse, a tier
    # added WITHOUT one of the fee classes passed validation and then silently fell back to the free
    # table at read time, charging nothing extra while looking configured.
    if not tiers:
        raise DocumentValidationError("Global billing config platform_fees.tiers must not be empty.")
    for tier in sorted(tiers):
        fee_tier = require_object(tiers.get(tier), f"Global billing config platform_fees.tiers.{tier}")
        for fee_class in sorted(SUPPORTED_PLATFORM_FEE_CLASSES):
            require_percent_number(
                fee_tier,
                fee_class,
                f"Global billing config platform_fees.tiers.{tier}.{fee_class}",
            )
    # The floor must exist, because it is what an unknown tier resolves to. Without it a typo'd
    # fee_tier would have nothing safe to land on.
    if DEFAULT_PLATFORM_FEE_TIER not in tiers:
        raise DocumentValidationError(
            f"Global billing config must define the '{DEFAULT_PLATFORM_FEE_TIER}' tier: it is what an "
            f"unknown or retired tier falls back to.")

    payment_processing = require_object(
        document.get("payment_processing"),
        "Global billing config payment_processing",
    )
    schedules = require_object(
        payment_processing.get("schedules"),
        "Global billing config payment_processing.schedules",
    )
    if not schedules:
        raise DocumentValidationError("Global billing config payment_processing.schedules must not be empty.")
    for schedule_key, schedule in schedules.items():
        if not isinstance(schedule_key, str) or not schedule_key:
            raise DocumentValidationError("Global billing config payment_processing.schedules keys must be strings.")
        schedule_doc = require_object(
            schedule,
            f"Global billing config payment_processing.schedules.{schedule_key}",
        )
        require_string(
            schedule_doc,
            "merchant_loc",
            f"Global billing config payment_processing.schedules.{schedule_key}.merchant_loc",
        )
        require_string(
            schedule_doc,
            "settlement_currency",
            f"Global billing config payment_processing.schedules.{schedule_key}.settlement_currency",
        )
        rates = require_object(
            schedule_doc.get("rates"),
            f"Global billing config payment_processing.schedules.{schedule_key}.rates",
        )
        if "domestic_card" not in rates:
            raise DocumentValidationError(
                f"Global billing config payment_processing.schedules.{schedule_key}.rates.domestic_card must be provided."
            )
        for rate_name, rate in rates.items():
            if not isinstance(rate_name, str) or not rate_name:
                raise DocumentValidationError(
                    f"Global billing config payment_processing.schedules.{schedule_key}.rates keys must be strings."
                )
            rate_doc = require_object(
                rate,
                f"Global billing config payment_processing.schedules.{schedule_key}.rates.{rate_name}",
            )
            require_percent_number(
                rate_doc,
                "percentage",
                f"Global billing config payment_processing.schedules.{schedule_key}.rates.{rate_name}.percentage",
            )
            if "fixed_cents" not in rate_doc:
                raise DocumentValidationError(
                    f"Global billing config payment_processing.schedules.{schedule_key}.rates.{rate_name}.fixed_cents must be provided."
                )
            optional_non_negative_int(
                rate_doc,
                "fixed_cents",
                f"Global billing config payment_processing.schedules.{schedule_key}.rates.{rate_name}.fixed_cents",
            )
            require_string(
                rate_doc,
                "condition",
                f"Global billing config payment_processing.schedules.{schedule_key}.rates.{rate_name}.condition",
            )


def require_enum(document: dict[str, Any], field: str, allowed: set[str], label: str | None = None) -> str:
    value = require_string(document, field, label)
    if value not in allowed:
        raise DocumentValidationError(f"{label or field} must be one of: {', '.join(sorted(allowed))}.")
    return value


def optional_enum(document: dict[str, Any], field: str, allowed: set[str], label: str | None = None) -> None:
    """Absent or null is fine; present and wrong is refused. The pair `require_enum` was missing, which is
    why several optional enums were checked only by the write path that then quietly substituted a
    default."""
    if document.get(field) is None:
        return
    require_enum(document, field, allowed, label)


def optional_string_list(document: dict[str, Any], field: str, label: str | None = None) -> None:
    value = document.get(field)
    if value is None:
        return
    field_label = label or field
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise DocumentValidationError(f"{field_label} must be an array of strings.")


# Screen readers announce the whole string and search engines truncate well before this; a limit also
# stops a description field being used as hidden keyword copy.
IMAGE_ALT_MAX_LENGTH = 250


def optional_image_dims(document: dict[str, Any], label: str = "image_dims") -> None:
    """Validate the optional image_dims sidecar: a compact map of image URL/rendition-base -> [w, h].

    Captured from the upload pipeline (the processor reports source dimensions) so the renderer can
    reserve layout space and hint crawlers. Advisory metadata — kept lenient, but shape-checked so a
    malformed map can't reach the renderer: keys are strings, values are two positive integers.
    """
    value = document.get("image_dims")
    if value is None:
        return
    if not isinstance(value, dict):
        raise DocumentValidationError(f"{label} must be an object mapping image URL to [width, height].")
    for key, pair in value.items():
        if not isinstance(key, str) or not key:
            raise DocumentValidationError(f"{label} keys must be non-empty image URLs.")
        # Numbers loaded from DynamoDB arrive as Decimal, so accept any positive real (bool excluded).
        if (not isinstance(pair, list) or len(pair) != 2
                or any(isinstance(n, bool) or not isinstance(n, (int, float, Decimal)) or n <= 0 for n in pair)):
            raise DocumentValidationError(f"{label}['{key}'] must be [width, height] positive numbers.")


def optional_image_alts(document: dict[str, Any], label: str = "image_alts") -> None:
    """Validate the optional image_alts sidecar: a compact map of image URL/rendition-base -> alt text.

    Keyed by ASSET, not by placement, exactly like image_dims: the same photo used on two sections is
    described once, and the description follows it wherever it is reused. Captured in the builder's upload
    field, so every surface that uploads an image gets the input without its own schema field.

    Advisory, like image_dims -- a malformed entry must never block a render, but the shape is checked so
    it cannot reach the renderer. Blank values are allowed and simply mean "no override": the renderer then
    falls back to the alt derived from surrounding data, which is what it did before this existed.
    """
    value = document.get("image_alts")
    if value is None:
        return
    if not isinstance(value, dict):
        raise DocumentValidationError(f"{label} must be an object mapping image URL to alt text.")
    for key, text in value.items():
        if not isinstance(key, str) or not key:
            raise DocumentValidationError(f"{label} keys must be non-empty image URLs.")
        if not isinstance(text, str):
            raise DocumentValidationError(f"{label}['{key}'] must be a string.")
        if len(text) > IMAGE_ALT_MAX_LENGTH:
            raise DocumentValidationError(
                f"{label}['{key}'] must be {IMAGE_ALT_MAX_LENGTH} characters or fewer."
            )


def optional_limited_object_list(
    document: dict[str, Any],
    field: str,
    limit: int,
    label: str | None = None,
) -> list[dict[str, Any]]:
    value = document.get(field)
    if value is None:
        return []
    field_label = label or field
    if not isinstance(value, list):
        raise DocumentValidationError(f"{field_label} must be an array.")
    if len(value) > limit:
        raise DocumentValidationError(f"{field_label} must include no more than {limit} item(s).")
    for item in value:
        if not isinstance(item, dict):
            raise DocumentValidationError(f"Each {field_label} item must be an object.")
    return value


def require_document_fields(document: dict[str, Any], document_type: str, id_field: str) -> None:
    require_object(document, f"{document_type} document")
    for field in ["schema_version", "document_type", "tenant_id", id_field]:
        require_string(document, field)
    if document.get("document_type") != document_type:
        raise DocumentValidationError(f"{document_type.replace('_', ' ').title()} document_type must be '{document_type}'.")


# How much the AI may be told about one product. Bounded because every entry is a sentence a generated page
# is then LICENSED to write, and an unbounded list is both a prompt-size problem and an unreviewable one.
AI_CONTEXT_LIST_FIELDS = {"facts": 25, "certifications": 15, "must_say": 15, "must_not_say": 15}
AI_CONTEXT_TEXT_FIELDS = {"audience": 500, "evidence": 1000, "tone": 40}
# Y/N answers that turn a DEFAULTED claim into a chosen one. Trust badges used to be seeded by the builder
# with "Ships from USA" and "Satisfaction Guarantee" for everybody; a badge is a claim, and a claim nobody
# chose is one nobody stands behind (author, 2026-09-30). Asking makes it the tenant's.
AI_CONTEXT_BOOL_FIELDS = {"ships_from_us", "money_back_badge"}
AI_CONTEXT_FIELDS = (set(AI_CONTEXT_LIST_FIELDS) | set(AI_CONTEXT_TEXT_FIELDS)
                     | AI_CONTEXT_BOOL_FIELDS | {"updated_at"})


def validate_product_ai_context(document: dict[str, Any]) -> None:
    """What the AI is licensed to say about this product (plans/AI_PAGE_BRIEF.md v2 §4).

    Entirely optional: a product with none simply produces a thinner, more cautious page, because the field
    floor refuses any claim the brief does not license. Validated strictly all the same -- these strings end
    up inside a model prompt and then, if they survive the floor, on a public page.
    """
    context = document.get("ai_context")
    if context is None:
        return
    if not isinstance(context, dict):
        raise DocumentValidationError("Product ai_context must be an object.")
    unknown = sorted(set(context) - AI_CONTEXT_FIELDS)
    if unknown:
        raise DocumentValidationError(f"Product ai_context has unsupported fields: {', '.join(unknown)}.")
    for field, limit in AI_CONTEXT_TEXT_FIELDS.items():
        value = context.get(field)
        if value is None:
            continue
        if not isinstance(value, str):
            raise DocumentValidationError(f"Product ai_context.{field} must be a string.")
        if len(value) > limit:
            raise DocumentValidationError(
                f"Product ai_context.{field} must be {limit} characters or fewer.")
    for field, max_items in AI_CONTEXT_LIST_FIELDS.items():
        value = context.get(field)
        if value is None:
            continue
        if not isinstance(value, list):
            raise DocumentValidationError(f"Product ai_context.{field} must be an array.")
        if len(value) > max_items:
            raise DocumentValidationError(
                f"Product ai_context.{field} may hold at most {max_items} entries.")
        for entry in value:
            if not isinstance(entry, str) or not entry.strip():
                raise DocumentValidationError(
                    f"Each Product ai_context.{field} entry must be a non-empty string.")
    for field in sorted(AI_CONTEXT_BOOL_FIELDS):
        optional_bool(context, field, f"Product ai_context.{field}")
    optional_non_negative_int(context, "updated_at", "Product ai_context.updated_at")


def validate_product_lead_capture(document: dict[str, Any]) -> None:
    lead_capture = document.get("lead_capture")
    if document.get("product_intent") == "lead_gen" and not isinstance(lead_capture, dict):
        raise DocumentValidationError("Product lead_capture must be provided for lead generation products.")
    if lead_capture is None:
        return
    if not isinstance(lead_capture, dict):
        raise DocumentValidationError("Product lead_capture must be an object.")
    action = require_enum(
        lead_capture,
        "action",
        LEAD_CAPTURE_ACTIONS,
        "Product lead_capture.action",
    )
    require_string(lead_capture, "title", "Product lead_capture.title")
    require_string(lead_capture, "description", "Product lead_capture.description")
    if action == "register_event":
        # Registering is capturing, plus the session being registered FOR. Without the event the page has
        # nothing to announce and the registration has nothing to point at, so it is required here even
        # though an Event document may legitimately exist with no occurrences scheduled yet.
        require_string(lead_capture, "event_id", "Product lead_capture.event_id")
    if action in {"capture_email", "capture_phone", "capture_email_phone", "register_event"}:
        fields = lead_capture.get("fields")
        if not isinstance(fields, list) or not fields:
            raise DocumentValidationError("Product lead_capture.fields must be a non-empty array for capture actions.")
        for field in fields:
            if not isinstance(field, dict):
                raise DocumentValidationError("Each Product lead_capture.fields item must be an object.")
            require_string(field, "name", "Product lead_capture.fields.name")
            require_string(field, "type", "Product lead_capture.fields.type")
            optional_bool(field, "required", "Product lead_capture.fields.required")
        return
    # Actions that point SOMEWHERE, named explicitly. This used to be the fall-through -- anything that
    # was not a capture action was assumed to need a target -- and that is why `roundup` could not be
    # created at all: it captures nothing and points nowhere, so it landed here and was refused with a
    # message about a field it must never have. Worse, it would not even have reached the message twice:
    # `expected_type[action]` below is a dict lookup with no default, so a second action falling through
    # here raises KeyError and the tenant gets a 500 instead of anything they can read.
    #
    # An action is allowed to belong to NEITHER branch. Listing the target actions says which ones do.
    if action not in TARGET_ACTIONS:
        return
    target = lead_capture.get("target")
    # A Social Page has NO single destination -- its cards are the actions (plans/LEAD_GEN_PAGES.md §8).
    # Demanding one made the tenant nominate a "primary" profile, which the page then rendered as a lone
    # "Learn More" button pointing at one network: the exact bug the lead_social composition exists to undo.
    # Optional rather than forbidden, because products created under the old rule still carry a target and
    # there is no reason to make them invalid -- if one is present its shape is still checked below.
    if target is None and action == "social_redirect":
        return
    if not isinstance(target, dict):
        raise DocumentValidationError("Product lead_capture.target must be an object for target actions.")
    expected_type = {
        "call_number": "phone",
        "external_url": "url",
        "social_redirect": "social",
    }[action]
    if target.get("type") != expected_type:
        raise DocumentValidationError(f"Product lead_capture.target.type must be '{expected_type}'.")
    require_string(target, "value", "Product lead_capture.target.value")
    if action == "social_redirect":
        require_string(target, "platform", "Product lead_capture.target.platform")
    optional_string(target, "open", "Product lead_capture.target.open")


# `open_form` was retired 2026-09-10 (plans/LEAD_GEN_PAGES.md §6, plans/FORM_BUILDER.md §8): its form_id
# was read by nothing and it fell through to a generic email CTA. Zero products used it, so it left no data.
# Shared with the OFFER validator, which carries a denormalised copy of the primary product's action.
# The actions whose whole point is a destination: the product carries a `target` object and the page
# renders a button to it. Kept beside LEAD_CAPTURE_ACTIONS so the two are read together -- a new action
# added there and NOT added here needs neither a target nor capture fields, which is the common case.
TARGET_ACTIONS = frozenset({"call_number", "external_url", "social_redirect"})

LEAD_CAPTURE_ACTIONS = frozenset({
    "capture_email", "capture_phone", "capture_email_phone",
    "call_number", "external_url", "social_redirect",
    # A seat at a scheduled session (plans/WEBINAR.md). A capture action with a DATE attached: it collects
    # the same fields, and the thing that makes it different is the event it registers for.
    "register_event",
    # A listing of the tenant's own landing pages under a headline that counts itself
    # (plans/ROUNDUP_PAGES.md). It captures nothing -- like `external_url` and `social_redirect`, which
    # are already here -- so this enum is in practice "what does this NON-TRANSACTING page do".
    "roundup",
})


# How often a subscription charges. Stripe's four, and the legacy builder offered all four
# (stripe-cart plans/one-time-and-recurring-payment-product-implementation.md §1.3).
RECURRING_INTERVALS = ("day", "week", "month", "year")
# Stripe's own ceiling is one year between charges, so "every 5 years" is not a thing to allow through and
# discover at sync time.
MAX_INTERVAL_COUNT = {"day": 365, "week": 52, "month": 12, "year": 1}
# Stripe caps a Checkout trial at 730 days.
MAX_TRIAL_DAYS = 730


def validate_recurring_price(price: dict[str, Any]) -> None:
    """A recurring price MUST say how often it recurs.

    This rule is the whole reason the bug it fixes could exist. A price saved as `pricing_model: "recurring"`
    with no `recurring` object validated fine, synced to Stripe as a ONE-TIME price, and charged the buyer
    once -- with nothing anywhere saying so. A plausible wrong answer, which is the worst failure shape there
    is (the tip jar shipped the same way; see plans/PAY_WHAT_YOU_WANT.md §1).

    So the interval is required rather than defaulted. Defaulting to "month" here would have been the same
    bug wearing a hat: it would silently pick a billing frequency on the tenant's behalf and charge their
    customers on it.
    """
    recurring = price.get("recurring")
    if not isinstance(recurring, dict) or not recurring.get("interval"):
        raise DocumentValidationError(
            "A recurring price must carry recurring.interval; otherwise it is sold as a one-time charge.")
    require_enum(recurring, "interval", set(RECURRING_INTERVALS), "price.recurring.interval")
    interval = str(recurring["interval"])
    count = recurring.setdefault("interval_count", 1)
    # Decimal, because a price READ BACK from DynamoDB has Decimal("1") here, not 1. Fixtures pass either
    # way, which is how this shipped: a recurring price validated on the way in and then failed validation
    # on the publish path, so the page never rendered and never got its route.
    if not isinstance(count, bool) and isinstance(count, (int, float, Decimal)) and float(count).is_integer():
        count = int(count)
    else:
        raise DocumentValidationError("price.recurring.interval_count must be a whole number.")
    if count < 1 or count > MAX_INTERVAL_COUNT[interval]:
        raise DocumentValidationError(
            f"price.recurring.interval_count must be between 1 and {MAX_INTERVAL_COUNT[interval]} "
            f"for a {interval}ly price.")
    recurring["interval_count"] = count

    # The trial lives on the PRICE document but never on the Stripe Price: Stripe applies trials at the
    # subscription/checkout level, so these are read again when the session is built.
    if price.get("trial_period_days") is not None:
        optional_non_negative_int(price, "trial_period_days", "price.trial_period_days")
        days = int(price["trial_period_days"])
        if days < 1 or days > MAX_TRIAL_DAYS:
            raise DocumentValidationError(
                f"price.trial_period_days must be between 1 and {MAX_TRIAL_DAYS}.")
        # A PAID trial: charged once, up front, as its own line item beside the subscription (the legacy
        # shape). Absent or zero means the trial is free, which is what Stripe's own trial does.
        optional_non_negative_int(price, "trial_price", "price.trial_price")
    elif price.get("trial_price"):
        raise DocumentValidationError(
            "price.trial_price needs price.trial_period_days; a trial fee with no trial is just a surcharge.")


def validate_product_document(document: dict[str, Any]) -> None:
    require_document_fields(document, "product", "product_id")
    require_string(document, "name")
    require_string(document, "default_price_id")
    for legacy_field in ["requires_shipping", "package_dimensions", "local_metadata"]:
        if legacy_field in document:
            raise DocumentValidationError(f"Product {legacy_field} is no longer supported; use the canonical product shape.")
    if "canonical" not in document:
        raise DocumentValidationError("Product canonical must be provided.")
    optional_bool(document, "canonical")
    if "active" in document:
        raise DocumentValidationError("Product active is no longer supported; use status.")
    require_enum(document, "status", {"active", "archived"}, "Product status")
    optional_string(document, "stripe_product_id")
    if document.get("stripe_mode") is not None:
        require_enum(document, "stripe_mode", {"test", "live"})
    optional_string(document, "description")
    # THE ONE-LINE REASON TO BUY, the tenant's own words. Short on purpose: it is printed verbatim beside a
    # product (a Roundup entry's supporting line today) rather than summarised, and a paragraph there reads
    # as a second description. Not `ai_context` -- that structure LICENSES what a generated page may assert;
    # this one supplies the sentence.
    optional_string(document, "selling_point", "Product selling_point", max_length=150)
    if document.get("product_intent") is not None:
        require_enum(document, "product_intent", {"transaction", "lead_gen"}, "Product product_intent")
    optional_string(document, "product_type")
    require_string(document, "product_category", "Product product_category")
    # Both optional: they enrich structured data (sku, itemCondition) and pages without them still render.
    optional_string(document, "sku", "Product sku")
    # COST OF GOODS per unit. Absent means UNKNOWN, not zero -- `optional_non_negative_int` permits 0 for
    # the genuinely free (a digital download with no licence fee), and the two must stay distinguishable
    # because the ledger reports profit only when every line of a sale carries one.
    optional_non_negative_int(document, "unit_cost", "Product unit_cost")
    if document.get("condition") is not None:
        require_enum(document, "condition", set(PRODUCT_CONDITIONS), "Product condition")
    # Merchant-listing identifiers (plans/ON_PAGE_SEO_REQUIREMENTS.md SEO-06). All optional; brand is the
    # manufacturer (Apple) — distinct from the storefront brand. Google matches products by GTIN, or by
    # brand+mpn together. An invalid GTIN is worse than none, so its check digit is validated when present.
    optional_string(document, "brand", "Product brand", max_length=70)
    optional_string(document, "mpn", "Product mpn", max_length=70)
    validate_gtin(document.get("gtin"))
    optional_string_list(document, "images")
    optional_image_dims(document, "Product image_dims")
    optional_image_alts(document, "Product image_alts")
    validate_product_lead_capture(document)
    validate_product_ai_context(document)
    if "tags" not in document:
        raise DocumentValidationError("Product tags must be provided.")
    optional_string_list(document, "tags")
    fulfillment = document.get("fulfillment")
    if not isinstance(fulfillment, dict):
        raise DocumentValidationError("Product fulfillment must be an object.")
    for field in ["requires_shipping", "ship_from", "weight_lb", "dimensions"]:
        if field not in fulfillment:
            raise DocumentValidationError(f"Product fulfillment.{field} must be provided.")
    optional_bool(fulfillment, "requires_shipping", "Product fulfillment.requires_shipping")
    optional_non_negative_number(fulfillment, "weight_lb", "Product fulfillment.weight_lb")
    ship_from = fulfillment.get("ship_from")
    if ship_from is not None and not isinstance(ship_from, dict):
        raise DocumentValidationError("Product fulfillment.ship_from must be an object when provided.")
    # THE DECLARED BOX. `None` is the ordinary case: most products do not ship in a box of their own, and
    # the packer works their parcel out from the item's size together with whatever else is in the order.
    # It used to be mandatory, which is why the builder invented a 10x8x4 default to satisfy it -- a box
    # the tenant never chose, could not see (the fields are hidden unless the product ships alone), and
    # which then outranked the item's real size and weight.
    dimensions = fulfillment.get("dimensions")
    if dimensions is not None:
        if not isinstance(dimensions, dict):
            raise DocumentValidationError("Product fulfillment.dimensions must be an object or null.")
        for field in ["length_in", "width_in", "height_in"]:
            if field not in dimensions:
                raise DocumentValidationError(f"Product fulfillment.dimensions.{field} must be provided.")
            optional_non_negative_number(dimensions, field, f"Product fulfillment.dimensions.{field}")
    # The product's OWN size, distinct from the box above. Optional: a tenant who only ever ships one
    # thing at a time never needs it, and a multi-item order simply falls back to one parcel per item.
    item_dimensions = fulfillment.get("item_dimensions")
    if item_dimensions is not None:
        if not isinstance(item_dimensions, dict):
            raise DocumentValidationError("Product fulfillment.item_dimensions must be an object when provided.")
        for field in ["length_in", "width_in", "height_in"]:
            value = item_dimensions.get(field)
            if value is None:
                continue
            # Zero is refused rather than treated as unknown: a zero-sized item packs into anything and
            # would quietly choose a box far too small for what is actually in it.
            try:
                if float(value) <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                raise DocumentValidationError(
                    f"Product fulfillment.item_dimensions.{field} must be a positive number.") from None
        # What it weighs BARE, distinct from fulfillment.weight_lb (the weight shipped in its own box).
        # Summing the packed weight when several items share one box billed the packaging once per item.
        # Zero is allowed here where the dimensions above refuse it: a genuinely weightless item is
        # implausible but harmless, while a zero-sized one packs into anything.
        optional_non_negative_number(
            item_dimensions, "weight_lb", "Product fulfillment.item_dimensions.weight_lb")

    # A pouch squashes into a padded mailer; a jar of identical dimensions does not. Both default FALSE,
    # and the default is the point: rigid is safe (a mis-flagged rigid item is refused at the counter
    # after the label is paid for), and a declared box that is not opted in must not swallow the rest of
    # the order. See plans/SHIPPING_PROVIDERS.md, "The item/box inversion".
    optional_bool(fulfillment, "compressible", "Product fulfillment.compressible")
    optional_bool(fulfillment, "ships_alone", "Product fulfillment.ships_alone")

    refund_policy = document.get("refund_policy")
    if refund_policy is not None:
        if not isinstance(refund_policy, dict):
            raise DocumentValidationError("Product refund_policy must be an object.")
        optional_string(refund_policy, "source", "Product refund_policy.source")
        require_string(refund_policy, "short_label", "Product refund_policy.short_label")
        require_string(refund_policy, "full_policy", "Product refund_policy.full_policy")
        optional_string(refund_policy, "condition", "Product refund_policy.condition")
        optional_string(refund_policy, "return_method", "Product refund_policy.return_method")
        # The three P8 terms, checked here as they are on the tenant default. The enums above stay loose
        # strings because 29 live products carry a policy written by the old JavaScript literal and
        # tightening them would refuse a document the tenant can no longer edit; these fields cannot exist
        # on one of those, so they can be strict from the start.
        # Imported here rather than at module scope, matching `validate_refund_policies` below: the
        # vocabulary lives in the domain module and this one is imported by it in places.
        from stripe_link.domain.refund_policy import (
            ORIGINAL_SHIPPING_OPTIONS, REFUND_PROCESSING_MAX_DAYS, RESOLUTION_OPTIONS,
            RESTOCKING_FEE_MAX_PERCENT,
        )
        _refund_term_percent(refund_policy, "restocking_fee_percent", RESTOCKING_FEE_MAX_PERCENT,
                             "Product refund_policy.restocking_fee_percent")
        _refund_term_percent(refund_policy, "refund_processing_days", REFUND_PROCESSING_MAX_DAYS,
                             "Product refund_policy.refund_processing_days")
        optional_enum(refund_policy, "original_shipping", set(ORIGINAL_SHIPPING_OPTIONS),
                      "Product refund_policy.original_shipping")
        optional_enum(refund_policy, "resolution", set(RESOLUTION_OPTIONS),
                      "Product refund_policy.resolution")

    sync = document.get("sync")
    if not isinstance(sync, dict):
        raise DocumentValidationError("Product sync must be an object.")
    sync_status = sync.get("status")
    if sync_status is not None and sync_status not in {"pending", "success", "failed", "drift", "not_applicable"}:
        raise DocumentValidationError("Product sync.status must be one of: failed, not_applicable, pending, success, or null.")
    optional_non_negative_int(sync, "last_synced_at", "Product sync.last_synced_at")
    optional_string(sync, "error", "Product sync.error")

    digital_asset = document.get("digital_asset")
    if digital_asset is not None:
        if not isinstance(digital_asset, dict):
            raise DocumentValidationError("Product digital_asset must be an object.")
        require_string(digital_asset, "asset_id", "Product digital_asset.asset_id")
        require_string(digital_asset, "bucket_key", "Product digital_asset.bucket_key")
        require_string(digital_asset, "filename", "Product digital_asset.filename")

    prices = document.get("prices")
    if not isinstance(prices, list) or not prices:
        raise DocumentValidationError("Product prices must be a non-empty array.")

    price_ids = set()
    for price in prices:
        if not isinstance(price, dict):
            raise DocumentValidationError("Each product price must be an object.")
        for field in ["price_id", "currency"]:
            require_string(price, field, f"price.{field}")
        optional_string(price, "stripe_price_id", "price.stripe_price_id")
        pricing_model = price.setdefault("pricing_model", "one_time")
        if pricing_model not in {"one_time", "recurring", "customer_chooses"}:
            raise DocumentValidationError("price.pricing_model must be one of: customer_chooses, one_time, recurring.")
        if pricing_model == "customer_chooses":
            # A TIP JAR. unit_amount is not the answer here -- the buyer picks -- so the price must offer at
            # least one way to pick. Without this a customer_chooses price validates while being unusable,
            # which is how the half-imported version shipped: it saved, and then sold at whatever the tenant
            # happened to type in the Sales price field.
            optional_non_negative_int(price, "unit_amount", "price.unit_amount")
            # min_amount/max_amount are deliberately NOT validated: they are overwritten below with the
            # platform's range, so whatever arrived in them never reaches a document.
            optional_non_negative_int(price, "suggested_amount", "price.suggested_amount")
            optional_bool(price, "allow_custom", "price.allow_custom")
            optional_bool(price, "allow_recurring", "price.allow_recurring")
            optional_bool(price, "allow_one_time", "price.allow_one_time")
            # A jar that takes neither a one-off nor a repeating tip takes nothing. allow_one_time defaults
            # to true, so this can only be reached by turning it off without turning recurring on.
            if not tips.allows_one_time(price) and not price.get("allow_recurring"):
                raise DocumentValidationError(
                    "A tip jar must accept a one-time tip, a recurring one, or both.")
            if price.get("recurring_interval") is not None:
                require_enum(price, "recurring_interval", tips.INTERVALS, "price.recurring_interval")
            presets = price.get("presets")
            # The buttons sit in one row, and "enter your own" takes one of the places when it is offered.
            cap = tips.max_presets(bool(price.get("allow_custom")))
            if presets is not None:
                if not isinstance(presets, list) or len(presets) > cap:
                    raise DocumentValidationError(
                        f"price.presets must be an array of at most {cap} amounts.")
                # tips.whole_amount, not isinstance(int): a stored document's numbers are Decimals, and an
                # int-only check refused every tip jar that had been through the table -- which meant no
                # artifact, and a published page that 404'd.
                for index, amount in enumerate(presets):
                    if tips.whole_amount(amount) is None:
                        raise DocumentValidationError(
                            f"price.presets[{index}] must be a non-negative integer amount.")
                presets = [tips.whole_amount(amount) for amount in presets]
                price["presets"] = presets
                if len(set(presets)) != len(presets):
                    raise DocumentValidationError("price.presets must not repeat an amount.")
            # presets are what the TENANT keys; preset_charges is what the buyer pays for each, in the same
            # order (§5e). Stored rather than derived because the renderer has no billing config -- so the
            # two must line up here, or a card would display one preset's price against another's.
            charges = price.get("preset_charges")
            if charges is not None:
                if not isinstance(charges, list) or len(charges) != len(presets or []):
                    raise DocumentValidationError(
                        "price.preset_charges must carry one charged amount per entry in price.presets.")
                for index, amount in enumerate(charges):
                    if tips.whole_amount(amount) is None:
                        raise DocumentValidationError(
                            f"price.preset_charges[{index}] must be a non-negative integer amount.")
                    charges[index] = amount = tips.whole_amount(amount)
                    if amount < sorted(presets or [])[index]:
                        raise DocumentValidationError(
                            f"price.preset_charges[{index}] is less than the amount the tenant keeps; fees "
                            "are added to a tip, never taken off the buyer's side.")
            # Migration comfort: a legacy suggested_amount counts as a way to pick until it is folded into
            # presets, so existing documents keep validating.
            has_choice = bool(presets) or price.get("allow_custom") or price.get("suggested_amount")
            if not has_choice:
                raise DocumentValidationError(
                    "A customer_chooses price must offer presets or allow a custom amount; otherwise the "
                    "customer has nothing to choose.")
            # The range belongs to the PLATFORM, not the tenant (author, 2026-09-13): a floor Stripe will
            # actually charge, and a ceiling that keeps a mistyped amount from becoming a dispute. So it is
            # SET here rather than checked -- whatever the client sent is overwritten, which is the only way
            # "the tenant cannot change it" survives a request the builder did not make.
            minimum, maximum = tips.MIN_AMOUNT, tips.MAX_AMOUNT
            price["min_amount"], price["max_amount"] = minimum, maximum
            for index, amount in enumerate(presets or []):
                if amount < minimum:
                    raise DocumentValidationError(f"price.presets[{index}] is below the {minimum} minimum.")
                if amount > maximum:
                    raise DocumentValidationError(f"price.presets[{index}] is above the {maximum} maximum.")
        else:
            if price.get("unit_amount") is None:
                raise DocumentValidationError("price.unit_amount must be provided unless pricing_model is customer_chooses.")
            optional_non_negative_int(price, "unit_amount", "price.unit_amount")
            if pricing_model == "recurring":
                validate_recurring_price(price)
        require_positive_int(price, "quantity", "price.quantity")
        if "label" in price:
            raise DocumentValidationError("price.label is no longer supported; labels belong on offer items.")
        if "nickname" in price:
            raise DocumentValidationError("price.nickname is no longer supported.")
        if "product_id" in price:
            raise DocumentValidationError("price.product_id is redundant; product prices inherit the parent product_id.")
        if "stripe_mode" in price:
            raise DocumentValidationError("price.stripe_mode is redundant; product prices inherit the parent stripe_mode.")
        if "active" in price:
            raise DocumentValidationError("price.active is no longer supported; use product status for lifecycle state.")
        optional_string(price, "context", "price.context")
        optional_string(price, "badge", "price.badge")
        optional_string(price, "description", "price.description")
        optional_string(price, "image_url", "price.image_url")
        optional_non_negative_int(price, "discount_pct", "price.discount_pct")
        optional_non_negative_int(price, "compare_at_unit_amount", "price.compare_at_unit_amount")
        optional_non_negative_int(price, "tenant_keyed_amount", "price.tenant_keyed_amount")
        # POSTAGE FOLDED INTO A BUMP'S PRICE, and ONLY a bump's. An order bump is ticked on Stripe's
        # hosted page after `shipping_options` are already fixed, so its size never reaches the postage
        # quote and the tenant absorbs whatever bigger box it forces (49c on a real order, 734c with five
        # units -- measured 2026-10-05). This is the amount that covers it, charged only to the buyers who
        # take the bump.
        #
        # Restricted to the `order_bump` context because that restriction is the SAFETY PROPERTY, not
        # tidiness: any other price can be bought as an ordinary cart line, and an ordinary cart line is
        # already inside the live shipping quote. Folding postage into one would bill it twice.
        optional_non_negative_int(price, "shipping_surcharge", "price.shipping_surcharge")
        if int(price.get("shipping_surcharge") or 0) and price.get("context") != ORDER_BUMP_CONTEXT:
            raise DocumentValidationError(
                "price.shipping_surcharge is only valid on an order_bump price; any other price is "
                "already covered by the cart's shipping quote, so folding shipping in would charge it twice.")
        # WHETHER A BUYER MAY TAKE MORE THAN ONE of this add-on. Absent means yes (the default the author
        # chose, 2026-12-10); only `false` is stored. A bump-only setting, like the surcharge above.
        if "allow_multiple" in price:
            if not isinstance(price["allow_multiple"], bool):
                raise DocumentValidationError("price.allow_multiple must be true or false.")
            if price.get("context") != ORDER_BUMP_CONTEXT:
                raise DocumentValidationError("price.allow_multiple is only valid on an order_bump price.")
        validate_price_fee_breakdown(price.get("fee_breakdown"), "price.fee_breakdown")
        if len(price.get("currency", "")) != 3 or price.get("currency", "") != price.get("currency", "").lower():
            raise DocumentValidationError("price.currency must be a lowercase 3-letter currency code.")
        if price.get("price_id") in price_ids:
            raise DocumentValidationError(f"Duplicate product price_id '{price.get('price_id')}'.")
        price_ids.add(price.get("price_id"))

    if document.get("default_price_id") not in price_ids:
        raise DocumentValidationError("Product default_price_id must reference one of its prices.")


def validate_offer_funnel(document: dict[str, Any]) -> None:
    """The optional in-offer funnel: order_bumps (pre-purchase optional_items) + upsells/downsells
    (post-purchase one-click). Each entry references a product + one of its prices (plans/SALES_FUNNELS.md P2)."""
    funnel = document.get("funnel")
    if funnel is None:
        return
    if not isinstance(funnel, dict):
        raise DocumentValidationError("Offer funnel must be an object.")
    for key in ("order_bumps", "upsells", "downsells"):
        entries = funnel.get(key)
        if entries is None:
            continue
        if not isinstance(entries, list):
            raise DocumentValidationError(f"Offer funnel {key} must be an array.")
        for entry in entries:
            if not isinstance(entry, dict):
                raise DocumentValidationError(f"Each offer funnel {key} entry must be an object.")
            require_string(entry, "product_id", f"offer funnel {key} product_id")
            require_string(entry, "price_id", f"offer funnel {key} price_id")


def _validate_selectable_prices(item: dict[str, Any], *, require_quantity: bool) -> None:
    """The options an item offers the buyer, and the one shown checked.

    Shared by products and services. A service option carries no quantity -- one booking is one booking --
    which is the only difference between the two.
    """
    selectable_prices = item.get("selectable_prices")
    if not isinstance(selectable_prices, list) or not selectable_prices:
        raise DocumentValidationError("selectable_prices must be a non-empty array.")
    selectable_price_ids = set()
    for price in selectable_prices:
        if not isinstance(price, dict):
            raise DocumentValidationError("Each selectable price must be an object.")
        require_string(price, "price_id", "selectable price price_id")
        if require_quantity:
            require_positive_int(price, "quantity", "selectable price quantity")
        optional_string(price, "label", "selectable price label")
        optional_string(price, "badge", "selectable price badge")
        optional_string(price, "description", "selectable price description")
        optional_string(price, "image_url", "selectable price image_url")
        optional_non_negative_int(price, "display_discount_pct", "selectable price display_discount_pct")
        if price.get("price_id") in selectable_price_ids:
            raise DocumentValidationError(f"Duplicate selectable price_id '{price.get('price_id')}'.")
        selectable_price_ids.add(price.get("price_id"))
    if not selectable_price_ids:
        raise DocumentValidationError("selectable_prices must include at least one price_id.")
    if item.get("default_price_id") not in selectable_price_ids:
        raise DocumentValidationError("default_price_id must reference one of selectable_prices.")


def _validate_offer_item(document: dict[str, Any], item: dict[str, Any]) -> None:
    """Validate one product/service line — the price/product rules shared by a legacy item and a purchase
    opportunity (they carry the same product_id/service_id + price_id or selectable_prices shape)."""
    if not isinstance(item, dict):
        raise DocumentValidationError("Each offer item must be an object.")
    # An item references exactly one of a product or a service (STORY-2.1).
    has_product = bool(item.get("product_id"))
    has_service = bool(item.get("service_id"))
    if has_product == has_service:
        raise DocumentValidationError("Offer item must reference exactly one of product_id or service_id.")
    if has_service:
        require_string(item, "service_id", "offer item service_id")
        # A service used to be refused selectable_prices outright. It now takes the SAME either/or a product
        # does: one fixed price, or the options the buyer picks between -- a single session beside a plan.
        # Both at once is still refused, because then two fields answer "what does this sell" and nothing
        # makes them agree (plans/SERVICE_CHOICE.md).
        service_has_fixed_price = bool(item.get("price_id"))
        service_has_options = bool(item.get("selectable_prices"))
        if service_has_fixed_price == service_has_options:
            raise DocumentValidationError(
                "Service offer item must use either price_id or selectable_prices, but not both.")
        if service_has_options:
            _validate_selectable_prices(item, require_quantity=False)
        else:
            require_string(item, "price_id", "offer item price_id")
        require_positive_int(item, "quantity", "offer item quantity")
        if item.get("booking_flow") is not None:
            require_enum(item, "booking_flow", {"book_then_pay", "pay_then_book"}, "offer item booking_flow")
        if document.get("product_intent") != "transaction":
            raise DocumentValidationError("Service offer items require product_intent 'transaction'.")
        optional_string(item, "presentation_context", "offer item presentation_context")
        return
    require_string(item, "product_id", "offer item product_id")
    optional_string(item, "presentation_context", "offer item presentation_context")
    has_fixed_price = bool(item.get("price_id"))
    has_selectable_prices = bool(item.get("selectable_prices"))
    if has_fixed_price == has_selectable_prices:
        raise DocumentValidationError("Offer item must use either price_id or selectable_prices, but not both.")
    if has_fixed_price:
        require_string(item, "price_id", "offer item price_id")
        require_positive_int(item, "quantity", "offer item quantity")
    if has_selectable_prices:
        _validate_selectable_prices(item, require_quantity=True)


def validate_purchase_opportunities(document: dict[str, Any], opportunities: list[Any]) -> None:
    """Validate the normalized offer model (plans/OFFER_MODEL_REDESIGN.md): each opportunity carries a stage,
    an optional placement, and one product/service line (validated by _validate_offer_item)."""
    for opp in opportunities:
        if not isinstance(opp, dict):
            raise DocumentValidationError("Each purchase opportunity must be an object.")
        # `post_registration`: the one paid thing a registration offer shows the moment someone registers
        # (plans/WEBINAR_SALES.md P1). It was derived, rendered and attributed long before this accepted
        # it, so an offer carrying one could not be saved at all.
        require_enum(opp, "stage", {"landing", "checkout", "post_purchase", "post_registration"},
                     "purchase opportunity stage")
        placement = opp.get("placement")
        if placement is not None:
            if not isinstance(placement, dict):
                raise DocumentValidationError("Purchase opportunity placement must be an object.")
            if placement.get("surface") is not None:
                require_enum(placement, "surface", {"primary", "order_bump", "upsell", "downsell"}, "opportunity placement surface")
            if placement.get("strategy") not in (None, "", "single", "carousel", "sequence"):
                raise DocumentValidationError("Opportunity placement strategy must be 'single', 'carousel', or 'sequence'.")
        _validate_offer_item(document, opp)


def validate_offer_shipping(shipping: Any) -> None:
    """What outbound shipping costs the BUYER (plans/SHIPPING_CHARGES.md).

    `mode` is accepted but not required, because it is DERIVED from the options
    (`domain/shipping_charges.mode_for`). A stored summary of other fields is a second place for the same fact
    to be wrong, which is the failure this plan's sibling REFUND_POLICY.md exists to fix -- so a stored `mode`
    that contradicts its own options is refused rather than quietly believed.
    """
    if shipping is None:
        return
    from stripe_link.domain.shipping_charges import (
        CHARGED, FREE, MAX_OPTIONS, PER_ITEM, PRICING_KINDS, TAX_BEHAVIOURS, mode_for,
    )

    if not isinstance(shipping, dict):
        raise DocumentValidationError("Offer shipping must be an object.")
    if shipping.get("mode") is not None:
        require_enum(shipping, "mode", {CHARGED, FREE}, "Offer shipping.mode")
    optional_non_negative_int(shipping, "free_above_amount", "Offer shipping.free_above_amount")

    options = shipping.get("options")
    if options is not None:
        if not isinstance(options, list):
            raise DocumentValidationError("Offer shipping.options must be an array.")
        # Stripe rejects a session carrying more than 5 shipping_options, and a refused session is a lost
        # sale. Caught here so a tenant is told at save time rather than a buyer at the pay button.
        if len(options) > MAX_OPTIONS:
            raise DocumentValidationError(
                f"Offer shipping.options cannot exceed {MAX_OPTIONS}; Stripe Checkout accepts no more.")
        labels = set()
        for index, option in enumerate(options):
            if not isinstance(option, dict):
                raise DocumentValidationError(f"Offer shipping.options[{index}] must be an object.")
            label = require_string(option, "label", f"Offer shipping.options[{index}].label")
            if label in labels:
                # Two identically named options are indistinguishable on the checkout page, so a buyer
                # choosing between them is choosing at random.
                raise DocumentValidationError(
                    f"Offer shipping.options[{index}] repeats the label '{label}'.")
            labels.add(label)
            if option.get("amount") is None:
                raise DocumentValidationError(f"Offer shipping.options[{index}].amount is required.")
            optional_non_negative_int(option, "amount", f"Offer shipping.options[{index}].amount")
            optional_string(option, "service_token", f"Offer shipping.options[{index}].service_token")
            optional_string(option, "carrier", f"Offer shipping.options[{index}].carrier")
            optional_string(option, "tax_code", f"Offer shipping.options[{index}].tax_code")
            if option.get("kind") is not None:
                require_enum(option, "kind", set(PRICING_KINDS), f"Offer shipping.options[{index}].kind")
            if option.get("tax_behavior") is not None:
                require_enum(option, "tax_behavior", set(TAX_BEHAVIOURS),
                             f"Offer shipping.options[{index}].tax_behavior")
            optional_non_negative_int(option, "first_item_amount",
                                      f"Offer shipping.options[{index}].first_item_amount")
            if option.get("first_item_amount") is not None and str(option.get("kind") or "flat") != PER_ITEM:
                # A first-item price on a flat rate is silently ignored by the calculator, which means the
                # tenant typed a number that does nothing. Refused rather than dropped.
                raise DocumentValidationError(
                    f"Offer shipping.options[{index}].first_item_amount only applies when kind is "
                    f"'{PER_ITEM}'.")
            for field in ("transit_days_min", "transit_days_max"):
                optional_non_negative_int(option, field, f"Offer shipping.options[{index}].{field}")
            low, high = option.get("transit_days_min"), option.get("transit_days_max")
            if low is not None and high is not None and int(high) < int(low):
                raise DocumentValidationError(
                    f"Offer shipping.options[{index}] has transit_days_max below transit_days_min.")

    stored_mode = str(shipping.get("mode") or "")
    if stored_mode:
        derived = mode_for({"shipping": shipping})
        if stored_mode != derived:
            raise DocumentValidationError(
                f"Offer shipping.mode says '{stored_mode}' but its options are '{derived}'. "
                f"mode is a summary of the options, not an independent setting.")


def validate_offer_document(document: dict[str, Any]) -> None:
    require_document_fields(document, "offer", "offer_id")
    ui_only_fields = sorted(field for field in OFFER_UI_ONLY_FIELDS if field in document)
    if ui_only_fields:
        raise DocumentValidationError(f"Offer contains UI-only fields: {', '.join(ui_only_fields)}.")
    require_string(document, "name")
    if document.get("status") is not None:
        require_enum(document, "status", {"draft", "active", "archived"}, "Offer status")
    require_enum(document, "product_intent", {"transaction", "lead_gen"}, "Offer product_intent")
    validate_offer_shipping(document.get("shipping"))
    # Denormalised from the primary product so the composer can tell the four lead shapes apart --
    # compose_page() gets the offer, never its products (plans/LEAD_GEN_PAGES.md §7).
    if document.get("lead_capture_action") is not None:
        require_enum(document, "lead_capture_action", LEAD_CAPTURE_ACTIONS, "Offer lead_capture_action")
    require_enum(document, "stripe_mode", {"test", "live"}, "Offer stripe_mode")
    # offer_type drives landing-page rendering: single/bundle -> pick-one price selector; listicle -> a
    # carousel of the offer's items, each add-to-cart (plans/LISTICLE_AND_CART.md). Optional, default single.
    if document.get("offer_type") is not None:
        require_enum(document, "offer_type", {"single", "bundle", "listicle", "social_media"}, "Offer offer_type")
    if document.get("context") is not None:
        require_enum(document, "context", {"standard", "sale", "flash_sale", "upsell", "downsell", "order_bump"}, "Offer context")
    # The Offer coordinates how its scheduled services are delivered (single_visit collapses them
    # into one appointment; separate_visits gives each its own). Optional; defaults to single_visit.
    if document.get("service_booking_mode") is not None:
        require_enum(document, "service_booking_mode", {"single_visit", "separate_visits"}, "Offer service_booking_mode")
    # Several services in one offer has always meant a BUNDLE -- all of them charged, the visit(s)
    # coordinated by service_booking_mode above. "choice" is the other reading: the buyer picks ONE.
    # Absent means bundle, so every offer written before this existed keeps its meaning untouched
    # (plans/SERVICE_CHOICE.md).
    if document.get("service_selection") is not None:
        require_enum(document, "service_selection", {"bundle", "choice"}, "Offer service_selection")
    if document.get("default_service_id") is not None:
        require_string(document, "default_service_id", "Offer default_service_id")
    validate_offer_funnel(document)
    # New model (purchase_opportunities) is the source of truth when present; otherwise validate legacy items.
    # An offer must carry one or the other (plans/OFFER_MODEL_REDESIGN.md).
    opportunities = document.get("purchase_opportunities")
    if isinstance(opportunities, list) and opportunities:
        validate_purchase_opportunities(document, opportunities)
    elif str(document.get("offer_type") or "") == "social_media":
        # A link-in-bio page is a ZERO-PRIMARY-OFFER page (plans/SOCIAL_MEDIA_PAGES.md §2): identity header
        # plus a grid whose cards each resolve their OWN offer. It genuinely has no conversion of its own,
        # so requiring an item would mean inventing one -- a $0 phantom product sitting in the tenant's
        # catalogue forever, or borrowing a real offer the page is not about and emitting false Product
        # markup. Both were considered and rejected 2026-09-09; an empty offer is the honest encoding.
        #
        # Safe because the read path already degrades rather than assuming: landing_presentation returns
        # kind="none", first_offer_product returns {}, stage_opportunities yields nothing.
        items = document.get("items")
        if isinstance(items, list):
            for item in items:
                _validate_offer_item(document, item)
    else:
        items = document.get("items")
        if not isinstance(items, list) or not items:
            raise DocumentValidationError("Offer must have purchase_opportunities or a non-empty items array.")
        for item in items:
            _validate_offer_item(document, item)

    discount = document.get("discount")
    if not isinstance(discount, dict):
        raise DocumentValidationError("Offer discount must be an object.")
    discount_mode = require_enum(discount, "mode", {"none", "auto", "coupon_code", "promotion_code"}, "Offer discount.mode")
    if document.get("product_intent") == "lead_gen" and discount_mode != "none":
        raise DocumentValidationError("Lead generation offers cannot include payment discounts.")
    if discount_mode == "coupon_code":
        require_string(discount, "coupon_id", "Offer discount.coupon_id")
    if discount_mode == "promotion_code":
        require_string(discount, "promotion_code", "Offer discount.promotion_code")
    if discount_mode == "auto":
        require_enum(discount, "type", {"percent", "fixed"}, "Offer discount.type")
        optional_non_negative_number(discount, "value", "Offer discount.value")
        require_enum(discount, "duration", {"once", "repeating", "forever"}, "Offer discount.duration")
        optional_bool(discount, "first_time_only", "Offer discount.first_time_only")
        if discount.get("type") == "fixed":
            currency = require_string(discount, "currency", "Offer discount.currency")
            if len(currency) != 3 or currency != currency.lower():
                raise DocumentValidationError("Offer discount.currency must be a lowercase 3-letter currency code.")
        if discount.get("duration") == "repeating":
            require_positive_int(discount, "duration_months", "Offer discount.duration_months")

    checkout = document.get("checkout")
    if document.get("product_intent") == "transaction":
        if not isinstance(checkout, dict):
            raise DocumentValidationError("Offer checkout must be an object.")
        require_enum(checkout, "mode", {"payment", "subscription"}, "Offer checkout.mode")
        optional_bool(checkout, "allow_promotion_codes", "Offer checkout.allow_promotion_codes")
        if checkout.get("phone_number_collection") is not None:
            require_enum(checkout, "phone_number_collection", {"inherit", "enabled", "disabled"}, "Offer checkout.phone_number_collection")
        metadata = checkout.get("metadata")
        if metadata is not None and not isinstance(metadata, dict):
            raise DocumentValidationError("Offer checkout.metadata must be an object.")
    elif checkout is not None:
        raise DocumentValidationError("Lead generation offers must not include checkout.")

    eligibility = document.get("eligibility")
    if eligibility is not None:
        if not isinstance(eligibility, dict):
            raise DocumentValidationError("Offer eligibility must be an object.")
        optional_bool(eligibility, "requires_prior_purchase", "Offer eligibility.requires_prior_purchase")
        optional_string_list(eligibility, "allowed_price_contexts", "Offer eligibility.allowed_price_contexts")

    presentation = document.get("presentation")
    if presentation is not None:
        if not isinstance(presentation, dict):
            raise DocumentValidationError("Offer presentation must be an object.")
        optional_string(presentation, "headline", "Offer presentation.headline")
        optional_string(presentation, "subheadline", "Offer presentation.subheadline")
        optional_string(presentation, "badge", "Offer presentation.badge")
        optional_string(presentation, "cta_label", "Offer presentation.cta_label")
        # The brand shown on the page. Optional; the tenant picks one of their business's brand names, else
        # the renderer falls back to the business name, then the product name — never the internal offer name.
        optional_string(presentation, "brand", "Offer presentation.brand")
        optional_string(presentation, "hero_image_url", "Offer presentation.hero_image_url")
        cta = presentation.get("cta")
        if cta is not None:
            if not isinstance(cta, dict):
                raise DocumentValidationError("Offer presentation.cta must be an object.")
            # No "download": a bridge page's button redirects (author, 2026-09-17). Nothing produced this
            # type but an extension sniff on a typed URL, and no stored offer carried it (both tables checked
            # before removing). Real file delivery is the page ribbon's download action.
            require_enum(cta, "type", {"buy", "call", "email", "external", "booking", "appointment"}, "Offer presentation.cta.type")
            optional_string(cta, "label", "Offer presentation.cta.label")
            optional_string(cta, "target", "Offer presentation.cta.target")
        # How the after-registration offer is illustrated. Absent = the product's own picture.
        after_registering = presentation.get("post_registration")
        if after_registering is not None:
            if not isinstance(after_registering, dict):
                raise DocumentValidationError("Offer presentation.post_registration must be an object.")
            if after_registering.get("image") is not None:
                require_enum(after_registering, "image", POST_REGISTRATION_IMAGE_SOURCES,
                             "Offer presentation.post_registration.image")
            optional_string(after_registering, "image_url", "Offer presentation.post_registration.image_url",
                            max_length=2048)
            image_url = str(after_registering.get("image_url") or "")
            if image_url and not image_url.startswith("https://"):
                raise DocumentValidationError("Offer presentation.post_registration.image_url must be an https URL.")
            if after_registering.get("image") == "custom" and not image_url:
                raise DocumentValidationError(
                    "Offer presentation.post_registration.image_url is required when image is custom.")
    optional_image_dims(document, "Offer image_dims")
    optional_image_alts(document, "Offer image_alts")
    # Server-owned denormalized cache of the OfferSemanticModel (plans/OFFER_SEMANTIC_P4.md). Reserved now
    # (P4.0); the WRITE path lands with the AI enrichment tier. Validated when present so a persisted cache is
    # always well-formed — the dashboard never sends it (it is server-authoritative).
    if document.get("semantic_model") is not None:
        validate_semantic_model(document["semantic_model"])


def validate_coupon_grant_document(document: dict[str, Any]) -> None:
    """One recipient's own code for a campaign coupon (plans/COUPONS_COMPLETION.md C5).

    The grant is a SEPARATE record from the coupon, and deliberately so: checkout resolves a code by
    reading the coupon table, so making every recipient a coupon document would add their number to every
    checkout of every page, forever. `grant_id` IS the code, so a lookup is a direct read.
    """
    require_document_fields(document, "coupon_grant", "grant_id")
    require_string(document, "coupon_id", "Grant coupon_id")
    require_string(document, "stripe_promo_code_id", "Grant stripe_promo_code_id")
    require_string(document, "stripe_customer_id", "Grant stripe_customer_id")
    code = require_string(document, "code", "Grant code")
    if not re.match(r"^[A-Z0-9_-]+$", code):
        raise DocumentValidationError("Grant code must contain only uppercase letters, numbers, underscores, or hyphens.")
    if str(document.get("grant_id") or "") != code:
        raise DocumentValidationError("Grant grant_id must equal its code — the code is how checkout finds it.")
    require_string(document, "email", "Grant email")
    require_enum(document, "stripe_mode", {"test", "live"}, "Grant stripe_mode")
    require_enum(document, "status", {"active", "inactive"}, "Grant status")
    # Optional by design: a targeted code is bound to one customer whether or not it is capped.
    if document.get("max_redemptions") is not None:
        require_positive_int(document, "max_redemptions", "Grant max_redemptions")


def validate_coupon_redemption_document(document: dict[str, Any]) -> None:
    """One durable redemption of a coupon (plans/COUPONS_COMPLETION.md — Option B slice 1).

    `redemption_id` is derived from the checkout session, so it carries the idempotency: two copies of one
    Stripe event produce the same id and the second is refused by the database, not by a guess about
    delivery.
    """
    require_document_fields(document, "coupon_redemption", "redemption_id")
    require_string(document, "coupon_id", "Redemption coupon_id")
    require_string(document, "code", "Redemption code")
    session_id = require_string(document, "checkout_session_id", "Redemption checkout_session_id")
    if str(document.get("redemption_id") or "") != f"redemption_{session_id}":
        raise DocumentValidationError(
            "Redemption redemption_id must be derived from its checkout_session_id — that is what makes a "
            "replayed webhook collide instead of counting twice."
        )
    require_enum(document, "stripe_mode", {"test", "live"}, "Redemption stripe_mode")
    optional_non_negative_int(document, "discount_amount", "Redemption discount_amount")
    optional_non_negative_int(document, "qualifying_amount", "Redemption qualifying_amount")
    require_positive_int(document, "redeemed_at", "Redemption redeemed_at")


def _is_platform_evaluated(document: dict[str, Any]) -> bool:
    """Whether WE evaluate this coupon rather than Stripe (Option B). Mirrors
    `stripe_link.domain.coupon_rules.is_platform_evaluated`, kept here so the document module stays
    dependency-free -- the list of types is one line and the two are tested against each other."""
    return str(((document or {}).get("discount") or {}).get("type") or "") in ("tiered",)


def _validate_coupon_tiers(discount: dict[str, Any]) -> None:
    """A spend-threshold ladder: "spend $100 get 20%, spend $250 get 30%" (Option B)."""
    tiers = discount.get("tiers")
    if not isinstance(tiers, list) or not tiers:
        raise DocumentValidationError("Coupon discount.tiers must be a non-empty array for a tiered discount.")
    seen_thresholds = set()
    for index, tier in enumerate(tiers):
        label = f"Coupon discount.tiers[{index}]"
        require_object(tier, label)
        optional_non_negative_int(tier, "min_subtotal", f"{label}.min_subtotal")
        if tier.get("min_subtotal") is None:
            raise DocumentValidationError(f"{label}.min_subtotal is required.")
        percent = tier.get("percent")
        if not isinstance(percent, (int, float, Decimal)) or isinstance(percent, bool):
            raise DocumentValidationError(f"{label}.percent must be a number.")
        if not (Decimal("0") < Decimal(str(percent)) <= Decimal("100")):
            raise DocumentValidationError(f"{label}.percent must be greater than 0 and at most 100.")
        threshold = int(tier.get("min_subtotal"))
        if threshold in seen_thresholds:
            # Two tiers at one threshold means the ladder has no defined answer at that amount.
            raise DocumentValidationError(f"{label}.min_subtotal repeats an earlier tier's threshold.")
        seen_thresholds.add(threshold)


def validate_coupon_document(document: dict[str, Any]) -> None:
    require_document_fields(document, "coupon", "coupon_id")
    # A PLATFORM-EVALUATED rule (Option B) has no durable Stripe objects to name: its discount depends on
    # the cart, so the Stripe Coupon is created per checkout and thrown away. Requiring ids it cannot have
    # would have forced a placeholder, and a placeholder id is how `sync.status` became a fiction the first
    # time (plans/COUPONS_COMPLETION.md).
    if not _is_platform_evaluated(document):
        require_string(document, "stripe_coupon_id", "Coupon stripe_coupon_id")
        require_string(document, "stripe_promo_code_id", "Coupon stripe_promo_code_id")
    code = require_string(document, "code", "Coupon code")
    if not re.match(r"^[A-Z0-9_-]+$", code):
        raise DocumentValidationError("Coupon code must contain only uppercase letters, numbers, underscores, or hyphens.")
    optional_string(document, "name", "Coupon name")
    require_enum(document, "stripe_mode", {"test", "live"}, "Coupon stripe_mode")
    require_enum(document, "status", {"active", "inactive", "expired", "fully_redeemed"}, "Coupon status")
    if document.get("canonical") is not True:
        raise DocumentValidationError("Coupon canonical must be true.")

    discount = require_object(document.get("discount"), "Coupon discount")
    discount_type = require_enum(discount, "type", {"percent", "fixed", "tiered"}, "Coupon discount.type")
    optional_non_negative_number(discount, "value", "Coupon discount.value")
    if discount_type == "percent" and Decimal(str(discount.get("value", 0))) > 100:
        raise DocumentValidationError("Coupon percent discount.value cannot exceed 100.")
    if discount_type == "fixed":
        currency = require_string(discount, "currency", "Coupon discount.currency")
        if len(currency) != 3 or currency != currency.lower():
            raise DocumentValidationError("Coupon discount.currency must be a lowercase 3-letter currency code.")
    if discount_type == "tiered":
        _validate_coupon_tiers(discount)
    require_enum(discount, "duration", {"once", "repeating", "forever"}, "Coupon discount.duration")
    if discount.get("duration") == "repeating":
        require_positive_int(discount, "duration_months", "Coupon discount.duration_months")
    if discount_type == "tiered" and discount.get("duration") != "once":
        # The Stripe Coupon that carries a tiered discount exists for ONE checkout, so "repeating" and
        # "forever" have nothing to attach to -- there is no durable object for a later cycle to reuse.
        raise DocumentValidationError("Coupon discount.duration must be 'once' for a tiered discount.")

    restrictions = require_object(document.get("restrictions"), "Coupon restrictions")
    optional_non_negative_int(restrictions, "expires_at", "Coupon restrictions.expires_at")
    for field in ["max_redemptions", "max_redemptions_per_customer"]:
        value = restrictions.get(field)
        if value is not None:
            require_positive_int(restrictions, field, f"Coupon restrictions.{field}")
    optional_bool(restrictions, "first_time_only", "Coupon restrictions.first_time_only")
    optional_non_negative_int(restrictions, "minimum_amount", "Coupon restrictions.minimum_amount")
    if restrictions.get("minimum_amount") is not None:
        currency = require_string(restrictions, "minimum_amount_currency", "Coupon restrictions.minimum_amount_currency")
        if len(currency) != 3 or currency != currency.lower():
            raise DocumentValidationError("Coupon restrictions.minimum_amount_currency must be a lowercase 3-letter currency code.")

    applies_to_offer_ids = document.get("applies_to_offer_ids")
    if not isinstance(applies_to_offer_ids, list):
        raise DocumentValidationError("Coupon applies_to_offer_ids must be an array.")
    if any(not isinstance(offer_id, str) or not offer_id.strip() for offer_id in applies_to_offer_ids):
        raise DocumentValidationError("Coupon applies_to_offer_ids must contain only non-empty strings.")

    # ELIGIBILITY (above) is "may this code be used on this offer at all". SCOPE (here) is "which products
    # in the cart it discounts" -- a different question, and the one Stripe's `applies_to.products`
    # answers. Optional and absent by default: an empty list means the whole cart, which is what every
    # coupon created before 2026-09-23 carries. See plans/COUPONS_COMPLETION.md, Option A.
    applies_to_product_ids = document.get("applies_to_product_ids")
    if applies_to_product_ids is not None:
        if not isinstance(applies_to_product_ids, list):
            raise DocumentValidationError("Coupon applies_to_product_ids must be an array.")
        if any(not isinstance(item, str) or not item.strip() for item in applies_to_product_ids):
            raise DocumentValidationError("Coupon applies_to_product_ids must contain only non-empty strings.")
    optional_non_negative_int(document, "redemption_count", "Coupon redemption_count")

    sync = require_object(document.get("sync"), "Coupon sync")
    if sync.get("status") != "synced":
        raise DocumentValidationError("Coupon sync.status must be synced.")
    optional_non_negative_int(sync, "last_synced_at", "Coupon sync.last_synced_at")
    if sync.get("error") is not None:
        raise DocumentValidationError("Coupon sync.error must be null.")

    optional_non_negative_int(document, "created_at", "Coupon created_at")
    optional_non_negative_int(document, "updated_at", "Coupon updated_at")


# Sections that make a page offer-less (a storefront/catalog/profile page renders no single primary offer).
_OFFERLESS_SECTION_TYPES = {"catalog_grid", "seller_profile", "brand_hero"}


def is_offerless_page(document: dict[str, Any]) -> bool:
    """True when a page carries a storefront/category/profile section and therefore needs no primary offer_id
    (plans/SITE_OBJECT.md §2.5b/2.7)."""
    return any(
        isinstance(s, dict) and s.get("type") in _OFFERLESS_SECTION_TYPES
        for s in (document.get("sections") or [])
    )


def validate_page_pricing_modes(document: dict[str, Any]) -> None:
    """Per-Landing-Page Sale / Flash-Sale toggles (plans/SALES_FUNNELS.md P1). `/sale` and `/flash-sale` are
    context views of `/` that swap the price context; the dates that drive them live on the page. Both blocks
    optional; only shape + the "flash needs an expiration" rule are enforced here (the "product has no such
    price" warning is a builder/UX concern, not a document invariant)."""
    sale = document.get("sale")
    if sale is not None:
        if not isinstance(sale, dict):
            raise DocumentValidationError("Page sale must be an object.")
        optional_bool(sale, "enabled", "Page sale.enabled")
        optional_non_negative_int(sale, "ends_at", "Page sale.ends_at")  # absent = perpetual

    flash = document.get("flash_sale")
    if flash is not None:
        if not isinstance(flash, dict):
            raise DocumentValidationError("Page flash_sale must be an object.")
        optional_bool(flash, "enabled", "Page flash_sale.enabled")
        optional_non_negative_int(flash, "starts_on", "Page flash_sale.starts_on")
        optional_non_negative_int(flash, "ends_at", "Page flash_sale.ends_at")
        if flash.get("enabled"):
            ends_at = flash.get("ends_at")
            if not isinstance(ends_at, (int, Decimal)) or isinstance(ends_at, bool) or int(ends_at) <= 0:
                raise DocumentValidationError("You must set an expiration date in order to enable this feature.")
            starts_on = flash.get("starts_on")
            if isinstance(starts_on, (int, Decimal)) and not isinstance(starts_on, bool) and int(starts_on) >= int(ends_at):
                raise DocumentValidationError("Page flash_sale.starts_on must be before ends_at.")


# A slogan has to fit ONE line on a phone -- it stops being a slogan and starts being a paragraph the moment
# it wraps. 40 characters is what fits at the rendered size on a 360px viewport with the page's padding; the
# renderer also clips with an ellipsis, so an older/longer value degrades rather than reflows.
HERO_TAGLINE_MAX_LENGTH = 40


def validate_page_document(document: dict[str, Any]) -> None:
    require_document_fields(document, "page", "page_id")
    require_string(document, "name")
    # The reverse edge to the Site that routes this page. OPTIONAL, and that is not laxity: a page with no
    # `site_id` is unattached -- a draft nobody has given an address yet -- which is a normal state, and
    # requiring it would make every page creation fail until a Site existed. `Site.pages` remains the source
    # of truth; this is written only by the Site save path (plans/SITE_AS_BUSINESS_IDENTITY.md §3.1).
    optional_string(document, "site_id", "Page site_id")
    if str(document.get("site_id") or "") and not is_site_id(document["site_id"]):
        raise DocumentValidationError("Page site_id must look like 'site_xxx'.")
    # An offer-less page (storefront homepage / category / seller profile) has no single primary offer, so
    # offer_id is optional there (plans/SITE_OBJECT.md §2.5b/2.7). Every other page still requires one — a
    # landing page renders exactly one offer.
    if is_offerless_page(document):
        optional_string(document, "offer_id", "Page offer_id")
    else:
        require_string(document, "offer_id")
    if document.get("status") is not None:
        require_enum(document, "status", {"draft", "published", "archived"})
    # goal is optional: pages created before the goal axis simply compose from the offer_type base.
    if document.get("goal") is not None:
        if SUPPORTED_PAGE_GOALS:
            require_enum(document, "goal", SUPPORTED_PAGE_GOALS, "Page goal")
        else:
            optional_string(document, "goal", "Page goal")
    optional_non_negative_int(document, "revision")

    # Per-page chrome: the header furniture a page carries, as opposed to its content sections. Absent means
    # "use the default for this shape" -- never false -- so a page saved before this existed keeps whatever
    # its composition says (plans/SITE_COLLECTIONS.md, "per-page chrome").
    chrome = document.get("chrome")
    if chrome is not None:
        if not isinstance(chrome, dict):
            raise DocumentValidationError("Page chrome must be an object.")
        optional_bool(chrome, "breadcrumb", "Page chrome.breadcrumb")

    route = document.get("route")
    if not isinstance(route, dict) or not route.get("slug"):
        raise DocumentValidationError("Page route.slug is required.")
    slug = require_string(route, "slug", "Page route.slug")
    if not SLUG_PATTERN.match(slug):
        raise DocumentValidationError("Page route.slug must contain only lowercase letters, numbers, and hyphens.")

    seo = document.get("seo")
    if seo is not None:
        if not isinstance(seo, dict):
            raise DocumentValidationError("Page seo must be an object.")
        optional_string(seo, "title", "Page seo.title")
        optional_string(seo, "description", "Page seo.description")
        favicon_url = seo.get("favicon_url")
        if favicon_url is not None and (not isinstance(favicon_url, str) or not HTTP_URL_PATTERN.match(favicon_url)):
            raise DocumentValidationError("Page seo.favicon_url must be an HTTP(S) URL.")

    optional_image_dims(document, "Page image_dims")
    optional_image_alts(document, "Page image_alts")

    theme = document.get("theme")
    if theme is not None:
        if not isinstance(theme, dict):
            raise DocumentValidationError("Page theme must be an object.")
        if theme.get("template") is not None:
            require_enum(theme, "template", SUPPORTED_PAGE_TEMPLATES, "Page theme.template")
        if theme.get("preset") is not None:
            require_enum(theme, "preset", SUPPORTED_THEME_PRESETS, "Page theme.preset")
        color = theme.get("color")
        if color is not None:
            if not isinstance(color, dict):
                raise DocumentValidationError("Page theme.color must be an object.")
            for field in ["background", "text", "accent"]:
                value = color.get(field)
                if value is not None:
                    if not isinstance(value, str) or not HEX_COLOR_PATTERN.match(value):
                        raise DocumentValidationError(f"Page theme.color.{field} must be a hex color.")
        tokens = theme.get("tokens")
        if tokens is not None:
            if not isinstance(tokens, dict):
                raise DocumentValidationError("Page theme.tokens must be an object.")
            for key, value in tokens.items():
                if not isinstance(key, str) or not isinstance(value, str) or not CSS_COLOR_PATTERN.match(value):
                    raise DocumentValidationError("Page theme.tokens values must be valid CSS colors.")
        validate_font_settings(theme.get("fonts"), "Page theme.fonts")

    validate_page_post_checkout(document.get("post_checkout"))
    validate_page_pricing_modes(document)

    composition = document.get("composition")
    if composition is not None:
        if not isinstance(composition, dict):
            raise DocumentValidationError("Page composition must be an object.")
        overrides = composition.get("overrides")
        if overrides is not None and not isinstance(overrides, dict):
            raise DocumentValidationError("Page composition.overrides must be an object.")

    sections = document.get("sections")
    if not isinstance(sections, list) or not sections:
        raise DocumentValidationError("Page sections must be a non-empty array.")
    section_ids = set()
    for section in sections:
        if not isinstance(section, dict):
            raise DocumentValidationError("Each page section must be an object.")
        section_id = require_string(section, "id", "Page section id")
        if SUPPORTED_PAGE_SECTION_TYPES:
            section_type = require_enum(section, "type", SUPPORTED_PAGE_SECTION_TYPES, "Page section type")
        else:
            section_type = require_string(section, "type", "Page section type")
        if section_id in section_ids:
            raise DocumentValidationError(f"Duplicate page section id '{section_id}'.")
        section_ids.add(section_id)
        if section_type == "hero":
            # Both optional: a listicle's hero is TARGET-BOUND — its static copy is blank and the H1/subheadline
            # are filled from the offer's current product at render (see runtime/html.render_hero). So a blank
            # hero section is a valid document, not an error; a missing H1 is a quality WARNING, not a hard fail.
            optional_string(section, "headline", "Hero section headline")
            optional_string(section, "subheadline", "Hero section subheadline")
        elif section_type == "countdown_timer":
            optional_bool(section, "enabled", "Countdown timer enabled")
            optional_bool(section, "sticky", "Countdown timer sticky")
            optional_bool(section, "persistent", "Countdown timer persistent")
            optional_bool(section, "transparent", "Countdown timer transparent")
            optional_bool(section, "marquee", "Countdown timer marquee")
            if section.get("duration_minutes") is not None:
                require_positive_int(section, "duration_minutes", "Countdown timer duration_minutes")
            if section.get("mode") is not None:
                require_enum(section, "mode", {"duration", "deadline"}, "Countdown timer mode")
            if section.get("display") is not None:
                require_enum(section, "display", {"line", "digits"}, "Countdown timer display")
            # Absent = derive from the page's own sale.ends_at (countdown_deadline), which is why this is
            # optional rather than required whenever mode is "deadline".
            optional_non_negative_int(section, "ends_at", "Countdown timer ends_at")
            optional_string(section, "label", "Countdown timer label")
            optional_string(section, "start_text", "Countdown timer start_text")
            optional_string(section, "end_text", "Countdown timer end_text")
            optional_string(section, "start_color", "Countdown timer start_color")
            optional_string(section, "end_color", "Countdown timer end_color")
        elif section_type == "seo_title":
            optional_string(section, "label", "SEO title label")
        elif section_type == "brand_label":
            optional_bool(section, "brand_dot_pulse", "Brand label brand_dot_pulse")
            optional_bool(section, "enabled", "Brand label enabled")
            optional_string(section, "label", "Brand label")
        elif section_type == "tip_jar":
            # A URL is the whole element -- without one there is nothing to render and nothing to tip. The
            # fields below record HOW it was chosen so the builder can reopen it; the renderer only ever
            # reads `url`, which is resolved at choose-time and re-resolved on save.
            require_string(section, "url", "Tip jar url")
            optional_string(section, "heading", "Tip jar heading")
            optional_string(section, "label", "Tip jar label", max_length=40)
            optional_string(section, "note", "Tip jar note", max_length=120)
            if section.get("destination") is not None:
                require_enum(section, "destination", set(tips.DESTINATIONS), "Tip jar destination")
            optional_string(section, "handle", "Tip jar handle", max_length=64)
            optional_string(section, "page_id", "Tip jar page_id")
        elif section_type == "hero_media":
            optional_string_list(section, "images", "Hero media images")
            optional_string(section, "avatar_url", "Hero avatar_url")
            optional_bool(section, "brand_dot_pulse", "Hero brand_dot_pulse")
            if section.get("avatar_placement") is not None:
                require_enum(section, "avatar_placement",
                             {"overlay", "overlay_bottom", "overlay_top", "inline", "centered", "hidden"},
                             "Hero avatar_placement")
            # The identity block: the creator's name and a slogan under the avatar. The NAME is not stored --
            # it is derived from the owner's profile at render, so renaming yourself updates every page --
            # so only the switch and the page's own sentence live here.
            optional_bool(section, "show_identity", "Hero show_identity")
            optional_string(section, "tagline", "Hero tagline", max_length=HERO_TAGLINE_MAX_LENGTH)
            optional_string(section, "brand_text", "Hero brand_text")
            optional_bool(section, "brand_overlay", "Hero brand_overlay")
            if section.get("brand_position") is not None:
                require_enum(section, "brand_position", {"top-left", "top-right", "bottom-left", "bottom-right"}, "Hero brand_position")
        elif section_type == "headline":
            require_string(section, "text", "Headline text")
        elif section_type == "subheadline":
            require_string(section, "text", "Subheadline text")
        elif section_type == "shipping":
            # Deliberately tiny. The element stores its HEADINGS and nothing else: destinations and rates come
            # from /shipping-quote at runtime, because a rate baked into a published artifact starts rotting
            # immediately (plans/SHIPPING_ELEMENT.md). A section carrying an `amount` or a `countries` list
            # would be exactly the snapshot this element exists to avoid, so neither is accepted.
            optional_bool(section, "enabled", "Shipping enabled")
            optional_string(section, "heading", "Shipping heading", max_length=80)
            optional_string(section, "prompt", "Shipping prompt", max_length=160)
            for forbidden in ("amount", "options", "rates", "countries"):
                if section.get(forbidden) is not None:
                    raise DocumentValidationError(
                        f"Shipping section must not store '{forbidden}': rates and destinations are resolved "
                        f"at runtime, and a stored one is a snapshot that goes stale.")
        elif section_type == "trust_badges":
            optional_bool(section, "enabled", "Trust badges enabled")
            if section.get("orientation") is not None:
                require_enum(section, "orientation", {"horizontal", "vertical"}, "Trust badges orientation")
            # 7, raised from 3 (author, 2026-09-16). A horizontal pill row never wanted more than three;
            # the vertical orientation is a LIST, and a contractor's list of credentials is longer than that.
            badges = optional_limited_object_list(section, "badges", MAX_TRUST_BADGES, "Trust badges")
            for badge in badges:
                optional_string(badge, "emoji", "Trust badge emoji")
                require_string(badge, "label", "Trust badge label")
        elif section_type == "offer_price_selector":
            require_string(section, "offer_id", "Offer price selector offer_id")
            if section.get("offer_id") != document.get("offer_id"):
                raise DocumentValidationError("Offer price selector offer_id must match page offer_id.")
        elif section_type == "refund_policy":
            optional_bool(section, "enabled", "Refund policy enabled")
            optional_string(section, "heading", "Refund policy heading")
        elif section_type == "coupon":
            # Which picture the ticket carries. A typo would silently mean "no image", and a tenant who
            # uploaded one would see an empty panel with nothing to explain it.
            if section.get("image_source") is not None:
                require_enum(section, "image_source", {"none", "hero", "upload"}, "Coupon image_source")
            # Which of the five looks. Absent means `modern`; a typo would silently mean it too, and the
            # tenant would pick a style and watch the page ignore them.
            if section.get("style") is not None:
                require_enum(section, "style", {"modern", "minimalist", "ribbon", "bold", "dark"},
                             "Coupon style")
        elif section_type == "faq":
            # Opening one question closes the others. Stored only when the tenant turns it OFF: absent
            # means on, so a page republished after this gains the behaviour without being edited.
            optional_bool(section, "one_at_a_time", "FAQ one_at_a_time")
            items = optional_limited_object_list(section, "items", 10, "FAQ items")
            for item in items:
                require_string(item, "question", "FAQ question")
                require_string(item, "answer", "FAQ answer")
        elif section_type == "content_block":
            optional_bool(section, "centered", "Content block centered")
            optional_bool(section, "divider", "Content block divider")
            blocks = optional_limited_object_list(section, "blocks", 10, "Content blocks")
            for block in blocks:
                # The title is OPTIONAL: a content block is the only way to put a plain paragraph on a
                # page, and demanding a heading for one forced tenants to invent a title or go without the
                # paragraph. The renderer omits the <h2> entirely when it is absent, rather than emitting
                # an empty heading. `text` stays required -- it is what makes the block a content block.
                optional_string(block, "title", "Content block title")
                require_string(block, "text", "Content block text")
                optional_string(block, "image_url", "Content block image_url")
        elif section_type == "testimonials":
            optional_string(section, "heading", "Testimonials heading")
            items = optional_limited_object_list(section, "items", 12, "Testimonials")
            for item in items:
                require_string(item, "quote", "Testimonial quote")
                optional_string(item, "author", "Testimonial author")
                optional_string(item, "role", "Testimonial role")
                optional_string(item, "avatar_url", "Testimonial avatar_url")
        elif section_type == "rating":
            optional_string(section, "label", "Rating label")
            value = section.get("value")
            number = real_number(value)
            if value is not None and (number is None or not 0 <= number <= 5):
                raise DocumentValidationError("Rating value must be a number between 0 and 5.")
            count = section.get("count")
            if count is not None and (whole_number(count) is None or whole_number(count) < 0):
                raise DocumentValidationError("Rating count must be a non-negative integer.")
        elif section_type == "client_marquee":
            optional_string(section, "heading", "Client marquee heading")
            logos = optional_limited_object_list(section, "logos", 24, "Client marquee logos")
            for logo in logos:
                require_string(logo, "image_url", "Client marquee logo image_url")
                optional_string(logo, "name", "Client marquee logo name")
        elif section_type == "event_date":
            # Where the moment comes from. Absent = "auto", which reads the page's own flash-sale or sale
            # expiry -- the element derives rather than asking a tenant to retype a date the page holds.
            if section.get("source") is not None:
                require_enum(section, "source", {"auto", "event", "sale", "flash_sale", "custom"}, "Date source")
            # Only meaningful when source is "custom"; absent/0 = nothing to show, which the renderer
            # honours by emitting no element at all.
            optional_non_negative_int(section, "date", "Date date")
            optional_string(section, "label", "Date label")
            optional_string(section, "icon", "Date icon", max_length=8)
            # Not validated against a zone list, for the reason business.timezone is not: the renderer
            # already degrades to UTC with a warning, and refusing a save over a tz database somewhere
            # would lock a tenant out of their own page.
            optional_string(section, "timezone", "Date timezone", max_length=64)
            optional_bool(section, "show_time", "Date show_time")
            if section.get("presentation") is not None:
                require_enum(section, "presentation", {"band", "card"}, "Date presentation")
        elif section_type == "info_cards":
            optional_string(section, "heading", "Info cards heading")
            if section.get("presentation") is not None:
                require_enum(section, "presentation", {"numbered", "labelled"}, "Info cards presentation")
            optional_bool(section, "crooked_badges", "Info cards crooked_badges")
            items = optional_limited_object_list(section, "items", 10, "Info cards items")
            for item in items:
                # A card is its title; body/label/badge decorate it. Requiring the body too would refuse
                # the one-line card the numbered style is built for.
                require_string(item, "title", "Info card title")
                optional_string(item, "body", "Info card body")
                optional_string(item, "label", "Info card label")
                # Replaces the number when set; empty means the card is numbered.
                optional_string(item, "icon", "Info card icon", max_length=8)
                optional_string(item, "badge", "Info card badge")
                optional_bool(item, "featured", "Info card featured")
        elif section_type == "photo":
            optional_string(section, "heading", "Photo heading")
            optional_bool(section, "side_by_side", "Photo side_by_side")
            images = optional_limited_object_list(section, "images", 12, "Photo images")
            for image in images:
                # `url` is the only requirement -- an entry with no picture is not a photo. `alt` and
                # `caption` are optional because the renderer falls back from one to the other, and
                # demanding alt text here would block a save rather than improve a page.
                require_string(image, "url", "Photo image url")
                optional_string(image, "alt", "Photo image alt")
                optional_string(image, "caption", "Photo image caption")
        elif section_type == "product_carousel":
            optional_string(section, "heading", "Product carousel heading")
            optional_string_list(section, "offer_ids", "Product carousel offer_ids")
            if isinstance(section.get("offer_ids"), list) and len(section["offer_ids"]) > 24:
                raise DocumentValidationError("Product carousel supports at most 24 offers.")
        elif section_type == "brand_hero":
            optional_string(section, "headline", "Brand hero headline")
            optional_string(section, "tagline", "Brand hero tagline")
            optional_string(section, "logo_url", "Brand hero logo URL")
        elif section_type == "related_products":
            # Cards are resolved at publish from the Site's other pages in this page's category; the tenant
            # only sets the heading (plans/SITE_OBJECT.md §2.5b Slice 3 / SEO-13).
            optional_string(section, "heading", "Related products heading")
            if section.get("limit") is not None:
                require_positive_int(section, "limit", "Related products limit")
        elif section_type == "seller_profile":
            # Content is DERIVED from the Site Organization (identity/contact/social/catalog) — the tenant
            # only sets the heading (TENANT_PROFILE_REQUIREMENTS §4).
            optional_string(section, "heading", "Store profile heading")
        elif section_type == "catalog_grid":
            optional_string(section, "heading", "Catalog grid heading")
            # A collection-embed: the grid's items come from the referenced Collection at publish
            # (plans/SITE_COLLECTIONS.md P1), instead of the inline scope/category/items below.
            optional_string(section, "collection_id", "Catalog grid collection_id")
            # A category-driven grid stores a category key and resolves its cards from the Site catalog at
            # publish; a scope="all" grid resolves to EVERY offer page on the Site (a brand-first storefront
            # homepage that fills itself); a curated grid stores explicit items (plans/SITE_OBJECT.md §2.5b).
            optional_string(section, "category", "Catalog grid category")
            if section.get("scope") is not None:
                require_enum(section, "scope", {"all"}, "Catalog grid scope")
            items = optional_limited_object_list(section, "items", 48, "Catalog grid items")
            for item in items:
                require_string(item, "offer_id", "Catalog grid item offer_id")
                optional_string(item, "slug", "Catalog grid item slug")
        elif section_type == "checkout_cta":
            optional_string(section, "label", "Checkout CTA label")
            # Whether a lead form is SHOWN on the page or opened from a button. Inline is the default, so a
            # page that says nothing behaves exactly as it always has. Only the dialog mode makes the ask
            # repeatable, because the form stays one instance and every button opens it
            # (plans/LANDING_PAGE_CTA_AND_COMPOSITION.md "The CTA is a BUTTON").
            if section.get("form_presentation") is not None:
                require_enum(section, "form_presentation", {"inline", "dialog"},
                             "Checkout CTA form_presentation")
            # One line above the panel's identifying detail -- "Available 24 hours", "No account needed".
            # Shared by call / external / download, so the name is not call-specific.
            optional_string(section, "kicker", "Checkout CTA kicker", max_length=60)
            # `tone` is the SHARED name (domain/section_theme.py), not a checkout-specific one: the same
            # vocabulary paints a page ribbon, an author bio or a quote.
            if section.get("tone") is not None:
                require_enum(section, "tone", set(SECTION_TONES), "Checkout CTA tone")
            # Whether the panel shows the line that identifies where the button goes. Absent means "use the
            # default for this CTA type", which differs: a phone number is the point, a destination host
            # often is not.
            optional_bool(section, "show_destination", "Checkout CTA show_destination")
            # The inline lead form's own heading and sub-line, overriding the product's per-action default.
            # Capped because they sit inside a card above the field, not in the hero.
            optional_string(section, "form_title", "Checkout CTA form_title", max_length=80)
            # What the page says while a session is RUNNING, when the form is replaced by a join button.
            optional_string(section, "live_title", "Checkout CTA live_title", max_length=80)
            optional_string(section, "live_label", "Checkout CTA live_label", max_length=60)
            optional_string(section, "form_description", "Checkout CTA form_description", max_length=200)
        elif section_type == "legal_footer":
            optional_string(section, "copyright", "Legal footer copyright")

    analytics = document.get("analytics")
    if analytics is not None:
        if not isinstance(analytics, dict):
            raise DocumentValidationError("Page analytics must be an object.")
        optional_string(analytics, "google_tag_id", "Page analytics.google_tag_id")
        optional_string(analytics, "pixel_id", "Page analytics.pixel_id")

    legal = document.get("legal")
    if legal is not None:
        if not isinstance(legal, dict):
            raise DocumentValidationError("Page legal must be an object.")
        optional_string(legal, "terms_url", "Page legal.terms_url")
        optional_string(legal, "privacy_url", "Page legal.privacy_url")
        optional_string(legal, "refund_url", "Page legal.refund_url")

    refund_policy = document.get("refund_policy")
    if refund_policy is not None:
        if not isinstance(refund_policy, dict):
            raise DocumentValidationError("Page refund_policy must be an object.")
        require_fields(refund_policy, ["source", "short_label", "full_policy"])


def validate_tenant_profile(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "owner"])
    if document.get("document_type") != "tenant_profile":
        raise DocumentValidationError("Tenant profile document_type must be 'tenant_profile'.")
    owner = document.get("owner")
    if not isinstance(owner, dict):
        raise DocumentValidationError("Tenant profile owner must be an object.")
    # The store's font preference (plans/FONT_SERVICE.md §9). Same shape the page carries, so one validator
    # covers both and resolve_families reads them identically -- the only difference is which wins.
    fonts = document.get("fonts")
    if fonts is not None:
        validate_font_settings(fonts, "Tenant profile fonts")
        optional_bool(fonts, "override_presets", "Tenant profile fonts.override_presets")
    # The store's avatar, resolved BY REFERENCE at render: a page that has not overridden it shows whatever
    # this points at today, so updating it updates every page at once. A page-level avatar_url overrides it
    # for that page only. Same home and same reasoning as the font preference above.
    optional_string(document, "avatar_url", "Tenant profile avatar_url", max_length=2048)
    require_fields(owner, ["first_name", "last_name", "email"])
    # Platform->tenant SaaS billing fields (plans/SAAS_BILLING_PAYWALL.md). All optional.
    status = document.get("billing_status")
    if status is not None and status not in {"trial", "active", "past_due", "canceled", "suspended", "trial_expired"}:
        raise DocumentValidationError("Tenant profile billing_status is invalid.")
    if "billing_exempt" in document and not isinstance(document.get("billing_exempt"), bool):
        raise DocumentValidationError("Tenant profile billing_exempt must be a boolean.")
    # PLATFORM SUSPENSION (plans/ADMIN_SITE.md §1c) -- abuse, not billing, and deliberately NOT folded into
    # billing_status above for the same reason as the beta grants below: that field is written wholesale by
    # the subscription webhook, so a suspension stored there is lifted by the tenant's next Stripe event.
    #
    # Validated so a typo cannot silently mean "active". `suspeded` would read as an unrecognised value,
    # `is_suspended` would answer False, and the account would be quietly live again.
    platform_status = document.get("platform_status")
    if platform_status is not None and platform_status not in {"active", "suspended"}:
        raise DocumentValidationError("Tenant profile platform_status is invalid.")
    optional_string(document, "suspended_reason", "Tenant profile suspended_reason", max_length=64)
    optional_string(document, "suspended_by", "Tenant profile suspended_by", max_length=254)
    optional_string(document, "suspension_note", "Tenant profile suspension_note", max_length=2000)
    # BETA GRANTS: capabilities this tenant may use before they ship (plans/MONEY_ACROSS_SILOS.md P1).
    # Its own field, never folded into `entitlements`, because the subscription webhook overwrites that
    # one wholesale -- a grant stored there is wiped by the tenant's next Stripe event.
    #
    # Validated against the catalogue so a typo is refused at write time rather than silently granting
    # nothing; an operator who sets `ai_buildr` should be told, not left wondering why the beta tester
    # cannot see the feature.
    if "beta" in document:
        from stripe_link.domain.entitlements import CAPABILITIES

        grants = document.get("beta")
        if not isinstance(grants, list) or any(not isinstance(cap, str) for cap in grants):
            raise DocumentValidationError("Tenant profile beta must be a list of capability names.")
        unknown = sorted({cap for cap in grants if cap not in CAPABILITIES})
        if unknown:
            raise DocumentValidationError(
                f"Tenant profile beta names unknown capabilities: {', '.join(unknown)}.")
    for field in ("billing_plan_key", "billing_price_id", "stripe_customer_id", "stripe_subscription_id"):
        optional_string(document, field, f"Tenant profile {field}")
    for field in ("current_period_end", "trial_ends_at", "ads_pilot_expires_at"):
        value = document.get(field)
        if value is not None and (whole_number(value) is None or whole_number(value) < 0):
            raise DocumentValidationError(f"Tenant profile {field} must be a non-negative integer.")


def validate_stripe_keys_document(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "mode"])
    if document.get("document_type") != "stripe_keys":
        raise DocumentValidationError("Stripe keys document_type must be 'stripe_keys'.")
    if document.get("mode") not in {"test", "live"}:
        raise DocumentValidationError("Stripe keys mode must be 'test' or 'live'.")
    if not (document.get("publishable_key") or document.get("connect_account_id")):
        raise DocumentValidationError("Stripe keys require publishable_key or connect_account_id.")
    # Per-tenant BNPL toggles + cached Stripe capability status (plans/BNPL_PAYMENT_METHODS.md). Optional.
    payment_methods = document.get("payment_methods")
    if payment_methods is not None:
        if not isinstance(payment_methods, dict):
            raise DocumentValidationError("Stripe keys payment_methods must be an object.")
        optional_string(payment_methods, "account_country", "payment_methods.account_country", max_length=2)
        bnpl = payment_methods.get("bnpl")
        if bnpl is not None:
            if not isinstance(bnpl, dict):
                raise DocumentValidationError("Stripe keys payment_methods.bnpl must be an object.")
            for method, entry in bnpl.items():
                if not isinstance(entry, dict):
                    raise DocumentValidationError(f"payment_methods.bnpl.{method} must be an object.")
                if not isinstance(entry.get("enabled", False), bool):
                    raise DocumentValidationError(f"payment_methods.bnpl.{method}.enabled must be boolean.")
                status = entry.get("capability_status")
                if status is not None and status not in {"active", "pending", "inactive", "unrequested"}:
                    raise DocumentValidationError(f"payment_methods.bnpl.{method}.capability_status is invalid.")
        # Sales tax: the tenant's switch plus Stripe's own status, cached so CHECKOUT never has to ask
        # (plans/TAX_STATUS_AND_THRESHOLDS.md). `enabled` is intent and `status` is Stripe's answer; both
        # are required to send `automatic_tax`, because acting on intent alone would refuse checkouts on
        # an account whose tax settings have lapsed.
        tax = payment_methods.get("tax")
        if tax is not None:
            if not isinstance(tax, dict):
                raise DocumentValidationError("Stripe keys payment_methods.tax must be an object.")
            if not isinstance(tax.get("enabled", False), bool):
                raise DocumentValidationError("payment_methods.tax.enabled must be boolean.")
            tax_status = tax.get("status")
            if tax_status is not None and tax_status not in {"active", "pending", "unknown"}:
                raise DocumentValidationError("payment_methods.tax.status is invalid.")
            missing = tax.get("missing_fields")
            if missing is not None and not isinstance(missing, list):
                raise DocumentValidationError("payment_methods.tax.missing_fields must be a list.")
            behaviour = tax.get("tax_behavior")
            if behaviour not in (None, "", "inclusive", "exclusive", "inferred_by_currency"):
                raise DocumentValidationError("payment_methods.tax.tax_behavior is invalid.")


def validate_buyer_guarantees(value: Any, label: str) -> None:
    """The tenant's delivery and price promises (plans/REFUND_POLICY_AND_GUARANTEES.md P4).

    Strict on the SHAPE and silent on the wording, because the wording is not stored: the sentence is
    generated on every read in `domain/buyer_guarantees`, so there is nothing here that could drift from
    it. An unknown key is refused rather than ignored -- a promise this platform cannot explain must not
    reach a settings document, and the renderer drops it anyway, so accepting it would store something
    that silently does nothing.
    """
    from stripe_link.domain.buyer_guarantees import GUARANTEES, SPECS

    if value is None:
        return
    if not isinstance(value, dict):
        raise DocumentValidationError(f"{label} must be an object.")
    for key, entry in value.items():
        if key not in GUARANTEES:
            raise DocumentValidationError(f"{label} has no guarantee named '{key}'.")
        if not isinstance(entry, dict):
            raise DocumentValidationError(f"{label}.{key} must be an object.")
        optional_bool(entry, "enabled", f"{label}.{key}.enabled")
        days = entry.get("days")
        if days is None:
            continue
        if SPECS[key]["days"] is None:
            raise DocumentValidationError(f"{label}.{key} takes no number of days.")
        # Decimal survives a DynamoDB round trip and `isinstance(x, int)` is False for it.
        try:
            number = int(days)
        except (TypeError, ValueError):
            raise DocumentValidationError(f"{label}.{key}.days must be a whole number.") from None
        low, high = SPECS[key].get("min_days", 1), SPECS[key].get("max_days", 365)
        if not low <= number <= high:
            raise DocumentValidationError(f"{label}.{key}.days must be between {low} and {high}.")


def _refund_term_percent(policy: dict[str, Any], field: str, ceiling: int, label: str) -> None:
    """A whole number in 1..ceiling, or absent. Refused on write, CLAMPED on read.

    The asymmetry is deliberate and is this module's standing split: `refund_policy.normalize` clamps so a
    stored document always renders something true, and the validator refuses so a bad value cannot get
    stored in the first place. A tenant typing 80 sees the form hold them to 50; a client posting 80 past
    the form is a bug and gets told so, rather than having a different promise written for it.
    """
    value = policy.get(field)
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise DocumentValidationError(f"{label} must be an integer.")
    number = int(value)
    if number < 1 or number > ceiling:
        raise DocumentValidationError(f"{label} must be between 1 and {ceiling}.")


def validate_refund_policies(policies: Any, label: str) -> None:
    """The tenant's per-class refund defaults, validated against the ONE vocabulary.

    Strict about the enums on purpose. These three objects are what a storefront promises a buyer, and the
    whole reason this field exists is that the promise used to come from a hardcoded literal nobody could
    see or change (plans/REFUND_POLICY.md). A typo'd window that silently fell back to a default would be
    the same class of fault: a commercial term the tenant did not choose.

    `short_label` and `full_policy` are NOT required here. The server generates them from the structured
    fields via `domain/refund_policy.build`, so a client that sends only the three choices is correct --
    and a client that sends copy without choices is not.
    """
    if policies is None:
        return
    from stripe_link.domain.refund_policy import (
        CLASSES, CONDITION_OPTIONS, ORIGINAL_SHIPPING_OPTIONS, REFUND_PROCESSING_MAX_DAYS,
        RESOLUTION_OPTIONS, RESTOCKING_FEE_MAX_PERCENT, RETURN_METHOD_OPTIONS,
        RETURN_SHIPPING_OPTIONS, WINDOW_OPTIONS,
    )
    if not isinstance(policies, dict):
        raise DocumentValidationError(f"{label} must be an object.")
    for policy_class, policy in policies.items():
        if policy_class not in CLASSES:
            raise DocumentValidationError(
                f"{label}: unsupported product class '{policy_class}'.")
        if not isinstance(policy, dict):
            raise DocumentValidationError(f"{label}.{policy_class} must be an object.")
        require_enum(policy, "refund_window", set(WINDOW_OPTIONS), f"{label}.{policy_class}.refund_window")
        require_enum(policy, "condition", set(CONDITION_OPTIONS), f"{label}.{policy_class}.condition")
        require_enum(policy, "return_method", set(RETURN_METHOD_OPTIONS),
                     f"{label}.{policy_class}.return_method")
        optional_string(policy, "short_label", f"{label}.{policy_class}.short_label", max_length=120)
        optional_string(policy, "full_policy", f"{label}.{policy_class}.full_policy", max_length=2000)
        optional_string(policy, "return_note", f"{label}.{policy_class}.return_note", max_length=2000)
        # `return_shipping` was never checked here, which left one of the six vocabularies enforced only by
        # `build` -- and `build` substitutes a default rather than refusing, so a typo became "the customer
        # pays" silently. An enum this screen offers from a server-supplied list should still be refused
        # when it arrives as something else: that is how a stale bundle gets caught instead of guessed at.
        optional_enum(policy, "return_shipping", set(RETURN_SHIPPING_OPTIONS),
                      f"{label}.{policy_class}.return_shipping")
        optional_enum(policy, "original_shipping", set(ORIGINAL_SHIPPING_OPTIONS),
                      f"{label}.{policy_class}.original_shipping")
        optional_enum(policy, "resolution", set(RESOLUTION_OPTIONS),
                      f"{label}.{policy_class}.resolution")
        _refund_term_percent(policy, "restocking_fee_percent", RESTOCKING_FEE_MAX_PERCENT,
                             f"{label}.{policy_class}.restocking_fee_percent")
        _refund_term_percent(policy, "refund_processing_days", REFUND_PROCESSING_MAX_DAYS,
                             f"{label}.{policy_class}.refund_processing_days")
        threshold = policy.get("keep_it_below")
        if threshold is not None:
            if isinstance(threshold, bool) or not isinstance(threshold, (int, float, Decimal)):
                raise DocumentValidationError(f"{label}.{policy_class}.keep_it_below must be an integer.")
            if int(threshold) < 0:
                raise DocumentValidationError(f"{label}.{policy_class}.keep_it_below cannot be negative.")
        # A custom window IS its prose: without it the storefront shows a summary line opening onto
        # nothing, which is the failure this field exists to stop wearing a different hat.
        if policy.get("refund_window") == "custom" and not str(policy.get("full_policy") or "").strip():
            raise DocumentValidationError(
                f"{label}.{policy_class}: a custom refund window requires full_policy text.")


def validate_sabbath(sabbath: Any) -> None:
    """The stored Sabbath block (plans/TODO.md "Sabbath mode"). `None` means "not set" and is fine.

    **Validated at the door, because everything downstream fails OPEN.** `domain/sabbath.assert_open`
    treats anything it cannot read as "stay open" on purpose -- refusing a sale the tenant did not ask to
    refuse is the worse failure -- so a malformed window that got past this would surface to the tenant as
    *"the feature does not work"* rather than as the rejected input it is, with nothing anywhere to say
    why.

    Its own function so the settings screen's narrow write and the whole-document `PUT /config` share ONE
    set of bounds. Two copies would eventually disagree, and the one a tenant hit would be the lenient one.
    """
    if sabbath is None:
        return
    if not isinstance(sabbath, dict):
        raise DocumentValidationError("Tenant config sabbath must be an object.")
    for field in ("before_minutes", "after_minutes"):
        value = sabbath.get(field)
        if value is not None and (whole_number(value) is None or not (0 <= int(value) <= 60)):
            raise DocumentValidationError(f"Tenant config sabbath.{field} must be 0-60 minutes.")
    manual = sabbath.get("manual")
    if manual is not None:
        if not isinstance(manual, dict):
            raise DocumentValidationError("Tenant config sabbath.manual must be an object.")
        bounds = {"weekday": (0, 6), "hour": (0, 23), "minute": (0, 59)}
        for field, (low, high) in bounds.items():
            value = manual.get(field)
            if value is not None and (whole_number(value) is None or not (low <= int(value) <= high)):
                raise DocumentValidationError(
                    f"Tenant config sabbath.manual.{field} must be {low}-{high}.")
        hours = manual.get("duration_hours")
        if hours is not None:
            number = real_number(hours)
            # 24-25h, because the Sabbath this stands in for is ~24 hours sundown to sundown. A
            # polar tenant inventing a 3-hour "Sabbath" is configuring something else.
            if number is None or not (24.0 <= number <= 25.0):
                raise DocumentValidationError(
                    "Tenant config sabbath.manual.duration_hours must be between 24 and 25.")


def validate_tenant_config(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id"])
    if document.get("document_type") != "tenant_config":
        raise DocumentValidationError("Tenant config document_type must be 'tenant_config'.")
    validate_sabbath(document.get("sabbath"))

    page_defaults = document.get("page_defaults")
    if page_defaults is not None:
        if not isinstance(page_defaults, dict):
            raise DocumentValidationError("Tenant config page_defaults must be an object.")
        # page_defaults hold the tenant's DEFAULT funnel-page copy (Configuration → seeds new landing pages,
        # SALES_FUNNELS.md P3.5). Every field is optional so a tenant can fill in only what they care about.
        upsell = page_defaults.get("upsell")
        if upsell is not None:
            if not isinstance(upsell, dict):
                raise DocumentValidationError("Tenant config page_defaults.upsell must be an object.")
            for field in ("headline", "subheadline", "accept_button_text", "decline_button_text",
                          "price_label", "downsell_headline", "downsell_note"):
                optional_string(upsell, field, f"page_defaults.upsell.{field}", max_length=300)
        thank_you = page_defaults.get("thank_you")
        if thank_you is not None:
            if not isinstance(thank_you, dict):
                raise DocumentValidationError("Tenant config page_defaults.thank_you must be an object.")
            for field in ("headline", "subtitle", "message", "headline_icon", "next_steps_title",
                          "footer_headline", "footer_message", "home_button_text", "download_button_text", "download_url"):
                optional_string(thank_you, field, f"page_defaults.thank_you.{field}", max_length=300)
            for field in ("enable_celebration", "enable_next_steps", "enable_footer", "show_home_button", "enable_download"):
                optional_bool(thank_you, field, f"page_defaults.thank_you.{field}")
            if thank_you.get("next_steps") is not None:
                cards = thank_you.get("next_steps")
                if not isinstance(cards, list) or len(cards) > 6:
                    raise DocumentValidationError("page_defaults.thank_you.next_steps must be an array of at most 6 cards.")
                for index, card in enumerate(cards):
                    if not isinstance(card, dict):
                        raise DocumentValidationError(f"page_defaults.thank_you.next_steps[{index}] must be an object.")
                    optional_string(card, "icon", f"page_defaults.thank_you.next_steps[{index}].icon", max_length=16)
                    optional_string(card, "title", f"page_defaults.thank_you.next_steps[{index}].title", max_length=120)
                    optional_string(card, "desc", f"page_defaults.thank_you.next_steps[{index}].desc", max_length=300)
    checkout = document.get("checkout")
    if checkout is not None:
        if not isinstance(checkout, dict):
            raise DocumentValidationError("Tenant config checkout must be an object.")
        phone_collection = checkout.get("phone_number_collection")
        if phone_collection is not None:
            if not isinstance(phone_collection, dict):
                raise DocumentValidationError("Tenant config checkout.phone_number_collection must be an object.")
            if not isinstance(phone_collection.get("enabled", False), bool):
                raise DocumentValidationError("Tenant config checkout.phone_number_collection.enabled must be boolean.")
    legal_defaults = document.get("legal_defaults")
    if legal_defaults is not None:
        if not isinstance(legal_defaults, dict):
            raise DocumentValidationError("Tenant config legal_defaults must be an object.")
        validate_refund_policies(legal_defaults.get("refund_policies"),
                                 "Tenant config legal_defaults.refund_policies")
        validate_buyer_guarantees(legal_defaults.get("buyer_guarantees"),
                                  "Tenant config legal_defaults.buyer_guarantees")
    custom_domains = document.get("custom_domains")
    if custom_domains is not None:
        if not isinstance(custom_domains, dict):
            raise DocumentValidationError("Tenant config custom_domains must be an object.")
        domains = custom_domains.get("domains") or []
        if not isinstance(domains, list):
            raise DocumentValidationError("Tenant config custom_domains.domains must be an array.")
        for domain in domains:
            if not isinstance(domain, dict):
                raise DocumentValidationError("Each custom domain must be an object.")
            require_fields(domain, ["domain", "target_page_id", "status"])


def validate_app_config(document: dict[str, Any]) -> None:
    require_object(document, "App config document")
    require_fields(document, ["schema_version", "document_type", "config_key", "environment", "environments"])
    if document.get("document_type") != "app_config":
        raise DocumentValidationError("App config document_type must be 'app_config'.")
    if document.get("config_key") != "app_config":
        raise DocumentValidationError("App config config_key must be 'app_config'.")
    if document.get("environment") != "global":
        raise DocumentValidationError("App config environment must be 'global'.")
    optional_non_negative_int(document, "created_at", "App config created_at")
    optional_non_negative_int(document, "updated_at", "App config updated_at")
    environments = document.get("environments")
    if not isinstance(environments, dict):
        raise DocumentValidationError("App config environments must be an object.")
    for environment in sorted(SUPPORTED_APP_CONFIG_ENVIRONMENTS):
        config = environments.get(environment)
        if not isinstance(config, dict):
            raise DocumentValidationError(f"App config environments.{environment} must be an object.")
        for field in ["label", "api_base_url", "dashboard_url", "checkout_base_url"]:
            require_string(config, field, f"App config environments.{environment}.{field}")
        # `pages_preview_base_url` joined this list on 2026-10-12. The dashboard had read it since the
        # draft-preview feature was written and NOTHING ever set it, so it resolved to "" and the preview
        # link became a RELATIVE path that the SPA router rendered as the dashboard -- which is exactly
        # what a draft preview looked like: a link that goes nowhere.
        for field in ["api_base_url", "dashboard_url", "checkout_base_url", "pages_base_url", "favicon_url",
                      "public_asset_base_url", "pages_preview_base_url"]:
            value = config.get(field)
            if value is not None and (not isinstance(value, str) or not HTTP_URL_PATTERN.match(value)):
                raise DocumentValidationError(f"App config environments.{environment}.{field} must be an HTTP URL.")
        # A HOST, not a URL -- the dashboard builds `https://{host}/preview/{code}` from it.
        test_pages_host = config.get("test_pages_host")
        if test_pages_host is not None and (not isinstance(test_pages_host, str)
                                            or not HOSTNAME_PATTERN.match(test_pages_host)):
            raise DocumentValidationError(
                f"App config environments.{environment}.test_pages_host must be a hostname.")
        feature_flags = config.get("feature_flags")
        if feature_flags is not None:
            if not isinstance(feature_flags, dict):
                raise DocumentValidationError(f"App config environments.{environment}.feature_flags must be an object.")
            for key, value in feature_flags.items():
                if not isinstance(key, str) or not isinstance(value, bool):
                    raise DocumentValidationError(f"App config environments.{environment}.feature_flags values must be boolean.")
    email = document.get("email")
    if email is not None:
        if not isinstance(email, dict):
            raise DocumentValidationError("App config email must be an object.")
        from stripe_link.domain.email_senders import EMAIL_DEFAULTS

        for key, value in email.items():
            if key not in EMAIL_DEFAULTS:
                raise DocumentValidationError(f"App config email.{key} is not a known sender setting.")
            if not isinstance(value, str):
                raise DocumentValidationError(f"App config email.{key} must be a string.")
            if key != "default_display_name" and value and "@" not in value:
                raise DocumentValidationError(f"App config email.{key} must be an email address.")
    dashboard = document.get("dashboard")
    if dashboard is not None:
        if not isinstance(dashboard, dict):
            raise DocumentValidationError("App config dashboard must be an object.")
        optional_non_negative_int(dashboard, "display_order", "App config dashboard.display_order")
        editable_sections = dashboard.get("editable_sections")
        if editable_sections is not None and (
            not isinstance(editable_sections, list) or any(not isinstance(item, str) for item in editable_sections)
        ):
            raise DocumentValidationError("App config dashboard.editable_sections must be an array of strings.")
    metadata = document.get("metadata")
    if metadata is not None and not isinstance(metadata, dict):
        raise DocumentValidationError("App config metadata must be an object.")


def validate_user_preferences(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "user_id"])
    if document.get("document_type") != "user_preferences":
        raise DocumentValidationError("User preferences document_type must be 'user_preferences'.")
    landing_pages = document.get("landing_pages")
    if landing_pages is not None:
        if not isinstance(landing_pages, dict):
            raise DocumentValidationError("User preferences landing_pages must be an object.")
        custom_themes = landing_pages.get("custom_color_themes") or []
        if not isinstance(custom_themes, list):
            raise DocumentValidationError("User preferences landing_pages.custom_color_themes must be an array.")
        if len(custom_themes) > 10:
            raise DocumentValidationError("User preferences can include at most 10 custom color themes.")
        for theme in custom_themes:
            if not isinstance(theme, dict):
                raise DocumentValidationError("Each user preferences custom color theme must be an object.")
            require_fields(theme, ["theme_id", "name", "tokens"])
            tokens = theme.get("tokens")
            if not isinstance(tokens, dict):
                raise DocumentValidationError("User preferences custom color theme tokens must be an object.")
            for key, value in tokens.items():
                if not isinstance(key, str) or not isinstance(value, str) or not HEX_COLOR_PATTERN.match(value):
                    raise DocumentValidationError("User preferences custom color theme tokens values must be hex colors.")
            validate_font_settings(theme.get("fonts"), "User preferences custom color theme fonts")
    authoring_defaults = document.get("authoring_defaults")
    if authoring_defaults is not None:
        if not isinstance(authoring_defaults, dict):
            raise DocumentValidationError("User preferences authoring_defaults must be an object.")
        # `authoring_defaults.refund_policies` is RETIRED (plans/REFUND_POLICY.md phase 6). It was the slot
        # every product's policy claimed to come from -- `source: "user_preference_default"` -- and nothing
        # ever read it. Both user-preferences tables were verified EMPTY in dev and prod on 2026-09-30: zero
        # rows, so the provenance stamped on 29 live products pointed at a table that has never held a single
        # record. Refund defaults are tenant-level and live on TenantConfig.legal_defaults.refund_policies.


def validate_user_profile(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "user_id", "email", "display_name"])
    if document.get("document_type") != "user_profile":
        raise DocumentValidationError("User profile document_type must be 'user_profile'.")
    profile_images = document.get("profile_images")
    if profile_images is not None:
        if not isinstance(profile_images, dict):
            raise DocumentValidationError("User profile profile_images must be an object.")
        images = profile_images.get("images") or []
        if not isinstance(images, list):
            raise DocumentValidationError("User profile profile_images.images must be an array.")
        if len(images) > 10:
            raise DocumentValidationError("User profile can include at most 10 profile images.")
        for image in images:
            if not isinstance(image, dict):
                raise DocumentValidationError("Each profile image must be an object.")
            require_fields(image, ["image_id", "url", "uploaded_at"])
    auth = document.get("auth")
    if auth is not None and not isinstance(auth, dict):
        raise DocumentValidationError("User profile auth must be an object.")
    subscription = document.get("subscription")
    if subscription is not None and not isinstance(subscription, dict):
        raise DocumentValidationError("User profile subscription must be an object.")
    validate_business_identity(document.get("business"))


_E164_RE = re.compile(r"^\+[1-9]\d{1,14}$")


def normalize_e164(value: Any) -> str:
    """Best-effort E.164 normalization: strip human formatting (spaces, dashes, parens, dots) and treat a
    leading international '00' dialing prefix as '+'. Deliberately does NOT invent a country code — a number
    typed without a leading '+' stays without one, so validation rejects it with a clear hint rather than
    guessing (and mis-attributing) a country. E.164 is what the registration flow (Cognito) already requires
    for the account phone; this brings the business phone / Organization telephone in line."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+"):
        return "+" + digits
    if digits.startswith("00"):
        return "+" + digits[2:]
    # North American Numbering Plan: recover the +1 for a bare NANP number — 1 + 10 digits, or a plain 10-digit
    # national number (the everyday US/Canada format). Non-NANP tenants enter a full "+<country>" number, guided
    # by the field hint; a number that is neither stays without a "+" so validation asks for the country.
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    if len(digits) == 10:
        return "+1" + digits
    return digits


def require_e164(document: dict[str, Any], field: str, label: str) -> None:
    """An optional phone that, when present, is normalized in place to E.164 and then validated. Canonicalizing
    at validation means downstream consumers (Organization JSON-LD, SMS) get a clean number regardless of what
    the client sent."""
    value = document.get(field)
    if value in (None, ""):
        return
    normalized = normalize_e164(value)
    if not _E164_RE.match(normalized):
        raise DocumentValidationError(
            f"{label} must be a valid phone number in international format, e.g. +12065551234."
        )
    document[field] = normalized


# Common country names/aliases → ISO 3166-1 alpha-2. Not exhaustive: the dashboard offers a full country
# picker (alpha-2), so this mainly heals legacy free-text and API input. Unrecognized values pass through.
_COUNTRY_ALIASES = {
    "USA": "US", "US": "US", "UNITED STATES": "US", "UNITED STATES OF AMERICA": "US", "AMERICA": "US",
    "CANADA": "CA", "CA": "CA",
    "UNITED KINGDOM": "GB", "UK": "GB", "GB": "GB", "GREAT BRITAIN": "GB", "ENGLAND": "GB",
    "SCOTLAND": "GB", "WALES": "GB", "NORTHERN IRELAND": "GB",
    "AUSTRALIA": "AU", "AU": "AU", "NEW ZEALAND": "NZ", "NZ": "NZ", "IRELAND": "IE", "IE": "IE",
    "MEXICO": "MX", "MX": "MX", "GERMANY": "DE", "DE": "DE", "FRANCE": "FR", "FR": "FR",
    "SPAIN": "ES", "ES": "ES", "ITALY": "IT", "IT": "IT", "NETHERLANDS": "NL", "NL": "NL",
    "INDIA": "IN", "IN": "IN", "JAPAN": "JP", "JP": "JP", "BRAZIL": "BR", "BR": "BR",
}


def normalize_country(value: Any) -> str:
    """Normalize a country to its ISO 3166-1 alpha-2 code (matches Stripe, Google Business Profile, and
    schema.org PostalAddress.addressCountry). Recognized names/aliases map to a code; an existing 2-letter
    code is upper-cased; anything else passes through unchanged so an unusual entry is never lost."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    key = raw.replace(".", "").upper().strip()
    if key in _COUNTRY_ALIASES:
        return _COUNTRY_ALIASES[key]
    if len(key) == 2 and key.isalpha():
        return key
    return raw


def _normalize_address_country(address: Any) -> None:
    """Canonicalize address.country to alpha-2 in place, so NAP stays consistent across Stripe/GBP/JSON-LD."""
    if isinstance(address, dict) and address.get("country"):
        address["country"] = normalize_country(address["country"])


def validate_business_identity(business: Any) -> None:
    """The tenant's business identity — name, brand(s), and NAP contact. A lightweight precursor to the
    canonical Business Profile (plans/BUSINESS_PROFILE_AND_GBP.md); GBP will later override/enrich it.
    All fields optional: it drives landing-page brand defaults and (later) LocalBusiness JSON-LD, and an
    untouched profile simply falls back to the product name for brand. Kept on the user_profile for now."""
    if business is None:
        return
    if not isinstance(business, dict):
        raise DocumentValidationError("User profile business must be an object.")
    optional_string(business, "name", "business.name")
    # `business.email` IS RETIRED BUT STILL TOLERATED, which is deliberately unlike `business.brands`
    # below (plans/SITE_AS_BUSINESS_IDENTITY.md §P4). Nothing reads it any more -- a reply address is the
    # Site's verified one or the signup address -- but refusing it here would be a different thing from
    # refusing brands: ZERO profiles ever carried a brand, while profiles DO carry this, because
    # `connect_sync` seeded it from the Stripe account until 2026-11-04. The Profile screen saves by
    # posting the whole stored document back, so a refusal would make those tenants unable to save their
    # profile at all -- turning a dead field into an outage. It is accepted and ignored.
    optional_string(business, "email", "business.email")
    require_e164(business, "phone", "Business phone")
    # THE STORE'S WORKING DAY, as an IANA zone name. Suggested from the business address and freely
    # overridable, because the two are genuinely different things: a seller may live in Pacific time and
    # ship from a warehouse in Mountain time, and only they know which one is their day (author,
    # 2026-10-04). It decides when a shipping cutoff falls, and Sabbath mode will need the same answer for
    # when Friday sundown does -- so it lives on the business identity rather than inside either feature.
    #
    # Not validated against a zone list: `delivery_estimate` already degrades to UTC with a loud warning
    # for a name it cannot load, and refusing a save because a tz database somewhere disagrees would lock
    # a tenant out of their own profile over a timezone.
    optional_string(business, "timezone", "business.timezone", max_length=64)
    # ...and when that working day ENDS for shipping. Stored beside the timezone because they answer one
    # question together -- "an order after 3pm ships tomorrow" is meaningless without knowing whose 3pm.
    # Absent means the default (15:00), which is a suggestion rather than a rule: a tenant who quietly
    # ships same-day then beats their own estimate, which is the point of showing a date at all.
    if business.get("shipping_cutoff_hour") is not None:
        optional_non_negative_int(business, "shipping_cutoff_hour", "business.shipping_cutoff_hour")
        if int(business["shipping_cutoff_hour"]) > 23:
            raise DocumentValidationError("business.shipping_cutoff_hour must be an hour of the day (0-23).")
    # Per-field provenance (source: stripe|manual|gbp|derived) so an auto-seed (Stripe Connect, later GBP)
    # never clobbers a tenant's own value. Fill-empty-only is the guarantee; this records where a value came
    # from (plans/BUSINESS_PROFILE_AND_GBP.md).
    sources = business.get("sources")
    if sources is not None:
        if not isinstance(sources, dict) or any(not isinstance(v, str) for v in sources.values()):
            raise DocumentValidationError("business.sources must be a map of field name to source string.")
    # RETIRED 2026-11-04 (plans/SITE_AS_BUSINESS_IDENTITY.md §P4). Brands belong to the business that
    # owns them, which is a Site (`Site.organization.brands`). Measured before removing: ZERO profiles
    # carried a brand in dev or prod, so there is no data to migrate and nothing to lose.
    #
    # REFUSED rather than ignored, which is the same call `same_as`'s retired `verified` boolean got: a
    # payload still sending it is asserting something about where brands live, and dropping it silently
    # would let a stale client believe it had saved one.
    if "brands" in business:
        raise DocumentValidationError(
            "business.brands is retired; brands belong to a Site (Site.organization.brands).")
    address = business.get("address")
    if address is not None:
        if not isinstance(address, dict):
            raise DocumentValidationError("business.address must be an object.")
        # PostalAddress-shaped so it maps straight to LocalBusiness JSON-LD when the local-SEO work lands.
        # street2 carries the suite/unit. Added when the business address form became the same one the
        # Shipping screen uses -- a business with a unit number had nowhere to put it, and appending it to
        # `street` would corrupt the streetAddress that goes into LocalBusiness JSON-LD.
        for field in ("street", "street2", "locality", "region", "postal_code", "country"):
            optional_string(address, field, f"business.address.{field}")
        _normalize_address_country(address)


def validate_notification(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "notification_id", "type", "title", "created_at"])
    if document.get("document_type") != "notification":
        raise DocumentValidationError("Notification document_type must be 'notification'.")
    if document.get("status", "unread") not in {"unread", "read", "archived"}:
        raise DocumentValidationError("Notification status is invalid.")


def validate_lead_submission(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "lead_id", "offer_id", "fields", "created_at"])
    if document.get("document_type") != "lead_submission":
        raise DocumentValidationError("Lead submission document_type must be 'lead_submission'.")
    if not isinstance(document.get("fields"), dict) or not document["fields"]:
        raise DocumentValidationError("Lead submission fields must be a non-empty object.")
    if document.get("status", "new") not in {"new", "contacted", "qualified", "archived"}:
        raise DocumentValidationError("Lead submission status is invalid.")
    consent = document.get("consent")
    if consent is not None and not isinstance(consent, dict):
        raise DocumentValidationError("Lead submission consent must be an object.")
    # A webinar registration carries both or neither: an occurrence without its event cannot be resolved,
    # and an event without an occurrence does not say which session.
    optional_string(document, "event_id", "Lead submission event_id")
    optional_string(document, "occurrence_id", "Lead submission occurrence_id")
    # ONE EXCEPTION, and it is the meaning of the flag: "tell me about the next one" names an event and
    # NO session, because none of them suited. This check refused it, so every such request was answered
    # with an error and nobody who asked was ever told (found 2026-12-16; plans/WEBINAR_SALES.md §7.2).
    if document.get("wants_next") is not None and not isinstance(document.get("wants_next"), bool):
        raise DocumentValidationError("Lead submission wants_next must be true or false.")
    if document.get("wants_next"):
        if not document.get("event_id") or document.get("occurrence_id"):
            raise DocumentValidationError(
                "A request to hear about the next session names its event and no session.")
    elif bool(document.get("event_id")) != bool(document.get("occurrence_id")):
        raise DocumentValidationError("Lead submission event_id and occurrence_id must be given together.")


def validate_cart(document: dict[str, Any]) -> None:
    """A server-side cart (plans/LISTICLE_AND_CART.md L2). Line prices are re-resolved server-side
    (domain/cart.py), so this shape-check guards persistence, not pricing trust."""
    require_fields(document, ["schema_version", "document_type", "tenant_id", "cart_id", "offer_id", "created_at"])
    if document.get("document_type") != "cart":
        raise DocumentValidationError("Cart document_type must be 'cart'.")
    items = document.get("line_items")
    # An emptied cart (last line removed) is valid — check the type, not truthiness.
    if not isinstance(items, list):
        raise DocumentValidationError("Cart line_items must be an array.")
    if len(items) > MAX_CART_LINES:
        raise DocumentValidationError(f"Cart may hold at most {MAX_CART_LINES} line items.")
    for line in items:
        if not isinstance(line, dict):
            raise DocumentValidationError("Each cart line must be an object.")
        if not str(line.get("product_id") or "").strip() and not str(line.get("service_id") or "").strip():
            raise DocumentValidationError("Each cart line needs a product_id or service_id.")
        if not str(line.get("price_id") or "").strip():
            raise DocumentValidationError("Each cart line needs a price_id.")
        # Whole numbers, not Python ints: a cart is LOADED and added to, so every line after the first
        # arrives back from DynamoDB as a Decimal. The bare isinstance check refused the second
        # add-to-cart outright -- never hit in production only because no cart has ever held two lines.
        qty = whole_number(line.get("qty"))
        if qty is None or not (1 <= qty <= MAX_LINE_QTY):
            raise DocumentValidationError(f"Cart line qty must be an integer from 1 to {MAX_LINE_QTY}.")
        if (amount := whole_number(line.get("unit_amount"))) is None or amount < 0:
            raise DocumentValidationError("Cart line unit_amount must be a non-negative integer.")
    # Slice D recovery fields (all optional).
    if document.get("email") is not None and not isinstance(document.get("email"), str):
        raise DocumentValidationError("Cart email must be a string.")
    if document.get("status", "open") not in CART_STATUSES:
        raise DocumentValidationError("Cart status must be 'open' or 'converted'.")
    if document.get("email_opted_out") is not None and not isinstance(document.get("email_opted_out"), bool):
        raise DocumentValidationError("Cart email_opted_out must be a boolean.")
    if document.get("page_url") is not None and not isinstance(document.get("page_url"), str):
        raise DocumentValidationError("Cart page_url must be a string.")
    if document.get("recovery") is not None and not isinstance(document.get("recovery"), dict):
        raise DocumentValidationError("Cart recovery must be an object.")


def validate_cart_token(document: dict[str, Any]) -> None:
    """An opaque identified-link / recovery token (plans/LISTICLE_AND_CART.md L2 Slice D)."""
    require_fields(document, ["schema_version", "document_type", "tenant_id", "token", "email", "created_at"])
    if document.get("document_type") != "cart_token":
        raise DocumentValidationError("Cart token document_type must be 'cart_token'.")
    if not str(document.get("token") or "").strip():
        raise DocumentValidationError("Cart token token is required.")
    if "@" not in str(document.get("email") or ""):
        raise DocumentValidationError("Cart token email must be an email address.")


REVIEW_TARGET_TYPES = {"product", "offer", "business"}
REVIEW_STATUSES = {"pending", "approved", "rejected"}
REVIEW_SOURCES = {"manual", "first_party", "gbp"}


def validate_review(document: dict[str, Any]) -> None:
    """A first-party review (plans/REVIEWS.md). Targets a product/offer/business; rating 1-5; author + body are
    rendered verbatim in the initial HTML and the JSON-LD. Only approved, non-GBP reviews are markup-eligible
    (Google forbids aggregating third-party/GBP reviews into your own AggregateRating)."""
    require_fields(document, ["schema_version", "document_type", "tenant_id", "review_id", "target", "rating", "author", "body"])
    if document.get("document_type") != "review":
        raise DocumentValidationError("Review document_type must be 'review'.")
    target = document.get("target")
    if not isinstance(target, dict) or target.get("type") not in REVIEW_TARGET_TYPES or not str(target.get("id") or "").strip():
        raise DocumentValidationError("Review target must be an object with a type (product|offer|business) and an id.")
    # Normalised back to a plain int, so a review that has been round-tripped through DynamoDB is stored
    # the way it was first written rather than carrying a Decimal onward.
    document["rating"] = require_int_in_range(document, "rating", 1, 5, "Review rating")
    require_string(document, "author", "Review author")
    require_string(document, "body", "Review body")
    optional_string(document, "title", "Review title", max_length=200)
    optional_string(document, "response", "Review response")
    optional_string(document, "review_date", "Review date")
    if document.get("status", "pending") not in REVIEW_STATUSES:
        raise DocumentValidationError("Review status must be one of: pending, approved, rejected.")
    if document.get("source", "manual") not in REVIEW_SOURCES:
        raise DocumentValidationError("Review source must be one of: manual, first_party, gbp.")


COLLECTION_RULES = {"manual", "all", "category"}
# How a Collection's members are laid out. `grid` is the default and is what every existing Collection
# gets, so adding this moves nothing. `masonry` is a column-flow gallery for UNORDERED browsing --
# `column-count` fills top-to-bottom per column, so ten items in five columns read 1,3,5,7,9 across the
# top and a curated ranking is destroyed. `listicle` is the ordered single column a Roundup needs
# (plans/ROUNDUP_PAGES.md §3) -- compact, a glance per member.
#
# `editorial` is the same ordered sequence given room to ARGUE: an eyebrow, its own headline, the image,
# the pitch and a button, per member. The author built the shape by hand out of content blocks and page
# ribbons to show what it should look like, and it is the right default for a Roundup -- but it is a
# LAYOUT, not generated elements. Elements would cap at two (RIBBON_MAX), would not grow when a product
# joins the Collection, and would leave `{count}` counting a grid that no longer matches the page.
COLLECTION_LAYOUTS = {"grid", "masonry", "listicle", "editorial"}


def validate_collection(document: dict[str, Any]) -> None:
    """A Collection (plans/SITE_COLLECTIONS.md): an ordered, curated group of a Site's landing pages with its own
    presentation. Reusable as a page section (a collection-embed) and — via the Site routing table, NEVER on this
    entity — optionally reachable at a path. Pure data: a Collection is URL-unaware (no slug, no `routable`). Its
    members are page references derived by `rule`: `manual` (explicit ordered members[]), `all` (every offer page
    on the Site), or `category` (offer pages in `category`)."""
    require_fields(document, ["schema_version", "document_type", "tenant_id", "collection_id", "site_id", "name"])
    if document.get("document_type") != "collection":
        raise DocumentValidationError("Collection document_type must be 'collection'.")
    require_string(document, "collection_id", "Collection id")
    require_string(document, "site_id", "Collection site_id")
    require_string(document, "name", "Collection name")
    # Optional, unlike a Site's: a Collection is reached through its Site and the mode-scoped repository
    # stamps it on write. Named `environment` until 2026-10-23 -- same rename, same reason.
    if document.get("stripe_mode") is not None:
        require_enum(document, "stripe_mode", SITE_STRIPE_MODES, "Collection stripe_mode")
    rule = document.get("rule", "manual")
    if rule not in COLLECTION_RULES:
        raise DocumentValidationError("Collection rule must be one of: manual, all, category.")
    if rule == "category":
        require_string(document, "category", "Collection category")
    else:
        optional_string(document, "category", "Collection category")
    optional_string_list(document, "members", "Collection members")  # ordered page_id references (manual rule)
    presentation = document.get("presentation")
    if presentation is not None:
        if not isinstance(presentation, dict):
            raise DocumentValidationError("Collection presentation must be an object.")
        optional_string(presentation, "heading", "Collection heading")
        if presentation.get("layout") is not None:
            require_enum(presentation, "layout", COLLECTION_LAYOUTS, "Collection presentation.layout")


def validate_semantic_model(model: Any) -> None:
    """The OfferSemanticModel (plans/OFFER_SEMANTIC_ANALYZER.md). Pure meaning — `facts` (stable values) +
    `interpretation` (opinions). This is the runtime contract the AI enrichment tier's output is validated
    against (plans/OFFER_SEMANTIC_P4.md); the deterministic analyzer already conforms.

    The check is DRIVEN BY THE SCHEMA (domain/semantic_schema.py :: OFFER_SEMANTIC_MODEL_SCHEMA) so the
    validator and schemas/OfferSemanticModel.schema.json can never disagree — the validator IS the schema. No
    `jsonschema` dependency (the repo keeps third-party deps out); check_schema is a small in-repo interpreter."""
    if not isinstance(model, dict):
        raise DocumentValidationError("Semantic model must be an object.")
    errors = check_schema(model, OFFER_SEMANTIC_MODEL_SCHEMA)
    if errors:
        raise DocumentValidationError("Semantic model is invalid: " + "; ".join(errors[:6]))


def validate_refund_request(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "refund_request_id", "status", "customer", "order_id", "created_at"])
    if document.get("document_type") != "refund_request":
        raise DocumentValidationError("Refund request document_type must be 'refund_request'.")
    customer = document.get("customer")
    if not isinstance(customer, dict):
        raise DocumentValidationError("Refund request customer must be an object.")
    require_fields(customer, ["email"])
    if document.get("status") not in {"new", "manual_review", "approved", "rejected", "refunded", "closed"}:
        raise DocumentValidationError("Refund request status is invalid.")
    if document.get("risk_level", "unknown") not in {"low", "medium", "high", "unknown"}:
        raise DocumentValidationError("Refund request risk_level is invalid.")


def validate_refund(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "refund_id", "order_id", "amount", "created_at"])
    if document.get("document_type") != "refund":
        raise DocumentValidationError("Refund document_type must be 'refund'.")
    if not isinstance(document.get("amount"), int) or isinstance(document.get("amount"), bool) or document["amount"] < 0:
        raise DocumentValidationError("Refund amount must be a non-negative integer (cents).")


def validate_webhook_event(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "event_id", "event_type", "processed_at"])
    if document.get("document_type") != "webhook_event":
        raise DocumentValidationError("Webhook event document_type must be 'webhook_event'.")


_LEDGER_ENTRY_TYPES = {
    "sale", "refund", "dispute", "dispute_won", "shipping_cost",
    "cost_adjustment", "fee_adjustment", "tax_remittance", "adjustment",
}
def _ledger_amount_components() -> set[str]:
    """The allowed keys, taken FROM the builders rather than restated here.

    The hand-written copy of this set rejected `shipping_revenue` the moment the ledger learned to record it
    (plans/SHIPPING_CHARGES.md phase 5) -- a validator refusing documents its own builders produce. Nothing
    called it yet, so nothing broke, which is exactly why it would have gone unnoticed until it did.
    """
    from stripe_link.domain.ledger import AMOUNT_COMPONENTS, BREAKDOWN_COMPONENTS

    return set(AMOUNT_COMPONENTS) | set(BREAKDOWN_COMPONENTS)


def validate_ledger_entry(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "entry_id", "entry_type", "occurred_at", "stripe_mode", "currency", "amounts", "idempotency_key"])
    if document.get("document_type") != "ledger_entry":
        raise DocumentValidationError("Ledger entry document_type must be 'ledger_entry'.")
    if document.get("entry_type") not in _LEDGER_ENTRY_TYPES:
        raise DocumentValidationError("Ledger entry entry_type is invalid.")
    # `stripe_mode`, the one name every repository stamps and filters on. It was `mode` on this document
    # and `stripe_mode` on every other, which is the drift that let a live upsell record itself as test
    # money (plans/STRIPE_MODE_STORAGE.md).
    if document.get("stripe_mode") not in {"test", "live"}:
        raise DocumentValidationError("Ledger entry stripe_mode must be 'test' or 'live'.")
    amounts = document.get("amounts")
    if not isinstance(amounts, dict):
        raise DocumentValidationError("Ledger entry amounts must be an object.")
    for key, value in amounts.items():
        if key not in _ledger_amount_components():
            raise DocumentValidationError(f"Unknown ledger amount component '{key}'.")
        if whole_number(value) is None:
            raise DocumentValidationError("Ledger amount components must be integers (minor units).")


def validate_calendar_connection(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "connection_id", "provider", "status"])
    if document.get("document_type") != "calendar_connection":
        raise DocumentValidationError("Calendar connection document_type must be 'calendar_connection'.")
    if document.get("provider") not in {"google"}:
        raise DocumentValidationError("Calendar connection provider is invalid.")
    # "disconnected" is the tenant's own doing and is RECOVERABLE: the row survives so a reconnect finds
    # its bookings calendar instead of making a second one. "revoked" is Google's doing. Both keep the
    # row and drop the token; only the reason differs.
    if document.get("status") not in {"connected", "disconnected", "revoked", "error"}:
        raise DocumentValidationError("Calendar connection status is invalid.")


# Site (the public aggregate root — plans/SITE_OBJECT.md, schemas/Site.schema.json v2).
SITE_STATUSES = {"draft", "active", "archived"}
# The Site's STRIPE MODE. Named for the axis it is -- it was `environment` until 2026-10-23, which is the
# word this codebase uses for the DEPLOYMENT (dev/prod), so a field holding `live`/`test` carried the name
# of a different axis and the two were read for each other more than once. See stripe_link/silo.py, which
# exists to keep deployment, Stripe mode and silo apart.
SITE_STRIPE_MODES = {"test", "live"}
SITE_HOSTING_TYPES = {"platform", "custom"}
SITE_INDEXING_ELIGIBILITY = {"blocked", "pending", "eligible", "revoked"}
SITE_ENTITY_TYPES = {
    "Organization", "OnlineStore", "LocalBusiness", "HomeAndConstructionBusiness",
    "HealthAndBeautyBusiness", "FoodEstablishment", "ProfessionalService", "Store",
}
# The allowlist and everything else about same_as verification lives in domain/social_links.py, so the
# renderer, the validator and the verifier cannot drift. Re-exported here because callers import it from
# documents.
from stripe_link.domain.social_links import (  # noqa: E402
    SAME_AS_HOSTS,
    SAME_AS_MAX,
    VERIFICATION_STATES,
    is_allowed_host,
    same_as_host,
)
# Local-business identity on Site.organization (Business Profile Phase 1): opening hours + geo let the
# renderer emit full LocalBusiness JSON-LD. Days are schema.org DayOfWeek names; times are 24h HH:MM.
_ORG_DAYS = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"}
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
# Page roles are metadata (JSON-LD @type / sitemap / robots / nav eligibility) — never a renderer branch.
# funnel_step is a post-checkout upsell/downsell page: routable on the custom domain but always noindex.
SITE_PAGE_TYPES = {
    "landing", "homepage", "collection", "category", "about", "contact", "faq",
    "legal", "checkout", "thank_you", "funnel_step", "blog", "article", "search_results",
}
_HOSTNAME_RE = re.compile(r"^(?!https?://)([a-z0-9-]+\.)+[a-z]{2,}$")
# Same shape as a platform subdomain label -- they share a namespace, so they must share a syntax.
_CREATOR_USERNAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])$")
_SITE_SLUG_RE = re.compile(r"^/$|^/[a-z0-9]+(?:-[a-z0-9]+)*(?:/[a-z0-9]+(?:-[a-z0-9]+)*)*$")


def validate_site(document: dict[str, Any]) -> None:
    """The Site: a tenant's public website (plans/SITE_OBJECT.md). Owns hostname(s), the Organization
    identity, navigation, SEO, indexing eligibility, and a slug->page route map. Enforces the load-bearing
    constraints; the full shape lives in schemas/Site.schema.json v2."""
    require_document_fields(document, "site", "site_id")
    if not is_site_id(document.get("site_id")):
        raise DocumentValidationError(f"Site site_id must match {SITE_ID_PATTERN}.")
    require_enum(document, "stripe_mode", SITE_STRIPE_MODES, "Site stripe_mode")
    require_string(document, "name", "Site name")
    require_enum(document, "status", SITE_STATUSES, "Site status")

    # hosting: the Site owns its hostname(s). platform_hostname permanent; custom_domain optional.
    hosting = document.get("hosting")
    if not isinstance(hosting, dict):
        raise DocumentValidationError("Site hosting must be an object.")
    require_enum(hosting, "type", SITE_HOSTING_TYPES, "Site hosting.type")
    platform_hostname = hosting.get("platform_hostname")
    if not isinstance(platform_hostname, str) or not _HOSTNAME_RE.match(platform_hostname):
        raise DocumentValidationError("Site hosting.platform_hostname must be a bare hostname.")
    # The link-in-bio handle (plans/CREATOR_DOMAIN_SERVING.md). Optional -- absent means "use the subdomain
    # label" -- and shaped exactly like a subdomain label, because it lives in the same namespace and the same
    # first-claim-wins registry. Validated here so a hand-posted Site cannot claim a handle the wizard would
    # have refused, e.g. one with a slash in it, which would break the path-on-apex routing key.
    creator_handle = hosting.get("creator_username")
    if creator_handle is not None and (
            not isinstance(creator_handle, str) or not _CREATOR_USERNAME_RE.match(creator_handle)):
        raise DocumentValidationError(
            "Site hosting.creator_username must be 3-63 lowercase letters, numbers or hyphens.")
    # Addresses this Site used to answer on. Server-owned history, not tenant input -- they drive what the
    # edge does with the OLD address (a retired handle stops resolving, a moved-from hostname redirects), so a
    # client that could write arbitrary entries here could point a stranger's address at itself.
    for field in ("retired_usernames", "retired_hostnames"):
        entries = hosting.get(field)
        if entries is None:
            continue
        if not isinstance(entries, list) or not all(isinstance(e, str) and e.strip() for e in entries):
            raise DocumentValidationError(f"Site hosting.{field} must be a list of strings.")
    custom_domain = hosting.get("custom_domain")
    if custom_domain is not None and not (isinstance(custom_domain, str) and _HOSTNAME_RE.match(custom_domain)):
        raise DocumentValidationError("Site hosting.custom_domain must be a bare hostname or null.")
    if hosting.get("type") == "custom" and not custom_domain:
        raise DocumentValidationError("Site hosting.type 'custom' requires a custom_domain.")
    verification = hosting.get("verification")
    if verification is not None and not isinstance(verification, dict):
        raise DocumentValidationError("Site hosting.verification must be an object.")

    validate_site_organization(document.get("organization"))

    navigation = document.get("navigation")
    if navigation is not None:
        if not isinstance(navigation, dict):
            raise DocumentValidationError("Site navigation must be an object.")
        for key in ("primary", "footer"):
            menu = navigation.get(key)
            if menu is not None and (not isinstance(menu, list) or any(not (isinstance(s, str) and _SITE_SLUG_RE.match(s)) for s in menu)):
                raise DocumentValidationError(f"Site navigation.{key} must be an array of slugs.")

    indexing = document.get("indexing")
    if indexing is not None:
        if not isinstance(indexing, dict):
            raise DocumentValidationError("Site indexing must be an object.")
        if indexing.get("eligibility") is not None:
            require_enum(indexing, "eligibility", SITE_INDEXING_ELIGIBILITY, "Site indexing.eligibility")
        # The tenant's "discover in search" switch (default True): when False every page is noindex and the
        # storefront chrome renders in its plain no-SEO form. See connect_sync.site_seo_enabled.
        optional_bool(indexing, "seo_enabled", "Site indexing.seo_enabled")

    # seo: site-wide SEO config — webmaster verification tokens (SEO-16), title suffix, IndexNow key.
    seo = document.get("seo")
    if seo is not None:
        if not isinstance(seo, dict):
            raise DocumentValidationError("Site seo must be an object.")
        for field in ("title_suffix", "google_site_verification", "bing_site_verification",
                      "pinterest_site_verification", "indexnow_key", "default_og_image", "description_cta"):
            optional_string(seo, field, f"Site seo.{field}")

    # pages: slug-keyed route map. May be empty — a Site can exist before any pages attach (the Site is
    # the aggregate root; pages hang off it). A page_id belongs to at most one Site (checked at the handler).
    pages = document.get("pages")
    if pages is None:
        pages = {}
    if not isinstance(pages, dict):
        raise DocumentValidationError("Site pages must be an object.")
    for slug, entry in pages.items():
        if not (isinstance(slug, str) and _SITE_SLUG_RE.match(slug)):
            raise DocumentValidationError(f"Site page slug '{slug}' is invalid.")
        if not isinstance(entry, dict):
            raise DocumentValidationError(f"Site page '{slug}' must be an object.")
        if not re.match(r"^page_[A-Za-z0-9]+$", str(entry.get("page_id") or "")):
            raise DocumentValidationError(f"Site page '{slug}' page_id must match ^page_[A-Za-z0-9]+$.")
        if entry.get("page_type") is not None:
            require_enum(entry, "page_type", SITE_PAGE_TYPES, f"Site page '{slug}' page_type")
        optional_string(entry, "label", f"Site page '{slug}' label", max_length=SITE_PAGE_LABEL_MAX)
        optional_bool(entry, "enabled", f"Site page '{slug}' enabled")
        # Denormalized at publish so a category page resolves its grid off the route map without loading every
        # page: the offer a landing page renders, and its product category (plans/SITE_OBJECT.md §2.5b Slice 2).
        # `category` on a page_type=category entry is instead the category that page LISTS.
        optional_string(entry, "offer_id", f"Site page '{slug}' offer_id")
        optional_string(entry, "category", f"Site page '{slug}' category")
        # Crawl facts, denormalized at publish so the sitemap can be built from the route map without
        # loading and RE-RENDERING every page (plans/OFFERLESS_PAGES_IN_BUILDER.md P5). `indexable` is the
        # page's FINAL robots answer, which cannot be re-derived cheaply: the thin-content demotion depends
        # on the rendered word count, so only the publisher knows it, and only at the moment it rendered.
        # Absent means "never published since this existed" and the page is left out of the sitemap --
        # listing a URL we are not sure is indexable is the contradiction the sitemap exists to avoid.
        optional_bool(entry, "indexable", f"Site page '{slug}' indexable")
        optional_non_negative_int(entry, "lastmod", f"Site page '{slug}' lastmod")
        optional_string_list(entry, "images", f"Site page '{slug}' images")
        # A Sale/Flash-Sale context view (plans/SALES_FUNNELS.md P1c) points at a base page but serves its
        # sibling artifact rendered in this price context.
        if entry.get("price_context") is not None:
            require_enum(entry, "price_context", {"sale", "flash_sale"}, f"Site page '{slug}' price_context")
        # A reserved funnel slug (/upsell //downsell //thank-you, plans/SALES_FUNNELS.md P2b; /extras before
        # checkout, plans/ORDER_BUMP_PLATFORM_FEE.md B1.15)
        # points at the base sales page but serves a synthetic funnel artifact the resolver derives from the
        # role + the offer's sequence/carousel strategy.
        if entry.get("funnel_role") is not None:
            require_enum(entry, "funnel_role", {"upsell", "downsell", "thank_you", "extras"}, f"Site page '{slug}' funnel_role")
        if entry.get("strategy") is not None:
            require_enum(entry, "strategy", {"sequence", "carousel"}, f"Site page '{slug}' strategy")

    optional_non_negative_int(document, "revision", "Site revision")
    for field in ("created_at", "updated_at"):
        value = document.get(field)
        # DynamoDB returns numbers as Decimal, so a Site re-validated after a read (e.g. connecting a domain)
        # carries Decimal timestamps — accept an integral Decimal as well as a plain int.
        if isinstance(value, bool) or not isinstance(value, (int, Decimal)) or (isinstance(value, Decimal) and value % 1 != 0):
            raise DocumentValidationError(f"Site {field} must be an integer.")


def validate_site_organization(organization: Any) -> None:
    """The Site's single-source-of-truth public identity (SITE_OBJECT.md §2.1). Every field optional; only
    verifiable data is ever emitted. Shape-checked so malformed identity can't reach the renderer."""
    if organization is None:
        return
    if not isinstance(organization, dict):
        raise DocumentValidationError("Site organization must be an object.")
    optional_string(organization, "name", "organization.name", max_length=120)
    optional_string(organization, "legal_name", "organization.legal_name", max_length=200)
    # Brands THIS business owns (plans/SITE_AS_BUSINESS_IDENTITY.md §P3b). Uncapped and untrimmed, exactly
    # like `business.brands` it moves from: a stricter rule here would refuse a list the tenant could
    # already save on their profile, which is a migration that fails on its own data.
    brands = organization.get("brands")
    if brands is not None and (not isinstance(brands, list)
                               or any(not isinstance(brand, str) for brand in brands)):
        raise DocumentValidationError("organization.brands must be an array of strings.")
    # Per-field provenance, so an auto-seed never clobbers a value the tenant set (see
    # domain/connect_sync.seed_business_identity, which still writes the tenant profile's copy).
    sources = organization.get("sources")
    if sources is not None and (not isinstance(sources, dict)
                                or any(not isinstance(v, str) for v in sources.values())):
        raise DocumentValidationError(
            "organization.sources must be a map of field name to source string.")
    if organization.get("entity_type") is not None:
        require_enum(organization, "entity_type", SITE_ENTITY_TYPES, "organization.entity_type")
    if organization.get("business_type") is not None:
        require_enum(organization, "business_type", BUSINESS_TYPES, "organization.business_type")
    optional_string(organization, "description", "organization.description", max_length=500)
    require_e164(organization, "telephone", "Organization phone")
    optional_string(organization, "email", "organization.email")
    # The address is freely editable; whether it has been PROVEN is server-owned, so these are shape-
    # checked and ACCEPTED rather than rejected. Rejecting them would reject our own writes: the Site is
    # re-validated on the way out (publish re-runs validate_site over the stored document), the same
    # reason same_as verification is merged at the write boundary instead of validated away.
    if organization.get("email_verified") is not None and not isinstance(organization["email_verified"], bool):
        raise DocumentValidationError("organization.email_verified must be a boolean.")
    if organization.get("email_verified_at") is not None and whole_number(organization["email_verified_at"]) is None:
        raise DocumentValidationError("organization.email_verified_at must be a whole number of seconds.")
    pending = organization.get("email_verification")
    if pending is not None and not isinstance(pending, dict):
        raise DocumentValidationError("organization.email_verification must be an object.")
    optional_string(organization, "founding_date", "organization.founding_date")
    address = organization.get("address")
    if address is not None:
        if not isinstance(address, dict):
            raise DocumentValidationError("organization.address must be an object.")
        for field in ("street", "locality", "region", "postal_code", "country"):
            optional_string(address, field, f"organization.address.{field}")
        _normalize_address_country(address)
    # THIS business's working day (plans/SHIPPING_PER_SITE.md §S1). Both absent inherit the account's,
    # which is why neither is required and why `None` is a meaningful value rather than a missing one.
    optional_string(organization, "timezone", "organization.timezone", max_length=64)
    if organization.get("shipping_cutoff_hour") is not None:
        hour = whole_number(organization.get("shipping_cutoff_hour"))
        if hour is None or not 0 <= hour <= 23:
            raise DocumentValidationError(
                "organization.shipping_cutoff_hour must be an hour of the day (0-23).")
    logo = organization.get("logo")
    if logo is not None and not isinstance(logo, dict):
        raise DocumentValidationError("organization.logo must be an object.")
    for list_field in ("area_served", "currencies"):
        if organization.get(list_field) is not None:
            optional_string_list(organization, list_field, f"organization.{list_field}")
    same_as = organization.get("same_as")
    if same_as is not None:
        if not isinstance(same_as, list):
            raise DocumentValidationError("organization.same_as must be an array.")
        if len(same_as) > SAME_AS_MAX:
            raise DocumentValidationError(f"organization.same_as allows at most {SAME_AS_MAX} entries.")
        for entry in same_as:
            if not isinstance(entry, dict) or not isinstance(entry.get("url"), str):
                raise DocumentValidationError("Each organization.same_as entry must be an object with a url.")
            host = same_as_host(entry["url"])
            if not is_allowed_host(host):
                raise DocumentValidationError(f"organization.same_as host '{host}' is not an allowed profile host.")
            # The pre-2026-09-09 boolean. It gated sameAs while being client-settable, so it was an
            # impersonation hole rather than a guarantee. Rejected rather than ignored: a payload still
            # sending it is asserting something we must not silently drop on the floor.
            if "verified" in entry:
                raise DocumentValidationError(
                    "organization.same_as no longer accepts 'verified'; verification state is server-owned.")
            verification = entry.get("verification")
            if verification is not None:
                if not isinstance(verification, dict):
                    raise DocumentValidationError("organization.same_as verification must be an object.")
                if verification.get("state") not in VERIFICATION_STATES:
                    raise DocumentValidationError(
                        f"organization.same_as verification.state must be one of {sorted(VERIFICATION_STATES)}.")

    # Local-business fields (Business Profile Phase 1) — power full LocalBusiness JSON-LD. All optional.
    optional_string(organization, "place_id", "organization.place_id", max_length=200)
    if organization.get("review_destination") is not None and organization.get("review_destination") not in {"junior_bay", "google"}:
        raise DocumentValidationError("organization.review_destination must be 'junior_bay' or 'google'.")
    gbp_url = organization.get("gbp_url")
    if gbp_url is not None and not (isinstance(gbp_url, str) and gbp_url.startswith(("http://", "https://"))):
        raise DocumentValidationError("organization.gbp_url must be an HTTP(S) URL.")
    geo = organization.get("geo")
    if geo is not None:
        if not isinstance(geo, dict):
            raise DocumentValidationError("organization.geo must be an object.")
        for coord in ("latitude", "longitude"):
            value = geo.get(coord)
            if value is not None and real_number(value) is None:
                raise DocumentValidationError(f"organization.geo.{coord} must be a number.")
    hours = organization.get("opening_hours")
    if hours is not None:
        if not isinstance(hours, list):
            raise DocumentValidationError("organization.opening_hours must be an array.")
        for spec in hours:
            if not isinstance(spec, dict):
                raise DocumentValidationError("Each organization.opening_hours entry must be an object.")
            days = spec.get("days")
            if not isinstance(days, list) or not days or any(d not in _ORG_DAYS for d in days):
                raise DocumentValidationError("organization.opening_hours[].days must be a non-empty list of day names (Monday..Sunday).")
            for field in ("opens", "closes"):
                if not (isinstance(spec.get(field), str) and _HHMM_RE.match(spec.get(field, ""))):
                    raise DocumentValidationError(f"organization.opening_hours[].{field} must be a 24h time (HH:MM).")


def validate_route(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "short_code", "target_type"])
    if document.get("document_type") != "route":
        raise DocumentValidationError("Route document_type must be 'route'.")
    target_type = document.get("target_type")
    if target_type not in {"page", "url", "experiment"}:
        raise DocumentValidationError("Route target_type must be 'page', 'url', or 'experiment'.")
    required_target = {"page": "target_page_id", "url": "target_url", "experiment": "target_experiment_id"}[target_type]
    require_fields(document, [required_target])


def validate_experiment(document: dict[str, Any]) -> None:
    require_fields(
        document,
        ["schema_version", "document_type", "tenant_id", "experiment_id", "name", "status", "control_page_id", "variants"],
    )
    if document.get("document_type") != "experiment":
        raise DocumentValidationError("Experiment document_type must be 'experiment'.")
    if document.get("status") not in {"draft", "running", "paused", "completed"}:
        raise DocumentValidationError("Experiment status must be 'draft', 'running', 'paused', or 'completed'.")

    variants = document.get("variants")
    if not isinstance(variants, list) or len(variants) < 2:
        raise DocumentValidationError("Experiment must have at least two variants.")

    keys: set[str] = set()
    page_ids: set[str] = set()
    total_weight = 0
    for variant in variants:
        if not isinstance(variant, dict):
            raise DocumentValidationError("Each experiment variant must be an object.")
        require_fields(variant, ["key", "page_id", "weight"])
        key = variant["key"]
        if key in keys:
            raise DocumentValidationError("Experiment variant keys must be unique.")
        keys.add(key)
        page_ids.add(variant["page_id"])
        weight = whole_number(variant.get("weight"))
        if weight is None or weight < 0:
            raise DocumentValidationError("Experiment variant weight must be a non-negative integer.")
        total_weight += weight

    if total_weight <= 0:
        raise DocumentValidationError("Experiment variant weights must sum to a positive number.")
    if document.get("control_page_id") not in page_ids:
        raise DocumentValidationError("Experiment control_page_id must match one of the variants.")


def validate_legal_page(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "page_id"])
    if document.get("document_type") != "legal_page":
        raise DocumentValidationError("Legal page document_type must be 'legal_page'.")
    if document.get("page_id") not in {"terms", "privacy", "refund"}:
        raise DocumentValidationError("Legal page page_id must be 'terms', 'privacy', or 'refund'.")


def validate_enabled_services(services: Any) -> None:
    """The delivery speeds a tenant offers. Validated because nothing did -- the JSON schema described this
    shape and no runtime check enforced it (plans/SHIPPING_ELEMENT.md).

    `source` records provenance: `rate` means the service was adopted from a live carrier quote, so its code
    and carrier are the CARRIER's and the screen locks them. A hand-edited service code is one that can never
    be quoted, and nothing says so until a buyer sees no options.
    """
    if services is None:
        return
    if not isinstance(services, list):
        raise DocumentValidationError("Shipping config enabled_services must be an array.")
    seen = set()
    for index, service in enumerate(services):
        if not isinstance(service, dict):
            raise DocumentValidationError(f"Shipping config enabled_services[{index}] must be an object.")
        token = require_string(service, "service_token", f"enabled_services[{index}].service_token")
        if token in seen:
            # Two entries with one code are indistinguishable to everything downstream, and the second is
            # dead configuration the tenant believes is live.
            raise DocumentValidationError(
                f"Shipping config enabled_services[{index}] repeats the service code '{token}'.")
        seen.add(token)
        optional_string(service, "carrier", f"enabled_services[{index}].carrier", max_length=40)
        optional_string(service, "label", f"enabled_services[{index}].label", max_length=80)
        for field in ("transit_days_min", "transit_days_max"):
            optional_non_negative_int(service, field, f"enabled_services[{index}].{field}")
        low, high = service.get("transit_days_min"), service.get("transit_days_max")
        if low is not None and high is not None and int(high) < int(low):
            raise DocumentValidationError(
                f"Shipping config enabled_services[{index}] is slower than it is fast.")
        if service.get("source") is not None:
            require_enum(service, "source", {"rate", "manual"}, f"enabled_services[{index}].source")


def validate_combined_shipping(block: Any) -> None:
    """Whether extras (bumps, upsells) ride free with the original order.

    plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P5. One flag, because it is one decision -- and a decision
    rather than a default: the ledger records the real carrier cost either way, so `shipping_margin`
    reports what the policy costs instead of hiding it.
    """
    if block is None:
        return
    if not isinstance(block, dict):
        raise DocumentValidationError("Shipping config combined_shipping must be an object.")
    if block.get("extras_ship_free") is not None and not isinstance(block.get("extras_ship_free"), bool):
        raise DocumentValidationError(
            "Shipping config combined_shipping.extras_ship_free must be true or false.")


def validate_product_shipping_class(document: dict[str, Any]) -> None:
    """Refuse the product shapes that different parts of the system used to read differently.

    plans/SHIPPING_MANAGEMENT.md §9.5 (approved 2026-12-10). The classification itself is
    `shipping_scope.classify`; this keeps a save from introducing a combination it cannot express:

    - a product with no type has nothing to rank its other properties by;
    - a product that is not physical cannot require shipping -- a download or a service has nothing to post;
    - `shipping_management` chooses WHO ships, so it belongs only to a product that ships.

    A physical product that says `requires_shipping: false` stays valid: the dashboard writes it for a
    physical lead-capture product, and it also fits collection in person. Existing records are not
    re-validated by this; nothing is rewritten.
    """
    from stripe_link.domain import shipping_scope

    kind = str(document.get("product_type") or "").strip()
    if not kind:
        raise DocumentValidationError("Product product_type must be provided.")
    fulfillment = document.get("fulfillment") if isinstance(document.get("fulfillment"), dict) else {}
    if kind != shipping_scope.PHYSICAL and fulfillment.get("requires_shipping") is True:
        raise DocumentValidationError(
            f"A {kind} product cannot require shipping. Only a physical product is shipped.")
    management = fulfillment.get("shipping_management")
    if management is None:
        return
    if management not in shipping_scope.MANAGEMENT:
        raise DocumentValidationError(
            "Product fulfillment.shipping_management must be one of: platform, external.")
    if shipping_scope.classify(document) not in shipping_scope.MANAGEMENT:
        raise DocumentValidationError(
            "Product fulfillment.shipping_management applies only to a physical product that is shipped.")


def validate_shipping_zones(zones: Any, boxes: Any = None) -> None:
    """Ordered destination zones -- what buyers pay, by where they are (plans/SHIPPING_ELEMENT.md).

    Three rules, each because a violation is SILENT rather than visible:

    - **A country in two non-catch-all zones.** With first-match-wins the second one is not an error the tenant
      sees, it is dead configuration they believe is live. The author's rule.
    - **A catch-all anywhere but last.** Every zone after it is unreachable, for the same reason.
    - **A rule that cannot produce a number.** `flat` with no amount prices nothing, and a page asking for a
      price would get silence at the moment a buyer is deciding.
    """
    if zones is None:
        return
    from stripe_link.domain.shipping_zones import (ANYWHERE, FALLBACK_KINDS, FLAT, FREE, PER_ITEM, RULE_TYPES,
                                                   zone_countries)

    if not isinstance(zones, list):
        raise DocumentValidationError("Shipping config zones must be an array.")
    seen: dict[str, int] = {}
    for index, zone in enumerate(zones):
        if not isinstance(zone, dict):
            raise DocumentValidationError(f"Shipping config zones[{index}] must be an object.")
        optional_string(zone, "name", f"zones[{index}].name", max_length=120)
        destinations = zone.get("destinations")
        if not isinstance(destinations, list) or not destinations:
            raise DocumentValidationError(
                f"Shipping config zones[{index}] needs at least one destination.")
        countries = zone_countries(zone)
        if not countries:
            raise DocumentValidationError(
                f"Shipping config zones[{index}] has no usable country code.")
        if ANYWHERE in countries and index != len(zones) - 1:
            raise DocumentValidationError(
                f"Shipping config zones[{index}] is the catch-all ('*') but is not last; "
                f"every zone after it would be unreachable.")
        for code in countries:
            if code == ANYWHERE:
                continue
            if code in seen:
                raise DocumentValidationError(
                    f"Shipping config zones[{index}] repeats country '{code}', already claimed by "
                    f"zones[{seen[code]}]. First match wins, so the later zone would never apply.")
            seen[code] = index
        for destination in destinations:
            if not isinstance(destination, dict):
                raise DocumentValidationError(
                    f"Shipping config zones[{index}] destinations must be objects.")
            require_string(destination, "country", f"zones[{index}].country")
            if destination.get("regions") is not None:
                optional_string_list(destination, "regions", f"zones[{index}].regions")

        rule = zone.get("rule")
        if not isinstance(rule, dict):
            raise DocumentValidationError(f"Shipping config zones[{index}] needs a rule.")
        require_enum(rule, "type", set(RULE_TYPES), f"zones[{index}].rule.type")
        optional_non_negative_int(rule, "amount", f"zones[{index}].rule.amount")
        if rule.get("services") is not None:
            optional_string_list(rule, "services", f"zones[{index}].rule.services")
        if rule["type"] == FLAT and rule.get("amount") is None:
            raise DocumentValidationError(
                f"Shipping config zones[{index}] is a flat rate with no amount, so it prices nothing.")
        if rule["type"] == PER_ITEM and rule.get("amount") is None:
            raise DocumentValidationError(
                f"Shipping config zones[{index}] is a rate per item with no amount, so it prices nothing.")
        # THE EXTERNAL SHIPPING FALLBACK (plans/SHIPPING_MANAGEMENT.md §4.2). One enum and one amount, so
        # "per order" and "per item" cannot both be on -- and checked HERE so a direct API request cannot
        # do what the screen's radio group prevents. Absent is allowed: it means "not answered", which is
        # refused at the affected checkout, never at the save.
        fallback = zone.get("external_shipping_fallback")
        if fallback is not None:
            where = f"zones[{index}].external_shipping_fallback"
            if not isinstance(fallback, dict):
                raise DocumentValidationError(f"Shipping config {where} must be an object.")
            unknown = sorted(set(fallback) - {"kind", "amount"})
            if unknown:
                raise DocumentValidationError(
                    f"Shipping config {where} takes only kind and amount, not {', '.join(unknown)}.")
            require_enum(fallback, "kind", set(FALLBACK_KINDS), f"{where}.kind")
            optional_non_negative_int(fallback, "amount", f"{where}.amount")
            if fallback["kind"] == FREE and int(fallback.get("amount") or 0) != 0:
                raise DocumentValidationError(
                    f"Shipping config {where} is free, so it cannot carry an amount.")
            if fallback["kind"] != FREE and fallback.get("amount") is None:
                raise DocumentValidationError(
                    f"Shipping config {where} needs an amount. Zero is allowed and means free.")
        # NOT validated: whether a `flat_rate_box` zone has a priced box yet.
        #
        # It was, and it was wrong. Refusing the SAVE meant a tenant could not record "the US is priced by
        # box" and then go and price the boxes -- which is the obvious order to do it in, and the order the
        # screen's own layout suggests, since Boxes sits below Zones. Reported 2026-10-01 as "zones are not
        # being saved": the whole document was rejected and the tenant saw a hint that read as advisory.
        #
        # A validator should refuse INCOHERENT data, not INCOMPLETE configuration. The gap is already
        # reported where it matters -- `shipping_charges.resolve_options` answers `needs: box_price`, the
        # quote endpoint relays it, and the screen says "No box has a price for US yet" while they work.

    # NOT validated: whether a catch-all zone exists at all.
    #
    # It was, on the reasoning that without one "a buyer from an unlisted country reaches undefined
    # behaviour at the moment of purchase". That premise turned out to be false. A country no zone claims
    # is not undefined, it is UNSERVED, and every layer already answers it that way: `rule_for` returns
    # {}, `ships_to` says False, `resolve_options` reports `source: unserved` with an empty `mode`
    # specifically so a caller cannot read it as "free", `allowed_countries` omits it so Stripe never
    # offers the address, and the shipping element never lists it.
    #
    # What the rule actually did was make the catch-all mandatory, and a seller who ships domestically
    # only has no way to say so -- the one thing they most need to say (author, 2026-10-04: *"so that
    # tenants can force the shipping element to ship within the United States only"*). Refusing that is
    # the validator deciding a commercial policy, which is not its job.
    #
    # A catch-all in the WRONG PLACE is still refused above: every zone after it is unreachable, which is
    # incoherent data rather than an incomplete configuration.


def validate_shipping_config(document: dict[str, Any]) -> None:
    from stripe_link.domain.shipping import SITE_OVERRIDABLE, SITE_OVERRIDABLE_FLAGS

    # Only the provider is required. A tenant must be able to save a key and TEST it before filling in
    # addresses -- testing is the first thing anyone wants to do, and gating it behind the most tedious
    # part of the form is backwards. Whether the config is COMPLETE enough to buy a label is a different
    # question, answered by label_readiness() rather than by refusing the save.
    require_fields(document, ["schema_version", "document_type", "tenant_id", "provider"])
    optional_bool(document, "enabled", "Shipping config enabled")
    # The DELIBERATE off switch, distinct from `enabled: false` -- see shipping.shipping_opted_out for
    # why those are different facts and why conflating them would have broken every existing tenant.
    optional_bool(document, "enabled_opt_out", "Shipping config enabled_opt_out")
    validate_enabled_services(document.get("enabled_services"))
    validate_shipping_zones(document.get("zones"), document.get("boxes"))
    # Per-Site overrides (plans/SHIPPING_PER_SITE.md §S3). Shape-checked, and the ZONES inside an override
    # go through the same validator as the account's -- a Site must not be able to store a zone shape the
    # account could not, or the override would be the way around the rule.
    sites = document.get("sites")
    if sites is not None:
        if not isinstance(sites, dict):
            raise DocumentValidationError("Shipping config sites must be an object keyed by site_id.")
        for site_id, override in sites.items():
            if not is_site_id(site_id):
                raise DocumentValidationError(
                    f"Shipping config sites key '{site_id}' must look like 'site_xxx'.")
            if not isinstance(override, dict):
                raise DocumentValidationError(f"Shipping config sites['{site_id}'] must be an object.")
            allowed = set(SITE_OVERRIDABLE) | set(SITE_OVERRIDABLE_FLAGS)
            unknown = set(override) - allowed
            if unknown:
                raise DocumentValidationError(
                    f"Shipping config sites['{site_id}'] may only override "
                    f"{sorted(allowed)}; got {sorted(unknown)}.")
            for flag in SITE_OVERRIDABLE_FLAGS:
                if override.get(flag) is not None and not isinstance(override[flag], bool):
                    raise DocumentValidationError(
                        f"Shipping config sites['{site_id}'].{flag} must be true or false.")
            for field in ("ship_from_address", "return_address"):
                address = override.get(field)
                if address:
                    if not isinstance(address, dict):
                        raise DocumentValidationError(
                            f"Shipping config sites['{site_id}'].{field} must be an object.")
                    require_fields(address, ["name", "street1", "city", "state", "postal_code", "country"])
            if override.get("zones"):
                validate_shipping_zones(override.get("zones"), document.get("boxes"))
    validate_combined_shipping(document.get("combined_shipping"))
    if document.get("document_type") != "shipping_config":
        raise DocumentValidationError("Shipping config document_type must be 'shipping_config'.")
    provider = document.get("provider")
    if not isinstance(provider, dict):
        raise DocumentValidationError("Shipping config provider must be an object.")
    require_fields(provider, ["name"])
    if provider.get("name") not in {"shippo", "easypost", "shipstation", "easyship", "mock"}:
        raise DocumentValidationError("Shipping provider is invalid.")
    for field in ["ship_from_address", "return_address"]:
        address = document.get(field)
        if address is None:
            continue  # absent is allowed; return_address absent MEANS the ship-from address
        if not isinstance(address, dict):
            raise DocumentValidationError(f"Shipping config {field} must be an object.")
        # A PARTIAL address is still refused: half an address buys a label that cannot be delivered, and
        # "not set yet" is a state the screen can explain while "missing its postcode" is not.
        require_fields(address, ["name", "street1", "city", "state", "postal_code", "country"])
    parcel = document.get("default_parcel")
    if parcel is not None:
        # Deprecated and read by nothing -- kept only so documents saved before the box catalog existed
        # still validate.
        if not isinstance(parcel, dict):
            raise DocumentValidationError("Shipping config default_parcel must be an object.")
        require_fields(parcel, ["length", "width", "height", "weight", "distance_unit", "mass_unit"])
    boxes = document.get("boxes")
    if boxes is not None:
        if not isinstance(boxes, list):
            raise DocumentValidationError("Shipping config boxes must be an array.")
        seen = set()
        for box in boxes:
            if not isinstance(box, dict):
                raise DocumentValidationError("Each shipping box must be an object.")
            require_fields(box, ["name", "length", "width", "height"])
            name = str(box.get("name") or "").strip()
            if name.casefold() in seen:
                # Two boxes with one name is a table a tenant cannot edit with any confidence.
                raise DocumentValidationError(f"Shipping box '{name}' is listed more than once.")
            seen.add(name.casefold())
            for field in ("length", "width", "height"):
                try:
                    if float(box[field]) <= 0:
                        raise ValueError
                except (TypeError, ValueError):
                    raise DocumentValidationError(
                        f"Shipping box '{name}' {field} must be a positive number.") from None
            # Rigid carton or soft pack. Refused rather than coerced when unrecognised: the two behave
            # differently at pack time -- a soft pack lets a compressible item exceed its thickness -- so a
            # typo silently choosing the wrong one would mis-size parcels with nothing to show for it.
            # Absent is fine and means a box, which is the safe assumption.
            kind = box.get("kind")
            if kind is not None and str(kind) not in ("box", "soft_pack"):
                raise DocumentValidationError(
                    f"Shipping box '{name}' kind must be 'box' or 'soft_pack'.")
            optional_string(box, "template", f"Shipping box '{name}' template")
            # Absent max_weight means no stated limit, which is the common case for a tenant's own carton.
            if box.get("max_weight") is not None:
                try:
                    if float(box["max_weight"]) <= 0:
                        raise ValueError
                except (TypeError, ValueError):
                    raise DocumentValidationError(
                        f"Shipping box '{name}' max_weight must be a positive number when set.") from None


def validate_customer(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "customer_id", "contact", "summary"])
    if document.get("document_type") != "customer":
        raise DocumentValidationError("Customer document_type must be 'customer'.")
    contact = document.get("contact")
    if not isinstance(contact, dict):
        raise DocumentValidationError("Customer contact must be an object.")
    require_fields(contact, ["email"])
    summary = document.get("summary")
    if not isinstance(summary, dict):
        raise DocumentValidationError("Customer summary must be an object.")
    if int(summary.get("total_orders") or 0) < 0:
        raise DocumentValidationError("Customer total_orders cannot be negative.")
    transaction_history = document.get("transaction_history") or []
    if not isinstance(transaction_history, list):
        raise DocumentValidationError("Customer transaction_history must be an array.")
    for transaction in transaction_history:
        if not isinstance(transaction, dict):
            raise DocumentValidationError("Each customer transaction must be an object.")
        require_fields(transaction, ["transaction_id", "type", "created_at"])


# What a SERVICE price may be, which is narrower than what a product price may be. `customer_chooses` stays
# out: a pay-what-you-want booked service is Phase 4 of plans/SERVICES_IN_OFFERS.md and nothing implements it.
#
# `recurring` was refused here too until 2026-09-20, for a good reason -- the resolver did not apply
# `recurring_terms`, so such a price resolved to a ONE-OFF charge and the customer paid once for something
# sold monthly. It is admitted now because the rest of the feature exists: the resolver honours it, checkout
# flips to subscription mode, and each paid cycle grants BOOKING CREDITS the customer spends through the
# booking flow (plans/RECURRING_SERVICES.md §4b). Widening this constant without those is how the mis-charge
# comes back.
SERVICE_PRICING_MODELS = {"one_time", "recurring"}


def _validate_service_price(price: dict[str, Any], *, where: str) -> None:
    model = price.get("pricing_model")
    if model is not None and model not in SERVICE_PRICING_MODELS:
        raise DocumentValidationError(
            f"{where} pricing_model must be one of: {', '.join(sorted(SERVICE_PRICING_MODELS))}. "
            "Pay-what-you-want services are not supported (plans/RECURRING_SERVICES.md)."
        )
    if model == "recurring":
        # The SAME rule the product path uses, not a parallel one -- the interval is required rather than
        # defaulted, because defaulting it would silently choose a billing frequency for the tenant.
        validate_recurring_price(price)


def validate_event(document: dict[str, Any]) -> None:
    """A scheduled event and its occurrences (plans/WEBINAR.md P1)."""
    from .events import DELIVERY_MODES, OCCURRENCE_STATUSES, PROVIDERS

    require_document_fields(document, "event", "event_id")
    require_string(document, "title", "Event title")
    optional_string(document, "description", "Event description")
    # draft or active; absent means active (plans/WEBINAR_SALES.md §8.2). A draft is held to the same
    # shapes as any event, with ONE allowance: its recurring schedule may be unfinished (below). Every
    # other field was already optional. "Everything but the title was already optional" was this
    # comment's claim until 2026-12-17 and it was wrong: a rule with no days chosen was refused, and the
    # builder's form holds exactly that until its second step (§25.12). What a draft may not do is
    # decided by its readers.
    if document.get("status") is not None:
        from .events import EVENT_STATUSES
        require_enum(document, "status", set(EVENT_STATUSES), "Event status")
    from .webinar_builder import LedgerError, validate_ledger
    try:
        validate_ledger(document.get("builder"))
    except LedgerError as exc:
        raise DocumentValidationError(str(exc)) from exc
    # auto (a recording that starts on a schedule) or live (a join link to somebody else's room).
    # Validated but never defaulted here: `events.delivery()` owns the default, so one function decides it
    # and an event saved before the field existed reads the same as one saved after.
    if document.get("delivery") is not None:
        require_enum(document, "delivery", set(DELIVERY_MODES), "Event delivery")
    # Optional for the same reason join_url is: a tenant names the session before the recording is cut.
    # An auto event with no video degrades to the same honest "no link yet" block a live one does.
    if document.get("video_url"):
        video_url = require_string(document, "video_url", "Event video_url")
        if not video_url.lower().startswith(("http://", "https://")):
            raise DocumentValidationError("Event video_url must start with http:// or https://.")
    if document.get("provider") is not None:
        require_enum(document, "provider", set(PROVIDERS), "Event provider")
    # Optional: a tenant creates the event before the meeting is scheduled with the provider, and
    # refusing the save until they have a link would make them keep it in a note instead. The page and the
    # confirmation both degrade when it is absent.
    if document.get("join_url"):
        join_url = require_string(document, "join_url", "Event join_url")
        if not join_url.lower().startswith(("http://", "https://")):
            raise DocumentValidationError("Event join_url must start with http:// or https://.")
    if document.get("duration_minutes") is not None:
        require_positive_int(document, "duration_minutes", "Event duration_minutes")
    # The recording's own length, to the second (plans/WEBINAR_SALES.md §25.13). Optional: an event
    # without it runs `duration_minutes` whole minutes, as every event did before. When it is there it is
    # THE length (`events.duration_seconds`), and `duration_minutes` must be it rounded up -- one length
    # said two ways, never two lengths.
    if document.get("duration_seconds") is not None:
        from .events import MAX_DURATION_SECONDS, minutes_for
        seconds = require_positive_int(document, "duration_seconds", "Event duration_seconds")
        if seconds > MAX_DURATION_SECONDS:
            raise DocumentValidationError("Event duration_seconds cannot be more than 24 hours.")
        if document.get("duration_minutes") != minutes_for(seconds):
            raise DocumentValidationError(
                f"Event duration_minutes must be duration_seconds rounded up to the minute ({minutes_for(seconds)}).")
    # Which recording that length was READ FROM. A length that was detected belongs to one file: when
    # the recording is replaced or removed, a length still naming the old one is refused rather than
    # left attached to a recording it was never measured on.
    if document.get("duration_detected_from") is not None:
        source = require_string(document, "duration_detected_from", "Event duration_detected_from")
        if document.get("duration_seconds") is None or source != str(document.get("video_url") or ""):
            raise DocumentValidationError(
                "The recording's length was read from a different recording. Read it again, or enter it.")
    # How long after the start somebody may still be let in. 0 is meaningful here and means "the whole
    # session", so it is checked as a non-negative int rather than a positive one.
    if document.get("late_join_minutes") is not None:
        minutes = document.get("late_join_minutes")
        if not isinstance(minutes, int) or isinstance(minutes, bool) or minutes < 0:
            raise DocumentValidationError("Event late_join_minutes must be a whole number of minutes, or 0 for no limit.")
    # Days a replay stays open after a sitting ends. 0 and absent both mean "no replay".
    if document.get("replay_days") is not None:
        from .events import MAX_REPLAY_DAYS

        days = document.get("replay_days")
        if not isinstance(days, int) or isinstance(days, bool) or not 0 <= days <= MAX_REPLAY_DAYS:
            raise DocumentValidationError(
                f"Event replay_days must be a whole number of days from 0 to {MAX_REPLAY_DAYS}.")

    # The offer shown in the room while the recording plays (plans/WEBINAR_SALES.md §6.1). Its SHAPE, and
    # that it fits the recording, are checked here; what it sells needs the offer and its product, so the
    # events handler checks that before it saves.
    from .webinar_sales import validate_room_offer
    try:
        validate_room_offer(document)
    except ValueError as exc:
        raise DocumentValidationError(str(exc)) from exc

    # Recurring sessions (plans/WEBINAR_SALES.md §5.1): a rule instead of a list. Absent means `manual`,
    # which is every event written before this and is validated exactly as before.
    import time as _time

    from .event_schedule import SESSIONS_SHOWN_MAX, ScheduleError, is_recurring, start_of
    from .event_schedule import validate as validate_schedule
    from .events import MAX_CANCELLED_SESSIONS, duration_seconds

    try:
        from .events import is_draft
        validate_schedule(document.get("schedule"), duration_seconds=duration_seconds(document),
                          now=int(_time.time()), draft=is_draft(document))
    except ScheduleError as exc:
        raise DocumentValidationError(str(exc)) from exc
    if isinstance(document.get("schedule"), dict):
        optional_non_negative_int(document["schedule"], "revision", "Event schedule revision")
    if document.get("sessions_shown") is not None:
        from .event_schedule import _whole

        shown = document.get("sessions_shown")
        if not _whole(shown) or not 1 <= shown <= SESSIONS_SHOWN_MAX:
            raise DocumentValidationError(f"Event sessions_shown must be from 1 to {SESSIONS_SHOWN_MAX}.")
    optional_non_negative_int(document, "seat_limit", "Event seat_limit")
    optional_non_negative_int(document, "revision", "Event revision")
    cancelled = document.get("cancelled_sessions")
    if cancelled is not None:
        if not isinstance(cancelled, list) or len(cancelled) > MAX_CANCELLED_SESSIONS \
                or any(not isinstance(item, str) or not start_of(item) for item in cancelled):
            raise DocumentValidationError("Event cancelled_sessions must be a list of scheduled session ids.")
    owed = document.get("pending_notices")
    if owed is not None and (not isinstance(owed, list) or len(owed) > 200
                             or any(not isinstance(item, str) or ":" not in item for item in owed)):
        raise DocumentValidationError("Event pending_notices is kept by the server.")
    if is_recurring(document) and document.get("occurrences"):
        # One schedule mode per event (§5.1). Sessions already booked by hand are kept by their records.
        raise DocumentValidationError(
            "A recurring event's sessions come from its schedule. Remove the hand-added sessions, or switch "
            "the schedule back to manual.")

    rows = optional_limited_object_list(document, "occurrences", 24, "Event occurrences")
    seen: set[str] = set()
    for row in rows:
        occurrence_id = require_string(row, "occurrence_id", "Event occurrence_id")
        # Registrations point at an occurrence by id, so a duplicate would make "which session did they
        # sign up for" unanswerable -- and silently send half of them the wrong reminder.
        if occurrence_id in seen:
            raise DocumentValidationError(f"Event occurrence_id '{occurrence_id}' is used twice.")
        seen.add(occurrence_id)
        require_positive_int(row, "starts_at", "Event occurrence starts_at")
        # Not validated against a zone list, for the reason business.timezone is not: the renderer already
        # degrades to UTC loudly, and refusing a save over a tz database would lock a tenant out.
        optional_string(row, "timezone", "Event occurrence timezone", max_length=64)
        # 0/absent = unlimited. A negative capacity is a typo that would close registration permanently.
        optional_non_negative_int(row, "capacity", "Event occurrence capacity")
        optional_non_negative_int(row, "registered_count", "Event occurrence registered_count")
        if row.get("status") is not None:
            require_enum(row, "status", set(OCCURRENCE_STATUSES), "Event occurrence status")


def validate_service(document: dict[str, Any]) -> None:
    fulfillment_mode = document.get("fulfillment_mode")
    if fulfillment_mode is not None and fulfillment_mode not in {"scheduled", "no_booking"}:
        raise DocumentValidationError("Service fulfillment_mode must be scheduled or no_booking.")
    no_booking = fulfillment_mode == "no_booking"
    required = ["schema_version", "document_type", "tenant_id", "service_id", "name", "price"]
    if not no_booking:
        # Scheduled services (the default) need a duration to size the calendar slot; a no_booking
        # service has no slot, so duration_minutes is optional/absent.
        required.append("duration_minutes")
    require_fields(document, required)
    if document.get("document_type") != "service":
        raise DocumentValidationError("Service document_type must be 'service'.")
    if not no_booking and int(document.get("duration_minutes") or 0) <= 0:
        raise DocumentValidationError("Service duration_minutes must be positive.")
    optional_image_dims(document, "Service image_dims")
    # Optional, unlike a product's: a service sells fine without one, and the only thing it feeds is the
    # Organization's hasOfferCatalog grouping (runtime/html.py). Required here would reject every service
    # that already exists. Same key space as products (domain/categories.py, product_type="service").
    optional_string(document, "product_category", "Service product_category")
    price = document.get("price")
    if not isinstance(price, dict):
        raise DocumentValidationError("Service price must be an object.")
    require_fields(price, ["currency", "unit_amount"])
    _validate_service_price(price, where="Service price")
    prices = document.get("prices")
    if prices is not None:
        if not isinstance(prices, list):
            raise DocumentValidationError("Service prices must be an array.")
        for entry in prices:
            if not isinstance(entry, dict):
                raise DocumentValidationError("Each service price must be an object.")
            require_fields(entry, ["price_id", "currency", "unit_amount"])
            context = entry.get("context")
            if context is not None and context not in {"standard", "sale", "flash_sale"}:
                raise DocumentValidationError("Service price context must be standard, sale, or flash_sale.")
            if entry.get("fee_handling") is not None and entry.get("fee_handling") not in {"standard", "split", "net_guaranteed"}:
                raise DocumentValidationError("Service price fee_handling must be standard, split, or net_guaranteed.")
            _validate_service_price(entry, where="Each service price")
    # How many visits one paid cycle grants (plans/RECURRING_SERVICES.md §4b). Only meaningful on a service
    # whose price recurs, and validated through the same helper the grant uses -- so the form, the webhook
    # and the validator cannot disagree about what a legal number is.
    if document.get("bookings_per_cycle") is not None:
        from stripe_link.domain.booking_credits import EntitlementError, bookings_per_cycle

        try:
            bookings_per_cycle(document)
        except EntitlementError as exc:
            raise DocumentValidationError(f"Service {exc}") from None
    if document.get("booking_flow") is not None and document.get("booking_flow") not in {"book_then_pay", "pay_then_book"}:
        raise DocumentValidationError("Service booking_flow must be book_then_pay or pay_then_book.")
    booking_rules = document.get("booking_rules") or {}
    if not isinstance(booking_rules, dict):
        raise DocumentValidationError("Service booking_rules must be an object.")
    allowed = document.get("allowed_fulfillers") or []
    if not isinstance(allowed, list):
        raise DocumentValidationError("Service allowed_fulfillers must be an array.")
    for fulfiller in allowed:
        if not isinstance(fulfiller, dict):
            raise DocumentValidationError("Each allowed fulfiller must be an object.")
        require_fields(fulfiller, ["fulfiller_id", "enabled"])


def validate_fulfiller(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "fulfiller_id", "email", "display_name", "status"])
    if document.get("document_type") != "fulfiller":
        raise DocumentValidationError("Fulfiller document_type must be 'fulfiller'.")
    if document.get("status") not in {"active", "inactive", "invited"}:
        raise DocumentValidationError("Fulfiller status is invalid.")
    compensation = document.get("compensation") or {}
    if not isinstance(compensation, dict):
        raise DocumentValidationError("Fulfiller compensation must be an object.")
    require_fields(compensation, ["type", "amount"])
    availability = document.get("availability") or {}
    if not isinstance(availability, dict):
        raise DocumentValidationError("Fulfiller availability must be an object.")
    validate_weekly_hours(availability.get("weekly_hours") or [])


def validate_tenant_availability(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "availability_id", "timezone", "slot_interval_minutes", "lead_time_minutes", "weekly_hours"])
    if document.get("document_type") != "tenant_availability":
        raise DocumentValidationError("Tenant availability document_type must be 'tenant_availability'.")
    if int(document.get("slot_interval_minutes") or 0) <= 0:
        raise DocumentValidationError("Tenant availability slot_interval_minutes must be positive.")
    validate_weekly_hours(document.get("weekly_hours") or [])


def validate_availability_exception(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "exception_id", "starts_at", "ends_at", "type"])
    if document.get("document_type") != "availability_exception":
        raise DocumentValidationError("Availability exception document_type must be 'availability_exception'.")
    if document.get("type") not in {"block", "open"}:
        raise DocumentValidationError("Availability exception type is invalid.")
    if document.get("fulfiller_scope") == "specific" and not document.get("fulfiller_id"):
        raise DocumentValidationError("Specific availability exceptions require fulfiller_id.")


def validate_appointment(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "appointment_id", "services", "status", "customer"])
    if document.get("document_type") != "appointment":
        raise DocumentValidationError("Appointment document_type must be 'appointment'.")
    # services[] is the single canonical shape; a single service is a one-element array. There is no
    # scalar service_id (greenfield — no back-compat, no mirror).
    services = document.get("services")
    if not isinstance(services, list) or not services:
        raise DocumentValidationError("Appointment services must be a non-empty array.")
    for line in services:
        if not isinstance(line, dict):
            raise DocumentValidationError("Each appointment service line must be an object.")
        require_fields(line, ["service_id", "price_id", "duration_minutes"])
    # A paid-but-unscheduled appointment (pay_then_book) has no time yet; require the time fields
    # only once it is scheduled (STORY-3.1).
    if not document.get("awaiting_schedule"):
        require_fields(document, ["starts_at", "ends_at", "timezone"])
    if document.get("source") is not None and document.get("source") not in {"booking_page", "offer", "invoice"}:
        raise DocumentValidationError("Appointment source must be booking_page, offer, or invoice.")
    if document.get("status") not in {"reserved", "booked", "paid", "checked_in", "completed", "canceled", "no_show"}:
        raise DocumentValidationError("Appointment status is invalid.")
    customer = document.get("customer")
    if not isinstance(customer, dict):
        raise DocumentValidationError("Appointment customer must be an object.")
    require_fields(customer, ["email"])


def validate_invoice(document: dict[str, Any]) -> None:
    require_fields(document, ["schema_version", "document_type", "tenant_id", "invoice_id", "status", "customer", "line_items", "amounts"])
    if document.get("document_type") != "invoice":
        raise DocumentValidationError("Invoice document_type must be 'invoice'.")
    if document.get("status") not in {"draft", "open", "paid", "void", "uncollectible", "deleted"}:
        raise DocumentValidationError("Invoice status is invalid.")
    customer = document.get("customer")
    if not isinstance(customer, dict):
        raise DocumentValidationError("Invoice customer must be an object.")
    require_fields(customer, ["email"])
    line_items = document.get("line_items")
    if not isinstance(line_items, list) or not line_items:
        raise DocumentValidationError("Invoice line_items must be a non-empty array.")
    for item in line_items:
        if not isinstance(item, dict):
            raise DocumentValidationError("Each invoice line item must be an object.")
        require_fields(item, ["description", "quantity", "unit_amount"])
        if int(item.get("quantity") or 0) <= 0:
            raise DocumentValidationError("Invoice line item quantity must be positive.")
    amounts = document.get("amounts")
    if not isinstance(amounts, dict):
        raise DocumentValidationError("Invoice amounts must be an object.")
    require_fields(amounts, ["currency", "subtotal", "total", "amount_due", "amount_paid"])


def validate_weekly_hours(weekly_hours: list[dict[str, Any]]) -> None:
    if not isinstance(weekly_hours, list) or len(weekly_hours) != 7:
        raise DocumentValidationError("weekly_hours must contain seven day objects.")
    valid_days = {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}
    for day in weekly_hours:
        if not isinstance(day, dict):
            raise DocumentValidationError("Each weekly_hours entry must be an object.")
        require_fields(day, ["day", "enabled"])
        if day.get("day") not in valid_days:
            raise DocumentValidationError("weekly_hours day is invalid.")
        if day.get("enabled"):
            require_fields(day, ["start_time", "end_time"])
