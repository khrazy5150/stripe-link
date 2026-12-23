<template>
  <section class="page">
    <header class="page-header">
      <div>
        <h1>Sites</h1>
        <p>Your public website — the domain, identity, and SEO that every landing page inherits.</p>
        <!-- SAID BEFORE IT BITES. §P5 shipped the cap's enforcement without this, which left a tenant to
             meet their own plan limit as a 403 on a button that looked like it should work. -->
        <p v-if="capLabel" class="site-cap-line" :class="{ 'is-full': capIsFull }">{{ capLabel }}</p>
      </div>
      <div class="button-row">
        <button
          v-if="store.sites.length && !creating"
          class="primary-action"
          type="button"
          :disabled="capIsFull"
          :title="capIsFull ? capFullReason : ''"
          @click="startCreate"
        >Add New Site</button>
        <button class="secondary-action" type="button" :disabled="store.loading" @click="reload">
          {{ store.loading ? "Loading..." : "Reload" }}
        </button>
      </div>
    </header>

    <div v-if="store.error" class="keys-status-banner error">{{ store.error }}</div>
    <div v-else-if="store.message" class="keys-status-banner">{{ store.message }}</div>

    <div v-if="creating || (store.loaded && !store.sites.length)" class="dashboard-card">
      <div class="dashboard-card-body">
        <h2>{{ store.sites.length ? "Add a new Site" : "Create your Site" }}</h2>
        <p class="field-note">
          A Site is a public website — it owns a hostname and business identity, and the landing pages you choose
          live under it. The identity is seeded from your Profile → Business details. It starts on a free
          <strong>{{ hostingDomainHint }}</strong> address and stays private to search engines until you connect
          a custom domain. A landing page belongs to one Site at a time.
        </p>
        <label class="offer-field">
          <span>Site name</span>
          <input :value="createName" type="text" placeholder="My Shop" autocapitalize="words"
                 @input="applyTitleCaseInput((value) => { createName = value; }, $event)" />
        </label>
        <StoreAddressField
          v-model="createSubdomain"
          v-model:available="createAvailable"
          v-model:normalized="createNormalized"
          :name="createName"
          :hosting-domain="hostingDomainHint"
          label="Choose your store address"
          placeholder="axel-mart"
        />
        <small class="field-note store-address-note">This address is permanent and unique to you — pick it deliberately. You can add a custom domain later.</small>
        <div class="offer-field">
          <span>Pages to include</span>
          <ul v-if="pages.length" class="site-page-list">
            <li v-for="p in pages" :key="p.page_id">
              <label class="checkbox-row" :class="{ 'is-disabled': !!claimedBy(p.page_id) }">
                <input type="checkbox" :value="p.page_id" v-model="createPageIds" :disabled="!!claimedBy(p.page_id)" />
                {{ p.name || p.page_id }}
                <em v-if="claimedBy(p.page_id)">— on {{ claimedBy(p.page_id) }}</em>
              </label>
            </li>
          </ul>
          <p v-else class="field-note">You don't have any landing pages yet — that's fine. Create the Site now and add pages to it later.</p>
          <small class="field-note">Pick which pages this Site serves. A page already on another Site is locked — remove it there first to move it here.</small>
        </div>
        <p v-if="formError" class="field-error">{{ formError }}</p>
        <div class="button-row">
          <button v-if="store.sites.length" class="secondary-action" type="button" @click="cancelCreate">Cancel</button>
          <button class="primary-action" type="button" :disabled="!canCreate" @click="createSite">
            {{ store.saving ? "Creating..." : (store.sites.length ? "Create Site" : "Create my Site") }}
          </button>
        </div>
      </div>
    </div>

    <div v-for="site in store.sites" :key="site.site_id" class="dashboard-card">
      <header class="dashboard-card-header">
        <h2>{{ site.name }}</h2>
        <div class="button-row">
          <!-- `over_cap` is the SERVER's verdict, carried on each Site, so the badge and the 403 can
               never disagree about which Site is paused. -->
          <span v-if="site.over_cap" class="product-status archived" :title="capFullReason">Paused — over plan</span>
          <span class="product-status" :class="indexClass(site)">{{ indexLabel(site) }}</span>
          <a v-if="siteStoreUrl(site)" class="secondary-action" :href="siteStoreUrl(site)" target="_blank" rel="noopener noreferrer">Visit store ↗</a>
          <button class="secondary-action" type="button" :disabled="copyBusy" @click="copySiteToEnvironment(site)">
            {{ copyBusy ? "Preparing…" : `Copy to ${targetEnvLabel}` }}
          </button>
          <button class="secondary-action" type="button" @click="openEdit(site)">Edit</button>
        </div>
      </header>
      <div class="dashboard-card-body">
        <dl class="product-details-grid">
          <div><dt>Canonical hostname</dt><dd class="font-mono"><a v-if="siteStoreUrl(site)" :href="siteStoreUrl(site)" target="_blank" rel="noopener noreferrer">{{ canonicalHost(site) }}</a><template v-else>{{ canonicalHost(site) }}</template></dd></div>
          <div><dt>Platform host</dt><dd class="font-mono">{{ site.hosting?.platform_hostname }}</dd></div>
          <div><dt>Custom domain</dt><dd>{{ customDomainLabel(site) }}</dd></div>
          <div><dt>Organization</dt><dd>{{ site.organization?.name || "—" }}</dd></div>
          <div><dt>Pages</dt><dd>{{ Object.keys(site.pages || {}).length }}</dd></div>
          <div><dt>Status</dt><dd>{{ site.status }}</dd></div>
        </dl>
        <!-- SOFT-lock, and the wording has to carry that: the shop is still open. A tenant who reads
             "paused" and assumes their storefront is down would act on an emergency that is not
             happening (plans/SITE_AS_BUSINESS_IDENTITY.md §P5). -->
        <p v-if="site.over_cap" class="field-error">
          This Site is over your plan's limit. Its published pages keep serving normally — editing and
          publishing are paused. Archive a Site you are not using, or upgrade, to bring it back.
        </p>
        <p class="field-note">{{ indexReason(site) }}</p>
      </div>
    </div>

    <div v-if="editing" class="modal-backdrop" @click.self="editing = null">
      <section class="modal-card" role="dialog" aria-modal="true">
        <header class="modal-card-header">
          <h2>Edit Site</h2>
          <button type="button" class="modal-close" aria-label="Close" @click="editing = null">×</button>
        </header>
        <div class="product-create-body">
          <div v-if="formError" class="keys-status-banner error">{{ formError }}</div>
          <label class="offer-field">
            <span>Site Name</span>
            <input :value="form.name" type="text" placeholder="My Store"
                   @input="applyTitleCaseInput((value) => { form.name = value; }, $event)" />
          </label>
          <label class="offer-field">
            <!-- "Store name", not "subdomain": the tenant is naming their store, and the suffix beside the
                 box already shows it is an address. -->
            <span>Store name</span>
            <div class="subdomain-input">
              <input
                v-model.trim="form.subdomain"
                type="text"
                placeholder="axel-mart"
                autocapitalize="off"
                autocorrect="off"
                spellcheck="false"
                @input="editCheck.check(form.subdomain, editing.site_id)"
              />
              <span class="subdomain-suffix">.{{ hostingDomainHint }}</span>
            </div>
            <small :class="availabilityClass(editCheck.state)">{{ availabilityText(editCheck.state) }}</small>
            <div v-if="editCheck.state.suggestions.length" class="subdomain-suggestions">
              <span class="field-note">Try:</span>
              <button v-for="s in editCheck.state.suggestions" :key="s" type="button" class="subdomain-chip" @click="pickEdit(s)">{{ s }}</button>
            </div>
            <small class="field-note">Changing this claims a new address; your old one stays reserved to you and redirects here, so existing links keep working. Not indexed by search engines.</small>
          </label>

          <!-- The link-in-bio handle. Shown only where that serving is configured, and separate from the store
               address on purpose: a good store address is often a poor handle, and nobody should have to move
               their shop to fix their bio link. Same namespace, though — so a handle and an address can never
               belong to two different tenants. The wizard asks for this on the Social Page path; this is where
               it is CHANGED (author, 2026-09-17). -->
          <StoreAddressField
            v-if="store.creatorDomain"
            v-model="form.creatorUsername"
            v-model:available="creatorAvailable"
            v-model:normalized="creatorNormalized"
            :site-id="editing.site_id"
            :hosting-domain="store.creatorDomain"
            :autofill="false"
            prefix
            label="Link-in-bio username"
            placeholder="yourname"
          />
          <!-- Said BEFORE the change, not at the point of refusal: a cap you discover by being refused reads
               as a bug. Names are never released to anyone else, so an uncapped rename is an uncapped private
               hoard of good short names. -->
          <small v-if="store.creatorDomain" class="field-note">
            <template v-if="usernameChangesLeft > 0">
              Changing this retires your current username — anyone with the old link will see a page-not-found,
              and the old name stays reserved to you. {{ usernameChangesLeft }}
              {{ usernameChangesLeft === 1 ? "change" : "changes" }} left.
            </template>
            <template v-else>
              You've used all your username changes for this Site.
            </template>
          </small>

          <fieldset class="product-identifiers">
            <legend>Business identity (Organization)</legend>
            <p class="field-note">The single source of truth for your business's structured data — every page's Organization, seller, and local-business markup derives from here.</p>
            <div class="offer-two-column">
              <label class="offer-field"><span>Business name</span><input v-model.trim="form.org.name" type="text" placeholder="Axel Mart" /></label>
              <label class="offer-field"><span>Legal name</span><input v-model.trim="form.org.legal_name" type="text" placeholder="Axel Mart LLC" /></label>
            </div>
            <div class="offer-two-column">
              <label class="offer-field">
                <span>Business type</span>
                <select v-model="form.org.entity_type">
                  <!-- No default. This one field decides whether the Site is a LOCAL business at all,
                       and every local-SEO signal is gated on it -- so a tenant who never touched it got
                       no locality in image alt, no NAP figcaption, and an @type saying they do not have
                       premises. Nothing said so; the only symptom was not ranking. -->
                  <option value="">Select one…</option>
                  <option v-for="t in entityTypes" :key="t" :value="t">{{ t }}</option>
                </select>
                <small v-if="localTypeMismatch" class="field-hint warning">
                  This Site has a street address{{ form.org.telephone ? " and a phone number" : "" }},
                  but its type says it has no premises. Customers who come to you won't see local
                  signals, and your structured data won't say you're a local business.
                </small>
              </label>
              <label class="offer-field" v-if="specificTypes.length">
                <span>Specific type <small class="field-note">(sharper local SEO)</small></span>
                <select v-model="form.org.business_type">
                  <option value="">General ({{ form.org.entity_type }})</option>
                  <option v-for="t in specificTypes" :key="t" :value="t">{{ t }}</option>
                </select>
              </label>
            </div>
            <!-- Brands belong to the business that owns them (plans/SITE_AS_BUSINESS_IDENTITY.md P3b), so
                 they are managed HERE rather than once for the whole account. Same markup as the Profile
                 screen's list, so a tenant meets the same control in both places during the migration. -->
            <div class="offer-field">
              <span>Brand name(s)</span>
              <small>Optional. An offer on this site can display one of these; otherwise it falls back to the business name, then the product name.</small>
              <div v-for="(brand, index) in form.org.brands" :key="index" class="brand-row">
                <input v-model.trim="form.org.brands[index]" type="text" placeholder="e.g. Luxe Wellness" />
                <button type="button" class="secondary-action compact" @click="removeOrgBrand(index)">Remove</button>
              </div>
              <button type="button" class="secondary-action compact" @click="addOrgBrand">+ Add brand</button>
            </div>
            <!-- THIS business's working day (plans/SHIPPING_PER_SITE.md §S1). Both inherit the account's
                 when left on "Use account setting", and the option says so rather than showing a blank —
                 an override UI that hides inheritance produces a tenant who thinks they changed one
                 warehouse's hours and changed none. -->
            <div class="offer-two-column">
              <label class="offer-field">
                <span>Timezone</span>
                <select v-model="form.org.timezone">
                  <option value="">Use account setting{{ accountTimezoneLabel }}</option>
                  <option v-for="zone in timezoneChoices" :key="zone" :value="zone">{{ zoneLabel(zone) }}</option>
                </select>
                <small class="field-note">This business's working day — it decides when its shipping cutoff falls.</small>
              </label>
              <label class="offer-field">
                <span>Orders after this ship the next business day</span>
                <select v-model="form.org.shipping_cutoff_hour">
                  <option value="">Use account setting</option>
                  <option v-for="hour in 24" :key="hour - 1" :value="String(hour - 1)">{{ hourLabel(hour - 1) }}</option>
                </select>
                <small class="field-note">A buffer, not a rule. It only changes the arrival date shown to this site's buyers.</small>
              </label>
            </div>
            <label class="offer-field"><span>Description</span><textarea v-model.trim="form.org.description" rows="2" /></label>
            <div class="offer-two-column">
              <label class="offer-field">
                <span>Phone</span>
                <PhoneInput v-model="form.org.telephone" />
                <small v-if="orgPhoneError" class="field-error">{{ orgPhoneError }}</small>
              </label>
              <div class="offer-field">
                <span>Email</span>
                <div class="business-email-row">
                  <input v-model.trim="form.org.email" type="email" :disabled="emailVerify.step === 'code'" />
                  <span v-if="siteEmailVerified" class="business-email-badge verified">Verified</span>
                  <button
                    v-else-if="emailVerify.step !== 'code'"
                    class="secondary-action compact"
                    type="button"
                    :disabled="!form.org.email || emailVerify.busy"
                    @click="startSiteEmailVerification"
                  >{{ emailVerify.busy ? "Checking..." : "Verify" }}</button>
                </div>

                <!-- The code step replaces the field rather than sitting beside it: there is one thing to
                     do here, and splitting attention between an address box and a code box is how people
                     paste the wrong one. Mirrors the tenant-level flow on the Profile screen. -->
                <div v-if="emailVerify.step === 'code'" class="business-email-code">
                  <label class="offer-field">
                    <span>Enter the 6-digit code we emailed to {{ emailVerify.pending }}</span>
                    <input v-model.trim="emailVerify.code" type="text" inputmode="numeric" maxlength="6" placeholder="123456" />
                  </label>
                  <div class="business-email-actions">
                    <button class="secondary-action compact" type="button" @click="cancelSiteEmailVerification">Cancel</button>
                    <button class="primary-action compact" type="button" :disabled="emailVerify.code.length !== 6 || emailVerify.busy" @click="confirmSiteEmailVerification">
                      {{ emailVerify.busy ? "Checking..." : "Confirm" }}
                    </button>
                  </div>
                  <small class="field-note">The code expires in 5 minutes.</small>
                </div>

                <small v-if="emailVerify.error" class="field-error">{{ emailVerify.error }}</small>
                <small v-else-if="emailVerify.catchAll" class="field-note">
                  That domain accepts mail to any address, so we could not confirm this specific mailbox — the code will.
                </small>
                <small v-else-if="siteEmailVerified">Customer replies to this site's emails go here.</small>
                <!-- Said plainly, because the consequence is invisible otherwise: a tenant who publishes a
                     second business and never verifies its address keeps receiving its replies at the
                     first one, and nothing on the page would have told them. -->
                <small v-else>Unverified. Until you verify it, replies to this site's emails go to your account email instead. It is still the public contact in your structured data.</small>
              </div>
            </div>
            <label class="offer-field"><span>Street</span><input v-model.trim="form.org.address.street" type="text" placeholder="1493 Osage St" /></label>
            <div class="offer-two-column">
              <label class="offer-field"><span>City</span><input v-model.trim="form.org.address.locality" type="text" /></label>
              <label class="offer-field"><span>Region</span><input v-model.trim="form.org.address.region" type="text" /></label>
            </div>
            <div class="offer-two-column">
              <label class="offer-field"><span>Postal code</span><input v-model.trim="form.org.address.postal_code" type="text" /></label>
              <label class="offer-field"><span>Country</span><input v-model.trim="form.org.address.country" type="text" placeholder="US" /></label>
            </div>
            <div class="offer-field">
              <span>Social profiles</span>
              <div v-for="(row, i) in form.org.same_as" :key="i" class="social-row">
                <input
                  v-model.trim="row.url"
                  type="url"
                  class="social-url"
                  placeholder="https://instagram.com/yourname"
                  @blur="onSocialUrlChange(row)"
                />
                <span class="social-status" :class="socialStatus(row).tone">{{ socialStatus(row).label }}</span>
                <button type="button" class="link-danger-btn hours-remove" @click="removeSocialRow(i)">Remove</button>
              </div>
              <p v-if="socialHostError" class="social-error">{{ socialHostError }}</p>
              <div class="button-row">
                <button
                  type="button"
                  class="secondary-action compact"
                  :disabled="form.org.same_as.length >= SAME_AS_MAX"
                  @click="addSocialRow"
                >+ Add profile</button>
                <button
                  type="button"
                  class="secondary-action compact"
                  :disabled="socialBusy || !anyCheckableSocial"
                  @click="checkSocialLinks"
                >{{ socialBusy ? "Checking…" : "Check links now" }}</button>
              </div>
              <p v-if="socialCheckNote" class="field-note">{{ socialCheckNote }}</p>
              <small class="field-note">
                Up to {{ SAME_AS_MAX }} profiles. These tell search engines which accounts are yours, so we confirm
                each one before making that claim — add a link back to this site on the profile, then use
                <em>Check links now</em>.
              </small>
              <small class="field-note">
                <strong>Networks we accept:</strong> {{ acceptedNetworks }}.
              </small>
              <small class="field-note">
                {{ unconfirmableNetworks }} can be listed and are shown to visitors, but cannot be confirmed
                automatically — so they are left out of the search-engine claim.
              </small>
            </div>
          </fieldset>

          <fieldset class="product-identifiers">
            <legend>Local business (Google &amp; local SEO)</legend>
            <p class="field-note">For service/local businesses: hours, map location, and your Google listing power the LocalBusiness structured data and a “View on Google” link. All optional.</p>
            <label class="offer-field"><span>Google Business Profile URL</span><input v-model.trim="form.org.gbp_url" type="url" placeholder="https://maps.google.com/… or https://g.page/…" /></label>
            <label class="offer-field">
              <span>Post-purchase review invites go to</span>
              <select v-model="form.org.review_destination">
                <option value="">Auto — {{ derivedDestinationLabel }} (based on business type)</option>
                <option value="junior_bay">Junior Bay — on-page reviews (product star snippets)</option>
                <option value="google">Google — your Maps/local listing</option>
              </select>
              <small class="field-note">Each buyer gets one review link. Product stores default to Junior Bay (earns on-page star snippets); service/local businesses default to Google (their stars live on Maps). Google needs the Place ID above, or it falls back to Junior Bay.</small>
            </label>
            <div class="offer-two-column">
              <label class="offer-field"><span>Google place ID</span><input v-model.trim="form.org.place_id" type="text" placeholder="ChIJ…" /></label>
              <div></div>
            </div>
            <div class="button-row">
              <button
                type="button"
                class="secondary-action compact"
                :disabled="geoBusy || !canCalculateGeo"
                @click="calculateGeo"
              >{{ geoBusy ? "Looking up…" : "Calculate from address" }}</button>
            </div>
            <div class="offer-two-column">
              <label class="offer-field"><span>Latitude</span><input v-model.trim="form.org.geo.latitude" type="number" step="any" placeholder="39.7392" /></label>
              <label class="offer-field"><span>Longitude</span><input v-model.trim="form.org.geo.longitude" type="number" step="any" placeholder="-104.9903" /></label>
            </div>
            <p v-if="geoNote" class="field-note" :class="{ 'geo-error': geoFailed }">{{ geoNote }}</p>
            <small v-else class="field-note">
              Used for your map listing and, if you switch on Sabbath Mode, to work out sundown at this
              shop. Fill in the address above, then press Calculate — check the place it names before
              you save.
            </small>
            <div class="offer-field">
              <span>Opening hours</span>
              <div v-for="(row, i) in form.org.opening_hours" :key="i" class="hours-row">
                <div class="hours-days">
                  <button
                    v-for="[day, short] in WEEK_DAYS"
                    :key="day"
                    type="button"
                    class="day-chip"
                    :class="{ on: row.days.includes(day) }"
                    @click="toggleHoursDay(row, day)"
                  >{{ short }}</button>
                </div>
                <input v-model="row.opens" type="time" class="hours-time" />
                <span class="hours-dash">–</span>
                <input v-model="row.closes" type="time" class="hours-time" />
                <button type="button" class="link-danger-btn hours-remove" @click="removeHoursRow(i)">Remove</button>
              </div>
              <button type="button" class="secondary-action compact" @click="addHoursRow">+ Add hours</button>
              <small class="field-note">Group days that share the same hours (e.g. Mon–Fri 9:00–17:00, then a separate Sat row).</small>
            </div>
          </fieldset>

          <fieldset class="product-identifiers">
            <legend>Search visibility</legend>
            <label class="builder-toggle"><input v-model="form.seo_enabled" type="checkbox" /><span>Let search engines find this site</span></label>
            <p class="field-note">
              When off, every page tells search engines <strong>noindex</strong> and the storefront header switches to its plain form (no breadcrumb, centered brand) — a visible cue that SEO is off. Navigation stays. Applies once your custom domain is verified; on the free {{ hostingDomainHint }} address a Site is never indexed regardless.
            </p>
          </fieldset>

          <fieldset class="product-identifiers">
            <legend>Search engine verification</legend>
            <p class="field-note">Verify your Site in Google/Bing Search Console so you can submit sitemaps. Paste the token from each provider's "HTML tag" verification method (just the content value).</p>
            <label class="offer-field"><span>Google verification token</span><input v-model.trim="form.seo.google_site_verification" type="text" placeholder="google-site-verification content…" /></label>
            <label class="offer-field"><span>Bing verification token</span><input v-model.trim="form.seo.bing_site_verification" type="text" placeholder="msvalidate.01 content…" /></label>
            <label class="offer-field">
              <span>Pinterest verification token</span>
              <input v-model.trim="form.seo.pinterest_site_verification" type="text" placeholder="p:domain_verify content…" />
              <small class="field-note">From Pinterest → Settings → Claimed accounts → Websites → Claim → “Add HTML tag”. Paste only the content value.</small>
            </label>
          </fieldset>

          <fieldset class="product-identifiers">
            <legend>Custom domain</legend>
            <p v-if="!customDomainsEnabled" class="field-note">
              Custom domains connect on your <strong>Live</strong> Site only. A sandbox Site is for testing, and
              pointing a real domain at it would show test pages as your real business — something search engines
              cannot tell apart, and a reputation that is hard to win back. Switch to Live to connect your domain.
            </p>
            <template v-else>
            <p class="field-note">Connect your own domain to serve this Site's homepage and become eligible for search indexing. On the free {{ hostingDomainHint }} address a Site is never indexed.</p>
            <div v-if="domainError" class="keys-status-banner error">{{ domainError }}</div>

            <template v-if="!editing.hosting?.custom_domain">
              <label class="offer-field">
                <span>Your domain</span>
                <input v-model.trim="domainForm.domain" type="text" placeholder="shop.yourbrand.com" autocapitalize="off" spellcheck="false" />
              </label>
              <!-- Said BEFORE connecting. After it, a Cloudflare hostname exists and the tenant is working
                   through records that can never verify -- which is exactly how coderbay.net went. -->
              <label v-if="!siteHasHomepage" class="offer-field">
                <span>Which page should the domain show?</span>
                <select v-model="domainForm.homepage">
                  <option value="">Choose a homepage…</option>
                  <option v-for="p in pages" :key="p.page_id" :value="p.page_id">
                    {{ p.name || p.page_id }}{{ p.status === 'published' ? '' : ' — draft, publish to go live' }}
                  </option>
                </select>
                <small v-if="!pages.length" class="field-note">This Site has no landing pages yet. Create and publish a landing page first, then connect your domain.</small>
                <small v-else class="field-note">The homepage must be published for the domain to serve it.</small>
              </label>
              <!-- Two routes, recommended but never forced: a tenant whose IT owns their DNS must still
                   be able to decline and connect a domain the ordinary way. -->
              <!-- A choice has to be unmakeable. Picking a card hid both of them, so the only way back
                   was a hard refresh -- and the tenant had already typed their domain. Offered only
                   while nothing has been created yet: once a zone exists, backing out is "Move this
                   domain elsewhere", which is a different and heavier thing. -->
              <p v-if="dnsChoice && (managedState === CHOOSE || managedState === DETECTED)" class="field-note dns-chosen">
                <strong>{{ dnsChoice === 'managed' ? 'Let us handle the DNS' : 'Keep your DNS where it is' }}</strong>
                <button type="button" class="link-button" @click="dnsChoice = ''">Change</button>
              </p>
              <!-- CHECKED BEFORE OFFERED. The cards used to appear the moment a domain was typed, so an
                   AWS-hosted domain was shown "Let us handle the DNS — Recommended" for the one route
                   that would then be refused. -->
              <p v-if="domainForm.domain && !dnsChoice && domainChecking" class="field-note">
                Checking this domain's DNS…
              </p>
              <!-- Turned away: say so here, where the choice would have been, rather than letting them
                   pick first. The ordinary route below is unaffected and is what they should use. -->
              <!-- NOT WHILE THE BOX HOLDS A SUBDOMAIN. The verdict is always about the registrable ROOT,
                   because that is the zone managed DNS would move -- so typing `shop.automizepro.com`
                   drew "Amazon Route 53 zones cannot be moved safely" about `automizepro.com`, a domain
                   the tenant had not mentioned and does not need to move: a subdomain takes one CNAME.
                   The first thing they read was a refusal of something they were not attempting. It is
                   held back, not dropped -- choosing managed DNS makes the root the subject and the same
                   banner says the same thing there, under the line explaining the narrowing. -->
              <div v-else-if="domainForm.domain && !dnsChoice && managedDetection
                              && !managedDetection.eligible && !zoneVerdictHeldBack"
                   class="keys-status-banner info">
                <p><strong>{{ managedDetection.headline }}</strong></p>
                <p>{{ managedDetection.detail }}</p>
              </div>
              <!-- A held-back verdict still gets the choice, which is the point of holding it back: the
                   ordinary route is open to them and managed DNS remains on offer if they want the whole
                   zone moved anyway. -->
              <div v-else-if="domainForm.domain && !dnsChoice && managedDetection
                              && (managedDetection.eligible || zoneVerdictHeldBack)" class="dns-choice">
                <button type="button" class="dns-choice-card" @click="dnsChoice = 'managed'">
                  <strong>Let us handle the DNS</strong>
                  <small>You change two nameservers at your registrar, once. Your root domain works on
                    any provider, and we can fix records for you later.</small>
                  <em>Recommended</em>
                </button>
                <button type="button" class="dns-choice-card" @click="dnsChoice = 'own'">
                  <strong>Keep your DNS where it is</strong>
                  <small>You add a few records yourself. Your root domain only works if your provider
                    supports ALIAS, ANAME or CNAME flattening.</small>
                </button>
              </div>

              <!-- AFTER the two cards, deliberately. Typing an AWS domain used to fire this warning
                   before a tenant had chosen anything, so the first thing they read was an intimidating
                   "you can't do that" about a limitation one of the two cards removes entirely. Offer
                   the choice first; qualify the second option afterwards. It vanishes once managed DNS
                   is chosen, because there the apex is exactly what works. -->
              <!-- Tone carries a real distinction: orange means "this provider cannot do it", blue means
                   "we do not know and here is how to find out". Hardcoding `warning` made the second one
                   look like a failure the tenant had caused. -->
              <!-- NOT WHEN THE DOMAIN ITSELF IS IN DOUBT. Apex advice answers "how do I point this
                   domain at you", which presupposes there is a domain. skincare.shop -- NXDOMAIN at the
                   .shop registry -- drew "We cannot find this domain" and then, directly underneath,
                   "we can't tell whether your DNS provider can point a root domain at an external host"
                   about a provider it does not have, offering "Use www.skincare.shop" as the fix. The
                   first banner is the whole answer; anything after it is noise built on a false premise. -->
              <div v-if="connectAdvice && dnsChoice !== 'managed' && !domainNotFound"
                   :class="['keys-status-banner', connectAdvice.tone || 'warning', 'apex-advice']">
                <!-- The conditional lead-in only makes sense while keeping their own DNS is a CHOICE.
                     For a domain we will not move it is the only route, and "if" implies an alternative
                     that is not on offer. -->
                <p v-if="managedDetection?.eligible">
                  <strong>If you keep your DNS where it is:</strong> {{ connectAdvice.reason }}
                </p>
                <p v-else>{{ connectAdvice.reason }}</p>
                <p>{{ connectAdvice.fix }}</p>
                <button type="button" class="secondary-action" @click="domainForm.domain = connectAdvice.suggestion">
                  Use {{ connectAdvice.suggestion }}
                </button>
              </div>

              <div v-if="dnsChoice === 'managed'" class="managed-dns">
                <div v-if="managedError" class="keys-status-banner error">{{ managedError }}</div>

                <!-- ABOVE THE VERDICT, NOT ONLY ABOVE THE BUTTON. It rendered inside the CHOOSE template,
                     so it vanished the moment the read came back -- and the read is exactly when it is
                     needed. A tenant who typed a subdomain and chose managed DNS is then looking at an
                     answer about their root domain; without this line, nothing on screen says why the
                     subject changed. Held across both states for that reason. -->
                <p v-if="managedNarrowedFrom && (managedState === CHOOSE || managedState === DETECTED)"
                   class="field-note managed-narrowed">
                  Managed DNS covers your whole domain, so we will set up
                  <strong>{{ domainForm.domain }}</strong> — that includes
                  <strong>{{ managedNarrowedFrom }}</strong>. Both will serve this Site.
                </p>

                <template v-if="managedState === CHOOSE">
                  <!-- Says only what the button does. It used to promise "we will create the zone and
                       read what is in it", which was honest about the old behaviour and the reason that
                       behaviour was wrong: nothing should be created to answer a question. -->
                  <p class="field-note">We will look up this domain's public DNS and tell you what we
                    find. Nothing is created and nothing changes.</p>
                  <button type="button" class="primary-action" :disabled="managedBusy" @click="readMyDns">
                    {{ managedBusy ? "Reading your DNS…" : "Read my DNS records" }}
                  </button>
                </template>

                <!-- READ, THEN DECIDE. The verdict is the server's -- the same check runs again on the
                     import, because a gate the client can skip is not a gate. -->
                <template v-else-if="managedState === DETECTED">
                  <div :class="['keys-status-banner', managedDetection.eligible ? 'info' : 'warning']">
                    <p><strong>{{ managedDetection.headline }}</strong></p>
                    <p>{{ managedDetection.detail }}</p>
                  </div>
                  <p class="field-note">{{ managedFound }}</p>
                  <div class="button-row">
                    <button v-if="managedDetection.eligible" type="button" class="primary-action"
                            :disabled="managedBusy" @click="importManagedDns">
                      {{ managedBusy ? "Importing…" : "Import my DNS records" }}
                    </button>
                    <button v-else type="button" class="primary-action" @click="keepOwnDns">
                      Keep my DNS where it is
                    </button>
                    <button type="button" class="secondary-action" :disabled="managedBusy" @click="cancelDetection">
                      Cancel
                    </button>
                  </div>
                </template>

                <!-- The gate. Shown instead of the nameservers, never beside them. -->
                <template v-else-if="managedState === BLOCKED">
                  <div class="keys-status-banner warning">
                    <p><strong>We are not ready to move this domain yet.</strong></p>
                    <p>{{ managedReview.confirm_prompt }}</p>
                    <ul v-if="managedReview.missing?.length">
                      <li v-for="m in managedReview.missing" :key="m">{{ m }}</li>
                    </ul>
                  </div>
                  <!-- Re-checking alone can never clear this: Cloudflare's import scan runs once, so
                       the same zone compared against the same live DNS gives the same answer forever.
                       Copying the records across is the action that actually resolves it. -->
                  <!-- Offered only when the import was PARTIAL. An empty import cannot be repaired by
                       copying: we can copy what we can see, and DNS does not let us enumerate a zone --
                       mail lives at known names, subdomains do not. Offering it there would clear the
                       block and move a tenant whose other hostnames we never discovered. -->
                  <button v-if="!managedReview.contradictions?.length" type="button" class="primary-action"
                          :disabled="managedBusy" @click="startManagedDns(true)">
                    {{ managedBusy ? "Copying…" : "Copy these records across for me" }}
                  </button>
                  <button type="button" class="secondary-action" :disabled="managedBusy" @click="startManagedDns(false)">
                    Check again
                  </button>
                  <p class="field-note">Copying takes what your live DNS already serves and puts it in
                    the zone we hold, so nothing changes about where your mail goes.</p>
                </template>

                <!-- THE CONFIRM STEP. A clean review used to go straight to the nameservers, so the
                     summary of what we imported was computed and shown to nobody -- the one screen that
                     tells a tenant what we are about to become responsible for. -->
                <template v-else-if="managedState === REVIEW">
                  <div class="keys-status-banner info">
                    <p><strong>{{ importSummary(managedZone) }}</strong></p>
                    <p>{{ managedZone.review?.prompt || managedReview?.confirm_prompt }}</p>
                  </div>
                  <p class="field-note">{{ managedMail }}</p>
                  <p class="field-note">Check this against your own DNS before going on. Anything we did
                    not import will stop working when you change your nameservers, and some records —
                    DKIM keys and validation records with random names — cannot be discovered by looking.</p>
                  <!-- The one gap we can NAME. Not part of `blocked`, because we cannot fetch these
                       records and so could never turn the block green -- see `_unverifiable_mail`. -->
                  <div v-if="managedCannotVerify.length" class="keys-status-banner warning">
                    <p v-for="note in managedCannotVerify" :key="note">{{ note }}</p>
                  </div>
                  <div class="button-row">
                    <button type="button" class="primary-action" :disabled="managedBusy" @click="confirmManagedDns">
                      {{ managedBusy ? "Checking…" : "That looks right — show me the nameservers" }}
                    </button>
                    <button type="button" class="secondary-action" :disabled="managedBusy" @click="leaveManagedDns">
                      Cancel
                    </button>
                  </div>
                </template>

                <template v-else-if="managedState === DELEGATE">
                  <p class="field-note">{{ managedMail }}</p>
                  <p v-for="(line, n) in managedSteps" :key="n" class="field-note step-line">
                    <template v-for="(seg, m) in emphasise(line)" :key="m"><strong v-if="seg.bold">{{ seg.text }}</strong><template v-else>{{ seg.text }}</template></template>
                  </p>
                  <div class="dns-field" v-for="ns in managedNameServers" :key="ns">
                    <span class="dns-field-label">NS</span>
                    <code>{{ ns }}</code>
                    <button type="button" class="copy-btn" @click="copy(ns)">{{ copied === ns ? 'Copied!' : 'Copy' }}</button>
                  </div>
                  <!-- A line of grey text is indistinguishable from a page that has stopped doing
                       anything. The spinner is the only thing on screen saying the app is still
                       watching, which is what a tenant is actually asking when they stare at this. -->
                  <!-- The tenant says when they have done it. Polling used to begin the moment the
                       nameservers appeared, which asserted progress nobody had made yet and gave no way
                       to stop. -->
                  <div v-if="!managedWatching" class="button-row">
                    <button type="button" class="primary-action" @click="beginManagedPolling">
                      I've updated my nameservers
                    </button>
                    <button type="button" class="secondary-action" :disabled="managedBusy" @click="leaveManagedDns">
                      {{ managedBusy ? "Cancelling…" : "Cancel" }}
                    </button>
                  </div>
                  <template v-else>
                    <p class="field-note managed-waiting"><span class="managed-spinner" aria-hidden="true"></span>
                      <span>{{ managedWaiting }}</span></p>
                    <p class="field-note">Checked {{ managedChecks }} time{{ managedChecks === 1 ? '' : 's' }}
                      — this stops when you close the page; reopen it and press the button again.</p>
                    <button type="button" class="secondary-action" @click="stopManagedWatching">Stop checking</button>
                  </template>
                </template>

                <template v-else-if="managedState === LIVE">
                  <div class="keys-status-banner success">
                    <strong>{{ managedZone.domain }} is live.</strong> Your root domain and www both serve
                    this Site, with a certificate we renew for you.
                  </div>
                  <button type="button" class="secondary-action" :disabled="managedBusy" @click="leaveManagedDns">
                    {{ managedBusy ? "Releasing…" : "Move this domain elsewhere" }}
                  </button>
                  <p class="field-note">You will get a zone file of every record, and the nameservers to
                    put back. Your domain keeps working until you change them.</p>
                </template>
              </div>

              <div v-if="managedLeft" class="keys-status-banner info">
                <p>Your zone file has downloaded — it holds every record, in a format any DNS provider
                  can import.</p>
                <template v-if="managedRestoreTo.length">
                  <p>To finish moving away, set these nameservers at your registrar — they are the ones
                    this domain used before us:</p>
                  <p v-for="ns in managedRestoreTo" :key="ns"><code>{{ ns }}</code></p>
                </template>
                <!-- Empty is a real answer, not a missing one. If the domain was already delegated to
                     us when the zone was created, nobody recorded where it used to point, and offering
                     our own nameservers as the "restore" would be the one answer guaranteed not to
                     help. Say so instead. -->
                <p v-else>We do not have this domain's previous nameservers on file, so your registrar
                  or new DNS provider is the place to get them. Until you change them, the domain will
                  stop resolving — the zone here is gone.</p>
              </div>

              <div v-if="dnsChoice !== 'managed'" class="button-row">
                <button type="button" class="primary-action" :disabled="domainBusy || !domainForm.domain || domainUnregistered || (!siteHasHomepage && !domainForm.homepage)" @click="connectDomain">
                  {{ domainBusy ? "Connecting…" : "Connect domain" }}
                </button>
              </div>
            </template>

            <template v-else>
              <dl class="product-details-grid">
                <div><dt>Domain</dt><dd class="font-mono">{{ editing.hosting.custom_domain }}</dd></div>
                <div><dt>Status</dt><dd>{{ domainStatusLabel }}</dd></div>
              </dl>
              <!-- A MANAGED domain is connected too, so it lands in this branch -- and this branch used
                   to offer the custom-hostname Disconnect, which clears the Site and leaves the zone on
                   our account with the tenant's nameservers still pointing at it. That is the orphan
                   this feature spent the day learning not to make. Managed domains get their own exit. -->
              <div v-if="isManagedDomain" class="managed-dns">
                <div v-if="managedError" class="keys-status-banner error">{{ managedError }}</div>
                <p class="field-note">We run the DNS for this domain. Your root domain and www both serve
                  this Site, with a certificate we renew for you.</p>
                <button type="button" class="secondary-action" :disabled="managedBusy" @click="leaveManagedDns">
                  {{ managedBusy ? "Releasing…" : "Move this domain elsewhere" }}
                </button>
                <p class="field-note">You will get a zone file of every record, and the nameservers to
                  put back. Your domain keeps working until you change them.</p>
              </div>
              <div v-if="!isManagedDomain && !editing.hosting.verification?.verified" class="domain-dns">
                <div class="dns-provider-row">
                  <label for="dns-provider">Add these at your DNS provider:</label>
                  <select id="dns-provider" v-model="dnsProvider">
                    <option v-for="p in dnsProviders" :key="p.id" :value="p.id">{{ p.label }}</option>
                  </select>
                </div>
                <p v-if="apexHint" class="field-note apex-hint">{{ apexHint }}</p>
                <div class="dns-accordion">
                  <div v-for="(rec, i) in displayRecords" :key="i" class="dns-step" :class="{ open: openStep === i }">
                    <button type="button" class="dns-step-header" :class="{ optional: rec.optional }" @click="openStep = openStep === i ? -1 : i">
                      <span class="dns-badge" :class="rec.badgeClass">{{ rec.badgeIcon }}</span>
                      <span class="dns-step-title">{{ rec.stepLabel }}</span>
                      <span class="dns-step-status" :class="rec.badgeClass">{{ rec.statusText }}</span>
                      <span class="dns-chevron">{{ openStep === i ? '▾' : '▸' }}</span>
                    </button>
                    <div class="dns-step-body">
                      <template v-if="rec.instructions">
                        <p v-for="(line, n) in rec.instructions" :key="n" class="field-note step-line">
                          <template v-for="(seg, m) in emphasise(line)" :key="m"><strong v-if="seg.bold">{{ seg.text }}</strong><template v-else>{{ seg.text }}</template></template>
                        </p>
                        <div v-if="rec.code" class="dns-code">
                          <pre><code>{{ rec.code }}</code></pre>
                          <button type="button" class="copy-btn" @click="copy(rec.code)">{{ copied === rec.code ? 'Copied!' : 'Copy function' }}</button>
                        </div>
                      </template>
                      <template v-else>
                      <p v-if="providerTip" class="field-note">{{ providerTip }}</p>
                      <div class="dns-field"><span class="dns-field-label">Type</span><code>{{ rec.type }}</code></div>
                      <div class="dns-field">
                        <span class="dns-field-label">Name</span>
                        <code v-if="rec.nameIsBlank" class="dns-blank">leave blank</code>
                        <template v-else>
                          <code>{{ rec.displayName }}</code>
                          <button type="button" class="copy-btn" @click="copy(rec.displayName)">{{ copied === rec.displayName ? 'Copied!' : 'Copy' }}</button>
                        </template>
                      </div>
                      <p v-if="rec.nameNote" class="field-note">{{ rec.nameNote }}</p>
                      <div class="dns-field">
                        <span class="dns-field-label">Value</span>
                        <span class="dns-values">
                          <span v-for="v in rec.values" :key="v" class="dns-value-row">
                            <code class="dns-value">{{ v }}</code>
                            <button type="button" class="copy-btn" @click="copy(v)">{{ copied === v ? 'Copied!' : 'Copy' }}</button>
                          </span>
                        </span>
                      </div>
                      <p v-if="rec.valueNote" class="field-note">{{ rec.valueNote }}</p>
                      </template>
                      <p v-if="rec.note" class="field-note">{{ rec.note }}</p>
                    </div>
                  </div>
                </div>
              </div>
              <div v-if="!isManagedDomain" class="button-row">
                <button v-if="!editing.hosting.verification?.verified" type="button" class="primary-action" :disabled="domainBusy" @click="checkDomain">
                  {{ domainBusy ? "Checking…" : "Verify domain" }}
                </button>
                <button type="button" class="secondary-action" :disabled="domainBusy" @click="disconnectDomain">Disconnect</button>
              </div>
            </template>
            </template>
          </fieldset>

          <div class="offer-field">
            <span>Homepage</span>
            <div class="homepage-picker">
              <select v-model="homepagePick">
                <option value="">Choose a page…</option>
                <option v-for="p in assignablePages" :key="p.page_id" :value="p.page_id">{{ p.name || p.page_id }}</option>
              </select>
              <button type="button" class="secondary-action" :disabled="!homepagePick || homepageBusy" @click="setAsHomepage">
                {{ homepageBusy ? "Setting…" : "Set as homepage" }}
              </button>
            </div>
            <small>The page served at your domain root (/). Your current homepage moves to its own slug so it stays live.</small>
            <p v-if="homepageError" class="field-error">{{ homepageError }}</p>
          </div>

          <div class="offer-field">
            <span>Attach a page</span>
            <div class="homepage-picker">
              <select v-model="attachForm.pageId">
                <option value="">Choose a page…</option>
                <option v-for="p in assignablePages" :key="p.page_id" :value="p.page_id">{{ p.name || p.page_id }}</option>
              </select>
              <!-- SANITIZED AS IT IS TYPED. The box used to accept anything, lowercase it server-side and
                   then refuse it several frames later as "Site page slug '/a b' is invalid" -- a message
                   about a regex, for a tenant who typed a space. What they see here is now what gets
                   saved. -->
              <input
                :value="attachForm.slug"
                type="text"
                placeholder="/slug"
                class="attach-slug"
                @input="attachForm.slug = slugPath($event.target.value)"
              />
              <button type="button" class="secondary-action" :disabled="!attachForm.pageId || !attachForm.slug || attachBusy" @click="attachPage">
                {{ attachBusy ? "Attaching…" : "Attach" }}
              </button>
            </div>
            <small>Places a page at a slug so it serves on your domain. A category page is detected automatically; other pages attach as landing pages (which is what lets category pages find them).</small>
            <p v-if="attachError" class="field-error">{{ attachError }}</p>
          </div>

          <div class="offer-field">
            <span>Pages in this Site</span>
            <ul class="site-page-list">
              <li v-for="(entry, slug) in editing.pages" :key="slug">
                <span>
                  <span class="font-mono">{{ slug }}</span> — {{ entry.label || entry.page_id }}
                  <em>({{ entry.page_type || 'landing' }}{{ entry.category ? ', ' + entry.category : '' }}{{ entry.enabled === false ? ', disabled' : '' }})</em>
                </span>
                <button type="button" class="link-danger" :disabled="removeBusy === entry.page_id" @click="pendingRemovePage = { page_id: entry.page_id, slug, label: entry.label || entry.page_id }">
                  {{ removeBusy === entry.page_id ? "Removing…" : "Remove" }}
                </button>
              </li>
            </ul>
            <p v-if="removeError" class="field-error">{{ removeError }}</p>
            <small>Removing a page frees it to join another Site, and applies straight away — it is not held until you press Save Site. Page routing, slugs, and navigation get a full editor in a later phase.</small>
          </div>
        </div>
        <p v-if="archiveError" class="field-error">{{ archiveError }}</p>
        <footer class="modal-card-footer">
          <button
            v-if="editing.status === 'archived'"
            type="button"
            class="secondary-action"
            :disabled="archiveBusy"
            @click="pendingArchive = 'unarchive'"
          >
            {{ archiveBusy ? "Working…" : "Reactivate Site" }}
          </button>
          <button
            v-else
            type="button"
            class="secondary-action link-danger-btn"
            :disabled="archiveBusy"
            @click="pendingArchive = 'archive'"
          >
            {{ archiveBusy ? "Working…" : "Archive Site" }}
          </button>
          <span class="footer-spacer"></span>
          <!-- Said HERE as well as beside the field it came from. The banner at the top of this dialog is
               off-screen whenever the tenant is working near the bottom, which is exactly when they reach
               for Save -- so a failed save, or a gate holding the button down, read as "nothing happens". -->
          <small v-if="saveEditBlockedReason || formError" class="field-error save-blocked-reason">
            {{ formError || saveEditBlockedReason }}
          </small>
          <button type="button" class="secondary-action" @click="editing = null">Cancel</button>
          <button type="button" class="primary-action" :disabled="!canSaveEdit" @click="saveEdit">
            {{ store.saving ? "Saving..." : "Save Site" }}
          </button>
        </footer>
      </section>
    </div>

    <ConfirmDialog
      :open="!!pendingArchive"
      :danger="pendingArchive === 'archive'"
      :title="pendingArchive === 'archive' ? 'Archive this Site?' : 'Reactivate this Site?'"
      :confirm-label="pendingArchive === 'archive' ? 'Archive' : 'Reactivate'"
      :busy="archiveBusy"
      @cancel="pendingArchive = ''"
      @confirm="confirmArchive"
    >
      <template v-if="pendingArchive === 'archive'">
        Archiving <strong>{{ editing?.name }}</strong> closes it: every address it answers on stops serving and visitors see a page-not-found. Search engines are told to drop its pages (noindex, nofollow, noarchive). Its addresses and usernames stay reserved to you, and reactivating brings it all back — nothing is given up.
      </template>
      <template v-else>
        Reactivating <strong>{{ editing?.name }}</strong> starts serving it again at every address it had, restores normal indexing, and re-renders its published pages.
      </template>
    </ConfirmDialog>

    <!-- ASKS, because it ACTS. This button commits to the server the moment it is pressed, while sitting
         in a dialog whose Cancel/Save Site pair implies everything in it is staged -- so Remove then
         Cancel left the page detached and the tenant believing they had backed out (2026-11-05). The
         confirm is what makes the immediacy visible; the copy says what it costs on a live Site. -->
    <ConfirmDialog
      :open="!!pendingRemovePage"
      danger
      title="Remove this page from the Site?"
      :confirm-label="removeBusy ? 'Removing…' : 'Remove'"
      :busy="!!removeBusy"
      @cancel="pendingRemovePage = null"
      @confirm="confirmRemovePage"
    >
      <strong>{{ pendingRemovePage?.label }}</strong> stops serving at
      <span class="font-mono">{{ pendingRemovePage?.slug }}</span> on this Site, so that address starts
      returning a page-not-found. The page itself is kept and is free to join another Site. This applies
      immediately — pressing Cancel on the Site dialog afterwards will not put it back.
    </ConfirmDialog>
    <!-- A copy that was refused before anything was written (composables/environmentCopy.js `copyRefusal`).
         The existing dialog, telling and not asking: one button. -->
    <ConfirmDialog
      acknowledge
      danger
      icon="!"
      :open="!!copyRefused"
      :title="copyRefused?.title"
      :message="copyRefused?.message"
      :notice="copyRefused?.notice"
      :lists="copyRefused?.lists || []"
      cancel-label="Close"
      @cancel="copyRefused = null"
    />
    <ConfirmDialog
      :open="!!copyPlan"
      :danger="!!copyPlan?.existingSite"
      :title="(copyPlan?.existingSite ? 'Replace in ' : 'Copy to ') + targetEnvLabel + '?'"
      :confirm-label="copyBusy ? 'Copying…' : ((copyPlan?.existingSite ? 'Replace in ' : 'Copy to ') + targetEnvLabel)"
      :busy="copyBusy"
      @cancel="copyPlan = null"
      @confirm="executeSiteCopy"
    >
      <template v-if="copyPlan">
        Copies <strong>{{ copyPlan.site.name }}</strong> — {{ copyPlan.pages.length }} page{{ copyPlan.pages.length === 1 ? '' : 's' }}, {{ copyPlan.offerDocs.length }} offer{{ copyPlan.offerDocs.length === 1 ? '' : 's' }}, {{ copyPlan.productDocs.length }} product{{ copyPlan.productDocs.length === 1 ? '' : 's' }} — to {{ targetEnvLabel }} (same IDs).
        <br>The custom domain is <strong>not</strong> copied; the {{ targetEnvLabel }} Site is navigable on its own free platform host.
        <template v-if="copyPlan.existingSite">
          <br><strong class="copy-replace-warning">⚠ This overwrites the existing {{ targetEnvLabel }} Site and its pages/catalog, and cannot be undone.</strong>
        </template>
        <template v-if="copyPlan.subdomainConflict"><br><strong class="copy-replace-warning">⚠ The subdomain “{{ copyPlan.label }}” is already taken in {{ targetEnvLabel }} by another Site. Rename this Site's store address before copying.</strong></template>
        <template v-if="copyPlan.couponIds?.length"><br>Note: {{ copyPlan.couponIds.length }} coupon{{ copyPlan.couponIds.length === 1 ? "" : "s" }} promised by these offers {{ copyPlan.couponIds.length === 1 ? "is" : "are" }} not copied — coupons live in one mode's Stripe account. Until you create them in {{ targetEnvLabel }}, those checkouts refuse.</template>
        <template v-if="copyPlan.collectionIds?.length"><br>Note: {{ copyPlan.collectionIds.length }} collection{{ copyPlan.collectionIds.length === 1 ? "" : "s" }} shown on these pages {{ copyPlan.collectionIds.length === 1 ? "is" : "are" }} not copied — those grids fall back to their inline cards in {{ targetEnvLabel }}.</template>
        <template v-if="copyError"><br><strong class="copy-replace-warning">{{ copyError }}</strong></template>
      </template>
    </ConfirmDialog>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { apiRequest, getStripeMode, getOtherEnvironment } from "../api/client";
