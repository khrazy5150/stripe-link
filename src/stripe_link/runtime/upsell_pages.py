"""Synthesize a post-purchase upsell page from the offer's plan + a per-page scaffold
(plans/OFFER_MODEL_REDESIGN.md §6, P3.2a).

Each upsell reuses the **Universal Bundle template**: it's an ordinary page pointed at a synthetic single-item
offer for the upsell product at its upsell price, inheriting the source page's theme so it stays on-brand. The
existing compose_page/render_page pipeline renders it unchanged — this module only builds the documents. The
small set of "different parts" (headline, subheadline, accept label, decline label, countdown) is the scaffold,
stored per-page at page.post_checkout.upsell_scaffold; a missing scaffold falls back to sensible defaults.
"""

from copy import deepcopy
from typing import Any

from stripe_link.domain.composition import offer_ships_physical
from stripe_link.runtime.html import format_money

# Default customer-facing copy for a post-purchase upsell screen. {{ upsell_price }} in accept_label is
# substituted with the formatted upsell price at synthesis. Editable per-page (P3.5).
DEFAULT_UPSELL_SCAFFOLD: dict[str, Any] = {
    "headline": "Wait! Before You Go…",
    "subheadline": "Exclusive One-Time Offer Just For You",
    "accept_label": "Yes, I'll Take This Deal for {{ upsell_price }}",
    "decline_label": "No, Thank You! Let's Move On",
    "downsell_headline": "Wait — Here's a Smaller Option",
    "downsell_note": "This offer will not be shown again.",
    "countdown_enabled": True,
    "countdown_minutes": 1,
    "savings_badge": True,
    "price_label": "Yours for only",
    # Carousel-mode copy (>= MAX_SEQUENTIAL_UPSELLS upsells): one grid of all upsells, a single dismiss, and an
    # optional downsell-carousel second screen (plans/OFFER_MODEL_REDESIGN.md §6). {{ upsell_price }} in
    # carousel_add_label is filled per card with that card's own price at synthesis. Editable per-page (P3.5).
    "carousel_headline": "Special Deals — Just For You",
    "carousel_subheadline": "One-time offers at checkout prices. Add any you like, then continue.",
    "carousel_add_label": "Add for {{ upsell_price }}",
    "carousel_dismiss_label": "No thanks, I'm good!",
    # After the buyer adds ANY card, the dismiss link relabels to this — it advances the funnel identically, but
    # reads as continuing WITH the (already-charged) purchases rather than declining them.
    "carousel_proceed_label": "Continue to the next step",
    "downsell_carousel_headline": "Before You Go — A Lower-Priced Option",
}

_PRICE_TOKEN = "{{ upsell_price }}"


def upsell_scaffold(page: dict[str, Any]) -> dict[str, Any]:
    """The upsell scaffold for a page: defaults overlaid with page.post_checkout.upsell_scaffold (blank
    overrides are ignored so a partially-filled scaffold still gets defaults)."""
    scaffold = dict(DEFAULT_UPSELL_SCAFFOLD)
    override = ((page or {}).get("post_checkout") or {}).get("upsell_scaffold")
    if isinstance(override, dict):
        scaffold.update({key: value for key, value in override.items() if value not in (None, "")})
    return scaffold


def _fill_price(text: str, amount: int, currency: str) -> str:
    return str(text or "").replace(_PRICE_TOKEN, format_money(amount, currency))


