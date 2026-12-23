"""What may share an offer, decided on the server, for every path that writes one.

An offer is of one KIND (`product_intent`): it sells (`transaction`) or it registers (`lead_gen`). What it
references has to agree with that:

- a transaction offer holds paid products at its landing, checkout and post-purchase stages, and services
  at its landing stage. No lead-generation product, at any stage, and nothing at `post_registration`.
- a lead-generation offer holds lead-generation products at its landing stage, and nothing at checkout or
  post-purchase: there is no payment for a bump or an upsell to ride on. Its ONE allowed mixture is ONE paid
  product at `post_registration` that carries a price in that context: the thing shown the moment a free
  registration succeeds (plans/WEBINAR_SALES.md P1, `domain/funnels.post_registration_offer`). One, because
  one is all that is ever shown; a second would be stored and never offered to anybody.
- every product and service an offer references exists, for the offer's own tenant, in the mode being
  written. A product of another tenant or of the other Stripe mode is not this offer's to reference.
- when an offer carries BOTH shapes (`items[]`/`funnel` and `purchase_opportunities[]`) they name the same
  things. Every reader prefers `purchase_opportunities[]` (`domain/opportunities.opportunities_from_offer`),
  so a document whose two halves disagree shows one thing to whoever validates it and sells another.

Why this module exists (plans/WEBINAR_SALES.md §26.117, §26.118). The check that came before it read the
legacy `items[]` alone. A direct request could therefore store a lead-generation product on a paid offer,
a paid product on a registration, or a product that does not exist, by naming it in
`purchase_opportunities[]` or `funnel` instead. The dashboard never sent such a document, and no stored
offer in DEV or production held one; the rule was simply not the server's.

Pure. It is given two lookups and reads nothing else: no repository, no SDK. Callers supply the lookups
from the mode-scoped repositories of the request, which is what makes "exists" mean "exists for this
tenant in this mode".
"""

from typing import Any, Callable, Iterable

from stripe_link.domain.documents import DocumentValidationError
from stripe_link.domain.opportunities import (
    STAGE_CHECKOUT, STAGE_LANDING, STAGE_POST_PURCHASE, STAGE_POST_REGISTRATION, opportunities_from_offer,
)

TRANSACTION = "transaction"
LEAD_GEN = "lead_gen"
# The price context that makes a paid product the one thing a registration may carry. The same string
# `domain/funnels.POST_REGISTRATION_CONTEXT` derives the role from; repeated here, not imported, because
# funnels imports nothing from this module and a rule file should not pull in the funnel planner.
AFTER_REGISTERING = "post_registration"

_FUNNEL_KEYS = ("order_bumps", "upsells", "downsells")
_FUNNEL_STAGES = (STAGE_CHECKOUT, STAGE_POST_PURCHASE)

Lookup = Callable[[str], "dict[str, Any] | None"]


class OfferCompatibilityError(DocumentValidationError):
    """An offer that references something it may not. A DocumentValidationError, so every handler that
    already refuses an invalid offer refuses this one the same way."""


def product_intent(product: dict[str, Any] | None) -> str:
    """A product's kind. One written before the field existed is a paid product, as everywhere else."""
    return str((product or {}).get("product_intent") or TRANSACTION).strip()


def has_after_registering_price(product: dict[str, Any] | None) -> bool:
    return any(str((price or {}).get("context") or "standard") == AFTER_REGISTERING
               for price in ((product or {}).get("prices") or []) if isinstance(price, dict))


UNPRICED_SERVICE = "unpriced_service"
MIXED_KINDS = "mixed_kinds"
SECOND_AFTER_REGISTERING = "second_after_registering"


def _is_service(item: dict[str, Any]) -> bool:
    return bool(item.get("service_id"))


def is_unpriced_service(item: dict[str, Any]) -> bool:
    """A service with nothing to charge by. NOT a free one: a price of zero is a price."""
    return _is_service(item) and not any(
        isinstance(price, dict) and price.get("price_id") for price in (item.get("prices") or []))