import { pruneEmpty, siteStoreUrl, useSitesStore } from "../stores/sites";
import { useProfileStore } from "../stores/profile";
import { hourLabel, timeZoneOptions, zoneLabel } from "../utils/timezones";
import { useSubdomainCheck } from "../composables/useSubdomainCheck";
import { DNS_PROVIDERS, apexAdvice, apexRedirectStep, detectProvider, dnsRecordSteps, emphasise, lookupNameservers } from "../composables/dnsInstructions";
import { sanitizeSlug } from "../composables/slugs";
import { BLOCKED, CHOOSE, DELEGATE, DETECTED, LIVE, REVIEW, detectionSummary, importSummary, mailSummary, managedDnsState, nameserverInstructions, refusalIsAboutTheZone, waitingMessage } from "../composables/managedDns";
import { rootDomain } from "../composables/dnsInstructions";
import { resolvePageDoc, resolvePageDeps, copyCatalogToEnv, copyRefusal, pageForTarget, siteForTarget } from "../composables/environmentCopy";
import { normalizeE164, phoneError } from "../utils/phone";
import PhoneInput from "./PhoneInput.vue";
import ConfirmDialog from "./shared/ConfirmDialog.vue";
import StoreAddressField from "./StoreAddressField.vue";
import { applyTitleCaseInput } from "../utils/titleCase.js";

