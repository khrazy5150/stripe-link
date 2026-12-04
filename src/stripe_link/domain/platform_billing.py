import os
import time
from typing import Any, Callable

from stripe_link.common import normalize_stripe_mode
# The Site-cap defaults live beside the resolver that applies them (domain/site_quota.py), so the number
# and its reasoning stay in one file rather than drifting apart across two.
from stripe_link.domain.site_quota import DEFAULT_FREE_SITES, DEFAULT_PLAN_SITES
from stripe_link.repositories.platform_plans import platform_plans_repository

#: Connected social accounts a paying plan includes when its row names none: one per channel the Attention
#: service publishes to. The READING half -- may this tenant connect one more? -- lives in
#: `../attention` `domain/account_quota.py`, which mirrors this number; change both together.
DEFAULT_PLAN_CONNECTED_ACCOUNTS = 3

#: Social posts a paying plan may publish per calendar month when its row names none -- the cheapest paid
#: rung's number, so a plan row missing the field never gives away more than the entry price buys. One post
#: per DESTINATION: a post sent to three accounts is three, because the publishing vendor bills it as three.
#: Mirrored by `../attention` `domain/post_quota.py`; change both together.
DEFAULT_PLAN_SOCIAL_POSTS = 100

# Manual edits to PlatformPlansTable take effect within this TTL (mirrors cached_billing_config, fees.py).
PLATFORM_BILLING_CACHE_TTL_SECONDS = 300
_CACHE: dict[str, dict[str, Any]] = {}


def platform_billing_mode() -> str:
    """The platform's OWN Stripe mode for billing tenants (Stripe Billing on the platform account) — DISTINCT from a
    tenant's storefront test/live mode. Live in production; set PLATFORM_BILLING_MODE=test to exercise the billing
    flow against Stripe test plans/prices. Webhook events instead derive the mode from event.livemode."""
    return normalize_stripe_mode(os.environ.get("PLATFORM_BILLING_MODE", "live"))


def _load(mode: str, repository: Any) -> dict[str, Any]:
    repo = repository or platform_plans_repository()
    plans: dict[str, Any] = {}
    for plan in repo.list_plans(mode):
        key = str(plan.get("plan_key") or "").strip()
        if key:
            plans[key] = plan
    config = repo.get_config(mode) or {}
    return {"plans": plans, "config": config}


def cached_platform_billing(
    mode: str, repository: Any | None = None, now_fn: Callable[[], float] = time.time
) -> dict[str, Any]:
    mode = normalize_stripe_mode(mode)
    now = now_fn()
    entry = _CACHE.get(mode)
    if entry and entry["expires_at"] > now:
        return entry["value"]
    value = _load(mode, repository)
    _CACHE[mode] = {"value": value, "expires_at": now + PLATFORM_BILLING_CACHE_TTL_SECONDS}
    return value


def platform_plan(mode: str, plan_key: str, repository: Any | None = None) -> dict[str, Any] | None:
    if not plan_key:
        return None
    return cached_platform_billing(mode, repository)["plans"].get(str(plan_key))


def active_platform_plans(mode: str, repository: Any | None = None) -> list[dict[str, Any]]:
    plans = cached_platform_billing(mode, repository)["plans"].values()
    return sorted((p for p in plans if p.get("active")), key=lambda p: int(p.get("sort_order") or 0))


def default_platform_plan_key(mode: str, repository: Any | None = None) -> str | None:
    return cached_platform_billing(mode, repository)["config"].get("default_plan_key")


# AI allowances live on the plan row and the CONFIG row so they are editable from the Admin Site without a
# deploy, like every other plan field (docs/PLATFORM_PLANS.md). These constants are the fallback for a row
# that predates the field -- never the pricing.
DEFAULT_PLAN_AI_GENERATIONS = 20
DEFAULT_TRIAL_AI_GENERATIONS = 3
DEFAULT_FREE_AI_GENERATIONS = 0

