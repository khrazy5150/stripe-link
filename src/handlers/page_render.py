import os

from stripe_link.common import error_response, json_response, parse_json_body, resolve_stripe_mode
from stripe_link.domain.documents import (
    DocumentValidationError,
    is_offerless_page,
    validate_offer_document,
    validate_page_document,
    validate_product_document,
    validate_service,
)
from stripe_link.domain.pricing import PricingError
from stripe_link.repositories.documents import (
    events_repository,
    reviews_repository,
    shipping_config_repository,
    sites_repository,
    tenant_profiles_repository,
)
from stripe_link.domain.shipping import config_for_site, shipping_configuration_warnings, shipping_is_quotable
from stripe_link.domain.tips import stamp_tip_jar
from stripe_link.runtime.html import (
    RenderError,
    accessibility_warnings,
    heading_outline_warnings,
    placeholder_warnings,
    stale_year_warnings,
    thin_content_warnings,
    render_page,
    structured_data_warnings,
)
from stripe_link.runtime.publishing import (
    _load_events_for_products,
    attach_owner_display_name,
    find_site_for_page,
    load_page_reviews,
    load_tenant_preferences,
    render_funnel_step_html,
    site_page_slug,
    site_page_type,
    site_serving_origin,
)


def _shipping_quotable(tenant_id: str, products_by_id: dict, site_id: str = "") -> bool:
    """Whether a shipping price can be produced for this offer, for the PREVIEW.

    Mirrors what publish decides, so the builder is not showing a page the visitor will not get. True on
    any failure and whenever the table is absent: hiding the one element that collects a postal code is
    the expensive way to be wrong (a real order shipped a Large box for $7.83 with $0 collected,
    2026-10-06), so every uncertain path leaves it in place.
    """
    if not tenant_id or not os.environ.get("SHIPPING_CONFIG_TABLE"):
        return True
    try:
        # THIS PAGE'S business, not the account's (plans/SHIPPING_PER_SITE.md §S5). One shop can be
        # digital-only while another ships, and the preview has to show what the visitor will get.
        config = config_for_site(shipping_config_repository().get(tenant_id) or {}, site_id)
    except Exception:  # noqa: BLE001 - the preview must render even when the shipping config is unreadable
        return True
    return shipping_is_quotable(list((products_by_id or {}).values()), config)


def _shipping_warnings(tenant_id: str, products_by_id: dict, site_id: str = "") -> list[str]:
    """What would stop a buyer ordering the products on this page, for the builder's page-health list
    (plans/SHIPPING_MANAGEMENT.md Stage 5): an unmeasured product on zones priced by box or by carrier, or
    an externally managed one on a zone with no fallback. Advisory, and silent on any failure -- checkout
    is what refuses the sale; this is the merchant hearing about it before a buyer does."""
    if not tenant_id or not os.environ.get("SHIPPING_CONFIG_TABLE"):
        return []
    try:
        config = config_for_site(shipping_config_repository().get(tenant_id) or {}, site_id)
        return shipping_configuration_warnings(list((products_by_id or {}).values()), config)
    except Exception:  # noqa: BLE001 - the preview must render even when the shipping config is unreadable
        return []