const store = useSitesStore();
const profileStore = useProfileStore();
const pages = ref([]);
const editing = ref(null);
// Output halves of the username field, which reuses StoreAddressField and therefore its availability check.
const creatorAvailable = ref(true);
const creatorNormalized = ref("");
// Counted by the server (it owns the history), so the dashboard cannot disagree with what a save will allow.
const usernameChangesLeft = computed(() => {
  const site = store.sites.find((s) => s.site_id === editing.value?.site_id);
  return Number.isFinite(site?.usernames_left) ? site.usernames_left : 3;
});
const formError = ref("");
const pendingRemovePage = ref(null);
const hostingDomainHint = computed(() => store.hostingDomain || "jbay.uk");
const entityTypes = ["OnlineStore", "Organization", "LocalBusiness", "HomeAndConstructionBusiness", "HealthAndBeautyBusiness", "FoodEstablishment", "ProfessionalService", "Store"];

const creating = ref(false);
const createName = ref("");
const createSubdomain = ref("");
const createPageIds = ref([]);
const editCheck = useSubdomainCheck();
// Store-address availability + canonical value are owned by the StoreAddressField component and surfaced here.
const createAvailable = ref(false);
const createNormalized = ref("");

const removeBusy = ref("");
const removeError = ref("");

// Cross-environment Site copy (plans/PLATFORM_HOSTNAME_SERVING.md P2): clone a whole Site — its pages, their
// offers + products, and the Site doc itself (route map, org, SEO) — to the opposite environment, same IDs. The
// custom domain is NOT copied; the target Site is immediately navigable on its own free platform host.
const targetEnv = computed(() => getOtherEnvironment());
const targetEnvLabel = computed(() => (targetEnv.value === "live" ? "Live" : "Test"));
const copyBusy = ref(false);
const copyError = ref("");
const copyPlan = ref(null);  // { site, pages, offerDocs, productDocs, existingSite, collectionIds }
const copyRefused = ref(null);  // { title, message, notice, lists }: a copy refused before anything was written