def is_after_registering_product(item: dict[str, Any]) -> bool:
    return product_intent(item) == TRANSACTION and not _is_service(item) and has_after_registering_price(item)


def selection_problem(items: Iterable[dict[str, Any]]) -> str:
    """Why these items may not share an offer, or "" when they may. The question the dashboard's picker asks
    (`dashboard/src/composables/offerCompatibility.js` `selectionProblem`), kept beside the server's rule
    and run against the same cases (tests/fixtures/offer_compatibility_cases.json) so the two cannot drift.

    A service must have a price. Then: items of one kind; or a registration with ONE paid product that
    carries an After registering price.
    """
    items = list(items)
    if any(is_unpriced_service(item) for item in items):
        return UNPRICED_SERVICE
    if len({product_intent(item) for item in items}) <= 1:
        return ""
    if not all(product_intent(item) == LEAD_GEN or is_after_registering_product(item) for item in items):
        return MIXED_KINDS
    return SECOND_AFTER_REGISTERING if sum(1 for item in items if is_after_registering_product(item)) > 1 else ""


def selection_is_compatible(items: Iterable[dict[str, Any]]) -> bool:
    return selection_problem(items) == ""


def _reference(entry: dict[str, Any]) -> tuple[str, str]:
    if entry.get("service_id"):
        return ("service", str(entry.get("service_id")))
    return ("product", str(entry.get("product_id") or ""))


def _representation_problems(offer: dict[str, Any]) -> list[str]:
    """Where the offer's two shapes disagree. Nothing to compare when it carries only one."""
    opportunities = [o for o in (offer.get("purchase_opportunities") or []) if isinstance(o, dict)]
    if not opportunities:
        return []
    problems = []
    items = [i for i in (offer.get("items") or []) if isinstance(i, dict)]
    if items:
        landing = sorted(_reference(o) for o in opportunities if str(o.get("stage") or STAGE_LANDING) == STAGE_LANDING)
        if sorted(_reference(i) for i in items) != landing:
            problems.append("Offer items and purchase_opportunities name different landing items. "
                            "They are two forms of the same list and must agree.")
    funnel = offer.get("funnel")
    if isinstance(funnel, dict):
        legacy = sorted(str((entry or {}).get("product_id") or "") for key in _FUNNEL_KEYS
                        for entry in (funnel.get(key) or []) if isinstance(entry, dict))
        current = sorted(_reference(o)[1] for o in opportunities if str(o.get("stage") or "") in _FUNNEL_STAGES)
        if legacy != current:
            problems.append("Offer funnel and purchase_opportunities name different order bumps, upsells or "
                            "downsells. They are two forms of the same list and must agree.")
    return problems