def handler(event, context, *, sites_repo=None, reviews_repo=None, events_repo=None):
    try:
        body = parse_json_body(event)
        page = body.get("page")
        offer = body.get("offer")
        products = body.get("products")
        services = body.get("services") or []
        selected_prices = body.get("selected_prices") or {}
        checkout_url = body.get("checkout_url")
        api_base_url = body.get("api_base_url") or ""
        canonical_url = body.get("canonical_url") or ""
        # Preview-only: render the /sale or /flash-sale context view so tenants can proof the discounted
        # variant without a custom domain (the pretty slugs only exist via the published resolver). The
        # renderer falls back to Standard when the offer has no such price (plans/SALES_FUNNELS.md P1).
        price_context = body.get("price_context") or "standard"
        if price_context not in ("standard", "sale", "flash_sale"):
            return error_response("Field 'price_context' must be one of standard, sale, flash_sale.", code="render_error")
        # Preview-only: render ONE post-purchase funnel step (thank_you / upsell:N / *_carousel) instead of the
        # landing page, so the builder's accordion editor can show each funnel page live (plans/SALES_FUNNELS.md
        # P3.5). Synthesized from the same code that publishes them — the preview is the published bytes.
        funnel_step = body.get("funnel_step")
        if funnel_step is not None and not isinstance(funnel_step, str):
            return error_response("Field 'funnel_step' must be a string when provided.", code="render_error")
        if not isinstance(page, dict):
            return error_response("Field 'page' must be an object.")
        # An offer-less page (storefront / category / profile) has no primary offer, so 'offer' is optional
        # for one — its content comes from the Site + the 'offers' array (plans/SITE_OBJECT.md §2.5b/2.7).
        if offer is None and is_offerless_page(page):
            offer = {}
        if not isinstance(offer, dict):
            return error_response("Field 'offer' must be an object.")
        if not isinstance(products, list):
            return error_response("Field 'products' must be an array.")
        if not isinstance(services, list):
            return error_response("Field 'services' must be an array when provided.")
        if not isinstance(selected_prices, dict):
            return error_response("Field 'selected_prices' must be an object when provided.")
        if checkout_url is not None and not isinstance(checkout_url, str):
            return error_response("Field 'checkout_url' must be a string when provided.")
        if not isinstance(api_base_url, str):
            return error_response("Field 'api_base_url' must be a string when provided.")
        if not isinstance(canonical_url, str):
            return error_response("Field 'canonical_url' must be a string when provided.")
        validate_page_document(page)
        if offer:
            validate_offer_document(offer)
            if page.get("tenant_id") != offer.get("tenant_id"):
                return error_response("Page and offer tenant_id must match.", code="render_error")
            if page.get("offer_id") != offer.get("offer_id"):
                return error_response("Page offer_id must match offer offer_id.", code="render_error")

        for product in products:
            if not isinstance(product, dict):
                return error_response("Each product must be an object.", code="render_error")
            validate_product_document(product)
            if product.get("tenant_id") != page.get("tenant_id"):
                return error_response("Product tenant_id must match page tenant_id.", code="render_error")

        products_by_id = {
            product.get("product_id"): product
            for product in products
            if isinstance(product, dict) and product.get("product_id")
        }
        for service in services:
            if not isinstance(service, dict):
                return error_response("Each service must be an object.", code="render_error")
            validate_service(service)
            if service.get("tenant_id") != page.get("tenant_id"):
                return error_response("Service tenant_id must match page tenant_id.", code="render_error")
        services_by_id = {
            service.get("service_id"): service
            for service in services
            if isinstance(service, dict) and service.get("service_id")
        }
        # Optional additional offers referenced by product_carousel (listicle) sections.
        carousel_offers = body.get("offers") or []
        if not isinstance(carousel_offers, list):
            return error_response("Field 'offers' must be an array when provided.", code="render_error")
        offers_by_id = {str(offer.get("offer_id")): offer} if offer.get("offer_id") else {}
        for extra in carousel_offers:
            if isinstance(extra, dict) and extra.get("offer_id"):
                offers_by_id[str(extra["offer_id"])] = extra
        # Resolve the page's Site so the live preview shows the same Organization entity graph the published
        # artifact will (the preview IS the published renderer). Optional/graceful — no Site, no change.
        if sites_repo is None and os.environ.get("SITES_TABLE"):
            # Resolve the Site in the previewed page's own mode so preview matches published (P5).
            sites_repo = sites_repository(mode=resolve_stripe_mode(event, body))
        tenant_id = str(page.get("tenant_id") or "")
        site = find_site_for_page(sites_repo, tenant_id, str(page.get("page_id") or ""))
        # A page is attached to its Site on SAVE, so a page being built has no Site yet -- and the renderer
        # reads the Site for the store's identity. Every unattached page therefore previewed as the platform
        # brand with an empty Organization, which is invisible on a checkout page (the product carries the
        # content) and total on a link-in-bio page: social_links reads the Site's profiles, so the element the
        # tenant had just added rendered NOTHING, with no reason given.
        #
        # The builder knows which Site the page belongs to or will attach to, so it says. Tenant-scoped by
        # construction -- repository.get takes the tenant from the PAGE, never from the request -- so this
        # cannot reach another tenant's Site. Preview only: publish must keep reporting the truth about
        # attachment, because there the answer decides whether the page serves at all.
        if site is None and sites_repo is not None:
            hint = str(body.get("site_id") or "").strip()
            if hint:
                try:
                    site = sites_repo.get(tenant_id, hint)
                except Exception:  # noqa: BLE001 - identity resolution must never break a preview
                    site = None
        # The preview IS the published renderer, so it has to anchor the page at the SAME origin the artifact
        # will. render_page's fallback -- used whenever the caller passes no home_url -- resolves only a
        # verified custom domain, while publishing resolves the free platform host too. So a Site serving on
        # *.jbay.uk published a breadcrumb and a storefront header that the preview never showed, and the
        # tenant could not see what they were shipping. Same divergence, same cause, as the social row that
        # rendered in the preview and vanished on the saved page.
        page_site_slug = site_page_slug(site, str(page.get("page_id") or ""))
        serving_origin = site_serving_origin(site, page_site_slug)
        if serving_origin:
            preview_home_url = f"{serving_origin}/"
            slug_path = "" if page_site_slug in ("", "/") else page_site_slug.lstrip("/")
            canonical_url = f"{serving_origin}/{slug_path}"
        else:
            preview_home_url = None   # None, not "": render_page treats None as "derive it yourself"
        if reviews_repo is None and os.environ.get("REVIEWS_TABLE"):
            reviews_repo = reviews_repository()
        reviews = load_page_reviews(reviews_repo, str(page.get("tenant_id") or ""), products_by_id, str((site or {}).get("site_id") or ""))
        if funnel_step:
            if not offer:
                return error_response("A funnel-step preview requires the page's offer.", code="render_error")
            funnel_html = render_funnel_step_html(
                funnel_step, page, offer, products_by_id,
                checkout_url=checkout_url, api_base_url=api_base_url, site=site, reviews=reviews,
            )
            return json_response({"html": funnel_html, "warnings": {"structured_data": [], "page_health": []}})
        # The preview IS the published renderer, so it needs the same inputs -- including the store's font
        # preference and its imported faces. Without this the preview resolved three of the four levels and
        # a tenant's own font silently fell back to the system stack, while every preset font previewed
        # fine. Same failure shape as the favicon: correct-looking output from a read nobody made.
        preferences = load_tenant_preferences(
            tenant_profiles_repository() if os.environ.get("TENANT_PROFILES_TABLE") else None,
            tenant_id,
        )
        # Same name the published artifact will show -- the preview IS the published renderer, and this is the
        # fourth time this week that deriving it separately would have made the two disagree.
        owner_repo = None
        if os.environ.get("USER_PROFILES_TABLE"):
            from stripe_link.repositories.documents import user_profiles_repository

            owner_repo = user_profiles_repository()
        preferences = attach_owner_display_name(preferences, owner_repo, tenant_id)
        # Say what this page IS before anything asks: the composer, the CTA label and page health all read
        # the offer, and only the products know a tip jar when they see one.
        offer = stamp_tip_jar(offer, products_by_id)
        html = render_page(
            page, offer, products_by_id, selected_prices, checkout_url, api_base_url,
            services_by_id=services_by_id, offers_by_id=offers_by_id, canonical_url=canonical_url,
            site=site, page_type=site_page_type(site, str(page.get("page_id") or "")), reviews=reviews,
            home_url=preview_home_url,
            price_context=price_context, preferences=preferences,
            # The PREVIEW must evaluate the same session state the published page does. Without this it
            # renders the plain lead form -- no occurrence picker, no live state -- so a tenant watching the
            # preview sees a different page from the one their visitors get (reported 2026-10-14). The
            # publish path has loaded these since the element shipped; this surface was missed.
            events_by_id=_load_events_for_products(
                str(page.get("tenant_id") or ""), products_by_id,
                events_repository() if os.environ.get("EVENTS_TABLE") else None,
                # In the page's own mode: its seat counts, and a recurring event's sessions written out.
                mode="live" if str(page.get("stripe_mode") or "").strip().lower() == "live" else "test"),
            # THE PREVIEW HAS TO AGREE WITH THE PUBLISH. The shipping element disappears when the tenant's
            # zones price by size and nothing on the offer is measured, and a preview that still drew it
            # would show a page their visitors never get -- the same class of mismatch the events load
            # above was added to fix.
            shipping_quotable=_shipping_quotable(str(page.get("tenant_id") or ""), products_by_id,
                                                 str(page.get("site_id") or "")),
        )
        # Page health, alongside the render: what would keep this page's structured data from earning a rich
        # result. Advisory only — the builder surfaces it, nothing blocks on it.
        return json_response({
            "html": html,
            "warnings": {
                # `page` so an OFFER-LESS page is checked against the markup IT can emit, rather than
                # being told no Product markup is possible -- true, intended, and not actionable.
                "structured_data": structured_data_warnings(offer, products_by_id, services_by_id, page),
                # Quality baseline (plans/LANDING_PAGE_GOAL_COMPOSITION.md Phase 4): heading outline +
                # accessibility (CLS next) + the SEO-08 thin-content floor. Checked on the rendered HTML —
                # the source of truth for what ships.
                #
                # `stale_year_warnings` reads the DOCUMENT, not the html, and that is the point: this
                # preview re-renders now, so the year in front of the tenant is always current while the
                # live artifact may be a year behind. The only place that gap is visible is the stored
                # `updated_at`.
                "page_health": (heading_outline_warnings(html, offer) + accessibility_warnings(html)
                                + thin_content_warnings(html, offer, page) + stale_year_warnings(page)
                                + placeholder_warnings(page, offer)
                                + _shipping_warnings(str(page.get("tenant_id") or ""), products_by_id,
                                                     str(page.get("site_id") or ""))),
            },
        })
    except (DocumentValidationError, PricingError, RenderError, ValueError) as exc:
        return error_response(str(exc), code="render_error")