def synthesize_upsell_offer(
    entry: dict[str, Any], source_offer: dict[str, Any], scaffold: dict[str, Any]
) -> dict[str, Any]:
    """A synthetic single-item offer for one upsell plan entry — the upsell product at its upsell price. Its
    presentation (headline/hero/CTA) comes from the scaffold + the product, so render_page resolves the upsell
    price and the Universal Bundle price card / CTA render against it."""
    product = entry["product"]
    price = entry["price"]
    amount = int(price.get("unit_amount") or 0)
    currency = str(price.get("currency") or "usd")
    accept_label = _fill_price(scaffold["accept_label"], amount, currency)
    # Reuse the MAIN offer id so the funnel screen's CTA carries it: the one-click charge (process_upsell) loads
    # the real offer by this id and charges the upsell product@price standalone. Per-upsell identity lives on the
    # PAGE id + the sequence, not the offer id.
    offer_id = str(source_offer.get("offer_id") or "offer")
    return {
        "schema_version": source_offer.get("schema_version", "2026-05-29"),
        "document_type": "offer",
        "tenant_id": source_offer.get("tenant_id", ""),
        "offer_id": offer_id,
        "name": f"Upsell {entry['sequence']}",
        "status": "active",
        "product_intent": "transaction",
        "stripe_mode": source_offer.get("stripe_mode", "test"),
        "offer_type": "single",
        "items": [{"product_id": entry["product_id"], "price_id": entry["price_id"], "quantity": 1}],
        "presentation": {
            "headline": scaffold["headline"],
            # The hook subheadline only — the product's own description now renders as its own block on the page
            # (synthesize_upsell_page), so it must not double as the subheadline.
            "subheadline": scaffold.get("subheadline") or "",
            "hero_image_url": (product.get("images") or [""])[0] or "",
            # The upsell product's OWN brand (the offer presents what it sells), never the source offer's.
            "brand": str(product.get("brand") or "").strip(),
            "cta_label": accept_label,
            "cta": {"type": "buy", "label": accept_label},
        },
        "checkout": {"mode": "payment", "metadata": {"offer_id": offer_id}},
        "discount": {"mode": "none"},
        # Post-purchase: the buyer already checked out; this rides the saved payment method off-session.
        "eligibility": {
            "requires_prior_purchase": True, "allowed_price_contexts": ["upsell"],
            "starts_at": None, "ends_at": None,
        },
    }