async function copySiteToEnvironment(site) {
  copyError.value = "";
  copyBusy.value = true;
  try {
    const env = targetEnv.value;
    const pageIds = [...new Set(Object.values(site.pages || {}).map((e) => e && e.page_id).filter(Boolean))];
    const pageDocs = (await Promise.all(pageIds.map((id) => resolvePageDoc(id)))).filter(Boolean);
    // Aggregate the whole catalog across every page, deduped by id.
    const offerById = new Map();
    const productById = new Map();
    const collectionIds = new Set();
    const couponIds = new Set();
    const pages = [];
    for (const page of pageDocs) {
      const deps = await resolvePageDeps(page);
      deps.offerDocs.forEach((o) => offerById.set(o.offer_id, o));
      deps.productDocs.forEach((p) => productById.set(p.product_id, p));
      (deps.collectionIds || []).forEach((id) => collectionIds.add(id));
      (deps.couponIds || []).forEach((id) => couponIds.add(id));
      // Per-page pre-flight so each page keeps the draft-vs-published rule on the target.
      const existingTarget = await apiRequest(`/pages/${encodeURIComponent(page.page_id)}`, { mode: env })
        .then((b) => b.page).catch(() => null);
      pages.push({ page, existingTarget });
    }
    // Asked of the WHOLE Site's catalogue before the copy is even offered: one offer with services and
    // nothing is copied, not the other pages, not the Site.
    const refusal = copyRefusal([...offerById.values()], { subject: "site" });
    if (refusal) {
      copyRefused.value = refusal;
      return;
    }
    const existingSite = await apiRequest(`/sites/${encodeURIComponent(site.site_id)}`, { mode: env })
      .then((b) => b.site).catch(() => null);
    // If this Site is new to the target, its platform subdomain must not be owned by a DIFFERENT Site there.
    // The copy preserves this Site's id, so pass site_id: the subdomain reservation is global and already owned by
    // THIS site_id — without it the check reports the Site's own address as "taken" (a false conflict).
    const label = String(site.hosting?.platform_hostname || "").split(".")[0];
    let subdomainConflict = false;
    if (!existingSite && label) {
      const check = await apiRequest(
        `/sites/subdomain?name=${encodeURIComponent(label)}&site_id=${encodeURIComponent(site.site_id)}`,
        { mode: env },
      ).catch(() => null);
      subdomainConflict = !!check && check.available === false;
    }
    copyPlan.value = {
      site, pages, existingSite, collectionIds: [...collectionIds],
      couponIds: [...couponIds], label, subdomainConflict,
      offerDocs: [...offerById.values()], productDocs: [...productById.values()],
    };
  } catch (err) {
    copyError.value = err.message || "Couldn't prepare the copy.";
  } finally {
    copyBusy.value = false;
  }
}

async function executeSiteCopy() {
  const plan = copyPlan.value;
  if (!plan) return;
  if (plan.subdomainConflict) {
    copyError.value = `The subdomain “${plan.label}” is already taken in ${targetEnvLabel.value}. Rename this Site's store address first.`;
    return;
  }
  const env = targetEnv.value;
  copyError.value = "";
  copyBusy.value = true;
  try {
    // Bottom-up so references resolve in the target: products -> offers -> pages -> Site.
    await copyCatalogToEnv(plan.productDocs, plan.offerDocs, env);
    for (const { page, existingTarget } of plan.pages) {
      await apiRequest("/pages", { method: "POST", body: pageForTarget(page, existingTarget, env), mode: env });
    }
    await apiRequest("/sites", { method: "POST", body: siteForTarget(plan.site, plan.existingSite, env), mode: env });
    store.message = `Copied “${plan.site.name}” (${plan.pages.length} page${plan.pages.length === 1 ? "" : "s"}) to ${targetEnvLabel.value}.`;
    copyPlan.value = null;
  } catch (err) {
    copyError.value = err.message || "Copy failed partway. Re-run to finish — it's idempotent.";
  } finally {
    copyBusy.value = false;
  }
}

// A page belongs to at most one Site. For the create form, a page on ANY existing Site is locked.
// In the Site editor, a page on a DIFFERENT Site is locked (its own pages stay assignable).
function claimedByOther(pageId, exceptSiteId) {
  for (const s of store.sites) {
    if (exceptSiteId && s.site_id === exceptSiteId) continue;
    if (Object.values(s.pages || {}).some((e) => e && e.page_id === pageId)) return s.name || s.site_id;
  }
  return "";
}
const claimedBy = (pageId) => claimedByOther(pageId, "");
const assignablePages = computed(() => pages.value.filter((p) => !claimedByOther(p.page_id, editing.value?.site_id)));

// Specific schema.org LocalBusiness subtypes, grouped by the broad entity_type bucket they show under.
// Mirrors src/stripe_link/domain/business_types.py — keep in sync.
const BUSINESS_TYPE_GROUPS = [
  { parent: "HealthAndBeautyBusiness", label: "Health & beauty", types: ["BeautySalon", "DaySpa", "HairSalon", "NailSalon", "HealthClub", "TattooParlor", "Dentist", "MedicalClinic", "Optician", "Physician"] },
  { parent: "HomeAndConstructionBusiness", label: "Home & construction", types: ["Plumber", "Electrician", "HVACBusiness", "RoofingContractor", "HousePainter", "Locksmith", "MovingCompany", "GeneralContractor"] },
  { parent: "FoodEstablishment", label: "Food & drink", types: ["Restaurant", "CafeOrCoffeeShop", "Bakery", "BarOrPub", "IceCreamShop", "Winery"] },
  { parent: "ProfessionalService", label: "Professional services", types: ["AccountingService", "LegalService", "Attorney", "Notary", "RealEstateAgent", "InsuranceAgency", "AutoRepair", "TravelAgency"] },
  { parent: "Store", label: "Stores & retail", types: ["ClothingStore", "GroceryStore", "JewelryStore", "PetStore", "HardwareStore", "BookStore", "FurnitureStore", "ShoeStore", "ToyStore", "Florist", "ConvenienceStore"] },
  { parent: "LocalBusiness", label: "Other local", types: ["ChildCare", "DryCleaningOrLaundry", "SelfStorage", "EntertainmentBusiness"] },
];

const socialHostError = ref("");
const socialBusy = ref(false);
const socialCheckNote = ref("");
const geoBusy = ref(false);
const geoNote = ref("");
const geoFailed = ref(false);

// The same floor the server applies: a country or a region alone places the centroid of a country, which
// is about an hour of sunset away from either US coast and arrives looking exactly like a real answer.
const canCalculateGeo = computed(
  () => Boolean(form.org.address.locality?.trim() || form.org.address.postal_code?.trim()));
// Per-Site Reply-To verification (plans/SITE_AS_BUSINESS_IDENTITY.md P3). Deliberately NOT part of
// `form`: it is a transient workflow, not a Site field, and mixing it in would post it to the save
// endpoint — where the server discards it anyway, since the verified state is server-owned.
const emailVerify = reactive({ step: "idle", code: "", pending: "", busy: false, error: "", catchAll: false });

// Verified means verified for the address CURRENTLY typed. Editing the field must drop the badge
// immediately, or a tenant sees "Verified" beside an address that is nothing of the sort — and the server
// agrees: changing the address drops the proof at the write boundary.
// What "Use account setting" actually resolves to, so the tenant can see what they are inheriting.
const accountTimezoneLabel = computed(() => {
  const zone = profileStore.business?.timezone;
  return zone ? ` — ${zoneLabel(zone)}` : "";
});
const timezoneChoices = computed(() => timeZoneOptions(form.org.timezone));

const siteEmailVerified = computed(() => {
  const stored = editing.value?.organization || {};
  return Boolean(stored.email_verified)
    && (form.org.email || "").trim().toLowerCase() === (stored.email || "").toLowerCase();
});

