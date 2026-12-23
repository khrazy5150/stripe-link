// Cross-mode copy (test <-> live). Shared by the page copy (LandingPages.vue) and the Site copy
// (Sites.vue) so the transform + dependency-resolution rules live in exactly one place.
//
// The copy is client-orchestrated: writes to the OTHER Stripe mode go through apiRequest({ mode }) against the
// SAME backend (post-decoupling both modes live in one deployment) — the browser resolves the dependency graph
// in the source mode and re-POSTs each document to the target mode, bottom-up (products -> offers -> pages
// -> Site) so references resolve as they land. IDs are preserved across modes.
// Explicit .js for the same reason purchaseFlow.js gives: Vite resolves extensionless, raw
// node — which runs the parity tests — does not.
import { apiRequest } from "../api/client.js";
// The one normalizer the dashboard has for "which catalog items does this offer reference". Explicit .js:
// Vite resolves extensionless, raw node (which runs the parity tests) does not.
import { offerEntries } from "./purchaseFlow.js";

// "live"/"test" — the Stripe mode + Site.environment value for the target.
export const targetMode = (env) => (env === "live" ? "live" : "test");

// Faithful clone — NOT a null/empty-stripping clean: these are already-valid documents, and dropping
// null/empty values would delete schema-required-but-nullable keys (e.g. fulfillment.ship_from: null). We only
// touch specific fields per transform.
export const cloneDoc = (doc) => JSON.parse(JSON.stringify(doc));
const freshSync = () => ({ status: "pending", last_synced_at: null, error: null });
const nowSec = () => Math.floor(Date.now() / 1000);

// Transforms: flip stripe_mode to the target and drop the SOURCE env's Stripe object ids — the target rebuilds
// the price inline at checkout with its own key (see the checkout mode-guard).
export function productForTarget(product, env) {
  const p = cloneDoc(product);
  p.stripe_mode = targetMode(env);
  delete p.stripe_product_id;
  for (const price of p.prices || []) delete price.stripe_price_id;
  if ("sync" in p) p.sync = freshSync();  // Stripe-sync state is per-env; reset it
  p.updated_at = nowSec();
  return p;
}

export function offerForTarget(offer, env) {
  const o = cloneDoc(offer);
  o.stripe_mode = targetMode(env);
  if ("sync" in o) o.sync = freshSync();
  o.updated_at = nowSec();
  return o;
}

export function pageForTarget(page, existingTarget, env) {   
  const now = nowSec();
  const status = existingTarget?.status || "draft";  // new -> draft; never downgrade a published target
  const p = cloneDoc(page);
  p.status = status;
  delete p.analytics_summary;  // target keeps its own (or zero) analytics
  p.published_at = status === "published" ? (existingTarget?.published_at || page.published_at || null) : null;
  p.created_at = existingTarget?.created_at || page.created_at || now;
  p.updated_at = now;
  p.revision = (existingTarget?.revision || 0) + 1;
  return p;
}

// The Site itself. The route map, organization, SEO settings, navigation and pages carry over verbatim (same
// IDs). The custom domain is env-specific and NOT copied — the target Site is immediately navigable on its own
// free platform host, and connecting a domain there is a separate step. The platform hostname is regenerated
// for the TARGET env's hosting domain (jbay.uk vs jbay.be), so we strip it and pass the subdomain label for the
// target's handler to rebuild (plans/PLATFORM_HOSTNAME_SERVING.md P2).
export function siteForTarget(site, existingTarget, env) {
  const now = nowSec();
  const s = cloneDoc(site);
  s.environment = env === "live" ? "live" : "test";
  const hosting = s.hosting || {};
  const label = subdomainLabel(hosting.platform_hostname) || subdomainLabel(existingTarget?.hosting?.platform_hostname);
  s.hosting = { type: "platform", platform_subdomain: label };  // drop custom_domain + verification + hostname
  delete s.domain_provisioning;
  // No custom domain on the copy -> not eligible to be indexed; the target recomputes on domain connect/verify.
  s.indexing = { ...(s.indexing || {}), eligibility: "blocked" };
  s.created_at = existingTarget?.created_at || site.created_at || now;
  s.updated_at = now;
  return s;
}

// The label of a platform hostname ("axel-mart" from "axel-mart.jbay.be").
function subdomainLabel(hostname) {
  return String(hostname || "").split(".")[0] || "";
}