def synthesize_upsell_page(
    entry: dict[str, Any],
    *,
    source_page: dict[str, Any],
    source_offer: dict[str, Any],
    scaffold: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (page, offer): a Universal Bundle page for one upsell plan entry plus its synthetic offer, ready
    for render_page(page, offer, {product_id: product}, selected_prices={product_id: price_id},
    page_type="funnel_step"). Inherits the source page's theme (brand consistency) and turns the countdown on
    per the scaffold. The decline link is emitted by the buy CTA when rendered as a funnel step."""
    offer = synthesize_upsell_offer(entry, source_offer, scaffold)
    sequence = entry["sequence"]
    presentation = offer["presentation"]

    sections: list[dict[str, Any]] = []
    if scaffold.get("countdown_enabled"):
        sections.append({
            "id": "countdown", "type": "countdown_timer", "enabled": True,
            "duration_minutes": int(scaffold.get("countdown_minutes") or 1),
            "label": "This offer expires in", "start_text": "This offer expires in", "end_text": "Offer expired",
            "sticky": True,
            # Persist across refresh: a one-time upsell timer that resets on reload would let the buyer stall the
            # offer indefinitely, so the deadline is stored per page (localStorage) and resumes where it left off.
            "persistent": True,
        })
    # The accept label already carries the price (…for $22.17) so hide the CTA's own amount; the decline link
    # uses the scaffold's copy. When this upsell's product has a downsell price, bake it in so the island can
    # swap the price + CTA IN PLACE on decline / countdown expiry (§6) rather than navigating to a downsell page.
    checkout_section = {
        "id": "checkout", "type": "checkout_cta", "label": presentation["cta_label"],
        "hide_amount": True, "decline_label": scaffold["decline_label"],
    }
    downsell = entry.get("downsell")
    if downsell:
        ds_price = downsell.get("price") or {}
        ds_amount = int(ds_price.get("unit_amount") or 0)
        ds_currency = str(ds_price.get("currency") or "usd")
        checkout_section.update({
            "downsell_price_id": downsell.get("price_id"),
            "downsell_amount": ds_amount,
            "downsell_currency": ds_currency,
            "downsell_label": _fill_price(scaffold["accept_label"], ds_amount, ds_currency),
            "downsell_headline": scaffold.get("downsell_headline") or "",
            "downsell_note": scaffold.get("downsell_note") or "",
        })
    # Give an unfamiliar upsell product proper context (SALES_FUNNELS.md P3.5 Phase 1): the whole image gallery
    # (not one image) + a description block from the product itself. An upsell is now often a DIFFERENT product
    # (or a service) the buyer doesn't know, so it needs its own sales context — derived from the product the
    # tenant already maintains, so no per-upsell editing is required for the basics.
    product = entry["product"]
    gallery = [image for image in (product.get("images") or []) if image]
    description = str(product.get("description") or "").strip()
    sections.extend([
        {"id": "hero-media", "type": "hero_media", "images": gallery},
        {"id": "headline", "type": "headline", "text": presentation["headline"]},
        {"id": "subheadline", "type": "subheadline", "text": presentation["subheadline"]},
    ])
    if description:
        sections.append({"id": "product-details", "type": "content_block", "centered": True,
                         "blocks": [{"title": str(product.get("name") or ""), "text": description}]})
    # Show the upsell price prominently on the page, not only inside the CTA button. The upsell price is in the
    # 'upsell' context, which offer_price_selector filters out (it renders only 'standard' prices), so a dedicated
    # featured_price card carries the amount + optional savings. Denormalized from this entry's price.
    price = entry["price"]
    sections.append({
        "id": "price", "type": "featured_price",
        "label": scaffold.get("price_label") or "",
        "amount": int(price.get("unit_amount") or 0),
        "currency": str(price.get("currency") or "usd"),
        "compare_at_amount": int(price.get("compare_at_unit_amount") or price.get("compare_at_amount") or 0),
        "show_savings": bool(scaffold.get("savings_badge")),
    })
    # The upsell product's own reviews (plans/REVIEWS.md Phase 1b). Emitted as a SECTION now that the
    # reviews block is one -- it used to be appended after the whole body, which is also how it ended up
    # below the footer on a landing page. After the price and before the ask: it is the last piece of
    # proof a visitor gets, and this page has exactly one decision on it.
    sections.append({"id": "reviews", "type": "reviews"})
    sections.append(checkout_section)

    theme = deepcopy(source_page.get("theme") or {})
    theme.setdefault("template", "universal_bundle")
    page = {
        "schema_version": source_page.get("schema_version", "2026-05-29"),
        "document_type": "page",
        "tenant_id": source_page.get("tenant_id", ""),
        "page_id": f"{source_page.get('page_id', 'page')}__upsell_{sequence}",
        "name": f"Upsell {sequence}",
        "status": "published",
        "offer_id": offer["offer_id"],
        "theme": theme,
        "sections": sections,
    }
    return page, offer


def _carousel_card(sequence: int, product_id: str, product: dict[str, Any], price: dict[str, Any], scaffold: dict[str, Any]) -> dict[str, Any]:
    """One denormalized card for a post-purchase carousel: everything the renderer needs to lay out the card and
    everything the island needs to fire the one-click /upsell/charge (product_id, price_id, sequence, amount).
    `sequence` is the SAME 1-based key the sequence-mode charge uses, so process_upsell stays idempotent per
    card regardless of add order."""
    amount = int(price.get("unit_amount") or 0)
    currency = str(price.get("currency") or "usd")
    return {
        "sequence": sequence,
        "product_id": product_id,
        "price_id": str(price.get("price_id") or ""),
        "title": str(product.get("name") or f"Offer {sequence}"),
        "description": str(product.get("description") or ""),
        "image_url": (product.get("images") or [""])[0] or "",
        "amount": amount,
        "currency": currency,
        "compare_at_amount": int(price.get("compare_at_amount") or 0),
        "add_label": _fill_price(scaffold["carousel_add_label"], amount, currency),
    }


def _carousel_page(
    source_page: dict[str, Any], source_offer: dict[str, Any], suffix: str, section: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A Universal Bundle page carrying a single self-contained post_purchase_carousel section, plus a minimal
    empty-items offer (the section denormalizes its own card data, so the renderer needs no per-card offer
    resolution — like the thank-you page). Inherits the source page theme. Served at {page_id}__{suffix}."""
    offer_id = str(source_offer.get("offer_id") or "offer")
    offer = {
        "schema_version": source_offer.get("schema_version", "2026-05-29"),
        "document_type": "offer",
        "tenant_id": source_offer.get("tenant_id", ""),
        "offer_id": offer_id,
        "name": section.get("headline") or "Special Deals",
        "status": "active",
        "product_intent": "transaction",
        "stripe_mode": source_offer.get("stripe_mode", "test"),
        "offer_type": "single",
        "items": [],
        "presentation": {"headline": section.get("headline") or ""},
        "discount": {"mode": "none"},
    }
    theme = deepcopy(source_page.get("theme") or {})
    theme.setdefault("template", "universal_bundle")
    page = {
        "schema_version": source_page.get("schema_version", "2026-05-29"),
        "document_type": "page",
        "tenant_id": source_page.get("tenant_id", ""),
        "page_id": f"{source_page.get('page_id', 'page')}__{suffix}",
        "name": section.get("headline") or suffix,
        "status": "published",
        "offer_id": offer_id,
        "theme": theme,
        "sections": [section],
    }
    return page, offer


def synthesize_upsell_carousel_page(
    plan: dict[str, Any],
    *,
    source_page: dict[str, Any],
    source_offer: dict[str, Any],
    scaffold: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (page, offer): the carousel-mode upsell screen (plans/OFFER_MODEL_REDESIGN.md §6) — ONE grid of
    ALL of the plan's upsells, each an independent one-click Add, with a single dismiss. Used when the plan's
    strategy is `carousel` (> MAX_SEQUENTIAL_UPSELLS upsells). Served at {page_id}__upsell_carousel."""
    cards = [
        _carousel_card(e["sequence"], e["product_id"], e["product"], e["price"], scaffold)
        for e in (plan.get("upsells") or [])
    ]
    section = {
        "id": "upsell-carousel",
        "type": "post_purchase_carousel",
        "surface": "upsell",
        "offer_id": str(source_offer.get("offer_id") or "offer"),
        "funnel_page_id": str(source_page.get("page_id") or ""),
        "headline": scaffold["carousel_headline"],
        "subheadline": scaffold.get("carousel_subheadline") or "",
        "dismiss_label": scaffold["carousel_dismiss_label"],
        "proceed_label": scaffold["carousel_proceed_label"],
        "cards": cards,
    }
    return _carousel_page(source_page, source_offer, "upsell_carousel", section)


def synthesize_downsell_carousel_page(
    plan: dict[str, Any],
    *,
    source_page: dict[str, Any],
    source_offer: dict[str, Any],
    scaffold: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Return (page, offer) for the carousel-mode downsell screen, or None when no upsell product carries a
    downsell price. On the single upsell-carousel dismiss, the buyer sees ONE downsell carousel of the
    downsell-context prices of the upsell products that have one (§6), with its own single dismiss → thank-you.
    Served at {page_id}__downsell_carousel."""
    cards = [
        _carousel_card(e["sequence"], e["product_id"], e["downsell"]["product"], e["downsell"]["price"], scaffold)
        for e in (plan.get("upsells") or [])
        if e.get("downsell")
    ]
    if not cards:
        return None
    section = {
        "id": "downsell-carousel",
        "type": "post_purchase_carousel",
        "surface": "downsell",
        "offer_id": str(source_offer.get("offer_id") or "offer"),
        "funnel_page_id": str(source_page.get("page_id") or ""),
        "headline": scaffold["downsell_carousel_headline"],
        "subheadline": "",
        "dismiss_label": scaffold["carousel_dismiss_label"],
        "proceed_label": scaffold["carousel_proceed_label"],
        "cards": cards,
    }
    return _carousel_page(source_page, source_offer, "downsell_carousel", section)


EXTRAS_SUFFIX = "extras"
EXTRAS_COPY = {
    "headline": "Complete Your Order",
    "subheadline": "Exclusive add-on offers",
    "continue_label": "Continue to Checkout",
    "decline_label": "No thanks, continue with my original order",
}


def _landing_price_options(source_offer: dict[str, Any], products_by_id: dict[str, Any]) -> dict[str, Any]:
    """What the Extras step shows as "your selected product", by the price id the landing page sends.

    Every price of every landing product, because the landing page may send any of them (a tier, a sale price,
    a Standard revert). Display only: checkout prices the order from its own records, whatever this says.
    """
    from stripe_link.domain.opportunities import STAGE_LANDING, stage_opportunities
    from stripe_link.runtime.html import price_image, recurring_suffix

    options: dict[str, Any] = {}
    for item in stage_opportunities(source_offer or {}, STAGE_LANDING):
        product = products_by_id.get(str(item.get("product_id") or "")) or {}
        for price in product.get("prices") or []:
            price_id = str(price.get("price_id") or "")
            if not price_id or price_id in options:
                continue
            label = str(price.get("label") or "").strip()
            name = str(product.get("name") or "")
            options[price_id] = {
                "title": name if not label or label == name else f"{name} \u2013 {label}",
                "image_url": price_image(product, price, {}) or "",
                "amount": int(price.get("unit_amount") or 0),
                "currency": str(price.get("currency") or "usd"),
                "every": recurring_suffix(price),
                "recurring": str(price.get("pricing_model") or "") == "recurring",
            }
    return options


def synthesize_extras_page(
    *,
    source_page: dict[str, Any],
    source_offer: dict[str, Any],
    products_by_id: dict[str, Any],
    shipping_config: dict[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Return (page, offer) for the Extras step, or None when the offer has none
    (plans/ORDER_BUMP_PLATFORM_FEE.md B1.15).

    Generated from the offer's existing add-on configuration -- nothing for the merchant to create. One
    self-contained section, like the post-purchase carousels: every card carries what the page needs, and the
    page inherits the landing page's theme. Served at {page_id}__extras.

    The cards are what checkout would accept at publish. The router passes the ids still eligible at the
    moment of the click, and the page hides any card not among them, so a page published before an add-on was
    archived cannot offer it (safeguard 1); checkout refuses it regardless.
    """
    from stripe_link.domain import order_bumps, shipping_scope
    from stripe_link.domain.opportunities import STAGE_LANDING, stage_opportunities

    entries = order_bumps.extras_offered(source_offer, products_by_id)
    if not entries:
        return None
    cards = []
    for entry in entries:
        product, price = entry["product"], entry["price"]
        cards.append({
            "product_id": entry["product_id"],
            "price_id": entry["price_id"],
            "title": str(product.get("name") or ""),
            "description": str(product.get("description") or ""),
            "image_url": next((img for img in (product.get("images") or []) if img), ""),
            "amount": int(price.get("unit_amount") or 0),
            "currency": str(price.get("currency") or "usd"),
            "compare_at_amount": int(price.get("compare_at_unit_amount") or 0),
            "postage": max(0, int(price.get("shipping_surcharge") or 0)),
            "physical": order_bumps.ships_physical(product),
            # Which table of the rule below this add-on's own shipping charge reads.
            "postage_kind": order_bumps.postage_kind(product) if order_bumps.ships_physical(product) else "",
            # A quantity stepper appears once ticked, unless the merchant sells this add-on one per order.
            "allow_multiple": order_bumps.allows_multiple(price),
        })
    section = {
        "id": "order-extras",
        "type": "order_extras",
        "offer_id": str(source_offer.get("offer_id") or "offer"),
        "funnel_page_id": str(source_page.get("page_id") or ""),
        **EXTRAS_COPY,
        "cards": cards,
        "options": _landing_price_options(source_offer, products_by_id),
        "postage_rule": order_bumps.postage_rule(
            source_offer, shipping_config,
            kinds=order_bumps.postage_kinds(entry["product"] for entry in entries)),
        # Whether the main product ships, so the total can say it is before shipping.
        "ships": offer_ships_physical(source_offer) or any(
            order_bumps.ships_physical(products_by_id.get(str(item.get("product_id") or "")))
            for item in stage_opportunities(source_offer or {}, STAGE_LANDING)),
    }
    page, offer = _carousel_page(source_page, source_offer, EXTRAS_SUFFIX, section)
    page["stripe_mode"] = source_page.get("stripe_mode") or source_offer.get("stripe_mode") or "test"
    return page, offer


# Default thank-you copy + optional sections — the funnel's terminus (SALES_FUNNELS.md P3.5). Every field is
# tenant-editable; the toggles (enable_*) turn the celebration burst, the "What's Next?" cards, and the footer
# on or off. Ported from stripe-cart's thank-you template (Phase 2 parity).
DEFAULT_THANK_YOU = {
    "headline": "Thank You for Your Purchase!",
    "headline_icon": "🎉",
    "subheadline": "Your order is confirmed — a receipt is on its way to your inbox.",
    "message": "We're getting your order ready. You'll get an email with the details shortly.",
    "enable_celebration": True,
    # ON by default and harmless when there is nothing to ship: the island removes the element for an
    # order with no parcel rather than the page guessing in advance (plans/THANK_YOU_PAGE.md P2).
    "enable_shipping_eta": True,
    "shipping_eta_icon": "📦",
    "shipping_eta_title": "Shipping",
    "enable_next_steps": True,
    "next_steps_title": "What's Next?",
    # A BRIEF SUMMARY of the same story the element above tells (author, 2026-10-04). Repeating the
    # arrival date here is deliberate, not redundant: it is the line a buyer scans for, and one who
    # scrolled past the element should still meet it.
    #
    # `{{arrival}}` is substituted from the SAME promise the element shows, so the two cannot disagree.
    # It carries its own preposition, and resolves to "soon — we'll email tracking when it ships" when
    # there is no date, so a tenant's sentence never ends mid-clause.
    #
    # "Start Your Journey" is GONE. It was written as inspiration -- a worked example for tenants selling
    # courses, to be edited or deleted -- and was being left exactly as shipped. Whatever a default says is
    # what most stores will say, so a default cannot be a suggestion.
    "next_steps": [
        {"icon": "📧", "title": "Look for an Email", "desc": "Your receipt and tracking details are on the way to your inbox."},
        {"icon": "📦", "title": "Wait for Your Package", "desc": "Your order is expected to arrive {{arrival}}."},
        {"icon": "💬", "title": "Tell Us if Anything's Wrong", "desc": "Get in touch if you find any issues with your purchase."},
    ],
    "enable_footer": False,
    "footer_headline": "The Ball Is in Our Court",
    "footer_message": "Look for an email from us with tracking information about your order.",
    "show_home_button": False,
    "home_button_text": "Back to Home",
    "enable_download": False,
    "download_button_text": "Download Your Product",
    "download_url": "",
}


def thank_you_config(page: dict[str, Any]) -> dict[str, Any]:
    """Thank-you config: defaults overlaid with page.post_checkout.thank_you_page overrides (blank strings
    ignored so a partially-filled override still gets defaults; a `False` toggle IS applied)."""
    config = dict(DEFAULT_THANK_YOU)
    override = ((page or {}).get("post_checkout") or {}).get("thank_you_page")
    if isinstance(override, dict):
        config.update({key: value for key, value in override.items() if key in config and value not in (None, "")})
    return config


def _preview_arrival_example() -> str:
    """A realistic date for the builder's Live Preview, worded by the same formatter buyers see.

    Four business days out from today, so a tenant reads a real sentence rather than a placeholder — and
    the element labels it as an example, because without that the first thing they do is report the page
    as broken (plans/THANK_YOU_PAGE.md P2).
    """
    import time

    from stripe_link.domain.shipping_promise import promise_sentence

    return promise_sentence({"has_date": True,
                             "arrives_on": _business_days_from_now(4),
                             "arrives_through": None})


def _business_days_from_now(count: int) -> str:
    import time
    from datetime import date

    from stripe_link.domain.delivery_estimate import add_business_days

    return add_business_days(date.fromtimestamp(time.time()), count).isoformat()


def synthesize_thank_you_page(
    source_page: dict[str, Any], source_offer: dict[str, Any], *, preview: bool = False,
    ships_physical: bool = False, delivers_file: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (page, offer): the funnel's terminal thank-you screen on the Universal Bundle template, inheriting
    the source page's theme. It sells nothing (no price/CTA), so its offer carries no items — render_page only
    lays out the headline/subheadline/message. Served at {page_id}__thank_you."""
    config = thank_you_config(source_page)
    offer_id = str(source_offer.get("offer_id") or "offer")
    offer = {
        "schema_version": source_offer.get("schema_version", "2026-05-29"),
        "document_type": "offer",
        "tenant_id": source_offer.get("tenant_id", ""),
        "offer_id": offer_id,
        "name": "Thank You",
        "status": "active",
        "product_intent": "transaction",
        "stripe_mode": source_offer.get("stripe_mode", "test"),
        "offer_type": "single",
        "items": [],
        "presentation": {"headline": config["headline"]},
        "discount": {"mode": "none"},
    }
    theme = deepcopy(source_page.get("theme") or {})
    theme.setdefault("template", "universal_bundle")
    sections: list[dict[str, Any]] = []
    if config.get("enable_celebration"):
        sections.append({"id": "celebration", "type": "celebration"})
    icon = str(config.get("headline_icon") or "").strip()
    headline_text = f"{icon} {config['headline']}".strip() if icon and icon != "—" else config["headline"]
    sections.append({"id": "headline", "type": "headline", "text": headline_text})
    sections.append({"id": "subheadline", "type": "subheadline", "text": config["subheadline"]})
    # FIRST, before the message (author, 2026-10-04: *"the shipping element for physical products must be
    # the very first thing that appears after the headline and subheadline"*). It is the one thing a buyer
    # opened this page to find out, and burying it under a paragraph of reassurance is how it ends up
    # unread. The element is emitted for every page; the island removes it when the order turns out to
    # have no parcel, because only the ORDER knows that and this page is one artifact serving everyone.
    # ...unless the offer ships NOTHING, in which case the page can say so at render time and should.
    # The island's removal exists because one artifact serves every buyer of a MIXED offer and only the
    # order knows whether that buyer gets a parcel. A digital-only offer has no such ambiguity: nobody
    # who buys it will ever get one. Emitting the element anyway put a package card in front of a buyer
    # of a digital product and showed the tenant one in the builder preview, where there is no order to
    # remove it (reported 2026-10-08, then seen live on a real purchase 2026-10-09).
    # THE OFFER'S FLAG **OR** WHAT THE RENDERER CAN SEE, exactly as `compose_page` does it.
    # `offer.ships_physical` is denormalised by the builder, so it is absent on any offer saved before
    # that field existed -- and on at least one saved after. Trusting it alone dropped the arrival
    # estimate from the thank-you page of a physical product whose own `fulfillment.requires_shipping`
    # was true (reported 2026-10-12). The composer ORs the two for this reason; this did not, and the
    # docstring on `offer_ships_physical` says so in as many words.
    ships = bool(ships_physical or offer_ships_physical(source_offer))
    if config.get("enable_shipping_eta", True) and ships:
        sections.append({"id": "shipping-eta", "type": "shipping_eta",
                         "icon": config.get("shipping_eta_icon") or "📦",
                         "title": config.get("shipping_eta_title") or "Shipping",
                         # Only in the builder, where there is no order behind a session_id to ask about.
                         **({"example": _preview_arrival_example()} if preview else {})})
    # THE FILE THEY JUST BOUGHT, in the same slot and for the same reason as the shipping element above:
    # it is what the buyer opened this page for. Hidden until the island has an order to show -- a download
    # link is purchase-verified, so there is nothing honest to display before a purchase has been verified,
    # and no fallback sentence worth leaving on screen if the fetch fails. The receipt email carries the
    # same link, which is the backup; this is the one the buyer sees first.
    if delivers_file:
        sections.append({"id": "digital-download", "type": "digital_download",
                         "title": config.get("download_title") or "Your download is ready",
                         # Only in the builder, where there is no order behind a session_id to ask about.
                         **({"example": "your-file.pdf"} if preview else {})})
    if config.get("message"):
        sections.append({"id": "content", "type": "content_block", "blocks": [{"title": "", "text": config["message"]}]})
    if config.get("enable_next_steps"):
        cards = [c for c in (config.get("next_steps") or []) if isinstance(c, dict) and (c.get("title") or c.get("desc"))]
        if not ships:
            # A card whose text depends on an arrival date is a shipping card whatever it is titled, and
            # for an offer that ships nothing it can only ever say the wrong thing. Dropping it beats
            # substituting the token with a vague phrase: "Wait for Your Package" is wrong for a download
            # no matter what sentence follows it.
            cards = [c for c in cards if "{{arrival}}" not in str(c.get("desc") or "")]
        if cards:
            sections.append({"id": "next-steps", "type": "next_steps",
                             "title": config.get("next_steps_title") or "What's Next?", "cards": cards})
    download_on = bool(config.get("enable_download") and config.get("download_url"))
    if config.get("enable_footer") or config.get("show_home_button") or download_on:
        sections.append({
            "id": "ty-footer", "type": "thank_you_footer",
            "headline": config["footer_headline"] if config.get("enable_footer") else "",
            "message": config["footer_message"] if config.get("enable_footer") else "",
            "home_button_text": config["home_button_text"] if config.get("show_home_button") else "",
            "download_button_text": config["download_button_text"] if download_on else "",
            "download_url": config["download_url"] if download_on else "",
        })
    page = {
        "schema_version": source_page.get("schema_version", "2026-05-29"),
        "document_type": "page",
        "tenant_id": source_page.get("tenant_id", ""),
        "page_id": f"{source_page.get('page_id', 'page')}__thank_you",
        "name": "Thank You",
        "status": "published",
        "offer_id": offer_id,
        "theme": theme,
        "sections": sections,
    }
    return page, offer