async function startSiteEmailVerification() {
  emailVerify.busy = true;
  emailVerify.error = "";
  emailVerify.catchAll = false;
  try {
    const body = await store.startBusinessEmail(editing.value.site_id, form.org.email);
    emailVerify.pending = form.org.email;
    emailVerify.catchAll = Boolean(body.catch_all);
    emailVerify.step = "code";
    emailVerify.code = "";
  } catch (err) {
    emailVerify.error = err.message || "We could not send the code. Please try again.";
  } finally {
    emailVerify.busy = false;
  }
}

async function confirmSiteEmailVerification() {
  emailVerify.busy = true;
  emailVerify.error = "";
  try {
    const { email, site } = await store.confirmBusinessEmail(editing.value.site_id, emailVerify.code);
    // The server is the source of truth for what is verified, so take the Site it returns rather than
    // patching a guess into the one being edited.
    if (site) editing.value = site;
    form.org.email = email;
    emailVerify.step = "idle";
    emailVerify.code = "";
  } catch (err) {
    emailVerify.error = err.message || "That code is not right.";
  } finally {
    emailVerify.busy = false;
  }
}

function addOrgBrand() {
  form.org.brands.push("");
}

function removeOrgBrand(index) {
  form.org.brands.splice(index, 1);
}

function cancelSiteEmailVerification() {
  emailVerify.step = "idle";
  emailVerify.code = "";
  emailVerify.error = "";
}

const form = reactive({ name: "", subdomain: "", creatorUsername: "", org: { name: "", brands: [], timezone: "", shipping_cutoff_hour: "", legal_name: "", entity_type: "", business_type: "", description: "", telephone: "", email: "", address: { locality: "", region: "" }, place_id: "", gbp_url: "", geo: { latitude: "", longitude: "" }, opening_hours: [], same_as: [], review_destination: "" }, seo: { google_site_verification: "", bing_site_verification: "", pinterest_site_verification: "" }, seo_enabled: true });

// The specific-type options for the chosen broad entity_type (empty for OnlineStore/Organization).
const specificTypes = computed(() => (BUSINESS_TYPE_GROUPS.find((g) => g.parent === form.org.entity_type)?.types) || []);
// Drop a specific type that no longer fits the selected bucket.
watch(() => form.org.entity_type, () => {
  if (form.org.business_type && !specificTypes.value.includes(form.org.business_type)) form.org.business_type = "";
});

const LOCAL_ENTITY_TYPES = ["LocalBusiness", "HomeAndConstructionBusiness", "HealthAndBeautyBusiness", "FoodEstablishment", "ProfessionalService"];
const derivedDestinationLabel = computed(() =>
  LOCAL_ENTITY_TYPES.includes(form.org.entity_type) ? "Google" : "Junior Bay");

// Sunday first, Saturday last: the week as a US calendar prints it, which is how a tenant reads a row of
// day chips. Display order ONLY -- days are stored by name, so re-ordering changes no stored document and
// no structured data.
const WEEK_DAYS = [
  ["Sunday", "Sun"], ["Monday", "Mon"], ["Tuesday", "Tue"], ["Wednesday", "Wed"],
  ["Thursday", "Thu"], ["Friday", "Fri"], ["Saturday", "Sat"],
];
// Mirrors SAME_AS_HOSTS and SAME_AS_MAX in src/stripe_link/domain/social_links.py. The dashboard cannot
// import Python, so tests/test_social_link_picker.py pins the two together — adding a host on one side only
// is the failure that test exists to catch.
const SAME_AS_HOSTS = [
  "bbb.org", "crunchbase.com", "facebook.com", "github.com", "instagram.com", "linkedin.com",
  "pinterest.com", "threads.net", "tiktok.com", "trustpilot.com", "twitter.com", "wikidata.org",
  "wikipedia.org", "x.com", "yelp.com", "youtube.com",
];
const SAME_AS_MAX = 6;
// Mirrors NETWORK_LABELS. Pinned to the Python side by tests/test_social_link_picker.py, which also
// asserts every allowlisted host has a label -- so a host can never appear here as a bare domain.
const NETWORK_LABELS = {
  "bbb.org": "Better Business Bureau",
  "crunchbase.com": "Crunchbase",
  "facebook.com": "Facebook",
  "github.com": "GitHub",
  "instagram.com": "Instagram",
  "linkedin.com": "LinkedIn",
  "pinterest.com": "Pinterest",
  "threads.net": "Threads",
  "tiktok.com": "TikTok",
  "trustpilot.com": "Trustpilot",
  "twitter.com": "Twitter",
  "wikidata.org": "Wikidata",
  "wikipedia.org": "Wikipedia",
  "x.com": "X",
  "yelp.com": "Yelp",
  "youtube.com": "YouTube",
};
// Cannot be confirmed by fetching: both serve a login wall or a JS shell to any unauthenticated request.
// They are shown to visitors like any other link; they just never enter the identity claim.
const UNVERIFIABLE_HOSTS = ["instagram.com", "tiktok.com"];
// Anyone can edit these, so finding our link there would prove nothing about who runs the profile.
const SELF_EDITABLE_HOSTS = ["wikipedia.org", "wikidata.org"];