def offer_compatibility_problems(offer: dict[str, Any], *, product_for: Lookup, service_for: Lookup,
                                 mode: str | None = None) -> list[str]:
    """Every reason this offer may not be stored as it is, in the order found. Empty when it may.

    `product_for` / `service_for` answer for THE OFFER'S TENANT IN THE MODE BEING WRITTEN, and return None
    for anything else. A document that comes back claiming another tenant or another mode is treated as not
    found: the lookup is trusted to be scoped, and this is what notices if it ever is not.
    """
    if not isinstance(offer, dict):
        return ["Offer must be an object."]
    kind = str(offer.get("product_intent") or "").strip()
    tenant_id = str(offer.get("tenant_id") or "").strip()
    problems = _representation_problems(offer)

    def owned(document: dict[str, Any] | None) -> dict[str, Any] | None:
        if not isinstance(document, dict):
            return None
        if tenant_id and document.get("tenant_id") and str(document.get("tenant_id")) != tenant_id:
            return None
        if mode and document.get("stripe_mode") and str(document.get("stripe_mode")) != str(mode):
            return None
        return document

    seen: set[tuple[str, str, str]] = set()
    after_registering: list[str] = []
    for opportunity in opportunities_from_offer(offer):
        stage = str(opportunity.get("stage") or STAGE_LANDING)
        what, identifier = _reference(opportunity)
        if not identifier or (what, identifier, stage) in seen:
            continue
        seen.add((what, identifier, stage))

        if what == "service":
            if owned(service_for(identifier)) is None:
                problems.append(f"Offer service_id '{identifier}' does not reference an existing service "
                                f"of this tenant in this mode.")
                continue
            if kind != TRANSACTION:
                problems.append(f"Offer product_intent '{kind}' cannot include service '{identifier}': "
                                f"a service is a paid item.")
            elif stage != STAGE_LANDING:
                problems.append(f"Service '{identifier}' cannot be offered at the {stage} stage. "
                                f"A service is a landing item.")
            continue

        product = owned(product_for(identifier))
        if product is None:
            problems.append(f"Offer item product_id '{identifier}' does not reference an existing product "
                            f"of this tenant in this mode.")
            continue
        intent = product_intent(product)
        if kind == TRANSACTION:
            if intent != TRANSACTION:
                problems.append(f"Offer product_intent '{kind}' cannot include product '{identifier}' "
                                f"with product_intent '{intent}'.")
            elif stage == STAGE_POST_REGISTRATION:
                problems.append(f"Product '{identifier}' cannot be offered after registering on a "
                                f"product_intent '{kind}' offer: nobody registers for it.")
        elif kind == LEAD_GEN:
            if intent == LEAD_GEN:
                if stage != STAGE_LANDING:
                    problems.append(f"Lead generation product '{identifier}' cannot be offered at the "
                                    f"{stage} stage. It is a landing item.")
            elif stage != STAGE_POST_REGISTRATION:
                problems.append(f"Offer product_intent '{kind}' cannot include product '{identifier}' "
                                f"with product_intent '{intent}' at the {stage} stage. A registration offer "
                                f"can include a paid product only as its After registering product.")
            elif not has_after_registering_price(product):
                problems.append(f"Product '{identifier}' has no After registering price, so product_intent "
                                f"'{kind}' cannot include it.")
            else:
                after_registering.append(identifier)
    # Refused, not truncated: `funnels.post_registration_offer` shows the first and nothing else, so a
    # second stored here would be something the tenant chose that no visitor is ever offered.
    if len(after_registering) > 1:
        problems.append(f"A registration offer can have only one After registering product; this one names "
                        f"{len(after_registering)}.")
    return problems


def validate_offer_compatibility(offer: dict[str, Any], *, product_for: Lookup, service_for: Lookup,
                                 mode: str | None = None) -> None:
    """Refuse an offer that references what it may not. Call it AFTER `validate_offer_document` (which
    settles the document's own shape) and BEFORE anything is written."""
    problems = offer_compatibility_problems(offer, product_for=product_for, service_for=service_for, mode=mode)
    if problems:
        raise OfferCompatibilityError(problems[0])


def catalog_lookups(tenant_id: str, *, products_repo: Any, services_repo: Any = None,
                    pending_products: Iterable[dict[str, Any]] = ()) -> tuple[Lookup, Lookup]:
    """The two lookups, from the request's own repositories.

    `services_repo` may be a repository or a no-argument callable that returns one, so a caller whose offer
    holds no service never builds it. `pending_products` are products the SAME operation is about to write
    (AI generation makes the product and its offer together): they count as existing, because refusing the
    offer for a product that is stored one line later would refuse every generation.
    """
    pending = {str(p.get("product_id")): p for p in pending_products if isinstance(p, dict) and p.get("product_id")}

    def product_for(product_id: str) -> dict[str, Any] | None:
        return pending.get(product_id) or products_repo.get(tenant_id, product_id)

    def service_for(service_id: str) -> dict[str, Any] | None:
        repo = services_repo() if callable(services_repo) else services_repo
        return repo.get(tenant_id, service_id) if repo is not None else None

    return product_for, service_for