# AI IMAGES, counted separately from pages. The fallbacks fail in opposite directions on purpose, and
# the direction is chosen by who is harmed: a PAYING tenant whose plan row is missing `ai_images` must
# not be told they have none (they bought something), so that falls back to the lowest paid rung the
# same way `ai_generations` does; a missing QUALITY falls back to the cheapest, because an omission
# must never silently buy the 15x-dearer option on our card.
DEFAULT_PLAN_AI_IMAGES = 30
DEFAULT_TRIAL_AI_IMAGES = 7
DEFAULT_FREE_AI_IMAGES = 0
DEFAULT_AI_IMAGE_QUALITY = "low"


def _as_int(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(fallback)


def plan_ai_generations(plan: dict[str, Any] | None) -> int:
    """The monthly AI allowance this plan grants. Denormalized onto the tenant by the billing webhook, the
    same path `entitlements` and `fee_tier` take, so the generation path never reads this table."""
    return _as_int((plan or {}).get("ai_generations"), DEFAULT_PLAN_AI_GENERATIONS)


def plan_ai_images(plan: dict[str, Any] | None) -> int:
    """The monthly AI image allowance this plan grants. Denormalized onto the tenant like its sibling."""
    return _as_int((plan or {}).get("ai_images"), DEFAULT_PLAN_AI_IMAGES)


def plan_connected_accounts(plan: dict[str, Any] | None) -> int:
    """How many social accounts this plan lets a tenant connect (plans/ATTENTION_PRIMITIVE.md §6.2c).

    Reads the generic `limits` map first via `plan_limit`, so changing it is a Pricing-screen row edit
    rather than a deploy — which matters more here than for the other allowances, because this number is
    what decides when the publishing vendor's $19 → $129 step lands (§6.2c). It is a cost dial, and a cost
    dial that needs a deploy is one nobody turns.
    """
    if plan and "connected_accounts" in plan:
        return _as_int(plan.get("connected_accounts"), DEFAULT_PLAN_CONNECTED_ACCOUNTS)
    return plan_limit(plan, "connected_accounts", DEFAULT_PLAN_CONNECTED_ACCOUNTS)


def plan_social_posts(plan: dict[str, Any] | None) -> int:
    """How many social posts this plan publishes per month (plans/ATTENTION_PRIMITIVE.md §6.5).

    A `social_posts` entry in the generic `limits` map, so the ladder is a Pricing-screen row edit.
    """
    if plan and "social_posts" in plan:
        return _as_int(plan.get("social_posts"), DEFAULT_PLAN_SOCIAL_POSTS)
    return plan_limit(plan, "social_posts", DEFAULT_PLAN_SOCIAL_POSTS)


def plan_sites(plan: dict[str, Any] | None) -> int:
    """How many Sites this plan grants PER MODE (plans/SITE_AS_BUSINESS_IDENTITY.md §P5).

    Reads the generic `limits` map first via `plan_limit`, so adding the number to a plan is a row edit on
    the Pricing screen rather than a deploy -- and a top-level `sites` field still works for a row that
    sets it directly. Denormalized onto the tenant by the billing webhook like its AI siblings, so the
    Site handlers never read the plans table.

    NOT keyed on `fee_tier`: that is the transaction-FEE tier, which every paid plan shares, so a 1/3/10
    ladder keyed there would collapse to one number the moment a second paid plan existed -- the same trap
    `ai_generations` documents.
    """
    if plan and "sites" in plan:
        return _as_int(plan.get("sites"), DEFAULT_PLAN_SITES)
    return plan_limit(plan, "sites", DEFAULT_PLAN_SITES)


def plan_ai_image_qualities(plan: dict[str, Any] | None) -> list[str]:
    """Which image qualities this plan GRANTS, cheapest first.

    Reads `ai_image_qualities` (the set) and falls back to `ai_image_quality` (the old ceiling) read
    as everything up to it. Nothing is migrated: a row keeps whichever field it has, and both mean the
    same thing to every caller.
    """
    from stripe_link.domain.ai_images import clean_qualities, qualities_up_to

    plan = plan or {}
    configured = plan.get("ai_image_qualities")
    if configured:
        return list(clean_qualities(configured))
    legacy = str(plan.get("ai_image_quality") or "").strip().lower()
    if legacy:
        return list(qualities_up_to(legacy))
    return list(qualities_up_to(DEFAULT_AI_IMAGE_QUALITY))


def plan_ai_image_quality(plan: dict[str, Any] | None) -> str:
    """The BEST image quality this plan may request -- a ceiling, not a setting.

    A plan naming `high` may still ask for `low`; a plan naming `low` asking for `high` is clamped. It
    has to be enforced where the request is built, because quality travels in the request body: a UI
    that omits the control is not a limit, it is a suggestion.
    """
    return str((plan or {}).get("ai_image_quality") or DEFAULT_AI_IMAGE_QUALITY).strip().lower()


def trial_ai_images(mode: str, repository: Any | None = None) -> int:
    """The LIFETIME image allowance a 14-day trial carries. Not a plan field: a trial is not a plan."""
    config = cached_platform_billing(mode, repository)["config"]
    return _as_int(config.get("ai_trial_images"), DEFAULT_TRIAL_AI_IMAGES)


def free_ai_images(mode: str, repository: Any | None = None) -> int:
    """What the free tier gets. Zero -- images are for a paying tenant or one inside their 14 days."""
    config = cached_platform_billing(mode, repository)["config"]
    return _as_int(config.get("ai_free_images"), DEFAULT_FREE_AI_IMAGES)


def trial_ai_image_qualities(mode: str, repository: Any | None = None) -> list[str]:
    """What a trial may generate at. Same two shapes as a plan, same precedence."""
    from stripe_link.domain.ai_images import clean_qualities, qualities_up_to

    config = cached_platform_billing(mode, repository)["config"]
    configured = config.get("ai_trial_image_qualities")
    if configured:
        return list(clean_qualities(configured))
    return list(qualities_up_to(trial_ai_image_quality(mode, repository)))


def trial_ai_image_quality(mode: str, repository: Any | None = None) -> str:
    """The ceiling a trial generates at. `low` today: 15x cheaper than `high` and the SAME pixel
    dimensions, so a trial hero is softer, never smaller."""
    config = cached_platform_billing(mode, repository)["config"]
    return str(config.get("ai_trial_image_quality") or DEFAULT_AI_IMAGE_QUALITY).strip().lower()


def trial_ai_generations(mode: str, repository: Any | None = None) -> int:
    """The LIFETIME allowance a 14-day trial carries. Not a plan field: a trial is not a plan."""
    config = cached_platform_billing(mode, repository)["config"]
    return _as_int(config.get("ai_trial_generations"), DEFAULT_TRIAL_AI_GENERATIONS)


def free_ai_generations(mode: str, repository: Any | None = None) -> int:
    """What the free tier gets. Zero today — the taste is the trial's job — but editable rather than assumed,
    because that decision has already been reversed once."""
    config = cached_platform_billing(mode, repository)["config"]
    return _as_int(config.get("ai_free_generations"), DEFAULT_FREE_AI_GENERATIONS)


def free_sites(mode: str, repository: Any | None = None) -> int:
    """How many Sites the FREE tier gets per mode. One, and editable on the config row like every other
    number here — the floor is a product decision that will be argued again, not a constant."""
    config = cached_platform_billing(mode, repository)["config"]
    return _as_int(config.get("free_sites"), DEFAULT_FREE_SITES)


def plan_limits(plan: dict[str, Any] | None) -> dict[str, int]:
    """A plan's countable allowances as a generic map: `{"ai_images": 200, "ai_videos": 5, ...}`.

    GENERIC ON PURPOSE. `ai_generations` and `ai_images` are named fields read by named accessors, so
    each new metered capability used to mean a code change just to carry its number. A map means the
    allowance for AI video -- or whatever comes after it -- is a row edit. The named fields are still
    read first so nothing existing moves; `limits` fills in the rest and wins where both are set.

    What this does NOT make configurable is the capability itself. Something still has to call the
    video API. Config owns the number, the tier gate and the price; the integration is code.
    """
    plan = plan or {}
    limits: dict[str, int] = {}
    for key, field in (("ai_generations", "ai_generations"), ("ai_images", "ai_images")):
        if field in plan:
            limits[key] = _as_int(plan.get(field), 0)
    configured = plan.get("limits")
    if isinstance(configured, dict):
        for key, value in configured.items():
            name = str(key or "").strip()
            if name:
                limits[name] = _as_int(value, 0)
    return limits


def plan_limit(plan: dict[str, Any] | None, name: str, fallback: int = 0) -> int:
    """One allowance by name, so a new capability needs no new accessor."""
    return plan_limits(plan).get(str(name or "").strip(), int(fallback))


def ai_monthly_budget_usd(mode: str, repository: Any | None = None) -> float:
    """The platform's own monthly AI spend ceiling, in USD. 0 (the default) means no ceiling.

    Editable on the CONFIG row like every other number here. Default 0 on purpose: a ceiling that arrives by
    surprise and stops every tenant generating is worse than no ceiling, so it has to be switched on
    deliberately once there is real spend to size it against.
    """
    config = cached_platform_billing(mode, repository)["config"]
    try:
        return float(config.get("ai_monthly_budget_usd") or 0)
    except (TypeError, ValueError):
        return 0.0


def platform_promo(mode: str, promo_code: str, repository: Any | None = None) -> dict[str, Any] | None:
    """A special-link promotion (a trial override and/or a Stripe discount). Read FRESH (not cached) so expiry and
    redemption limits are current; subscribe is low-frequency. See plans/SAAS_BILLING_PAYWALL.md."""
    if not promo_code:
        return None
    repo = repository or platform_plans_repository()
    return repo.get_promo(mode, promo_code)


def promo_is_valid(promo: dict[str, Any] | None, now: int | None = None) -> bool:
    if not promo or not promo.get("active"):
        return False
    expires_at = promo.get("expires_at")
    if isinstance(expires_at, int) and expires_at > 0:
        current = now if now is not None else int(time.time())
        if current >= expires_at:
            return False
    max_redemptions = promo.get("max_redemptions")
    if isinstance(max_redemptions, int) and max_redemptions > 0:
        if int(promo.get("redemptions") or 0) >= max_redemptions:
            return False
    return True


def is_tenant_billing_exempt(
    mode: str, tenant_id: str = "", email: str = "", repository: Any | None = None
) -> bool:
    """A comped tenant: id/email in the config bypass list. Combined with the tenant's own billing_exempt flag by
    callers. Exempt tenants get NO Stripe subscription and are always in good standing."""
    config = cached_platform_billing(mode, repository)["config"]
    ids = {str(x) for x in (config.get("exempt_tenant_ids") or [])}
    emails = {str(x).strip().lower() for x in (config.get("exempt_emails") or [])}
    if tenant_id and str(tenant_id) in ids:
        return True
    return bool(email) and str(email).strip().lower() in emails


# Stripe subscription status -> our TenantProfile.billing_status. past_due is the DUNNING/grace window (still
# allowed by the good-standing guard); Stripe moves it to unpaid/canceled per the account's no-code dunning
# settings, which our guard then blocks. Unknown/interim states fail toward past_due (grace, not hard block).
_STRIPE_STATUS_MAP = {
    "trialing": "trial",
    "active": "active",
    "past_due": "past_due",
    "incomplete": "past_due",
    "unpaid": "suspended",
    "paused": "suspended",
    "canceled": "canceled",
    "incomplete_expired": "canceled",
}


def billing_status_from_stripe(stripe_status: str) -> str:
    return _STRIPE_STATUS_MAP.get(str(stripe_status or "").strip(), "past_due")


def reset_cache() -> None:
    _CACHE.clear()