function sameAsHost(url) {
  const text = String(url || "").trim().toLowerCase().replace(/^https?:\/\//, "");
  const host = text.split("/")[0].split("?")[0].split("#")[0].split(":")[0];
  return host.startsWith("www.") ? host.slice(4) : host;
}
function hostIn(host, group) {
  return group.some((h) => host === h || host.endsWith("." + h));
}
function addSocialRow() {
  if (form.org.same_as.length >= SAME_AS_MAX) return;
  form.org.same_as.push({ url: "", verification: null });
}
function removeSocialRow(index) {
  form.org.same_as.splice(index, 1);
  socialHostError.value = "";
}
function onSocialUrlChange(row) {
  // Editing the URL invalidates whatever we had proven about the old one, and the server enforces exactly
  // that on save. Clearing it here so the badge does not keep claiming "Confirmed" for a link we have not
  // checked — a stale badge would be a lie in the one place the tenant is deciding whether to trust it.
  row.verification = null;
  const host = sameAsHost(row.url);
  socialHostError.value = (!row.url || hostIn(host, SAME_AS_HOSTS))
    ? ""
    : `“${host}” is not a network we can list. Accepted: ${acceptedNetworks.value}.`;
}
const acceptedNetworks = computed(() =>
  [...new Set(SAME_AS_HOSTS.map((h) => NETWORK_LABELS[h] || h))].sort((a, b) => a.localeCompare(b)).join(", "));
const unconfirmableNetworks = computed(() =>
  [...new Set([...UNVERIFIABLE_HOSTS, ...SELF_EDITABLE_HOSTS].map((h) => NETWORK_LABELS[h] || h))]
    .sort((a, b) => a.localeCompare(b)).join(", "));

const anyCheckableSocial = computed(() =>
  form.org.same_as.some((r) => r.url && hostIn(sameAsHost(r.url), SAME_AS_HOSTS)
    && !hostIn(sameAsHost(r.url), UNVERIFIABLE_HOSTS) && !hostIn(sameAsHost(r.url), SELF_EDITABLE_HOSTS)));

async function calculateGeo() {
  // Sent from the FORM, not from the stored Site: the tenant has very likely just typed the address, and
  // looking up the saved copy would place the shop where it used to be while the new address is on screen.
  geoBusy.value = true;
  geoNote.value = "";
  geoFailed.value = false;
  try {
    const found = await apiRequest("/geocode", { method: "POST", body: { address: form.org.address } });
    form.org.geo.latitude = found.latitude;
    form.org.geo.longitude = found.longitude;
    // The matched place is SHOWN, never just applied. A geocoder's characteristic failure is not an
    // error, it is a confident coordinate in the wrong town, and the only person who can catch that is
    // the one who knows the address.
    // "area" means the street could not be matched and this is the town centre. Said out loud rather
    // than left to look like the shop door -- it is accurate enough for sundown either way, but the
    // tenant is the one who decides whether it is good enough for their map listing.
    const where = found.label ? `Placed at ${found.label}.` : "Coordinates filled in.";
    const how = found.matched === "area"
      ? " That is the centre of the town, not the street \u2014 close enough for sundown, and you can"
        + " fine-tune it by hand."
      : "";
    geoNote.value = `${where}${how} Check it, then save.`;
  } catch (error) {
    geoFailed.value = true;
    geoNote.value = error.message || "Could not look that address up just now.";
  } finally {
    geoBusy.value = false;
  }
}

async function checkSocialLinks() {
  // Save first: the check runs against what is STORED, so an unsaved row would be checked as it was
  // before the edit -- and the tenant would read the badge as being about what is on screen.
  socialBusy.value = true;
  socialCheckNote.value = "";
  try {
    await saveEdit({ keepOpen: true });
    const { site, checked, backlinkHost } = await store.checkSocialLinks(editing.value.site_id);
    editing.value = site;
    const entries = site.organization?.same_as || [];
    form.org.same_as = entries.map((e) => ({ url: e.url || "", verification: e.verification || null }));
    const confirmed = entries.filter((e) => e.verification?.state === "verified").length;
    socialCheckNote.value = checked
      ? `Checked ${checked} profile${checked === 1 ? "" : "s"} for a link back to ${backlinkHost}. ${confirmed} confirmed.`
      : "None of these profiles can be checked automatically.";
  } catch (error) {
    socialCheckNote.value = error.message || "Could not check the links just now.";
  } finally {
    socialBusy.value = false;
  }
}

function socialStatus(row) {
  const host = sameAsHost(row.url);
  if (!row.url) return { label: "", tone: "" };
  if (!hostIn(host, SAME_AS_HOSTS)) return { label: "Not a known network", tone: "bad" };
  if (hostIn(host, UNVERIFIABLE_HOSTS)) return { label: "Shown, not confirmable", tone: "muted" };
  if (hostIn(host, SELF_EDITABLE_HOSTS)) return { label: "Shown, not confirmable", tone: "muted" };
  const state = row.verification?.state || "unverified";
  if (state === "verified") return { label: "Confirmed", tone: "good" };
  if (state === "pending") return { label: "Checking…", tone: "muted" };
  if (state === "failed") return { label: "Link back not found", tone: "bad" };
  return { label: "Not yet confirmed", tone: "muted" };
}

function addHoursRow() {
  form.org.opening_hours.push({ days: [], opens: "09:00", closes: "17:00" });
}
function removeHoursRow(index) {
  form.org.opening_hours.splice(index, 1);
}
function toggleHoursDay(row, day) {
  const i = row.days.indexOf(day);
  if (i >= 0) row.days.splice(i, 1);
  else row.days.push(day);
}
function sameAsForSave(rows) {
  // URL only. Verification state is server-owned: the backend restores it by URL and discards anything the
  // client sends, so posting the badge back would be noise at best and an attempted forgery at worst.
  const urls = rows.map((r) => String(r.url || "").trim()).filter(Boolean);
  return urls.length ? urls.slice(0, SAME_AS_MAX).map((url) => ({ url })) : undefined;
}
function geoForSave(geo) {
  const lat = Number(geo.latitude), lng = Number(geo.longitude);
  if (geo.latitude === "" || geo.longitude === "" || Number.isNaN(lat) || Number.isNaN(lng)) return undefined;
  return { latitude: lat, longitude: lng };
}
function hoursForSave(rows) {
  const clean = (rows || [])
    .filter((r) => r.days.length && r.opens && r.closes)
    .map((r) => ({ days: [...r.days], opens: r.opens, closes: r.closes }));
  return clean.length ? clean : undefined;
}

const domainForm = reactive({ domain: "", homepage: "" });

// ---- Managed DNS (plans/MANAGED_DNS.md P4) --------------------------------------------------------
// Offered to everyone and recommended, but never the only way: a tenant whose IT department owns their
// DNS must still be able to decline and connect a domain the ordinary way.
const dnsChoice = ref("");               // "" until they pick; "managed" | "own"
const managedZone = ref(null);
const managedReview = ref(null);
// What reading their DNS told us, before anything exists. Null until they press the button, and cleared
// the moment they import or back out -- it describes a decision in progress, not a thing we hold.
const managedDetection = ref(null);
// True while the lookup that decides what we may OFFER is in flight. The cards stay hidden until it
// lands: recommending a route we are about to refuse is worse than making someone wait half a second.
const domainChecking = ref(false);
let detectionLookup = 0;
const managedNameServers = ref([]);
const managedBusy = ref(false);
const managedError = ref("");
const managedWaitedFor = ref(0);
const managedChecks = ref(0);
// Whether we are actively checking. Starts false: the tenant tells us when they have changed the
// nameservers, rather than the screen assuming they are about to.
const managedWatching = ref(false);
let managedPoll = 0;
let managedStartedAt = 0;

const managedState = computed(() =>
  managedDnsState(managedZone.value, managedReview.value, managedDetection.value));
const managedFound = computed(() => detectionSummary(managedDetection.value));
// Both reasons mean "we have not established that this domain exists" -- one because the registry says
// it does not, one because we could not ask. Neither leaves anything useful to say about its DNS.
const domainNotFound = computed(() =>
  ["undelegated", "unreadable"].includes(managedDetection.value?.reason));
// Blocking is narrower than silencing, deliberately. `undelegated` is a DEFINITE answer -- the registry
// says there is no such name -- while `unreadable` is our own lookup failing, and refusing to connect a
// perfectly good domain because our DoH call timed out would be our bug charged to the tenant.
const domainUnregistered = computed(() => managedDetection.value?.reason === "undelegated");

// MANAGED DNS IS ALWAYS THE WHOLE DOMAIN. The server already normalises -- `www.example.com` creates a
// zone for `example.com` -- but a backstop the screen contradicts is a backstop that confuses: the box
// would keep saying www while the nameserver step, the banner and the live domain all said the root.
// So the choice rewrites the field to the root and says why, before anything is created.
// Whether the CONNECTED domain is one we run the DNS for. Read off the Site, not off `managedZone`,
// because the Site is what the connected branch renders from and it is authoritative the moment the
// panel loads -- `managedZone` arrives a request later.
const isManagedDomain = computed(() =>
  (editing.value?.hosting?.verification?.method || "") === "managed_dns");

const managedRoot = computed(() => rootDomain(domainForm.domain || ""));
const managedNarrowedFrom = ref("");

// A SUBDOMAIN NEEDS NONE OF THIS. Managed DNS exists to solve one thing -- DNS forbids a CNAME at an
// apex -- and `shop.example.com` holds a CNAME perfectly well, so the zone verdict is about a root the
// tenant never typed. Held back until they pick "Let us handle the DNS", which is the moment the root
// becomes the subject; the banner then renders inside that panel with the narrowing note above it.
// `apexAdvice` has gated itself on `rootDomain` since it was written -- this is the same guard, on the
// one piece of apex-shaped advice that never got one.
const domainIsSubdomain = computed(() => {
  const typed = (domainForm.domain || "").trim().toLowerCase();
  return Boolean(typed) && typed.includes(".") && typed !== rootDomain(typed);
});
const zoneVerdictHeldBack = computed(() =>
  domainIsSubdomain.value && refusalIsAboutTheZone(managedDetection.value));

watch(dnsChoice, (choice) => {
  managedNarrowedFrom.value = "";
  if (choice !== "managed") return;
  const typed = (domainForm.domain || "").trim().toLowerCase();
  if (typed && managedRoot.value && typed !== managedRoot.value) {
    managedNarrowedFrom.value = typed;
    domainForm.domain = managedRoot.value;
  }
});

// RECONSTITUTED ON LOAD, not only on the click that started it. A tenant who begins the flow and closes
// the tab has a zone on our account and their nameservers already changed; without this they come back
// to a blank "choose" screen with no way to see it, finish it, or undo it. Asked without a domain,
// because not knowing the domain is precisely the situation they are in.
async function loadManagedDns(siteId) {
  clearInterval(managedPoll);
  managedPoll = 0;
  managedZone.value = null;
  managedReview.value = null;
  managedNameServers.value = [];
  managedRestoreTo.value = [];
  managedLeft.value = false;
  managedStartedAt = 0;
  managedChecks.value = 0;
  managedWatching.value = false;
  if (!siteId) return;
  try {
    const res = await store.managedDnsStatus(siteId);
    if (!res?.zone) return;
    managedZone.value = res.zone;
    // The stored verdict comes back with the zone, so a blocked review survives a reload instead of
    // falling through to the nameserver screen.
    managedReview.value = res.review ? { ...res.review,
      confirm_prompt: res.review.prompt || "" } : null;
    managedNameServers.value = res.zone.name_servers || [];
    dnsChoice.value = "managed";
    // The box showed its `shop.yourbrand.com` placeholder while the banner underneath said the domain
    // was live -- which reads as "nothing is connected" and "it is connected" at the same time.
    if (!domainForm.domain) domainForm.domain = res.zone.domain || "";
    // Deliberately NOT polling here. Nothing is happening until the tenant changes the nameservers,
    // and a spinner that starts before they have begun asserts progress nobody made.
  } catch { /* 404 means no zone for this Site, which is the ordinary case */ }
}

watch(() => editing.value?.site_id, (siteId) => loadManagedDns(siteId), { immediate: true });
const managedMail = computed(() => mailSummary(managedReview.value));
// Read from the ZONE first: after a reload the live summary is gone and only the stored verdict remains,
// and the whole point of this notice is that it is still there the second time they look at the screen.
const managedCannotVerify = computed(() =>
  managedZone.value?.review?.cannot_verify || managedReview.value?.cannot_verify || []);
const managedSteps = computed(() =>
  nameserverInstructions(dnsProvider.value, domainForm.domain || editing.value?.hosting?.custom_domain || ""));
const managedWaiting = computed(() => waitingMessage(managedWaitedFor.value));

function confirmManagedDns() {
  // Re-runs the comparison and records the confirmation together: agreeing to what we found five
  // minutes ago is not the same as agreeing to what is there now.
  return startManagedDns(false, true);
}

/**
 * Reads live DNS and stops. Creates nothing -- the verdict decides what we then OFFER.
 *
 * Runs when the domain is entered rather than behind a button, because the two choice cards are the
 * first thing a tenant reads and one of them said "Recommended". On an AWS-hosted domain that
 * recommended the one route we were always going to refuse, and the tenant only found out after
 * choosing it. A recommendation made before the check is not a recommendation.
 */
async function readMyDns(domain) {
  const name = domain || domainForm.domain;
  if (!name || !name.includes(".") || !editing.value?.site_id) return;
  const token = ++detectionLookup;
  domainChecking.value = true;
  try {
    const res = await store.startManagedDns(editing.value.site_id, name);
    if (token !== detectionLookup) return;        // a later keystroke already won
    managedDetection.value = res;
    // DOES IT EXIST, THEN EVERYTHING ELSE. These two lookups used to run side by side from the watcher,
    // and the browser's own DoH call is faster than our round trip -- so a nonsense domain painted
    // "we can't tell whether your DNS provider can point a root domain at an external host" and then
    // retracted it a moment later in favour of "We cannot find this domain". Asking about the DNS
    // provider of a name that is not registered is a question with no subject.
    // AWAITED, so "Checking this domain's DNS…" covers both lookups rather than clearing between them
    // and leaving the panel blank while the second one runs.
    if (res?.reason !== "undelegated") await detectDnsProvider(name, { advise: true });
  } catch (err) {
    if (token !== detectionLookup) return;
    // Deliberately NOT surfaced as an error: this runs while someone is typing, and a failed lookup
    // means only that we cannot offer managed DNS yet -- the ordinary custom-domain route is untouched.
    managedDetection.value = null;
    // Detection unavailable, so nothing contradicts the apex advice: fall back to offering it.
    await detectDnsProvider(name, { advise: true });
  } finally {
    if (token === detectionLookup) domainChecking.value = false;
  }
}

/** The explicit second step. Only reachable when the read said this domain is safe to move. */
async function importManagedDns() {
  managedError.value = "";
  managedBusy.value = true;
  try {
    const res = await store.startManagedDns(editing.value.site_id, domainForm.domain, { import: true });
    managedZone.value = res.zone || null;
    managedReview.value = res.review || null;
    managedNameServers.value = res.name_servers || [];
    managedDetection.value = null;
  } catch (err) {
    managedError.value = err?.message || "Could not import this domain's DNS.";
  } finally {
    managedBusy.value = false;
  }
}

/** Backing out of the read. No zone exists yet, so there is nothing to stop -- only something to forget. */
function cancelDetection() {
  managedDetection.value = null;
  managedError.value = "";
}

/** Turned away by the read: the other route is the answer, so take them straight there. */
function keepOwnDns() {
  managedDetection.value = null;
  managedError.value = "";
  dnsChoice.value = "own";
}

async function startManagedDns(repair = false, confirm = false) {
  managedError.value = "";
  managedBusy.value = true;
  try {
    const res = await store.startManagedDns(editing.value.site_id, domainForm.domain, { repair, confirm });
    managedZone.value = res.zone || null;
    managedReview.value = res.review || null;
    managedNameServers.value = res.name_servers || [];
    // Same here: the nameservers are shown, and the tenant says when they have set them.
  } catch (err) {
    managedError.value = err?.message || "Could not start managed DNS.";
  } finally {
    managedBusy.value = false;
  }
}

function stopManagedWatching() {
  clearInterval(managedPoll);
  managedPoll = 0;
  managedWatching.value = false;
}

function beginManagedPolling() {
  managedWatching.value = true;
  clearInterval(managedPoll);
  managedStartedAt = managedStartedAt || Date.now();
  // Every 15s. The delegation landed in 3m30s on the first live run, so this is a handful of calls --
  // and it STOPS at `live`, because a poll that runs forever on a forgotten tab is a cost nobody sees.
  managedPoll = setInterval(pollManagedDns, 15000);
  pollManagedDns();
}

async function pollManagedDns() {
  const domain = managedZone.value?.domain;
  if (!domain) return;
  managedWaitedFor.value = Math.round((Date.now() - managedStartedAt) / 1000);
  try {
    const res = await store.managedDnsStatus(editing.value.site_id, domain);
    managedZone.value = res.zone || managedZone.value;
    managedChecks.value += 1;
    if (res.status === "active") {
      stopManagedWatching();
      // Re-read the SITE too: activation attaches the domain to it server-side, and without this the
      // panel keeps rendering from a copy taken before that happened.
      await store.load();
      const fresh = store.sites.find((site) => site.site_id === editing.value?.site_id);
      if (fresh) editing.value = { ...fresh };
    }
  } catch { /* a failed poll is a poll; the next one answers */ }
}

async function leaveManagedDns() {
  managedBusy.value = true;
  managedError.value = "";
  try {
    const res = await store.stopManagedDns(editing.value.site_id, managedZone.value.domain);
    // The zone file is the exit this feature promises, so it is handed over as a file rather than shown
    // in a box someone has to select and copy correctly.
    const blob = new Blob([res.zone_file || ""], { type: "text/plain" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `${managedZone.value.domain}.zone`;
    link.click();
    URL.revokeObjectURL(link.href);
    managedRestoreTo.value = res.restore_name_servers || [];
    managedLeft.value = true;
    managedZone.value = null;
    managedReview.value = null;
    managedDetection.value = null;
    dnsChoice.value = "";
    domainForm.domain = "";
    // The Site is detached server-side now, so re-read it -- otherwise the panel keeps rendering the
    // connected branch for a domain it no longer has.
    await store.load();
    const fresh = store.sites.find((site) => site.site_id === editing.value?.site_id);
    if (fresh) editing.value = { ...fresh };
  } catch (err) {
    managedError.value = err?.message || "Could not release this domain.";
  } finally {
    managedBusy.value = false;
  }
}
const managedRestoreTo = ref([]);
// Separate from the list, because an EMPTY list is itself something to report -- the banner has to
// appear either way once they have left.
const managedLeft = ref(false);

onBeforeUnmount(() => clearInterval(managedPoll));
const domainBusy = ref(false);
const domainError = ref("");

const homepagePick = ref("");
const homepageBusy = ref(false);
const homepageError = ref("");
async function setAsHomepage() {
  if (!homepagePick.value || !editing.value) return;
  homepageBusy.value = true;
  homepageError.value = "";
  try {
    const site = await store.setHomepage(editing.value.site_id, homepagePick.value, editing.value.tenant_id);
    editing.value = { ...site };
    homepagePick.value = "";
  } catch (error) {
    homepageError.value = error.message || "Failed to set homepage.";
  } finally {
    homepageBusy.value = false;
  }
}

const attachForm = reactive({ pageId: "", slug: "" });
// A Site route path: lowercase, hyphen-separated, one leading slash. Mirrors what the handler now does
// to whatever arrives, so the two cannot disagree about the address being created. A trailing hyphen is
// kept WHILE TYPING -- stripping it would fight someone midway through "gift-guide", turning each
// keystroke after the hyphen into a new word boundary they have to re-type.
function slugPath(value) {
  const raw = String(value || "").replace(/^\/+/, "");
  if (!raw) return "";
  // Per SEGMENT: a category page lives at `/category/supplements`, and folding the separator into a
  // hyphen would quietly move every nested page to a new address.
  const trailing = /[^a-z0-9/]$/.test(raw) ? "-" : "";
  const parts = raw.split("/").map((part) => sanitizeSlug(part, "")).filter(Boolean);
  if (!parts.length) return "";
  return "/" + parts.join("/") + trailing + (raw.endsWith("/") && parts.length ? "/" : "");
}
const attachBusy = ref(false);
const attachError = ref("");
// A category page carries a catalog_grid section with a category key; attach it as page_type=category so the
// renderer/breadcrumbs treat it right. Everything else attaches as a landing page.
function categoryOfPage(page) {
  const grid = (page?.sections || []).find((s) => s && s.type === "catalog_grid" && s.category);
  return grid ? String(grid.category) : "";
}
async function attachPage() {
  if (!attachForm.pageId || !attachForm.slug || !editing.value) return;
  attachBusy.value = true;
  attachError.value = "";
  try {
    const page = pages.value.find((p) => p.page_id === attachForm.pageId) || {};
    const category = categoryOfPage(page);
    const site = await store.attachPage(
      editing.value.site_id,
      { pageId: attachForm.pageId, slug: attachForm.slug, pageType: category ? "category" : "landing", category, label: page.name },
      editing.value.tenant_id,
    );
    editing.value = { ...site };
    attachForm.pageId = "";
    attachForm.slug = "";
  } catch (error) {
    attachError.value = error.message || "Failed to attach the page.";
  } finally {
    attachBusy.value = false;
  }
}
const domainDiagnostics = ref({});
// A connected domain gets the same treatment: the picker should open on the right provider rather than
// on route53-by-default, which is what made a stale default dangerous in the first place.
watch(() => editing.value?.hosting?.custom_domain, (domain) => {
  providerDetected.value = false;
  if (domain) detectDnsProvider(domain);
}, { immediate: true });

const dnsProviders = DNS_PROVIDERS;
// LIVE-MODE only, and the reason is reputational, not infrastructural (corrected 2026-10-23). This read
// "production/Live-only (single prod edge Worker)", which was never quite true and is now plainly false:
// the setup script provisions a Worker per environment and sandbox has carried its own Cloudflare zone
// (jbay.be, fallback origin domains.jbay.be) since 2026-10-23. A sandbox Site CAN serve a real domain.
// What must not is a TEST-MODE Site: it would present test pages as a real business, and that is a
// reputation the tenant cannot get back. The server enforces it — _reject_non_live_site reads the SITE's
// stripe_mode — so this only hides a control the API would refuse.
const customDomainsEnabled = computed(() => getStripeMode() === "live");
function customDomainLabel(site) {
  // "Not connected" is only true-and-useful on a Live Site. On a TEST-MODE Site it reads as an invitation
  // to connect something the server refuses (custom_domains_live_only), so say why instead. (Said "sandbox
  // Site": sandbox is a SILO, and a sandbox deployment serves live-mode Sites too — stripe_link/silo.py.)
  if (site.hosting?.custom_domain) return site.hosting.custom_domain;
  // "Live mode only", not "Live environment only": environment is the DEPLOYMENT in this codebase.
  return customDomainsEnabled.value ? "Not connected" : "Live mode only";
}
const dnsProvider = ref("route53");
// Detected from the domain's own nameservers rather than guessed. The picker stays editable: detection
// is guidance, and a tenant mid-migration may know better than their current NS records do.
const providerDetected = ref(false);
const connectAdvice = ref(null);
let providerLookup = 0;

async function detectDnsProvider(domain, { advise = false } = {}) {
  const token = ++providerLookup;
  const detected = detectProvider(await lookupNameservers(domain));
  if (token !== providerLookup) return;          // a later keystroke already won
  if (detected) {
    dnsProvider.value = detected;
    providerDetected.value = true;
  }
  // ONLY WHEN ASKED. This used to assign `null` on the else branch, so the other caller -- the watcher
  // that detects the provider for an ALREADY-CONNECTED domain -- silently wiped advice about the domain
  // being typed. Both calls share `providerLookup`, so whichever landed second won, and after a
  // successful managed run the connected-domain watcher always landed second: the apex warning simply
  // never appeared again. Found by someone looking for it on purpose, 2026-10-26.
  // DETECTED, never the fallback. `dnsProvider` defaults to "route53" and is a PREFERENCE -- it seeds
  // the instructions dropdown and the tenant can change it. Falling back to it here turned that default
  // into a factual claim about someone else's domain: conflictcenter.org, on Bluehost, was told its apex
  // "can't be pointed at an external host from AWS Route 53". Every provider outside the nine NS
  // patterns got the same message, and so did a domain typed before any lookup had run.
  //
  // Unknown now means silent, which is the direction the APEX_INCAPABLE table is already documented to
  // fail in: a tenant looks for an ALIAS option and does not find one, rather than being told to give
  // up a root domain that would have worked.
  if (advise) connectAdvice.value = apexAdvice(domain, detected);
}

let adviceTimer = 0;
watch(() => domainForm.domain, (domain) => {
  connectAdvice.value = null;
  // A verdict is about ONE domain. Editing the box after reading would otherwise leave "safe to move"
  // sitting above a different name than the one it was decided for.
  managedDetection.value = null;
  clearTimeout(adviceTimer);
  if (!domain || !domain.includes(".")) return;
  // Debounced: this runs while someone is typing a domain name, one lookup per pause rather than per key.
  domainChecking.value = true;
  // One call, not two in parallel. `readMyDns` runs the provider lookup itself once it knows the domain
  // is real, which is the only order in which the two answers cannot contradict each other on screen.
  adviceTimer = setTimeout(() => readMyDns(domain), 600);
});
const openStep = ref(0);
const copied = ref("");
const providerFqdn = computed(() => (dnsProviders.find((p) => p.id === dnsProvider.value) || {}).fqdn);
const providerLabel = computed(() => (dnsProviders.find((p) => p.id === dnsProvider.value) || {}).label);
const providerTip = computed(() =>
  providerFqdn.value
    ? "Enter the full Name exactly as shown (including your domain)."
    : `${providerLabel.value} adds your domain automatically — enter only the Name shown (the part before your domain).`,
);

const displayRecords = computed(() => {
  const domain = editing.value?.hosting?.custom_domain || "";
  const steps = dnsRecordSteps(editing.value?.domain_provisioning?.dns_records || [],
                               { domain, providerId: dnsProvider.value });
  // The optional tail step: make the apex land here. Appended rather than mixed in, because it is not a
  // record we asked Cloudflare for and carries no pass/fail -- a badge on it would read as a failure on
  // something the tenant was told was optional.
  const redirect = apexRedirectStep(domain, dnsProvider.value,
                                    editing.value?.domain_provisioning?.dns_target);
  const rows = steps.map((step) => {
    // Diagnostics are keyed by the record's real hostname, so a grouped step reads the one verdict that
    // covers it -- the apex check asks whether the name answers with A/AAAA, not with which address.
    const diag = domainDiagnostics.value[step.recordName];
    const resolved = diag ? diag.resolved : null;
    return {
      ...step,
      stepLabel: step.isSsl ? "SSL certificate" : step.isOwnership ? "Prove ownership" : "Point your domain",
      badgeClass: resolved === true ? "ok" : resolved === false ? "bad" : "idle",
      badgeIcon: resolved === true ? "✓" : resolved === false ? "!" : "•",
      statusText: resolved === true ? "Detected" : resolved === false ? (diag.note || "Not found yet") : "",
    };
  });
  return redirect ? [...rows, { ...redirect, badgeClass: "idle", badgeIcon: "+", statusText: "Optional",
                                values: [], type: "", displayName: "" }] : rows;
});

// An apex domain (example.com) can't hold a plain CNAME. Guidance depends on the provider (§2.6b).
const isApexDomain = computed(() =>
  (editing.value?.domain_provisioning?.dns_records || []).some((rec) => rec.apex),
);
const apexHint = computed(() => {
  if (!isApexDomain.value) return "";
  const usingA = (editing.value?.domain_provisioning?.dns_records || []).some((rec) => rec.apex && (rec.type === "A" || rec.type === "AAAA"));
  // Only reachable with apex proxying configured. It is NOT, and plain A records at shared addresses do
  // not work — Cloudflare refuses to activate a hostname that is pointed at it rather than resolving
  // through it (coderbay.net, 2026-10-23). See deploy.sh's CloudflareApexIpv4 comment.
  if (usingA) return "Your root domain uses plain A/AAAA records below — these work on any provider, including Route 53.";
  const byProvider = {
    cloudflare: "At the root (@), add a CNAME to the target below — Cloudflare flattens it automatically at the apex.",
    azure: "Azure DNS alias records only point at Azure resources, so a root domain can't be pointed at an external host like ours. Connect www.yourdomain instead, or move DNS to a provider with CNAME flattening, ALIAS or ANAME.",
    googlecloud: "Cloud DNS does support ALIAS at the root — but only through gcloud or the API, not the Cloud console. Create an ALIAS record at the apex pointing to the target below. It can't be combined with DNSSEC on the same zone.",
    route53: "Route 53 can't point a root domain at an external host like ours, and there is no workaround at Route 53 itself. Either connect www.yourdomain instead (it works today, and you can redirect the root to it), or move DNS to a provider with CNAME flattening, ALIAS or ANAME — Cloudflare's own DNS is free and does it.",
    godaddy: "GoDaddy can't point a root domain at an external host. Connect www.yourdomain instead, or move DNS to a provider with CNAME flattening, ALIAS or ANAME.",
    namecheap: "At the root (@), add an ALIAS record pointing to the target below — Namecheap supports ALIAS on BasicDNS, FreeDNS and PremiumDNS. Delete any A, AAAA, CNAME or URL-redirect record on @ first; they conflict.",
  };
  return byProvider[dnsProvider.value] || "At the root (@), add an ALIAS or ANAME record pointing to the target below — a plain CNAME is not allowed at the apex. Providers that support it include Cloudflare, Namecheap, DNSimple, DNS Made Easy, NS1 and Porkbun.";
});

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    copied.value = text;
    setTimeout(() => { if (copied.value === text) copied.value = ""; }, 1500);
  } catch { /* clipboard unavailable */ }
}
const DOMAIN_STATUS_LABELS = { active: "Connected & verified", pending_dns: "Waiting for DNS", pending_ssl: "Issuing certificate", failed: "Verification failed" };
const siteHasHomepage = computed(() => !!(editing.value?.pages || {})["/"]);
const domainStatusLabel = computed(() => {
  if (editing.value?.hosting?.verification?.verified) return "Connected & verified";
  return DOMAIN_STATUS_LABELS[editing.value?.domain_provisioning?.status] || "Pending verification";
});

async function connectDomain() {
  domainError.value = "";
  domainBusy.value = true;
  try {
    editing.value = await store.connectDomain(editing.value.site_id, domainForm.domain, domainForm.homepage);
    domainForm.domain = "";
    domainForm.homepage = "";
  } catch (error) {
    domainError.value = error.message || "Failed to connect domain.";
  } finally {
    domainBusy.value = false;
  }
}

async function checkDomain() {
  domainError.value = "";
  domainBusy.value = true;
  try {
    const { site, status, hint, diagnostics } = await store.checkDomain(editing.value.site_id);
    editing.value = site;
    domainDiagnostics.value = Object.fromEntries((diagnostics || []).map((d) => [d.name, d]));
    if (status !== "active") domainError.value = hint || "Not verified yet — DNS changes can take a while to propagate. Try again shortly.";
  } catch (error) {
    domainError.value = error.message || "Failed to verify domain.";
  } finally {
    domainBusy.value = false;
  }
}

async function disconnectDomain() {
  domainError.value = "";
  domainBusy.value = true;
  try {
    editing.value = await store.disconnectDomain(editing.value.site_id);
  } catch (error) {
    domainError.value = error.message || "Failed to disconnect domain.";
  } finally {
    domainBusy.value = false;
  }
}

const orgPhoneError = computed(() => phoneError(form.org.telephone));
// THE CAP, in the three forms the screen needs (plans/SITE_AS_BUSINESS_IDENTITY.md §P5). The server
// resolves it -- `site_cap` on the /sites response -- rather than the client re-deriving it from a plan,
// so what the screen says and what the gate enforces cannot drift apart.
const capIsFull = computed(() => {
  const cap = store.siteCap || {};
  return !cap.unlimited && typeof cap.remaining === "number" && cap.remaining <= 0;
});
// "2 of 3 Sites used" reads as a budget; it is deliberately shown at every level rather than only when
// full, because a limit a tenant only learns about at the moment of refusal is the thing being fixed.
const capLabel = computed(() => {
  const cap = store.siteCap || {};
  if (cap.unlimited || typeof cap.allowance !== "number") return "";
  const noun = cap.allowance === 1 ? "Site" : "Sites";
  return `${cap.used} of ${cap.allowance} ${noun} used on this plan, in this mode.`;
});
const capFullReason = computed(() =>
  capIsFull.value
    ? "You have used every Site your plan includes in this mode. Archive one you are not using, or upgrade."
    : "");

const canCreate = computed(() => !store.saving && createAvailable.value && !capIsFull.value);

// WHY the save is blocked, or "" when it is not. Printed beside the button, because a disabled button in
// a long scrolled modal is indistinguishable from a broken one: the phone error renders up in Business and
// `formError` at the very top, so a tenant working at the footer saw a solid-looking button do nothing.
//
// An UNCHECKED address no longer blocks. `available` starts false and only turns true ~350ms after an
// async round trip, and stays false forever when the field is empty -- so the whole Site was unsavable
// until a check the tenant never asked for happened to succeed. Only a check that actually came back
// NEGATIVE blocks now, which is the thing worth refusing over (reported 2026-11-05).
// A Site with premises typed as something that has none. Derived from the CURRENT form rather than
// stored as a notification, so it withdraws itself the moment the type is corrected -- a stored notice
// would outlive its cause (`feedback_a_notice_must_mirror_its_predicate`).
const NON_LOCAL_TYPES = ["OnlineStore", "Organization"];
const localTypeMismatch = computed(() => {
  const org = form.org || {};
  if (!NON_LOCAL_TYPES.includes(org.entity_type)) return false;
  return !!String((org.address || {}).street || "").trim();
});

const saveEditBlockedReason = computed(() => {
  // Required, not defaulted. An unanswered question is better than a wrong answer nobody was asked.
  if (!String((form.org || {}).entity_type || "").trim()) {
    return "Choose a business type — it decides whether your pages carry local-business signals.";
  }
  if (orgPhoneError.value) return orgPhoneError.value;
  if (editCheck.state.checking) return "Checking that store address…";
  if (editCheck.state.checked && !editCheck.state.available) {
    return editCheck.state.reason || "That store address isn't available.";
  }
  return "";
});
const canSaveEdit = computed(() => !store.saving && !saveEditBlockedReason.value);

async function loadPages() {
  try {
    const body = await apiRequest("/pages");
    pages.value = Array.isArray(body.pages) ? body.pages : [];
  } catch {
    pages.value = [];
  }
}

async function reload() {
  await Promise.all([store.load(), loadPages()]);
}

function pickEdit(value) {
  form.subdomain = value;
  editCheck.check(value, editing.value?.site_id);
}

function defaultCreateSelection() {
  // First-ever Site sweeps in every page (unchanged one-click onboarding); an additional Site starts empty
  // so the tenant deliberately picks — the natural path to a one-page Site.
  return store.sites.length ? [] : pages.value.filter((p) => !claimedBy(p.page_id)).map((p) => p.page_id);
}

function startCreate() {
  creating.value = true;
  formError.value = "";
  createName.value = "";
  createSubdomain.value = "";
  createAvailable.value = false;
  createNormalized.value = "";
  createPageIds.value = defaultCreateSelection();
}

function cancelCreate() {
  creating.value = false;
  formError.value = "";
}

async function createSite() {
  formError.value = "";
  const chosen = new Set(createPageIds.value);
  const selectedPages = pages.value.filter((p) => chosen.has(p.page_id) && !claimedBy(p.page_id));
  const business = { ...profileStore.business, name: createName.value || profileStore.business.name };
  try {
    await store.createDefault(selectedPages, business, createNormalized.value || createSubdomain.value);
    creating.value = false;
  } catch (error) {
    formError.value = error.message || "Failed to create site.";
  }
}

async function confirmRemovePage() {
  const pending = pendingRemovePage.value;
  if (!pending) return;
  await removePage(pending.page_id);
  if (!removeError.value) pendingRemovePage.value = null;
}

async function removePage(pageId) {
  removeError.value = "";
  removeBusy.value = pageId;
  try {
    editing.value = await store.detachPage(editing.value.site_id, pageId, editing.value.tenant_id);
  } catch (error) {
    removeError.value = error.message || "Failed to remove page.";
  } finally {
    removeBusy.value = "";
  }
}

function openEdit(site) {
  editing.value = site;
  cancelSiteEmailVerification();   // a fresh Site must not inherit the last one's in-flight code step
  domainError.value = "";
  domainDiagnostics.value = {};
  domainForm.domain = "";
  domainForm.homepage = "";
  const org = site.organization || {};
  const address = org.address || {};
  form.name = site.name || "";
  form.subdomain = (site.hosting?.platform_hostname || "").split(".")[0] || "";
  // Blank when unset rather than pre-filled with the subdomain label: the fallback is what the URL USES, not
  // a value the tenant chose, and showing it as chosen would freeze it the next time they saved.
  form.creatorUsername = site.hosting?.creator_username || "";
  creatorAvailable.value = true;
  creatorNormalized.value = form.creatorUsername;
  form.org = {
    // Deliberately NOT defaulted on load either. An existing Site with no type is exactly the case that
    // was silently non-local; re-applying "OnlineStore" here would hide it again on the one screen where
    // the tenant could fix it.
    name: org.name || "", legal_name: org.legal_name || "", entity_type: org.entity_type || "",
    brands: Array.isArray(org.brands) ? [...org.brands] : [],
    // Strings in the form, because a <select> option value is a string and `null` and 0 would both be
    // falsy — "" is "inherit" and "0" is midnight, which are different answers.
    timezone: org.timezone || "",
    shipping_cutoff_hour: org.shipping_cutoff_hour === null || org.shipping_cutoff_hour === undefined
      ? "" : String(org.shipping_cutoff_hour),
    business_type: org.business_type || "",
    description: org.description || "", telephone: org.telephone || "", email: org.email || "",
    address: { locality: address.locality || "", region: address.region || "", street: address.street || "", postal_code: address.postal_code || "", country: address.country || "US" },
    place_id: org.place_id || "", gbp_url: org.gbp_url || "", review_destination: org.review_destination || "",
    geo: { latitude: org.geo?.latitude ?? "", longitude: org.geo?.longitude ?? "" },
    opening_hours: (org.opening_hours || []).map((h) => ({ days: [...(h.days || [])], opens: h.opens || "", closes: h.closes || "" })),
    // verification is read-only here: it is server-owned, and the badge reports it rather than setting it.
    same_as: (org.same_as || []).map((e) => ({ url: e.url || "", verification: e.verification || null })),
  };
  socialHostError.value = "";
  const seo = site.seo || {};
  form.seo = { google_site_verification: seo.google_site_verification || "", bing_site_verification: seo.bing_site_verification || "",
               pinterest_site_verification: seo.pinterest_site_verification || "" };
  form.seo_enabled = site.indexing?.seo_enabled !== false;  // default on
  editCheck.check(form.subdomain, site.site_id);
}

async function saveEdit({ keepOpen = false } = {}) {
  formError.value = "";
  let doc;
  try {
    doc = buildEditDocument();
  } catch (error) {
    // Everything below used to run OUTSIDE the try, so one bad value anywhere in the form threw before
    // the request was made: no network call, no message, and a Save button that simply did nothing. A
    // dead control with no explanation is the failure this dialog has now hit twice.
    formError.value = `This Site could not be prepared for saving: ${error.message || error}`;
    if (keepOpen) throw error;
    return;
  }
  try {
    const saved = await store.save(doc);
    // keepOpen: the link check saves first so it runs against stored data, then keeps editing so the
    // tenant sees the badges update in place rather than being thrown back to the list.
    if (keepOpen) editing.value = saved || editing.value;
    else editing.value = null;
  } catch (error) {
    formError.value = error.message || "Failed to save site.";
    if (keepOpen) throw error;
  }
}

function buildEditDocument() {
  const brands = [...new Set((form.org.brands || []).map((b) => String(b || "").trim()).filter(Boolean))];
  const organization = {
    ...editing.value.organization,
    name: form.org.name || undefined,
    // Trimmed and de-duplicated here rather than refused by the validator: the validator accepts whatever
    // `business.brands` accepted, so that a migration cannot fail on its own data. Omitted entirely when
    // empty, so a Site nobody has given brands keeps the shape it had.
    brands: brands.length ? brands : undefined,
    timezone: form.org.timezone || undefined,
    // `|| undefined` would eat midnight: hour 0 is a real choice and "" is the only "inherit".
    shipping_cutoff_hour: form.org.shipping_cutoff_hour === "" ? undefined
      : Number(form.org.shipping_cutoff_hour),
    legal_name: form.org.legal_name || undefined,
    entity_type: form.org.entity_type || undefined,
    business_type: form.org.business_type || undefined,
    description: form.org.description || undefined,
    telephone: form.org.telephone ? normalizeE164(form.org.telephone) : undefined,
    email: form.org.email || undefined,
    address: Object.fromEntries(Object.entries(form.org.address).filter(([, v]) => v)),
    place_id: form.org.place_id || undefined,
    gbp_url: form.org.gbp_url || undefined,
    review_destination: form.org.review_destination || undefined,
    geo: geoForSave(form.org.geo),
    opening_hours: hoursForSave(form.org.opening_hours),
    same_as: sameAsForSave(form.org.same_as),
  };
  // Preserve any existing seo fields (title_suffix, indexnow_key) and overlay the editable verification tokens.
  const seo = Object.fromEntries(Object.entries({
    ...editing.value.seo,
    google_site_verification: form.seo.google_site_verification || undefined,
    bing_site_verification: form.seo.bing_site_verification || undefined,
    pinterest_site_verification: form.seo.pinterest_site_verification || undefined,
  }).filter(([, v]) => v !== undefined && v !== ""));
  const doc = {
    ...editing.value,
    name: form.name || editing.value.name,
    hosting: {
      ...editing.value.hosting,
      platform_subdomain: form.subdomain || undefined,
      creator_username: form.creatorUsername || undefined,
    },
    // `pruneEmpty`, not a copy of it. The copy that lived here tested `typeof v === "object"` without
    // excluding `null` first, so `Object.keys(null)` threw on any Site carrying a null value -- and
    // `email_verification: null` is written by the server itself. Every save of such a Site died here,
    // before any request, silently. `email_verification` is server-owned anyway (sites.py restores it
    // from the stored document), so dropping it on the way up changes nothing.
    organization: pruneEmpty(organization),
    seo: Object.keys(seo).length ? seo : undefined,
    // Search visibility toggle (default on). Persisted on indexing alongside the computed eligibility; the
    // backend re-renders the pages when it flips (robots + storefront chrome are baked into each artifact).
    indexing: { ...editing.value.indexing, seo_enabled: form.seo_enabled },
  };
  if (!doc.seo) delete doc.seo;
  return doc;
}

function availabilityText(state) {
  if (!state.input) return "";
  if (state.checking) return "Checking availability…";
  // Said out loud, and said as what it is. The check not running is not the address being taken, and the
  // tenant can still save -- so this reads as a note, not a refusal.
  if (state.failed) return `Could not check this address (${state.reason}). You can still save.`;
  if (!state.checked) return "";
  if (state.available) return `✓ ${state.hostname} is available`;
  return `✗ ${state.reason}`;
}
function availabilityClass(state) {
  if (state.checking || state.failed || !state.checked || !state.input) return "field-note";
  return state.available ? "subdomain-ok" : "subdomain-bad";
}

function canonicalHost(site) {
  return site.hosting?.type === "custom" && site.hosting?.custom_domain ? site.hosting.custom_domain : site.hosting?.platform_hostname;
}
// The Site's live, navigable store URL: a verified custom domain if connected, else its free platform host
// ({label}.jbay.uk / .jbay.be), which now serves in both environments (plans/PLATFORM_HOSTNAME_SERVING.md P3).
const ELIGIBILITY_LABELS = { eligible: "Indexed", pending: "Indexing pending", blocked: "Not indexed", revoked: "Indexing revoked" };
function indexLabel(site) {
  if (site.status === "archived") return "Archived";
  return ELIGIBILITY_LABELS[site.indexing?.eligibility] || "Not indexed";
}
// Four states, four readings. It used to be binary -- green when eligible, RED for everything else -- so a
// Site that simply has not connected a custom domain yet, which is every free Site and not a problem at all,
// wore the same alarm colour as a closed one. Colour is the whole message on a pill.
function indexClass(site) {
  if (site.status === "archived") return "archived";             // red: closed
  const state = site.indexing?.eligibility;
  if (state === "eligible") return "active";                     // green: indexed
  if (state === "pending") return "pending";                     // beige: on its way, nothing wrong
  if (state === "revoked") return "archived";                    // red: Stripe restricted, needs action
  return "inactive";                                             // grey: the ordinary free-address state
}
function indexReason(site) {
  if (site.status === "archived") return "This Site is closed — it has stopped serving and visitors see a page-not-found. Its addresses and usernames are still reserved to you; reactivate anytime to bring it back.";
  const state = site.indexing?.eligibility;
  if (state === "eligible") return "This Site is eligible for search indexing.";
  if (state === "revoked") return "Indexing was revoked because your Stripe account is restricted. Resolve it in Stripe to restore eligibility.";
  if (state === "pending") return "Almost there — search indexing needs both a verified custom domain and a verified Stripe Connect account.";
  return "Search indexing requires a verified custom domain and a verified Stripe Connect account. On the free address a Site is never indexed.";
}

// Archiving a Site de-indexes all its pages — noindex,nofollow,noarchive, unconditionally: it is the FIRST
// branch of page_robots_directive, ahead of mode, eligibility and everything else. (Said "in prod", which
// named the wrong axis and implied a gate that is not there.) Robots are baked into each
// published artifact at publish time, so flipping the status must ALSO re-render the Site's published pages —
// orchestrated here (same pattern as attach/detach), reusing the publish endpoint.
const pendingArchive = ref("");   // "archive" | "unarchive" while the confirm dialog is open
const archiveBusy = ref(false);
const archiveError = ref("");

async function republishSitePages(site) {
  const pageIds = new Set(Object.values(site.pages || {}).map((e) => e && e.page_id).filter(Boolean));
  if (!pageIds.size) return 0;
  const body = await apiRequest("/pages");
  const targets = (Array.isArray(body.pages) ? body.pages : []).filter((p) => pageIds.has(p.page_id) && p.status === "published");
  let count = 0;
  for (const page of targets) {
    try {
      await apiRequest("/pages", { method: "POST", body: page });  // re-render with the fresh Site status
      count += 1;
    } catch { /* best-effort per page — one failure shouldn't abort the rest */ }
  }
  return count;
}

async function confirmArchive() {
  const archived = pendingArchive.value === "archive";
  const site = editing.value;
  archiveError.value = "";
  archiveBusy.value = true;
  try {
    const saved = await store.setStatus(site, archived ? "archived" : "active");  // flip status first
    editing.value = saved;
    const n = await republishSitePages(saved);                                    // then re-render its live pages
    store.message = archived
      ? `${saved.name} archived — ${n} published page${n === 1 ? "" : "s"} de-indexed.`
      : `${saved.name} reactivated — ${n} page${n === 1 ? "" : "s"} re-published.`;
    pendingArchive.value = "";
    editing.value = null;
  } catch (err) {
    archiveError.value = err.message || "Failed to update the Site.";
    pendingArchive.value = "";
  } finally {
    archiveBusy.value = false;
  }
}

onMounted(async () => {
  await profileStore.ensureLoaded();
  await reload();
  if (store.loaded && !store.sites.length) {
    createPageIds.value = defaultCreateSelection();
    // Seed the Site name from the business profile; StoreAddressField derives + checks the address from it.
    if (!createName.value && profileStore.business?.name) createName.value = profileStore.business.name;
  }
});
</script>

<style scoped>
/* All colors come from the app's theme tokens (--panel/--bg/--text/--line/--accent) — never hardcode a
   surface color. (The old .theme-live dark theme was retired 2026-08-27; the Live/Test pill is the env signal.) */
.copy-replace-warning {
  color: var(--danger, #c0392b);
}
.homepage-picker {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.homepage-picker select {
  flex: 1 1 12rem;
}
.homepage-picker .attach-slug {
  flex: 0 1 10rem;
}
.subdomain-input {
  display: flex;
  align-items: stretch;
  border: 1px solid var(--line-strong);
  border-radius: 8px;
  overflow: hidden;
}
.subdomain-input input {
  border: none;
  border-radius: 0;
  flex: 1 1 auto;
  min-width: 0;
}
.subdomain-input input:focus {
  outline: none;
}
.subdomain-input:focus-within {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft);
}
.subdomain-suffix {
  display: flex;
  align-items: center;
  padding: 0 0.75rem;
  background: var(--bg);
  color: var(--muted);
  font-family: ui-monospace, monospace;
  white-space: nowrap;
}
.subdomain-suggestions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.4rem;
  margin-top: 0.35rem;
}
.subdomain-chip {
  border: 1px solid var(--line-strong);
  background: var(--bg);
  color: var(--text);
  border-radius: 999px;
  padding: 0.15rem 0.7rem;
  font-family: ui-monospace, monospace;
  font-size: 0.85em;
  cursor: pointer;
}
.subdomain-chip:hover {
  border-color: var(--accent);
  color: var(--accent);
}
.dns-provider-row {
  display: flex;
  align-items: center;
  gap: 0.6rem;
  margin: 0.3rem 0 0.6rem;
  font-size: 1.3rem;
  font-weight: 600;
}
.dns-provider-row select {
  flex: 0 0 auto;
  width: auto;
  padding: 0.3rem 0.6rem;
}
.dns-accordion {
  border: 1px solid var(--line-strong);
  border-radius: 8px;
  overflow: hidden;
}
.dns-step + .dns-step {
  border-top: 1px solid var(--line-strong);
}
.dns-step-header {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 0.7rem;
  padding: 0.7rem 0.9rem;
  background: none;
  border: none;
  cursor: pointer;
  text-align: left;
  font-size: 1.35rem;
  color: var(--text);
}
.dns-step-header:hover { background: var(--accent-soft); }
.dns-step-title { font-weight: 600; flex: 1 1 auto; }
.dns-step-status { font-size: 1.2rem; color: var(--muted); }
.dns-chevron { color: var(--muted); }
.dns-badge {
  width: 1.7rem; height: 1.7rem; border-radius: 999px; flex: 0 0 auto;
  display: inline-flex; align-items: center; justify-content: center; font-size: 1.1rem; font-weight: 700;
}
.dns-badge.ok { background: #dcfce7; color: #15803d; }
.dns-badge.bad { background: #fee2e2; color: #b91c1c; }
.dns-badge.idle { background: var(--line); color: var(--muted); }
.dns-step-status.ok { color: #22c55e; }
.dns-step-status.bad { color: #f87171; }
.dns-step-body {
  display: none;
  padding: 0.2rem 0.9rem 0.9rem;
  background: var(--bg);
}
.dns-step.open .dns-step-body { display: block; }
.dns-field {
  display: flex;
  align-items: center;
  gap: 0.6rem;
  margin-top: 0.4rem;
}
.dns-field-label {
  flex: 0 0 3.6rem;
  font-size: 1.1rem;
  text-transform: uppercase;
  font-weight: 700;
  color: var(--muted);
}
.dns-chosen { display: flex; align-items: center; gap: 0.6rem; margin: 0.5rem 0; }
.link-button {
  background: none; border: none; padding: 0; cursor: pointer;
  color: var(--accent); font-weight: 600; font-size: inherit;
}
.link-button:hover { text-decoration: underline; }

.managed-waiting { display: flex; align-items: center; gap: 0.5rem; }
.managed-spinner {
  flex: 0 0 auto; width: 0.9rem; height: 0.9rem; border-radius: 50%;
  border: 2px solid var(--line-strong); border-top-color: var(--accent);
  animation: managed-spin 0.9s linear infinite;
}
@keyframes managed-spin { to { transform: rotate(360deg); } }
/* Someone watching a nameserver change for ten minutes does not need it animating at them. */
@media (prefers-reduced-motion: reduce) { .managed-spinner { animation: none; } }

/* Two routes, side by side, so neither reads as the fallback. */
.dns-choice { display: flex; gap: 0.8rem; margin: 0.6rem 0; flex-wrap: wrap; }
.dns-choice-card {
  flex: 1 1 15rem; text-align: left; cursor: pointer;
  display: flex; flex-direction: column; gap: 0.3rem;
  padding: 0.8rem 0.9rem; border: 1px solid var(--line-strong); border-radius: 8px;
  background: var(--panel); color: var(--text);
}
.dns-choice-card:hover { border-color: var(--accent); }
.dns-choice-card small { color: var(--muted); line-height: 1.45; }
.dns-choice-card em { font-style: normal; font-size: 1.1rem; color: var(--accent); font-weight: 600; }
.managed-dns { margin-top: 0.6rem; }
.managed-dns ul { margin: 0.4rem 0 0 1.1rem; }

/* A walkthrough, not a caption: give the steps room to be read one at a time. */
.step-line { margin-bottom: 0.55rem; line-height: 1.5; }
.step-line strong { color: var(--text); }

/* The CloudFront function, handed over rather than described. It scrolls on its own so a long line
   never widens the panel. */
.dns-code {
  margin-top: 0.5rem;
}
.dns-code pre {
  margin: 0 0 0.3rem;
  padding: 0.6rem 0.7rem;
  background: var(--panel);
  border: 1px solid var(--line-strong);
  border-radius: 6px;
  overflow-x: auto;
}
.dns-code code {
  font-family: ui-monospace, monospace;
  font-size: 1.1rem;
  color: var(--text);
  white-space: pre;
}

/* Never an outstanding task: this step is offered, not required, and the panel has to look like it. */
.dns-step-header.optional .dns-step-title { font-weight: 500; }
.dns-step-header.optional .dns-badge { opacity: 0.55; }

.apex-advice p { margin: 0 0 0.5rem; }
.apex-advice button { margin-top: 0.2rem; }

/* An apex record set holds several addresses. They are ONE record, so they stack inside one step rather
   than becoming a second "create a record" instruction the provider would refuse. */
.dns-values {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
}
.dns-value-row {
  display: flex;
  align-items: center;
  gap: 0.6rem;
}
/* Not a value to type: Route 53 wants the Name field left empty, and a copyable `@` is the mistake. */
.dns-blank {
  font-style: italic;
  color: var(--muted);
  background: none !important;
  border-style: dashed !important;
}
.dns-field code {
  flex: 1 1 auto;
  font-family: ui-monospace, monospace;
  background: var(--panel);
  color: var(--text);
  border: 1px solid var(--line-strong);
  border-radius: 6px;
  padding: 0.35rem 0.6rem;
  word-break: break-all;
  font-size: 1.25rem;
}
.copy-btn {
  flex: 0 0 auto;
  background: none;
  border: none;
  color: var(--accent);
  font-weight: 600;
  cursor: pointer;
  font-size: 1.2rem;
}
.copy-btn:hover { text-decoration: underline; }
.subdomain-ok {
  color: #22c55e;
  font-weight: 600;
}
.checkbox-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 400;
}
.checkbox-row input { width: auto; margin: 0; }
.checkbox-row.is-disabled { color: var(--muted); }
.checkbox-row em { color: var(--muted); font-style: normal; }
.site-page-list {
  list-style: none;
  margin: 0;
  padding: 0;
  border: 1px solid var(--line);
  border-radius: 8px;
  max-height: 240px;
  overflow-y: auto;
}
.site-page-list li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 12px;
  font-weight: 400;
  font-size: 1.3rem;
}
.site-page-list li + li { border-top: 1px solid var(--line); }
.link-danger {
  background: none;
  border: none;
  color: #dc2626;
  cursor: pointer;
  font: inherit;
  padding: 0;
}
.link-danger:hover:not(:disabled) { text-decoration: underline; }
.link-danger:disabled { color: var(--muted); cursor: default; }
.subdomain-bad {
  color: #f87171;
  font-weight: 600;
}
.footer-spacer {
  flex: 1 1 auto;
}
.site-cap-line {
  margin-top: 0.25rem;
  font-size: 0.85rem;
  opacity: 0.75;
}
.site-cap-line.is-full {
  color: var(--danger, #b42318);
  opacity: 1;
}
/* Shares the footer row with the buttons, so it has to be allowed to shrink and wrap rather than push
   Save off the end of a narrow dialog. */
.save-blocked-reason {
  flex: 0 1 auto;
  min-width: 0;
  margin-right: 0.75rem;
  text-align: right;
}
.hours-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}
.social-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}
.social-url {
  flex: 1 1 18rem;
  min-width: 0;
}
/* The status is the whole point of the row: it says whether we are willing to vouch for this link.
   Muted is the honest default -- "not confirmed" must not look like a failure, because for Instagram
   and TikTok it never can be. */
.social-status {
  font-size: 0.82rem;
  white-space: nowrap;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--sl-border, #d7d7dc);
  color: var(--sl-muted, #6a6a72);
}
.social-status.good {
  color: #146c43;
  border-color: #a9d5bd;
  background: #eaf6f0;
}
.social-status.bad {
  color: #a12a2a;
  border-color: #e2b4b4;
  background: #fbeeee;
}
.social-error {
  margin: 4px 0 8px;
  font-size: 0.85rem;
  color: #a12a2a;
}
.geo-error {
  color: #a12a2a;
}
.hours-days {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}
.day-chip {
  min-width: 3.4rem;
  padding: 4px 6px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--panel);
  color: var(--muted);
  font: inherit;
  font-size: 1.2rem;
  cursor: pointer;
}
.day-chip.on {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent);
  font-weight: 700;
}
.hours-time {
  width: auto;
  min-width: 9rem;
}
.hours-dash {
  color: var(--muted);
}
.hours-remove {
  font-size: 1.2rem;
}
.link-danger-btn {
  color: #dc2626;
  border-color: #f3c0c0;
}
</style>
