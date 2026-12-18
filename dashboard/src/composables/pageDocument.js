// A new landing page's document, for the callers that create one from an offer: the Landing Pages wizard
// and the Webinar Builder (plans/WEBINAR_SALES.md §8.4). Lifted out of LandingPages.vue so both build the
// same document through the same code.
//
// Pure: no Vue, no store, no network, and no import of the composition rules (a test runs this file with
// plain `node`). What it needs from the app is passed in.

export const DEFAULT_PRESET = "clean-slate";
export const FOOTER_COPYRIGHT = "© {{current_year}} All rights reserved.";

export function cleanObject(value) {
  if (Array.isArray(value)) return value.map(cleanObject);
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value)
    .filter(([, item]) => item !== undefined && item !== "" && item !== null)
    .map(([key, item]) => [key, cleanObject(item)]));
}

export function slugify(value) {
  return String(value || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "") || "landing-page";
}

export function pageSections(intent, offer) {
  // One section list for every offer type. The CTA component is chosen by the offer's cta.type at
  // render time (server + preview), so the page only needs a hero, an optional price selector, and a
  // checkout_cta — never a lead-flow content block or a page-level CTA override.
  const sections = [
    {
      id: "brand",
      // No label. The draft used to bake in formatHeadline("Junior Bay") -- the PLATFORM's name, written into
      // the tenant's page as though they had typed it, where it then outlived every later fix because a
      // stored label beats any fallback. Seen live on a link hub headed "Junior Bay" instead of the creator's
      // name. Absent means "derive at render", which is the same by-reference rule the page avatar follows.
      type: "brand_label",
      enabled: true,
    },
    {
      id: "hero",
      type: "hero",
      // NOTHING stored. The renderer derives page -> offer.presentation -> product, so a freshly seeded page
      // stays correct as the offer is edited instead of freezing at the moment it was created. A tenant who
      // types their own headline in the builder gets it stored then (heroOverride).
    },
  ];
  if (intent === "transaction") {
    sections.push({
      id: "offer-selector",
      type: "offer_price_selector",
      offer_id: offer.offer_id,
    });
  }
  sections.push(
    {
      id: "checkout-cta",
      type: "checkout_cta",
      label: offer.presentation?.cta?.label || offer.presentation?.cta_label
        || (intent === "transaction" ? "Continue to Checkout" : "Continue"),
    },
    {
      id: "refund-policy",
      type: "refund_policy",
      enabled: true,
      heading: "Refund Policy",
    },
    {
      id: "legal-footer",
      type: "legal_footer",
      copyright: FOOTER_COPYRIGHT,
    },
  );
  return sections;
}

// A WEBINAR REGISTRATION PAGE: the sections its composition lists (`offer_types.lead_event.sections` in
// composition_rules.json, passed in as `sectionTypes` so this file reads no rules of its own), each with
// what a new page stores and nothing more. The hero stores nothing, as above. The date band names its
// source outright: a session is not a deadline on an offer (`section_defaults` in the same rule).
export function webinarPageSections({ sectionTypes, sectionDefaults = {}, offer, coverImage = "", timezone = "",
                                      afterRegistration = null }) {
  const made = {
    brand_label: () => ({ id: "brand", type: "brand_label", enabled: true }),
    hero_media: () => (coverImage ? { id: "hero-media", type: "hero_media", images: [coverImage] } : null),
    hero: () => ({ id: "hero", type: "hero" }),
    event_date: () => ({ id: "event-date", type: "event_date", source: "event", date: 0, timezone: timezone || undefined,
                         show_time: true, presentation: "band", ...(sectionDefaults.event_date || {}) }),
    checkout_cta: () => ({ id: "checkout-cta", type: "checkout_cta",
                           label: offer.presentation?.cta?.label || offer.presentation?.cta_label || "Continue" }),
    // Copy only: the product and its price are derived from the offer. Present only when the offer
    // sells something after registering, so a page never carries an empty card.
    post_registration_offer: () => (afterRegistration
      ? { id: "post-registration-offer", type: "post_registration_offer",
          claim_label: String(afterRegistration.claim_label || "").trim() || undefined }
      : null),
    legal_footer: () => ({ id: "legal-footer", type: "legal_footer", copyright: FOOTER_COPYRIGHT }),
  };
  return (sectionTypes || []).map((type) => (made[type] ? made[type]() : null)).filter(Boolean);
}

// `form` is {page_id, name, slug, goal, preset, thank_you_page_id}. `description` and `image` are the
// offer's, resolved by the caller, which knows how its own screen reads them. `sections` defaults to the
// offer-type-agnostic list above; a caller with a composition of its own (a webinar) passes its list.
export function buildPageDocument({ offer, intent, form = {}, tenantId, now, newId, description = "", image = "",
                                    sections = null }) {
  if (!offer) return null;
  const pageId = form.page_id || newId("page");
  return cleanObject({
    schema_version: "2026-05-29",
    document_type: "page",
    tenant_id: tenantId,
    page_id: pageId,
    name: form.name || `${offer.name || "Offer"} Landing Page`,
    status: "draft",
    published_at: null,
    route: {
      slug: slugify(form.slug || offer.slug || offer.name || pageId),
    },
    seo: {
      title: form.name || offer.name,
      // The offer's own subheadline, then the product's description. NOT presentation.headline (that is the
      // title again) and NOT the lead action's description, which describes the FORM ("Collect the visitor's
      // email address.") rather than the thing being offered.
      description,
      image,
    },
    offer_id: offer.offer_id,
    goal: form.goal || undefined,
    theme: {
      template: "universal_bundle",
      preset: form.preset || DEFAULT_PRESET,
    },
    post_checkout: intent === "transaction"
      ? { thank_you_page: { page_id: form.thank_you_page_id || newId("page") } }
      : undefined,
    // No legal URLs on the page document; the renderer injects the platform /legal/* links at publish
    // time so pages stay environment-agnostic.
    legal: {},
    sections: sections || pageSections(intent, offer),
    revision: 1,
    created_at: now,
    updated_at: now,
  });
}
