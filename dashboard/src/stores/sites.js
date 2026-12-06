import { defineStore } from "pinia";
import { apiRequest, getStripeMode, getTenantId } from "../api/client";
import { isE164, normalizeE164 } from "../utils/phone";

const SITE_SCHEMA_VERSION = "2026-07-20";

function slugify(value) {
  const slug = String(value || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  return slug || "site";
}

// Exported because the Sites editor hand-rolled its own copy of this and got `null` wrong: `typeof null`
// is `"object"`, so `Object.keys(null)` threw and the Save button died before it made a request. One
// predicate, in one place (found 2026-11-06).
export function pruneEmpty(object) {
  return Object.fromEntries(
    Object.entries(object).filter(([, v]) => v !== undefined && v !== null && v !== "" && !(typeof v === "object" && !Array.isArray(v) && !Object.keys(v).length)),
  );
}

// Consolidate the tenant's business identity (from the Profile "business" block) into a Site Organization.
export function organizationFromBusiness(business = {}) {
  const address = business.address || {};
  // Only carry a valid E.164 phone into the derived Organization — a legacy malformed number must not block
  // the default-Site creation (the API validates the telephone strictly). Directly-entered phones are
  // validated in the form instead.
  return pruneEmpty({
    name: business.name || "",
    // Brands come WITH the business identity (plans/SITE_AS_BUSINESS_IDENTITY.md P3b). A tenant whose
    // first Site is derived from their profile keeps the brand list they already built; without this they
    // would open the brand picker on a new Site and find it empty.
    brands: Array.isArray(business.brands) ? business.brands.filter(Boolean) : [],
    sources: business.sources && typeof business.sources === "object" ? { ...business.sources } : {},
    // NOT defaulted. This field gates every local-SEO signal, and a tenant with premises who never
    // touched it silently got none of them (found 2026-11-10 on a real local business).
    entity_type: "",
    telephone: isE164(business.phone) ? normalizeE164(business.phone) : "",
    email: business.email || "",
    address: pruneEmpty({
      street: address.street || "", locality: address.locality || "", region: address.region || "",
      postal_code: address.postal_code || "", country: address.country || "US",
    }),
  });
}

// Build a default Site from the tenant's existing pages + business identity (the incremental backfill).
// Requires >=1 page (the schema needs a non-empty route map). Slug = each page's route.slug; a lone page
// becomes the "/" root. The backend fills the platform hostname from the configured hosting domain.
// A DNS-safe slug suggestion for a tenant's store subdomain, seeded from the business name.
export function suggestSubdomain(business = {}) {
  return slugify(business.name || business.brand || "");
}

/**
 * The brand names one Site's business owns.
 *
 * Brands belong to the business that owns them (P3b), so a Quill page must not be able to show
 * "Poliaxis Nutrition". Where a surface knows WHICH Site it is authoring for — the page builder does,
 * through its Site step — it asks with that Site and gets exactly that business's brands.
 */
export function siteBrands(site) {
  const brands = (site || {}).organization?.brands;
  return Array.isArray(brands) ? brands.filter(Boolean) : [];
}

// The address a Site is reached at: its verified custom domain, else its platform hostname. Shared by the Sites
// screen and Media Poster's "put this link in your bio" step, so the two can never disagree.
export function siteStoreUrl(site) {
  const h = site?.hosting || {};
  const host = (h.custom_domain && h.verification?.verified) ? h.custom_domain : h.platform_hostname;
  return host ? `https://${host}/` : "";
}

// A route-map label is capped at 80 (domain/sites.py SITE_PAGE_LABEL_MAX) and is derived from the page name,
// which can run longer. Cut at a word with an ellipsis, as the server does, so the request is not refused.
export const SITE_PAGE_LABEL_MAX = 80;
export function pageLabel(text) {
  const label = String(text || "").split(/\s+/).filter(Boolean).join(" ");
  if (label.length <= SITE_PAGE_LABEL_MAX) return label;
  let cut = label.slice(0, SITE_PAGE_LABEL_MAX - 1);
  if (cut.includes(" ")) cut = cut.slice(0, cut.lastIndexOf(" "));
  return cut.replace(/[\s\-+,;:]+$/, "") + "\u2026";
}

export function buildDefaultSite(pages, business = {}, subdomain = "") {
  const list = (pages || []).filter((p) => p && p.page_id);
  const map = {};
  const used = new Set();
  list.forEach((page, index) => {
    let slug = list.length === 1 ? "/" : "/" + slugify(page.route?.slug || page.name || page.page_id);
    while (used.has(slug)) slug = `${slug === "/" ? "/home" : slug}-${index}`;
    used.add(slug);
    map[slug] = pruneEmpty({
      page_id: page.page_id,
      page_type: "landing",
      label: pageLabel(page.name),
      enabled: page.status === "published",
    });
  });
  const chosen = slugify(subdomain || business.name || "site");
  return {
    schema_version: SITE_SCHEMA_VERSION,
    document_type: "site",
    tenant_id: getTenantId(),
    environment: getStripeMode(),
    name: business.name || "My Site",
    status: "active",
    hosting: { type: "platform", platform_subdomain: chosen },
    organization: organizationFromBusiness(business),
    // No `reasons`: the server owns eligibility and recomputes it on every save. The client used to seed
    // `["no_custom_domain"]` here and nothing ever updated it, so a Site that later connected a domain
    // kept storing the reason it had been blocked months earlier, next to a verdict that said otherwise.
    indexing: { eligibility: "blocked" },
    pages: map,
  };
}

export const useSitesStore = defineStore("sites", {
  state: () => ({
    sites: [],
    loading: false,
    loaded: false,
    saving: false,
    error: "",
    message: "",
    hostingDomain: "jbay.uk",  // this environment's free-tier Site domain; overwritten from the API (jbay.be in test)
    // The link-in-bio apex, from the API -- empty until the environment has one, and never hardcoded here
    // because it differs per environment (jbay.page / test.jbay.page).
    creatorDomain: "",
    // ...and whether it RESOLVES yet. Separate from having an apex: a handle is claimable before the domain
    // goes live (otherwise every tenant in the meantime gets one derived from their store label), but only a
    // serving domain may be shown as a page's public address.
    creatorServing: false,
    // The Site cap, as the server resolved it (plans/SITE_AS_BUSINESS_IDENTITY.md §P5). `unlimited: true`
    // until the first load answers, so a screen that has not asked yet never claims the tenant is full.
    siteCap: { allowance: null, used: 0, remaining: null, unlimited: true, source: "" },
  }),
  getters: {
    hasSites: (state) => state.sites.length > 0,
  },
  actions: {
    // Drop cached sites + hosting domain so the next load re-fetches — called on an environment/tenant switch,
    // otherwise the `loaded` guard keeps the previous env's sites AND its hosting domain (.jbay.uk vs .jbay.be).
    reset() {
      this.sites = [];
      this.loaded = false;
      this.hostingDomain = "jbay.uk";
      this.error = "";
      this.message = "";
    },
    async ensureLoaded() {
      if (!this.loaded && !this.loading) await this.load();
    },
    async load() {
      this.loading = true;
      this.error = "";
      try {
        const body = await apiRequest("/sites");
        this.sites = Array.isArray(body.sites) ? body.sites : [];
        if (body.hosting_domain) this.hostingDomain = body.hosting_domain;
        this.creatorDomain = body.creator_domain || "";
        this.creatorServing = !!body.creator_serving;
        if (body.site_cap) this.siteCap = body.site_cap;
        this.loaded = true;
      } catch (error) {
        this.error = error.message || "Failed to load sites.";
      } finally {
        this.loading = false;
      }
    },
    async save(site) {
      this.saving = true;
      this.error = "";
      try {
        const body = await apiRequest("/sites", { method: "POST", body: site });
        const saved = body.site || site;
        const index = this.sites.findIndex((s) => s.site_id === saved.site_id);
        if (index >= 0) this.sites.splice(index, 1, saved);
        else this.sites.push(saved);
        this.loaded = true;
        this.message = `${saved.name || "Site"} was saved.`;
        return saved;
      } catch (error) {
        this.error = error.message || "Failed to save site.";
        throw error;
      } finally {
        this.saving = false;
      }
    },
    async createDefault(pages, business, subdomain = "") {
      return this.save(buildDefaultSite(pages, business, subdomain));
    },
    // Live availability check for a desired subdomain. Returns { normalized, available, reason, suggestions, hostname }.
    async checkSubdomain(name, siteId = "") {
      const query = new URLSearchParams({ name: String(name || "") });
      if (siteId) query.set("site_id", siteId);
      return apiRequest(`/sites/subdomain?${query.toString()}`);
    },
    _replace(site) {
      const index = this.sites.findIndex((s) => s.site_id === site.site_id);
      if (index >= 0) this.sites.splice(index, 1, site);
      else this.sites.push(site);
      return site;
    },
    async connectDomain(siteId, domain, homepagePageId = "") {
      const body = { domain };
      if (homepagePageId) body.homepage_page_id = homepagePageId;
      const res = await apiRequest(`/sites/${encodeURIComponent(siteId)}/domain`, { method: "POST", body });
      return this._replace(res.site);
    },
    async checkDomain(siteId) {
      const res = await apiRequest(`/sites/${encodeURIComponent(siteId)}/domain/check`, { method: "POST" });
      return { site: this._replace(res.site), status: res.status, hint: res.hint, diagnostics: res.diagnostics || [] };
    },
    // Managed DNS (plans/MANAGED_DNS.md). Three calls for three moments; the zone is keyed by DOMAIN
    // rather than by Site, because it outlives any one Site's claim on that hostname.
    // `repair` copies the mail records live DNS serves into the zone we hold. It is the only thing that
    // can clear a blocked review, because Cloudflare's import scan runs once and never re-runs.
    // ONE endpoint, three intents. Without `import` it only READS live DNS and creates nothing, which
    // is what the "Read my DNS records" button does; `repair` and `confirm` act on a zone that already
    // exists. Kept as one action because it is one resource -- splitting it into three near-identical
    // wrappers would hide that they all POST to the same place.
    async startManagedDns(siteId, domain, opts = {}) {
      const body = { domain };
      if (opts.repair) body.repair = true;
      if (opts.confirm) body.confirm = true;
      if (opts.import) body.import = true;
      return apiRequest(`/sites/${encodeURIComponent(siteId)}/managed-dns`, { method: "POST", body });
    },
    // `domain` is optional on purpose: the panel asks WITHOUT one when it is reconstituting its state
    // on load, because not knowing the domain is exactly the situation a returning tenant is in.
    async managedDnsStatus(siteId, domain = "") {
      const query = domain ? `?domain=${encodeURIComponent(domain)}` : "";
      return apiRequest(`/sites/${encodeURIComponent(siteId)}/managed-dns${query}`);
    },
    async stopManagedDns(siteId, domain) {
      return apiRequest(
        `/sites/${encodeURIComponent(siteId)}/managed-dns?domain=${encodeURIComponent(domain)}`,
        { method: "DELETE" });
    },
    // Per-Site Reply-To (plans/SITE_AS_BUSINESS_IDENTITY.md P3). The start call does NOT touch the
    // stored address — pending is not verified — so there is nothing to replace in the list yet.
    async startBusinessEmail(siteId, email) {
      return apiRequest(`/sites/${encodeURIComponent(siteId)}/business-email/start`, {
        method: "POST", body: { email },
      });
    },
    async confirmBusinessEmail(siteId, code) {
      const res = await apiRequest(`/sites/${encodeURIComponent(siteId)}/business-email/confirm`, {
        method: "POST", body: { code },
      });
      return { email: res.email, site: this._replace(res.site) };
    },
    /**
     * Add a brand to a Site's business, from wherever the tenant happens to be standing.
     *
     * One action, two entry points (the wizard's Site step and the builder's brand picker), because a
     * brand added in either place is the same fact about the same business — two code paths would be two
     * chances for one of them to write somewhere else.
     *
     * Idempotent, and a no-op for a name the Site already owns.
     */
    async addBrand(siteId, brand) {
      const name = String(brand || "").trim();
      const site = this.sites.find((s) => s.site_id === siteId);
      if (!name || !site) return null;
      const existing = siteBrands(site);
      if (existing.some((b) => b.toLowerCase() === name.toLowerCase())) return site;
      return this.save({
        ...site,
        organization: { ...(site.organization || {}), brands: [...existing, name] },
      });
    },
    async checkSocialLinks(siteId) {
      const res = await apiRequest(`/sites/${encodeURIComponent(siteId)}/social/check`, { method: "POST" });
      return { site: this._replace(res.site), checked: res.checked || 0, backlinkHost: res.backlink_host || "" };
    },
    async disconnectDomain(siteId) {
      const res = await apiRequest(`/sites/${encodeURIComponent(siteId)}/domain`, { method: "DELETE" });
      return this._replace(res.site);
    },
    async setHomepage(siteId, pageId, tenantId = "") {
      const res = await apiRequest(`/sites/${encodeURIComponent(siteId)}/homepage`, {
        method: "POST",
        body: { tenant_id: tenantId || getTenantId(), page_id: pageId },
      });
      return this._replace(res.site);
    },
    async detachPage(siteId, pageId, tenantId = "") {
      const query = new URLSearchParams({ tenant_id: tenantId || getTenantId(), page_id: pageId });
      const res = await apiRequest(`/sites/${encodeURIComponent(siteId)}/pages?${query.toString()}`, { method: "DELETE" });
      return this._replace(res.site);
    },
    async attachPage(siteId, { pageId, slug, pageType, category, label } = {}, tenantId = "") {
      const body = { tenant_id: tenantId || getTenantId(), page_id: pageId, slug };
      if (pageType) body.page_type = pageType;
      if (category) body.category = category;
      if (label) body.label = pageLabel(label);
      const res = await apiRequest(`/sites/${encodeURIComponent(siteId)}/pages`, { method: "POST", body });
      return this._replace(res.site);
    },
    async setStatus(site, status) {
      const body = await apiRequest(`/sites/${encodeURIComponent(site.site_id)}/status`, {
        method: "PATCH",
        body: { tenant_id: site.tenant_id || getTenantId(), status },
      });
      const saved = body.site || { ...site, status };
      const index = this.sites.findIndex((s) => s.site_id === saved.site_id);
      if (index >= 0) this.sites.splice(index, 1, saved);
      return saved;
    },
  },
});