// Coupons an offer promises. NOT copied, and unlike a collection that is not a scoping choice: a
// Stripe-backed coupon's document REQUIRES stripe_coupon_id and stripe_promo_code_id
// (domain/documents.validate_coupon_document), and those name objects in the SOURCE mode's Stripe
// account. Stripping them the way productForTarget strips stripe_product_id would make the document
// invalid; carrying them over would point the target mode at coupons its own key cannot see. A real copy
// would have to create new Stripe objects with the target's key, which a browser-orchestrated copy
// cannot do.
//
// Left dangling it is at least LOUD: checkout raises CouponUnavailable and answers 410 rather than
// quietly charging full price -- "charging the full price to someone who arrived from a ticket saying
// otherwise is worse". Worth saying before the copy, not after the first refused checkout.
export function couponIdsForOffers(offerDocs) {
  const ids = new Set();
  for (const offer of offerDocs || []) {
    const id = offer?.discount?.coupon_id;
    if (id) ids.add(String(id));
  }
  return [...ids];
}

// Collections a page EMBEDS. A catalog_grid may be fed by a Collection instead of inline items, and at
// publish `load_page_collections` resolves it — "best-effort: a missing collection just leaves that grid
// to its inline config". So a page copied without its Collection renders a different grid, or an empty
// one, with no error anywhere. Surfaced rather than copied: a Collection is a list of PAGE ids, and
// copying it alone would land a list pointing at pages the target mode does not have.
export function collectionIdsForPage(page) {
  const ids = new Set();
  for (const section of page?.sections || []) {
    if (section && section.type === "catalog_grid" && section.collection_id) ids.add(String(section.collection_id));
  }
  return [...ids];
}

// Every offer a page references — its primary offer plus any catalog-grid items.
export function offerIdsForPage(page) {
  const ids = new Set();
  if (page.offer_id) ids.add(page.offer_id);
  for (const section of page.sections || []) {
    if (section && section.type === "catalog_grid") {
      for (const item of section.items || []) if (item.offer_id) ids.add(item.offer_id);
    }
  }
  return [...ids];
}

// Resolve a document from an in-memory cache first (the loaded catalog for the current env), falling back to the
// source-env API. Returns null if it can't be found, so callers filter(Boolean).
export async function resolveOfferDoc(offerId, cache = []) {
  return cache.find((o) => o.offer_id === offerId)
    || apiRequest(`/offers/${encodeURIComponent(offerId)}`).then((b) => b.offer).catch(() => null);
}
export async function resolveProductDoc(productId, cache = []) {
  return cache.find((p) => p.product_id === productId)
    || apiRequest(`/products/${encodeURIComponent(productId)}`).then((b) => b.product).catch(() => null);
}
export async function resolvePageDoc(pageId, cache = []) {
  return cache.find((p) => p.page_id === pageId)
    || apiRequest(`/pages/${encodeURIComponent(pageId)}`).then((b) => b.page).catch(() => null);
}

// Every service an offer references, wherever the document keeps them: normalized opportunities, the
// legacy items[], or the funnel blocks. Services are deliberately NOT copied across modes -- they carry
// scheduling setup that the target mode must own -- so an offer that has one is not copied at all (see
// `copyRefusal`).
export function serviceIdsInOffer(offer) {
  const ids = [];
  const collect = (entries) => {
    for (const entry of entries || []) if (entry?.service_id) ids.push(String(entry.service_id));
  };
  collect(offer?.purchase_opportunities);
  collect(offer?.items);
  const funnel = offer?.funnel || {};
  collect(funnel.order_bumps);
  collect(funnel.upsells);
  collect(funnel.downsells);
  return ids;
}

// AN OFFER WITH A SERVICE IS NOT COPIED, AND NEITHER IS ANYTHING THAT CAME WITH IT.
//
// The copy carries products and cannot carry services. It used to go ahead anyway and say so in a note:
// the target mode then held an offer naming services that did not exist there. The server now refuses to
// store such an offer (domain/offer_compatibility.py), and a refusal that arrived there would arrive
// AFTER the products had been written. So the answer is given here, before the first request, and it is
// the whole copy that is refused: a page whose offer is missing is not a copy of the page.
//
// Returns null when the copy may go ahead, or what to tell the tenant. The words are the dialog's
// (components/shared/ConfirmDialog.vue, `acknowledge`); they live here so they can be tested.
// `subject` is what the tenant asked to copy: "offer" for a page's own offer, "site" for a whole Site.
export function copyRefusal(offerDocs, { subject = "offer" } = {}) {
  const blocked = (offerDocs || []).filter((offer) => serviceIdsInOffer(offer).length > 0);
  if (!blocked.length) return null;
  const names = blocked.map((offer) => offer.name || offer.slug || "Untitled offer");
  const several = blocked.length > 1;
  if (subject === "site") {
    return {
      title: "Unable to copy this Site",
      message: `${several ? `${blocked.length} of its offers contain` : "One of its offers contains"} services that `
        + "cannot currently be copied between Test and Live modes.",
      notice: "No products, services, offers, pages or Sites have been copied.",
      lists: [{ label: several ? "Offers with services" : "Offer with services", items: names }],
    };
  }
  return {
    title: several ? "Unable to copy these offers" : "Unable to copy this offer",
    message: `${several ? "These offers contain" : "This offer contains"} services that cannot currently be copied `
      + "between Test and Live modes.",
    notice: "No products, services or offers have been copied.",
    lists: several ? [{ label: "Offers with services", items: names }] : [],
  };
}

// What `copyCatalogToEnv` throws when it is asked to copy what `copyRefusal` refuses. A screen asks first
// and never gets here; this is what makes "nothing was copied" true of the function and not of its callers.
export class CopyRefused extends Error {
  constructor(refusal) {
    super(`${refusal.message} ${refusal.notice}`);
    this.name = "CopyRefused";
    this.refusal = refusal;
  }
}

// Resolve a page's full catalog dependency graph (its offers + their products). `hasServices` says the
// offer(s) reference services, which are NOT copied: the copy is refused (`copyRefusal`).
export async function resolvePageDeps(page, { offerCache = [], productCache = [] } = {}) {
  const offerDocs = (await Promise.all(offerIdsForPage(page).map((id) => resolveOfferDoc(id, offerCache)))).filter(Boolean);
  const productIds = new Set();
  let hasServices = false;
  for (const offer of offerDocs) {
    // EVERY opportunity, not just `items[]`. The offer document carries its order bumps, upsells and
    // downsells in `funnel.*` (or, normalized, in `purchase_opportunities`) -- reading `items` alone
    // resolved the landing product and nothing else, so a copy carried the offer's whole funnel
    // definition to the target mode while leaving every bump and upsell product behind. The copied offer
    // then referenced products that did not exist there, and the funnel was simply missing with no error
    // (found 2026-10-18 on a 5-product offer: 1 item, 2 bumps, 2 upsells).
    //
    // `offerEntries` is the same normalizer the offer card and the flow diagram read, so this cannot
    // drift from what the tenant was shown.
    // `offerEntries` collapses product_id and service_id into one `id`, so the service ids are collected
    // from the raw document and subtracted -- classifying by an id PREFIX would be a guess about a naming
    // convention, and the wrong guess here copies a service as if it were a product.
    const serviceIds = new Set(serviceIdsInOffer(offer));
    if (serviceIds.size) hasServices = true;
    for (const entry of offerEntries(offer)) {
      const id = String(entry?.id || "");
      if (id && !serviceIds.has(id)) productIds.add(id);
    }
  }
  const productDocs = (await Promise.all([...productIds].map((id) => resolveProductDoc(id, productCache)))).filter(Boolean);
  const collectionIds = collectionIdsForPage(page);
  const couponIds = couponIdsForOffers(offerDocs);
  return { offerDocs, productDocs, hasServices, collectionIds, couponIds,
           hasCollections: collectionIds.length > 0 };
}

// Write a catalog (products then offers) to the target env — the shared bottom-up prefix of every copy.
// Refuses BEFORE its first request when any offer cannot be copied whole. `request` is the API call; a test
// passes its own to count what was sent.
export async function copyCatalogToEnv(productDocs, offerDocs, env, { request = apiRequest } = {}) {
  const refusal = copyRefusal(offerDocs);
  if (refusal) throw new CopyRefused(refusal);
  for (const product of productDocs) {
    await request("/products", { method: "POST", body: productForTarget(product, env), mode: env });
  }
  for (const offer of offerDocs) {
    await request("/offers", { method: "POST", body: offerForTarget(offer, env), mode: env });
  }
}
