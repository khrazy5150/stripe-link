<template>
  <section class="page landing-pages-page">
    <header class="page-header">
      <div>
        <h1>Landing Pages</h1>
        <p>Create and manage landing pages</p>
      </div>
      <button v-if="builderOpen" class="secondary-action" type="button" @click="backToList">‹ Back to List</button>
    </header>

    <section v-if="!builderOpen" class="dashboard-card landing-pages-card">
      <header class="dashboard-card-header landing-pages-toolbar">
        <h2>Landing Pages</h2>
        <div class="landing-pages-actions">
          <select v-if="sitesStore.sites.length" v-model="siteFilter" class="landing-site-filter" aria-label="Filter by Site">
            <option value="">All Sites</option>
            <option v-for="s in sitesStore.sites" :key="s.site_id" :value="s.site_id">{{ s.name || s.site_id }}</option>
            <option value="__none__">No Site</option>
          </select>
          <input
            v-model.trim="search"
            class="landing-search"
            type="search"
            placeholder="Name, slug, offer, product..."
            aria-label="Search landing pages"
            @focus="ensurePagesLoaded()"
          />
          <button class="secondary-action" type="button" :disabled="loading" @click="loadPages">
            {{ loading ? "Loading..." : "Load Pages" }}
          </button>
          <button class="primary-action" type="button" @click="openWizard">+ Create New Page</button>
        </div>
      </header>

      <div class="landing-pages-body">
        <div v-if="error" class="keys-status-banner error">{{ error }}</div>
        <div v-else-if="message" class="keys-status-banner">{{ message }}</div>

        <div v-if="loading" class="landing-empty-state">Loading landing pages...</div>
        <div v-else-if="!filteredPages.length" class="landing-empty-state">
          {{ emptyStateText }}
        </div>

        <div v-else class="landing-page-list">
          <article
            v-for="page in filteredPages"
            :key="page.page_id"
            class="landing-page-card"
            :class="{ 'is-menu-open': openMenuId === page.page_id }"
          >
            <div class="landing-page-image">
              <!-- Storefront pages show a circular brand mark: the logo (contained, never distorted) or a
                   product-style deterministic colored tile with a house glyph when there's no logo. -->
              <div v-if="isStorefrontPage(page)" class="landing-page-mark">
                <div class="landing-page-mark-inner" :class="{ faux: !pageImage(page) }" :style="pageImage(page) ? null : idColorStyle(page.page_id || page.name)">
                  <img v-if="pageImage(page)" :src="pageImage(page)" :alt="page.name || 'Store logo'" />
                  <svg v-else viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
                    <path d="M10.707 2.293a1 1 0 00-1.414 0l-7 7a1 1 0 001.414 1.414L4 10.414V17a1 1 0 001 1h2a1 1 0 001-1v-2a1 1 0 011-1h2a1 1 0 011 1v2a1 1 0 001 1h2a1 1 0 001-1v-6.586l.293.293a1 1 0 001.414-1.414l-7-7z" />
                  </svg>
                </div>
              </div>
              <img v-else-if="pageImage(page)" :src="pageImage(page)" :alt="page.name || 'Landing page image'" />
              <div v-else class="landing-page-placeholder" aria-hidden="true">
                <svg fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5.25 18.75c4.75-.25 8.75-2.5 12-6.75m0 0 1.5 1.5m-1.5-1.5-1.5-1.5M6.75 14.25 4.5 19.5l5.25-2.25M12 3.75c3.5 1.25 6.25 4 7.5 7.5-4.75.5-8.25-1-10.5-4.5A10 10 0 0 1 12 3.75Z" />
                </svg>
              </div>
            </div>

            <div class="landing-page-copy">
              <div class="landing-page-title-row">
                <div>
                  <h3>{{ page.name || "Untitled Landing Page" }}</h3>
                  <p>
                    {{ templateLabel(page) }} <span>{{ page.page_id }}</span>
                    <span v-if="siteNameForPage(page)" class="landing-page-site">{{ siteNameForPage(page) }}</span>
                    <span v-else class="landing-page-site is-unassigned">No Site</span>
                  </p>
                </div>
              </div>

              <div class="landing-page-url-row">
                <!-- Context cards (test env, page enables /sale or /flash-sale) lead with the pricing-view
                     picker in place of the long URL; Copy + Preview then act on the selected view. Other
                     cards keep the URL text. -->
                <div v-if="cardViewOptions(page).length > 1" class="landing-page-view-picker" aria-label="Preview pricing view">
                  <button
                    v-for="opt in cardViewOptions(page)"
                    :key="opt.value"
                    type="button"
                    :class="{ active: cardView(page) === opt.value }"
                    @click="setCardView(page, opt.value)"
                  >{{ opt.label }}</button>
                </div>
                <span v-else class="landing-page-url">{{ pageUrl(page) }}</span>
                <button class="copy-icon-button" type="button" aria-label="Copy landing page URL" @click="copyPageUrl(page)">
                  <svg fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 9h9.75A1.25 1.25 0 0 1 20 10.25V20a1.25 1.25 0 0 1-1.25 1.25H9A1.25 1.25 0 0 1 7.75 20v-9.75A1.25 1.25 0 0 1 9 9Zm-5-5h9.75A1.25 1.25 0 0 1 15 5.25V7.5M4 4h9.75M4 4v9.75A1.25 1.25 0 0 0 5.25 15H7.5" />
                  </svg>
                </button>
                <button class="secondary-action compact" type="button" @click="previewPage(page)">Preview</button>
              </div>

              <!-- An attached draft isn't served at its Site URL yet (that would 404), so the URL row above keeps the
                   working preview link; this muted line shows where the page WILL live once published. -->
              <p v-if="pendingSiteUrl(page)" class="landing-page-pending-url" :title="pendingSiteUrl(page)">
                <span class="field-note">Will publish to</span>
                <span>{{ pendingSiteUrl(page) }}</span>
              </p>

              <div class="landing-page-meta">
                <span><strong>{{ itemCount(page) }}</strong> item(s)</span>
                <!-- Views appear only when the rail has actually measured this page: the tracker exists in
                     the PUBLISHED artifact alone, so an unpublished page has no number rather than a zero
                     standing in for traffic nobody counted. -->
                <span v-if="page.analytics_summary?.views !== undefined"><strong>{{ Number(page.analytics_summary.views) }}</strong> views</span>
                <span><strong>{{ Number(page.analytics_summary?.conversions || 0) }}</strong> conversions</span>
                <strong>{{ formatMoney(page.analytics_summary?.revenue_cents || 0) }}</strong>
                <span>revenue</span>
                <span v-if="page.route?.slug" class="landing-page-slug" :title="'/' + page.route.slug">Slug: {{ displaySlug(page) }}</span>
              </div>
            </div>

            <div class="landing-page-badges">
              <span class="page-status-badge" :class="page.status || 'draft'">{{ statusLabel(page.status) }}</span>
              <span class="page-source-badge">{{ pageIntentLabel(page) }}</span>
              <div class="offer-card-menu" @click.stop>
                <button
                  type="button"
                  class="offer-kebab-button"
                  aria-label="Page actions"
                  :aria-expanded="openMenuId === page.page_id"
                  @click="toggleMenu(page.page_id)"
                >
                  ⋮
                </button>
                <div v-if="openMenuId === page.page_id" class="offer-action-menu" role="menu">
                  <button type="button" role="menuitem" @click="viewPage(page)">
                    <svg aria-hidden="true" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M2.25 12s3.5-6 9.75-6 9.75 6 9.75 6-3.5 6-9.75 6-9.75-6-9.75-6Z" />
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z" />
                    </svg>
                    <span>View JSON</span>
                  </button>
                  <button type="button" role="menuitem" @click="editPage(page)">
                    <svg aria-hidden="true" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="m16.862 4.487 1.688-1.688a1.875 1.875 0 1 1 2.652 2.652L8.625 18.028 3.75 19.5l1.472-4.875L16.862 4.487Z" />
                    </svg>
                    <span>Edit</span>
                  </button>
                  <!-- Offer-less pages only. "Edit" now opens the builder for these like any other page
                       (P2), so the one thing the builder deliberately does NOT edit — which products the
                       grid contains, since the Collection is its source of truth — keeps its own way in. -->
                  <button v-if="isStorefrontPage(page)" type="button" role="menuitem" @click="editOfferlessPage(page)">
                    <svg aria-hidden="true" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 5.5h5v5H4v-5Zm11 0h5v5h-5v-5ZM4 13.5h5v5H4v-5Zm11 0h5v5h-5v-5Z" />
                    </svg>
                    <span>Products &amp; layout</span>
                  </button>
                  <button type="button" role="menuitem" @click="duplicatePage(page)">
                    <svg aria-hidden="true" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8 8h10.5A1.5 1.5 0 0 1 20 9.5V20a1.5 1.5 0 0 1-1.5 1.5H8A1.5 1.5 0 0 1 6.5 20V9.5A1.5 1.5 0 0 1 8 8Z" />
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16V5.5A1.5 1.5 0 0 1 5.5 4H16" />
                    </svg>
                    <span>Duplicate</span>
                  </button>
                  <button type="button" role="menuitem" :disabled="copyBusy" @click="copyPageToEnvironment(page)">
                    <svg aria-hidden="true" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M7.5 21 3 16.5m0 0L7.5 12M3 16.5h13.5m0-13.5L21 7.5m0 0L16.5 12M21 7.5H7.5" />
                    </svg>
                    <span>Copy to {{ targetEnvLabel }}</span>
                  </button>
                  <button type="button" role="menuitem" @click="copyPageUrl(page)">
                    <svg aria-hidden="true" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8 8h10.5A1.5 1.5 0 0 1 20 9.5V20a1.5 1.5 0 0 1-1.5 1.5H8A1.5 1.5 0 0 1 6.5 20V9.5A1.5 1.5 0 0 1 8 8Z" />
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16V5.5A1.5 1.5 0 0 1 5.5 4H16" />
                    </svg>
                    <span>Copy URL</span>
                  </button>
                  <button type="button" role="menuitem" @click="previewPage(page)">
                    <svg aria-hidden="true" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M7 7h10v10H7V7Z" />
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M10 10h4v4h-4v-4Zm8-8h4v4m0-4-5 5M6 22H2v-4m0 4 5-5" />
                    </svg>
                    <span>Preview</span>
                  </button>
                  <button v-if="page.status !== 'archived'" type="button" role="menuitem" @click="togglePagePublished(page)">
                    <svg aria-hidden="true" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path v-if="page.status === 'published'" stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM6.6 17.4 17.4 6.6" />
                      <path v-else stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5.25 18.75c4.75-.25 8.75-2.5 12-6.75m0 0 1.5 1.5m-1.5-1.5-1.5-1.5M6.75 14.25 4.5 19.5l5.25-2.25M12 3.75c3.5 1.25 6.25 4 7.5 7.5-4.75.5-8.25-1-10.5-4.5A10 10 0 0 1 12 3.75Z" />
                    </svg>
                    <span>{{ page.status === "published" ? "Unpublish" : "Publish" }}</span>
                  </button>
                  <button v-if="siteForPage(page)" type="button" role="menuitem" @click="requestDetachSite(page)">
                    <svg aria-hidden="true" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13.5 6H18a3 3 0 0 1 0 6h-1.5m-9 0H6a3 3 0 0 1 0-6h1.5M8 9h5" />
                    </svg>
                    <span>Detach Site</span>
                  </button>
                  <button v-else type="button" role="menuitem" @click="openAttachSite(page)">
                    <svg aria-hidden="true" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13.5 6H18a3 3 0 0 1 0 6h-1.5m-9 0H6a3 3 0 0 1 0-6h1.5M8 9h8" />
                    </svg>
                    <span>Attach Site</span>
                  </button>
                  <button type="button" class="danger" role="menuitem" @click="requestArchivePage(page)">
                    <svg aria-hidden="true" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 7h12m-9 0V5.5A1.5 1.5 0 0 1 10.5 4h3A1.5 1.5 0 0 1 15 5.5V7m-7 0 .75 12A2 2 0 0 0 10.75 21h2.5a2 2 0 0 0 2-2L16 7M10 11v6m4-6v6" />
                    </svg>
                    <span>{{ page.status === "published" ? "Archive" : "Delete" }}</span>
                  </button>
                </div>
              </div>
            </div>
          </article>
        </div>
      </div>
    </section>


    <!-- Section editor. One editing surface: rows are a scannable, draggable map and every editor lives
         here (plans/BUILDER_SECTION_ORDER.md Phase 2). ADD opens on a draft and commits; EDIT writes
         through live so the preview keeps updating as the tenant types. -->

    <!-- Page Settings. Page-wide options with no position on the page — which is why this is NOT a row in
         Page Content (plans/BUILDER_SECTION_ORDER.md §2: settings are a separate group). Accordions in
         order of how often a tenant touches them, matching the Post-Checkout Flow pattern. -->
    <div v-if="pageSettingsOpen" class="modal-backdrop" @click.self="closePageSettings()">
      <section class="modal-card section-editor-modal" role="dialog" aria-modal="true" aria-labelledby="pageSettingsTitle">
        <header class="modal-card-header">
          <h2 id="pageSettingsTitle">Page Settings</h2>
          <button type="button" class="modal-close" aria-label="Close" @click="closePageSettings()">✕</button>
        </header>
        <div class="section-editor-body">
            <SettingsAccordion label="Page Basics" hint="What this page is" :icon="SETTINGS_ICONS['Page Basics']" :open="openSetting === 'Page Basics'" @toggle="toggleSetting('Page Basics')">
                <label class="offer-field">
                  <span>Page Name</span>
                  <input v-model.trim="builder.name" type="text" />
                  <small>Internal name for organizing your pages.</small>
                </label>

                <div class="offer-two-column">
                  <label class="offer-field">
                    <span>Product Source</span>
                    <select disabled>
                      <option>From Offer</option>
                    </select>
                  </label>
                  <label class="offer-field">
                    <span>Select Offer</span>
                    <select v-model="builder.offer_id" @change="onBuilderOfferChange">
                      <option v-for="offer in offers" :key="offer.offer_id" :value="offer.offer_id">
                        {{ offer.name }} ({{ offerItemCount(offer) }} item{{ offerItemCount(offer) === 1 ? "" : "s" }})
                      </option>
                    </select>
                  </label>
                </div>
            </SettingsAccordion>
            <SettingsAccordion label="Page Goal" hint="Who is arriving, and from where" :icon="SETTINGS_ICONS['Page Goal']" :open="openSetting === 'Page Goal'" @toggle="toggleSetting('Page Goal')">
                <!-- The goal is set in the create wizard, but it must stay editable: it drives composition, so
                     a page frozen on its original goal could never gain (or drop) what a goal governs. -->
                <label class="offer-field">
                  <span>Page Goal</span>
                  <select v-model="builder.goal">
                    <option value="">Not set</option>
                    <option v-for="option in goalOptions" :key="option.value" :value="option.value">
                      {{ option.label }}
                    </option>
                  </select>
                  <small>{{ builderGoalNote }}</small>
                </label>
            </SettingsAccordion>
                        <SettingsAccordion label="Appearance" hint="Theme preset and colour overrides" :icon="SETTINGS_ICONS['Appearance']" :open="openSetting === 'Appearance'" @toggle="toggleSetting('Appearance')">
                  <label class="offer-field">
                    <span>Preset</span>
                    <select v-model="builder.preset">
                      <option v-for="option in universalBundlePresets" :key="option.value" :value="option.value">
                        {{ option.label }}
                      </option>
                    </select>
                  </label>

                <label class="builder-switch-row">
                  <span class="builder-switch" @click.stop>
                    <input v-model="builder.advanced_appearance" type="checkbox" aria-label="Advanced appearance settings" />
                    <span aria-hidden="true"></span>
                  </span>
                  <span>Customize fonts and colors</span>
                </label>
                <div v-if="builder.advanced_appearance" class="advanced-colors">
                  <div class="advanced-colors-head">
                    <small>The preset already looks good — only tweak here if you need to. Empty = use the preset.</small>
                    <button class="secondary-action compact" type="button" @click="resetAppearanceOverrides">Reset to preset</button>
                  </div>
                  <div class="color-group">
                    <div class="color-group-title">Fonts</div>
                    <label v-for="role in builderFontRoles" :key="role.key" class="font-row">
                      <span class="color-label">{{ role.label }}</span>
                      <select :value="fontFamilyFor(role.key)" @change="setFontFamily(role.key, $event.target.value)">
                        <option value="">Use preset</option>
                        <option value="system">System fonts (no download)</option>
                        <optgroup v-if="tenantFontFamilies.length" label="Your fonts">
                <option v-for="family in tenantFontFamilies" :key="family" :value="family">{{ family }}</option>
              </optgroup>
              <optgroup label="Junior Bay fonts">
                <option v-for="family in builderFontFamilies" :key="family" :value="family">{{ family }}</option>
              </optgroup>
                      </select>
                    </label>
                  </div>
                  <div v-for="group in tokenGroups()" :key="group.name" class="color-group">
                    <div class="color-group-title">{{ group.name }}</div>
                    <label v-for="t in group.tokens" :key="t.token" class="color-row">
                      <input class="color-picker" type="color" :value="pickerColor(t.token)" :title="t.label" @input="setTokenColor(t.token, $event.target.value)" />
                      <span class="color-label">{{ t.label }}</span>
                      <input
                        :value="builder.theme_tokens[t.token] || ''"
                        type="text"
                        spellcheck="false"
                        :placeholder="effectiveColor(t.token) || 'preset'"
                        @input="setTokenColor(t.token, $event.target.value)"
                      />
                    </label>
                  </div>

                  <!-- SAVED THEMES. The storage, the schema and the 10-theme cap were migrated long ago
                       (user_preferences.landing_pages.custom_color_themes) and nothing ever read or wrote
                       them -- a data model with no UI. This is that UI. -->
                  <div class="color-group saved-themes">
                    <div class="color-group-title">Your saved themes</div>
                    <p v-if="!savedThemes.length" class="field-note">
                      Save the colours above as a theme and reuse them on another page.
                    </p>
                    <ul v-else class="saved-theme-list">
                      <li v-for="theme in savedThemes" :key="theme.theme_id" class="saved-theme-row">
                        <span class="saved-theme-swatches" aria-hidden="true">
                          <i v-for="swatch in themeSwatches(theme)" :key="swatch" :style="{ background: swatch }"></i>
                        </span>
                        <span class="saved-theme-name">{{ theme.name }}</span>
                        <button class="secondary-action compact" type="button" @click="applySavedTheme(theme)">Apply</button>
                        <button class="secondary-action compact" type="button" :disabled="themeBusy" @click="deleteSavedTheme(theme)">Delete</button>
                      </li>
                    </ul>
                    <div class="saved-theme-save">
                      <input v-model.trim="newThemeName" type="text" maxlength="40" placeholder="Name this theme" />
                      <button class="secondary-action compact" type="button" :disabled="themeBusy || !newThemeName" @click="saveCurrentTheme">
                        {{ themeBusy ? "Saving…" : "Save as theme" }}
                      </button>
                    </div>
                    <small v-if="themeError" class="field-error">{{ themeError }}</small>
                    <small v-else-if="themeMessage" class="field-note">{{ themeMessage }}</small>
                  </div>
                </div>
            </SettingsAccordion>
            <SettingsAccordion label="SEO" hint="Title and search snippet" :icon="SETTINGS_ICONS['SEO']" :open="openSetting === 'SEO'" @toggle="toggleSetting('SEO')">
                <label class="offer-field">
                  <span>SEO Title</span>
                  <input :value="builder.seo_title" :placeholder="seoTitlePlaceholder" type="text" @input="applyTitleCaseInput((value) => { builder.seo_title = value; }, $event)" />
                  <small>The browser tab / search-result title. Leave blank to use the smart default (shown above).</small>
                </label>
                <label class="offer-field">
                  <span>SEO Description</span>
                  <textarea v-model.trim="builder.seo_description" :placeholder="seoDescriptionPlaceholder" rows="3"></textarea>
                  <small>The search-result snippet. Leave blank to auto-generate from the product description.</small>
                </label>
            </SettingsAccordion>
            <SettingsAccordion label="Discoverability" hint="Structured data and machine readers" :icon="SETTINGS_ICONS['Discoverability']" :open="openSetting === 'Discoverability'" @toggle="toggleSetting('Discoverability')">
                <details v-if="discoverabilitySections.length" class="builder-section discoverability-drawer">
                  <summary>
                    <h3>Discoverability</h3>
                    <span class="discoverability-hint">
                      {{ isSectionEnabled("structured_data") ? "Structured data on" : "Nothing emitted" }}
                    </span>
                  </summary>
                  <small>
                    Not visible on the page — this is what search engines and AI crawlers read. It is generated from
                    your offer and the sections you have already added, so there is nothing to write here.
                  </small>
                  <div class="composition-list">
                    <label v-for="key in discoverabilitySections" :key="key" class="composition-row">
                      <input type="checkbox" :checked="isSectionEnabled(key)" @change="toggleSection(key, $event.target.checked)" />
                      <span class="composition-name">{{ sectionKeyLabel(key) }}</span>
                      <span class="composition-tag" :class="sectionRecommended(key) ? 'is-recommended' : 'is-optional'">
                        {{ sectionRecommended(key) ? "Recommended" : "Optional" }}
                      </span>
                    </label>
                  </div>
                  <div v-if="isSectionEnabled('structured_data')" class="discoverability-emits">
                    <span>Will emit</span>
                    <strong v-if="structuredDataTypes.length">{{ structuredDataTypes.join(", ") }}</strong>
                    <strong v-else>Nothing yet — add an offer price or an FAQ</strong>
                  </div>
                  <!-- Thin markup isn't invalid, it's ignored — which is the failure a tenant can't see. Nudge,
                       never block (plans/LANDING_PAGE_GOAL_COMPOSITION.md: warnings, not gates). -->
                  <div v-if="isSectionEnabled('structured_data') && structuredDataWarnings.length" class="discoverability-warnings">
                    <strong>To earn a rich result in search:</strong>
                    <ul>
                      <li v-for="(warning, i) in structuredDataWarnings" :key="i">{{ warning }}</li>
                    </ul>
                    <small>Your page still publishes normally — these only affect how search engines display it.</small>
                  </div>
                  <p v-if="!builderGoal" class="discoverability-note">
                    Set a Page Goal of "Search / SEO" above to turn this on by default.
                  </p>
                </details>
            </SettingsAccordion>
            <SettingsAccordion label="Analytics" hint="Google Tag and Meta Pixel" :icon="SETTINGS_ICONS['Analytics']" :open="openSetting === 'Analytics'" @toggle="toggleSetting('Analytics')">
                <div class="offer-two-column">
                  <label class="offer-field">
                    <span>Google Tag ID</span>
                    <input v-model.trim="builder.google_tag_id" type="text" />
                  </label>
                  <label class="offer-field">
                    <span>Meta Pixel ID</span>
                    <input v-model.trim="builder.pixel_id" type="text" />
                  </label>
                </div>
            </SettingsAccordion>
            <!-- WHICH POST SENT THEM, and what it earned (plans/ATTENTION_PRIMITIVE.md §8). Only on a
                 page that has actually been arrived at by a named source: the rows come from the
                 PUBLISHED artifact's tracker, so an unpublished page has nothing here rather than a table
                 of zeros standing in for traffic nobody counted. -->
            <SettingsAccordion v-if="trackedLinkBase" label="Traffic sources"
                               hint="Who sent them, and what it earned"
                               :icon="SETTINGS_ICONS['Traffic sources']"
                               :open="openSetting === 'Traffic sources'"
                               @toggle="toggleSetting('Traffic sources')">
              <small class="field-note">
                Label each post, then share its own link. First touch wins, so a visitor who comes back
                later is still credited to the post that found them.
              </small>

              <!-- THE LINK BUILDER, and the panel exists for it even before anything is measured. The
                   numbers below cannot appear until a tagged link has been posted, so gating this on
                   having rows would be a chicken-and-egg: no link, no arrivals; no arrivals, no way to
                   make a link. Sanitised here with the SAME rule the server applies, so what the tenant
                   is told they posted is what the report will key on. -->
              <div class="tracked-link-row">
                <input v-model="trackedLabel" type="text" maxlength="64"
                       placeholder="ig-reel-nov-03" aria-label="Label for this post" />
                <button class="secondary-action" type="button" :disabled="!trackedLabelClean"
                        @click="copyTrackedLink">
                  {{ trackedCopied ? "Copied" : "Copy link" }}
                </button>
              </div>
              <small v-if="trackedLabelClean" class="field-note tracked-link-preview">{{ trackedLink }}</small>

              <table v-if="pageAttribution.length" class="attribution-table">
                <thead>
                  <tr><th>Source</th><th>People</th><th>Sales</th><th>Revenue</th></tr>
                </thead>
                <tbody>
                  <tr v-for="row in pageAttribution" :key="row.source">
                    <td class="attribution-source">{{ row.source }}</td>
                    <!-- An em dash, not 0: this source has sales but was never seen arriving, which
                         happens when someone bought before the tracker shipped. -->
                    <td>{{ row.arrivals === undefined ? "—" : row.arrivals }}</td>
                    <td>{{ row.conversions }}</td>
                    <td>{{ formatMoney(row.revenue_cents) }}</td>
                  </tr>
                </tbody>
              </table>
              <small v-else class="field-note">
                Nothing measured yet. Post a labelled link and the numbers appear here.
              </small>
            </SettingsAccordion>

            <SettingsAccordion label="Favicon" hint="The browser-tab icon" :icon="SETTINGS_ICONS['Favicon']" :open="openSetting === 'Favicon'" @toggle="toggleSetting('Favicon')">
                <label class="offer-field">
                  <span>Favicon</span>
                  <div class="builder-inline-media">
                    <img :src="builder.favicon_url || defaultFaviconUrl" alt="" />
                    <div class="builder-upload-stack">
                      <input ref="faviconFileInput" type="file" accept="image/*" hidden @change="handleFaviconPicked" />
                      <button class="secondary-action compact" type="button" :disabled="faviconUploading" @click="faviconFileInput?.click()">
                        {{ faviconUploading ? "Uploading..." : "Upload favicon" }}
                      </button>
                      <input v-model.trim="builder.favicon_url" type="url" placeholder="Leave blank to use Junior Bay favicon" />
                    </div>
                  </div>
                  <small v-if="faviconUploadError" class="builder-upload-error">{{ faviconUploadError }}</small>
                </label>
            </SettingsAccordion>
        </div>
        <footer class="section-editor-footer">
          <button class="primary-action" type="button" @click="closePageSettings()">Done</button>
        </footer>
      </section>
    </div>
    <div v-if="sectionEditor" class="modal-backdrop" @click.self="cancelSectionEditor">
      <section class="modal-card section-editor-modal" role="dialog" aria-modal="true" aria-labelledby="sectionEditorTitle">
        <header class="modal-card-header">
          <h2 id="sectionEditorTitle">{{ sectionEditor.isNew ? `Add ${sectionEditor.row.label}` : sectionEditor.row.label }}</h2>
          <button type="button" class="modal-close" aria-label="Close" @click="cancelSectionEditor">✕</button>
        </header>
        <div class="section-editor-body">
            <template v-if="sectionEditor.row.editor === 'countdown'">
                <p>Add urgency with a countdown timer at the top of the page.</p>
                <label class="builder-toggle">
                  <input v-model="builder.countdown.enabled" type="checkbox" />
                  <span>Enable Countdown Timer</span>
                </label>
                <div v-if="builder.countdown.enabled" class="builder-countdown-options">
                  <label class="offer-field">
                    <span>What it counts</span>
                    <select v-model="builder.countdown.mode">
                      <option value="duration">Down from a number of minutes — each visitor gets their own</option>
                      <option value="deadline">To a date and time — the same for everyone</option>
                    </select>
                  </label>
                  <label v-if="builder.countdown.mode !== 'deadline'" class="offer-field">
                    <span>Duration Minutes</span>
                    <input v-model.number="builder.countdown.duration_minutes" type="number" min="1" />
                  </label>
                  <template v-else>
                    <label class="offer-field">
                      <span>Ends at {{ builder.sale.ends_at ? "(leave blank to use the sale's expiry)" : "" }}</span>
                      <input v-model="countdownEndsAtLocal" type="datetime-local" />
                    </label>
                    <p v-if="!builder.countdown.ends_at && builder.sale.ends_at" class="field-note">
                      Counting to the sale's expiry, {{ formatEpoch(builder.sale.ends_at) }}. Change it under Sale &amp; Flash Sale and this follows.
                    </p>
                    <p v-else-if="!builder.countdown.ends_at" class="field-error">
                      Pick a date, or set an expiry under Sale &amp; Flash Sale — with neither, the banner cannot render.
                    </p>
                  </template>
                  <label class="offer-field">
                    <span>Show as</span>
                    <select v-model="builder.countdown.display">
                      <option value="line">One line</option>
                      <option value="digits">Days / hours / minutes / seconds boxes</option>
                    </select>
                  </label>
                  <label class="builder-toggle">
                    <input v-model="builder.countdown.persistent" type="checkbox" />
                    <span>Persist Timer</span>
                  </label>
                  <label class="builder-toggle">
                    <input v-model="builder.countdown.transparent" type="checkbox" />
                    <span>Transparent Background</span>
                  </label>
                  <label class="builder-toggle">
                    <input v-model="builder.countdown.sticky" type="checkbox" />
                    <span>Sticky Banner</span>
                  </label>
                  <label class="builder-toggle">
                    <input v-model="builder.countdown.marquee" type="checkbox" />
                    <span>Marquee Scroll</span>
                  </label>
                  <label v-if="builder.countdown.marquee" class="offer-field">
                    <span>Scroll Speed</span>
                    <div class="builder-speed-row">
                      <span aria-hidden="true" title="Slower">🐢</span>
                      <input
                        v-model.number="marqueeSpeedSlider"
                        type="range"
                        :min="MARQUEE_MIN_SECONDS"
                        :max="MARQUEE_MAX_SECONDS"
                        step="1"
                        aria-label="Marquee scroll speed"
                      />
                      <span aria-hidden="true" title="Faster">🐇</span>
                    </div>
                  </label>
                  <div class="builder-countdown-row">
                    <label class="builder-toggle">
                      <input v-model="builder.countdown.start_enabled" type="checkbox" />
                      <span>Banner Start</span>
                    </label>
                    <button
                      type="button"
                      class="badge-icon-picker-btn"
                      aria-label="Start icon"
                      @click.stop="showIconPicker(builder.countdown.start_icon, (emoji) => { builder.countdown.start_icon = emoji; }, 'Choose an Icon')"
                    >{{ builder.countdown.start_icon || '—' }}</button>
                    <input v-model.trim="builder.countdown.start_text" type="text" aria-label="Start text" />
                    <input v-model="builder.countdown.start_color" type="color" aria-label="Start color" />
                  </div>
                  <div class="builder-countdown-row">
                    <label class="builder-toggle">
                      <input v-model="builder.countdown.end_enabled" type="checkbox" />
                      <span>Banner End</span>
                    </label>
                    <button
                      type="button"
                      class="badge-icon-picker-btn"
                      aria-label="End icon"
                      @click.stop="showIconPicker(builder.countdown.end_icon, (emoji) => { builder.countdown.end_icon = emoji; }, 'Choose an Icon')"
                    >{{ builder.countdown.end_icon || '—' }}</button>
                    <input v-model.trim="builder.countdown.end_text" type="text" aria-label="End text" />
                    <input v-model="builder.countdown.end_color" type="color" aria-label="End color" />
                  </div>
                </div>
            </template>
            <template v-else-if="sectionEditor.row.editor === 'hero'">
                <template v-if="isListicleOffer">
                  <small>This landing page shows several products in a carousel. The hero headline and subheadline follow the product you’re viewing — each product’s own name and description — so there’s nothing to set here.</small>
                </template>
                <template v-else-if="sectionVisible('hero')">
                  <label class="offer-field">
                    <span>Hero Headline</span>
                    <input :value="builder.headline" type="text" @input="applyTitleCaseInput((value) => { builder.headline = value; }, $event)" />
                  </label>
                  <!-- STRUCTURES, not finished claims. `{count}` and `{year}` are filled in at publish, so
                       the number stays true as the list grows; the hook is the tenant's to write. -->
                  <div v-if="isRoundupPage" class="builder-headline-patterns">
                    <small class="field-note">
                      Write your own headline, then tick these — or start from a pattern below.
                      <code>{count}</code> becomes the number of items in your list and <code>{year}</code>
                      the current year, both kept up to date every time you publish.
                    </small>
                    <label class="builder-switch-row">
                      <span class="builder-switch" @click.stop>
                        <input v-model="headlineCountsItems" type="checkbox" aria-label="Count the items in the headline" />
                        <span aria-hidden="true"></span>
                      </span>
                      <span>Count the items</span>
                    </label>
                    <label class="builder-switch-row">
                      <span class="builder-switch" @click.stop>
                        <input v-model="headlineShowsYear" type="checkbox" aria-label="Show the year in the headline" />
                        <span aria-hidden="true"></span>
                      </span>
                      <span>Show the year</span>
                    </label>
                    <!-- The blanks are filled HERE, before a pattern becomes a headline. Clicking one
                         used to drop `{things}` into the field raw, and a tenant who did not notice
                         published it. -->
                    <div class="builder-headline-blanks">
                      <label v-for="blank in HEADLINE_BLANKS" :key="blank.token" class="offer-field">
                        <span>{{ blank.label }}</span>
                        <input v-model.trim="headlineBlanks[blank.token]" type="text"
                               :placeholder="blank.placeholder" />
                      </label>
                    </div>
                    <div class="builder-chip-row">
                      <button
                        v-for="pattern in roundupHeadlinePatterns"
                        :key="pattern"
                        type="button"
                        class="secondary-action builder-chip"
                        @click="applyHeadlinePattern(pattern)"
                      >{{ fillBlanks(pattern) }}</button>
                    </div>
                    <p v-if="headlineBlankHint" class="field-error">{{ headlineBlankHint }}</p>
                    <!-- THE HEADLINE THEY ALREADY HAVE. A blank that reached the field before these
                         boxes existed -- or was pasted in -- had nowhere to go but a notice telling
                         them to retype it by hand. One button finishes it instead. -->
                    <div v-if="headlineHasBlanks.length" class="keys-status-banner is-prose">
                      <span class="banner-line">
                        <strong>Your headline still has a blank in it: {{ headlineBlankNames }}.</strong>
                        That is a word for you to write, not something we fill in — only
                        <code>{count}</code> and <code>{year}</code> do that.
                      </span>
                      <span class="banner-line">
                        <button type="button" class="primary-action"
                                :disabled="headlineHasBlanks.some((b) => !headlineBlanks[b.token].trim())"
                                @click="fillHeadlineBlanks">Put my words in</button>
                      </span>
                    </div>
                  </div>
                  <label class="offer-field">
                    <span>Hero Subheadline</span>
                    <textarea v-model.trim="builder.subheadline" rows="3"></textarea>
                  </label>
                </template>
                <!-- Everything below belongs to hero_media, not hero: the carousel, the avatar that overlaps
                     it, and the brand chip that sits inside it. A bridge page has no hero_media, so offering
                     an avatar there would be offering a control with nothing to attach to. -->
                <template v-if="sectionVisible('hero_media')">
                <div class="offer-field">
                  <span>Hero Media</span>
                  <MediaListField
                    :model-value="heroMediaList"
                    hint="Add images and videos to your hero carousel"
                    empty-text="No media yet — upload an image or add a video URL."
                    :suggestions="builderProductImages"
                    :derived="builderDerivedHeroMedia"
                    derived-note="Auto — these come from your offer's products. Upload or add media to override."
                    :upload="uploadPageImage"
                    :upload-video="uploadPageVideo"
                    :import-video="importPageVideo"
                    :crop-ratios="imageRatios.asset.hero_media"
                    :assets="builder.image_assets || {}"
                    :posters="builder.video_posters || {}"
                    allow-video-upload
                    allow-ai-image
                    @update:model-value="setHeroMedia"
                    @crop-applied="onHeroCropApplied"
                    @poster-set="onHeroPosterSet"
                  />
                </div>
                <label class="builder-switch-row">
                  <span class="builder-switch" @click.stop>
                    <input v-model="builder.autoplay" type="checkbox" aria-label="Autoplay hero videos muted" />
                    <span aria-hidden="true"></span>
                  </span>
                  <span>Autoplay video (muted)</span>
                </label>

                <label class="offer-field">
                  <span>Profile Avatar</span>
                  <small>Put a face on the page — the person behind the service. Overlaps the hero image.</small>
                  <div class="builder-avatar-row">
                    <img v-if="effectiveAvatarUrl" :src="effectiveAvatarUrl" class="builder-avatar-preview" alt="" />
                    <input ref="avatarFileInput" type="file" accept="image/*" hidden @change="handleAvatarPicked" />
                    <button class="secondary-action compact" type="button" :disabled="avatarUploading" @click="avatarFileInput?.click()">
                      {{ avatarUploading ? "Uploading..." : (builder.avatar_url ? "Replace avatar" : "Override for this page") }}
                    </button>
                    <button v-if="builder.avatar_url" class="secondary-action compact" type="button" @click="builder.avatar_url = ''">Use store avatar</button>
                  </div>
                  <small v-if="avatarUploadError" class="builder-upload-error">{{ avatarUploadError }}</small>
                  <small v-else-if="avatarIsFromProfile" class="field-note">Showing your store avatar. Change it in Preferences and every page that has not overridden it updates too.</small>
                  <!-- NOT gated on knowing the avatar's URL. The renderer already learned this lesson where
                       the section is written (see builderSectionCandidates): once the avatar became a
                       REFERENCE, a page inheriting the store image has an empty avatar_url, so any gate on it
                       silently withholds the control from exactly the pages most likely to want it. The gate
                       here was the same mistake in the editor -- and worse, it depended on an async profile
                       load, so the dropdown could vanish for a page that renders an avatar perfectly well.
                       Placement is a page-level preference about WHERE an avatar goes; it is answerable
                       before one exists, and "hidden" is a real answer. -->
                  <label class="offer-field">
                    <span>Avatar placement</span>
                    <select v-model="builder.avatar_placement">
                      <option value="overlay">Overlapping hero, bottom left</option>
                      <option value="overlay_bottom">Overlapping hero, bottom center</option>
                      <option value="overlay_top">Overlapping hero, top center</option>
                      <option value="inline">Below the hero, left</option>
                      <option value="centered">Below the hero, centered</option>
                      <option value="hidden">Don't show an avatar on this page</option>
                    </select>
                    <small class="field-note">Overlapping suits a page with a cover image. Without one, choose a position below the hero — an overlapping avatar with nothing behind it reads as a mistake.</small>
                  </label>
                </label>

                <!-- Not every tenant has a brand to promote; most creators are promoting themselves. Hiding it
                     writes a composition override, the SAME mechanism the Page Sections panel uses, rather than
                     a second way to switch a section off. -->
                <label class="builder-switch-row">
                  <span class="builder-switch" @click.stop>
                    <input v-model="brandLabelHidden" type="checkbox" aria-label="Hide the brand name" />
                    <span aria-hidden="true"></span>
                  </span>
                  <span>Hide brand name</span>
                </label>
                <small class="field-note">
                  Removes the <strong>● brand name</strong> mark above the hero. Turn it off
                  if this page is about a person rather than a business — the name below can stand in for it.
                </small>

                <label class="builder-switch-row">
                  <span class="builder-switch" @click.stop>
                    <input v-model="builder.show_identity" type="checkbox" aria-label="Show name and slogan" />
                    <span aria-hidden="true"></span>
                  </span>
                  <span>Show name and slogan</span>
                </label>
                <small class="field-note">
                  Puts <strong>{{ ownerDisplayName || "your name" }}</strong> under the avatar, with an optional line
                  beneath it. The name comes from your Profile, so changing it there updates every page.
                </small>
                <label v-if="builder.show_identity" class="offer-field">
                  <span>Slogan <em>(optional)</em></span>
                  <input
                    v-model.trim="builder.tagline"
                    type="text"
                    :maxlength="HERO_TAGLINE_MAX"
                    placeholder="be kind" />
                  <small class="field-note">
                    {{ HERO_TAGLINE_MAX - (builder.tagline || "").length }} characters left — the cap keeps it to one
                    line on a phone, where nearly all of this traffic is.
                  </small>
                </label>

                <label class="builder-switch-row">
                  <span class="builder-switch" @click.stop>
                    <input v-model="builder.brand_overlay" type="checkbox" aria-label="Show brand name on hero image" />
                    <span aria-hidden="true"></span>
                  </span>
                  <span>Show brand on hero image</span>
                </label>
                <label v-if="builder.brand_overlay" class="offer-field">
                  <span>Brand position</span>
                  <select v-model="builder.brand_position">
                    <option value="top-left">Top left</option>
                    <option value="top-right">Top right</option>
                    <option value="bottom-left">Bottom left</option>
                    <option value="bottom-right">Bottom right</option>
                  </select>
                </label>
                <label class="builder-toggle">
                  <input v-model="builder.brand_dot_pulse" type="checkbox" />
                  <span>Pulsate brand dot</span>
                </label>
                <small class="field-note">Applies to the brand dot wherever it appears — on the hero chip, or above the hero when the overlay is off.</small>
                </template>
            </template>
            <template v-else-if="sectionEditor.row.editor === 'brand_label'">
                <!-- Breadcrumb FIRST, brand name second: this editor is ordered the way the header renders
                     (author, 2026-09-12). The trail sits above the brand mark on the page, so reading the two
                     controls top to bottom matches reading the page top to bottom. -->
                <label class="builder-switch-row">
                  <span class="builder-switch" @click.stop>
                    <input v-model="breadcrumbOn" type="checkbox" aria-label="Show breadcrumb trail" />
                    <span aria-hidden="true"></span>
                  </span>
                  <span>Show breadcrumb trail</span>
                </label>
                <small class="field-note">
                  The <strong>Home / {{ builder.name || "This page" }}</strong> trail above the brand. It says where
                  this page sits in your store, so it only appears once the page is attached to a Site.
                  <template v-if="!breadcrumbDefault">
                    A {{ builderOfferType === "lead_social" ? "link page" : "lead page" }} is not part of a
                    catalogue, so it is off here by default.
                  </template>
                </small>

                <!-- A PICKER over this Site's brands, not a free-text box (author, 2026-11-03). Brands
                     belong to the business that owns them, so only the brands of the Site this page lives
                     under can appear here — typing a name freehand is how a Quill page comes to be headed
                     "Poliaxis Nutrition". A brand can still be created on the spot, which writes it to the
                     Site and selects it in one step. -->
                <label class="offer-field">
                  <span>Brand name</span>
                  <select v-if="!brandCreateOpen" v-model="builder.brand_label_text">
                    <option value="">{{ brandLabelFallback }} (no brand)</option>
                    <option v-for="b in selectedSiteBrands" :key="b" :value="b">{{ b }}</option>
                    <!-- A brand this page already names but the Site no longer lists: kept selectable so
                         opening an older page does not silently re-brand it. -->
                    <option v-if="builder.brand_label_text && !selectedSiteBrands.includes(builder.brand_label_text)"
                            :value="builder.brand_label_text">{{ builder.brand_label_text }}</option>
                  </select>
                  <div v-else class="brand-row">
                    <input v-model.trim="newSiteBrand" type="text" placeholder="e.g. Luxe Wellness"
                           @keydown.enter.prevent="addSiteBrandAndSelect" />
                    <button type="button" class="secondary-action compact" :disabled="!newSiteBrand || addingBrand"
                            @click="addSiteBrandAndSelect">{{ addingBrand ? "Adding…" : "Add" }}</button>
                    <button type="button" class="secondary-action compact" @click="brandCreateOpen = false">Cancel</button>
                  </div>
                  <button v-if="!brandCreateOpen && selectedSite" type="button" class="link-btn"
                          @click="brandCreateOpen = true">+ New brand for {{ selectedSite.name || "this site" }}</button>
                  <p v-if="brandError" class="field-error">{{ brandError }}</p>
                  <small class="field-note">
                    No brand means the page is headed by this site's business name. Brands belong to the
                    site, so only {{ selectedSite?.name || "this site" }}'s brands are offered — manage them
                    in Sites → Edit → Business.
                  </small>
                </label>
            </template>

            <!-- The three OFFER-LESS section editors (plans/OFFERLESS_PAGES_IN_BUILDER.md P2). Before these,
                 editing a storefront / category / store-profile page reopened the create wizard, which is why
                 those pages could never be given body content and so could never clear the 150-word floor the
                 publisher demotes them on. -->
            <template v-else-if="sectionEditor.row.editor === 'brand_hero'">
                <label class="offer-field">
                  <span>Store name</span>
                  <input v-model.trim="builder.brand_hero.headline" type="text" :placeholder="builder.name || 'Your store name'" />
                  <small class="field-note">The page's main heading, and its only H1.</small>
                </label>
                <label class="offer-field">
                  <span>Tagline (optional)</span>
                  <input v-model.trim="builder.brand_hero.tagline" type="text" placeholder="What your store is about" />
                </label>
                <div class="offer-field">
                  <span>Logo (optional)</span>
                  <div class="storefront-logo-field">
                    <div class="storefront-logo-preview" :class="{ faux: !builder.brand_hero.logo_url }">
                      <img v-if="builder.brand_hero.logo_url" :src="builder.brand_hero.logo_url" alt="Store logo preview" />
                      <svg v-else fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M3 21h18M5 21V7l7-4 7 4v14M9 21v-6h6v6" />
                      </svg>
                    </div>
                    <div class="storefront-logo-actions">
                      <input ref="builderLogoInput" type="file" accept="image/*" class="visually-hidden" @change="onBuilderLogoPicked" />
                      <button type="button" class="secondary-action compact" :disabled="builderLogoUploading" @click="$refs.builderLogoInput.click()">
                        {{ builderLogoUploading ? "Uploading…" : (builder.brand_hero.logo_url ? "Replace logo" : "Upload logo") }}
                      </button>
                      <button v-if="builder.brand_hero.logo_url" type="button" class="link-danger-btn" @click="builder.brand_hero.logo_url = ''">Remove</button>
                      <small class="field-note">No logo? We'll show a clean placeholder mark.</small>
                      <small v-if="builderLogoError" class="field-error">{{ builderLogoError }}</small>
                    </div>
                  </div>
                </div>
            </template>

            <template v-else-if="sectionEditor.row.editor === 'catalog_grid'">
                <label class="offer-field">
                  <span>Grid heading (optional)</span>
                  <input v-model.trim="builder.catalog_grid.heading" type="text" placeholder="Shop all" />
                </label>
                <!-- Membership is NOT editable here on purpose: the Collection this grid embeds is the source
                     of truth, and the publisher re-resolves it against the Site route map on every publish.
                     Editing the list in two places would let the page and the Collection disagree. -->
                <label class="offer-field">
                  <span>Layout</span>
                  <select v-model="builder.catalog_grid.layout">
                    <option value="">Use the collection's setting</option>
                    <option value="grid">Grid — even cards</option>
                    <option value="masonry">Masonry — tiles of different heights</option>
                    <option value="listicle">List — one per row, numbered</option>
                    <option value="editorial">Editorial — numbered, with room to sell each one</option>
                  </select>
                  <small class="field-note">
                    Masonry is for browsing: it fills column by column, so the order reads down each column
                    rather than across. Pick List or Editorial when the order matters — Editorial gives each
                    entry its own headline, pitch and button; List is the compact version.
                  </small>
                </label>
                <!-- Editorial only: the compact layouts draw no ribbon, so the setting would do nothing. -->
                <label v-if="builder.catalog_grid.layout === 'editorial'" class="offer-field">
                  <span>Panel style</span>
                  <select v-model="builder.catalog_grid.entry_presentation">
                    <option value="image_left">Image left — image, then the copy and button</option>
                    <option value="compact">Compact — a smaller image, for a longer list</option>
                  </select>
                  <small class="field-note">
                    Each entry's panel is a page ribbon, so it uses the ribbon's own styles. "Centered" is
                    not offered here because it is the ribbon's no-image layout, and an entry in a product
                    list is there to show the product.
                  </small>
                </label>
                <small class="field-note">
                  Which products appear here comes from this page's collection, and the grid refreshes itself
                  every time you publish — a new product page on this Site shows up on its own.
                </small>
                <!-- The grid is EMPTY and nothing else on this screen would say so. Phrased as the step it
                     is, with the button that takes it: a notice that only describes a problem on another
                     screen leaves the tenant to find it. -->
                <div v-if="!builder.catalog_grid.collection_id || gridCollectionIsEmpty"
                     class="keys-status-banner is-prose">
                  <span v-if="!builder.catalog_grid.collection_id" class="banner-line">
                    <strong>This grid has no collection yet.</strong>
                    A collection is the list of pages the grid shows, so until there is one this element
                    renders nothing.
                  </span>
                  <span v-else class="banner-line">
                    <strong>“{{ gridCollection?.name || "This collection" }}” has no pages in it yet.</strong>
                    The grid shows the pages in its collection, so it will render nothing until you add some.
                  </span>
                  <span v-if="navigateTo" class="banner-line">
                    <button type="button" class="primary-action" @click="openGridCollection">
                      {{ builder.catalog_grid.collection_id ? "Add pages to this collection" : "Go to Collections" }}
                    </button>
                  </span>
                  <span v-if="navigateTo && !leavingBuilderLosesWork" class="banner-line">
                    Your page is saved first.
                  </span>
                </div>
                <!-- A FULL GRID NEEDS THE WAY OUT TOO. The first cut showed this only when the collection
                     was empty, which assumed the tenant goes to Collections to BUILD the list and never
                     again. They don't: the page is where the list is understood, so the page is where they
                     come back to add the next one. Without it here, a Roundup with three entries looks
                     like a Roundup that can only ever have three (author, 2026-10-30). Quieter than the
                     empty-state button because nothing is wrong -- it is a door, not a warning. -->
                <p v-else-if="navigateTo" class="field-note">
                  <button type="button" class="link-action" @click="openGridCollection">
                    Add or reorder pages in this collection
                  </button>
                  <template v-if="!leavingBuilderLosesWork"> Your page is saved first.</template>
                </p>
                <!-- Filled in from each entry's own product the first time this opens (name, category,
                     pitch, reason to buy) so the tenant edits wording rather than inventing it. Anything
                     emptied still publishes: the renderer applies the same ladder for a box left blank. -->
                <div v-if="roundupEntries.length" class="builder-repeat-list">
                  <span class="field-label">What to say about each one</span>
                  <!-- An editorial entry IS a content block followed by a page ribbon, so the boxes are
                       grouped the way the page reads. The compact list draws neither, and offering fields
                       that would not render is how a tenant comes to distrust a form. -->
                  <div v-for="entry in roundupEntries" :key="entry.page_id" class="offer-field">
                    <span>{{ entry.name }}</span>
                    <template v-if="builder.catalog_grid.layout === 'editorial'">
                      <small class="field-note">Above the panel</small>
                      <input
                        v-model.trim="builder.catalog_grid.entry_headline[entry.page_id]"
                        type="text"
                        placeholder="Your hook — the reason to keep reading"
                        :aria-label="`Lead-in headline for ${entry.name}`"
                      />
                    </template>
                    <textarea
                      v-model.trim="builder.catalog_grid.entry_copy[entry.page_id]"
                      rows="2"
                      placeholder="Why this one made the list"
                    ></textarea>
                    <template v-if="builder.catalog_grid.layout === 'editorial'">
                      <small class="field-note">In the panel</small>
                      <input
                        v-model.trim="builder.catalog_grid.entry_eyebrow[entry.page_id]"
                        type="text"
                        placeholder="Small line above, e.g. the category"
                        :aria-label="`Eyebrow for ${entry.name}`"
                      />
                      <input
                        v-model.trim="builder.catalog_grid.entry_ribbon_headline[entry.page_id]"
                        type="text"
                        placeholder="What it is — usually the product's name"
                        :aria-label="`Panel headline for ${entry.name}`"
                      />
                      <input
                        v-model.trim="builder.catalog_grid.entry_support[entry.page_id]"
                        type="text"
                        placeholder="One line beside the picture — the reason to buy it"
                        :aria-label="`Supporting copy for ${entry.name}`"
                      />
                      <input
                        v-model.trim="builder.catalog_grid.entry_cta[entry.page_id]"
                        type="text"
                        placeholder="Button text, e.g. Shop Now"
                        :aria-label="`Button text for ${entry.name}`"
                      />
                    </template>
                  </div>
                  <small class="field-note">
                    These start from each product — its name, category, description and best reason to buy.
                    Change any of them here; it only affects this page. Empty one and we fall back to the
                    product again.
                  </small>
                </div>
            </template>

            <template v-else-if="sectionEditor.row.editor === 'seller_profile'">
                <label class="offer-field">
                  <span>Heading</span>
                  <input v-model.trim="builder.seller_profile.heading" type="text" placeholder="About our store" />
                </label>
                <small class="field-note">
                  Everything else on this block — your description, contact details, address, opening hours and
                  verified social profiles — comes from your business profile, so it stays right on every page
                  at once. Edit it under Sites.
                </small>
            </template>

            <template v-else-if="sectionEditor.row.editor === 'trust_badges'">
                <div class="builder-repeat-list">
                  <div v-for="(badge, index) in builder.trust_badges.badges" :key="`badge-${index}`" class="builder-repeat-row builder-trust-badge-row">
                    <label class="builder-switch" @click.stop>
                      <input v-model="badge.enabled" type="checkbox" :aria-label="`Enable trust badge ${index + 1}`" />
                      <span aria-hidden="true"></span>
                    </label>
                    <strong>Trust Badge {{ index + 1 }}</strong>
                    <button
                      type="button"
                      class="badge-icon-picker-btn"
                      :disabled="!badge.enabled"
                      :aria-label="`Change icon for trust badge ${index + 1}`"
                      @click.stop="showIconPicker(badge.emoji, (emoji) => { badge.emoji = emoji; }, 'Choose an Icon')"
                    >{{ badge.emoji || '—' }}</button>
                    <input v-model.trim="badge.label" type="text" :disabled="!badge.enabled" aria-label="Badge label" />
                    <button
                      type="button"
                      class="variant-remove-button"
                      :disabled="builder.trust_badges.badges.length <= 1"
                      :aria-label="`Remove trust badge ${index + 1}`"
                      @click.stop="removeTrustBadge(index)"
                    >×</button>
                  </div>
                </div>
                <button
                  v-if="builder.trust_badges.badges.length < MAX_TRUST_BADGES"
                  type="button"
                  class="secondary-action"
                  @click="addTrustBadge()"
                >+ Add badge</button>
                <label class="offer-field">
                  <span>Orientation</span>
                  <select v-model="builder.trust_badges.orientation">
                    <option value="horizontal">Horizontal — a row of pills</option>
                    <option value="vertical">Vertical — one claim per line</option>
                  </select>
                </label>
              </template>
            <template v-else-if="sectionEditor.row.editor === 'shipping'">
              <label class="builder-toggle">
                <input v-model="builder.shipping.enabled" type="checkbox" />
                <span>Let buyers choose a destination and see the cost</span>
              </label>
              <label class="offer-field">
                <span>Heading</span>
                <input v-model.trim="builder.shipping.heading" type="text" placeholder="Shipping" />
              </label>
              <label class="offer-field">
                <span>Question</span>
                <input v-model.trim="builder.shipping.prompt" type="text"
                       placeholder="Where should we ship your order?" />
              </label>
              <p class="field-hint">
                Destinations and prices come from <strong>Shipping settings</strong> when the page loads — they
                are never saved into the page, so a zone you change takes effect without republishing.
              </p>
            </template>

            <template v-else-if="sectionEditor.row.editor === 'refund_policy'">
                <label class="builder-toggle">
                  <input v-model="builder.refund_policy.enabled" type="checkbox" />
                  <span>Show refund policy</span>
                </label>
                <small>Refund policy copy comes from the selected offer.</small>
              </template>
            <template v-else-if="sectionEditor.row.editor === 'checkout_cta'">
                <label class="offer-field">
                  <span>Button Label</span>
                  <input v-model.trim="builder.cta_label" type="text" />
                </label>
                <!-- Shown on the page, or opened from a button. Inline is the default and is what every
                     page did before this existed. Only the dialog mode makes the ask REPEATABLE: the form
                     stays one instance and every button opens it, which is what lets a Page Ribbon act as
                     a CTA (plans/LANDING_PAGE_CTA_AND_COMPOSITION.md). -->
                <label v-if="builderCta.type === 'email'" class="offer-field">
                  <span>Registration form</span>
                  <select v-model="builder.cta_form_presentation">
                    <option value="inline">Shown on the page</option>
                    <option value="dialog">Opens from a button</option>
                  </select>
                  <span class="field-note">
                    {{ builder.cta_form_presentation === "dialog"
                       ? "The page shows a button; the form opens over it. Lets a Page Ribbon act as a second CTA."
                       : "The form sits on the page. A Page Ribbon cannot repeat it — there is no button to copy." }}
                  </span>
                </label>
                <!-- The CTA panel's own controls. It is part of THIS section -- the shape is borrowed from
                     the page ribbon, but it is not a separate ribbon element, so it is edited here. One
                     panel serves call, external and download, so one set of controls does too. -->
                <template v-if="PANEL_CTA_TYPES.includes(builderCta.type)">
                  <!-- One line above the panel's identifying detail. The tenant's claim, never ours. -->
                  <label class="offer-field">
                    <span>Line above the {{ builderCta.type === 'call' ? 'number' : 'destination' }} <small>(optional)</small></span>
                    <input v-model.trim="builder.cta_kicker" type="text"
                           :placeholder="builderCta.type === 'call' ? 'e.g. Available 24 hours a day' : 'e.g. No account needed'"
                           maxlength="60" />
                  </label>
                  <!-- The SHARED tone vocabulary (domain/section_theme.py), not a checkout-specific one:
                       the same names paint a page ribbon, an author bio or a quote. A tone follows the page
                       preset; picking a literal colour on the section beats it, because an inline style
                       beats a class. -->
                  <label class="builder-toggle">
                    <input v-model="builder.cta_show_destination" type="checkbox" />
                    <span>{{ builderCta.type === 'call' ? 'Show the phone number' : 'Show where the button goes' }}</span>
                  </label>
                  <label class="offer-field">
                    <span>Panel colour</span>
                    <!-- RELATIONAL labels. "Dark" was a lie on the eight dark presets, where it painted a
                         white panel: what the tone actually does is invert the page, whichever way the page
                         happens to point. -->
                    <select v-model="builder.cta_tone">
                      <option value="contrast">Bold — high contrast with the page</option>
                      <option value="accent">Accent — your brand colour</option>
                      <option value="soft">Soft — a quiet card</option>
                    </select>
                  </label>
                </template>
                <!-- The inline form's own words. Seeded per lead action, but a phone capture is a different
                     business on every page that uses it -- a roofer's "Where can we reach you?" is not an
                     insurance broker's -- so the default is a starting point, not a fixture. -->
                <template v-if="builderCta.type === 'email'">
                  <label class="offer-field">
                    <span>Form heading</span>
                    <input v-model.trim="builder.cta_form_title" type="text" :placeholder="leadFormPlaceholder.title" maxlength="80" />
                  </label>
                  <label class="offer-field">
                    <span>Form description</span>
                    <input v-model.trim="builder.cta_form_description" type="text" :placeholder="leadFormPlaceholder.description" maxlength="200" />
                  </label>
                  <!-- WHILE THE SESSION RUNS the form is replaced by a join button, so the wording above
                       is not on screen and these two are. Without them the live page spoke in defaults a
                       tenant could not reach (reported 2026-10-14). -->
                  <template v-if="builderOffer?.lead_capture_action === 'register_event'">
                    <label class="offer-field">
                      <span>While the session is live <small>heading</small></span>
                      <input v-model.trim="builder.cta_live_title" type="text" placeholder="We're live now" maxlength="80" />
                    </label>
                    <label class="offer-field">
                      <span>While the session is live <small>button</small></span>
                      <input v-model.trim="builder.cta_live_label" type="text" placeholder="Join the session" maxlength="60" />
                    </label>
                    <p class="field-note">
                      The registration form is replaced by this button once the session starts — nobody
                      needs to sign up for something already running.
                    </p>
                  </template>
                </template>
                <div class="lead-action-summary">
                  <strong>{{ ctaTypeLabel(builderCta.type, builderLeadAction) }}</strong>
                  <span>{{ ctaTypeDescription(builderCta.type, builderLeadAction) }} The kind of action comes from the offer and can't be changed here.</span>
                  <code v-if="builderCta.target">{{ builderCta.target }}</code>
                </div>
              </template>
              <template v-else-if="sectionEditor.row.editor === 'element' && sectionEditor.row.element">
                <template v-for="element in [sectionEditor.row.element]" :key="element.id">

                    <template v-if="element.type === 'content_block'">
                      <input :value="element.title" type="text" placeholder="Title (optional)" @input="applyTitleCaseInput((value) => { element.title = value; }, $event)" />
                      <textarea v-model.trim="element.text" rows="2" placeholder="Text"></textarea>
                      <ImageUploadField
                        v-model="element.image_url"
                        :crop="element.image_crop"
                        :ratios="imageRatios.placement.content_block"
                        :uploader="uploadPageImage"
                        label="Upload Image"
                        alt="Content image preview"
                        allow-url
                        url-placeholder="Optional image URL"
                        @update:crop="(rect) => (element.image_crop = rect)"
                      />
                      <div v-if="blurbImageErrors[element.id]" class="price-image-error">{{ blurbImageErrors[element.id] }}</div>
                      <label class="builder-toggle"><input v-model="element.centered" type="checkbox" /><span>Center this block</span></label>
                      <label class="builder-toggle"><input v-model="element.divider" type="checkbox" /><span>Add a dividing line</span></label>
                    </template>

                    <template v-else-if="element.type === 'event_date'">
                      <label class="offer-field">
                        <span>Which date</span>
                        <select v-model="element.source">
                          <option value="auto">Automatic — the flash sale's expiry, or the sale's</option>
                          <option value="event">The event's next session</option>
                          <option value="sale">The Sale's expiry</option>
                          <option value="flash_sale">The Flash Sale's expiry</option>
                          <option value="custom">A date I pick</option>
                        </select>
                      </label>
                      <label v-if="element.source === 'custom'" class="offer-field">
                        <span>Date and time</span>
                        <input v-model="eventDateLocal[element.id]" type="datetime-local" />
                      </label>
                      <p v-if="!resolvedEventDate(element)" class="field-note">
                        {{ element.source === "custom"
                           ? "Pick a date, or this element shows nothing on the page."
                           : "No expiry is set for that source yet — set one under Sale & Flash Sale, or this element shows nothing on the page." }}
                      </p>
                      <label class="offer-field">
                        <span>Time zone</span>
                        <select v-model="element.timezone">
                          <option v-for="z in timeZoneOptions(element.timezone)" :key="z" :value="z">{{ z }}</option>
                        </select>
                      </label>
                      <label class="builder-toggle"><input v-model="element.show_time" type="checkbox" /><span>Include the time</span></label>
                      <label class="offer-field">
                        <span>Style</span>
                        <select v-model="element.presentation">
                          <option value="band">Band — a full-width announcement strip</option>
                          <option value="card">Card — a quieter panel in the flow</option>
                        </select>
                      </label>
                      <input v-model.trim="element.label" type="text" placeholder="Line before the date (optional), e.g. FREE LIVE TRAINING:" />
                      <label class="offer-field">
                        <span>Icon <small>(optional)</small></span>
                        <button type="button" class="badge-icon-picker-btn" aria-label="Choose an icon for the date"
                                @click.stop="showIconPicker(element.icon, (emoji) => { element.icon = emoji; }, 'Choose an Icon')"
                        >{{ element.icon || '—' }}</button>
                      </label>
                      <p v-if="resolvedEventDate(element)" class="field-note">Shows: {{ eventDatePreview(element) }}</p>
                    </template>

                    <template v-else-if="element.type === 'info_cards'">
                      <input v-model.trim="element.heading" type="text" placeholder="Section heading (optional)" />
                      <label class="offer-field">
                        <span>Style</span>
                        <select v-model="element.presentation">
                          <option value="numbered">Numbered — title beside the text</option>
                          <option value="labelled">Labelled — eyebrow above a big title</option>
                        </select>
                      </label>
                      <div v-for="(item, i) in element.items" :key="i" class="element-subrow">
                        <div class="element-subrow-inline">
                          <button type="button" class="badge-icon-picker-btn"
                                  :aria-label="`Choose an icon for card ${i + 1}`"
                                  :title="element.presentation === 'labelled' ? 'Icon' : 'An icon replaces the number; \u2014 keeps numbering'"
                                  @click.stop="showIconPicker(item.icon, (emoji) => { item.icon = emoji; }, 'Choose an Icon')"
                          >{{ item.icon || '—' }}</button>
                          <input v-model.trim="item.label" type="text"
                                 :placeholder="element.presentation === 'labelled' ? 'Eyebrow, e.g. TOOL 01' : 'Text instead of the number (optional)'" />
                        </div>
                        <input v-model.trim="item.title" type="text" placeholder="Title" />
                        <textarea v-model.trim="item.body" rows="3" placeholder="What this point says. Leave a blank line to start a new paragraph."></textarea>
                        <input v-model.trim="item.badge" type="text" placeholder="Corner sticker (optional), e.g. sells from: $990" />
                        <label class="builder-toggle"><input v-model="item.featured" type="checkbox" /><span>Highlight this card</span></label>
                        <button class="danger-action compact" type="button" @click="removeSubItem(element, 'items', i)">Remove</button>
                      </div>
                      <button class="secondary-action compact" type="button" @click="addSubItem(element, 'items', { label: '', icon: '', title: '', body: '', badge: '', featured: false })">+ Add card</button>
                      <label class="builder-toggle"><input v-model="element.crooked_badges" type="checkbox" /><span>Tilt the stickers</span></label>
                    </template>

                    <template v-else-if="element.type === 'photo'">
                      <input v-model.trim="element.heading" type="text" placeholder="Section heading (optional)" />
                      <div v-for="(image, i) in element.images" :key="i" class="element-subrow">
                        <ImageUploadField
                          v-model="image.url"
                          :crop="image.crop"
                          :ratios="imageRatios.placement.photo"
                          :uploader="uploadPageImage"
                          label="Upload photo"
                          alt="Photo preview"
                          allow-url
                          url-placeholder="or paste an image URL"
                          @update:crop="(rect) => (image.crop = rect)"
                        />
                        <input v-model.trim="image.caption" type="text" placeholder="Caption (optional)" />
                        <input v-model.trim="image.alt" type="text" :placeholder="image.caption ? 'Alt text (defaults to the caption)' : 'Alt text — describes the image to screen readers'" />
                        <button class="danger-action compact" type="button" @click="removeSubItem(element, 'images', i)">Remove</button>
                      </div>
                      <button class="secondary-action compact" type="button" @click="addSubItem(element, 'images', { url: '', crop: null, caption: '', alt: '' })">+ Add photo</button>
                      <label class="builder-toggle"><input v-model="element.side_by_side" type="checkbox" /><span>Show two across</span></label>
                    </template>

                    <template v-else-if="element.type === 'testimonials'">
                      <input v-model.trim="element.heading" type="text" placeholder="Section heading (optional)" />
                      <div v-for="(item, i) in element.items" :key="i" class="element-subrow">
                        <textarea v-model.trim="item.quote" rows="2" placeholder="Quote"></textarea>
                        <input v-model.trim="item.author" type="text" placeholder="Author" />
                        <input v-model.trim="item.role" type="text" placeholder="Role (optional)" />
                        <div class="selectable-price-image-controls" :class="{ 'has-image-preview': item.avatar_url }">
                          <div v-if="item.avatar_url" class="selectable-price-image-preview"><img :src="item.avatar_url" alt="Avatar preview" /></div>
                          <input :ref="(el) => setSubImageInput(subImgKey(element, 'items', i), el)" type="file" accept="image/*" hidden @change="handleSubImagePicked(item, 'avatar_url', subImgKey(element, 'items', i), $event)" />
                          <button class="secondary-action compact" type="button" :disabled="Boolean(subImageUploading[subImgKey(element, 'items', i)])" @click.prevent="triggerSubImageUpload(subImgKey(element, 'items', i))">
                            {{ subImageUploading[subImgKey(element, 'items', i)] ? "Uploading..." : "Upload avatar" }}
                          </button>
                          <input v-model.trim="item.avatar_url" type="url" placeholder="or paste avatar URL" />
                        </div>
                        <div v-if="subImageErrors[subImgKey(element, 'items', i)]" class="price-image-error">{{ subImageErrors[subImgKey(element, 'items', i)] }}</div>
                        <button class="danger-action compact" type="button" @click="removeSubItem(element, 'items', i)">Remove</button>
                      </div>
                      <button class="secondary-action compact" type="button" @click="addSubItem(element, 'items', { quote: '', author: '', role: '', avatar_url: '' })">+ Add testimonial</button>
                    </template>

                    <template v-else-if="element.type === 'rating'">
                      <div class="offer-two-column">
                        <label class="offer-field"><span>Stars (0–5)</span><input v-model.number="element.value" type="number" min="0" max="5" step="0.1" /></label>
                        <label class="offer-field"><span>Review count</span><input v-model.number="element.count" type="number" min="0" /></label>
                      </div>
                      <label class="offer-field"><span>Label</span><input v-model.trim="element.label" type="text" placeholder="e.g. on Google" /></label>
                      <!-- NOT the reviews system, and the renamed label is only half of saying so. This is
                           an external rating the tenant cites; the Customer reviews element is the one
                           that carries real reviews and the star markup (plans/REVIEWS.md Phase 2.5). -->
                      <p class="element-empty">
                        A rating you are quoting from somewhere else, shown as text. It carries no search
                        markup — for stars in search results, add <strong>Customer reviews</strong>.
                      </p>
                    </template>

                    <template v-else-if="element.type === 'page_ribbon'">
                      <p v-if="ribbonOverloaded" class="field-warning">
                        Three ribbons stop being interruptions and become wallpaper. Two is the most a page
                        that sells one thing should carry.
                      </p>
                      <label class="offer-field">
                        <span>Layout</span>
                        <select v-model="element.presentation">
                          <option value="image_left">Image left — image, then the copy and button</option>
                          <option value="centered">Centered — no image</option>
                          <option value="compact">Compact row — small image, one line of copy</option>
                        </select>
                      </label>
                      <ImageUploadField
                        v-if="element.presentation !== 'centered'"
                        v-model="element.image_url"
                        :crop="element.image_crop"
                        :ratios="imageRatios.placement.page_ribbon"
                        :uploader="uploadPageImage"
                        alt="Ribbon image preview"
                        @update:crop="(rect) => (element.image_crop = rect)"
                      />
                      <label class="offer-field"><span>Eyebrow (optional)</span><input v-model.trim="element.eyebrow" type="text" placeholder="e.g. Limited time" /></label>
                      <label class="offer-field">
                        <span>Headline</span>
                        <input v-model.trim="element.headline" type="text" placeholder="What you want them to do" />
                        <small class="field-note">**text** colours a phrase, ^^text^^ highlights it.</small>
                      </label>
                      <label class="offer-field"><span>Supporting copy</span><textarea v-model.trim="element.body" rows="2" placeholder="One or two lines of why."></textarea></label>
                      <div class="offer-two-column">
                        <label class="offer-field"><span>Button label</span><input v-model.trim="element.cta.label" type="text" placeholder="e.g. Reactivate now" /></label>
                        <label class="offer-field">
                          <span>Button does</span>
                          <select v-model="element.cta.action">
                            <option value="promote_page">Promotes another of my pages</option>
                            <option value="download">Downloads a file</option>
                            <option value="email_file" :disabled="!businessEmailVerified">
                              Sends an email with the file{{ businessEmailVerified ? "" : " — needs a verified email on this site" }}
                            </option>
                            <option value="redirect">Opens a link</option>
                            <option value="call_phone">Starts a call</option>
                            <option value="email">Opens their email app</option>
                            <!-- The server has honoured `none` since the element shipped: no href, so both
                                 button branches fall through and the banner renders alone. It was simply
                                 never offered (RIBBON_ACTIONS.md §6). -->
                            <!-- Does exactly what the page's own CTA does, by calling the same emitter
                                 (RIBBON_ACTIONS.md §7). On a lead page this needs the form in dialog mode,
                                 which the hint below says rather than leaving a button that does nothing. -->
                            <option value="cta">The same as the page's main button</option>
                            <option value="none">Nothing — it is an information banner</option>
                          </select>
                        </label>
                      </div>
                      <!-- Blocking, not a warning after the fact: the tenant should learn they cannot send
                           BEFORE uploading a file and writing copy for a button that will refuse to work. -->
                      <p v-if="element.cta.action === 'email_file' && !businessEmailVerified" class="field-error">
                        {{ selectedSite?.name || "This site" }} has no verified email address, so it cannot
                        send the file. Verify one under Sites → Edit → Business, then come back.
                      </p>
                      <div v-if="element.cta.action === 'download' || element.cta.action === 'email_file'" class="offer-field">
                        <span>File to hand over</span>
                        <div class="ribbon-page-choice">
                          <span v-if="element.cta.asset" class="ribbon-page-chosen">
                            <strong>{{ element.cta.asset.filename }}</strong>
                            <small>{{ formatBytes(element.cta.asset.size_bytes) }}</small>
                          </span>
                          <span v-else class="ribbon-page-empty">No file uploaded yet.</span>
                          <input :ref="(el) => setRibbonFileInput(element.id, el)" type="file" hidden @change="handleRibbonFilePicked(element, $event)" />
                          <button class="secondary-action compact" type="button" :disabled="ribbonUploading[element.id]" @click.prevent="triggerRibbonFileUpload(element.id)">
                            {{ ribbonUploading[element.id] ? `Uploading ${ribbonUploadPct[element.id] || 0}%` : (element.cta.asset ? "Replace" : "Upload file") }}
                          </button>
                        </div>
                        <small v-if="ribbonUploadError[element.id]" class="field-error">{{ ribbonUploadError[element.id] }}</small>
                        <label class="builder-toggle">
                          <input v-model="element.cta.collect_email" type="checkbox" :disabled="element.cta.action === 'email_file'" />
                          <span>Ask for their email first</span>
                        </label>
                        <label class="builder-toggle"><input v-model="element.cta.collect_phone" type="checkbox" /><span>Ask for their phone first</span></label>
                        <small class="field-note">
                          {{ element.cta.action === "email_file"
                             ? "An email address is always required — there is nowhere to send it otherwise. It is saved to Leads, then the file is emailed as a link that works for 24 hours."
                             : (element.cta.collect_email || element.cta.collect_phone
                               ? "They fill this in, it is saved to Leads, then the file downloads."
                               : "Nothing is asked for — the file downloads straight away, and no lead is recorded.") }}
                        </small>
                      </div>
                      <div v-else-if="element.cta.action === 'promote_page'" class="offer-field">
                        <span>Page to promote</span>
                        <div class="ribbon-page-choice">
                          <span v-if="ribbonTargetPage(element)" class="ribbon-page-chosen">
                            <strong>{{ ribbonTargetPage(element).name || "Untitled page" }}</strong>
                            <small>{{ pageUrl(ribbonTargetPage(element)) }}</small>
                          </span>
                          <span v-else class="ribbon-page-empty">No page chosen yet.</span>
                          <button class="secondary-action compact" type="button" @click="openRibbonPagePicker(element)">
                            {{ ribbonTargetPage(element) ? "Change" : "Choose a page" }}
                          </button>
                        </div>
                        <small v-if="ribbonTargetPage(element) && ribbonTargetPage(element).status !== 'published'" class="field-warning">
                          That page is no longer published, so the button would lead nowhere. Publish it again, or choose another page.
                        </small>
                        <small v-else class="field-note">Only published pages can be chosen. The live URL is filled in for you, and refreshed each time you save.</small>
                      </div>
                      <!-- Neither of the targetless actions gets a destination field: "none" renders no
                           button, and "cta" goes wherever the page's own button goes. Showing an empty
                           Link box beside them asks for something that is never read. -->
                      <p v-else-if="element.cta.action === 'none'" class="field-note">
                        No button — this ribbon is an information banner.
                      </p>
                      <p v-else-if="element.cta.action === 'cta'" class="field-note">
                        Goes wherever this page's main button goes, so there is nothing to fill in. On a
                        lead page the form must be set to “Opens from a button”, or this renders no button.
                      </p>
                      <label v-else class="offer-field">
                        <span>{{ element.cta.action === "call_phone" ? "Phone number" : element.cta.action === "email" ? "Email address" : "Link" }}</span>
                        <input v-model.trim="element.cta.target" type="text" :placeholder="element.cta.action === 'call_phone' ? '+1 555 010 1234' : element.cta.action === 'email' ? 'hello@example.com' : 'https://… or /another-page'" />
                        <small class="field-note">Leave the label or this blank and the ribbon renders without a button.</small>
                      </label>
                      <label class="builder-toggle">
                        <input type="checkbox" :checked="Boolean(element.theme && element.theme.bg)" @change="toggleSectionBreak(element, $event, 'accent')" />
                        <span>Break the page style for this section</span>
                      </label>
                      <div v-if="element.theme && element.theme.bg" class="offer-two-column">
                        <label class="offer-field">
                          <span>Background</span>
                          <input v-model.trim="element.theme.bg" type="color" />
                          <small class="field-note">Text colour is chosen automatically so it stays readable.</small>
                        </label>
                        <label class="offer-field"><span>Button</span><input v-model.trim="element.theme.accent" type="color" /></label>
                      </div>
                    </template>

                    <template v-else-if="element.type === 'video'">
                      <label class="offer-field">
                        <span>Heading (optional)</span>
                        <input v-model.trim="element.heading" type="text" placeholder="e.g. See how it works" />
                      </label>
                      <label class="offer-field">
                        <span>Video</span>
                        <input v-model.trim="element.url" type="url" placeholder="YouTube or Vimeo link, or upload below" />
                        <small v-if="element.url" class="field-note">{{ videoKindLabel(element.url) }}</small>
                        <small v-else class="field-note">Paste a YouTube or Vimeo link, or upload your own file.</small>
                      </label>
                      <div class="image-upload-actions">
                        <input :ref="(el) => setElementVideoInput(element.id, el)" type="file" accept="video/*" hidden @change="handleElementVideoPicked(element, $event)" />
                        <button class="secondary-action compact" type="button" :disabled="Boolean(elementVideoUploading[element.id])" @click.prevent="triggerElementVideoUpload(element.id)">
                          {{ elementVideoUploading[element.id] ? (elementVideoStatus[element.id] || "Uploading...") : "Upload video file" }}
                        </button>
                      </div>
                      <p v-if="elementVideoErrors[element.id]" class="field-error">{{ elementVideoErrors[element.id] }}</p>
                      <div v-if="isEmbedLink(element.url)" class="offer-field">
                        <span>Poster (optional)</span>
                        <ImageUploadField
                          v-model="element.poster"
                          :ratios="1.7777777778"
                          :uploader="uploadPageImage"
                          label="Upload poster"
                          alt="Video poster preview"
                        />
                        <small class="field-note">Vimeo has no automatic thumbnail, and YouTube picks its own frame — set one to control what people see before they press play.</small>
                      </div>
                      <label class="offer-field">
                        <span>Shape</span>
                        <select v-model.number="element.aspect">
                          <option v-for="o in videoShapes" :key="o.value" :value="o.value">{{ o.label }}</option>
                        </select>
                        <small class="field-note">{{ isEmbedLink(element.url)
                          ? "A linked video's shape cannot be detected — pick the one it was filmed in."
                          : "Set automatically when you upload a file; change it if you want a different frame." }}</small>
                      </label>
                      <label class="offer-field">
                        <span>Caption (optional)</span>
                        <input v-model.trim="element.caption" type="text" placeholder="e.g. A two-minute walkthrough" />
                      </label>
                      <template v-if="!isEmbedLink(element.url)">
                        <label class="builder-switch-row">
                          <span class="builder-switch" @click.stop>
                            <input v-model="element.autoplay" type="checkbox" aria-label="Play this video automatically, muted" />
                            <span aria-hidden="true"></span>
                          </span>
                          <span>Play automatically (muted, looping)</span>
                        </label>
                        <small class="field-note">A browser will only start a video on its own with the sound off, so this always mutes and loops.</small>
                        <label class="builder-switch-row">
                          <span class="builder-switch" @click.stop>
                            <input v-model="element.hide_controls" type="checkbox" aria-label="Hide the video control bar" />
                            <span aria-hidden="true"></span>
                          </span>
                          <span>Hide the controls</span>
                        </label>
                        <small class="field-note">The bar goes and the video becomes its own control — a click, tap or Enter pauses it.</small>
                      </template>
                      <small v-else class="field-note">These options apply to an uploaded file. A YouTube or Vimeo video loads only when a visitor presses play, which keeps the page fast and shares nothing with the provider until then.</small>
                      <p v-if="!element.url" class="field-warning">
                        Add a video — this element will not render until it has one.
                      </p>
                    </template>
                    <template v-else-if="element.type === 'before_after'">
                      <label class="offer-field">
                        <span>Heading (optional)</span>
                        <input v-model.trim="element.heading" type="text" placeholder="e.g. The difference one visit makes" />
                      </label>
                      <label class="offer-field">
                        <span>Shape</span>
                        <select v-model.number="element.ratio" @change="resetBeforeAfterCrops(element)">
                          <option v-for="r in beforeAfterShapes" :key="r.value" :value="r.value">{{ r.label }}</option>
                        </select>
                        <small class="field-note">Both photos are cropped to this shape — that is what makes the slider line up.</small>
                      </label>
                      <div class="offer-two-column">
                        <div class="offer-field">
                          <span>Before</span>
                          <ImageUploadField
                            v-model="element.before_url"
                            :crop="element.before_crop"
                            :ratios="element.ratio"
                            :uploader="uploadPageImage"
                            label="Upload before"
                            alt="Before image preview"
                            @update:crop="(rect) => (element.before_crop = rect)"
                          />
                          <input v-model.trim="element.before_label" type="text" placeholder="Before" />
                        </div>
                        <div class="offer-field">
                          <span>After</span>
                          <ImageUploadField
                            v-model="element.after_url"
                            :crop="element.after_crop"
                            :ratios="element.ratio"
                            :uploader="uploadPageImage"
                            label="Upload after"
                            alt="After image preview"
                            @update:crop="(rect) => (element.after_crop = rect)"
                          />
                          <input v-model.trim="element.after_label" type="text" placeholder="After" />
                        </div>
                      </div>
                      <label class="offer-field">
                        <span>Slider starts at {{ element.start }}%</span>
                        <input v-model.number="element.start" type="range" min="0" max="100" step="5" />
                        <small class="field-note">Where the divider sits before anyone touches it — and where it stays if scripts are blocked.</small>
                      </label>
                      <p v-if="!element.before_url || !element.after_url" class="field-warning">
                        Both photos are needed — one image is not a comparison, so this element will not render yet.
                      </p>
                    </template>
                    <template v-else-if="element.type === 'numbered_list'">
                      <label class="offer-field">
                        <span>Heading</span>
                        <input v-model.trim="element.heading" type="text" placeholder="e.g. What's Inside The Course" />
                        <small class="field-note">**text** colours a phrase, ^^text^^ highlights it. Works for benefits or how-it-works steps — the heading decides which.</small>
                      </label>
                      <div v-for="(item, i) in element.items" :key="i" class="element-subrow">
                        <input v-model="element.items[i]" type="text" placeholder="One line — a benefit, or a step" />
                        <button class="danger-action compact" type="button" @click="removeSubItem(element, 'items', i)">Remove</button>
                      </div>
                      <button v-if="(element.items || []).length < 12" class="secondary-action compact" type="button" @click="addSubItem(element, 'items', '')">+ Add line</button>
                      <small v-else class="field-note">12 lines is the maximum.</small>
                    </template>

                    <template v-else-if="element.type === 'quote'">
                      <label class="offer-field">
                        <span>Title (optional)</span>
                        <input v-model.trim="element.title" type="text" placeholder="e.g. What Our Founder Says" />
                      </label>
                      <div class="selectable-price-image-controls" :class="{ 'has-image-preview': element.image_url }">
                        <div v-if="element.image_url" class="selectable-price-image-preview">
                          <img :src="element.image_url" alt="Quote image preview" />
                        </div>
                        <input :ref="(el) => setElementImageInput(element.id, el)" type="file" accept="image/*" hidden @change="handleElementImagePicked(element, $event, 'image_url')" />
                        <button class="secondary-action compact" type="button" :disabled="Boolean(blurbImageUploading[element.id])" @click.prevent="triggerElementImageUpload(element.id)">
                          {{ blurbImageUploading[element.id] ? "Uploading..." : "Upload image (optional)" }}
                        </button>
                      </div>
                      <label class="offer-field">
                        <span>Quote</span>
                        <textarea v-model.trim="element.text" rows="3" placeholder="A line worth pausing on — a principle, a maxim, your own words."></textarea>
                        <small class="field-note">For a customer vouching for the product, use Testimonials instead — a quote is styled so it does not read as an endorsement.</small>
                      </label>
                      <label class="offer-field">
                        <span>Attribution (optional)</span>
                        <input v-model.trim="element.attribution" type="text" placeholder="e.g. Seth Godin" />
                        <small class="field-note">The dash is added for you.</small>
                      </label>
                      <label class="builder-toggle">
                        <input type="checkbox" :checked="Boolean(element.theme && element.theme.bg)" @change="toggleSectionBreak(element, $event, 'accent')" />
                        <span>Break the page style for this section</span>
                      </label>
                      <div v-if="element.theme && element.theme.bg" class="offer-two-column">
                        <label class="offer-field">
                          <span>Background</span>
                          <input v-model.trim="element.theme.bg" type="color" />
                          <small class="field-note">Text colour is chosen automatically so it stays readable.</small>
                        </label>
                        <label class="offer-field">
                          <span>{{ element.style === "fancy" ? "Card" : "Bar" }}</span>
                          <input v-model.trim="element.theme.accent" type="color" />
                        </label>
                      </div>
                      <fieldset class="builder-choice">
                        <legend>Style</legend>
                        <label class="builder-choice-option">
                          <input v-model="element.style" type="radio" value="minimal" />
                          <span><strong>Minimalist</strong> — a bar and italic type, quiet inside body copy.</span>
                        </label>
                        <label class="builder-choice-option">
                          <input v-model="element.style" type="radio" value="fancy" />
                          <span><strong>Fancy</strong> — a coloured card with the image beside the quote.</span>
                        </label>
                      </fieldset>
                    </template>

                    <template v-else-if="element.type === 'bragging_points'">
                      <label class="offer-field">
                        <span>Section heading (optional)</span>
                        <input v-model.trim="element.heading" type="text" placeholder="e.g. By The Numbers" />
                      </label>
                      <div v-for="(item, i) in element.items" :key="i" class="element-subrow">
                        <input v-model.trim="item.value" type="text" placeholder="Value — e.g. $6M+, 12 yrs, Q-Media" />
                        <input v-model.trim="item.label" type="text" placeholder="What it counts — e.g. In sales" />
                        <button class="danger-action compact" type="button" @click="removeSubItem(element, 'items', i)">Remove</button>
                      </div>
                      <button class="secondary-action compact" type="button" @click="addSubItem(element, 'items', { value: '', label: '' })">+ Add point</button>
                      <small class="field-note">One card is full width, two sit side by side, three read 2 + 1.</small>
                      <label class="builder-toggle">
                        <input type="checkbox" :checked="Boolean(element.theme && element.theme.bg)" @change="toggleSectionBreak(element, $event, 'accent')" />
                        <span>Break the page style for this section</span>
                      </label>
                      <div v-if="element.theme && element.theme.bg" class="offer-two-column">
                        <label class="offer-field">
                          <span>Background</span>
                          <input v-model.trim="element.theme.bg" type="color" />
                          <small class="field-note">Text colour is chosen automatically so it stays readable.</small>
                        </label>
                        <label class="offer-field">
                          <span>Cards</span>
                          <input v-model.trim="element.theme.accent" type="color" />
                        </label>
                      </div>
                    </template>

                    <template v-else-if="element.type === 'author_bio'">
                      <ImageUploadField
                        v-model="element.photo_url"
                        :crop="element.image_crop"
                        :ratios="imageRatios.placement.author_bio"
                        :uploader="uploadPageImage"
                        label="Upload photo"
                        alt="Author photo preview"
                        shape="circle"
                        @update:crop="(rect) => (element.image_crop = rect)"
                      />
                      <label class="offer-field"><span>Name</span><input v-model.trim="element.name" type="text" placeholder="e.g. Jordan Belfort" /></label>
                      <label class="offer-field">
                        <span>Credibility headline</span>
                        <input v-model.trim="element.headline" type="text" placeholder="Learn From Someone Who's Done **$6M+** In Sales" />
                        <small class="field-note">**text** colours a phrase, ^^text^^ highlights it.</small>
                      </label>
                      <label class="offer-field"><span>About</span><textarea v-model.trim="element.body" rows="4" placeholder="Why this person is worth listening to."></textarea></label>
                      <label class="builder-toggle">
                        <input type="checkbox" :checked="Boolean(element.theme && element.theme.bg)" @change="toggleSectionBreak(element, $event)" />
                        <span>Break the page style for this section</span>
                      </label>
                      <div v-if="element.theme && element.theme.bg" class="offer-two-column">
                        <label class="offer-field">
                          <span>Background</span>
                          <input v-model.trim="element.theme.bg" type="color" />
                          <small class="field-note">Text colour is chosen automatically so it stays readable.</small>
                        </label>
                        <label class="offer-field">
                          <span>Photo ring</span>
                          <input v-model.trim="element.theme.border" type="color" />
                        </label>
                      </div>
                    </template>

                    <template v-else-if="element.type === 'price_highlight'">
                      <p class="field-note">
                        The prices come from this offer's products — the sale price, and the regular price
                        struck through when one is set. A tiered product shows its lowest price as
                        <strong>as low as&hellip;</strong>, so the figure stays true whichever tier a visitor picks.
                      </p>
                      <label class="offer-field">
                        <span>Main text</span>
                        <input v-model.trim="element.main_text" type="text" placeholder="e.g. Today Only" />
                      </label>
                      <label class="offer-field">
                        <span>Subtext</span>
                        <input v-model.trim="element.subtext" type="text" placeholder="e.g. Lifetime Access" />
                      </label>
                    </template>

                    <template v-else-if="element.type === 'coupon'">
                      <p class="field-note">
                        Pick a coupon you already created, or make one here — the same way a Site can come
                        from the Sites screen or from this builder. The code, value and expiry are copied
                        onto the page when you pick it, so the published coupon keeps working even if the
                        coupon is edited later.
                      </p>
                      <label class="offer-field">
                        <span>Coupon</span>
                        <select :value="element.coupon_id" @focus="ensureCouponsLoaded()"
                                @change="applyCouponToElement(element, $event.target.value)">
                          <option value="">Select a coupon…</option>
                          <option v-for="c in couponsStore.usableCoupons" :key="c.coupon_id" :value="c.coupon_id">
                            {{ c.code }} — {{ couponValueText(c) }}
                          </option>
                          <option value="__new__">+ Create a new coupon…</option>
                        </select>
                      </label>

                      <div v-if="couponCreateFor === element.id" class="wizard-inline-site-create">
                        <div class="offer-three-column">
                          <label class="offer-field">
                            <span>Code <strong>*</strong></span>
                            <input v-model.trim="newCoupon.code" type="text" placeholder="MASSAGE20"
                                   @input="newCoupon.code = newCoupon.code.toUpperCase()" />
                          </label>
                          <label class="offer-field">
                            <span>Discount</span>
                            <select v-model="newCoupon.discount_type">
                              <option value="percent">Percent off</option>
                              <option value="fixed">Amount off</option>
                            </select>
                          </label>
                          <label class="offer-field">
                            <span>{{ newCoupon.discount_type === "percent" ? "Percent" : "Amount" }}</span>
                            <input v-model="newCoupon.value" type="number" min="0" step="1" />
                          </label>
                        </div>
                        <label class="offer-field">
                          <span>Applies</span>
                          <select v-model="newCoupon.duration">
                            <option value="once">Once — a single purchase</option>
                            <option value="forever">Every time — including every renewal</option>
                          </select>
                          <span class="field-note">
                            On a subscription, “every time” discounts every renewal for as long as it runs.
                          </span>
                        </label>
                        <label class="offer-field">
                          <span>Expires on</span>
                          <input v-model="newCoupon.expires_on" type="date" />
                        </label>
                        <button type="button" class="secondary-action"
                                :disabled="!newCoupon.code || couponsStore.saving"
                                @click="createInlineCoupon(element)">
                          {{ couponsStore.saving ? "Creating…" : "Create coupon" }}
                        </button>
                        <p v-if="couponError" class="field-error">{{ couponError }}</p>
                      </div>

                      <label class="offer-field">
                        <span>Headline</span>
                        <input v-model.trim="element.headline" type="text" placeholder="Your first 60-minute massage" />
                      </label>
                      <label class="offer-field">
                        <span>Value shown on the ticket</span>
                        <input v-model.trim="element.value_text" type="text" placeholder="$20 OFF" />
                      </label>
                      <!-- Five looks over one markup shape. Four follow the page preset; `dark` is fixed
                           on purpose, because it is a style rather than a palette. -->
                      <label class="offer-field">
                        <span>Style</span>
                        <select v-model="element.style">
                          <option value="modern">Modern — clean card, pill button</option>
                          <option value="bold">Bold — perforated ticket, framed photo</option>
                          <option value="ribbon">Ribbon — flag banner, photo on the right</option>
                          <option value="dark">Dark — fixed navy and gold</option>
                          <option value="minimalist">Minimalist — plain ticket, red accent</option>
                        </select>
                      </label>
                      <!-- The tenant SAYS which picture. It used to fall back image_url -> product photo
                           -> platform favicon, so a coupon always had an image and there was no way to
                           say "none" -- nor any way to upload one (reported 2026-10-15). -->
                      <label class="offer-field">
                        <span>Picture</span>
                        <select v-model="element.image_source">
                          <option value="none">No image</option>
                          <option value="hero">Same as the hero image</option>
                          <option value="upload">Upload an image</option>
                        </select>
                      </label>
                      <ImageUploadField
                        v-if="element.image_source === 'upload'"
                        v-model="element.image_url"
                        :crop="element.image_crop"
                        :ratios="imageRatios.placement.coupon"
                        :uploader="uploadPageImage"
                        alt="Coupon image preview"
                        @update:crop="(rect) => (element.image_crop = rect)"
                      />
                      <label class="offer-field">
                        <span>Terms (optional)</span>
                        <input v-model.trim="element.terms" type="text" placeholder="New clients only." />
                      </label>
                      <label v-if="couponNeedsDestination" class="offer-field">
                        <span>Destination link</span>
                        <input v-model.trim="element.destination_url" type="url" placeholder="https://…" />
                        <span class="field-note">This offer has no checkout, so the ticket links here instead.</span>
                      </label>
                    </template>

                    <template v-else-if="element.type === 'client_marquee'">
                      <input v-model.trim="element.heading" type="text" placeholder="Section heading (optional)" />
                      <div v-for="(logo, i) in element.logos" :key="i" class="element-subrow">
                        <input v-model.trim="logo.name" type="text" placeholder="Client name — shown as text when there is no logo" />
                        <div class="selectable-price-image-controls" :class="{ 'has-image-preview': logo.image_url }">
                          <div v-if="logo.image_url" class="selectable-price-image-preview"><img :src="logo.image_url" alt="Logo preview" /></div>
                          <input :ref="(el) => setSubImageInput(subImgKey(element, 'logos', i), el)" type="file" accept="image/*" hidden @change="handleSubImagePicked(logo, 'image_url', subImgKey(element, 'logos', i), $event)" />
                          <button class="secondary-action compact" type="button" :disabled="Boolean(subImageUploading[subImgKey(element, 'logos', i)])" @click.prevent="triggerSubImageUpload(subImgKey(element, 'logos', i))">
                            {{ subImageUploading[subImgKey(element, 'logos', i)] ? "Uploading..." : "Upload logo" }}
                          </button>
                          <input v-model.trim="logo.image_url" type="url" placeholder="or paste image URL" />
                        </div>
                        <div v-if="subImageErrors[subImgKey(element, 'logos', i)]" class="price-image-error">{{ subImageErrors[subImgKey(element, 'logos', i)] }}</div>
                        <button class="danger-action compact" type="button" @click="removeSubItem(element, 'logos', i)">Remove</button>
                      </div>
                      <button class="secondary-action compact" type="button" @click="addSubItem(element, 'logos', { image_url: '', name: '' })">+ Add logo</button>
                      <small class="field-note">A name alone is enough — it renders as a wordmark. Add a logo to show that instead. Transparent PNGs sit best on any theme.</small>
                      <div class="offer-two-column">
                        <label class="offer-field">
                          <span>Scrolling</span>
                          <select v-model="element.scroll">
                            <option value="auto">Auto — scrolls once there are 5 or more</option>
                            <option value="always">Always scroll</option>
                            <option value="never">Never scroll</option>
                          </select>
                        </label>
                        <label class="offer-field">
                          <span>Logo backing</span>
                          <select v-model="element.logo_backing">
                            <option value="card">Card — safe on any theme</option>
                            <option value="none">None — logos sit on the page</option>
                          </select>
                        </label>
                      </div>
                      <label v-if="element.scroll !== 'never'" class="offer-field">
                        <span>Scroll Speed</span>
                        <div class="builder-speed-row">
                          <span aria-hidden="true" title="Slower">&#128034;</span>
                          <input
                            :value="BRAND_MARQUEE_MIN + BRAND_MARQUEE_MAX - (Number(element.scroll_seconds) || 30)"
                            type="range"
                            :min="BRAND_MARQUEE_MIN"
                            :max="BRAND_MARQUEE_MAX"
                            step="1"
                            aria-label="Marquee scroll speed"
                            @input="element.scroll_seconds = BRAND_MARQUEE_MIN + BRAND_MARQUEE_MAX - Number($event.target.value)"
                          />
                          <span aria-hidden="true" title="Faster">&#128007;</span>
                        </div>
                      </label>
                    </template>

                    <template v-else-if="element.type === 'faq'">
                      <input :value="element.heading" type="text" placeholder="Section heading (optional)" @input="applyTitleCaseInput((value) => { element.heading = value; }, $event)" />
                      <!-- The browser does this natively through a shared `name` on <details>, so the
                           keyboard behaviour is its own and nothing waits on a script. -->
                      <label class="builder-toggle">
                        <input v-model="element.one_at_a_time" type="checkbox" />
                        <span>Open one question at a time</span>
                      </label>
                      <div v-for="(item, i) in element.items" :key="i" class="element-subrow">
                        <input :value="item.question" type="text" placeholder="Question" @input="applyTitleCaseInput((value) => { item.question = value; }, $event)" />
                        <textarea v-model.trim="item.answer" rows="2" placeholder="Answer"></textarea>
                        <button class="danger-action compact" type="button" @click="removeSubItem(element, 'items', i)">Remove</button>
                      </div>
                      <button class="secondary-action compact" type="button" @click="addSubItem(element, 'items', { question: '', answer: '' })">+ Add question</button>
                    </template>

                    <template v-else-if="element.type === 'reviews'">
                      <input :value="element.heading" type="text" placeholder="Customer reviews"
                             @input="applyTitleCaseInput((value) => { element.heading = value; }, $event)" />
                      <p class="element-empty">
                        Shows every approved review of this page's product, newest first, with the star
                        rating search engines read. Remove this section and the stars go with it — the
                        rating has to describe reviews a reader can actually see.
                      </p>
                    </template>

                    <template v-else-if="element.type === 'product_details'">
                      <p class="element-empty">On a page selling several products, this block follows the carousel — as the visitor swipes, it swaps to the current product's gallery, badges and description. Nothing to configure.</p>
                    </template>

                    <template v-else-if="element.type === 'social_links'">
                      <input v-model.trim="element.heading" type="text" placeholder="Section heading (optional)" />

                      <!-- INHERITING. The same override-or-inherit choice the page avatar has, shown the same
                           way: say which source is in force, and give one button to change it. The element
                           starts with no items, so a tenant who never opens this keeps the old behaviour. -->
                      <template v-if="!(element.items || []).length">
                        <p v-if="builderSiteProfiles.length" class="element-empty">
                          Showing {{ builderSiteProfiles.length }} profile{{ builderSiteProfiles.length === 1 ? "" : "s" }}
                          from <strong>{{ builderSiteName || "your Site" }}</strong>, so you enter them once instead
                          of on every page. Change them in <strong>Sites → edit your Site → Business identity</strong>.
                        </p>
                        <ul v-if="builderSiteProfiles.some((p) => linkClicksFor(p.url) !== null)" class="link-click-list">
                          <li v-for="p in builderSiteProfiles" :key="p.url">
                            <span>{{ p.url }}</span>
                            <strong>{{ linkClicksFor(p.url) ?? 0 }} ↗</strong>
                          </li>
                        </ul>
                        <p v-else class="element-empty is-warning">
                          <strong>No links yet, so this section shows nothing.</strong>
                          Add them to your Site's Business identity to reuse them on every page, or list them just
                          for this page below.
                        </p>
                        <button class="secondary-action compact" type="button" @click="element.items = [{ url: '' }]">
                          Use links just for this page
                        </button>
                      </template>

                      <!-- OVERRIDDEN. -->
                      <template v-else>
                        <div v-for="(item, i) in element.items" :key="i" class="element-subrow">
                          <input v-model.trim="item.url" type="url" placeholder="https://instagram.com/yourname" autocapitalize="off" spellcheck="false" />
                          <span v-if="linkClicksFor(item.url) !== null" class="link-click-count" :title="linkClicksFor(item.url) + ' people have tapped this link'">{{ linkClicksFor(item.url) }} ↗</span>
                          <button class="link-danger" type="button" @click="element.items.splice(i, 1)">Remove</button>
                        </div>
                        <button class="secondary-action compact" type="button" @click="element.items.push({ url: '' })">+ Add a link</button>
                        <button class="secondary-action compact" type="button" @click="element.items = []">Use my Site's profiles</button>
                        <p class="element-empty">
                          Any link works here — these are shown to visitors, not claimed as your identity, so they
                          never affect what search engines are told about who you are. Only profiles on your Site's
                          Business identity do that.
                          <template v-if="!builderSiteHasCustomDomain">
                            On your free platform address only well-known profile sites become tappable links —
                            anything else is shown but not clickable until you connect a custom domain.
                          </template>
                        </p>
                      </template>
                    </template>

                    <!-- WHAT is offered is not edited here. The product and its price come from the
                         product carrying a `post_registration` price, so this editor holds copy only —
                         the same rule every other funnel role follows. -->
                    <template v-else-if="element.type === 'post_registration_offer'">
                      <p class="element-hint">
                        Shown only after someone registers. It offers whichever of this offer's products has a
                        “Offered right after a free registration” price — set that on the product to choose it.
                      </p>
                      <input v-model.trim="element.headline" type="text" placeholder="Heading (optional)" />
                      <input v-model.trim="element.subheadline" type="text" placeholder="Subheading (optional)" />
                      <input v-model.trim="element.claim_label" type="text" placeholder="Button label (optional)" />
                      <input v-model.trim="element.decline_label" type="text" placeholder="Decline link (optional)" />
                    </template>

                    <template v-else-if="element.type === 'tip_jar'">
                      <input v-model.trim="element.heading" type="text" placeholder="Section heading (optional)" />
                      <!-- WHERE the tip lands, chosen rather than typed. The three platforms take a handle,
                           which cannot be a phishing link and cannot be pasted wrong. -->
                      <select v-model="element.destination" @change="onTipDestinationChange(element)">
                        <option v-for="option in TIP_DESTINATIONS" :key="option.value" :value="option.value">
                          {{ option.label }}
                        </option>
                      </select>

                      <template v-if="element.destination === 'junior_bay'">
                        <div v-if="tipJarPages.length" class="element-subrow">
                          <select v-model="element.page_id" @change="applyTipJarPage(element)">
                            <option value="">Choose your tip jar page…</option>
                            <option v-for="page in tipJarPages" :key="page.page_id" :value="page.page_id">
                              {{ page.name || "Untitled page" }}
                            </option>
                          </select>
                        </div>
                        <div v-else class="element-empty tip-jar-pitch">
                          <p>
                            <strong>Want to keep most or all of your tip income?</strong>
                            Everywhere else, the fees come out of your tip. Here, your customer can cover them.
                          </p>
                          <!-- A button, not a link: this is an action that takes the tenant somewhere and
                               changes what they have, which is the one thing a link in a paragraph reads as
                               least like. -->
                          <button class="primary-action compact" type="button"
                                  :disabled="tipJarCreating" @click="startTipJarProduct(element)">
                            {{ tipJarCreating ? "Creating your page…" : "Create your free Tip Jar page" }}
                          </button>
                          <p>We'll build it, publish it and link it here — yours to edit afterwards.</p>
                        </div>
                      </template>

                      <input
                        v-else-if="element.destination !== 'other'"
                        v-model.trim="element.handle"
                        type="text"
                        :placeholder="tipHandlePlaceholder(element.destination)"
                        autocapitalize="off"
                        spellcheck="false"
                        @input="applyTipHandle(element)"
                      />

                      <input v-else v-model.trim="element.url" type="url" placeholder="https://…"
                             autocapitalize="off" spellcheck="false" />

                      <input v-model.trim="element.label" type="text" placeholder="Leave a tip" />
                      <input v-model.trim="element.note" type="text" placeholder="One line under the button (optional)" />
                      <p v-if="element.url" class="element-empty">Goes to <code>{{ element.url }}</code></p>
                      <!-- A handle that built nothing is silent otherwise: the button simply never appears,
                           and the tenant is left to guess that they pasted a whole URL into a name box. -->
                      <p v-else-if="element.handle" class="element-empty">
                        That looks like a full address. Enter just your username — the
                        {{ tipHandlePlaceholder(element.destination).split("/")[0] }} part is added for you.
                      </p>
                      <p class="element-empty">
                        A link, not a checkout — this page takes no money itself, so the tip lands wherever you
                        already accept them.
                        <template v-if="!builderSiteHasCustomDomain && element.destination === 'other'">
                          On your free platform address only well-known destinations become tappable, and payment
                          handles like PayPal.me are deliberately not among them; connect a custom domain to link
                          anywhere.
                        </template>
                      </p>
                    </template>

                    <template v-else-if="element.type === 'link_cards'">
                      <input v-model.trim="element.heading" type="text" placeholder="Section heading (optional)" />
                      <div v-for="(item, i) in element.items" :key="i" class="element-subrow">
                        <input :value="item.label" type="text" placeholder="Card title — e.g. My Amazon storefront" @input="applyTitleCaseInput((value) => { item.label = value; }, $event)" />
                        <input v-model.trim="item.url" type="url" placeholder="https://…" autocapitalize="off" spellcheck="false" />
                        <span v-if="linkClicksFor(item.url) !== null" class="link-click-count" :title="linkClicksFor(item.url) + ' people have tapped this card'">{{ linkClicksFor(item.url) }} ↗</span>
                        <textarea v-model.trim="item.description" rows="2" placeholder="One line about it (optional)"></textarea>
                        <div class="selectable-price-image-controls" :class="{ 'has-image-preview': item.image_url }">
                          <div v-if="item.image_url" class="selectable-price-image-preview"><img :src="item.image_url" alt="Card image preview" /></div>
                          <input :ref="(el) => setSubImageInput(subImgKey(element, 'items', i), el)" type="file" accept="image/*" hidden @change="handleSubImagePicked(item, 'image_url', subImgKey(element, 'items', i), $event)" />
                          <button class="secondary-action compact" type="button" :disabled="Boolean(subImageUploading[subImgKey(element, 'items', i)])" @click.prevent="triggerSubImageUpload(subImgKey(element, 'items', i))">
                            {{ subImageUploading[subImgKey(element, 'items', i)] ? "Uploading..." : "Upload image" }}
                          </button>
                          <input v-model.trim="item.image_url" type="url" placeholder="or paste image URL" />
                        </div>
                        <div v-if="subImageErrors[subImgKey(element, 'items', i)]" class="price-image-error">{{ subImageErrors[subImgKey(element, 'items', i)] }}</div>
                        <button class="danger-action compact" type="button" @click="removeSubItem(element, 'items', i)">Remove</button>
                      </div>
                      <button class="secondary-action compact" type="button" @click="addSubItem(element, 'items', { url: '', label: '', description: '', image_url: '' })">+ Add link</button>
                      <p v-if="!onCustomDomainForLinks" class="element-empty">
                        On your free {{ hostingSuffixHint }} address only well-known destinations become tappable links —
                        the rest still appear, just not clickable. This protects everyone sharing that address from
                        one bad link. Connect your own domain and every destination becomes a real link.
                      </p>
                    </template>

                    <template v-else-if="element.type === 'related_products'">
                      <input v-model.trim="element.heading" type="text" placeholder="Section heading (optional)" />
                      <p class="element-empty">Automatically shows other Site pages in the same category as this one — a same-category rail for internal linking. It fills itself; there's nothing to pick.</p>
                    </template>

                </template>
              </template>
        </div>
        <footer class="section-editor-footer">
          <button class="secondary-action" type="button" @click="cancelSectionEditor">Cancel</button>
          <button v-if="sectionEditor.isNew" class="primary-action" type="button" @click="commitNewSection()">Add Section</button>
          <button v-else class="primary-action" type="button" @click="closeSectionEditor()">Done</button>
        </footer>
      </section>
    </div>
    <div v-if="ribbonPicker.element" class="modal-backdrop offer-selector-backdrop" @click.self="closeRibbonPagePicker">
      <section class="modal-card offer-product-selector-modal" role="dialog" aria-modal="true" aria-labelledby="ribbonPickerTitle">
        <header class="modal-card-header">
          <h2 id="ribbonPickerTitle">Choose a page to promote</h2>
          <button type="button" class="modal-close" aria-label="Close page picker" @click="closeRibbonPagePicker">×</button>
        </header>
        <div class="offer-product-selector-body">
          <input v-model.trim="ribbonPicker.search" class="offer-product-search" type="search" placeholder="Search pages..." />
          <div v-if="!ribbonPickerPages.length" class="selector-load-state">
            There are no published pages to choose from. Publish another landing page and it will appear here.
          </div>
          <div v-else class="selector-grid">
            <!-- overlay: the picture is the point here and the NAME is the disambiguator, since two pages
                 can promote the same product and look identical. -->
            <SelectorCard
              v-for="page in ribbonPickerPages"
              :key="page.page_id"
              :image="pageImage(page)"
              :title="page.name"
              fallback-title="Untitled page"
              :selected="ribbonPicker.element?.cta?.page_id === page.page_id"
              overlay
              @choose="chooseRibbonPage(page)"
            >
              <span class="selector-card-sub">{{ page.route?.slug ? "/" + String(page.route.slug).replace(/^\//, "") : "" }}</span>
            </SelectorCard>
          </div>
        </div>
        <footer class="modal-footer">
          <button class="secondary-action" type="button" @click="closeRibbonPagePicker">Cancel</button>
        </footer>
      </section>
    </div>
    <div v-if="wizardOpen" class="modal-backdrop" @click.self="closeWizard">
      <section class="modal-card landing-wizard-modal" role="dialog" aria-modal="true" aria-labelledby="landingWizardTitle">
        <header class="modal-card-header">
          <div>
            <h2 id="landingWizardTitle">{{ isEditingOfferless ? "Edit page" : "Create Landing Page" }}</h2>
            <!-- No "Step 1 of 5" line: the rail below says where you are AND what each step holds,
                 which is strictly more than a counter, and two of them disagreeing is a bug waiting. -->
          </div>
          <button type="button" class="modal-close" aria-label="Close landing page wizard" @click="closeWizard">×</button>
        </header>

        <!-- The shared step rail, replacing three anonymous dots. Dots said how MANY steps there were and
             nothing about what they held; the labels answer "how much is left" without counting.
             The step count varies here -- a Social Page skips the goal step -- so the labels are computed. -->
        <WizardSteps v-if="!isEditingOfferless" :steps="wizardStepLabels" :current="displayStep" />

        <div class="landing-wizard-body">
          <section v-if="sitePhase" class="wizard-step">
            <header class="wizard-step-header">
              <h3>Choose a Site</h3>
              <p>Which website will this page live under? A landing page belongs to one Site.</p>
            </header>
            <div v-if="sitesStore.sites.length" class="wizard-choice-list">
              <WizardChoiceCard
                v-for="s in sitesStore.sites"
                :key="s.site_id"
                :title="s.name || s.site_id"
                :description="s.hosting?.custom_domain || s.hosting?.platform_hostname || ''"
                :selected="!siteCreateOpen && selectedSiteId === s.site_id"
                @select="selectExistingSite(s.site_id)"
              />
              <WizardChoiceCard
                title="+ New Site"
                description="Create a new website to hold this page."
                :selected="siteCreateOpen"
                @select="openInlineSiteCreate"
              />
            </div>
            <div v-if="siteCreateOpen || !sitesStore.sites.length" class="wizard-inline-site-create">
              <p v-if="!sitesStore.sites.length" class="field-note">You don't have a Site yet — create your first one to hold this page.</p>
              <label class="offer-field">
                <span>Site name</span>
                <input :value="newSiteName" type="text" placeholder="My Shop"
                       @input="applyTitleCaseInput((value) => { newSiteName = value; }, $event)" />
              </label>
              <StoreAddressField
                v-model="newSiteSubdomain"
                v-model:available="siteAvailable"
                v-model:normalized="siteNormalized"
                :name="newSiteName"
                :hosting-domain="sitesStore.hostingDomain || 'jbay.uk'"
                label="Store address"
                placeholder="my-shop"
              />
              <button type="button" class="secondary-action" :disabled="!canCreateInlineSite" @click="createInlineSite">
                {{ creatingSite ? "Creating…" : "Create Site" }}
              </button>
            </div>
            <!-- A brand belongs to the business, so the moment a Site is chosen or created there is a
                 place to put one (author, 2026-11-03). Optional: with no brand the page is headed by the
                 Site's own name, which is the right answer for a single-brand shop. -->
            <div v-if="selectedSite" class="offer-field wizard-site-brands">
              <span>Brands for {{ selectedSite.name || "this site" }}</span>
              <small class="field-note">
                Optional. A brand added here is selectable as this page's heading. With none, pages are
                headed <strong>{{ selectedSite.organization?.name || selectedSite.name }}</strong>.
              </small>
              <ul v-if="selectedSiteBrands.length" class="wizard-site-brand-list">
                <li v-for="b in selectedSiteBrands" :key="b">{{ b }}</li>
              </ul>
              <div class="brand-row">
                <input v-model.trim="newSiteBrand" type="text" placeholder="e.g. Luxe Wellness"
                       @keydown.enter.prevent="addSiteBrand" />
                <button type="button" class="secondary-action compact"
                        :disabled="!newSiteBrand || addingBrand" @click="addSiteBrand">
                  {{ addingBrand ? "Adding…" : "+ Add brand" }}
                </button>
              </div>
              <p v-if="brandError" class="field-error">{{ brandError }}</p>
            </div>
            <p v-if="siteStepError" class="field-error">{{ siteStepError }}</p>
          </section>

          <section v-else-if="wizardStep === 1" class="wizard-step">
            <div class="wizard-choice-list">
              <WizardChoiceCard title="Offer page" :selected="form.pageKind === 'offer'"
                description="A landing page for a single offer — checkout or lead capture."
                @select="form.pageKind = 'offer'" />
              <WizardChoiceCard title="Storefront homepage" :selected="form.pageKind === 'storefront'"
                description="A brand hero + a grid of your products, each linking to its page."
                @select="form.pageKind = 'storefront'" />
              <WizardChoiceCard title="Category page" :selected="form.pageKind === 'category'"
                description="Lists every attached page in one category — fills itself as you add products."
                @select="selectCategoryKind" />
              <WizardChoiceCard title="Store profile" :selected="form.pageKind === 'profile'"
                description="An &quot;about&quot; page with your store's identity, contact, and catalog — builds trust and SEO."
                @select="form.pageKind = 'profile'" />
            </div>
            <template v-if="form.pageKind === 'offer'">
              <header class="wizard-step-header">
                <h3>Choose an Offer</h3>
                <p>The offer controls whether this flow is transaction checkout or lead generation.</p>
              </header>
              <input v-model.trim="offerSearch" class="landing-search full" type="search" placeholder="Search offers..." />
            <div v-if="offersLoading || productsLoading" class="selector-load-state">Loading offers...</div>
            <div v-else-if="!wizardOffers.length" class="selector-load-state">No offers found. Create an offer first.</div>
            <div v-else class="wizard-offer-list">
              <button
                v-for="offer in wizardOffers"
                :key="offer.offer_id"
                type="button"
                class="wizard-offer-card"
                :class="{ selected: form.offer_id === offer.offer_id }"
                @click="selectOffer(offer)"
              >
                <span class="wizard-offer-image">
                  <img v-if="offerImage(offer)" :src="offerImage(offer)" :alt="offer.name || 'Offer image'" />
                  <svg v-else fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M20 12v7.5A1.5 1.5 0 0 1 18.5 21h-13A1.5 1.5 0 0 1 4 19.5V12m16 0H4m16 0h-4.5A3.5 3.5 0 0 0 19 8.5 2.5 2.5 0 0 0 14.5 7L12 12m-8 0h4.5A3.5 3.5 0 0 1 5 8.5 2.5 2.5 0 0 1 9.5 7L12 12m0 0v9" />
                  </svg>
                </span>
                <span>
                  <strong>{{ offer.name || "Untitled Offer" }}</strong>
                  <small>{{ offerIntentLabel(offer) }} · {{ offerItemCount(offer) }} item(s)</small>
                </span>
                <!-- The offer picker keeps its own card shape (it carries an image) but shares the ONE
                     selected-state, so "chosen" looks the same everywhere a tenant chooses something. -->
                <span class="wizard-choice-check" aria-hidden="true">✓</span>
              </button>
            </div>
            </template>
          </section>

          <section v-else-if="wizardStep === 3 && form.pageKind === 'storefront'" class="wizard-step">
            <header class="wizard-step-header">
              <h3>Build your storefront</h3>
              <p>Name your store, then pick which pages appear in the product grid.</p>
            </header>
            <p v-if="selectedSiteHomepageLabel" class="wizard-warning">
              ⚠ {{ selectedSite?.name }} already has a homepage ({{ selectedSiteHomepageLabel }}). Creating this will replace it as the “/” page; the old one stays live at its own slug.
            </p>
            <label class="offer-field">
              <span>Page name (internal)</span>
              <input v-model.trim="form.name" type="text" placeholder="Storefront homepage" />
            </label>
            <div class="offer-field">
              <span>Store name (shown as the headline)</span>
              <!-- Choose an existing brand OR a custom name — mutually exclusive. The toggle appears only when the
                   business has brands set up; with none, only the custom-name box shows. -->
              <div v-if="storeBrands.length" class="storefront-name-modes">
                <button type="button" class="storefront-name-mode" :class="{ active: storefrontNameMode === 'brand' }" @click="setStorefrontNameMode('brand')">Use a brand</button>
                <button type="button" class="storefront-name-mode" :class="{ active: storefrontNameMode === 'custom' }" @click="setStorefrontNameMode('custom')">Custom name</button>
              </div>
              <select v-if="storeBrands.length && storefrontNameMode === 'brand'" v-model="storefrontBrand">
                <option v-for="b in storeBrands" :key="b" :value="b">{{ b }}</option>
              </select>
              <input v-else v-model.trim="form.storefront.headline" type="text" placeholder="Your store name" />
              <small v-if="showDupNameWarning" class="storefront-dup-warning">
                ⚠ Another of your storefronts already uses “{{ duplicateStoreName }}”. You can still use it.
                <button type="button" class="link-btn" @click="dupNameDismissed = duplicateStoreName">Dismiss</button>
              </small>
            </div>
            <label class="offer-field">
              <span>Tagline (optional)</span>
              <input v-model.trim="form.storefront.tagline" type="text" placeholder="What your store is about" />
            </label>
            <div class="offer-field">
              <span>Logo (optional)</span>
              <div class="storefront-logo-field">
                <div class="storefront-logo-preview" :class="{ faux: !form.storefront.logo_url }">
                  <img v-if="form.storefront.logo_url" :src="form.storefront.logo_url" alt="Store logo preview" />
                  <svg v-else viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path d="M10.707 2.293a1 1 0 00-1.414 0l-7 7a1 1 0 001.414 1.414L4 10.414V17a1 1 0 001 1h2a1 1 0 001-1v-2a1 1 0 011-1h2a1 1 0 011 1v2a1 1 0 001 1h2a1 1 0 001-1v-6.586l.293.293a1 1 0 001.414-1.414l-7-7z" /></svg>
                </div>
                <div class="storefront-logo-actions">
                  <input ref="storefrontLogoInput" type="file" accept="image/*" class="visually-hidden" @change="onStorefrontLogoPicked" />
                  <button type="button" class="secondary-action compact" :disabled="storefrontLogoUploading" @click="$refs.storefrontLogoInput.click()">
                    {{ storefrontLogoUploading ? "Uploading…" : (form.storefront.logo_url ? "Replace logo" : "Upload logo") }}
                  </button>
                  <button v-if="form.storefront.logo_url" type="button" class="link-danger-btn" @click="form.storefront.logo_url = ''">Remove</button>
                  <small class="field-note">No logo? We'll show a clean placeholder mark.</small>
                  <small v-if="storefrontLogoError" class="field-error">{{ storefrontLogoError }}</small>
                </div>
              </div>
            </div>
            <label class="offer-field">
              <span>Grid heading (optional)</span>
              <input v-model.trim="form.storefront.heading" type="text" placeholder="Shop all" />
            </label>
            <div class="offer-field">
              <span>Products in the grid</span>
              <!-- Reuse: embed a collection that already exists on this Site instead of defining products here.
                   Only offered when the Site has collections to pick (plans/SITE_COLLECTIONS.md — reusable playlists). -->
              <div v-if="siteCollections.length" class="storefront-name-modes">
                <button type="button" class="storefront-name-mode" :class="{ active: form.storefront.source !== 'existing' }" @click="form.storefront.source = 'new'">Define products here</button>
                <button type="button" class="storefront-name-mode" :class="{ active: form.storefront.source === 'existing' }" @click="form.storefront.source = 'existing'">Use an existing collection</button>
              </div>
              <template v-if="form.storefront.source === 'existing'">
                <select v-model="form.storefront.existingCollectionId">
                  <option value="">Choose a collection…</option>
                  <option v-for="c in siteCollections" :key="c.collection_id" :value="c.collection_id">{{ c.name || c.collection_id }} · {{ collectionRuleLabel(c) }}</option>
                </select>
                <small class="field-note">This page shows that collection's products. Edit its contents on the Collections screen — changes apply everywhere the collection is used.</small>
              </template>
              <template v-else>
                <label class="builder-toggle"><input v-model="form.storefront.autoFill" type="checkbox" /><span>Show all my products automatically</span></label>
                <small v-if="form.storefront.autoFill" class="field-note">The grid fills itself with every offer page on this Site and stays current as you add more — you can create this homepage now with no offers yet.</small>
                <template v-else>
                  <div v-if="storefrontCandidatePages.length" class="storefront-page-picker">
                    <label v-for="page in storefrontCandidatePages" :key="page.page_id" class="storefront-page-option">
                      <input type="checkbox" :value="page.page_id" v-model="form.storefront.items" />
                      <span>{{ page.name || page.page_id }}<span v-if="page.status !== 'published'" class="page-picker-draft">draft</span></span>
                      <em>/{{ page.route?.slug || '' }} · <span class="page-picker-id">{{ page.page_id }}</span></em>
                    </label>
                  </div>
                  <small v-else>No products on this Site yet — attach an offer page to this Site (or turn on “Show all my products”). Only products on this Site can appear in the grid, so their cards link to real store pages.</small>
                </template>
              </template>
            </div>
          </section>

          <section v-else-if="wizardStep === 3 && form.pageKind === 'category'" class="wizard-step">
            <header class="wizard-step-header">
              <h3>Build a category page</h3>
              <p>Pick a category. The page lists every page you've attached to your Site in that category — new ones appear automatically.</p>
            </header>
            <label class="offer-field">
              <span>Category</span>
              <select v-model="form.categoryKey">
                <option value="">Choose a category…</option>
                <option v-for="c in storefrontCategories" :key="c.key" :value="c.key">{{ c.label }}</option>
              </select>
            </label>
            <label class="offer-field">
              <span>Page name (internal)</span>
              <input v-model.trim="form.name" type="text" :placeholder="categoryLabel(form.categoryKey) || 'Category page'" />
            </label>
            <label class="offer-field">
              <span>Heading (shown on the page)</span>
              <input v-model.trim="form.storefront.heading" type="text" :placeholder="categoryLabel(form.categoryKey) || 'Category'" />
            </label>
            <small v-if="!storefrontCategories.length">No product categories yet — add categories to your products first.</small>
          </section>

          <section v-else-if="wizardStep === 3 && form.pageKind === 'profile'" class="wizard-step">
            <header class="wizard-step-header">
              <h3>Store profile page</h3>
              <p>An "about" page. Its content — your store name, description, contact, catalog — comes from your Site's business profile, so keep that up to date on the Sites screen.</p>
            </header>
            <label class="offer-field">
              <span>Page name (internal)</span>
              <input v-model.trim="form.name" type="text" placeholder="About / Store profile" />
            </label>
            <label class="offer-field">
              <span>Heading (shown on the page)</span>
              <input v-model.trim="form.storefront.heading" type="text" placeholder="About our store" />
            </label>
          </section>

          <!-- A link hub is addressed by its HANDLE, not by a page slug, so the wizard asks for one here
               rather than sending the tenant into Site settings to find a field they would not think to look
               for (author, 2026-09-17: "we cannot let the tenant get into the weeds of a site"). It stands
               exactly where the Goal step would be, which a Social Page skips. -->
          <section v-else-if="wizardStep === 2 && wizardAsksUsername" class="wizard-step">
            <header class="wizard-step-header">
              <h3>Choose your username</h3>
              <p>This is your link-in-bio address — the one you put in your profile. Short is better.</p>
            </header>
            <StoreAddressField
              v-model="form.creatorUsername"
              v-model:available="creatorNameAvailable"
              v-model:normalized="creatorNameNormalized"
              :name="creatorUsernameSeed"
              :hosting-domain="sitesStore.creatorDomain"
              :site-id="selectedSiteId"
              prefix
              label="Username"
              placeholder="yourname"
            />
            <p class="field-note">
              You can change this later in Sites. Your store keeps its own address either way.
              <template v-if="!sitesStore.creatorServing">
                Link-in-bio addresses aren't live yet — choosing now reserves this name for you.
              </template>
            </p>
          </section>

          <section v-else-if="wizardStep === 2" class="wizard-step">
            <header class="wizard-step-header">
              <h3>Page Goal</h3>
              <p>Where will this page's traffic come from? This decides what the page starts with — you can change any of it later.</p>
              <p class="field-note">This only sets what's <em>on</em> the page. Whether it appears in search is a Site-level setting (Sites → search visibility), not a per-page choice.</p>
            </header>
            <div class="wizard-choice-list">
              <!-- The goal card carries an extra line the others do not (what the goal SEEDS), which is what
                   the component's default slot is for -- rather than every card growing a third prop. -->
              <WizardChoiceCard
                v-for="option in goalOptions"
                :key="option.value"
                :title="option.label"
                :description="option.note"
                :selected="form.goal === option.value"
                @select="form.goal = option.value"
              >
                <span v-if="goalSeedLabels(option.value).length" class="wizard-goal-adds">
                  Starts with: {{ goalSeedLabels(option.value).join(", ") }}
                </span>
                <!-- "the offer only" is offer-page wording, and this step now also serves storefront,
                     category and store-profile pages, which have no offer at all (P3). -->
                <span v-else class="wizard-goal-adds is-lean">
                  {{ form.pageKind === "offer" ? "Starts with the offer only" : "Starts with nothing extra" }}
                </span>
              </WizardChoiceCard>
            </div>
          </section>

          <section v-else-if="wizardStep === 3" class="wizard-step">
            <header class="wizard-step-header">
              <h3>Configure Page</h3>
              <p>Pick a preset. The call-to-action is determined by the offer — the page just renders it.</p>
            </header>

            <div v-if="selectedOffer" class="wizard-selected-summary">
              <strong>{{ selectedOffer.name }}</strong>
              <span class="page-source-badge">{{ offerIntentLabel(selectedOffer) }}</span>
            </div>

            <div class="offer-two-column">
              <label class="offer-field">
                <span>Preset</span>
                <select v-model="form.preset">
                  <option v-for="option in presetOptions" :key="option.value" :value="option.value">
                    {{ option.label }}
                  </option>
                </select>
              </label>
            </div>

            <div class="lead-action-summary">
              <strong>Call to action: {{ ctaTypeLabel(selectedOfferCta.type) }}</strong>
              <span>{{ ctaTypeDescription(selectedOfferCta.type) }}</span>
              <code v-if="selectedOfferCta.target">{{ selectedOfferCta.target }}</code>
            </div>
          </section>

          <section v-else class="wizard-step">
            <header class="wizard-step-header">
              <h3>Review Page</h3>
              <p>This creates the page document and lets the publishing pipeline render it.</p>
            </header>
            <div class="wizard-review-grid">
              <div><span>Offer</span><strong>{{ selectedOffer?.name || "None selected" }}</strong></div>
              <div><span>Intent</span><strong>{{ selectedOfferIntent === "lead_gen" ? "Lead generation" : "Transaction" }}</strong></div>
              <div><span>Goal</span><strong>{{ goalLabel(form.goal) || "Not set" }}</strong></div>
              <div><span>Template</span><strong>{{ selectedTemplateLabel }}</strong></div>
              <div><span>Preset</span><strong>{{ selectedPresetLabel }}</strong></div>
              <div><span>Page ID</span><strong>{{ form.page_id }}</strong></div>
              <div><span>Published path</span><strong>/{{ form.page_id }}/index.html</strong></div>
            </div>
            <!-- The composer decides the section list from offer_type x goal; show it before the builder opens. -->
            <div class="wizard-sections-summary">
              <span>Sections</span>
              <strong>{{ wizardSectionLabels.join(", ") }}</strong>
            </div>
            <details class="offer-json-preview">
              <summary>Generated page JSON</summary>
              <pre>{{ JSON.stringify(draftPage, null, 2) }}</pre>
            </details>
          </section>

          <div v-if="wizardError" class="keys-status-banner error">{{ wizardError }}</div>
        </div>

        <footer class="modal-footer">
          <template v-if="sitePhase">
            <button class="secondary-action" type="button" @click="closeWizard">Cancel</button>
            <button class="primary-action" type="button" :disabled="!canLeaveSiteStep" @click="leaveSiteStep">Next</button>
          </template>
          <template v-else>
          <button class="secondary-action" type="button" @click="backFromStep">
            {{ isEditingOfferless ? "Cancel" : "Back" }}
          </button>
          <template v-if="form.pageKind === 'storefront'">
            <button v-if="wizardStep < 3" class="primary-action" type="button" @click="nextWizardStep">Next</button>
            <button v-else class="primary-action" type="button" :disabled="creatingStorefront" @click="createStorefront">
              {{ creatingStorefront ? "Saving…" : isEditingOfferless ? "Save changes" : "Create storefront homepage" }}
            </button>
          </template>
          <template v-else-if="form.pageKind === 'category'">
            <button v-if="wizardStep < 3" class="primary-action" type="button" @click="nextWizardStep">Next</button>
            <button v-else class="primary-action" type="button" :disabled="creatingStorefront || !form.categoryKey" @click="createCategory">
              {{ creatingStorefront ? "Saving…" : isEditingOfferless ? "Save changes" : "Create category page" }}
            </button>
          </template>
          <template v-else-if="form.pageKind === 'profile'">
            <button v-if="wizardStep < 3" class="primary-action" type="button" @click="nextWizardStep">Next</button>
            <button v-else class="primary-action" type="button" :disabled="creatingStorefront" @click="createProfile">
              {{ creatingStorefront ? "Saving…" : isEditingOfferless ? "Save changes" : "Create store profile" }}
            </button>
          </template>
          <template v-else>
            <button v-if="wizardStep < 4" class="primary-action" type="button" @click="nextWizardStep">Next</button>
            <button v-else class="primary-action" type="button" @click="startBuilderFromWizard">
              Continue to Builder
            </button>
          </template>
          </template>
        </footer>
      </section>
    </div>

    <section v-if="builderOpen" class="landing-builder-shell" :class="[{ 'preview-only': builderFormHidden }, `preview-${previewDevice}`]">
      <article v-if="!builderFormHidden" class="dashboard-card landing-builder-form-card">
        <header class="dashboard-card-header landing-builder-header">
          <div>
            <h2>{{ builderExistingPageId ? "Edit Landing Page" : "Create Landing Page" }}</h2>
            <p>{{ builder.offerName || "Configure the page before saving." }}</p>
          </div>
          <button class="secondary-action compact" type="button" @click="toggleBuilderForm()">
            {{ builderFormHidden ? "Show Form" : "‹‹ Hide Form" }}
          </button>
        </header>

        <div v-if="error" class="keys-status-banner error landing-builder-status">
          <span>{{ error }}</span>
          <button type="button" class="status-banner-dismiss" aria-label="Dismiss" @click="error = ''">✕</button>
        </div>
        <div v-else-if="message" class="keys-status-banner landing-builder-status">
          <span>{{ message }}</span>
          <button type="button" class="status-banner-dismiss" aria-label="Dismiss" @click="message = ''">✕</button>
        </div>

        <div v-if="!builderFormHidden" class="landing-builder-body">
          <div v-if="isBuilderPublished" class="keys-status-banner warning">
            Published pages cannot be modified. Unpublish this page before editing.
          </div>






          <!-- Page Settings sits ABOVE Page Content, with a gear rather than a lock: it is not a section
               of the page at all, and putting it in the sequence would teach that list to mean two
               things. Same row/modal gesture, deliberately different placement and icon. -->
          <div class="page-settings-row">
            <span class="page-settings-icon" aria-hidden="true">⚙️</span>
            <span class="content-row-name">Page Settings</span>
            <span class="content-row-summary">Name, goal, appearance, SEO, analytics</span>
            <span v-if="builderPresetLabel" class="composition-tag is-preset">{{ builderPresetLabel }}</span>
            <button class="secondary-action compact" type="button" @click="pageSettingsOpen = true">Edit</button>
          </div>

          <!-- PAGE CONTENT — renders in page order, so the form reads exactly as the page does
               (plans/BUILDER_SECTION_ORDER.md). Fixed sections stay outside it: countdown and hero above,
               footer below, because their position never changes. -->
          <div class="content-sequence">
            <div class="content-sequence-head">
              <h3>Page Content</h3>
              <small v-if="hasCustomOrder">Your own order. Drag a section to move it.</small>
              <small v-else>Recommended order for this goal. Drag a section to move it.</small>
              <button v-if="hasCustomOrder" class="link-action" type="button" @click="resetSectionOrder()">
                Reset to recommended order
              </button>
            </div>
            <article
              v-for="(row, rowIndex) in sequenceRows"
              :key="row.key"
              class="content-section"
              :class="{ 'is-locked': !row.movable }"
              @dragover.prevent
              @drop="onRowDrop(rowIndex)"
            >
              <span
                v-if="row.movable && !isBuilderPublished"
                class="content-section-drag"
                draggable="true"
                title="Drag to reorder"
                @dragstart="onRowDragStart(rowIndex)"
              >⠿</span>
              <span v-else-if="row.movable" class="content-section-lock" title="Unpublish this page to reorder">🔒</span>
              <span v-else class="content-section-lock" title="Fixed position on the page">🔒</span>
              <span class="content-row-name">{{ row.label }}</span>
              <span class="content-row-summary">{{ rowSummary(row) }}</span>
              <button
                v-if="row.editor"
                class="secondary-action compact"
                type="button"
                :disabled="isBuilderPublished"
                :title="isBuilderPublished ? 'Unpublish this page to edit it' : undefined"
                @click="openSectionEditor(row)"
              >Edit</button>
              <button
                v-if="row.editor === 'element'"
                class="danger-action compact"
                type="button"
                :disabled="isBuilderPublished"
                :title="isBuilderPublished ? 'Unpublish this page to edit it' : undefined"
                @click="removeElement(row.element.id)"
              >Remove</button>
            </article>
            <div class="composition-subhead">Add content</div>
            <div class="element-add-row">
            <button
              v-for="entry in ELEMENT_TYPES"
              :key="entry.type"
              class="secondary-action compact"
              type="button"
              :disabled="isBuilderPublished || (entry.type === 'page_ribbon' && ribbonLimitReached)"
              :title="isBuilderPublished ? 'Unpublish this page to edit it' : (entry.type === 'page_ribbon' && ribbonLimitReached ? `${ribbonMax} ribbons is the most a page that sells one thing should carry` : undefined)"
              @click="addElement(entry.type)">
            + {{ entry.label }}
            </button>
            </div>
            <p v-if="!builder.elements.length" class="element-empty">
            Add testimonials, ratings, content, client logos, or FAQs — drag to reorder.
            </p>
          </div>



          <!-- Same rule as the Page Sections toggle: no resolvable policy copy (e.g. service offers) = no control. -->


          <!-- SETTINGS — page-wide configuration with no position on the page, so it lives BELOW the
               content sequence instead of interleaved with it (plans/BUILDER_SECTION_ORDER.md §2). -->
          <div class="builder-settings-head">
            <h3>Settings</h3>
            <small>Page-wide options. These do not appear as sections on the page.</small>
          </div>
          <section v-if="builderIntent === 'transaction'" class="builder-section">
            <h3>Sale &amp; Flash Sale</h3>
            <p>Publish <code>/sale</code> and <code>/flash-sale</code> views of this page that show your discounted pricing. Add the matching price to the product first (Products → pricing context).</p>
            <label class="builder-toggle">
              <input v-model="builder.sale.enabled" type="checkbox" @change="warnIfMissingPriceContext('sale')" />
              <span>Enable Sale (<code>/sale</code>)</span>
            </label>
            <div v-if="builder.sale.enabled" class="builder-sale-options">
              <p v-if="!offerHasPriceContext('sale')" class="field-error">This product doesn't have a Sale pricing context. Please go to the products page and set it there.</p>
              <label class="offer-field">
                <span>Expiration (optional — leave blank for a perpetual sale)</span>
                <input v-model="saleEndsAtLocal" type="datetime-local" />
              </label>
            </div>
            <label class="builder-toggle">
              <input v-model="builder.flash_sale.enabled" type="checkbox" @change="warnIfMissingPriceContext('flash_sale')" />
              <span>Enable Flash Sale (<code>/flash-sale</code>)</span>
            </label>
            <div v-if="builder.flash_sale.enabled" class="builder-sale-options">
              <p v-if="!offerHasPriceContext('flash_sale')" class="field-error">This product doesn't have a Flash Sale pricing context. Please go to the products page and set it there.</p>
              <div class="offer-two-column">
                <label class="offer-field">
                  <span>Starts (optional)</span>
                  <input v-model="flashStartsOnLocal" type="datetime-local" />
                </label>
                <label class="offer-field">
                  <span>Ends (required)</span>
                  <input v-model="flashEndsAtLocal" type="datetime-local" />
                </label>
              </div>
              <p v-if="!builder.flash_sale.ends_at" class="field-error">You must set an expiration date in order to enable this feature.</p>
              <p v-else-if="builder.flash_sale.starts_on && builder.flash_sale.starts_on >= builder.flash_sale.ends_at" class="field-error">The start date must be before the end date.</p>
            </div>
          </section>
          <section class="builder-section">
            <header class="builder-section-title">
              <h3>Page Sections</h3>
            </header>
            <small>Everything that goes on the page, in one place. Recommended sections for a {{ builderOfferType }} page are on by default; toggle optional ones or add content blocks — preview and published stay in sync.</small>
            <div class="composition-list">
              <label v-for="key in togglableSections" :key="key" class="composition-row">
                <input type="checkbox" :checked="isSectionEnabled(key)" @change="toggleSection(key, $event.target.checked)" />
                <span class="composition-name">{{ sectionKeyLabel(key) }}</span>
                <span class="composition-tag" :class="sectionRecommended(key) ? 'is-recommended' : 'is-optional'">
                  {{ sectionRecommended(key) ? "Recommended" : "Optional" }}
                </span>
              </label>
            </div>
            <!-- A section that is ON and will render NOTHING. The page is right to stay silent -- a buyer must
                 never read "no zones configured" -- but the tenant ticked a box and saw nothing happen, which
                 is the same silence this app keeps being bitten by. Say it HERE, where they are. -->
            <p v-if="shippingSectionWarning" class="composition-warning">
              {{ shippingSectionWarning }}
              <button v-if="navigateTo" class="link-action" type="button" @click="navigateTo('shipping')">
                Open Shipping settings
              </button>
            </p>

          </section>

          <!-- Discoverability: the sections that render to <head> / their own artifact rather than to the
               page. Collapsed and out of the way because there is nothing to fill in — the output is DERIVED
               from the offer and the composed sections ("SEO" is a mode the goal flips on, not a form).
               plans/LANDING_PAGE_GOAL_COMPOSITION.md -->




          <section v-if="builderIntent === 'transaction'" class="builder-section">
            <div class="builder-section-title">
              <h3>Post-Checkout Flow</h3>
              <button type="button" class="secondary-action compact" @click="showPurchaseFlow = true">View purchase flow</button>
            </div>
            <p>Configure the pages customers see after checkout. Open a step to edit it — the Live Preview switches to that page. Leave a field blank to use the default (shown as the placeholder). Put <code>{{ PRICE_TOKEN }}</code> in a button label to insert that product's price.</p>

            <div class="funnel-accordion">
              <div v-for="step in funnelSteps" :key="step.key" class="funnel-acc-item" :class="{ open: openFunnelStep === step.key }">
                <button type="button" class="funnel-acc-head" @click="toggleFunnelStep(step.key)">
                  <span class="funnel-acc-caret">{{ openFunnelStep === step.key ? "▾" : "▸" }}</span>
                  <span class="funnel-acc-num" :class="step.kind">{{ step.num }}</span>
                  <span class="funnel-acc-label">{{ step.label }}</span>
                  <span class="funnel-acc-hint">{{ openFunnelStep === step.key ? "Previewing" : "" }}</span>
                </button>

                <div v-if="openFunnelStep === step.key" class="funnel-acc-body">
                  <!-- Thank-you page -->
                  <template v-if="step.kind === 'thank_you'">
                    <div class="ty-field-row">
                      <label class="offer-field ty-emoji"><span>Emoji</span>
                        <input v-model.trim="builder.post_purchase.thank_you.headline_icon" type="text" maxlength="4" :placeholder="SCAFFOLD_PLACEHOLDERS.ty_headline_icon" /></label>
                      <label class="offer-field"><span>Headline</span>
                        <input v-model.trim="builder.post_purchase.thank_you.headline" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.ty_headline" /></label>
                    </div>
                    <label class="offer-field"><span>Subheadline</span>
                      <input v-model.trim="builder.post_purchase.thank_you.subheadline" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.ty_subheadline" /></label>
                    <label class="offer-field"><span>Message</span>
                      <textarea v-model.trim="builder.post_purchase.thank_you.message" rows="2" :placeholder="SCAFFOLD_PLACEHOLDERS.ty_message"></textarea></label>
                    <label class="builder-toggle"><input v-model="builder.post_purchase.thank_you.enable_celebration" type="checkbox" /><span>Show the celebration animation</span></label>

                    <label class="builder-toggle"><input v-model="builder.post_purchase.thank_you.enable_next_steps" type="checkbox" /><span>Show a “What’s Next?” section</span></label>
                    <template v-if="builder.post_purchase.thank_you.enable_next_steps">
                      <label class="offer-field"><span>Section title</span>
                        <input v-model.trim="builder.post_purchase.thank_you.next_steps_title" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.ty_next_steps_title" /></label>
                      <div v-for="(card, i) in builder.post_purchase.thank_you.next_steps" :key="i" class="ty-card-editor">
                        <div class="ty-field-row">
                          <label class="offer-field ty-emoji"><span>Icon</span>
                            <!-- The SAME picker the countdown icons use. A bare text input meant an icon
                                 could only be changed by pasting an emoji from somewhere else, which is
                                 why every thank-you page in the wild still wears the defaults. -->
                            <button type="button" class="badge-icon-picker-btn" aria-label="Card icon"
                                    @click.stop="showIconPicker(card.icon, (emoji) => { card.icon = emoji; }, 'Choose an Icon')"
                            >{{ card.icon || '—' }}</button>
                          </label>
                          <label class="offer-field"><span>Card title</span><input v-model.trim="card.title" type="text" placeholder="Check Your Email" /></label>
                          <button type="button" class="ty-card-remove" title="Remove card" @click="removeNextStepCard(i)">✕</button>
                        </div>
                        <label class="offer-field"><span>Card text</span><input v-model.trim="card.desc" type="text" placeholder="Your receipt is on its way…" /></label>
                      </div>
                      <p class="field-hint">
                        Write <code>{{ '\u007b\u007barrival\u007d\u007d' }}</code> in any card and it becomes that buyer's own delivery
                        date — the same one the Shipping card above shows. Without a date it reads
                        &ldquo;soon — we'll email tracking when it ships&rdquo;, so the sentence still finishes.
                      </p>
                      <button v-if="builder.post_purchase.thank_you.next_steps.length < 6" type="button" class="secondary-action compact" @click="addNextStepCard">+ Add card</button>
                    </template>

                    <label class="builder-toggle"><input v-model="builder.post_purchase.thank_you.enable_footer" type="checkbox" /><span>Show a footer message</span></label>
                    <template v-if="builder.post_purchase.thank_you.enable_footer">
                      <label class="offer-field"><span>Footer headline</span>
                        <input v-model.trim="builder.post_purchase.thank_you.footer_headline" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.ty_footer_headline" /></label>
                      <label class="offer-field"><span>Footer message</span>
                        <input v-model.trim="builder.post_purchase.thank_you.footer_message" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.ty_footer_message" /></label>
                    </template>

                    <label class="builder-toggle"><input v-model="builder.post_purchase.thank_you.show_home_button" type="checkbox" /><span>Show a “Back to Home” link</span></label>
                    <label v-if="builder.post_purchase.thank_you.show_home_button" class="offer-field"><span>Home link text</span>
                      <input v-model.trim="builder.post_purchase.thank_you.home_button_text" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.ty_home_button_text" /></label>

                    <label class="builder-toggle"><input v-model="builder.post_purchase.thank_you.enable_download" type="checkbox" /><span>Show a download button</span></label>
                    <template v-if="builder.post_purchase.thank_you.enable_download">
                      <label class="offer-field"><span>Download URL</span>
                        <input v-model.trim="builder.post_purchase.thank_you.download_url" type="url" placeholder="https://…" /></label>
                      <label class="offer-field"><span>Download button text</span>
                        <input v-model.trim="builder.post_purchase.thank_you.download_button_text" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.ty_download_button_text" /></label>
                    </template>
                  </template>

                  <!-- Sequential upsell page (copy shared across upsell steps) -->
                  <template v-else-if="step.kind === 'upsell'">
                    <small v-if="funnelUpsellCount > 1" class="funnel-shared-note">This copy is shared across all upsell steps; each step previews its own product.</small>
                    <label class="offer-field"><span>Headline</span>
                      <input v-model.trim="builder.post_purchase.upsell.headline" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.headline" /></label>
                    <label class="offer-field"><span>Subheadline</span>
                      <input v-model.trim="builder.post_purchase.upsell.subheadline" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.subheadline" /></label>
                    <label class="offer-field"><span>Accept button</span>
                      <input v-model.trim="builder.post_purchase.upsell.accept_label" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.accept_label" /></label>
                    <label class="offer-field"><span>Decline link</span>
                      <input v-model.trim="builder.post_purchase.upsell.decline_label" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.decline_label" /></label>
                    <label class="offer-field"><span>Price label (above the price)</span>
                      <input v-model.trim="builder.post_purchase.upsell.price_label" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.price_label" /></label>
                    <label v-if="funnelDownsellCount" class="offer-field"><span>Downsell headline (shown in-place on decline)</span>
                      <input v-model.trim="builder.post_purchase.upsell.downsell_headline" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.downsell_headline" /></label>
                    <label v-if="funnelDownsellCount" class="offer-field"><span>Downsell note (above the button, last chance)</span>
                      <input v-model.trim="builder.post_purchase.upsell.downsell_note" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.downsell_note" /></label>
                    <label class="builder-toggle"><input v-model="builder.post_purchase.upsell.savings_badge" type="checkbox" /><span>Show a savings badge</span></label>
                    <label class="builder-toggle"><input v-model="builder.post_purchase.upsell.countdown_enabled" type="checkbox" /><span>Show a countdown timer</span></label>
                    <label v-if="builder.post_purchase.upsell.countdown_enabled" class="offer-field"><span>Countdown minutes</span>
                      <input v-model.number="builder.post_purchase.upsell.countdown_minutes" type="number" min="1" max="60" /></label>
                  </template>

                  <!-- Carousel screen (4+ upsells) -->
                  <template v-else-if="step.kind === 'carousel'">
                    <label class="offer-field"><span>Headline</span>
                      <input v-model.trim="builder.post_purchase.upsell.carousel_headline" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.carousel_headline" /></label>
                    <label class="offer-field"><span>Subheadline</span>
                      <input v-model.trim="builder.post_purchase.upsell.carousel_subheadline" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.carousel_subheadline" /></label>
                    <label class="offer-field"><span>Add button</span>
                      <input v-model.trim="builder.post_purchase.upsell.carousel_add_label" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.carousel_add_label" /></label>
                    <label class="offer-field"><span>Dismiss link</span>
                      <input v-model.trim="builder.post_purchase.upsell.carousel_dismiss_label" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.carousel_dismiss_label" /></label>
                    <label class="offer-field"><span>Proceed link (after adding any)</span>
                      <input v-model.trim="builder.post_purchase.upsell.carousel_proceed_label" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.carousel_proceed_label" /></label>
                    <label class="offer-field"><span>Downsell carousel headline</span>
                      <input v-model.trim="builder.post_purchase.upsell.downsell_carousel_headline" type="text" :placeholder="SCAFFOLD_PLACEHOLDERS.downsell_carousel_headline" /></label>
                  </template>
                </div>
              </div>
            </div>
            <small v-if="!hasPostPurchaseFunnel" class="funnel-shared-note">Add upsell or downsell products to this offer (Offers → the funnel) to add one-click upsell steps.</small>
          </section>

          <section class="builder-section">
            <h3>Generated Page JSON</h3>
            <pre class="builder-json">{{ JSON.stringify(builderPageDocument, null, 2) }}</pre>
          </section>
        </div>

        <footer v-if="!builderFormHidden" class="landing-builder-footer">
          <button class="secondary-action" type="button" @click="backToList">Cancel</button>
          <button class="primary-action" type="button" :disabled="saving || isBuilderPublished" @click="saveBuilderPage">
            {{ saving ? "Saving..." : "Save Page" }}
          </button>
          <button
            class="primary-action publish-action"
            :class="{ unpublished: isBuilderPublished }"
            type="button"
            :disabled="saving"
            @click="toggleBuilderPublished"
          >
            {{ saving ? (isBuilderPublished ? "Unpublishing..." : "Publishing...") : (isBuilderPublished ? "Unpublish" : "Publish") }}
          </button>
        </footer>
      </article>

      <article class="dashboard-card landing-builder-preview-card">
        <header class="dashboard-card-header landing-builder-preview-header">
          <h2>Live Preview</h2>
          <div class="preview-header-actions">
            <!-- Which page the preview is showing: the landing page, or a Post-Checkout Flow step. -->
            <div v-if="openFunnelStep" class="preview-funnel-badge">
              <span>{{ activeFunnelStepLabel }}</span>
              <button type="button" title="Back to the landing page" @click="openFunnelStep = null">✕</button>
            </div>
            <button v-if="builderFormHidden" class="secondary-action compact" type="button" @click="showBuilderForm()">
              Show Form
            </button>
            <div v-if="previewContextOptions.length > 1" class="preview-device-controls" aria-label="Preview pricing view">
              <button
                v-for="opt in previewContextOptions"
                :key="opt.value"
                type="button"
                :class="{ active: previewContext === opt.value }"
                @click="previewContext = opt.value"
              >{{ opt.label }}</button>
            </div>
            <div class="preview-device-controls" aria-label="Preview device">
              <!-- Icons, not words: the monitor/phone pair is universally understood, and the labels were the
                   widest thing in this header. aria-label carries the meaning for screen readers. -->
              <button
                type="button"
                class="preview-device-btn"
                :class="{ active: previewDevice === 'desktop' }"
                aria-label="Desktop preview"
                title="Desktop — hides the form to give the preview a real desktop width"
                @click="setPreviewDevice('desktop')"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <rect x="2.5" y="4" width="19" height="12.5" rx="1.5" />
                  <path d="M8.5 20h7M12 16.5V20" />
                </svg>
              </button>
              <button
                type="button"
                class="preview-device-btn"
                :class="{ active: previewDevice === 'mobile' }"
                aria-label="Mobile preview"
                title="Mobile"
                @click="setPreviewDevice('mobile')"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <rect x="6.5" y="2.5" width="11" height="19" rx="2" />
                  <path d="M10.75 18.5h2.5" />
                </svg>
              </button>
            </div>
          </div>
        </header>
        <!-- Shareable test link for the previewed view. Appears once the page is published (it then has a
             snowflake short_code); the URL tracks the Standard/Sale/Flash-Sale toggle. -->
        <div ref="previewPane" class="landing-builder-preview-body">
        <div v-if="testShareLink" class="preview-share-link">
          <span class="preview-share-label">Test link</span>
          <input type="text" readonly :value="testShareLink" @focus="$event.target.select()" />
          <button type="button" @click="copyTestShareLink">{{ testLinkCopied ? "Copied" : "Copy" }}</button>
        </div>
        <!-- The Live Preview IS the published renderer. We POST the draft page document to
             /pages/render, which runs the same runtime/html.py render_page() that publishes the page,
             and show the returned HTML here. One JSON, one renderer, two consumers (this iframe and the
             published artifact) — there is no second implementation left to drift out of sync. -->
        <div v-if="previewError" class="preview-render-error">{{ previewError }}</div>
        <!-- A Sale / Flash Sale view renders as Standard when no product carries that price context
             (html.py _offer_has_price_context). Silently showing the standard page under a "Flash Sale"
             tab reads as a missing banner, so say why. -->
        <p v-if="previewContextUnavailable" class="preview-context-note">
          No {{ previewContextUnavailable }} price on this offer, so the preview falls back to Standard —
          and the banner won't show. Add one under Products → pricing context.
        </p>
        <!-- Quality-baseline nudges on the rendered page (heading outline; a11y/CLS later). Never blocks
             publishing — the outline is correct by construction, so this usually stays hidden and only
             appears if something regresses. plans/SEMANTIC_HTML.md -->
        <!-- The preview resolves the Site this page WILL attach to, so it shows the profiles and the brand a
             visitor would see once it is attached. Until then the saved page has neither. Say so here, beside
             the thing that is telling the comforting half of the truth, rather than leaving the tenant to
             discover it after publishing (reported 2026-09-10: glyphs in the preview, nothing on the page). -->
        <div v-if="previewNeedsSite" class="page-health-warnings is-blocking">
          <strong>Not attached to a Site yet</strong>
          <p>
            This preview is showing the brand and social profiles from
            <strong>{{ builderSiteName || "your Site" }}</strong>, but the page is not attached to it. A link
            page gets both from its Site, so publishing now would put out an empty page. Save the page and
            attach it to a Site — everything you see here comes with it.
          </p>
        </div>
        <div v-if="pageHealthWarnings.length" class="page-health-warnings">
          <strong>Page health</strong>
          <ul>
            <li v-for="(warning, i) in pageHealthWarnings" :key="i">{{ warning }}</li>
          </ul>
        </div>
        <iframe
          v-show="previewHtml"
          ref="previewFrame"
          class="landing-live-preview-frame"
          :class="previewDevice"
          :srcdoc="previewHtml"
          title="Live preview"
          sandbox="allow-scripts allow-same-origin"
          @load="onPreviewFrameLoad"
        ></iframe>
        <p v-if="!previewHtml && !previewError" class="landing-live-preview-status">
          {{ builder.offer_id ? "Rendering preview..." : "Select an offer to see the preview." }}
        </p>
        <!-- Hidden probe: Advanced Color Settings reads the active preset's effective --preview-* values
             off this element to seed its pickers. It carries the preset classes and nothing else. -->
        <div ref="previewEl" class="landing-live-preview preview-token-probe" :class="[builder.preset]" :style="previewTokenStyle" aria-hidden="true"></div>
        </div>
      </article>
    </section>

    <div v-if="selectedPageDetails" class="modal-backdrop" @click.self="selectedPageDetails = null">
      <section class="modal-card offer-details-modal" role="dialog" aria-modal="true" aria-labelledby="pageDetailsTitle">
        <header class="modal-card-header">
          <h2 id="pageDetailsTitle">{{ selectedPageDetails.name }}</h2>
          <button type="button" class="modal-close" aria-label="Close page details" @click="selectedPageDetails = null">×</button>
        </header>
        <div class="offer-details-body">
          <pre>{{ JSON.stringify(selectedPageDetails, null, 2) }}</pre>
        </div>
      </section>
    </div>

    <!-- A published page does not auto-save, so its builder edits exist only here. Asked rather than
         saved on their behalf, because the only way to save a published page IS to publish it, and
         publishing something a tenant was still editing is not a thing to do without being told to. -->
    <ConfirmDialog
      :open="pendingCollectionHandoff"
      title="Leave this page?"
      confirm-label="Leave"
      @cancel="pendingCollectionHandoff = false"
      @confirm="goToGridCollection"
    >
      This page is published, so changes you have made here are not saved yet — and saving a published page
      means publishing it. Publish first if you want to keep them; otherwise they will be lost.
    </ConfirmDialog>

    <ConfirmDialog
      :open="!!pendingArchivePage"
      danger
      :title="pendingArchivePage?.status === 'published' ? 'Archive page?' : 'Delete page?'"
      :confirm-label="pendingArchivePage?.status === 'published' ? 'Archive' : 'Delete'"
      :busy="saving"
      @cancel="pendingArchivePage = null"
      @confirm="removePage"
    >
      {{ pendingArchivePage?.status === "published" ? "Archive" : "Delete" }} "{{ pendingArchivePage?.name || "this landing page" }}"?
      <template v-if="siteForPage(pendingArchivePage)"> It will first be detached from {{ siteForPage(pendingArchivePage)?.name }}.</template>
    </ConfirmDialog>

    <ConfirmDialog
      :open="!!pendingDetachPage"
      :title="'Detach from ' + (siteForPage(pendingDetachPage)?.name || 'its Site') + '?'"
      confirm-label="Detach"
      :busy="saving"
      @cancel="pendingDetachPage = null"
      @confirm="detachSite"
    >
      "{{ pendingDetachPage?.name || "This page" }}" will stop serving under {{ siteForPage(pendingDetachPage)?.name || "the Site" }} (and its custom domain, if published). The page itself is kept — you can attach it to another Site.
    </ConfirmDialog>

    <ConfirmDialog
      :open="!!copyPlan"
      :danger="!!copyPlan?.existingTarget"
      :title="(copyPlan?.existingTarget ? 'Replace in ' : 'Copy to ') + targetEnvLabel + '?'"
      :confirm-label="(copyPlan?.existingTarget ? 'Replace in ' : 'Copy to ') + targetEnvLabel"
      :busy="copyBusy"
      @cancel="copyPlan = null"
      @confirm="executeCopy"
    >
      <template v-if="copyPlan">
        Copies <strong>{{ copyPlan.page.name }}</strong>{{ copyPlan.offerDocs.length ? ` plus its offer and ${copyPlan.productDocs.length} product${copyPlan.productDocs.length === 1 ? '' : 's'}` : '' }} to {{ targetEnvLabel }} (same IDs).
        <template v-if="copyPlan.existingTarget">
          <br><strong class="copy-replace-warning">⚠ This replaces the existing {{ targetEnvLabel }} page{{ copyPlan.offerDocs.length ? ' and its catalog' : '' }} and cannot be undone.</strong>
          <template v-if="copyPlan.existingTarget.status === 'published'"> The {{ targetEnvLabel }} page stays published; its content is overwritten.</template>
          <template v-else> The existing {{ targetEnvLabel }} page (currently {{ copyPlan.existingTarget.status }}) is overwritten.</template>
        </template>
        <template v-else> It lands as a new draft in {{ targetEnvLabel }}, unattached to any Site.</template>
        <template v-if="copyPlan.hasServices"> Note: this offer includes services, which aren't copied — set them up in {{ targetEnvLabel }}.</template>
        <template v-if="copyPlan.couponIds?.length">
          <br><strong class="copy-replace-warning">⚠ This offer promises a coupon, which isn't copied.</strong>
          Coupons live in one mode's Stripe account, so the copy can't bring them. Create it in {{ targetEnvLabel }} first — until you do, that offer's checkout refuses rather than charging full price.
        </template>
        <template v-if="copyPlan.collectionIds?.length">
          <br><strong class="copy-replace-warning">⚠ This page shows a collection, which isn't copied.</strong>
          In {{ targetEnvLabel }} that grid falls back to whatever it has inline — often nothing. A collection is a list of pages, so it only means something once those pages exist there too.
        </template>
        <template v-if="copyError"><br><span class="field-error">{{ copyError }}</span></template>
      </template>
    </ConfirmDialog>

    <div v-if="attachTarget" class="modal-backdrop" @click.self="attachTarget = null">
      <section class="modal-card attach-site-modal" role="dialog" aria-modal="true">
        <header class="modal-card-header">
          <h2>Attach to a Site</h2>
          <button type="button" class="modal-close" aria-label="Close" @click="attachTarget = null">×</button>
        </header>
        <div class="modal-card-body">
          <p class="field-note">Choose which Site "{{ attachTarget.name || "this page" }}" should live under. It attaches at its own slug (a storefront homepage takes the “/” root).</p>
          <label v-if="sitesStore.sites.length" class="offer-field">
            <span>Site</span>
            <select v-model="attachSiteId">
              <option v-for="s in sitesStore.sites" :key="s.site_id" :value="s.site_id">{{ s.name || s.site_id }}</option>
            </select>
          </label>
          <p v-else class="field-note">You don't have any Sites yet — create one on the Sites screen first.</p>
        </div>
        <footer class="modal-footer">
          <button type="button" class="secondary-action" @click="attachTarget = null">Cancel</button>
          <button type="button" class="primary-action" :disabled="!attachSiteId" @click="confirmAttachSite">Attach</button>
        </footer>
      </section>
    </div>

    <!-- Read-only purchase-flow reference (same diagram as the Offer editor), from the current offer. -->
    <div v-if="showPurchaseFlow" class="modal-backdrop" @click.self="showPurchaseFlow = false">
      <section class="modal-card" role="dialog" aria-modal="true" aria-labelledby="purchaseFlowTitle">
        <header class="modal-card-header">
          <h2 id="purchaseFlowTitle">Purchase Flow</h2>
          <button type="button" class="modal-close" aria-label="Close purchase flow" @click="showPurchaseFlow = false">×</button>
        </header>
        <div class="modal-card-body">
          <p class="funnel-shared-note">Read-only. Every step is inferred from this offer's products and their pricing contexts (set in Products → pricing context). Configure it in the offer.</p>
          <PurchaseFlowDiagram :offer-name="builderOffer?.name || builder.offerName" :stages="funnelFlowStages" />
        </div>
      </section>
    </div>
  </section>
</template>

<script setup>
import { computed, inject, onBeforeUnmount, onMounted, provide, reactive, ref, watch } from "vue";
import SelectorCard from "./SelectorCard.vue";
import ImageUploadField from "./shared/ImageUploadField.vue";
import imageRatios from "../../../src/stripe_link/image_ratios.json";
import { timeZoneOptions } from "../utils/timezones";
import { offerViewTargets, offerViewTargetsFromExpanded } from "../composables/useConversionContext";
import { TIP_DESTINATIONS, tipDestinationUrl } from "../config/tips";
import { shippingIsQuotable } from "../composables/shippingQuotable";
import { CLOSING_SECTIONS, elementOrderMode, isSectionVisible, defaultCtaLabel, defaultVisible, excludedSections, recommendedSectionKeys, governedKeys, elementLabel, elementChannel, addableElements, tokenGroups, previewVar, renderedVar, supportedGoals, goalLabel, packSeeds, orderSections, sectionOrderKey, isMovable, orderSectionKeys, isRepeatableSection, offerlessComposition, offerlessSections, offerlessState, catalogGridSection, goalChrome } from "../composables/pageComposer";
import { apiRequest, assetUrl, getApiBase, getStripeMode, getOtherEnvironment, getPagesBaseUrl, getPreviewPagesBaseUrl, getTestPagesHost, getTenantId } from "../api/client";
import { useToastsStore } from "../stores/toasts";
import { formatMoney, serviceFlowCard } from "../stores/products";
import PurchaseFlowDiagram from "./PurchaseFlowDiagram.vue";
import { useProfileStore } from "../stores/profile";
import { siteBrands, useSitesStore } from "../stores/sites";
import { useCouponsStore } from "../stores/coupons";
import { searchableItemText } from "../composables/offerItems";
import { filterRows } from "../composables/indexedList";
import { stagesFromSavedOffer } from "../composables/purchaseFlow";
import compositionRules from "../../../src/stripe_link/composition_rules.json";
import { useCollectionsStore } from "../stores/collections";
import SettingsAccordion from "./shared/SettingsAccordion.vue";
import WizardChoiceCard from "./shared/WizardChoiceCard.vue";
import WizardSteps from "./shared/WizardSteps.vue";
import MediaListField from "./shared/MediaListField.vue";
import StoreAddressField from "./StoreAddressField.vue";
import { resolvePageDeps, copyCatalogToEnv, pageForTarget } from "../composables/environmentCopy";
import { idColorStyle } from "../utils/iconColor";
import { importVideoFromUrl, uploadImage, uploadVideo } from "../api/uploads";
import { recordImageDims } from "../utils/imageDims";
import { showIconPicker } from "../icon-picker.js";
import { applyTitleCaseInput, formatHeadline } from "../utils/titleCase.js";
import ConfirmDialog from "./shared/ConfirmDialog.vue";

const pages = ref([]);
const offers = ref([]);
const profileStore = useProfileStore();
const sitesStore = useSitesStore();
const couponsStore = useCouponsStore();
const collectionsStore = useCollectionsStore();
const toasts = useToastsStore();

// Step 0 of the create wizard: which Site will this page live under (a page belongs to one Site). Skipped
// when editing an existing offer-less page. `pendingSiteAttach` carries the chosen Site into the offer
// builder, whose page is created later (on Save) rather than in the wizard.
const sitePhase = ref(false);
const selectedSiteId = ref("");
const pendingSiteAttach = ref("");
const siteStepError = ref("");
const siteCreateOpen = ref(false);
const newSiteName = ref("");
const newSiteSubdomain = ref("");
const creatingSite = ref(false);
// Store-address availability + canonical value are owned by the StoreAddressField component and surfaced here.
const siteAvailable = ref(false);
const siteNormalized = ref("");
// Same two output halves for the username field, which reuses StoreAddressField because a handle and a store
// address share a namespace, a syntax rule and an availability check -- only the separator differs.
const creatorNameAvailable = ref(false);
const creatorNameNormalized = ref("");

const selectedSite = computed(() => sitesStore.sites.find((s) => s.site_id === selectedSiteId.value) || null);
const selectedSiteHomepageLabel = computed(() => {
  const home = (selectedSite.value?.pages || {})["/"];
  return home ? home.label || home.page_id : "";
});
const canLeaveSiteStep = computed(() => !!selectedSiteId.value);
const canCreateInlineSite = computed(() => !!newSiteSubdomain.value && siteAvailable.value && !creatingSite.value);
profileStore.ensureLoaded();
const products = ref([]);
const services = ref([]);
const search = ref("");
const offerSearch = ref("");
const loading = ref(false);
const offersLoading = ref(false);
const productsLoading = ref(false);
const servicesLoading = ref(false);
const saving = ref(false);
const error = ref("");
const message = ref("");

// The save confirmation clears itself so it stops holding space once it has been read; the ✕ is still
// there for anyone who wants it gone sooner. An ERROR never auto-clears — something went wrong, and the
// tenant decides when they are done reading it.
const MESSAGE_AUTO_DISMISS_MS = 15000;
let messageDismissTimer = null;

function clearMessageTimer() {
  if (messageDismissTimer) {
    window.clearTimeout(messageDismissTimer);
    messageDismissTimer = null;
  }
}

watch(message, (value) => {
  // Restart on every new message, so a second save gets its own full 15s rather than inheriting the
  // remainder of the first one's.
  clearMessageTimer();
  if (!value) return;
  messageDismissTimer = window.setTimeout(() => {
    messageDismissTimer = null;
    message.value = "";
  }, MESSAGE_AUTO_DISMISS_MS);
});

onBeforeUnmount(clearMessageTimer);
const wizardError = ref("");
const wizardOpen = ref(false);
const wizardStep = ref(1);
const openMenuId = ref("");
const selectedPageDetails = ref(null);
const pendingArchivePage = ref(null);
const pagesLoaded = ref(false);
const builderOpen = ref(false);
const builderFormHidden = ref(false);
const builderExistingPageId = ref("");
const builderOriginalPage = ref(null);
// Mobile by default, because it is the only layout the side-by-side panel can show HONESTLY: the panel
// is narrower than the published page's 700px breakpoint, so a "Desktop" preview beside the form would
// be rendering the mobile layout under a desktop label. Choosing Desktop hides the form and gives the
// preview the full width, which is a real desktop viewport (see setPreviewDevice).
// Marquee speed. The renderer takes a DURATION (bigger = slower), but the slider reads left-to-right as
// slow -> fast, so the bound value is the duration inverted about the range. Turtle at the low end,
// hare at the high end, and the tenant never sees seconds.
// Brand marquee speed. Same inversion as the countdown's below — dragging right must mean FASTER, so
// the bound value is the duration reflected about the range. Its own constants because the two elements
// have different sensible ranges: a logo row reads at a far more leisurely pace than a countdown banner.
const BRAND_MARQUEE_MIN = 8;
const BRAND_MARQUEE_MAX = 60;

const MARQUEE_MIN_SECONDS = 5;
const MARQUEE_MAX_SECONDS = 24;
const marqueeSpeedSlider = computed({
  get: () => MARQUEE_MIN_SECONDS + MARQUEE_MAX_SECONDS - (Number(builder.countdown.marquee_seconds) || 14),
  set: (value) => {
    builder.countdown.marquee_seconds = MARQUEE_MIN_SECONDS + MARQUEE_MAX_SECONDS - Number(value);
  },
});

const previewDevice = ref("mobile");


// Desktop preview and the form are mutually exclusive — one control, one honest state.
function setPreviewDevice(device) {
  previewDevice.value = device;
  builderFormHidden.value = device === "desktop";
}

// The pairing is an INVARIANT, enforced once rather than remembered at each of the four places that
// reveal the form (Show Form, closing the builder, opening a page, the funnel-step exit). A visible
// form means the preview panel is narrower than the page's 700px breakpoint, so desktop cannot be
// shown honestly there.
watch(builderFormHidden, (hidden) => {
  if (!hidden) previewDevice.value = "mobile";
});

// Bringing the form back returns the preview to mobile; a desktop preview in the narrow panel would be
// mislabelled again the moment the form reappears.
function showBuilderForm() {
  builderFormHidden.value = false;
}

// Hiding the form on its own leaves the device alone — someone may want a bigger MOBILE preview.
function toggleBuilderForm() {
  if (builderFormHidden.value) showBuilderForm();
  else builderFormHidden.value = true;
}
const faviconFileInput = ref(null);
const avatarFileInput = ref(null);
const blurbImageInputs = ref({});
const faviconUploading = ref(false);
const avatarUploading = ref(false);
const blurbImageUploading = reactive({});
const faviconUploadError = ref("");
const avatarUploadError = ref("");
const blurbImageErrors = reactive({});
// Per-sub-item image uploads (testimonial avatars, client logos), keyed by element:list:index.
const subImageInputs = ref({});
const subImageUploading = reactive({});
const subImageErrors = reactive({});
const form = reactive(defaultWizardForm());
// The default "What's Next?" cards (mirror of upsell_pages.DEFAULT_THANK_YOU.next_steps). Declared BEFORE
// `builder` because defaultBuilderForm() reads it — a const referenced before its line throws a TDZ error.
const THANK_YOU_DEFAULT_CARDS = [
  { icon: "📧", title: "Look for an Email", desc: "Your receipt and tracking details are on the way to your inbox." },
  { icon: "📦", title: "Wait for Your Package", desc: "Your order is expected to arrive {{arrival}}." },
  { icon: "💬", title: "Tell Us if Anything's Wrong", desc: "Get in touch if you find any issues with your purchase." },
];
const builder = reactive(defaultBuilderForm());
const defaultFaviconUrl = assetUrl("/icon/favicon.png");  // configured asset CDN (public_asset_base_url)
// The saved document carries no legal URLs and no resolved year: render_legal_footer builds the platform
// /legal/* links from the api_base_url we send with each render, and expands {{current_year}} itself.
const defaultFooterCopyrightTemplate = "© {{current_year}} All rights reserved.";

// The keying lives HERE, not in the upload field: the field stays presentational and simply reads and
// writes a description for whatever image it currently holds.
provide("imageAltStore", {
  get: (url) => builder.image_alts?.[url] || "",
  set: (url, value) => {
    const text = String(value || "").trim();
    // Blank means "no override" -- store nothing rather than an empty string, so the renderer falls back
    // to the alt it derives from surrounding data instead of emitting alt="" on a content image.
    if (text) builder.image_alts[url] = text;
    else delete builder.image_alts[url];
  },
});

const universalBundlePresets = [
  { value: "clean-slate", label: "Clean Slate" },
  { value: "techno-green", label: "Techno Green" },
  { value: "rose-minimalist", label: "Rose Minimalist" },
  { value: "midnight-luxe", label: "Midnight Luxe" },
  { value: "trust-blue", label: "Trust Blue" },
  { value: "coral-sunrise", label: "Coral Sunrise" },
  { value: "royal-velvet", label: "Royal Velvet" },
  { value: "fire-sale", label: "Fire Sale" },
  { value: "natural-calm", label: "Natural Calm" },
  { value: "cyber-pulse", label: "Cyber Pulse" },
  // Socialite palettes (plans/SOCIALITE_PARITY.md)
  { value: "linkedin-blue", label: "LinkedIn Blue" },
  { value: "instagram-gradient", label: "Instagram Gradient" },
  { value: "tiktok-dark", label: "TikTok Dark" },
  { value: "youtube-red", label: "YouTube Red" },
  { value: "twitter-dark", label: "Twitter Dark" },
  { value: "professional-gray", label: "Professional Gray" },
];
// MIRRORS SERVABLE_FAMILIES in src/stripe_link/domain/fonts.py. Offering a family the service cannot serve
// produces a stylesheet request that 404s, which is worse than no webfont at all — so the two lists must
// agree, and tests/test_font_picker_options.py fails if they drift.
const builderFontFamilies = [
  "Aileron", "Arapey", "Bebas Neue", "Comic Relief", "DM Serif Display", "Heebo", "Inter", "Karla", "Konya",
  "Lato", "Lora", "Merriweather", "Merriweather Sans", "Montserrat", "Nunito", "Open Sans", "Oswald",
  "Overpass", "Overpass Mono", "PT Sans Caption", "PT Serif", "Playfair", "Poppins", "Quantico",
  "Quicksand", "Raleway", "Roboto", "Rubik", "Slabo", "Source Code Pro", "Source Sans 3", "Source Sans Pro",
];
// Heading and body only. `accent` is permitted by the resolver but no preset proposes one, it follows the
// heading when unset, and a third family is a third download on a page tuned for LCP — so it stays a
// deliberate omission from the picker rather than a third dropdown nobody needs.
// The store's imported faces. Kept out of builderFontFamilies on purpose: that list mirrors the fonts-api
// catalogue and is pinned against it by tests/test_font_picker_options.py. These are the tenant's own, the
// service has never heard of them, and the renderer emits their @font-face itself.
const tenantFontFamilies = ref([]);

async function loadTenantFonts() {
  try {
    const body = await apiRequest("/fonts/import");
    // One entry per weight, so a family with Regular and Bold must appear once, not twice.
    tenantFontFamilies.value = [...new Set((body.fonts || []).map((f) => f.family).filter(Boolean))].sort();
  } catch {
    tenantFontFamilies.value = [];   // never let this break the builder
  }
}

const builderFontRoles = [
  { key: "heading", label: "Headings" },
  { key: "body", label: "Body text" },
];
const landingPagePriceContexts = new Set(["standard", "sale", "flash_sale", "flash sale"]);
const productsById = computed(() => new Map(products.value.map((product) => [productId(product), product])));
const servicesById = computed(() => new Map(services.value.map((service) => [service.service_id, service])));
const selectedOffer = computed(() => offers.value.find((offer) => offer.offer_id === form.offer_id) || null);
const selectedOfferProducts = computed(() => offerProducts(selectedOffer.value));
const selectedOfferIntent = computed(() => offerIntent(selectedOffer.value));
// The link-in-bio page is the one lead shape with no goal question to answer: its traffic is ALWAYS a tap
// from a bio field, and every pack seeds the wrong thing for it (testimonials and FAQs on a link hub are
// noise). Capture, call and bridge pages keep the step -- "ads vs search vs social" is a real question
// there, with useful seeds behind it.
const selectedOfferIsSocialPage = computed(() =>
  selectedOffer.value?.lead_capture_action === "social_redirect"
  || selectedOfferProducts.value.some((product) => product?.lead_capture?.action === "social_redirect"));
const builderOffer = computed(() => offers.value.find((offer) => offer.offer_id === builder.offer_id) || null);
// The offer's objections, for seeding an FAQ. Fetched rather than read off `builderOffer`: the offers
// LISTING holds index rows, and `offer_index_entry` deliberately leaves the semantic model out -- it is
// kilobytes per row to serve a panel most tenants never open. So this is one document read, done when an
// offer is chosen or a page is opened, and skipped entirely when the id has not changed.
// THE TRACKED LINK a tenant posts. `?src=` is what makes a post measurable (plans/ATTENTION_PRIMITIVE.md
// §8), and A2 shipped the whole pipeline with no way to build one -- a tenant had to know the parameter
// existed and append it by hand, which is how a measurement feature goes unused.
const trackedLabel = ref("");
const trackedCopied = ref(false);

// The SAME rule `page_views.source_slug` applies server-side. Sanitising only on the server would mean
// the tenant posts `IG Reel` and the report keys on `igreel`, so the label they chose and the row they
// read would not match.
const trackedLabelClean = computed(() =>
  String(trackedLabel.value || "").trim().toLowerCase().slice(0, 64)
    .replace(/[^a-z0-9_-]/g, ""));

// Only a page with a real, navigable address can be tagged. A draft has nowhere to send anyone, and a
// link that works nowhere is worse than no button -- it gets posted before anyone discovers it.
const trackedLinkBase = computed(() => {
  const page = builderOriginalPage.value;
  if (!page || page.status !== "published") return "";
  const url = pageUrl(page);
  return isOpenableUrl(url) ? url : "";
});

const trackedLink = computed(() => {
  const base = trackedLinkBase.value;
  if (!base || !trackedLabelClean.value) return "";
  return `${base}${base.includes("?") ? "&" : "?"}src=${trackedLabelClean.value}`;
});

async function copyTrackedLink() {
  if (!trackedLink.value) return;
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(trackedLink.value).catch(() => {});
  }
  trackedCopied.value = true;
  setTimeout(() => { trackedCopied.value = false; }, 2000);
}

const offerObjections = ref([]);
let objectionsLoadedFor = "";
async function loadOfferObjections(offerId) {
  const id = String(offerId || "");
  if (!id || id === objectionsLoadedFor) return;
  objectionsLoadedFor = id;
  offerObjections.value = [];
  try {
    const body = await apiRequest(`/offers/${encodeURIComponent(id)}`);
    const positioning = body?.offer?.semantic_model?.facts?.positioning || {};
    offerObjections.value = (positioning.objections || []).filter((q) => String(q || "").trim());
  } catch (err) {
    // A seed is a convenience. Never let it stop a tenant adding an element.
    offerObjections.value = [];
  }
}
// A Roundup lists this Site's own pages under a headline that counts itself (plans/ROUNDUP_PAGES.md).
const isRoundupPage = computed(() => builderOffer.value?.lead_capture_action === "roundup");
// Read from the SHARED rules file the Python composer uses, so the builder cannot offer a pattern the
// publisher would not expand.
const roundupHeadlinePatterns = computed(() => compositionRules.roundup_headlines || []);

// THE BLANKS A PATTERN LEAVES FOR THE TENANT, and the fields that fill them.
//
// `{count}` and `{year}` are the machine's and resolve at publish. `{things}`, `{audience}` and
// `{price}` are the tenant's, and clicking a pattern used to drop them into the headline raw -- so a
// tenant who picked one and pressed publish shipped "4 {Things} You'll Love in 2026" as the h1 of an
// indexable page, title-cased on the way out by the field's own formatter (reported 2026-10-30).
//
// Filling them BEFORE the pattern becomes a headline is the fix: the blank never enters the field, so
// there is nothing to forget to replace. The page-health notice stays as the backstop for a headline
// that acquires one some other way.
const HEADLINE_BLANKS = [
  { token: "things", label: "What are you listing?", placeholder: "gift ideas" },
  { token: "audience", label: "Who is it for?", placeholder: "coffee lovers" },
  { token: "price", label: "Under what price?", placeholder: "50" },
];
const headlineBlanks = reactive({ things: "", audience: "", price: "" });

/** The tenant-owned blanks this pattern contains, in the order they appear. */
function blanksIn(pattern) {
  return HEADLINE_BLANKS.filter((blank) => pattern.includes(`{${blank.token}}`));
}
// What the tenant still has to say before a pattern (or their current headline) is finished.
const headlineBlankHint = ref("");

/** The tenant-owned blanks sitting in the headline right now, if any. */
const headlineHasBlanks = computed(() => blanksIn(builder.headline || ""));
// Built here rather than in the template: a template literal inside a mustache is a parse error.
const headlineBlankNames = computed(() =>
  headlineHasBlanks.value.map((blank) => "{" + blank.token + "}").join(", "));

function applyHeadlinePattern(pattern) {
  const missing = blanksIn(pattern).find((blank) => !headlineBlanks[blank.token].trim());
  if (missing) {
    // NOT DISABLED. The first cut greyed the patterns out until the boxes were filled, which blocked
    // the tenant without telling them why -- "I can't select other choices either" (2026-10-30). The
    // button works; it just says what it still needs.
    headlineBlankHint.value = `${missing.label} Fill that in and pick a pattern again.`;
    return;
  }
  headlineBlankHint.value = "";
  builder.headline = fillBlanks(pattern);
}

/** Substitute every blank we have words for, leaving any we do not. */
function fillBlanks(text) {
  let out = text;
  for (const blank of HEADLINE_BLANKS) {
    const value = headlineBlanks[blank.token].trim();
    if (value) out = out.replace(new RegExp(`\\{${blank.token}\\}`, "gi"), value);
  }
  return out;
}

/** Repair a headline that already carries a blank -- including one typed or published long ago. */
function fillHeadlineBlanks() {
  headlineBlankHint.value = "";
  builder.headline = fillBlanks(builder.headline || "");
}

// The two ticks the author asked for: type "Amazing Gift Ideas", tick both, publish "2 Amazing Gift Ideas
// for 2026". They write the TOKENS into the field rather than setting a flag beside it, so there is no
// second piece of state to disagree with a headline the tenant later edits -- the box is checked exactly
// when the token is present, and they can move the token if they want it somewhere else.
const COUNT_TOKEN = /\{count\}/i;
const YEAR_TOKEN = /\{year\}/i;

const headlineCountsItems = computed({
  get: () => COUNT_TOKEN.test(builder.headline || ""),
  set: (on) => {
    const text = String(builder.headline || "").trim();
    if (on) {
      if (!COUNT_TOKEN.test(text)) builder.headline = `{count} ${text}`.trim();
      return;
    }
    builder.headline = text.replace(/\{count\}\s*/gi, "").trim();
  },
});

const headlineShowsYear = computed({
  get: () => YEAR_TOKEN.test(builder.headline || ""),
  set: (on) => {
    const text = String(builder.headline || "").trim();
    if (on) {
      if (!YEAR_TOKEN.test(text)) builder.headline = `${text} for {year}`.trim();
      return;
    }
    // Takes the connector with it -- "...you'll love in {year}" must not leave a dangling "in".
    builder.headline = text.replace(/\s*\b(?:for|in)\s+\{year\}/gi, "").replace(/\s*\{year\}/gi, "").trim();
  },
});
// The words an entry STARTS with, read off the product the entry points at. This is the same ladder
// render_catalog_grid applies when a box is left empty, duplicated here on purpose and pinned by
// tests/test_collection_layouts.py: the tenant has to be able to SEE and edit what would publish, and a
// placeholder they cannot select is not that. The renderer keeps its copy because an entry added to the
// Collection after this modal was last open has never been through here.
//
// product.name before the offer's headline: a landing page headline is a sales line ("Homeowners Are
// Trading in Their Doorbell Cams for This"), and an entry in a ranked list is saying which product it is.
function roundupEntryDefaults(page) {
  const offer = (offers.value || []).find((item) => item.offer_id === page?.offer_id) || null;
  const product = offerProducts(offer)[0] || {};
  const presentation = offer?.presentation || {};
  return {
    entry_copy: presentation.subheadline || product.description || "",
    entry_eyebrow: String(product.product_category || "").replace(/_/g, " "),
    // TWO headlines, two defaults, which is what stops the product's name printing twice. The offer
    // headline is a SALES LINE and belongs to the editorial lead-in; the product name NAMES THE THING
    // and belongs in the panel. Mirrors render_catalog_grid; pinned by test_collection_layouts.py.
    entry_headline: presentation.headline || product.name || offer?.name || page?.name || "",
    entry_ribbon_headline: product.name || presentation.headline || offer?.name || "",
    // "Available now" is the deliberately bland last resort: it states a fact about stock and claims
    // nothing about the product, which is the only kind of sentence we may put in a seller's mouth unasked.
    entry_support: product.selling_point || "Available now",
    entry_cta: "Shop Now",
  };
}

// The entries a pitch can be written for: this grid's Collection members, named. Only MANUAL collections
// have an authored order to write against -- an `all` collection's membership moves on its own, so a
// paragraph pinned to one of its pages would outlive the reason it was written.
const roundupEntries = computed(() => {
  const collectionId = builder.catalog_grid.collection_id;
  if (!collectionId || !isRoundupPage.value) return [];
  const collection = (collectionsStore.collections || []).find((c) => c.collection_id === collectionId);
  if (!collection || (collection.rule || "manual") !== "manual") return [];
  return (collection.members || []).map((pageId) => {
    const page = (pages.value || []).find((p) => p.page_id === pageId);
    return { page_id: pageId, name: page?.name || pageId, defaults: roundupEntryDefaults(page) };
  });
});

// The Collection this grid embeds, when the page has one.
const gridCollection = computed(() => {
  const collectionId = builder.catalog_grid.collection_id;
  if (!collectionId) return null;
  return (collectionsStore.collections || []).find((c) => c.collection_id === collectionId) || null;
});

// A grid whose Collection has no pages in it renders NOTHING, and nothing on the screen said so.
//
// The element reads as broken rather than as unfinished: the editor offers a heading, a layout and a panel
// style, the preview stays empty whatever is picked, and the one thing that would fill it is a document on
// another screen that the tenant has no reason to know exists. The author's words, 2026-10-30: "there is
// nothing telling tenants to do this, and the element will feel broken."
//
// ONLY a manual collection. `all` and `category` fill themselves from the Site's route map as pages
// publish, so an empty one is a page that has not been written yet, not a step the tenant has missed --
// and a notice naming an action that is not theirs to take is the kind that teaches people to ignore the
// panel.
const gridCollectionIsEmpty = computed(() => {
  const collection = gridCollection.value;
  if (!collection || (collection.rule || "manual") !== "manual") return false;
  return !(collection.members || []).length;
});

// Whether leaving the builder right now would cost the tenant anything.
//
// A DRAFT auto-saves, so there is nothing to lose and nothing to ask. A PUBLISHED page does not: the Save
// button is disabled for it and `autoSavePage` returns early, by design -- saving must never become
// publishing. So its builder edits live only in memory, and walking to another screen would drop them
// silently. That is the one case worth a question.
const leavingBuilderLosesWork = computed(() => builderOpen.value && isBuilderPublished.value);
const pendingCollectionHandoff = ref(false);

/** Go to this grid's Collection, having first made sure the page survives the trip. */
async function openGridCollection() {
  if (!navigateTo) return;
  if (leavingBuilderLosesWork.value) {
    pendingCollectionHandoff.value = true;
    return;
  }
  // Drafts only, and this is the builder's own save -- the same one every element editor calls on Done.
  await autoSavePage();
  goToGridCollection();
}

function goToGridCollection() {
  pendingCollectionHandoff.value = false;
  const collectionId = builder.catalog_grid.collection_id;
  // No collection yet means there is nothing to open, so the screen itself is the destination -- the
  // tenant makes one there and comes back. Sending an `edit` for an id that does not exist would land
  // them on the list with no modal and no explanation, which is worse than arriving deliberately.
  navigateTo("collections", collectionId ? { edit: collectionId } : null);
}

// The five boxes an editorial entry has. Named once so the seeder, the save and the renderer's own ladder
// cannot end up disagreeing about how many there are.
const ROUNDUP_ENTRY_FIELDS = ["entry_copy", "entry_eyebrow", "entry_headline", "entry_ribbon_headline",
  "entry_support", "entry_cta"];

// PRE-FILL, once per entry, when the grid's editor is opened.
//
// The formula this builder has followed throughout: the software fills the data in and the tenant edits
// the wording. Offering five empty optional boxes beside a layout that needs words in them puts the
// writing back on the tenant and reads as an unfinished form -- and the product already carries every
// answer, typed once.
//
// Only an entry with NOTHING authored is seeded, which is what makes this a starting point rather than a
// default that keeps reasserting itself: the moment one of its five boxes holds anything, that entry is
// the tenant's and is never touched again. Emptying all five does hand it back to the data on the next
// open, which is also the only way to ask for the defaults a second time.
function seedRoundupEntryCopy() {
  const grid = builder.catalog_grid;
  for (const entry of roundupEntries.value) {
    const authored = (field) => String(grid[field]?.[entry.page_id] || "").trim();
    if (ROUNDUP_ENTRY_FIELDS.some(authored)) continue;
    for (const field of ROUNDUP_ENTRY_FIELDS) {
      const value = String(entry.defaults?.[field] || "").trim();
      if (value) grid[field][entry.page_id] = value;
    }
  }
}
// Which lead action this page's offer performs. The cta TYPE cannot say: one type ("email") backs three.
// The CTA types that wear the shared panel (render_cta_panel): a phone number, a destination host, a
// filename. `email` is the inline form and `buy` is the price card -- neither is a panel.
const PANEL_CTA_TYPES = ["call", "external"];
// The offer's snapshotted CTA type, for a page being LOADED (builderCta reads the live builder state, which
// is not populated yet at that point).
function offerCtaType(offer) {
  return String(offer?.presentation?.cta?.type || "buy");
}
const builderLeadAction = computed(() => String(
  builderOffer.value?.lead_capture_action
  || offerProducts(builderOffer.value)[0]?.lead_capture?.action
  || "",
));
// What the form says when the tenant has typed nothing -- shown as a placeholder so the field reads as a
// default they may replace rather than as a blank they must fill.
const leadFormPlaceholder = computed(() => {
  const capture = offerProducts(builderOffer.value)[0]?.lead_capture || {};
  return { title: capture.title || "", description: capture.description || "" };
});
const builderOfferProducts = computed(() => offerProducts(builderOffer.value));

// Whether anything in this offer needs posting. Mirrors the renderer's own test (requires_shipping, then
// product_type) so the builder and the server agree -- and it is what makes the shipping element default
// ON, which is the only reason a postcode ever reaches the quote.
//
// Declared HERE, beside the products it reads, rather than beside the shipping warning that used to be
// its only caller. `watch(() => [sectionVisible("shipping"), ...])` runs its getter immediately to collect
// dependencies, and that getter now reaches this -- five lines before it was initialised, which is a
// temporal dead zone, not a stale value.
const builderShipsPhysical = computed(() => (builderOfferProducts.value || []).some((product) => {
  const requires = product?.fulfillment?.requires_shipping;
  if (typeof requires === "boolean") return requires;
  return product?.product_type === "physical";
}));
// The tenant's shipping ZONES, for one question: can this offer's shipping be priced at all? Fetched
// once; an unreadable config leaves `{}`, which `shippingIsQuotable` reads as "nothing prices by size"
// and therefore as quotable -- the direction that keeps the postcode field on the page.
const shippingConfig = ref({});
async function loadShippingConfig() {
  try {
    const body = await apiRequest("/shipping");
    shippingConfig.value = body?.shipping_config || {};
  } catch {
    // 404 means no shipping config at all, and every other failure says the same thing here: we cannot
    // prove the element is unusable, so it stays. Deliberately silent -- this is not the tenant's problem.
    shippingConfig.value = {};
  }
}
// An unmeasured product on a `live` or `flat_rate_box` zone can never be priced, so the element would
// take a postcode and show an empty list forever. On `free`/`flat` it is left exactly as it was: those
// charge correctly with nothing measured, and taking the field away is the 2026-10-06 $0-postage bug.
// Named as the composer's argument so both sides of the question travel together.
const builderHasPhysicalItems = computed(() =>
  builderShipsPhysical.value
  && shippingIsQuotable(builderOfferProducts.value || [], shippingConfig.value));
// An offer-less page (storefront / category / store profile) has no offer, so it neither transacts nor
// captures a lead -- a third value, rather than letting it inherit `offerIntent(null)`'s "transaction"
// default. That default was not cosmetic: every `intent === "transaction"` branch would have fired, minting
// a post_checkout thank-you page for a storefront and emitting an offer_price_selector bound to offer_id ""
// (plans/OFFERLESS_PAGES_IN_BUILDER.md P2).
const builderIntent = computed(() => (builder.offerless ? "offerless" : offerIntent(builderOffer.value)));
// Post-purchase funnel gating (P3.5): the upsell/downsell/carousel copy only matters when the offer carries a
// funnel; the thank-you copy applies to every transaction funnel. MAX_SEQUENTIAL_UPSELLS=4 → the grid/carousel
// screen (matches upsell_pages.py); expose the carousel copy only when there are that many upsells.
const funnelUpsellCount = computed(() => (builderOffer.value?.funnel?.upsells || []).length);
const funnelDownsellCount = computed(() => (builderOffer.value?.funnel?.downsells || []).length);
const hasPostPurchaseFunnel = computed(() => funnelUpsellCount.value + funnelDownsellCount.value > 0);
// The offer's purchase flow, computed from the SAVED offer (items + funnel) for the read-only reference diagram
// (shared PurchaseFlowDiagram, same as the Offer editor). plans/SALES_FUNNELS.md.
const showPurchaseFlow = ref(false);
// Stages come from the SHARED builder (composables/purchaseFlow.js). This screen used to read the legacy
// items[] + funnel.* fields directly, which are dual-written today but are dropped by
// plans/OFFER_MODEL_REDESIGN.md P4 — at which point the flow would have silently lost its bumps and
// upsells. The shared builder prefers purchase_opportunities and falls back, so it survives that.
const funnelFlowStages = computed(() => {
  const offer = builderOffer.value;
  if (!offer) return [];
  return stagesFromSavedOffer(offer, {
    // ...falling back to SERVICES, or a service entry renders as its raw `svc_...` id: the diagram's
    // lookup only ever knew products, so every service card showed an id where a name belongs.
    // ...falling back to this screen's own `services` (ensureServicesLoaded), or a service entry renders as
    // its raw `svc_...` id: the diagram's lookup only ever knew products.
    resolveProduct: (id) => {
      const product = productsById.value.get(id);
      if (product) return product;
      const service = services.value.find((entry) => entry.service_id === id);
      return service ? serviceFlowCard(service) : null;
    },
    formatAmount: (amount, currency) => formatMoney(amount, currency),
  });
});
// The runtime default copy shown as editor placeholders (mirrors upsell_pages.py DEFAULT_UPSELL_SCAFFOLD /
// DEFAULT_THANK_YOU). PRICE_TOKEN is interpolated as literal text (a bare {{ }} in the template would break
// the parser). {{ upsell_price }} in a button label is replaced with the product's price at render.
const PRICE_TOKEN = "{{ upsell_price }}";
const SCAFFOLD_PLACEHOLDERS = {
  ty_headline: "Thank You for Your Purchase!",
  ty_subheadline: "Your order is confirmed — a receipt is on its way to your inbox.",
  ty_message: "We're getting your order ready. You'll get an email with the details shortly.",
  headline: "Wait! Before You Go…",
  subheadline: "Exclusive One-Time Offer Just For You",
  accept_label: "Yes, I'll Take This Deal for {{ upsell_price }}",
  decline_label: "No, Thank You! Let's Move On",
  price_label: "Yours for only",
  downsell_headline: "Wait — Here's a Smaller Option",
  downsell_note: "This offer will not be shown again.",
  carousel_headline: "Special Deals — Just For You",
  carousel_subheadline: "One-time offers at checkout prices. Add any you like, then continue.",
  carousel_add_label: "Add for {{ upsell_price }}",
  carousel_dismiss_label: "No thanks, I'm good!",
  carousel_proceed_label: "Continue to the next step",
  downsell_carousel_headline: "Before You Go — A Lower-Priced Option",
  // Thank-you extras (Phase 2 — mirrors upsell_pages.DEFAULT_THANK_YOU).
  ty_headline_icon: "🎉",
  ty_next_steps_title: "What's Next?",
  ty_footer_headline: "The Ball Is in Our Court",
  ty_footer_message: "Look for an email from us with tracking information about your order.",
  ty_home_button_text: "Back to Home",
  ty_download_button_text: "Download Your Product",
};
// Post-Checkout Flow accordion (SALES_FUNNELS.md P3.5): opening a step switches the Live Preview to render
// THAT funnel page (via /pages/render funnel_step). null = the landing page.
const openFunnelStep = ref(null);
// Every product the offer references (landing items + funnel upsells/downsells) — the funnel-step preview needs
// the upsell products in its products map, not just the landing items.
const builderOfferAllProducts = computed(() => {
  const ids = new Set();
  (builderOffer.value?.items || []).forEach((i) => i.product_id && ids.add(i.product_id));
  const funnel = builderOffer.value?.funnel || {};
  [...(funnel.upsells || []), ...(funnel.downsells || [])].forEach((u) => u.product_id && ids.add(u.product_id));
  return [...ids].map((id) => productsById.value.get(id)).filter(Boolean);
});
// The accordion steps: one per sequential upsell (named by product), then Thank You. >3 upsells collapse to a
// single carousel step (MAX_SEQUENTIAL_UPSELLS in the runtime). `key` doubles as the /pages/render funnel_step.
const funnelSteps = computed(() => {
  const steps = [];
  const upsells = builderOffer.value?.funnel?.upsells || [];
  if (upsells.length > 3) {
    steps.push({ key: "upsell_carousel", num: "★", label: "Upsell offers (carousel)", kind: "carousel" });
  } else {
    upsells.forEach((u, i) => {
      const name = productsById.value.get(u.product_id)?.name || "Upsell";
      steps.push({ key: `upsell:${i}`, num: String(i + 1), label: `Upsell ${i + 1}: ${name}`, kind: "upsell" });
    });
  }
  steps.push({ key: "thank_you", num: "TY", label: "Thank You Page", kind: "thank_you" });
  return steps;
});
const activeFunnelStepLabel = computed(() => funnelSteps.value.find((s) => s.key === openFunnelStep.value)?.label || "");

function toggleFunnelStep(key) {
  openFunnelStep.value = openFunnelStep.value === key ? null : key;
}
// If the funnel changes (offer switched, upsell removed) so the open step no longer exists, collapse to landing.
watch(funnelSteps, (steps) => {
  if (openFunnelStep.value && !steps.some((s) => s.key === openFunnelStep.value)) openFunnelStep.value = null;
});
// The smart defaults shown when the tenant leaves the SEO fields blank — the renderer derives the same
// values live (never stored unless the tenant overrides), so the placeholder matches what publishes.
const seoTitlePlaceholder = computed(() => offerSeoTitleDefault(builderOffer.value) || "Product — Category");
const seoDescriptionPlaceholder = computed(() => offerSeoDescriptionDefault(builderOffer.value) || "Auto-generated from the product description");
// The offer's snapshotted CTA contract drives the preview's on-page experience (buy/call/email/external/booking).
const builderCta = computed(() => builderOffer.value?.presentation?.cta || { type: builderIntent.value === "lead_gen" ? "email" : "buy" });

// Sale / Flash-Sale (plans/SALES_FUNNELS.md P1d): does any product the offer sells carry a price in `context`?
// Enabling a sale view only does something if a product actually carries a price in that context —
// otherwise the page renders as Standard and the banner never appears, which is what caught the author
// out. The field-level warning existed but sits far down in Settings; this nudges at the moment of the
// action. Keyed so it cannot stack if the box is toggled repeatedly.
function warnIfMissingPriceContext(context) {
  const enabled = context === "sale" ? builder.sale.enabled : builder.flash_sale.enabled;
  if (!enabled || offerHasPriceContext(context)) return;
  const label = context === "sale" ? "Sale" : "Flash Sale";
  toasts.push({
    key: `missing-price-context:${context}`,
    severity: "warning",
    icon: "⚠️",
    message: `This product does not have a "${label}" pricing context. Please create a "${label}" price for this product in the Products module.`,
  });
}

function offerHasPriceContext(context) {
  return builderOfferProducts.value.some((product) => (product.prices || []).some((price) => (price.context || "standard") === context));
}
// datetime-local <-> epoch seconds. The <input type="datetime-local"> works in the tenant's local time.
function epochToLocalInput(secs) {
  if (!secs) return "";
  const d = new Date(secs * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
function localInputToEpoch(value) {
  if (!value) return 0;
  const ms = new Date(value).getTime();
  return Number.isNaN(ms) ? 0 : Math.floor(ms / 1000);
}
// Per-element date bridge. A plain computed cannot serve a LIST of elements, so this is a reactive map
// keyed by element id -- the same datetime-local <-> epoch conversion the sale and countdown already use.
const eventDateLocal = reactive(new Proxy({}, {
  get: (_t, id) => epochToLocalInput(builderElementById(String(id))?.date || 0),
  set: (_t, id, value) => {
    const element = builderElementById(String(id));
    if (element) element.date = localInputToEpoch(value) || 0;
    return true;
  },
}));
function builderElementById(id) {
  return (builder.elements || []).find((element) => element.id === id) || null;
}
// Mirrors resolve_event_date() in runtime/html.py. `auto` prefers the FLASH sale: a page carrying both is
// running the shorter window inside the longer one, and the date worth announcing is the one about to pass.
function resolvedEventDate(element) {
  const source = element?.source || "auto";
  const sale = Number(builder.sale?.ends_at) || 0;
  const flash = Number(builder.flash_sale?.ends_at) || 0;
  // `event` and `auto`-with-an-event resolve on the SERVER from the page's event; the builder has no copy
  // of it, so the preview defers rather than inventing a date. The iframe shows the real one.
  if (source === "event") return 0;
  if (source === "custom") return Number(element?.date) || 0;
  if (source === "sale") return sale;
  if (source === "flash_sale") return flash;
  return flash || sale;
}
// What the page will actually print, so the tenant checks the sentence rather than trusting the epoch.
function eventDatePreview(element) {
  const epoch = resolvedEventDate(element);
  if (!epoch) return "";
  const when = new Date(epoch * 1000);
  const options = { weekday: "long", month: "long", day: "numeric", year: "numeric" };
  if (element.show_time !== false) {
    Object.assign(options, { hour: "numeric", minute: "2-digit", timeZoneName: "short" });
  }
  if (element.timezone) options.timeZone = element.timezone;
  try {
    return when.toLocaleString(undefined, options);
  } catch {
    return when.toLocaleString();   // an unknown zone must not break the row
  }
}
function browserTimeZone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}
const countdownEndsAtLocal = computed({
  get: () => epochToLocalInput(builder.countdown.ends_at),
  set: (v) => { builder.countdown.ends_at = localInputToEpoch(v) || 0; },
});
// Shown back to the tenant so "the sale's expiry" is a date they can check, not a promise they must trust.
function formatEpoch(epoch) {
  if (!epoch) return "";
  return new Date(Number(epoch) * 1000).toLocaleString();
}
const saleEndsAtLocal = computed({ get: () => epochToLocalInput(builder.sale.ends_at), set: (v) => { builder.sale.ends_at = localInputToEpoch(v); } });
const flashStartsOnLocal = computed({ get: () => epochToLocalInput(builder.flash_sale.starts_on), set: (v) => { builder.flash_sale.starts_on = localInputToEpoch(v); } });
const flashEndsAtLocal = computed({ get: () => epochToLocalInput(builder.flash_sale.ends_at), set: (v) => { builder.flash_sale.ends_at = localInputToEpoch(v); } });
// A flash sale can't be enabled without an expiration (mirrors the backend document rule).
const flashSaleInvalid = computed(() => builder.flash_sale.enabled && !builder.flash_sale.ends_at);
const selectedOfferCta = computed(() => selectedOffer.value?.presentation?.cta || { type: selectedOfferIntent.value === "lead_gen" ? "email" : "buy" });
// offer_type is being retired (plans/OFFER_MODEL_REDESIGN.md): read it through a derive helper — the stored
// field wins during migration, else infer from the landing items — so this keeps working once it's dropped.
// Mirrors LEAD_COMPOSITIONS in domain/composition.py; pinned by tests/test_lead_gen_composition.py.
// Mirrors HERO_TAGLINE_MAX_LENGTH in domain/documents.py -- a slogan has to fit ONE line on a phone, which
// is where nearly all of this traffic is. Pinned by a test so the two cannot drift.
const HERO_TAGLINE_MAX = 40;
const LEAD_COMPOSITION_TYPES = new Set([
  "lead_capture", "lead_call", "lead_bridge", "lead_social", "lead_event", "lead_roundup",
]);
const LEAD_COMPOSITIONS = {
  capture_email: "lead_capture",
  capture_phone: "lead_capture",
  capture_email_phone: "lead_capture",
  call_number: "lead_call",
  external_url: "lead_bridge",
  social_redirect: "lead_social",
  // `register_event` was missing until 2026-10-27 and fell through to the "lead_capture" default, so the
  // builder composed every webinar page as a plain squeeze page while the renderer composed it as
  // `lead_event`. The comment above claimed a test pinned this map; the test only checked that the
  // LOOKUP was written, never that the two maps agreed. It does now.
  register_event: "lead_event",
  roundup: "lead_roundup",
};

function offerIsTipJar(offer) {
  const items = (Array.isArray(offer?.items) ? offer.items : []).filter((item) => !item?.service_id);
  if (!items.length) return false;
  const products = offerProducts(offer);
  return items.every((item) => {
    const product = products.find((candidate) => candidate?.product_id === item?.product_id);
    const price = (product?.prices || []).find((candidate) => candidate?.price_id === item?.price_id);
    return price?.pricing_model === "customer_chooses";
  });
}

function deriveOfferType(offer) {
  // Mirrors composition_key() in domain/composition.py. A lead-gen offer gets its OWN composition rather
  // than a checkout page with the price hidden -- and intent is a different question from pricing shape,
  // which is why this sits here and not inside the items/prices derivation below.
  //
  // The ACTION picks which of the four: the three capture_* actions share a page (the field differs, the
  // page does not), while call, bridge and link-in-bio are genuinely different. Falls back to the offer's
  // primary product when the offer predates the denormalised copy.
  if (offerIntent(offer) === "lead_gen") {
    const action = offer?.lead_capture_action || offerProducts(offer)[0]?.lead_capture?.action || "";
    return LEAD_COMPOSITIONS[action] || "lead_capture";
  }
  // A TIP JAR is transactional but not a sales page, so it gets its own composition (no trust badges --
  // nothing ships, and there is no purchase decision to de-risk). Mirrors composition_key(): the
  // denormalised flag wins, and an offer saved before it existed is read off its products, exactly as the
  // renderer does with domain/tips.py offer_is_tip_jar.
  if (offer?.pricing_model === "customer_chooses" || offerIsTipJar(offer)) return "tip_jar";
  if (offer?.offer_type) return offer.offer_type;
  const items = Array.isArray(offer?.items) ? offer.items : [];
  if (items.length > 1) return "listicle";
  if (items.length === 1 && Array.isArray(items[0]?.selectable_prices) && items[0].selectable_prices.length > 1) return "bundle";
  return "single";
}
// A listicle offer renders its items as a carousel (each add-to-cart) instead of the pick-one selector.
const isListicleOffer = computed(() => deriveOfferType(builderOffer.value) === "listicle");
// --- Page Composer (see plans/PAGE_COMPOSER.md) ---
// Visibility comes from the SHARED rules file (imported by pageComposer.js — the exact file Python reads)
// plus the tenant's overrides. The preview AND the saved section list both call sectionVisible(), and
// Python's compose_page() applies the same rules, so preview and published can't disagree.
// The page's avatar is an OVERRIDE. Empty means "use the store avatar", resolved at render -- so the
// builder must show the store's image as the effective preview without COPYING it onto the page, which
// would freeze this page at whatever the avatar was the day it was built.
// What the brand label would say if the tenant typed nothing -- shown as the placeholder so the fallback
// is visible rather than mysterious.
// What the brand mark will actually say if this page names nothing. The RENDERER resolves it
// (`resolve_business_name`: the Site's organisation name, then the tenant's business name, then the
// owner's display name), and the builder cannot: `offerBrandDefault` is the OFFER brand chain used for
// SEO titles and knows nothing about the Site. Using it here promised "Poliaxis Nutrition" on a page
// whose mark reads "Quill" (author, 2026-10-13) -- a placeholder that lies about what publishing will do.
//
// So read the mark the preview frame already rendered, the same single-source rule the colour swatches
// follow. `offerBrandDefault` stays only as the pre-load fallback, where a near-miss beats an empty box.
const renderedBrandLabel = computed(() => {
  void previewTokenEpoch.value;   // getComputedStyle/DOM reads are not reactive; re-read on frame load
  const doc = previewFrame.value?.contentDocument;
  const mark = doc?.querySelector('[data-section-type="brand_label"]');
  return (mark?.textContent || "").trim();
});
const brandLabelFallback = computed(() =>
  renderedBrandLabel.value || offerBrandDefault(builderOffer.value) || "Your business name");
const storeAvatarUrl = computed(() => profileStore.storeAvatarUrl || "");
const effectiveAvatarUrl = computed(() => builder.avatar_url || storeAvatarUrl.value);
const avatarIsFromProfile = computed(() => !builder.avatar_url && Boolean(storeAvatarUrl.value));
// Mirrors page_composition_key() in domain/composition.py: an offer-less page composes as its own shape,
// and THE OFFER ALWAYS WINS where there is one. `builder.offerless` is only ever set for a page with no
// offer_id (populateBuilderFromPage enforces that), so reading it first is equivalent to the Python guard
// without re-deriving the shape from sections on every keystroke.
const builderOfferType = computed(() => builder.offerless || deriveOfferType(builderOffer.value));
// A tip jar's button says "Send tip", not "Buy Now" — nothing is being bought, and the verb is the last
// thing a supporter reads before their card is charged. From the shared rules file, so the builder and the
// renderer agree; "" there means the composition has no opinion and the old default stands.
const ctaLabelDefault = computed(() =>
  defaultCtaLabel(builderOfferType.value) || (builderIntent.value === "lead_gen" ? "Continue" : "Buy Now"));
// Mirrors shows_breadcrumb() in domain/composition.py. A breadcrumb says "you are HERE in a hierarchy", which
// is true of a product inside a catalogue and false of the lead shapes -- a link hub is an identity page, not
// a node under a store, and a bridge page is noindex by rule, so a crawlable trail on it has no reader.
//
// The GOAL outranks the shape, and every goal sets it (author, 2026-10-22): ONLY `search_seo` shows a
// breadcrumb. That reverses the assumption this used to encode -- a breadcrumb is not a thing visitors
// want, it is an on-page SEO device, so the question is "did this page come from search?" and not "is this
// page a node in a hierarchy?". Lead pages obey it too. The LEAD_COMPOSITION_TYPES line below is now
// reached only by a page with NO goal, i.e. one created before the goal axis, which keeps its old default.
// The tenant's own tick still outranks both -- all three layers are defaults, and only a DEVIATION from
// this value is persisted (see the save payload's `chrome`).
const breadcrumbDefault = computed(() => {
  const fromGoal = goalChrome(builderGoal.value, "breadcrumb");
  if (fromGoal !== null) return fromGoal;
  return !LEAD_COMPOSITION_TYPES.has(builderOfferType.value);
});
// The checkbox binds to the EFFECTIVE value, not the stored one. builder.breadcrumb is undefined until the
// tenant touches it -- that is what "derive from the shape" looks like in the document -- and an undefined
// v-model renders unchecked, which would have shown every checkout page as breadcrumb-off while it rendered
// one. Reading through the default keeps the control honest about what the page actually does.
const breadcrumbOn = computed({
  get: () => (typeof builder.breadcrumb === "boolean" ? builder.breadcrumb : breadcrumbDefault.value),
  set: (value) => { builder.breadcrumb = value; },
});
function sectionVisible(sectionType) {
  return isSectionVisible(builderOfferType.value, sectionType, builder.composition.overrides,
                          builderGoal.value, builderHasPhysicalItems.value);
}
// The page's goal is the second composition axis: offer_type sets the base sections, the goal unions in the
// sections its capability packs enable (plans/LANDING_PAGE_GOAL_COMPOSITION.md). "" = a page from before
// goals existed, which composes from the base alone.
const builderGoal = computed(() => builder.goal || "");
// Changing the goal here re-composes governed sections (e.g. structured data appears for Search / SEO). It
// deliberately does NOT re-seed content elements: seeds are a create-time starting point and become the
// tenant's, so switching goal must never inject or delete their written copy.
const builderGoalNote = computed(() => {
  if (!builder.goal) return "No goal set. The page composes from the offer type alone.";
  const option = goalOptions.value.find((entry) => entry.value === builder.goal);
  return option ? option.note : "";
});
// Governed sections a tenant can toggle for this offer type + goal (Recommended = on by default).
// Structural sections are always present; these are the optional content sections the tenant can add/remove.
const MANDATORY_SECTION_KEYS = new Set(["hero", "hero_media", "offer_price_selector", "legal_footer", "checkout_cta"]);
const optionalGovernedSections = computed(() => governedKeys().filter((key) => {
  if (MANDATORY_SECTION_KEYS.has(key)) return false;
  // A section the composition declares IMPOSSIBLE cannot be switched on, so listing it offers a control that
  // does nothing -- reported on a link page, where Trust badges and Refund policy sat there inert. An
  // exclusion is a statement about what the page IS (a page that takes no money has no refund policy), not a
  // preference, so the honest thing is to not offer it rather than to offer it and ignore the answer.
  if (excludedSections(builderOfferType.value).has(key)) return false;
  // Don't offer a toggle the page can't honour: refund policy copy comes from the offer or its product
  // (render_refund_policy does offer.refund_policy or product.refund_policy). Service offers have items
  // keyed by service_id with no product and no policy of their own, so the section renders nothing on the
  // published page no matter what this toggle says. Hide it rather than promise a section that can't exist.
  if (key === "refund_policy" && !previewRefundPolicy.value) return false;
  return true;
}));
// Page Sections lists what a visitor can SEE. Non-visible sections (head/sidecar — structured data, later
// llms.txt) are real composed sections but paint no pixels, so listing them beside "Trust badges" invites a
// tenant to hunt for something they'll never find on the page. They get their own drawer below.
const togglableSections = computed(() =>
  optionalGovernedSections.value.filter((key) => elementChannel(key) === "body"));
const discoverabilitySections = computed(() =>
  optionalGovernedSections.value.filter((key) => elementChannel(key) !== "body"));
// Nothing in the drawer is editable — the whole point is that SEO output is DERIVED from the offer and the
// composed sections, not typed into a form. So the drawer's job is to show what WILL be emitted. Mirrors
// render_structured_data(): Product needs prices the page displays; FAQPage needs a filled-in faq section.
const structuredDataTypes = computed(() => {
  const types = [];
  if (previewPricesExist.value) types.push("Product");
  if (builder.elements.some((element) => element.type === "faq"
    && (element.items || []).some((item) => item.question && item.answer))) {
    types.push("FAQPage");
  }
  return types;
});
const previewPricesExist = computed(() =>
  (builderOffer.value?.items || []).some((item) => (item.selectable_prices || []).length || item.service_id));
function sectionKeyLabel(key) {
  return elementLabel(key);
}
// THE ONLY PLACE THIS COMPONENT ANSWERS "is it on by default". Composition grew a third axis
// (ships_physical, after offer_type and goal) and threading it through five separate call sites missed
// two of them -- `isSectionEnabled` and `toggleSection` -- which broke unticking in the worst possible
// way: `toggleSection` compared the new value against a default computed WITHOUT the axis, decided that
// unticking matched the default, and deleted the override instead of writing it. The real composer then
// applied the real default, which is ON, so the element came back (2026-10-06).
//
// Call this, never `defaultVisible` directly. A fourth axis then costs one edit instead of five, and the
// guard in tests/test_shipping_section_default.py keeps it that way.
function sectionRecommended(key) {
  return defaultVisible(builderOfferType.value, key, builderGoal.value, builderHasPhysicalItems.value);
}
function isSectionEnabled(key) {
  const override = builder.composition.overrides[key];
  if (override && typeof override.enabled === "boolean") return override.enabled;
  return sectionRecommended(key);
}
async function toggleSection(key, enabled) {
  // Only persist a deviation from the default; clearing back to default drops the override.
  if (enabled === sectionRecommended(key)) {
    delete builder.composition.overrides[key];
  } else {
    builder.composition.overrides[key] = { enabled };
  }
  await autoSavePage();
}
// "Hide brand name" writes a composition OVERRIDE -- the same mechanism the Page Sections panel uses, so the
// two switches describe one state instead of becoming two ways to turn brand_label off that can disagree.
// Inverted, because the control is phrased as hiding: a tenant reaching for it wants the brand gone, and a
// switch labelled "hide" that has to be turned OFF to hide is a puzzle.
const brandLabelHidden = computed({
  get: () => !isSectionEnabled("brand_label"),
  set: (hidden) => { toggleSection("brand_label", !hidden); },
});
// The name the identity block will show. Mirrors tenant_display_name() in runtime/html.py: the owner's
// display name as the Profile page and the user pill show it.
const ownerDisplayName = computed(() => profileStore.displayName || "");

// --- Advanced Color Settings (plans/ADVANCED_COLOR_SETTINGS.md) ---
const previewEl = ref(null);
// Bumped when the preview frame finishes loading, so the swatches below re-read the new document's
// tokens. getComputedStyle is not reactive; without this the panel would show the PREVIOUS preset.
const previewTokenEpoch = ref(0);
// Effective colour for a token: the override if set, else the preset's own value.
//
// The preset's value is read off the PREVIEW FRAME's `:root`, which the server rendered -- the same
// single-source rule the prices follow via ?expand=1. The hidden probe below is a second, hand-kept
// transcription of the presets in dashboard CSS, and it had already drifted: it has no var at all for
// `background`, `countdown_bg` or `countdown_end_bg` (so those pickers showed "preset" and nothing
// else), it reported royal-velvet's emphasis colour as the global orange, and its royal-velvet block
// still carried the dark card this preset had before it was restyled. The frame knows all 64 tokens
// because runtime/html.py emits every one of them.
function effectiveColor(token) {
  if (builder.theme_tokens[token]) return builder.theme_tokens[token];
  void previewTokenEpoch.value;
  const frameRoot = previewFrame.value?.contentDocument?.documentElement;
  if (frameRoot) {
    const rendered = getComputedStyle(frameRoot).getPropertyValue(renderedVar(token)).trim();
    if (rendered) return rendered;
  }
  // No frame yet (no offer selected, or the first render): fall back to the probe.
  if (!previewEl.value) return "";
  return getComputedStyle(previewEl.value).getPropertyValue(previewVar(token)).trim();
}
function setTokenColor(token, value) {
  const v = String(value || "").trim();
  if (v) builder.theme_tokens[token] = v;
  else delete builder.theme_tokens[token];   // empty = fall back to the preset
}
// A stored entry is either a bare family string or { family, fallback }. Read through both shapes so a
// fallback set elsewhere is not invisible here — and, below, not destroyed on the next edit.
function fontFamilyFor(role) {
  const entry = builder.theme_fonts?.[role];
  return String((entry && typeof entry === "object" ? entry.family : entry) || "");
}
function setFontFamily(role, value) {
  const family = String(value || "").trim();
  if (!family) {
    delete builder.theme_fonts[role];   // empty = fall back to the preset, same rule as a colour token
    return;
  }
  const entry = builder.theme_fonts[role];
  // ALWAYS an object. validate_font_settings requires { family, fallback } and rejects a bare string with
  // "theme.fonts.body must be an object" — resolve_families reads a plain string too, but the validator is
  // the contract and it runs first. Spread any existing entry so a `fallback` stack survives the edit.
  builder.theme_fonts[role] = { ...(entry && typeof entry === "object" ? entry : {}), family };
}
// "Reset to preset" means the whole appearance, not half of it: leaving fonts behind while colours reset
// would make the button lie about what it did.
/* SAVED COLOUR THEMES (user_preferences.landing_pages.custom_color_themes).
 *
 * The document shape, its validation and the TEN-theme cap were migrated from the legacy app and have
 * been sitting unused: nothing in the dashboard ever read or wrote them (found 2026-10-13). This is the
 * missing half.
 *
 * Colours only, like the legacy "Save your current color settings as a reusable theme". Fonts are a
 * separate control and saving them silently would change type on a page the tenant only wanted recoloured.
 */
const savedThemes = ref([]);
const newThemeName = ref("");
const themeBusy = ref(false);
const themeError = ref("");
const themeMessage = ref("");
const MAX_SAVED_THEMES = 10;          // mirrors the server's own cap; the message beats a 400
const HEX = /^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i;

// The server validates saved-theme tokens as HEX specifically -- stricter than a page, which accepts any
// CSS colour. Filtering here means a page using `rgba(...)` somewhere still saves its hex tokens instead
// of the whole PUT being refused for one value.
function hexTokensOnly(tokens) {
  return Object.fromEntries(Object.entries(tokens || {}).filter(([, v]) => HEX.test(String(v || ""))));
}

function themeSwatches(theme) {
  const t = theme?.tokens || {};
  return [t.background, t.cta_from || t.brand, t.accent, t.headline].filter(Boolean).slice(0, 4);
}

async function loadPreferencesDoc() {
  const body = await apiRequest("/preferences");
  return body.preferences || {};
}

async function loadSavedThemes() {
  try {
    const doc = await loadPreferencesDoc();
    savedThemes.value = doc.landing_pages?.custom_color_themes || [];
  } catch {
    savedThemes.value = [];   // best-effort: the colour editor must still work
  }
}

// Read-modify-write the WHOLE preferences document. Preferences.vue does the same in reverse, preserving
// the sections it does not manage, so neither screen erases the other's half.
async function writeSavedThemes(next) {
  const doc = await loadPreferencesDoc();
  const updated = {
    ...doc,
    schema_version: doc.schema_version || "2026-05-29",
    document_type: "user_preferences",
    tenant_id: getTenantId(),
    landing_pages: { ...(doc.landing_pages || {}), custom_color_themes: next },
    updated_at: Math.floor(Date.now() / 1000),
  };
  const body = await apiRequest("/preferences", { method: "PUT", body: updated });
  savedThemes.value = (body.preferences || updated).landing_pages?.custom_color_themes || next;
}

async function saveCurrentTheme() {
  themeError.value = "";
  themeMessage.value = "";
  const tokens = hexTokensOnly(builder.theme_tokens);
  if (!Object.keys(tokens).length) {
    themeError.value = "Change at least one colour before saving a theme.";
    return;
  }
  if (savedThemes.value.length >= MAX_SAVED_THEMES) {
    themeError.value = `You can keep ${MAX_SAVED_THEMES} themes. Delete one to make room.`;
    return;
  }
  themeBusy.value = true;
  try {
    const theme = { theme_id: localId("theme"), name: newThemeName.value.slice(0, 40), tokens };
    await writeSavedThemes([...savedThemes.value, theme]);
    newThemeName.value = "";
    themeMessage.value = "Theme saved.";
  } catch (err) {
    themeError.value = err?.message || "Could not save the theme.";
  } finally {
    themeBusy.value = false;
  }
}

async function deleteSavedTheme(theme) {
  themeError.value = "";
  themeMessage.value = "";
  themeBusy.value = true;
  try {
    await writeSavedThemes(savedThemes.value.filter((t) => t.theme_id !== theme.theme_id));
  } catch (err) {
    themeError.value = err?.message || "Could not delete the theme.";
  } finally {
    themeBusy.value = false;
  }
}

// REPLACES the overrides rather than merging. A merge would leave colours from the previous theme behind,
// so "apply" would mean something different depending on what was already set.
function applySavedTheme(theme) {
  builder.theme_tokens = { ...(theme.tokens || {}) };
  themeMessage.value = `Applied "${theme.name}".`;
  themeError.value = "";
}

function resetAppearanceOverrides() {
  builder.theme_tokens = {};
  builder.theme_fonts = {};
}
// Native color inputs need a #rrggbb value; normalize the effective colour (rgba/short hex fall back).
function pickerColor(token) {
  const c = effectiveColor(token);
  if (/^#[0-9a-fA-F]{6}$/.test(c)) return c;
  if (/^#[0-9a-fA-F]{3}$/.test(c)) return "#" + c.slice(1).split("").map((x) => x + x).join("");
  return "#000000";
}
// Overrides applied to the preview root as inline --preview-* vars (they win over the preset class).
const previewTokenStyle = computed(() => {
  const style = {};
  for (const [token, value] of Object.entries(builder.theme_tokens || {})) {
    if (value) style[previewVar(token)] = value;
  }
  return style;
});
// The ConversionContext targets. Source of truth is the SERVER's expand_offer (fetched via ?expand=1 into
// builderExpandedOffer) so the preview prices items with the exact same implementation as the published
// page — no drift. Until that fetch resolves (or if it fails) we fall back to the local projection.
const builderExpandedOffer = ref(null);
async function loadBuilderExpandedOffer(offerId) {
  if (!offerId) { builderExpandedOffer.value = null; return; }
  try {
    const body = await apiRequest(`/offers/${offerId}?expand=1`);
    // Guard against a stale response if the user switched offers mid-flight.
    if (builder.offer_id === offerId) builderExpandedOffer.value = body?.offer || null;
  } catch (err) {
    if (builder.offer_id === offerId) builderExpandedOffer.value = null;
  }
}
watch(() => builder.offer_id, (offerId) => { loadBuilderExpandedOffer(offerId); }, { immediate: true });
const conversionTargets = computed(() => {
  const expanded = builderExpandedOffer.value;
  if (expanded && expanded.offer_id === builder.offer_id && Array.isArray(expanded.items)) {
    return offerViewTargetsFromExpanded(expanded.items);
  }
  return offerViewTargets(offerItemModels(builderOffer.value));
});
// conversionTargets still drives the listicle hero auto-fill below. The ConversionContext itself (current
// target index, carousel sync, per-target detail panels) existed only to drive the old Vue preview twin —
// the server renderer owns all of that now, so it is gone along with the twin.
const builderProductImages = computed(() => [...new Set(builderOfferProducts.value.flatMap((product) => product.images || []).filter(Boolean))]);
const heroMediaList = computed(() => parseLines(builder.hero_media_text));
// What the renderer falls back to when hero_media.images is empty — mirrors runtime/html.py
// hero_media_images()/offer_uses_grouped_item_media(): a multi-item offer contributes ONE image per item
// (so an image-less item still occupies a slide and renders the placeholder), a single-product offer
// contributes all of that product's images. Surfaced read-only in the media field as AUTO rows.
const builderDerivedHeroMedia = computed(() => {
  const products = builderOfferProducts.value;
  if (!products.length) return [];
  if (products.length > 1) {
    return products.map((product) => ({
      url: (product.images || []).find(Boolean) || "",
      label: product.name || "Product",
    }));
  }
  const only = products[0];
  return (only.images || []).filter(Boolean).map((url) => ({ url, label: only.name || "Product" }));
});
const previewHeroImage = computed(() => heroMediaList.value[0] || offerImage(builderOffer.value) || "");
// Raised from 3 on 2026-09-16: a horizontal pill row never wanted more, but the VERTICAL orientation is a
// list, and a contractor's credentials run longer than three. Mirrors MAX_TRUST_BADGES in domain/documents.py.
const MAX_TRUST_BADGES = 7;
const visibleTrustBadges = computed(() => builder.trust_badges.badges.filter((badge) => badge.enabled !== false && badge.label));

function addTrustBadge() {
  if (builder.trust_badges.badges.length >= MAX_TRUST_BADGES) return;
  builder.trust_badges.badges.push({ enabled: true, emoji: "", label: "" });
}

function removeTrustBadge(index) {
  // Never down to zero: an empty row is what the tenant types into, and a section with no rows at all has
  // no way back short of toggling the whole section off and on.
  if (builder.trust_badges.badges.length <= 1) return;
  builder.trust_badges.badges.splice(index, 1);
}
// ---------------------------------------------------------------------------------------------------
// Live Preview = the published renderer. We send the draft page document to /pages/render, which runs the
// same render_page() that publishes the page, and drop the HTML into an iframe. The builder no longer
// reimplements any section, so preview and published are the same bytes by construction.
// ---------------------------------------------------------------------------------------------------
const previewHtml = ref("");
const previewError = ref("");
// Advisory only: what would stop this page's structured data earning a rich result. Never blocks a save.
const structuredDataWarnings = ref([]);
// Quality-baseline warnings for the whole page (heading outline now; a11y/CLS later). Not tied to any
// section, so shown always, not inside the Discoverability drawer.
const pageHealthWarnings = ref([]);
const previewFrame = ref(null);
// Which pricing context the Live Preview renders. Lets tenants proof the /sale and /flash-sale views
// without a custom domain (the pretty slugs only exist via the published resolver). Only surfaced when the
// page actually has that context enabled.
const previewContext = ref("standard");

// Which context the preview is showing but cannot honour. Returns its LABEL (truthy) or "" so the
// template can both test and print it.
const previewContextUnavailable = computed(() => {
  const ctx = previewContext.value;
  if (ctx !== "sale" && ctx !== "flash_sale") return "";
  return offerHasPriceContext(ctx) ? "" : (ctx === "flash_sale" ? "Flash Sale" : "Sale");
});

const previewContextOptions = computed(() => {
  const opts = [{ value: "standard", label: "Standard" }];
  if (builder.sale?.enabled) opts.push({ value: "sale", label: "Sale" });
  if (builder.flash_sale?.enabled) opts.push({ value: "flash_sale", label: "Flash Sale" });
  return opts;
});
let previewRenderTimer = null;
let previewRenderSeq = 0;
// Swapping srcdoc reloads the iframe, which would bounce the tenant back to the top of the page on every
// keystroke. Carry the scroll offset across the reload so editing stays where they are working.
let previewScrollY = 0;

function capturePreviewScroll() {
  try {
    previewScrollY = previewFrame.value?.contentWindow?.scrollY ?? previewScrollY;
  } catch {
    /* cross-origin frame: keep the last known offset */
  }
}

function onPreviewFrameLoad() {
  previewTokenEpoch.value += 1;   // the Appearance swatches read this document's tokens
  restorePreviewScroll();
}
function restorePreviewScroll() {
  if (!previewScrollY) return;
  try {
    previewFrame.value?.contentWindow?.scrollTo(0, previewScrollY);
  } catch {
    /* nothing to restore */
  }
}

// Reload the frame with the HTML it already has. renderPreview() skips byte-identical HTML (so ordinary
// edits don't repaint), but a just-uploaded image needs a re-fetch even though the markup is unchanged —
// assigning srcdoc directly forces that.
function reloadPreviewFrame() {
  const frame = previewFrame.value;
  if (!frame || !previewHtml.value) return;
  capturePreviewScroll();
  frame.srcdoc = previewHtml.value;
}

// Image renditions are processed asynchronously and land biggest-last, so an image can still be missing
// when the page first renders after an upload — it paints broken until something repaints the frame.
// Repaint it ourselves a couple of times instead. We deliberately never request the pending URL to test
// for it: the CDN answers 403 for a missing object and caches that, which would turn a self-healing race
// into a permanently broken image.
function schedulePreviewImageRefresh() {
  [4000, 10000].forEach((delay) => window.setTimeout(reloadPreviewFrame, delay));
}

// Every builder upload goes through here so a freshly processed image always gets its heal repaint,
// and so its intrinsic dimensions are captured once, centrally, for every page image field.
// Hero video upload. Returns the CDN URL; MediaListField appends it to the list, and the renderer
// derives "this is a video" from the extension (runtime/html.py is_video_url), so no schema change.
async function uploadPageVideo(file, onProgress = null) {
  const url = await uploadVideo(file, { onProgress });
  schedulePreviewImageRefresh();
  return url;
}

// A video copied in from a direct link (the image service streams it; nothing passes through the browser).
async function importPageVideo(url) {
  const cdnUrl = await importVideoFromUrl(url);
  schedulePreviewImageRefresh();
  return cdnUrl;
}

async function uploadPageImage(file) {
  const { url, dims, imageId } = await uploadImage(file);
  recordImageDims(builder.image_dims, url, dims);
  // Keep the asset id against the URL: baking a crop reads the ORIGINAL by id, so a re-crop never
  // compounds the last one. Only images uploaded here have one -- a pasted URL cannot be cropped.
  if (imageId) builder.image_assets = { ...(builder.image_assets || {}), [url]: imageId };
  schedulePreviewImageRefresh();
  return url;
}

// A tenant-supplied poster for an embed. YouTube has a deterministic thumbnail, Vimeo has none without an
// oEmbed lookup, and either can be overridden with something better than the provider's auto-frame.
function onHeroPosterSet({ url, poster }) {
  if (!url || !poster) return;
  builder.video_posters = { ...(builder.video_posters || {}), [url]: poster };
  schedulePreviewImageRefresh();
}

// A baked hero crop replaces the URL, so the asset id follows it to the new one.
function onHeroCropApplied({ oldUrl, url, imageId }) {
  const assets = { ...(builder.image_assets || {}) };
  delete assets[oldUrl];
  assets[url] = imageId;
  builder.image_assets = assets;
  schedulePreviewImageRefresh();
}

// A service offer's items carry service_id (not product_id); render_page resolves those separately.
function offerServices(offer) {
  const items = Array.isArray(offer?.items) ? offer.items : [];
  return items.map((item) => (item.service_id ? servicesById.value.get(item.service_id) : null)).filter(Boolean);
}

async function renderPreview() {
  const page = buildBuilderPageDocument();
  const offer = builderOffer.value;
  if (!page || !offer) {
    previewHtml.value = "";
    return;
  }
  const seq = ++previewRenderSeq;
  try {
    const body = await apiRequest("/pages/render", {
      method: "POST",
      body: {
        page,
        offer,
        // A funnel-step preview needs the upsell products too; the landing preview only needs its own items.
        products: openFunnelStep.value ? builderOfferAllProducts.value : builderOfferProducts.value,
        services: offerServices(offer),
        // When a Post-Checkout Flow step is open, render THAT funnel page instead of the landing page.
        funnel_step: openFunnelStep.value || undefined,
        // The page document stores no legal URLs on purpose (legalLinks() returns {}); render_legal_footer
        // builds the platform /legal/* hrefs from api_base_url. Without it the footer links vanish.
        api_base_url: getApiBase(),
        // The page's canonical public URL so the preview shows the same canonical/OG the published page emits
        // (plans/ON_PAGE_SEO_REQUIREMENTS.md SEO-01; interim published-artifact URL).
        canonical_url: artifactPageUrl({ page_id: page.page_id }),
        // Proof the /sale or /flash-sale context view inline (no custom domain needed).
        price_context: previewContext.value,
        // Which Site this page belongs to -- or, for a page not yet saved, the one it will attach to. The
        // renderer reads the Site for the store's identity, and attachment only happens on save, so without
        // this every page under construction previewed as the platform brand with no social profiles. The
        // server takes the tenant from the PAGE, never from here, so this only names WHICH of the tenant's
        // own Sites to read.
        site_id: builderSiteId.value || undefined,
      },
    });
    // Ignore a stale response that lands after a newer edit.
    if (seq !== previewRenderSeq) return;
    const html = body?.html || "";
    // Warnings travel with the render, so they describe the same bytes the visitor gets. Capture them
    // before the identical-HTML early return below, or a no-op re-render would leave them stale.
    structuredDataWarnings.value = body?.warnings?.structured_data || [];
    pageHealthWarnings.value = body?.warnings?.page_health || [];
    // Clear the error HERE, above the identical-HTML early return — same reason the warnings are
    // captured here. A render that now SUCCEEDS but produces the same bytes would otherwise leave a
    // stale failure on screen: enabling a flash sale fails, setting its end date fixes it, but the
    // standard preview is unchanged (flash pricing only shows in the /flash-sale context), so the
    // banner never went away.
    previewError.value = "";
    if (html === previewHtml.value) return;  // nothing changed: don't reload and lose the scroll position
    capturePreviewScroll();
    previewHtml.value = html;
  } catch (err) {
    if (seq !== previewRenderSeq) return;
    previewError.value = err.message || "Preview render failed.";
  }
}

// The builder is keystroke-reactive but the renderer is a network call, so debounce. The watch key omits
// created_at/updated_at — buildBuilderPageDocument() stamps those on every call and would loop forever.
watch(
  () => {
    const doc = buildBuilderPageDocument();
    if (!doc) return "";
    const { created_at, updated_at, ...stable } = doc;
    // If the chosen preview context got toggled off, fall back to Standard before rendering.
    if (!previewContextOptions.value.some((o) => o.value === previewContext.value)) previewContext.value = "standard";
    return JSON.stringify([stable, builderOffer.value, builderOfferProducts.value, previewContext.value, openFunnelStep.value]);
  },
  () => {
    clearTimeout(previewRenderTimer);
    previewRenderTimer = setTimeout(renderPreview, 400);
  },
  { immediate: true },
);
// The shell's navigation. No vue-router in this app -- App.vue provides this (Orders.vue:385).
const navigateTo = inject("navigateTo", null);

// Whether the shipping element will actually RENDER, asked of the same endpoint the published page asks.
// Checking the config ourselves would be a second implementation of the same question, and the two would
// eventually disagree about which page shows a selector (plans/SHIPPING_ELEMENT.md).
const shippingQuote = ref(null);

async function checkShippingElement() {
  const offerId = builderOffer.value?.offer_id;
  if (!offerId || !sectionVisible("shipping")) { shippingQuote.value = null; return; }
  try {
    shippingQuote.value = await apiRequest("/shipping-quote", { params: { offer: offerId } });
  } catch (err) {
    // Not a blocker: the warning is a nudge, and failing to fetch it must not get in the way of editing.
    shippingQuote.value = null;
  }
}

// WHAT THE BUYER IS NOT BEING TOLD. Setup failures are hidden from the buyer on purpose -- they can do
// nothing about them, and an error where a price should be is worse than no section at all -- so the
// tenant is the only one who can hear about it, and this is the only place they can.
const SHIPPING_SETUP_WARNINGS = {
  no_provider: "you have not connected a shipping carrier yet",
  no_ship_from: "you have not set a ship-from address yet",
  key_unreadable: "your carrier credentials could not be opened",
};

const shippingSectionWarning = computed(() => {
  if (!sectionVisible("shipping")) return "";
  const quote = shippingQuote.value;
  if (!quote) return "";
  if (!quote.ships) {
    return "Shipping options is on, but nothing in this offer ships — buyers will not see it.";
  }
  if (quote.needs === "zones") {
    return "Shipping options is on, but you have no shipping zones yet, so buyers will not see it.";
  }
  if (quote.needs === "setup") {
    const reason = String(quote.rate_error || "").split(":")[0];
    const detail = SHIPPING_SETUP_WARNINGS[reason] || "shipping is not fully set up yet";
    // The consequence, not just the cause: "buyers will not see it" understates what it costs. Nothing
    // is collected for postage on any order placed this way, and nothing else says so.
    return `Shipping options is on, but ${detail}, so buyers will not see it — and every order will `
      + "ship with no shipping collected.";
  }
  return "";
});

// Re-ask when the toggle flips or the offer changes -- the answer depends on both.
watch(() => [sectionVisible("shipping"), builderOffer.value?.offer_id], () => { checkShippingElement(); });

const previewRefundPolicy = computed(() => builderOffer.value?.refund_policy || builderOfferProducts.value[0]?.refund_policy || null);
const emptyStateText = computed(() => {
  if (pages.value.length) return "No landing pages match your search.";
  return pagesLoaded.value ? "No landing pages found. Create a page to get started." : 'Click "Load Pages" to view your landing pages.';
});
// One universal template for every offer type; the offer's CTA drives the on-page experience, not a template swap.
const presetOptions = computed(() => universalBundlePresets);
const selectedTemplateLabel = computed(() => "Universal Bundle");
const selectedPresetLabel = computed(() => presetOptions.value.find((option) => option.value === form.preset)?.label || "None");
// The EDIT builder's preset, surfaced on the Page Settings row. Reads the same list the picker renders
// from, so a preset added there shows up here with no second place to update.
const builderPresetLabel = computed(() => universalBundlePresets.find((option) => option.value === builder.preset)?.label || "");
// Goal step. Options come from composition_rules.json, so adding a goal there surfaces it here — the
// wizard never hardcodes the list (plans/LANDING_PAGE_GOAL_COMPOSITION.md).
const goalOptions = computed(() => supportedGoals());
// What a goal starts the page with, in the tenant's words (element labels, not section keys).
function goalSeedLabels(goal) {
  return packSeeds(goal).map((type) => elementLabel(type));
}
// The section list the composer will produce for this offer_type + goal, shown on Review before the
// builder opens. Governed sections come from the composer; the goal's packs add their seeded content.
const wizardSectionLabels = computed(() => {
  const offerType = deriveOfferType(selectedOffer.value);
  const governed = recommendedSectionKeys(offerType, form.goal, builderHasPhysicalItems.value)
    .map((key) => elementLabel(key));
  return [...governed, ...goalSeedLabels(form.goal)];
});
const siteFilter = ref("");  // "" = all, "__none__" = unattached, else a site_id
// Resolve a catalog id for THIS screen's stores; the composable owns the rules (see Offers.vue, same shape).
function resolveItemProduct(id) {
  return productsById.value.get(id) || servicesById.value.get(id) || null;
}
// The offer a page renders, plus everything in that offer, as searchable text.
function pageOfferSearchText(page) {
  const offer = offers.value.find((entry) => entry.offer_id === page.offer_id);
  if (!offer) return "";
  return [offer.name, offer.slug, searchableItemText(offer, resolveItemProduct)].filter(Boolean).join(" ");
}

// What a page is searchable by. `route.slug` and the template label are derived, so they are function
// fields; the offer join comes in as extraText below.
const PAGE_SEARCH_FIELDS = [
  "name",
  "page_id",
  "offer_id",
  (page) => page?.route?.slug,
  (page) => templateLabel(page),
  "status",
];

const filteredPages = computed(() => filterRows(pages.value, {
  term: search.value,
  fields: PAGE_SEARCH_FIELDS,
  // A page is only findable by its own fields otherwise — not by the OFFER it renders, nor by any product
  // in that offer. Searching "Whey Protein" found nothing here (plans/OFFER_ITEM_VISIBILITY.md).
  extraText: pageOfferSearchText,
  // The Site filter is this screen's own predicate: "__none__" means pages attached to no Site at all,
  // which is a real state and not the same as "no filter".
  where: siteFilter.value
    ? (page) => {
        const site = siteForPage(page);
        return siteFilter.value === "__none__" ? !site : site?.site_id === siteFilter.value;
      }
    : null,
}));
const wizardOffers = computed(() => {
  const term = offerSearch.value.toLowerCase();
  const activeOffers = offers.value.filter((offer) => offer.status !== "archived");
  if (!term) return activeOffers;
  return activeOffers.filter((offer) => [
    offer.name,
    offer.offer_id,
    offer.slug,
    offer.product_intent,
    productSummary(offer),
  ].filter(Boolean).join(" ").toLowerCase().includes(term));
});
const draftPage = computed(() => buildPageDocument());
const builderPageDocument = computed(() => buildBuilderPageDocument());
const isBuilderPublished = computed(() => builder.status === "published");

// The shareable test link for the currently-previewed view. Only a published page has a short_code, so the
// link (and copy affordance) appears only once published (plans/SALES_FUNNELS.md Phase B). The view segment
// tracks the Standard/Sale/Flash-Sale toggle.
const testShareLink = computed(() => {
  if (!isBuilderPublished.value) return "";
  // Prefer the real, navigable store URL (Standard view) on the Site's platform host / custom domain — a page
  // attached to a Site now serves there in both environments (plans/PLATFORM_HOSTNAME_SERVING.md P3).
  if (previewContext.value === "standard") {
    const siteUrl = sitePublicUrl({ page_id: builder.page_id });
    if (siteUrl) return siteUrl;
  }
  const host = getTestPagesHost();  // {stage}-test.juniorbay.com from app_config
  if (!builder.short_code || !host) return "";
  const seg = previewContext.value === "sale" ? "/sale" : previewContext.value === "flash_sale" ? "/flash-sale" : "";
  return `https://${host}/published/${builder.short_code}${seg}`;
});
const testLinkCopied = ref(false);
async function copyTestShareLink() {
  if (!testShareLink.value || !navigator.clipboard?.writeText) return;
  await navigator.clipboard.writeText(testShareLink.value).catch(() => {});
  testLinkCopied.value = true;
  setTimeout(() => { testLinkCopied.value = false; }, 1500);
}

watch(() => form.template, () => {
  if (!presetOptions.value.length) {
    form.preset = "";
    return;
  }
  if (!presetOptions.value.some((option) => option.value === form.preset)) form.preset = presetOptions.value[0].value;
});

function defaultWizardForm() {
  return {
    page_id: localId("page"),
    thank_you_page_id: localId("page"),
    // "offer" = a landing page for one offer (the classic flow); "storefront" = an offer-less homepage that
    // lists other pages in a catalog grid (plans/SITE_OBJECT.md §2.5b).
    pageKind: "offer",
    offer_id: "",
    name: "",
    slug: "",
    template: "universal_bundle",
    preset: "clean-slate",
    // Second composition axis: why the page exists / where its traffic comes from. Presets which capability
    // packs the page starts with (plans/LANDING_PAGE_GOAL_COMPOSITION.md).
    goal: "",
    // The link-in-bio handle, asked on the Social Page path. Lives on the SITE, not the page -- one handle
    // per Site, however many hubs it ever has -- so the wizard only carries it as far as the first save.
    creatorUsername: "",
    storefront: { headline: "", brand: "", nameMode: "", tagline: "", heading: "Shop all", logo_url: "", items: [], autoFill: true, collection_id: "", source: "new", existingCollectionId: "" },
    categoryKey: "",
  };
}

function defaultBuilderForm() {
  return {
    // The tenant's drag order for the free band, as section keys (element instances key by id).
    // Derived from page.sections on load; empty means "use the builder's natural order".
    section_order: [],
    page_id: localId("page"),
    thank_you_page_id: localId("page"),
    offer_id: "",
    offerName: "",
    name: "",
    slug: "",
    template: "universal_bundle",
    preset: "clean-slate",
    // "" = no goal (a page created before the goal axis) — composes from the offer_type base alone.
    goal: "",
    favicon_url: "",
    // Intrinsic dimensions of uploaded page images (rendition-base -> [w, h]) for CLS-free rendering.
    image_dims: {},
    // url -> asset id for images uploaded here, so a baked crop can be re-cropped from the ORIGINAL
    // rather than compounding the previous crop. A pasted URL has none and cannot be cropped.
    image_assets: {},
    // embed url -> tenant-supplied poster image.
    video_posters: {},
    seo_title: "",
    seo_description: "",
    seo_image: "",
    headline: "",
    subheadline: "",
    hero_media_text: "",
    autoplay: false,
    cta_label: "Buy Now",
    // The inline lead form's own heading and sub-line. Empty means "use the product's per-action default",
    // which is what the placeholder shows -- only an edit is stored.
    cta_form_presentation: "inline",
    cta_form_title: "",
    cta_kicker: "",
    // Absent on the document means "the default for this CTA type" -- the number shows, a destination host
    // does not. The builder has to resolve it to a real boolean for the checkbox.
    cta_show_destination: true,
    cta_tone: "contrast",
    cta_form_description: "",
    cta_live_title: "",
    cta_live_label: "",
    countdown: {
      enabled: false,
      mode: "duration",
      display: "line",
      ends_at: 0,
      duration_minutes: 15,
      start_text: "Offer expires in",
      end_text: "Offer expired",
      start_enabled: true,
      end_enabled: true,
      marquee_seconds: 14,   // lower = faster; the renderer clamps to 3..60
      start_icon: "⏰",
      end_icon: "⏰",
      start_color: "#f97316",
      end_color: "#64748b",
      sticky: true,
      persistent: true,
      transparent: false,
      marquee: false,
    },
    // Sale / Flash-Sale views (plans/SALES_FUNNELS.md P1). Dates are epoch seconds; 0 = unset.
    sale: { enabled: false, ends_at: 0 },
    flash_sale: { enabled: false, starts_on: 0, ends_at: 0 },
    // Post-purchase funnel page copy (plans/SALES_FUNNELS.md P3.5). Every text field is a per-page OVERRIDE:
    // blank falls back to the runtime defaults (upsell_pages.DEFAULT_UPSELL_SCAFFOLD / DEFAULT_THANK_YOU), so
    // placeholders in the editor show the default. thank_you -> post_checkout.thank_you_page copy; upsell ->
    // post_checkout.upsell_scaffold. Only the upsell/downsell/carousel copy matters when offer.funnel carries
    // upsells/downsells; the thank-you copy applies to every transaction funnel.
    post_purchase: {
      thank_you: {
        headline: "", headline_icon: "", subheadline: "", message: "",
        enable_celebration: true,
        enable_next_steps: true, next_steps_title: "",
        next_steps: THANK_YOU_DEFAULT_CARDS.map((card) => ({ ...card })),
        enable_footer: false, footer_headline: "", footer_message: "",
        show_home_button: false, home_button_text: "",
        enable_download: false, download_button_text: "", download_url: "",
      },
      upsell: {
        headline: "", subheadline: "", accept_label: "", decline_label: "", price_label: "",
        downsell_headline: "", downsell_note: "",
        countdown_enabled: true, countdown_minutes: 1, savings_badge: true,
        carousel_headline: "", carousel_subheadline: "", carousel_add_label: "",
        carousel_dismiss_label: "", carousel_proceed_label: "", downsell_carousel_headline: "",
      },
    },
    trust_badges: {
      enabled: true,
      // A wrapping pill row, or one claim per line. Vertical earns its place on a page whose whole argument
      // IS the claims -- licensed, answers at 3am, covers your county (author, 2026-09-16).
      orientation: "horizontal",
      badges: [
        { enabled: true, emoji: "🚀", label: "Fast Checkout" },
        { enabled: true, emoji: "✅", label: "Satisfaction Guarantee" },
        { enabled: true, emoji: "🇺🇸", label: "Ships from USA" },
      ],
    },
    refund_policy: {
      enabled: true,
    },
    // Which offer-less shape this page is -- "" for an ordinary offer page. Set from the page's own sections
    // when one is loaded (offerlessComposition), and it is what makes builderOfferType / builderIntent
    // answer correctly for a storefront, a category page or a store profile.
    offerless: "",
    // The three OFFER-LESS sections, previously writable only by the create wizard, which is why editing one
    // of these pages had to reopen the wizard and why they could never be given body content
    // (plans/OFFERLESS_PAGES_IN_BUILDER.md P2). Field names match the sections the wizard already writes, so
    // a page created before this loads and saves unchanged.
    brand_hero: {
      headline: "",
      tagline: "",
      logo_url: "",
    },
    // The grid holds NO inline items: the Collection it references is the source of truth, and the publisher
    // resolves it against the Site route map at publish (resolve_category_grids). The builder therefore edits
    // only the heading and never the membership -- that stays on the wizard/Collections screen.
    catalog_grid: {
      collection_id: "",
      heading: "",
      // "" means "whatever the Collection says" -- the section only overrides when it has an opinion,
      // which is the same precedence resolve_category_grids applies at publish.
      layout: "",
      // Which page_ribbon presentation an editorial entry wears -- the element's own setting, by its own
      // name. One for the whole grid rather than per entry: a list that changes shape row by row stops
      // reading as a list.
      entry_presentation: "",
      // page_id -> the tenant's pitch for that entry. Keyed by PAGE because that is what they picked.
      entry_copy: {},
      // Editorial-only extras, same keying. Pre-filled from the product behind each entry the first time
      // its boxes are opened (seedRoundupEntryCopy), and the renderer applies the same ladder again for an
      // entry added to the Collection since -- so neither surface can show the tenant something the other
      // would not publish.
      entry_eyebrow: {},
      entry_headline: {},
      entry_ribbon_headline: {},
      entry_support: {},
      entry_cta: {},
    },
    seller_profile: {
      heading: "",
    },
    // The destination selector. It stores only its WORDING: destinations and rates arrive at runtime from
    // /shipping-quote, because a rate baked into a published page starts rotting immediately and the server
    // validator refuses a section carrying one (plans/SHIPPING_ELEMENT.md).
    shipping: {
      enabled: true,
      heading: "Shipping",
      prompt: "Where should we ship your order?",
    },
    // Socialite hero overlays (plans/SOCIALITE_PARITY.md).
    avatar_url: "",
    avatar_placement: "overlay",
    show_identity: false,
    tagline: "",
    brand_overlay: false,
    brand_position: "top-right",
    brand_dot_pulse: false,
    brand_label_text: "",
    // Advanced Color Settings (plans/ADVANCED_COLOR_SETTINGS.md): per-token overrides on top of the preset
    // (compact map, keyed by theme token -> hex). Empty = pure preset. Persisted as page.theme.tokens.
    advanced_appearance: false,
    theme_tokens: {},
    // Per-page font override (plans/FONT_SERVICE.md): role -> family, persisted as page.theme.fonts and
    // beating both the preset and the tenant default. Empty = whatever the preset proposes.
    theme_fonts: {},
    // Per-ASSET alt text (page.image_alts), keyed by the stored image URL. The server normalises each key
    // to its rendition base, so one description covers every size of the same upload.
    image_alts: {},
    // Page Composer overrides: the tenant's deviations from the offer_type section defaults (compact map,
    // keyed by section key -> { enabled }). Empty = pure offer_type defaults.
    composition: {
      overrides: {},
    },
    elements: [],
    google_tag_id: "",
    pixel_id: "",
    status: "draft",
    published_at: null,
    short_code: "",
    created_at: 0,
    revision: 1,
  };
}

function resetWizard() {
  Object.assign(form, defaultWizardForm());
  wizardStep.value = 1;
  wizardError.value = "";
  offerSearch.value = "";
  editingOfferlessOriginal.value = null;
  sitePhase.value = false;
  selectedSiteId.value = "";
  pendingSiteAttach.value = "";
  siteStepError.value = "";
  siteCreateOpen.value = false;
  newSiteName.value = "";
  newSiteSubdomain.value = "";
  siteAvailable.value = false;
  siteNormalized.value = "";
}

// Load on first search-box focus so filtering works without clicking Load Pages first (mirrors Products).
function ensurePagesLoaded() {
  if (!pagesLoaded.value && !loading.value) loadPages();
}

// Auto-load the pages list on mount so it's fresh immediately — and, since this view is keyed on the
// environment, it reloads on an env switch (Vue remounts → this re-runs). Mirrors Products.
// The tenant's Configuration → Page Defaults, used to seed a page's funnel copy (SALES_FUNNELS.md P3.5). Loaded
// once so new pages inherit the tenant's preferred wording instead of the platform defaults.
const tenantPageDefaults = ref({});
async function loadTenantPageDefaults() {
  try {
    const body = await apiRequest("/config");
    tenantPageDefaults.value = (body.config || {}).page_defaults || {};
  } catch {
    tenantPageDefaults.value = {};
  }
}
onMounted(() => { ensurePagesLoaded(); loadTenantPageDefaults(); loadTenantFonts(); loadShippingConfig(); });

async function loadPages() {
  loading.value = true;
  error.value = "";
  message.value = "";
  try {
    const catalogPromise = ensureCatalogLoaded().catch((err) => {
      message.value = err.message || "Catalog context could not be loaded. Landing pages will show without offer details.";
    });
    sitesStore.load().catch(() => {});  // resolve each page's owning Site (fresh per env; non-blocking)
    const pagesPromise = apiRequest("/pages");
    const body = await pagesPromise;
    pages.value = Array.isArray(body.pages) ? body.pages : [];
    pagesLoaded.value = true;
    // No "N landing pages loaded." banner — the list itself is the feedback, and the blue box was pure
    // chrome above the builder. Action confirmations (saved/attached/published) still set `message`.
    catalogPromise.catch(() => {});
  } catch (err) {
    error.value = err.message || "Failed to load landing pages.";
  } finally {
    loading.value = false;
  }
}

async function ensureCatalogLoaded() {
  await Promise.all([ensureProductsLoaded(), ensureServicesLoaded(), ensureOffersLoaded()]);
}

async function ensureOffersLoaded() {
  if (offers.value.length || offersLoading.value) return;
  offersLoading.value = true;
  try {
    const body = await apiRequest("/offers");
    offers.value = Array.isArray(body.offers) ? body.offers : [];
  } finally {
    offersLoading.value = false;
  }
}

async function ensureProductsLoaded() {
  if (products.value.length || productsLoading.value) return;
  productsLoading.value = true;
  try {
    const body = await apiRequest("/products");
    products.value = Array.isArray(body.products) ? body.products : [];
  } finally {
    productsLoading.value = false;
  }
}

async function ensureServicesLoaded() {
  if (services.value.length || servicesLoading.value) return;
  servicesLoading.value = true;
  try {
    const body = await apiRequest("/services");
    services.value = Array.isArray(body.services) ? body.services : [];
  } finally {
    servicesLoading.value = false;
  }
}

async function openWizard() {
  resetWizard();
  sitePhase.value = true;  // choose a Site before choosing a page type
  wizardOpen.value = true;
  try {
    await Promise.all([ensureCatalogLoaded(), sitesStore.ensureLoaded(), profileStore.ensureLoaded(), collectionsStore.ensureLoaded()]);
  } catch (err) {
    wizardError.value = err.message || "Failed to load offers.";
  }
  // Preselect the only Site so the common single-Site case is one click; force inline create when there are none.
  if (!sitesStore.sites.length) {
    siteCreateOpen.value = true;
    seedInlineSiteFields();
  } else if (sitesStore.sites.length === 1) {
    selectedSiteId.value = sitesStore.sites[0].site_id;
  }
}

function seedInlineSiteFields() {
  // Seed the Site name from the business profile; StoreAddressField derives + checks the address from it.
  if (!newSiteName.value) newSiteName.value = profileStore.business?.name || "";
}

function selectExistingSite(siteId) {
  selectedSiteId.value = siteId;
  siteCreateOpen.value = false;
  siteStepError.value = "";
}

function openInlineSiteCreate() {
  siteCreateOpen.value = true;
  selectedSiteId.value = "";
  seedInlineSiteFields();
}

// Coupon element: pick an existing coupon or make one here, the same two ways a Site can be created
// (Sites screen, or this builder). Values are COPIED onto the section rather than referenced, so a
// published page keeps the coupon it was published with even if the coupon is edited afterwards.
const couponCreateFor = ref("");
const couponError = ref("");
// Every field buildCouponDocument reads WITHOUT a fallback has to be here. `duration` was missing on
// the first pass and the API refused the coupon with "discount.duration must be a non-empty string"
// -- the two places have to agree, and nothing but a test forces them to.
const newCoupon = reactive({
  code: "", discount_type: "percent", value: 10, duration: "once", expires_on: "",
});

// Lazily, like the page list: a tenant who never touches a coupon element never pays for the request.
async function ensureCouponsLoaded() {
  if (couponsStore.loaded || couponsStore.loading) return;
  try {
    await couponsStore.load({ status: "usable" });
  } catch {
    couponError.value = "Could not load your coupons.";
  }
}

function couponValueText(coupon) {
  const discount = coupon?.discount || {};
  if (discount.type === "percent") return `${Number(discount.value || 0)}% OFF`;
  const amount = Number(discount.value || 0) / 100;
  return `$${amount.toFixed(amount % 1 ? 2 : 0)} OFF`;
}

// A lead offer has no checkout of its own, so its ticket needs somewhere to point. Uses offerIntent --
// the single answer to "is this offer lead-gen?" -- rather than reading product_intent directly, which is
// the divergence that once gave a page a lead-gen CTA and transactional sections at the same time.
const couponNeedsDestination = computed(() => offerIntent(selectedOffer.value) === "lead_gen");

function fillCouponElement(element, coupon) {
  element.coupon_id = coupon.coupon_id;
  element.code = coupon.code || "";
  element.expires_at = coupon.restrictions?.expires_at ?? null;
  // Only fill the value when the tenant has not written their own -- their words outrank ours.
  if (!element.value_text) element.value_text = couponValueText(coupon);
}

function applyCouponToElement(element, couponId) {
  couponError.value = "";
  if (couponId === "__new__") {
    couponCreateFor.value = element.id;
    if (!newCoupon.code) newCoupon.code = "";
    return;
  }
  couponCreateFor.value = "";
  const coupon = couponsStore.coupons.find((c) => c.coupon_id === couponId);
  if (!coupon) {
    element.coupon_id = "";
    return;
  }
  fillCouponElement(element, coupon);
}

async function createInlineCoupon(element) {
  couponError.value = "";
  try {
    const coupon = await couponsStore.saveCoupon({ ...newCoupon });
    fillCouponElement(element, coupon);
    couponCreateFor.value = "";
    newCoupon.code = "";
  } catch (err) {
    couponError.value = err.message || "Could not create the coupon.";
  }
}

async function createInlineSite() {
  siteStepError.value = "";
  creatingSite.value = true;
  try {
    const business = { ...(profileStore.business || {}), name: newSiteName.value || profileStore.business?.name };
    const site = await sitesStore.createDefault([], business, siteNormalized.value || newSiteSubdomain.value);
    selectedSiteId.value = site.site_id;
    siteCreateOpen.value = false;
  } catch (err) {
    siteStepError.value = err.message || "Failed to create the Site.";
  } finally {
    creatingSite.value = false;
  }
}

function leaveSiteStep() {
  if (!selectedSiteId.value) {
    siteStepError.value = "Choose a Site (or create one) to continue.";
    return;
  }
  sitePhase.value = false;
  wizardStep.value = 1;
}

function backFromStep() {
  if (isEditingOfferless.value) return closeWizard();
  if (wizardStep.value === 1) {
    sitePhase.value = true;  // back to the Site picker
    return;
  }
  wizardStep.value--;
}

function closeWizard() {
  wizardOpen.value = false;
}

function backToList() {
  builderOpen.value = false;
  builderExistingPageId.value = "";
  builderOriginalPage.value = null;
  builderFormHidden.value = false;
}

function selectOffer(offer) {
  form.offer_id = offer.offer_id;
  const baseName = offer.name || "Landing Page";
  form.name = `${baseName} Landing Page`;
  form.slug = slugify(offer.slug || baseName);
  form.template = "universal_bundle";
  form.preset = "clean-slate";
}

function nextWizardStep() {
  wizardError.value = "";
  // Offer-less kinds: pick kind -> goal -> configure + create. The goal step is SHARED markup with the
  // offer path (plans/OFFERLESS_PAGES_IN_BUILDER.md P3) -- it is the only thing standing between a
  // storefront and 150 words of indexable content, since `search_seo` and `paid_ads` are what seed a
  // content block and an FAQ. Asked on CREATE only; editing one of these jumps straight to the details,
  // and the goal stays changeable in the builder's Page Settings.
  if (form.pageKind !== "offer") {
    if (wizardStep.value === 1) {
      wizardStep.value = 2;
      return;
    }
    if (wizardStep.value === 2 && !form.goal) {
      wizardError.value = "Choose a goal before continuing.";
      return;
    }
    wizardStep.value = 3;
    return;
  }
  if (wizardStep.value === 1 && !selectedOffer.value) {
    wizardError.value = "Choose an offer before continuing.";
    return;
  }
  if (wizardStep.value === 1 && selectedOfferIsSocialPage.value) {
    // Skip the goal step entirely rather than showing it pre-answered: an option nobody should change is
    // a question that should not be asked. Where link-in-bio serving is configured, that slot asks for the
    // handle instead -- a question only this page shape has, at the only moment the tenant is thinking about it.
    form.goal = "minimal";
    wizardStep.value = wizardAsksUsername.value ? 2 : 3;
    return;
  }
  if (wizardStep.value === 2 && wizardAsksUsername.value) {
    if (!creatorNameAvailable.value) {
      wizardError.value = creatorNameNormalized.value
        ? "That username is not available. Pick another."
        : "Choose a username for your link-in-bio address.";
      return;
    }
    form.creatorUsername = creatorNameNormalized.value;
    wizardStep.value = 3;
    return;
  }
  if (wizardStep.value === 2 && !form.goal) {
    wizardError.value = "Choose a goal before continuing.";
    return;
  }
  wizardStep.value += 1;
}

// The Site picker is a prepended step 1; the numbered build steps shift to 2..N+1 for display only
// (internal wizardStep stays 1..N so the existing step logic is untouched).
// A skipped step must not leave a hole in the count: without this a Social Page read "Step 2 of 5" and
// then "Step 4 of 5", which looks like the wizard lost one.
const wizardSkipsGoal = computed(() => form.pageKind === "offer" && selectedOfferIsSocialPage.value);
// A Social Page is asked for a username INSTEAD of a goal, as soon as the environment HAS an apex -- not
// only once it serves. Handles have to be claimable before the domain goes live, or every tenant created in
// the meantime gets one auto-derived from their store label, which is the thing the field exists to avoid.
// Whether the URL resolves yet is a different question, answered by creatorServing where it matters: which
// address the page advertises as its own.
const wizardAsksUsername = computed(() => wizardSkipsGoal.value && !!sitesStore.creatorDomain);
// Seed the handle from the Site's own name, the way the store address is seeded from it.
const creatorUsernameSeed = computed(() =>
  sitesStore.sites.find((s) => s.site_id === selectedSiteId.value)?.name || "");
// Whether the rail is one step SHORTER than the offer path, which is a different question from whether the
// goal step is skipped -- a Social Page that is asked for a username SUBSTITUTES that step rather than
// dropping it, so the count is unchanged. One predicate, read by all three of the rail's calculations,
// because they have to agree and nothing else forces them to.
const wizardDropsAStep = computed(() => wizardSkipsGoal.value && !wizardAsksUsername.value);
// Labels for the shared step rail. Built rather than constant because this wizard has FOUR possible paths:
// an offer page runs Site > Type > Goal > Configure > Review, a Social Page swaps Goal for Username (or
// drops it where link-in-bio serving is not configured), and an offer-less page finishes at Details.
//
// The length is correct BY CONSTRUCTION -- the labels are pushed for the path actually being walked, so
// there is no separate total to keep in step. The first version was four labels sliced to length, which
// silently showed a four-step rail on the five-step offer path; a rail that lies about how much is left is
// worse than the dots it replaced. (A `displayTotal` computed and a `wizardStepCountMatchesLabels()` used
// to guard that. Both are gone -- the first was dead code the linter found, the second had already been
// deleted while this comment went on citing it.)
const wizardStepLabels = computed(() => {
  // An offer-less page is asked for a goal too (P3), so its rail is four steps, not three. On the EDIT
  // path the wizard opens straight at Details, so the rail is never shown mid-flow there.
  if (form.pageKind !== "offer") return ["Site", "Type", "Goal", "Details"];
  const labels = ["Site", "Type"];
  if (wizardAsksUsername.value) labels.push("Username");
  else if (!wizardSkipsGoal.value) labels.push("Goal");
  return [...labels, "Configure", "Review"];
});
const displayStep = computed(() => {
  if (sitePhase.value) return 1;
  const step = wizardStep.value + 1;
  return wizardDropsAStep.value && wizardStep.value > 2 ? step - 1 : step;
});

// Distinct product categories the tenant actually uses (so a category page's key matches denormalized
// landing pages). Keys stay normalized; labels are humanized for display.
const storefrontCategories = computed(() => {
  const seen = new Map();
  for (const p of products.value || []) {
    const key = String(p?.product_category || "").trim();
    if (key && !seen.has(key)) seen.set(key, categoryLabel(key));
  }
  return [...seen.entries()].map(([key, label]) => ({ key, label })).sort((a, b) => a.label.localeCompare(b.label));
});

function categoryLabel(key) {
  return String(key || "").replace(/[_-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function selectCategoryKind() {
  form.pageKind = "category";
  ensureProductsLoaded();  // populate the category picker
}

// Pages that can appear in a storefront grid: an offer-backed page (has an offer_id) with a slug to link to.
// Storefront pages themselves (no offer) are excluded — a grid links to sellable pages, not to other grids.
// page_id -> owning Site {site_id, name}, from the Sites' route maps (a page belongs to at most one Site).
const siteByPageId = computed(() => {
  const map = {};
  for (const s of sitesStore.sites) {
    for (const entry of Object.values(s.pages || {})) {
      if (entry && entry.page_id) map[entry.page_id] = { site_id: s.site_id, name: s.name || s.site_id };
    }
  }
  return map;
});
function siteForPage(page) {
  return siteByPageId.value[page?.page_id] || null;
}
// The Site the page being built belongs to, for preview identity. Attached wins; a page that has not been
// saved yet is not attached to anything, so the wizard's choice stands in. A tenant with exactly one Site
// gets it without having chosen -- reopening an older page has neither of the first two, and guessing wrong
// is impossible when there is only one to guess.
// The profiles this page's social_links section will actually render. Read from the SAME Site the preview
// resolves, so the editor and the preview cannot disagree about whether there is anything to show.
const builderSiteProfiles = computed(() => {
  const site = sitesStore.sites.find((s) => s.site_id === builderSiteId.value);
  return ((site?.organization || {}).same_as || []).filter((entry) => (entry?.url || "").trim());
});
// A link page whose Site is only a PROMISE. The preview reads the Site the page will attach to, which is the
// right thing to render and the wrong thing to leave unexplained: the published artifact reads attachment,
// which this page does not have yet. Scoped to lead_social because it is the only shape where the Site is not
// the identity around the content but the content itself -- every other page still says something on its own.
// Silent once the page lists its OWN links: then the preview and the published page agree, and there is
// nothing left to warn about.
const previewNeedsSite = computed(() =>
  builderOfferType.value === "lead_social"
  && !siteByPageId.value[builder.page_id]
  // ...and not while an attach is already pending from the wizard's step 1. The tenant answered this
  // question before the builder opened; until the first save there is no page to attach and nothing they
  // could do about it, so the notice had no action behind it -- it just taught them to distrust the panel.
  && !pendingSiteAttach.value
  && !!builderSiteId.value
  && !builder.elements.some((el) => el.type === "social_links" && (el.items || []).some((i) => (i.url || "").trim())));
// Per-link clicks for the page in the builder, keyed by URL (plans/SOCIAL_MEDIA_PAGES.md §11). Fetched
// lazily when a link page is opened rather than attached to the listing: it is one query per page, so the
// listing would pay for it on every row while only a link hub has anything to show. The server resolves ids
// to URLs -- the id is a hash we own, and the dashboard should never have to reproduce it to read its own
// numbers.
const linkClicks = ref({});
// Per-source arrivals joined to the money they produced (plans/ATTENTION_PRIMITIVE.md §8). Comes from the
// SAME single-page read as the link clicks rather than a second request: the server already resolves both,
// and a separate call would double the cost of opening the builder to show two panels of the same page.
const pageAttribution = ref([]);
async function loadPageNumbers(pageId) {
  linkClicks.value = {};
  pageAttribution.value = [];
  if (!pageId) return;
  try {
    const body = await apiRequest(`/pages/${encodeURIComponent(pageId)}`);
    linkClicks.value = body?.page?.link_clicks || {};
    pageAttribution.value = body?.page?.attribution || [];
  } catch (err) {
    // Numbers are decoration on a builder. Never let them stop a tenant editing the page.
    linkClicks.value = {};
    pageAttribution.value = [];
  }
}
function linkClicksFor(url) {
  const key = (url || "").trim();
  return key && Object.prototype.hasOwnProperty.call(linkClicks.value, key) ? linkClicks.value[key] : null;
}
const builderSiteName = computed(() =>
  sitesStore.sites.find((s) => s.site_id === builderSiteId.value)?.name || "");
// Mirrors the renderer's §7 boundary (linkable_on_platform_host): on the tenant's OWN domain any destination
// may be linked because the reputation at stake is theirs; on shared platform infrastructure only allowlisted
// profile hosts become anchors. Said in the editor so a creator learns it while typing the link, not by
// finding a dead tile on a published page.
const builderSiteHasCustomDomain = computed(() => {
  const hosting = sitesStore.sites.find((s) => s.site_id === builderSiteId.value)?.hosting || {};
  return hosting.type === "custom" && !!(hosting.verification || {}).verified;
});
const builderSiteId = computed(() => {
  const attached = siteByPageId.value[builder.page_id];
  if (attached) return attached.site_id;
  if (pendingSiteAttach.value) return pendingSiteAttach.value;
  return sitesStore.sites.length === 1 ? sitesStore.sites[0].site_id : "";
});
function siteNameForPage(page) {
  return siteForPage(page)?.name || "";
}
// The page's real public URL when it's on a Site with a VERIFIED custom domain: https://domain/slug (homepage
// at "/"). Only a Site with a VERIFIED custom domain qualifies, and custom domains are LIVE-MODE only, so
// this never shows a dead URL. (Said "verified (prod) Sites": prod is the deployment, and a sandbox
// deployment serves live-mode Sites with verified domains too.)
function sitePublicUrl(page) {
  for (const s of sitesStore.sites) {
    const hosting = s.hosting || {};
    // The Site's navigable host: a verified custom domain if connected, else its free platform host
    // ({label}.jbay.uk / .jbay.be), which now serves in BOTH environments (platform-hostname serving).
    const host = (hosting.custom_domain && hosting.verification?.verified) ? hosting.custom_domain : hosting.platform_hostname;
    if (!host) continue;
    for (const [slug, entry] of Object.entries(s.pages || {})) {
      if (entry?.page_id !== page.page_id) continue;
      // A RESERVED FUNNEL SLUG IS NOT THE PAGE'S ADDRESS. /upsell and /thank-you carry the base sales
      // page's id because their synthetic artifacts derive from it, not because the page lives there —
      // the Workout Bundle lives at /dietary-supplement-bundle and /thank-you is a step in its funnel.
      // This took whichever route matched first, so once a page owned funnel slugs as well as its own
      // the card advertised its public URL as …/thank-you, then …/upsell (author, 2026-10-02/03).
      // `site_page_slug` already skips these server-side; this is the same rule, client-side.
      if (entry?.funnel_role) continue;
      // A LINK HUB's public URL is its creator URL, and it is the username rather than the page's own slug:
      // jbay.page/maria IS the page. Shown only once the server says this environment serves them, so a
      // tenant is never handed a URL that does not resolve. The hub stays reachable on the Site's host too —
      // this is which of the two to show, and matches the canonical the published artifact carries.
      if (entry?.composition === "lead_social" && sitesStore.creatorServing) {
        const username = String(hosting.platform_hostname || "").split(".")[0];
        if (username) return `https://${sitesStore.creatorDomain}/${username}`;
      }
      return `https://${host}${slug === "/" ? "/" : slug}`;
    }
  }
  return "";
}
// The store URL a not-yet-published, Site-attached page WILL serve at once published — surfaced as a muted "will
// publish to" hint so the tenant sees its real {site}.jbay.uk/slug home instead of only the preview-artifact URL.
// "" for published pages (their live URL is already the main line) and for unattached drafts (no Site home yet).
// Not made actionable (Copy/Preview stay on the working render) because this URL 404s until the page is published.
function pendingSiteUrl(page) {
  if (!page || page.status === "published") return "";
  return sitePublicUrl(page);
}
// Slug shown on the metrics row, capped so a long slug can't blow out the card (full value on hover via title).
// THE SITE'S ROUTE MAP IS THE ADDRESS. `page.route.slug` is an internal seed: the Site decides where a
// page actually answers, and the two diverge the moment a page is attached at anything else -- re-attached
// at a tidier slug, moved, or placed at "/" as the homepage. Reading the seed printed a path no visitor
// could reach, directly under the card's own (correct) URL, which read the route map. A tenant who fixed
// the offer slug and re-attached saw the stale one here and reasonably concluded nothing had worked
// (reported 2026-11-05).
//
// The seed still answers for a page with no Site, where there is no route map to ask and it is the only
// thing resembling an address.
function displaySlug(page) {
  const slug = `/${sitePageSlug(page) || page.route?.slug || ""}`;
  return slug.length > 32 ? `${slug.slice(0, 31)}…` : slug;
}

// The slug this page answers on within its Site, by the same rules `sitePublicUrl` follows: a reserved
// funnel slug is a step in someone else's funnel, not this page's address.
function sitePageSlug(page) {
  for (const s of sitesStore.sites) {
    for (const [slug, entry] of Object.entries(s.pages || {})) {
      if (entry?.page_id === page?.page_id && !entry?.funnel_role) return slug.replace(/^\//, "");
    }
  }
  return "";
}

// The Site this storefront belongs to (editing) or is being attached to (creating, once chosen). Its route map
// is the source of truth for which products can appear in the grid + at what slug.
const storefrontSite = computed(() => {
  if (selectedSite.value) return selectedSite.value;  // full Site chosen in the attach phase (create flow)
  // Editing: resolve the FULL Site that owns this storefront page (siteByPageId only holds {site_id, name}).
  const siteId = form.page_id ? siteByPageId.value[form.page_id]?.site_id : "";
  return siteId ? sitesStore.sites.find((s) => s.site_id === siteId) || null : null;
});
// link_cards mirrors the renderer's rule exactly: html.py treats a page as "on a custom domain" only when
// _RENDER_STATE.home_url is set, and that happens only for a VERIFIED custom domain. Anything looser here
// would promise the tenant clickable links the published page then refuses to render.
const onCustomDomainForLinks = computed(() => {
  const hosting = storefrontSite.value?.hosting || {};
  return Boolean(hosting.custom_domain && hosting.verification?.verified);
});
const hostingSuffixHint = computed(() => sitesStore.hostingDomain || "jbay.uk");

const siteSlugByPageId = computed(() => {
  const m = new Map();
  for (const [slug, entry] of Object.entries(storefrontSite.value?.pages || {})) {
    if (entry?.page_id) m.set(entry.page_id, slug);
  }
  return m;
});
// Only pages attached to THIS Site can appear in the grid — the published grid links to Site slugs, so an
// off-Site page would dead-end (the publisher drops it). Until a Site is chosen (create flow) we can't filter,
// so show all offer pages; the backend still resolves against the Site at publish.
const storefrontCandidatePages = computed(() => {
  const all = (pages.value || []).filter((p) => p && p.offer_id && (p.route?.slug || p.name));
  const site = storefrontSite.value;
  if (!site) return all;
  return all.filter((p) => siteSlugByPageId.value.has(p.page_id));
});

// Existing collections on the storefront's Site — so a new storefront page can EMBED one that already exists
// (reuse) instead of always minting its own (plans/SITE_COLLECTIONS.md — collections are reusable playlists).
const siteCollections = computed(() => {
  const siteId = storefrontSite.value?.site_id || selectedSiteId.value;
  return siteId ? collectionsStore.forSite(siteId) : [];
});
function collectionRuleLabel(c) {
  if (c.rule === "all") return "all products";
  if (c.rule === "category") return `category: ${categoryLabel(c.category || "—")}`;
  return `${(c.members || []).length} pages`;
}
// How many published/draft pages embed a given collection — so editing a SHARED collection routes through the
// reference (don't silently mutate a collection other pages depend on).
function collectionUsageCount(collectionId) {
  if (!collectionId) return 0;
  let n = 0;
  for (const p of pages.value || []) {
    if ((p.sections || []).some((s) => s && s.type === "catalog_grid" && s.collection_id === collectionId)) n += 1;
  }
  return n;
}

const creatingStorefront = ref(false);
// When set, the offer-less wizard is EDITING this existing page (merge into it) rather than creating a new one.
const editingOfferlessOriginal = ref(null);
const isEditingOfferless = computed(() => !!editingOfferlessOriginal.value);

// Build the final offer-less page doc: a fresh draft when creating, or the original page merged with the
// edited fields (preserving id / status / created_at / theme / analytics / etc.) when editing.
function finalizeOfferlessDoc(sections, { name, slug, title }) {
  const now = Math.floor(Date.now() / 1000);
  const base = editingOfferlessOriginal.value || {
    schema_version: "2026-05-29",
    document_type: "page",
    tenant_id: getTenantId(),
    page_id: form.page_id,
    status: "draft",
    published_at: null,
    theme: { template: "universal_bundle", preset: form.preset || "clean-slate" },
    created_at: now,
    revision: 0,
  };
  return cleanObject({
    ...base,
    name,
    route: { ...(base.route || {}), slug: slugify(slug || name) },
    seo: { ...(base.seo || {}), title },
    // The goal is the page's second composition axis and it governs what the page STARTS with, so an
    // offer-less page has to carry it like any other (P3). Preserved from the stored page when editing --
    // the goal is changed in the builder now, and the edit path skips the goal step, so overwriting it
    // from `form.goal` here would silently reset it to whatever the wizard last held.
    goal: (isEditingOfferless.value ? base.goal : form.goal) || undefined,
    sections,
    revision: (base.revision || 0) + 1,
    created_at: base.created_at || now,
    updated_at: now,
  });
}

function isStorefrontPage(page) {
  // Offer-less pages (storefront / category / profile) can't hydrate the offer-builder — guard them out.
  if (!page) return false;
  if (!page.offer_id) return true;
  return (page.sections || []).some((s) => s && (s.type === "catalog_grid" || s.type === "seller_profile" || s.type === "brand_hero"));
}

// Storefront headline source: an existing business brand (dropdown) OR a typed custom store name (textbox) —
// mutually exclusive. With no brands set up, it's always the custom name; when brands exist the tenant chooses.
//
// Scoped to the SITE this page is being created on (plans/SITE_AS_BUSINESS_IDENTITY.md P3b). This is the
// surface where scoping actually matters: the brand picked here becomes the headline on a page that belongs
// to one business, so offering another business's brands here is how a Quill storefront comes to be
// headlined "Poliaxis Nutrition". The builder knows its Site — it is the Site step — so there is nothing to
// guess.
//
// NO account-level fallback any more (plans/SITE_AS_BUSINESS_IDENTITY.md §P4, 2026-11-04). It existed so a
// tenant mid-migration did not meet an empty dropdown; the audit then measured ZERO profiles carrying a
// brand in dev AND prod, so it was reading a field nobody had. A brand now comes from the site that owns
// it or from the "+ New brand" control beside this one, which writes it there.
const storeBrands = computed(() => siteBrands(selectedSite.value));

// The brands a page may be headed by: EXACTLY the ones its Site's business owns (author, 2026-11-03).
// Not a union, and not the tenant's list: a page belongs to one business, and offering another's brands
// here is the whole bug this plan exists to close. The account-level fallback that used to stand in is
// gone (§P4, 2026-11-04) — the audit measured zero profiles carrying a brand in dev and prod, so it was
// reading a field nobody had.
const selectedSiteBrands = computed(() => storeBrands.value);
const newSiteBrand = ref("");
const addingBrand = ref(false);
const brandError = ref("");
const brandCreateOpen = ref(false);

async function addSiteBrand() {
  const name = newSiteBrand.value;
  if (!name || !selectedSite.value) return null;
  addingBrand.value = true;
  brandError.value = "";
  try {
    // Written to the SITE, not to the page: a brand is a fact about the business, and the page only picks
    // one. The same store action the Sites screen uses, so there is one writer.
    await sitesStore.addBrand(selectedSite.value.site_id, name);
    newSiteBrand.value = "";
    return name;
  } catch (err) {
    brandError.value = err.message || "We could not add that brand.";
    return null;
  } finally {
    addingBrand.value = false;
  }
}

async function addSiteBrandAndSelect() {
  const added = await addSiteBrand();
  if (!added) return;
  builder.brand_label_text = added;
  brandCreateOpen.value = false;
}
// Effective mode: honor an explicit choice, else default to "brand" when brands exist, "custom" otherwise.
const storefrontNameMode = computed(() => form.storefront.nameMode || (storeBrands.value.length ? "brand" : "custom"));
// The selected brand, defaulting to the first one so the dropdown is never blank.
const storefrontBrand = computed({
  get: () => form.storefront.brand || storeBrands.value[0] || "",
  set: (v) => { form.storefront.brand = v; },
});
// The resolved store name for the brand_hero headline + <title>.
const storefrontName = computed(() => (storefrontNameMode.value === "brand" ? storefrontBrand.value : form.storefront.headline));
function setStorefrontNameMode(mode) {
  form.storefront.nameMode = mode;
}

// Auto-fill the internal page name from the store name so tenants don't have to name it twice. We only overwrite
// while form.name is still empty or matches the previous auto-value — the moment the user types their own name we
// stop touching it. Storefront/category only (offer pages name themselves from the offer).
const lastAutoPageName = ref("");
watch(storefrontName, (name) => {
  if (form.pageKind !== "storefront") return;
  const suggested = (name || "").trim() ? `${name.trim()} homepage` : "";
  if (!form.name || form.name === lastAutoPageName.value) {
    form.name = suggested;
    lastAutoPageName.value = suggested;
  }
});

// Soft, non-blocking notice when another of the tenant's storefronts already uses this store name. There's no
// hard uniqueness on the display name (two Sites can legitimately differ by address, not name), so we only warn.
const dupNameDismissed = ref("");
const duplicateStoreName = computed(() => {
  if (form.pageKind !== "storefront") return "";
  const name = (storefrontName.value || "").trim().toLowerCase();
  if (!name) return "";
  const clash = (pages.value || []).some((p) => {
    if (p.page_id === form.page_id || !isStorefrontPage(p)) return false;
    const bh = (p.sections || []).find((s) => s && s.type === "brand_hero");
    return String(bh?.headline || "").trim().toLowerCase() === name;
  });
  return clash ? storefrontName.value : "";
});
const showDupNameWarning = computed(() => !!duplicateStoreName.value && duplicateStoreName.value !== dupNameDismissed.value);

// Storefront logo upload — reuses the shared uploadImage() service (same as builder/sub-item images).
const storefrontLogoUploading = ref(false);
const storefrontLogoError = ref("");
// The builder's own logo picker for a storefront's brand_hero. Separate refs from the wizard's rather than
// shared: the two surfaces are never open at once today, but a shared "uploading" flag between two editors
// is the kind of coupling that only shows up as a stuck spinner.
const builderLogoUploading = ref(false);
const builderLogoError = ref("");

async function onBuilderLogoPicked(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (!file) return;
  builderLogoError.value = "";
  builderLogoUploading.value = true;
  try {
    builder.brand_hero.logo_url = await uploadPageImage(file);
  } catch (err) {
    builderLogoError.value = err.message || "Logo upload failed.";
  } finally {
    builderLogoUploading.value = false;
  }
}

async function onStorefrontLogoPicked(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (!file) return;
  storefrontLogoError.value = "";
  storefrontLogoUploading.value = true;
  try {
    form.storefront.logo_url = await uploadPageImage(file);
  } catch (err) {
    storefrontLogoError.value = err.message || "Logo upload failed.";
  } finally {
    storefrontLogoUploading.value = false;
  }
}

// Build (or update) the Collection a storefront/category grid embeds, from the wizard's grid config
// (plans/SITE_COLLECTIONS.md P1e). A storefront: rule 'all' (auto-fill) or 'manual' (the picked page ids); a
// category page: rule 'category'. Pure data — no slug. Its id is reused when editing an existing collection.
function buildOfferlessCollection(kind) {
  const heading = form.storefront.heading || "";
  const collection = {
    document_type: "collection",
    site_id: storefrontSite.value?.site_id || selectedSiteId.value || "",
    name: heading || (kind === "category" ? categoryLabel(form.categoryKey) : (storefrontName.value || "Products")),
  };
  if (form.storefront.collection_id) collection.collection_id = form.storefront.collection_id;  // update in place
  if (kind === "category") {
    collection.rule = "category";
    collection.category = form.categoryKey;
  } else if (form.storefront.autoFill !== false) {
    collection.rule = "all";  // fills from every offer page on the Site at publish
  } else {
    collection.rule = "manual";
    collection.members = [...(form.storefront.items || [])];  // ordered page_id references
  }
  if (heading) collection.presentation = { heading };
  return collection;
}

// The storefront page is a brand-hero + a catalog_grid that EMBEDS the collection (its items resolve from the
// Collection at publish). The grid holds no inline items — the Collection is the source of truth.
function buildStorefrontPageDocument(collectionId) {
  const headline = storefrontName.value || form.name || "Storefront";
  return finalizeOfferlessDoc([
    { id: "brand-hero", type: "brand_hero", headline, tagline: form.storefront.tagline || undefined, logo_url: form.storefront.logo_url || undefined },
    { id: "catalog-grid", type: "catalog_grid", collection_id: collectionId, heading: form.storefront.heading || undefined },
  ], { name: form.name || "Storefront homepage", slug: form.slug || form.name || "home", title: headline });
}

// The route slug is PUBLIC: it is the path on the Site's domain (delightfinds.com/<slug>), carried in the
// page's own canonical. The seed it comes from is `offer.slug`, which `slug_from_model` deliberately
// prefixes with the offer's BRAND -- right when a page's only address was a bare artifact URL that named
// no business, wrong once a Site supplies the brand through the domain itself. It produced
// `delightfinds.com/poliaxis-nutrition-microwave-cooking-pan`: the wrong business, stated twice.
//
// Stripped HERE rather than in `slug_from_model`, because `offer.slug` has other readers and an offer is
// not owned by one Site. And ONLY for the seed of a NEW attach -- an entry that already has a slug keeps
// it (handlers/sites.py :: _attach_page_to_site carries it over), so no published URL moves on its own.
function routeSlugSeed(page) {
  const seed = slugify(page?.route?.slug || page?.name || page?.page_id);
  const offer = (offers.value || []).find((entry) => entry.offer_id === page?.offer_id) || null;
  const brand = slugify(offer?.presentation?.brand || "");
  if (!brand) return seed;
  // The slug carries at most the brand's first two tokens (`_tokens(brand.name, 2)` in domain/semantic.py),
  // so a longer brand never matches whole -- try that shorter prefix too rather than silently not stripping.
  for (const prefix of [brand, brand.split("-").slice(0, 2).join("-")]) {
    if (prefix && seed.startsWith(`${prefix}-`)) return seed.slice(prefix.length + 1);
  }
  return seed;
}

// Attach a page to a Site's route map. A storefront becomes the Site's homepage (slug "/"); every other
// kind attaches at its own slug. Throws on failure (callers decide how to surface it).
function attachPageToSiteCore(page, siteId, kind, category) {
  if (kind === "storefront") {
    return sitesStore.setHomepage(siteId, page.page_id, page.tenant_id);
  }
  const slug = `/${routeSlugSeed(page)}`;
  const pageType = kind === "category" ? "category" : kind === "profile" ? "about" : "landing";
  return sitesStore.attachPage(
    siteId,
    { pageId: page.page_id, slug, pageType, category: kind === "category" ? category : undefined },
    page.tenant_id,
  );
}

// Bind a freshly-created page to the chosen Site (the wizard's step 1). Non-fatal: the page is already
// created, so a failed attach only degrades to "attach it on the Sites screen".
async function attachCreatedPageToSite(saved, siteId, kind, category, errorRef = wizardError) {
  if (!siteId || !saved?.page_id) return true;
  try {
    await attachPageToSiteCore(saved, siteId, kind, category);
    return true;
  } catch (err) {
    errorRef.value = `Page created, but attaching it to the Site failed: ${err.message || err}. Attach it on the Sites screen.`;
    return false;
  }
}

// Write the handle the wizard asked for onto its Site. Non-fatal: the page is saved and attached either way,
// and the Site's own screen can set it -- losing the page over a taken username would be a bad trade.
//
// Takes an ID and reads the Site HERE, never a document handed in by the caller. It runs immediately after
// the attach, which rewrites that Site's `pages` map server-side; a snapshot taken before it is already
// stale, and saving one posts the pre-attach map back and silently un-attaches the page that was just
// attached. That is what this function did on its first day (reported 2026-09-17: the "not attached to a
// Site" notice reappearing right after a successful create).
async function saveCreatorUsername(siteId) {
  const handle = String(form.creatorUsername || "").trim().toLowerCase();
  const site = sitesStore.sites.find((entry) => entry.site_id === siteId);
  if (!site || !handle || (site.hosting || {}).creator_username === handle) return;
  try {
    await sitesStore.save({ ...site, hosting: { ...(site.hosting || {}), creator_username: handle } });
  } catch (err) {
    error.value = `Page saved, but the username could not be claimed: ${err.message || err}. Set it in Sites.`;
  }
}

// Infer how an existing page should attach to a Site, from its own sections (mirrors the wizard's kinds).
function pageAttachKind(page) {
  const sections = page?.sections || [];
  if (sections.some((s) => s && s.type === "seller_profile")) return "profile";
  const grid = sections.find((s) => s && s.type === "catalog_grid");
  if (grid?.category) return "category";
  if (grid && sections.some((s) => s && s.type === "brand_hero")) return "storefront";
  return "offer";
}

const attachTarget = ref(null);   // the page awaiting a Site choice in the attach modal
const attachSiteId = ref("");
const pendingDetachPage = ref(null);

function openAttachSite(page) {
  openMenuId.value = "";
  attachTarget.value = page;
  attachSiteId.value = sitesStore.sites[0]?.site_id || "";
}

async function confirmAttachSite() {
  const page = attachTarget.value;
  const siteId = attachSiteId.value;
  if (!page || !siteId) return;
  error.value = "";
  try {
    const kind = pageAttachKind(page);
    const category = kind === "category" ? (page.sections.find((s) => s && s.type === "catalog_grid") || {}).category : undefined;
    await attachPageToSiteCore(page, siteId, kind, category);
    message.value = `Attached “${page.name || "page"}” to ${sitesStore.sites.find((s) => s.site_id === siteId)?.name || "the Site"}.`;
    attachTarget.value = null;
  } catch (err) {
    error.value = err.message || "Failed to attach the page to the Site.";
  }
}

// After a page is published, make sure it has a home Site so it serves on a real store URL ({site}.jbay.uk/slug)
// instead of the bare artifact viewer. One Site → attach silently; several → let the tenant pick (the existing
// attach modal); none → leave it (nothing to attach to yet). Non-fatal: the page is already published, and attach
// stays available from the menu. Returns the Site name it auto-attached to, else "" (attachPage._replace refreshes
// the store, so the list badge + nice URL update reactively). See plans/TODO.md "Auto-attach a page … on Publish".
async function ensureSiteAttachmentOnPublish(page) {
  try {
    if (!page || page.status !== "published") return "";
    await sitesStore.ensureLoaded();
    if (siteForPage(page)) return "";                 // already has a home
    const sites = sitesStore.sites;
    if (sites.length === 0) return "";                // no Site to attach to; serves via the artifact viewer for now
    if (sites.length === 1) {
      const kind = pageAttachKind(page);
      const category = kind === "category"
        ? (page.sections?.find((s) => s && s.type === "catalog_grid") || {}).category
        : undefined;
      await attachPageToSiteCore(page, sites[0].site_id, kind, category);
      return sites[0].name || "your Site";
    }
    openAttachSite(page);                              // >1 Site: prompt which one (does not block the publish)
    return "";
  } catch (err) {
    console.warn("Auto-attach on publish failed; attach it from the page menu instead.", err);
    return "";
  }
}

function requestDetachSite(page) {
  openMenuId.value = "";
  pendingDetachPage.value = page;
}

async function detachSite() {
  const page = pendingDetachPage.value;
  const site = siteForPage(page);
  if (!page || !site) {
    pendingDetachPage.value = null;
    return;
  }
  saving.value = true;
  error.value = "";
  try {
    await sitesStore.detachPage(site.site_id, page.page_id, page.tenant_id);
    message.value = `Detached “${page.name || "page"}” from ${site.name}.`;
    pendingDetachPage.value = null;
  } catch (err) {
    error.value = err.message || "Failed to detach the page from its Site.";
  } finally {
    saving.value = false;
  }
}

async function createStorefront() {
  wizardError.value = "";
  const reusing = form.storefront.source === "existing";
  if (reusing && !form.storefront.existingCollectionId) {
    wizardError.value = "Choose an existing collection, or switch to “Define products here.”";
    return;
  }
  // Auto-fill needs no upfront items (the grid fills itself from the Site at publish); only curated mode does.
  if (!reusing && form.storefront.autoFill === false && !(form.storefront.items || []).length) {
    wizardError.value = "Pick at least one page for the product grid, or switch on “Show all my products.”";
    return;
  }
  creatingStorefront.value = true;
  try {
    // Reuse: embed an existing Collection by reference (mint nothing). Otherwise save this page's own Collection
    // first (it's the grid's source of truth), then the page that embeds it.
    const collectionId = reusing
      ? form.storefront.existingCollectionId
      : (await collectionsStore.save(buildOfferlessCollection("storefront"))).collection_id;
    form.storefront.collection_id = reusing ? "" : collectionId;
    const document = buildStorefrontPageDocument(collectionId);
    const body = await apiRequest("/pages", { method: "POST", body: document });
    const saved = body.page || document;
    pages.value = [saved, ...pages.value.filter((p) => p.page_id !== saved.page_id)];
    await reflectCascadedMembers(saved);  // editing a published storefront re-publishes it → reflect the cascade
    const attached = isEditingOfferless.value || (await attachCreatedPageToSite(saved, selectedSiteId.value, "storefront"));
    message.value = isEditingOfferless.value
      ? "Storefront homepage saved."
      : `Storefront homepage created and set as ${selectedSite.value?.name || "your Site"}'s homepage. Publish it to go live.`;
    if (!attached) return;
    // A NEW page continues into the builder so the goal's content scaffolds are there to fill; editing one
    // is finished here, because that path exists for the grid and layout the builder deliberately omits.
    if (isEditingOfferless.value) closeWizard();
    else openBuilderOnCreatedOfferlessPage(saved);
  } catch (error) {
    wizardError.value = error.message || "Failed to create the storefront homepage.";
  } finally {
    creatingStorefront.value = false;
  }
}

function buildCategoryPageDocument(collectionId) {
  const label = categoryLabel(form.categoryKey);
  return finalizeOfferlessDoc([
    { id: "brand-hero", type: "brand_hero", headline: label },
    // A category-driven grid embeds a rule='category' Collection; the publisher fills it from the Site's pages.
    { id: "catalog-grid", type: "catalog_grid", collection_id: collectionId, heading: form.storefront.heading || label },
  ], { name: form.name || `${label} (category)`, slug: form.slug || form.name || label || "category", title: label });
}

function buildProfilePageDocument() {
  const heading = form.storefront.heading || "About our store";
  // Offer-less: the seller_profile section derives its content from the Site Organization at publish.
  return finalizeOfferlessDoc([
    { id: "brand-hero", type: "brand_hero", headline: heading },
    { id: "seller-profile", type: "seller_profile", heading },
  ], { name: form.name || "Store profile", slug: form.slug || form.name || "about", title: heading });
}

async function createProfile() {
  wizardError.value = "";
  creatingStorefront.value = true;
  try {
    const document = buildProfilePageDocument();
    const body = await apiRequest("/pages", { method: "POST", body: document });
    const saved = body.page || document;
    pages.value = [saved, ...pages.value.filter((p) => p.page_id !== saved.page_id)];
    const attached = isEditingOfferless.value || (await attachCreatedPageToSite(saved, selectedSiteId.value, "profile"));
    message.value = isEditingOfferless.value
      ? "Store profile page saved."
      : `Store profile page created and attached to ${selectedSite.value?.name || "your Site"}. Publish it to go live.`;
    if (!attached) return;
    // A NEW page continues into the builder so the goal's content scaffolds are there to fill; editing one
    // is finished here, because that path exists for the grid and layout the builder deliberately omits.
    if (isEditingOfferless.value) closeWizard();
    else openBuilderOnCreatedOfferlessPage(saved);
  } catch (error) {
    wizardError.value = error.message || "Failed to create the store profile page.";
  } finally {
    creatingStorefront.value = false;
  }
}

async function createCategory() {
  wizardError.value = "";
  if (!form.categoryKey) {
    wizardError.value = "Choose a category.";
    return;
  }
  creatingStorefront.value = true;
  try {
    const collection = await collectionsStore.save(buildOfferlessCollection("category"));
    form.storefront.collection_id = collection.collection_id;
    const document = buildCategoryPageDocument(collection.collection_id);
    const body = await apiRequest("/pages", { method: "POST", body: document });
    const saved = body.page || document;
    pages.value = [saved, ...pages.value.filter((p) => p.page_id !== saved.page_id)];
    const attached = isEditingOfferless.value || (await attachCreatedPageToSite(saved, selectedSiteId.value, "category", form.categoryKey));
    message.value = isEditingOfferless.value
      ? "Category page saved."
      : `Category page created and attached to ${selectedSite.value?.name || "your Site"}. Publish it to go live.`;
    if (!attached) return;
    // A NEW page continues into the builder so the goal's content scaffolds are there to fill; editing one
    // is finished here, because that path exists for the grid and layout the builder deliberately omits.
    if (isEditingOfferless.value) closeWizard();
    else openBuilderOnCreatedOfferlessPage(saved);
  } catch (error) {
    wizardError.value = error.message || "Failed to create the category page.";
  } finally {
    creatingStorefront.value = false;
  }
}

async function startBuilderFromWizard() {
  wizardError.value = "";
  const page = draftPage.value;
  if (!page) {
    wizardError.value = "Page could not be generated.";
    return;
  }
  populateBuilderFromPage(page);
  seedGoalElements(form.goal);
  seedShapeElements();
  if (!(await seedRoundupCollection())) return;
  builderExistingPageId.value = "";
  builderOriginalPage.value = null;
  pendingSiteAttach.value = selectedSiteId.value;  // attach this offer page to the chosen Site on first save
  builderOpen.value = true;
  builderFormHidden.value = false;
  wizardOpen.value = false;
}

// A goal's packs seed content-bearing elements as EMPTY scaffolds for the tenant to fill. They live in
// builder state, not the draft document: an empty faq/testimonial is not a valid page section (its items
// need answers), and builderSections() drops still-empty elements on save anyway. Once seeded they are
// tenant-owned — nothing re-seeds or retracts them if the goal changes.
function seedGoalElements(goal) {
  for (const type of packSeeds(goal)) {
    if (builder.elements.some((element) => element.type === type)) continue;
    builder.elements.push(newElement(type));
  }
}

// Elements a SHAPE starts with, as opposed to the ones its goal seeds. A link-in-bio page is the case that
// needs this: it has no checkout_cta, so with an empty elements list a brand-new Social Page rendered a
// hero image, a footer, and nothing a visitor could act on -- the tenant reached a builder and had to guess
// that the links were two "+ Add element" clicks away. Seeding is not new machinery; the subheadline was
// already auto-populated from the action's description. It was seeding the OLD meaning of this shape.
//
// Same contract as the goal seeds above: a create-time starting point that becomes the tenant's the moment
// it exists. Nothing re-seeds or retracts if the offer changes, and a type already present is left alone.
//
// lead_call is deliberately NOT here. seller_profile belongs on that shape and the composition says so, but
// it is an ungoverned addable element -- and it renders the Site's NAP whether or not the page asks for it,
// so seeding one would put the same block on the page twice.
const SHAPE_SEEDS = {
  lead_social: ["social_links", "link_cards"],
  // A Roundup's grid is seeded separately (it needs a Collection minted first). These two are the words:
  // the introduction and the how-these-were-chosen note. Without them the page is a bare list, which the
  // 150-word thin-content gate publishes `noindex` -- and ranking is the only thing a Roundup is for
  // (plans/ROUNDUP_PAGES.md §6). Seeded EMPTY, like every other scaffold, so nothing is put in the
  // tenant's mouth; builderSections() drops them again if they are never filled.
  lead_roundup: ["content_block"],
};

// Hand a freshly created OFFER-LESS page straight to the builder, with its goal's content scaffolds already
// seeded (plans/OFFERLESS_PAGES_IN_BUILDER.md P3).
//
// This is what makes the goal step mean anything on these pages. A goal's `seeds` are EMPTY elements living
// in builder state -- an unfilled faq is not a valid page section, and builderSections() drops still-empty
// elements on save -- so a goal chosen in the wizard and then never shown to anyone seeds nothing and
// changes nothing. The offer path has always worked this way (startBuilderFromWizard); the offer-less path
// created the document and closed, which is the other half of why these pages stayed at 11 words.
function openBuilderOnCreatedOfferlessPage(saved) {
  populateBuilderFromPage(saved);
  seedGoalElements(form.goal);
  seedShapeElements();
  builderExistingPageId.value = saved.page_id;
  builderOriginalPage.value = { ...saved };
  builderOpen.value = true;
  builderFormHidden.value = false;
  wizardOpen.value = false;
}

function seedShapeElements() {
  for (const type of SHAPE_SEEDS[builderOfferType.value] || []) {
    if (builder.elements.some((element) => element.type === type)) continue;
    builder.elements.push(newElement(type));
  }
}

/**
 * Give a brand-new Roundup the grid it is entirely made of.
 *
 * `catalog_grid` is `ui: "internal"` -- it never appears in the Add-content menu, it arrives with the
 * page. Offer-less pages get theirs from the storefront wizard; a Roundup HAS an offer, so it took the
 * ordinary landing-page path and arrived with no grid, no Collection, and no way for the tenant to add
 * either. The page was unreachable in the product while every piece behind it worked.
 *
 * The Collection is minted FIRST and the page embeds it by id, exactly as the storefront flow does: the
 * Collection is the grid's source of truth, and a page embedding an id that was never saved resolves to
 * an empty grid. Starts `manual` with no members -- the tenant picks pages in the builder -- which is
 * also the only rule a counted headline is offered on, since `all` membership moves on its own.
 *
 * Returns false only when the mint failed, so the caller can stop rather than open a builder onto a grid
 * that cannot resolve.
 */
async function seedRoundupCollection() {
  if (builderOfferType.value !== "lead_roundup") return true;
  if (builder.catalog_grid.collection_id) return true;          // editing one that already has its own
  try {
    const saved = await collectionsStore.save({
      document_type: "collection",
      site_id: selectedSiteId.value || "",
      name: form.name || selectedOffer.value?.name || "Roundup",
      rule: "manual",
      members: [],
      // Editorial is the Roundup's shape: each entry gets room to argue. The compact numbered list is one
      // select away for a tenant who wants a denser page.
      presentation: { layout: "editorial" },
    });
    builder.catalog_grid.collection_id = saved.collection_id;
    return true;
  } catch (error) {
    wizardError.value = error.message || "Could not create the list for this page.";
    return false;
  }
}

function populateBuilderFromPage(page) {
  const offer = offers.value.find((item) => item.offer_id === page.offer_id);
  const sections = Array.isArray(page.sections) ? page.sections : [];
  const countdown = sections.find((section) => section.type === "countdown_timer") || {};
  const hero = sections.find((section) => section.type === "hero") || {};
  const heroMedia = sections.find((section) => section.type === "hero_media") || {};
  const trustBadges = sections.find((section) => section.type === "trust_badges") || {};
  const refundPolicy = sections.find((section) => section.type === "refund_policy") || {};
  const cta = sections.find((section) => section.type === "checkout_cta") || {};
  // THE OFFER WINS. Guarding on `page.offer_id` here is what makes builderOfferType's cheap
  // `builder.offerless || deriveOfferType(...)` equivalent to page_composition_key's offer-first rule --
  // a link-in-bio page carries link_cards and may carry a catalog_grid of its own, and reading the shape
  // off its sections would compose it as a storefront and strip every exclusion that makes it a link hub.
  const offerless = page.offer_id ? "" : offerlessComposition(page);
  Object.assign(builder, defaultBuilderForm(), {
    offerless,
    ...offerlessState(page),
    // The tenant's OWN arrangement, and nothing else. Absent until they actually drag something, which
    // is what lets baseline_order(goal) govern a page nobody has rearranged. This used to be derived
    // from the saved sections array — which made every page a fixed point, since whatever order it
    // happened to be saved with came back as "the tenant's order" and the baseline never got a look in.
    section_order: Array.isArray(page.section_order) ? page.section_order.filter((k) => typeof k === "string") : [],
    // Absent means "derive from the shape", which is why this reads the default rather than defaulting to true.
    breadcrumb: typeof page.chrome?.breadcrumb === "boolean" ? page.chrome.breadcrumb : undefined,
    page_id: page.page_id || localId("page"),
    thank_you_page_id: page.post_checkout?.thank_you_page?.page_id || localId("page"),
    post_purchase: loadPostPurchase(page),
    offer_id: page.offer_id || "",
    offerName: offer?.name || "",
    name: page.name || "",
    slug: page.route?.slug || slugify(page.name || page.page_id),
    template: page.theme?.template || "universal_bundle",
    preset: page.theme?.preset || "clean-slate",
    // Absent on pages created before the goal axis — "" keeps them composing from the base alone.
    goal: page.goal || "",
    favicon_url: page.seo?.favicon_url || "",
    // Drop legacy auto-baked SEO so the page re-derives; a genuine tenant override is preserved.
    seo_title: isAutoBakedSeoTitle(page) ? "" : page.seo.title,
    seo_description: isAutoBakedSeoTitle(page) ? "" : (page.seo?.description || ""),
    seo_image: page.seo?.image || pageImage(page),
    // The stored override, else the SAME value the renderer would derive -- so the field shows what the page
    // actually says, and saving it back is a no-op (heroOverride drops anything equal to the derived value).
    //
    // `page.name` used to be the last resort here, and it closed a loop: the page stored no headline, the
    // builder loaded the page NAME instead, and the next save wrote that back as though the tenant had typed
    // it. That is how a hero came to read "2025 Guide to Junk Food Restaurants Landing Page" -- the document
    // title, with the word the tenant never wrote (author, 2026-09-16).
    headline: hero.headline || sectionText(sections, "headline") || formatHeadline(offerHeadline(offer) || ""),
    subheadline: hero.subheadline || sectionText(sections, "subheadline") || offerDescription(offer) || "",
    hero_media_text: (heroMedia.images || [page.seo?.image || pageImage(page)].filter(Boolean)).join("\n"),
    autoplay: Boolean(heroMedia.autoplay),
    avatar_url: heroMedia.avatar_url || "",
    avatar_placement: heroMedia.avatar_placement || "overlay",
    show_identity: Boolean(heroMedia.show_identity),
    tagline: heroMedia.tagline || "",
    brand_overlay: Boolean(heroMedia.brand_overlay),
    brand_position: heroMedia.brand_position || "top-right",
    brand_dot_pulse: Boolean(heroMedia.brand_dot_pulse),
    brand_label_text: (sections.find((section) => section.type === "brand_label") || {}).label || "",
    cta_label: cta.label
      || offer?.presentation?.cta?.label || offer?.presentation?.cta_label
      || (offerIntentLabel(offer) === "Lead generation" ? "Continue" : "Buy Now"),
    // Only the OVERRIDE is loaded. The product's default shows as a placeholder, so loading it as a value
    // would store it back on the next save -- the same loop that wrote a filename into the hero.
    cta_form_presentation: cta.form_presentation === "dialog" ? "dialog" : "inline",
    cta_form_title: cta.form_title || "",
    cta_kicker: cta.kicker || "",
    cta_show_destination: typeof cta.show_destination === "boolean"
      ? cta.show_destination
      : offerCtaType(offer) === "call",
    cta_tone: cta.tone || "contrast",
    cta_form_description: cta.form_description || "",
    cta_live_title: cta.live_title || "",
    cta_live_label: cta.live_label || "",
    elements: elementsFromPage(sections),
    google_tag_id: page.analytics?.google_tag_id || "",
    pixel_id: page.analytics?.pixel_id || "",
    status: page.status || "draft",
    published_at: page.published_at || null,
    short_code: page.short_code || "",
    created_at: page.created_at || 0,
    revision: page.revision || 1,
  });
  // Restore captured image dimensions so re-saving an untouched page keeps them.
  builder.image_dims = { ...(page.image_dims || {}) };
  builder.image_assets = { ...(page.image_assets || {}) };
  builder.video_posters = { ...(page.video_posters || {}) };
  // Restore the Page Composer overrides so section toggles reflect the tenant's prior choices.
  builder.composition.overrides = { ...(page.composition?.overrides || {}) };
  // Restore Advanced Color Settings overrides; auto-open the panel if any were set.
  builder.theme_tokens = { ...(page.theme?.tokens || {}) };
  builder.theme_fonts = { ...(page.theme?.fonts || {}) };
  builder.image_alts = { ...(page.image_alts || {}) };
  // Open the panel for EITHER kind of override, or a page whose only deviation is a font would look
  // untouched and the tenant would have no way to see what they had set.
  builder.advanced_appearance =
    Object.keys(builder.theme_tokens).length > 0 || Object.keys(builder.theme_fonts).length > 0;
  // Restore Sale / Flash-Sale toggles + dates (plans/SALES_FUNNELS.md P1d).
  Object.assign(builder.sale, defaultBuilderForm().sale, page.sale || {});
  Object.assign(builder.flash_sale, defaultBuilderForm().flash_sale, page.flash_sale || {});
  Object.assign(builder.countdown, defaultBuilderForm().countdown, {
    enabled: Boolean(countdown.id),
    duration_minutes: countdown.duration_minutes || 15,
    mode: countdown.mode === "deadline" ? "deadline" : "duration",
    display: countdown.display === "digits" ? "digits" : "line",
    ends_at: Number(countdown.ends_at) || 0,
    start_text: countdown.start_text || countdown.label || "Offer expires in",
    end_text: countdown.end_text || "Offer expired",
    start_enabled: countdown.start_enabled !== false,
    end_enabled: countdown.end_enabled !== false,
    marquee_seconds: Number(countdown.marquee_seconds) || 14,
    start_icon: countdown.start_icon ?? "⏰",
    end_icon: countdown.end_icon ?? "⏰",
    start_color: countdown.start_color || "#f97316",
    end_color: countdown.end_color || "#64748b",
    sticky: countdown.sticky !== false,
    persistent: countdown.persistent !== false,
    transparent: Boolean(countdown.transparent),
    marquee: Boolean(countdown.marquee),
  });
  Object.assign(builder.trust_badges, defaultBuilderForm().trust_badges, {
    enabled: trustBadges.enabled !== false,
    orientation: trustBadges.orientation === "vertical" ? "vertical" : "horizontal",
    badges: Array.isArray(trustBadges.badges) && trustBadges.badges.length
      ? trustBadges.badges.map((badge) => ({
        ...badge,
        enabled: trustBadges.enabled !== false && badge.enabled !== false,
      }))
      : defaultBuilderForm().trust_badges.badges,
  });
  const shippingSection = sections.find((section) => section.type === "shipping") || {};
  Object.assign(builder.shipping, defaultBuilderForm().shipping, {
    enabled: shippingSection.enabled !== false,
    ...(shippingSection.heading ? { heading: shippingSection.heading } : {}),
    ...(shippingSection.prompt ? { prompt: shippingSection.prompt } : {}),
  });
  Object.assign(builder.refund_policy, defaultBuilderForm().refund_policy, {
    enabled: refundPolicy.enabled !== false,
  });
}

// P3.5 post-purchase copy. Text fields are sent only when non-blank (the runtime fills the rest from
// upsell_pages defaults); the countdown/badge toggles are sent only when they DEVIATE from the runtime
// defaults (countdown on, 1 minute, savings badge on), so an untouched funnel persists no scaffold at all.
const UPSELL_SCAFFOLD_TEXT_FIELDS = [
  "headline", "subheadline", "accept_label", "decline_label", "price_label", "downsell_headline", "downsell_note",
  "carousel_headline", "carousel_subheadline", "carousel_add_label", "carousel_dismiss_label",
  "carousel_proceed_label", "downsell_carousel_headline",
];

function thankYouCopyOverrides() {
  const thankYou = builder.post_purchase?.thank_you || {};
  const out = {};
  // Text fields: sent only when non-blank (blank falls back to the runtime default).
  ["headline", "headline_icon", "subheadline", "message", "next_steps_title",
   "footer_headline", "footer_message", "home_button_text", "download_button_text", "download_url"]
    .forEach((key) => { const value = (thankYou[key] || "").trim(); if (value) out[key] = value; });
  // Toggles: sent only when they DEVIATE from the runtime default (celebration/next-steps on; footer/home/
  // download off), so an untouched thank-you page persists nothing.
  if (thankYou.enable_celebration === false) out.enable_celebration = false;
  if (thankYou.enable_next_steps === false) out.enable_next_steps = false;
  if (thankYou.enable_footer === true) out.enable_footer = true;
  if (thankYou.show_home_button === true) out.show_home_button = true;
  if (thankYou.enable_download === true) out.enable_download = true;
  // "What's Next?" cards: sent only when edited away from the defaults.
  const cards = (thankYou.next_steps || [])
    .map((c) => ({ icon: (c.icon || "").trim(), title: (c.title || "").trim(), desc: (c.desc || "").trim() }))
    .filter((c) => c.title || c.desc);
  if (JSON.stringify(cards) !== JSON.stringify(THANK_YOU_DEFAULT_CARDS)) out.next_steps = cards;
  return out;
}

function upsellScaffoldOverrides() {
  const upsell = builder.post_purchase?.upsell || {};
  const out = {};
  UPSELL_SCAFFOLD_TEXT_FIELDS.forEach((key) => {
    const value = (upsell[key] || "").trim();
    if (value) out[key] = value;
  });
  if (upsell.countdown_enabled === false) out.countdown_enabled = false;
  if (upsell.savings_badge === false) out.savings_badge = false;
  const minutes = Number(upsell.countdown_minutes);
  if (minutes && minutes !== 1) out.countdown_minutes = minutes;
  return Object.keys(out).length ? out : null;
}

// Map the tenant's Configuration page_defaults onto the builder's funnel fields (config uses a few different
// field names: thank-you `subtitle` -> `subheadline`; upsell `*_button_text` -> `*_label`).
function configThankYouSeed() {
  const c = tenantPageDefaults.value.thank_you || {};
  const seed = {};
  const map = {
    headline: "headline", headline_icon: "headline_icon", subtitle: "subheadline", message: "message",
    next_steps_title: "next_steps_title", footer_headline: "footer_headline", footer_message: "footer_message",
    home_button_text: "home_button_text", download_button_text: "download_button_text", download_url: "download_url",
  };
  for (const [configKey, builderKey] of Object.entries(map)) {
    if (c[configKey] != null && c[configKey] !== "") seed[builderKey] = c[configKey];
  }
  ["enable_celebration", "enable_next_steps", "enable_footer", "show_home_button", "enable_download"]
    .forEach((k) => { if (c[k] != null) seed[k] = c[k]; });
  if (Array.isArray(c.next_steps) && c.next_steps.length) {
    seed.next_steps = c.next_steps.map((x) => ({ icon: x.icon || "", title: x.title || "", desc: x.desc || "" }));
  }
  return seed;
}
function configUpsellSeed() {
  const c = tenantPageDefaults.value.upsell || {};
  const seed = {};
  if (c.headline) seed.headline = c.headline;
  if (c.subheadline) seed.subheadline = c.subheadline;
  if (c.accept_button_text) seed.accept_label = c.accept_button_text;
  if (c.decline_button_text) seed.decline_label = c.decline_button_text;
  if (c.price_label) seed.price_label = c.price_label;
  if (c.downsell_headline) seed.downsell_headline = c.downsell_headline;
  if (c.downsell_note) seed.downsell_note = c.downsell_note;
  return seed;
}

function loadPostPurchase(page) {
  const base = defaultBuilderForm().post_purchase;
  const postCheckout = page.post_checkout || {};
  const thankYou = postCheckout.thank_you_page || {};
  const scaffold = postCheckout.upsell_scaffold || {};
  const cfgThankYou = configThankYouSeed();
  // Precedence: the page's own saved override > the tenant's Configuration default > the platform default.
  // page_id is not an editor field; next_steps (a list) is layered explicitly below.
  const savedThankYou = Object.fromEntries(
    Object.entries(thankYou).filter(([k, v]) => k !== "page_id" && k !== "next_steps" && v != null));
  const thank_you = { ...base.thank_you, ...cfgThankYou, ...savedThankYou };
  thank_you.next_steps = Array.isArray(thankYou.next_steps) && thankYou.next_steps.length
    ? thankYou.next_steps.map((c) => ({ icon: c.icon || "", title: c.title || "", desc: c.desc || "" }))
    : (cfgThankYou.next_steps || base.thank_you.next_steps);
  const upsell = {
    ...base.upsell, ...configUpsellSeed(),
    ...Object.fromEntries(Object.entries(scaffold).filter(([, v]) => v != null)),
  };
  return { thank_you, upsell };
}

function addNextStepCard() {
  builder.post_purchase.thank_you.next_steps.push({ icon: "", title: "", desc: "" });
}
function removeNextStepCard(index) {
  builder.post_purchase.thank_you.next_steps.splice(index, 1);
}

function buildBuilderPageDocument() {
  if (!builder.offer_id) return null;
  const now = Math.floor(Date.now() / 1000);
  const offer = builderOffer.value;
  const intent = builderIntent.value;
  const createdAt = builder.created_at || now;
  return cleanObject({
    schema_version: "2026-05-29",
    document_type: "page",
    tenant_id: getTenantId(),
    page_id: builder.page_id,
    name: builder.name || `${offer?.name || "Offer"} Landing Page`,
    status: builder.status || "draft",
    published_at: builder.published_at || null,
    // Preserve the page's sticky snowflake so re-saves keep the same shareable test link (backend also
    // re-inherits it, but round-tripping keeps lifecycle_only_change a no-op on unpublish/edit).
    ...(builder.short_code ? { short_code: builder.short_code } : {}),
    route: {
      slug: slugify(builder.slug || offer?.slug || builder.name || builder.page_id),
    },
    seo: {
      // Store only the tenant's explicit SEO copy; when blank, omit it so the renderer derives the same
      // product-based default live (plans/LANDING_PAGE_DEFAULT_COPY.md — derive live, override when set).
      title: builder.seo_title || undefined,
      description: builder.seo_description || undefined,
      image: builder.seo_image || previewHeroImage.value,
      favicon_url: builder.favicon_url,
    },
    offer_id: builder.offer_id,
    goal: builder.goal || undefined,
    // Absent means "use the default for this shape", so only a DEVIATION is stored. Writing the resolved
    // value would freeze today's answer into the document -- the same mistake the brand label made.
    ...(breadcrumbOn.value === breadcrumbDefault.value ? {} : { chrome: { breadcrumb: breadcrumbOn.value } }),
    theme: {
      template: "universal_bundle",
      preset: builder.preset,
      // Advanced Color Settings overrides (the server merges theme.tokens over the preset).
      ...(Object.keys(builder.theme_tokens || {}).length ? { tokens: { ...builder.theme_tokens } } : {}),
      // Omitted entirely when empty, so an untouched page carries no font key and resolve_families falls
      // straight through to the preset.
      ...(Object.keys(builder.theme_fonts || {}).length ? { fonts: { ...builder.theme_fonts } } : {}),
    },
    post_checkout: intent === "transaction" ? {
      thank_you_page: {
        page_id: builder.thank_you_page_id,
        ...thankYouCopyOverrides(),
      },
      ...(upsellScaffoldOverrides() ? { upsell_scaffold: upsellScaffoldOverrides() } : {}),
    } : undefined,
    // Sale / Flash-Sale views (plans/SALES_FUNNELS.md P1). Omitted (removed) when disabled.
    sale: (intent === "transaction" && builder.sale.enabled)
      ? { enabled: true, ...(builder.sale.ends_at ? { ends_at: builder.sale.ends_at } : {}) }
      : undefined,
    flash_sale: (intent === "transaction" && builder.flash_sale.enabled)
      ? { enabled: true, ...(builder.flash_sale.starts_on ? { starts_on: builder.flash_sale.starts_on } : {}), ...(builder.flash_sale.ends_at ? { ends_at: builder.flash_sale.ends_at } : {}) }
      : undefined,
    analytics: {
      google_tag_id: builder.google_tag_id,
      pixel_id: builder.pixel_id,
    },
    legal: legalLinks(),
    // Page Composer intent: the tenant's section overrides. Python re-applies the same shared rules on top.
    composition: { overrides: { ...builder.composition.overrides } },
    // Intrinsic dimensions for uploaded page images so the renderer reserves layout space (no CLS).
    ...(Object.keys(builder.image_dims || {}).length ? { image_dims: { ...builder.image_dims } } : {}),
    // Omitted when empty, so an untouched page carries no key and the renderer keeps deriving alt text
    // from surrounding data exactly as it did before this field existed.
    ...(Object.keys(builder.image_alts || {}).length ? { image_alts: { ...builder.image_alts } } : {}),
    // Without this the ids never persist and a saved crop stops being re-editable -- the payload is
    // an allow-list, so a field the builder holds but does not list here is silently dropped.
    ...(Object.keys(builder.image_assets || {}).length ? { image_assets: { ...builder.image_assets } } : {}),
    ...(Object.keys(builder.video_posters || {}).length ? { video_posters: { ...builder.video_posters } } : {}),
    // Persisted only once the tenant has rearranged the page: an absent section_order means "use the
    // baseline for this goal", which is the default a new page must keep getting.
    ...(builder.section_order?.length ? { section_order: [...builder.section_order] } : {}),
    sections: builderSections(intent),
    revision: builder.revision || 1,
    created_at: createdAt,
    updated_at: now,
  });
}

function builderSections(intent) {
  return orderSections(builderSectionCandidates(intent), builder.section_order || [], builderGoal.value,
    builderOfferType.value);
}

// Assembles every section the page WILL contain. Emission order here is only a default -- placement
// bands and the tenant's drag order are applied by builderSections() above.
function builderSectionCandidates(intent) {
  const sections = [];
  // The OFFER-LESS shape sections (storefront / category / store profile). Built by the shared composable,
  // which is also where the inverse read lives, so the load and the save cannot drift. Emission order here
  // is only a default -- `orderSections` places them by their slots (brand_hero -> identity/10,
  // seller_profile -> identity/20, catalog_grid -> what/30), which is the order the wizard wrote them in.
  sections.push(...offerlessSections(builder.offerless, builder));
  // A ROUNDUP's grid. It has an offer, so `offerlessSections` above emits nothing for it — and
  // `catalog_grid` is ui:"internal", so the tenant cannot add one by hand. Without this the page the
  // whole shape is made of simply never existed (plans/ROUNDUP_PAGES.md §8).
  if (!builder.offerless && builderOfferType.value === "lead_roundup") {
    const grid = catalogGridSection(builder);
    if (grid) sections.push(grid);
  }
  if (builder.countdown.enabled) {
    sections.push({
      id: "countdown",
      type: "countdown_timer",
      enabled: true,
      duration_minutes: Math.max(1, Number(builder.countdown.duration_minutes || 15)),
      mode: builder.countdown.mode === "deadline" ? "deadline" : "duration",
      display: builder.countdown.display === "digits" ? "digits" : "line",
      // Omitted when unset so the renderer derives from sale.ends_at; 0 would be a date in 1970.
      ...(builder.countdown.mode === "deadline" && builder.countdown.ends_at
        ? { ends_at: Number(builder.countdown.ends_at) } : {}),
      start_text: builder.countdown.start_text || "Offer expires in",
      end_text: builder.countdown.end_text || "Offer expired",
      start_enabled: builder.countdown.start_enabled !== false,
      end_enabled: builder.countdown.end_enabled !== false,
      marquee_seconds: Number(builder.countdown.marquee_seconds) || 14,
      start_icon: builder.countdown.start_icon ?? "⏰",
      end_icon: builder.countdown.end_icon ?? "⏰",
      start_color: builder.countdown.start_color || "#f97316",
      end_color: builder.countdown.end_color || "#64748b",
      sticky: Boolean(builder.countdown.sticky),
      persistent: Boolean(builder.countdown.persistent),
      transparent: Boolean(builder.countdown.transparent),
      marquee: Boolean(builder.countdown.marquee),
    });
  }
  // What the hero chip shows. It resolves a default for DISPLAY, which is right for a chip that must never be
  // blank -- but only the tenant's own text is persisted as the brand label below.
  const brandText = formatHeadline(builder.brand_label_text || offerBrandDefault(builderOffer.value));
  // The brand overlay (on the hero) replaces the separate above-hero brand label so the brand shows once.
  if (sectionVisible("brand_label") && !builder.brand_overlay) {
    sections.push({
      id: "brand",
      type: "brand_label",
      enabled: true,
      // ONLY what the tenant typed. Storing the resolved default would freeze today's answer into the
      // document: rename the business, attach a Site, fill in the Business Profile -- the page would go on
      // showing whatever was true the moment it was first saved, and nothing would explain why.
      label: formatHeadline(builder.brand_label_text || "") || undefined,
      // Written from the SAME builder field as the hero chip's, so the two cannot disagree within a save.
      brand_dot_pulse: builder.brand_dot_pulse ? true : undefined,
    });
  }
  // The hero-media carousel — for a listicle it's the product images (auto-filled into the field), driving
  // the price card. Carries the socialite overlays (avatar + brand chip) that render inside it.
  // Composed like everything else below it. These two were the ONLY sections here pushed unconditionally, on
  // the assumption that every page has a hero -- true until the lead shapes arrived. A bridge page omits
  // hero_media (an image is weight on a page that exists to forward) and a link-in-bio page omits hero (the
  // identity header already says who this is). Both still appeared in the builder, with editable copy that the
  // server composer then dropped at publish: the form promised a headline the page would never show.
  if (sectionVisible("hero_media")) sections.push({
    id: "hero-media",
    type: "hero_media",
    images: heroMediaList.value,
    autoplay: Boolean(builder.autoplay),
    avatar_url: builder.avatar_url || "",
    // NOT gated on builder.avatar_url. Once the avatar became a REFERENCE, a page inheriting the store
    // image has an empty avatar_url -- so gating here silently discarded the placement on exactly the
    // pages most likely to use it, and every one of them rendered as an overlay whatever the tenant chose.
    avatar_placement: builder.avatar_placement || undefined,
    brand_overlay: Boolean(builder.brand_overlay),
    brand_position: builder.brand_position || "top-right",
    brand_dot_pulse: builder.brand_dot_pulse ? true : undefined,
    brand_text: builder.brand_overlay ? brandText : "",
    // The identity block. The NAME is not stored -- it resolves from the owner's profile at render, so
    // renaming yourself updates every page instead of leaving each one frozen. Only the switch and the
    // page's own sentence travel with the document.
    show_identity: builder.show_identity ? true : undefined,
    tagline: builder.show_identity && builder.tagline ? builder.tagline.slice(0, HERO_TAGLINE_MAX) : undefined,
  });
  // Hero copy. A listicle's hero is TARGET-BOUND (the renderer fills it with each carousel product's own
  // name/description and swaps per slide), so its stored copy is always empty — a fixed hero would sit static
  // and wrong on every other slide. Other offer types keep the name/default fallback so the hero is never empty.
  if (sectionVisible("hero")) sections.push({
    id: "hero",
    type: "hero",
    // Stored ONLY when the tenant's words differ from what the page would derive anyway. The renderer
    // resolves page -> offer.presentation -> product (hero_copy), so copying the derived value in freezes
    // the page at whatever the offer said the day it was made -- which is how a lead page kept announcing
    // "Capture Email" long after its offer had been given a real headline (author, 2026-09-15). Same rule
    // the SEO fields already follow: only an edit is written.
    // No page-name fallback. An empty headline means "derive it", not "use the filename": substituting
    // builder.name here is what made the loop above write a document title into the page.
    headline: heroOverride(formatHeadline(builder.headline || ""),
                           formatHeadline(offerHeadline(builderOffer.value) || "")),
    subheadline: heroOverride(builder.subheadline || "", offerDescription(builderOffer.value) || ""),
  });
  // The Page Composer decides which optional sections exist (sectionVisible). A listicle hides the fluff
  // (trust badges, elements, refund, sticky CTA — the add-to-cart lives in the price card); other offer
  // types keep everything. The preview obeys the SAME rule, so the two can never disagree.
  if (sectionVisible("trust_badges") && visibleTrustBadges.value.length) {
    sections.push({
      id: "trust-badges",
      type: "trust_badges",
      enabled: true,
      orientation: builder.trust_badges.orientation === "vertical" ? "vertical" : undefined,
      badges: visibleTrustBadges.value.map((badge) => ({
        enabled: true,
        emoji: badge.emoji,
        label: badge.label,
      })),
    });
  }
  // Composable body: the tenant's ordered elements (content, testimonials, rating, logos, FAQ).
  builder.elements.forEach((element) => {
    const section = elementSection(element);
    if (section && sectionVisible(section.type)) sections.push(section);
  });
  // Gated on the COMPOSITION as well as the intent, like every other structural push above it. The intent
  // check alone was the one gap: `offerIntent(null)` answers "transaction", so an offer-less page would have
  // been handed a price selector bound to `offer_id: ""` even though its composition excludes the section
  // outright (plans/OFFERLESS_PAGES_IN_BUILDER.md P1/P2).
  if (intent === "transaction" && sectionVisible("offer_price_selector")) {
    sections.push({
      id: "offer-selector",
      type: "offer_price_selector",
      offer_id: builder.offer_id,
    });
  }
  // A listicle's CTA lives inside the price card (add-to-cart), so it doesn't emit a standalone checkout_cta
  // candidate — the composer still lists "cta" as allowed for listicle, but there's no separate section.
  if (!isListicleOffer.value && sectionVisible("checkout_cta")) {
    sections.push({
      id: "checkout-cta",
      type: "checkout_cta",
      label: builder.cta_label || ctaLabelDefault.value,
      kicker: builder.cta_kicker || undefined,
      show_destination: builder.cta_show_destination,
      tone: builder.cta_tone !== "contrast" ? builder.cta_tone : undefined,
      form_presentation: builder.cta_form_presentation === "dialog" ? "dialog" : undefined,
      form_title: builder.cta_form_title || undefined,
      live_title: builder.cta_live_title || undefined,
      live_label: builder.cta_live_label || undefined,
      form_description: builder.cta_form_description || undefined,
    });
  }
  // previewRefundPolicy mirrors the server's lookup (offer.refund_policy, then the product's). With no
  // policy to show, the server renders "" anyway — don't persist a section that can never render.
  // Only for offers with something to post. The renderer returns "" for a digital offer anyway, but a
  // section that can never render should not be persisted either.
  if (sectionVisible("shipping") && builderHasPhysicalItems.value) {
    sections.push({
      id: "shipping",
      type: "shipping",
      enabled: builder.shipping.enabled !== false,
      heading: builder.shipping.heading || "Shipping",
      prompt: builder.shipping.prompt || undefined,
    });
  }
  if (sectionVisible("refund_policy") && previewRefundPolicy.value) {
    sections.push({
      id: "refund-policy",
      type: "refund_policy",
      enabled: builder.refund_policy.enabled !== false,
      heading: "Refund Policy",
    });
  }
  sections.push({
    id: "legal-footer",
    type: "legal_footer",
    copyright: defaultFooterCopyrightTemplate,
  });
  // The structured_data head section is NOT stored: compose_page derives it from the goal's capability
  // pack plus the tenant's toggle, which is where its truth already lived. It used to be pushed here only
  // because the composer filtered and never added — and that duplicate is exactly what cost a page its
  // Product/FAQPage markup when a save-path bug dropped the marker while the goal still said to emit it.
  return sections;
}

async function saveBuilderPage() {
  return saveBuilderPageWithStatus();
}

async function publishBuilderPage() {
  return saveBuilderPageWithStatus("published");
}

async function toggleBuilderPublished() {
  if (isBuilderPublished.value) return unpublishBuilderPage();
  return publishBuilderPage();
}

async function unpublishBuilderPage() {
  const source = builderOriginalPage.value || builderPageDocument.value;
  if (!source) {
    error.value = "Page could not be generated.";
    return;
  }
  saving.value = true;
  error.value = "";
  message.value = "";
  try {
    const document = applyPageStatus(source, "draft");
    const body = await apiRequest("/pages", { method: "POST", body: document });
    const saved = body.page || document;
    pages.value = [saved, ...pages.value.filter((page) => page.page_id !== saved.page_id)];
    message.value = `${saved.name || "Landing page"} was unpublished.`;
    builder.status = saved.status || "draft";
    builder.published_at = saved.published_at || null;
    builderOriginalPage.value = { ...saved };
  } catch (err) {
    error.value = err.message || "Failed to unpublish landing page.";
  } finally {
    saving.value = false;
  }
}

// `silent` suppresses the routine success banner. Auto-save fires on every Done, and a banner each time is
// noise — the point is to stop thinking about saving. Failures are never silent: carrying on editing a page
// that is no longer being stored is the one outcome worth interrupting for.
async function saveBuilderPageWithStatus(statusOverride = "", { silent = false } = {}) {
  error.value = "";
  message.value = "";
  if (flashSaleInvalid.value) {
    error.value = "You must set an expiration date to enable the Flash Sale.";
    return;
  }
  if (!builderPageDocument.value) {
    error.value = "Page could not be generated.";
    return;
  }
  saving.value = true;
  try {
    const document = applyPageStatus(builderPageDocument.value, statusOverride);
    // Asked BEFORE the save, because the save is what stops it being the first one.
    const firstSave = !builderExistingPageId.value;
    const body = await apiRequest("/pages", { method: "POST", body: document });
    const saved = body.page || document;
    pages.value = [saved, ...pages.value.filter((page) => page.page_id !== saved.page_id)];
    pagesLoaded.value = true;
    // Step 1 of the wizard asked which Site this page belongs to, and a page can only be attached once it
    // EXISTS -- there is no page_id to attach before the first save. So the choice is carried and honoured
    // here. It used to live in savePage() -- the wizard's own save, which nothing has called since auto-save
    // moved the builder onto this function. That orphaned copy is why the feature "existed" and never ran:
    // the tenant's answer was dropped, and they were told to go and give it again from the page menu.
    let attachedName = "";
    if (firstSave && pendingSiteAttach.value) {
      const siteId = pendingSiteAttach.value;
      // The NAME is safe to read up front (the attach does not change it); the DOCUMENT is not, so
      // saveCreatorUsername re-reads it after the attach has rewritten the Site's page map.
      const siteName = sitesStore.sites.find((entry) => entry.site_id === siteId)?.name;
      if (await attachCreatedPageToSite(saved, siteId, "offer", undefined, error)) {
        attachedName = siteName || "your Site";
      }
      await saveCreatorUsername(siteId);
      pendingSiteAttach.value = "";
    }
    if (!silent) {
      const verb = statusOverride === "published" ? "published" : "saved";
      message.value = attachedName
        ? `${saved.name} was ${verb} and attached to ${attachedName}.`
        : `${saved.name} was ${verb}.`;
    }
    builderExistingPageId.value = saved.page_id;
    builder.status = saved.status || builder.status;
    builder.published_at = saved.published_at || builder.published_at;
    builder.short_code = saved.short_code || builder.short_code;  // populated the moment a page is published
    builderOriginalPage.value = { ...saved };
    if (statusOverride === "published") {
      const attachedTo = await ensureSiteAttachmentOnPublish(saved);
      if (attachedTo) message.value = `${saved.name} was published and attached to ${attachedTo}.`;
    }
  } catch (err) {
    error.value = err.message || "Failed to save landing page.";
  } finally {
    saving.value = false;
  }
}

function buildPageDocument() {
  if (!selectedOffer.value) return null;
  const now = Math.floor(Date.now() / 1000);
  const offer = selectedOffer.value;
  const intent = selectedOfferIntent.value;
  const pageId = form.page_id || localId("page");
  return cleanObject({
    schema_version: "2026-05-29",
    document_type: "page",
    tenant_id: getTenantId(),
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
      description: offer.presentation?.subheadline || offerDescription(offer) || "",
      image: offerImage(offer),
    },
    offer_id: offer.offer_id,
    goal: form.goal || undefined,
    theme: {
      template: "universal_bundle",
      preset: form.preset || "clean-slate",
    },
    post_checkout: intent === "transaction" ? postCheckoutBlock() : undefined,
    legal: legalLinks(),
    sections: pageSections(intent, offer),
    revision: 1,
    created_at: now,
    updated_at: now,
  });
}

function postCheckoutBlock() {
  return {
    thank_you_page: {
      page_id: form.thank_you_page_id || localId("page"),
    },
  };
}

function pageSections(intent, offer) {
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
      copyright: defaultFooterCopyrightTemplate,
    },
  );
  return sections;
}

function pageImage(page) {
  // A storefront's card image is its brand logo (if uploaded); with none, the card shows the house placeholder.
  if (isStorefrontPage(page)) {
    return (page.sections || []).find((s) => s && s.type === "brand_hero")?.logo_url || "";
  }
  const offer = offers.value.find((item) => item.offer_id === page.offer_id);
  return page.seo?.image || offerImage(offer) || "";
}

function sectionText(sections, type) {
  return sections.find((section) => section.type === type)?.text || "";
}

function parseLines(value) {
  return String(value || "")
    .split(/\r?\n/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function isLandingPagePrice(price) {
  const context = String(price?.context || "standard").trim().toLowerCase();
  return landingPagePriceContexts.has(context);
}

function landingPagePriceQuantity(price, option = {}) {
  const explicitQuantity = Number(price?.quantity || option?.quantity || 0);
  if (Number.isFinite(explicitQuantity) && explicitQuantity > 0) return explicitQuantity;
  const label = String(option?.label || price?.label || "");
  const match = label.match(/\b(\d+)\b/);
  return match ? Number(match[1]) : 0;
}

function legalLinks() {
  // Persist no legal URLs on the page document; the renderer injects the platform
  // /legal/* links at publish time so pages stay environment-agnostic.
  return {};
}


// The media field speaks arrays; the builder keeps storing newline text, so buildBuilderPageDocument()
// and the product-image autofill below are unchanged (hero_media.images is still a plain URL array).
function setHeroMedia(list) {
  builder.hero_media_text = (Array.isArray(list) ? list : []).join("\n");
}


async function handleFaviconPicked(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (!file) return;
  faviconUploadError.value = "";
  faviconUploading.value = true;
  try {
    builder.favicon_url = await uploadPageImage(file);
  } catch (err) {
    faviconUploadError.value = err.message || "Favicon upload failed.";
  } finally {
    faviconUploading.value = false;
  }
}


async function handleAvatarPicked(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (!file) return;
  avatarUploadError.value = "";
  avatarUploading.value = true;
  try {
    builder.avatar_url = await uploadPageImage(file);
  } catch (err) {
    avatarUploadError.value = err.message || "Avatar upload failed.";
  } finally {
    avatarUploading.value = false;
  }
}

// Composable page elements: an ordered, draggable list the tenant builds. Each element maps 1:1 to a
// rendered page section (plans/LANDING_PAGE_CTA_AND_COMPOSITION.md phase 4).
// A listicle is now driven by the offer (offer_type: listicle renders its items as a carousel), so the
// page-level multi-offer carousel element was retired — see plans/LISTICLE_AND_CART.md.
// The addable body elements come from the shared element catalog (Builder Reframe) — one source, one label.
// What ADD CONTENT offers. Filtered by the composition, because an excluded element is unreachable at render
// -- is_section_visible short-circuits on excludes, ahead of the goal union and any tenant override -- so
// offering it adds a button that appears to work and then produces nothing. Three of these (product details,
// related products, price highlight) were already excluded and still listed, which is how the gap showed up.
const ELEMENT_TYPES = computed(() => {
  const excluded = excludedSections(builderOfferType.value);
  return addableElements().filter((entry) => !excluded.has(entry.type));
});

// The pattern break is driven by the BACKGROUND: the ink derives from it, so clearing the background is
// what returns the section to the page preset. A default is seeded on enable so the toggle does something
// visible immediately.
// Each element names the SECOND surface it colours — the author bio rings a photo, bragging points fill
// cards. The ink for both is derived server-side, so this only ever picks surfaces, never text colours.
const SECTION_BREAK_DEFAULTS = { bg: "#111827", border: "#ffffff", accent: "#1f2937" };

function toggleSectionBreak(element, event, surface = "border") {
  if (!element.theme) element.theme = {};
  if (event.target.checked) {
    element.theme.bg = element.theme.bg || SECTION_BREAK_DEFAULTS.bg;
    element.theme[surface] = element.theme[surface] || SECTION_BREAK_DEFAULTS[surface];
  } else {
    element.theme = {};
  }
}

// Offered shapes for a Before/After pair. Both sides take the element's choice, so this is asked once.
const beforeAfterShapes = [
  { value: 1.3333333333, label: "4:3 — landscape" },
  { value: 1.7777777778, label: "16:9 — wide" },
  { value: 1, label: "1:1 — square" },
  { value: 0.8, label: "4:5 — portrait" },
];

// A crop is framed against a specific shape, so changing the shape invalidates both. Keeping them would
// silently render the pair at the wrong aspect and the seam would stop lining up.
function resetBeforeAfterCrops(element) {
  element.before_crop = null;
  element.after_crop = null;
}

// Mirrors domain/video_embeds.py: the builder must agree with the renderer about what counts as a link,
// or it will promise a poster for something that renders as a file, or refuse one that needs it.
const EMBED_LINK = /^(?:https?:\/\/)?(?:www\.|m\.)?(?:youtube\.com\/(?:watch\?.*v=|embed\/|shorts\/|live\/|v\/)|youtu\.be\/|(?:www\.)?vimeo\.com\/|player\.vimeo\.com\/video\/)/i;

function isEmbedLink(url) {
  return EMBED_LINK.test(String(url || ""));
}

function videoKindLabel(url) {
  if (!isEmbedLink(url)) return "Hosted video file";
  return /vimeo/i.test(url) ? "Vimeo — loads only when a visitor presses play" : "YouTube — loads only when a visitor presses play";
}

// Vertical first: Shorts, Reels and TikTok-style video are the common case now, so the list should not
// read as if landscape were the only real option.
const videoShapes = [
  { value: 1.7777777778, label: "16:9 — landscape" },
  { value: 0.5625, label: "9:16 — vertical" },
  { value: 1, label: "1:1 — square" },
  { value: 0.8, label: "4:5 — portrait" },
  { value: 1.3333333333, label: "4:3 — classic" },
];

const elementVideoInputs = ref({});
// A percentage while the bytes move, then an honest "Processing" while the server works -- the two
// phases have very different lengths and only one of them can report progress.
const elementVideoStatus = reactive({});
const elementVideoUploading = reactive({});
const elementVideoErrors = reactive({});

function setElementVideoInput(id, el) {
  if (el) elementVideoInputs.value[id] = el;
  else delete elementVideoInputs.value[id];
}
function triggerElementVideoUpload(id) {
  elementVideoInputs.value[id]?.click();
}
// The browser knows the real shape of a file, so read it instead of asking. Vertical video is common now
// and a wrong default either letterboxes it into a stripe or crops the subject out.
function videoAspectOf(file) {
  return new Promise((resolve) => {
    const probe = document.createElement("video");
    probe.preload = "metadata";
    const src = URL.createObjectURL(file);
    const done = (value) => { URL.revokeObjectURL(src); resolve(value); };
    probe.onloadedmetadata = () => done(probe.videoWidth && probe.videoHeight
      ? probe.videoWidth / probe.videoHeight : 0);
    probe.onerror = () => done(0);
    probe.src = src;
  });
}

async function handleElementVideoPicked(element, event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (!file) return;
  elementVideoErrors[element.id] = "";
  elementVideoUploading[element.id] = true;
  elementVideoStatus[element.id] = "Uploading 0%";
  try {
    const measured = await videoAspectOf(file);
    element.url = await uploadPageVideo(file, ({ phase, percent }) => {
      elementVideoStatus[element.id] = phase === "processing" ? "Processing..." : `Uploading ${percent}%`;
    });
    if (measured) element.aspect = Math.round(measured * 1e4) / 1e4;
    // A file plays inline; a poster belongs to an embed, so anything left over would never be used.
    element.poster = "";
  } catch (err) {
    elementVideoErrors[element.id] = err?.message || "Video upload failed.";
  } finally {
    elementVideoUploading[element.id] = false;
    elementVideoStatus[element.id] = "";
  }
}

function newElement(type) {
  const base = { id: localId("el"), type };
  // Sensible default headings so the tenant isn't guessing — they can always reword them.
  if (type === "content_block") return { ...base, title: "", text: "", image_url: "", centered: false, divider: false };
  // Starts with ONE empty row: an element whose editor is blank reads as broken, and "+ Add photo" is
  // not an obvious first move when there is nothing on screen to add to.
  if (type === "photo") return { ...base, heading: "", images: [{ url: "", crop: null, caption: "", alt: "" }], side_by_side: false };
  // The store's own zone is the right first guess, and the tenant can change it per element -- a Denver
  // business can announce a webinar at 7PM EST.
  if (type === "event_date") return { ...base, source: "auto", date: 0, timezone: profileStore.business?.timezone || browserTimeZone(),
    show_time: true, presentation: "band", label: "", icon: "" };
  if (type === "info_cards") return { ...base, heading: "", presentation: "numbered", crooked_badges: false,
    items: [{ label: "", icon: "", title: "", body: "", badge: "", featured: false }] };
  if (type === "testimonials") return { ...base, heading: "What Our Clients Say", items: [{ quote: "", author: "", role: "", avatar_url: "" }] };
  if (type === "rating") return { ...base, value: 5, count: 0, label: "" };
  if (type === "client_marquee") return { ...base, heading: "Our Clients", logos: [{ image_url: "", name: "" }], scroll: "auto", scroll_seconds: 30, logo_backing: "card" };
  // SEEDED WITH THE QUESTIONS THEIR BUYERS ACTUALLY ASK. `positioning.objections` on the offer's semantic
  // model is "friction blocking the purchase", which is the same list an FAQ exists to answer -- so a
  // tenant who has enhanced their offer gets the questions written for them and only has to supply the
  // answers. Without it this element opens as one blank row, which is the hardest kind of form to start.
  //
  // The ANSWERS are deliberately left empty. We know what worries a buyer; we do not know this tenant's
  // policy, and a generated answer would be the platform making a commercial promise on their behalf --
  // the fault plans/REFUND_POLICY.md exists to stop.
  if (type === "faq") {
    const seeded = offerObjections.value.map((question) => ({ question, answer: "" }));
    return { ...base, heading: "Frequently Asked Questions", one_at_a_time: true,
             items: seeded.length ? seeded : [{ question: "", answer: "" }] };
  }
  if (type === "related_products") return { ...base, heading: "Related products" };
  // The reviews are the tenant's customers' words, not content typed here. The element exists so the block
  // can be MOVED, RETITLED and REMOVED -- it was appended after the body, below the footer, with no way to
  // touch it (plans/REVIEWS.md Phase 2.5).
  if (type === "reviews") return { ...base, heading: "" };
  // social_links has no per-page content: it reads the Site's Business Profile, so a tenant fills their
  // profiles in once rather than retyping them on every page.
  // Starts with NO items, which means "inherit the Site's profiles" -- the behaviour every page had before
  // page-local links existed. Overriding is an explicit act, so nothing changes under a tenant who never
  // opens this editor.
  if (type === "social_links") return { ...base, heading: "", items: [] };
  if (type === "link_cards") return { ...base, heading: "", items: [{ url: "", label: "", description: "", image_url: "" }] };
  // Copy only. The product and price are derived from the `post_registration` pricing context, so there is
  // nothing to pick here -- and every field is optional, because the renderer carries sensible defaults.
  if (type === "post_registration_offer") {
    return { ...base, headline: "", subheadline: "", claim_label: "", decline_label: "" };
  }
  // A tip jar is ONE destination, not a list: two tip jars on a page is two answers to the same question.
  // The label defaults to something a visitor understands, because a blank button reads as broken.
  if (type === "tip_jar") {
    return { ...base, heading: "", destination: "junior_bay", handle: "", page_id: "", url: "",
             label: "Leave a tip", note: "" };
  }
  // ONE ratio for the element, not one per image: locking both sides to the same shape is what makes the
  // wipe align. 4:3 is the common phone-photo shape, so most pairs need no change.
  if (type === "video") return { ...base, heading: "", url: "", poster: "", caption: "", aspect: 1.7777777778,
    autoplay: false, hide_controls: false };
  if (type === "before_after") return { ...base, heading: "", before_url: "", after_url: "",
    before_crop: null, after_crop: null, before_label: "Before", after_label: "After",
    ratio: 1.3333333333, start: 50 };
  if (type === "bragging_points") return { ...base, heading: "", items: [{ value: "", label: "" }], theme: {} };
  if (type === "quote") return { ...base, text: "", attribution: "", title: "", image_url: "", style: "minimal", theme: {} };
  if (type === "numbered_list") return { ...base, heading: "", items: [""] };
  if (type === "page_ribbon") return { ...base, purpose: "custom", presentation: "image_left",
    image_url: "", eyebrow: "", headline: "", body: "",
    cta: { label: "", action: "promote_page", page_id: "", target: "",
           asset: null, collect_email: false, collect_phone: false }, theme: {} };
  // The NUMBERS are derived from the offer; only these two lines are the tenant's.
  if (type === "price_highlight") return { ...base, main_text: "Today Only", subtext: "" };
  // The coupon is denormalized from the Coupons module when the tenant picks one, so the fields the
  // renderer needs live ON the section: a published artifact must not have to query the coupon table.
  if (type === "coupon") return { ...base, coupon_id: "", code: "", value_text: "", headline: "",
    style: "modern", image_source: "none", image_url: "", image_crop: null,
    terms: "", cta_label: "", destination_url: "", expires_at: null };
  if (type === "author_bio") return { ...base, photo_url: "", name: "", headline: "", body: "", theme: {} };
  // product_details is fully offer-driven (current target's gallery/badges/description) — no config.
  return base;
}

// Opens the editor on a DRAFT. Nothing reaches builder.elements until "Add Section" — so Cancel leaves
// no trace, and an empty half-made section can never exist.
//
// EXCEPT for container sections. Testimonials and FAQ are one section holding many items, not many
// sections: a second "Testimonials" heading further down the page is never what the tenant meant. For
// those, adding opens the EXISTING section where it already sits — no new section, no move — with a
// blank item ready to fill, which is what "add a testimonial" actually means.
function addElement(type) {
  if (!isRepeatableSection(type)) {
    const existing = builder.elements.find((el) => el.type === type);
    if (existing) {
      appendBlankItem(existing);
      sectionEditor.value = {
        isNew: false,
        row: { key: existing.id, type, label: elementLabel(type), editor: "element", element: existing, movable: true },
      };
      return;
    }
  }
  if (builder.elements.length >= 20) return;
  const element = newElement(type);
  sectionEditor.value = {
    isNew: true,
    row: { key: element.id, type, label: elementLabel(type), editor: "element", element, movable: true },
  };
}

// Give the tenant a row to type into, but never stack blanks: if an empty one is already waiting, that
// is the row they wanted.
function appendBlankItem(element) {
  const blanks = {
    testimonials: ["items", { quote: "", author: "", role: "", avatar_url: "" }, "quote"],
    faq: ["items", { question: "", answer: "" }, "question"],
    client_marquee: ["logos", { image_url: "", name: "" }, "image_url"],
    link_cards: ["items", { url: "", label: "", description: "", image_url: "" }, "url"],
  }[element.type];
  if (!blanks) return;
  const [field, blank, probe] = blanks;
  const list = element[field] || (element[field] = []);
  if (list.some((item) => !String(item?.[probe] || "").trim())) return;
  list.push({ ...blank });
}

async function removeElement(id) {
  const index = builder.elements.findIndex((element) => element.id === id);
  if (index < 0) return;
  builder.elements.splice(index, 1);
  delete blurbImageUploading[id];
  delete blurbImageErrors[id];
  delete blurbImageInputs.value[id];
  // Persist at once, like a section editor's Done and Page Settings' close. Reported 2026-09-09: a removed
  // section reappeared, because Remove only mutated the local array. The row vanishing from the panel reads
  // as "done" -- there is no visible difference between removed-and-saved and removed-and-not -- so the
  // tenant has no way to tell the change is still pending until it is lost.
  await autoSavePage();
}

function addSubItem(element, key, item) {
  (element[key] = element[key] || []).push(item);
}

function removeSubItem(element, key, index) {
  element[key].splice(index, 1);
}


function setElementImageInput(id, el) {
  if (el) blurbImageInputs.value[id] = el;
  else delete blurbImageInputs.value[id];
}
function triggerElementImageUpload(id) {
  blurbImageInputs.value[id]?.click();
}
// `field` lets an element name its own image property — author_bio stores a photo_url, content_block an
// image_url. Defaulted, so every existing caller is unchanged.
async function handleElementImagePicked(element, event, field = "image_url") {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (!file) return;
  blurbImageErrors[element.id] = "";
  blurbImageUploading[element.id] = true;
  try {
    element[field] = await uploadPageImage(file);
  } catch (err) {
    blurbImageErrors[element.id] = err.message || "Image upload failed.";
  } finally {
    blurbImageUploading[element.id] = false;
  }
}

// Reusable image upload for a sub-item field (testimonial avatar, client logo) — same uploadImage() service.
function subImgKey(element, list, index) {
  return `${element.id}:${list}:${index}`;
}
function setSubImageInput(key, el) {
  if (el) subImageInputs.value[key] = el;
  else delete subImageInputs.value[key];
}
function triggerSubImageUpload(key) {
  subImageInputs.value[key]?.click();
}
async function handleSubImagePicked(target, field, key, event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (!file) return;
  subImageErrors[key] = "";
  subImageUploading[key] = true;
  try {
    target[field] = await uploadPageImage(file);
  } catch (err) {
    subImageErrors[key] = err.message || "Image upload failed.";
  } finally {
    subImageUploading[key] = false;
  }
}

// Map a composable element to its rendered page section, or null when empty.
// What the page will actually contain, in final order — the same list builderSections() emits, so the
// panel can never disagree with the page. Pinned rows are shown (a locked hero is information, not
// clutter) but are not draggable.

// --- Content sequence model (plans/BUILDER_SECTION_ORDER.md) -------------------------------------
// The form renders THIS, in this order, so the builder reads top-to-bottom exactly as the page does.
//
// Two things the raw section list gets wrong for a builder view:
//   1. One "Hero" form block covers four catalog elements (hero_media, hero, headline, subheadline).
//      They share a placement and always move together, so the builder shows ONE row.
//   2. Some sections have no editor at all — price cards are offer-driven and the footer is generated.
//      They still belong on the map: a tenant needs to see WHERE they land, even with nothing to set.
const HERO_FAMILY = ["hero_media", "hero", "headline", "subheadline"];

// section type -> which editor block renders inside the row. Absent = a name-only row (no editor).
const SECTION_EDITORS = {
  brand_label: "brand_label",
  countdown_timer: "countdown",
  hero_media: "hero",
  trust_badges: "trust_badges",
  checkout_cta: "checkout_cta",
  refund_policy: "refund_policy",
  shipping: "shipping",
  // The offer-less shape sections (plans/OFFERLESS_PAGES_IN_BUILDER.md P2). All three are ui=internal, so
  // they never appear in the Add-content menu -- they arrive with the page and are edited in place.
  brand_hero: "brand_hero",
  catalog_grid: "catalog_grid",
  seller_profile: "seller_profile",
};

const contentRows = computed(() => {
  const rows = [];
  let heroEmitted = false;
  for (const section of builderSections(builderIntent.value)) {
    const type = section.type;
    if (HERO_FAMILY.includes(type)) {
      if (heroEmitted) continue;           // collapse the family into a single "Hero" row
      heroEmitted = true;
      rows.push({ key: "hero", type: "hero_media", label: "Hero", editor: "hero", movable: false });
      continue;
    }
    rows.push({
      key: sectionOrderKey(section),
      type,
      label: elementLabel(type),
      editor: SECTION_EDITORS[type] || (isElementType(type) ? "element" : ""),
      element: isElementType(type) ? builder.elements.find((el) => el.id === section.id) : null,
      movable: isMovable(type),
    });
  }
  // Same rule for elements, and it bites harder: elementSection() returns null for an EMPTY element, so
  // a freshly added content block emits nothing and would never appear — the tenant clicks "+ Content
  // block" and sees no result. Element rows therefore come from builder.elements, the tenant's actual
  // list, not from what happens to render.
  // Key the row the way the SECTION would be keyed, not by element id. Only repeatable types key by id;
  // a non-repeatable element (author_bio, faq, price_highlight) keys by TYPE, so deduping on element.id
  // matched nothing and every one of them got a second, phantom row — sorted somewhere else entirely,
  // which is what "the section is out of order" looked like from the form.
  for (const element of builder.elements) {
    const key = sectionOrderKey(element);
    if (rows.some((row) => row.key === key)) continue;
    rows.push({
      key,
      type: element.type,
      label: elementLabel(element.type),
      editor: "element",
      element,
      movable: isMovable(element.type),
    });
  }
  // A section that currently renders NOTHING still needs its row, or its editor — and with it the only
  // switch that brings it back — becomes unreachable. Fourth instance of this in the restructure:
  // emptied trust badges, blank elements, and the countdown, which is off by default and so never
  // emitted at all. The row's presence follows AVAILABILITY, never whether it currently renders.
  for (const { type, available } of ALWAYS_PRESENT_SECTIONS) {
    if (!available() || rows.some((row) => row.type === type)) continue;
    rows.push({
      key: type,
      type,
      label: elementLabel(type),
      editor: SECTION_EDITORS[type],
      element: null,
      movable: isMovable(type),
      empty: true,
    });
  }
  return rows;
});

// Sections whose ROW must exist even when they render nothing, each with its own availability test.
// Not refund_policy: when the offer carries no policy copy there is nothing a tenant can do from here,
// so an editor would be a dead control.
const ALWAYS_PRESENT_SECTIONS = [
  // Every badge switched off — the section stops rendering, but the toggles must stay reachable.
  { type: "trust_badges", available: () => sectionVisible("trust_badges") },
  // The countdown is NOT a governed section: its availability is builder.countdown.enabled, which is set
  // inside its own editor. So its row is always present — otherwise the feature can never be turned on.
  // Except where urgency is meaningless: a link hub and a redirect have no deadline to count down to, and
  // offering the control implies they do. Capture and call pages KEEP it — "registration closes Friday" is
  // a real and common lead-magnet device.
  { type: "countdown_timer", available: () => !["lead_social", "lead_bridge"].includes(builderOfferType.value) },
];

// An element row is one of the tenant-added cards, which already have their own editors.
function isElementType(type) {
  return ELEMENT_TYPES.value.some((entry) => entry.type === type);
}

// The draggable run only. Fixed sections are static markup in their correct places (countdown + hero
// above, footer below), so the form still reads top-to-bottom as the page does without duplicating them
// here. Element cards are excluded for now — their editors still live in the Page Sections panel.
const sequenceRows = computed(() => {
  const rows = [...contentRows.value];
  // Sort by KEY, not type: repeatable elements share a type, so two content blocks would collapse to
  // the same sort index. Element ids are absent from the catalog and fall into the free band, which is
  // exactly right. Rows added for emptied sections skip builderSections(), so order is applied here too.
  // Pass the TYPE alongside the key. A repeatable element keys by id, and an id has no baseline position —
  // without the type these rows fell to the very end of the list while the page rendered them at their
  // type's slot, so the form and the preview disagreed about where the content blocks were.
  const order = orderSectionKeys(
    rows.map((row) => ({ key: row.key, type: row.type })),
    builder.section_order || [], builderGoal.value, builderOfferType.value,
  );
  return [...rows].sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
});

// { row, isNew }. isNew means the row's element is a DRAFT that is not in builder.elements yet.
const pageSettingsOpen = ref(false);

// Settings-accordion glyphs: SVG path `d` strings in the same 24x24 stroke style as the sidebar, so the
// modal does not introduce a second icon language. Keyed by the accordion's label.
const SETTINGS_ICONS = {
  "Page Basics": ["M9 3.75h6M5.25 6.75h13.5A1.5 1.5 0 0 1 20.25 8.25v10.5a1.5 1.5 0 0 1-1.5 1.5H5.25a1.5 1.5 0 0 1-1.5-1.5V8.25a1.5 1.5 0 0 1 1.5-1.5Z", "M8 11.5h8M8 15h5"],
  "Page Goal": ["M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z", "M12 16.5a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9Z", "M12 13.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3Z"],
  "Appearance": ["M12 3a9 9 0 1 0 0 18c.83 0 1.5-.67 1.5-1.5 0-.39-.15-.74-.39-1a1.49 1.49 0 0 1 1.14-2.5H16a5 5 0 0 0 5-5c0-4.42-4.03-8-9-8Z", "M7.5 12a1 1 0 1 0 0-2 1 1 0 0 0 0 2ZM10.5 8.25a1 1 0 1 0 0-2 1 1 0 0 0 0 2ZM15 8.25a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z"],
  "SEO": ["M10.5 18a7.5 7.5 0 1 0 0-15 7.5 7.5 0 0 0 0 15Z", "M21 21l-5.2-5.2"],
  "Discoverability": ["M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z", "M3.6 9h16.8M3.6 15h16.8", "M12 3a13.5 13.5 0 0 1 0 18a13.5 13.5 0 0 1 0-18Z"],
  "Analytics": ["M4.5 19.5V13M9.75 19.5V8.25M15 19.5v-4.5M20.25 19.5V5.25"],
  "Traffic sources": ["M3.75 19.5h16.5", "M7.5 19.5v-6M12 19.5V7.5M16.5 19.5v-9", "M4.5 4.5l4.5 3 4.5-3 4.5 3"],
  "Favicon": ["M12 3.75l2.5 5.2 5.75.83-4.16 4.02 1 5.7L12 16.83l-5.09 2.67 1-5.7L3.75 9.78l5.75-.83L12 3.75Z"],
};

// One settings accordion open at a time, keyed by label. Several tall panels open together turns the
// modal into a wall; the Post-Checkout steps behave the same way, so the idiom is already familiar.
const openSetting = ref("");

function toggleSetting(key) {
  openSetting.value = openSetting.value === key ? "" : key;
  // Fetched when the panel is OPENED, not on page load: most editing sessions never touch colours, and
  // the themes live on the user's preferences document rather than on this page.
  if (openSetting.value === "Appearance" && !savedThemes.value.length) loadSavedThemes();
}

const sectionEditor = ref(null);

function openSectionEditor(row) {
  // Fill the grid's per-entry boxes from the product behind each entry before the modal paints, so the
  // tenant opens a form with words in it. Entries they have already written are left alone.
  if (row?.editor === "catalog_grid") seedRoundupEntryCopy();
  sectionEditor.value = { row, isNew: false };
}

// Editing writes through live, so closing is just closing.
// Done SAVES. Editing an element and then having to find the Save button is a step the tenant should not
// have to remember, and forgetting it loses the edit. Cancel deliberately does not save — that is the
// whole point of Cancel.
async function closeSectionEditor() {
  sectionEditor.value = null;
  await autoSavePage();
}

// Auto-save uses the BUILDER's save. The wizard's own savePage() built its document from `draftPage`,
// which only exists inside the create-a-page wizard — calling it from the builder produced "Page could not
// be generated." on every Done. saveBuilderPageWithStatus() with no override saves as a DRAFT and reports
// into the builder's own error banner, which is what the tenant is looking at.
let autoSaveQueued = false;
async function autoSavePage() {
  if (!builderOpen.value) return;
  // Matches the Save Page button's own rule: a published page is not saveable from the builder, so
  // auto-save must not quietly try. Saving is not publishing, and it must never become publishing.
  if (isBuilderPublished.value) return;
  // A save already in flight used to make this return, DROPPING the change silently -- the edit stayed in
  // `builder`, looked applied, and was never written. Anything the tenant did while a save was running was
  // lost the moment they navigated away. Queue instead: the in-flight save is already sending a document
  // that predates this change, so exactly one more save is owed once it lands.
  if (saving.value) {
    autoSaveQueued = true;
    return;
  }
  await saveBuilderPageWithStatus("", { silent: true });
  if (autoSaveQueued) {
    autoSaveQueued = false;
    await autoSavePage();
  }
}

// Page Settings SAVES on close, like a section editor's Done. Every field in it writes through live to
// `builder`, so none of the three exits — Done, ✕, backdrop — reverts anything: closing already leaves the
// change applied and merely unsaved, which looks identical to saved until the tenant navigates away and
// loses it. There is no Cancel here to mean "discard", so persisting is the honest reading of all three.
async function closePageSettings() {
  pageSettingsOpen.value = false;
  await autoSavePage();
}

// Cancel on an ADD throws the draft away — nothing was ever created, so there are no empty cards.
function cancelSectionEditor() {
  sectionEditor.value = null;
}

// The page carries the tenant's own arrangement rather than the baseline for its goal. Drives the
// sequence header's wording, and whether there is anything to reset.
const hasCustomOrder = computed(() => Boolean(builder.section_order?.length));

// Hand the page back to the baseline. Because an absent section_order MEANS "use the baseline", giving
// it up is the whole operation — there is no stored copy of the recommended sequence to restore.
async function resetSectionOrder() {
  builder.section_order = [];
  await autoSavePage();
}

// Three ribbons stop being interruptions and become wallpaper, which destroys the only property that
// makes the element worth having (plans/ATTENTION_PRIMITIVE.md §4a "the wallpaper rule"). Capped at two.
// Whether THIS PAGE'S SITE may send email. The SEND is the real gate (handlers/downloads.py) — this only
// tells the tenant before they invest effort in a button that would refuse to work.
//
// It read `profile.business.email_verified` and asked the tenant to "go to your Profile page" until §P4
// deleted that field and the Profile screen stopped offering it. Left alone it would have disabled this
// action for every tenant forever while pointing at a screen that cannot fix it — the same shape as the
// server-side gate this plan already had to repair, in the UI instead.
const businessEmailVerified = computed(() => {
  const org = selectedSite.value?.organization;
  // UNKNOWN IS NOT "UNVERIFIED". Before a Site is chosen, or while the Sites list is still loading, there
  // is nothing to judge — and accusing a set-up tenant is worse than letting them proceed to a gate that
  // decides properly. A notice has to be actionable to be worth showing.
  if (!org) return true;
  return Boolean(org.email_verified) && Boolean(String(org.email || "").trim());
});

// THE RIBBON CAP IS A CONTENT JUDGEMENT, not a technical one, and it was only ever right for a page that
// sells ONE thing: there, a third interruption stops interrupting and becomes wallpaper. On a page that
// does not transact the ribbons ARE the content -- a Roundup is a list of them, one per entry -- so a cap
// of two capped the page at two products.
//
// -1 means no limit. The restriction is kept rather than deleted because the number that matters next is
// one nobody has measured: a page carrying hundreds of entries is untested, and when we do test it this
// is where the figure goes (the author's example was 40).
const RIBBON_MAX_TRANSACTION = 2;
const RIBBON_MAX_UNLIMITED = -1;

// A ribbon's lead magnet. There is no 50MB technical limit here — that number was invented, not measured.
// The browser PUTs straight to a presigned S3 URL, so API Gateway's 10MB payload cap is not in the path;
// the real boundary is S3's 5GB single-PUT maximum. Beyond that would need multipart, which is a different
// feature. What large files DO need is feedback, so the upload reports progress rather than sitting on
// "Uploading..." for minutes.
const RIBBON_FILE_MAX_BYTES = 5 * 1024 * 1024 * 1024;
const ribbonFileInputs = {};
const ribbonUploading = reactive({});
const ribbonUploadError = reactive({});
const ribbonUploadPct = reactive({});

function setRibbonFileInput(id, el) {
  if (el) ribbonFileInputs[id] = el;
}

function triggerRibbonFileUpload(id) {
  ribbonFileInputs[id]?.click();
}

function formatBytes(bytes) {
  const n = Number(bytes) || 0;
  if (!n) return "";
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

async function handleRibbonFilePicked(element, event) {
  const file = event.target?.files?.[0];
  if (event.target) event.target.value = "";   // so re-picking the same file still fires
  if (!file) return;
  ribbonUploadError[element.id] = "";
  if (file.size > RIBBON_FILE_MAX_BYTES) {
    ribbonUploadError[element.id] = `That file is ${formatBytes(file.size)}. A single upload can be up to 5 GB.`;
    return;
  }
  ribbonUploading[element.id] = true;
  ribbonUploadPct[element.id] = 0;
  try {
    // Reuses the tenant upload endpoint, scoped to this PAGE rather than a product.
    const contentType = file.type || "application/octet-stream";
    const presign = await apiRequest("/downloads/upload-url", {
      method: "POST",
      body: { page_id: builder.page_id, filename: file.name, content_type: contentType, size_bytes: file.size },
    });
    await new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("PUT", presign.upload_url);
      xhr.setRequestHeader("Content-Type", contentType);
      xhr.upload.addEventListener("progress", (e) => {
        if (e.lengthComputable) ribbonUploadPct[element.id] = Math.round((e.loaded / e.total) * 100);
      });
      xhr.addEventListener("load", () => (xhr.status >= 200 && xhr.status < 300
        ? resolve() : reject(new Error(`Upload failed with ${xhr.status}`))));
      xhr.addEventListener("error", () => reject(new Error("Upload failed. Check your connection.")));
      xhr.send(file);
    });
    element.cta.asset = presign.digital_asset;
  } catch (err) {
    ribbonUploadError[element.id] = err.message || "Upload failed. Please try again.";
  } finally {
    ribbonUploading[element.id] = false;
  }
}

// Single-select, unlike the Offers product picker it mirrors: a ribbon promotes ONE page, so choosing
// closes the modal rather than accumulating a selection.
const ribbonPicker = reactive({ element: null, search: "" });

// The current page can never be its own target — a ribbon linking to the page it sits on is a dead end.
const ribbonPickerPages = computed(() => {
  const term = ribbonPicker.search.trim().toLowerCase();
  return pages.value
    // PUBLISHED only. A draft has no live URL, so offering it and then warning about it was making the
    // tenant undo a choice we should never have let them make.
    .filter((p) => p.status === "published" && p.page_id !== builder.page_id)
    .filter((p) => !term || (p.name || "").toLowerCase().includes(term));
});

function ribbonTargetPage(element) {
  const id = element?.cta?.page_id;
  return id ? pages.value.find((p) => p.page_id === id) || null : null;
}

// --- Tip jar element: WHERE the tip lands ------------------------------------------------------------
// The tenant's own tip jar pages, so "Junior Bay" is a choice from what they already have rather than a URL
// they have to go and find. A page is a tip jar when its offer prices customer_chooses -- the same
// derivation the composer and the renderer use, so all three agree about what a tip jar page IS.
const tipJarPages = computed(() => pages.value.filter((page) => {
  // PUBLISHED only, like the ribbon's picker: a draft has no live URL, so offering one would be offering a
  // choice we would then have to warn them out of.
  if (page.status !== "published" || page.page_id === builder.page_id) return false;
  const offer = offers.value.find((candidate) => candidate.offer_id === page.offer_id);
  return offer ? deriveOfferType(offer) === "tip_jar" : false;
}));

function tipHandlePlaceholder(destination) {
  const option = TIP_DESTINATIONS.find((entry) => entry.value === destination);
  return option?.url ? option.url.replace("{handle}", "yourname").replace(/^https?:\/\//, "") : "yourname";
}

function applyTipHandle(element) {
  element.url = tipDestinationUrl(element.destination, element.handle);
  element.page_id = "";
}

function applyTipJarPage(element) {
  const page = tipJarPages.value.find((candidate) => candidate.page_id === element.page_id);
  // Resolved now AND again on save, the same as the ribbon's page picker: a slug or domain change later
  // must not leave a tip button pointing at a URL that has moved.
  element.url = page ? pageUrl(page) : "";
  element.handle = "";
}

function onTipDestinationChange(element) {
  // Switching destination clears what belonged to the old one. Keeping a stale handle or page_id around is
  // how an element ends up claiming Ko-fi while pointing at a Patreon URL.
  element.handle = "";
  element.page_id = "";
  element.url = "";
}

// What currency this tenant actually sells in. There is no tenant-level currency setting -- every price
// carries its own -- so the catalogue is the only honest answer, and a jar seeded in dollars for a tenant
// whose whole catalogue is in euros would be wrong in a way they would have to notice to fix.
const catalogCurrency = computed(() => {
  for (const product of products.value) {
    for (const price of product.prices || []) {
      if (price.currency) return String(price.currency).toLowerCase();
    }
  }
  return "usd";
});

const tipJarCreating = ref(false);
// One key per click, held for the life of the attempt. It is what makes a retry RESUME the half-finished
// job on the server instead of starting a second one -- four documents across four tables cannot be written
// atomically, so idempotency is the guarantee on offer (plans/PAY_WHAT_YOU_WANT.md §5c).
let tipJarRequestId = "";

async function startTipJarProduct(element) {
  if (tipJarCreating.value) return;
  tipJarCreating.value = true;
  tipJarRequestId = tipJarRequestId || `tj_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
  try {
    const body = await apiRequest("/tip-jar", {
      method: "POST",
      body: { request_id: tipJarRequestId, currency: catalogCurrency.value },
    });
    // The server wrote four documents; the three lists this screen reasons about have to see them, or the
    // picker below would come up empty on the page we just made.
    const page = body.page;
    pages.value = [page, ...pages.value.filter((existing) => existing.page_id !== page.page_id)];
    if (body.offer) offers.value = [body.offer, ...offers.value.filter((o) => o.offer_id !== body.offer.offer_id)];
    await sitesStore.load().catch(() => {});
    if (element) {
      element.destination = "junior_bay";
      element.page_id = page.page_id;
      // Through the same resolver every other pick uses, so this URL is built exactly once, in one place.
      applyTipJarPage(element);
    }
    // Named, because four catalogue rows appearing from one click is the kind of thing a tenant finds a
    // month later and does not recognise.
    toasts.push({
      key: "tip-jar-created",
      severity: "success",
      icon: "🎉",
      message: `Your tip jar is live. We created the page “${page.name}”, its offer and product, on a new Site `
        + `called “${body.site?.name || "your tip jar"}” — all yours to edit.`,
    });
    tipJarRequestId = "";
  } catch (err) {
    // The key is deliberately KEPT on failure: pressing the button again resumes the same job.
    toasts.push({
      key: "tip-jar-create-failed",
      severity: "error",
      icon: "⚠️",
      message: err.message || "We could not create your tip jar page. Try again in a moment.",
    });
  } finally {
    tipJarCreating.value = false;
  }
}

function openRibbonPagePicker(element) {
  ribbonPicker.element = element;
  ribbonPicker.search = "";
}

function closeRibbonPagePicker() {
  ribbonPicker.element = null;
}

function chooseRibbonPage(page) {
  const element = ribbonPicker.element;
  if (!element) return;
  element.cta.page_id = page.page_id;
  // Resolve the live URL now AND again on save, so a later slug or domain change is picked up.
  element.cta.target = pageUrl(page);
  closeRibbonPagePicker();
}
const ribbonCount = computed(() => builder.elements.filter((el) => el.type === "page_ribbon").length);
// Declared HERE, after `ribbonCount`, not beside the constants: a computed that reads a `const` defined
// further down the file hits the temporal dead zone the moment anything evaluates it during setup.
const ribbonMax = computed(() => (LEAD_COMPOSITION_TYPES.has(builderOfferType.value)
  ? RIBBON_MAX_UNLIMITED : RIBBON_MAX_TRANSACTION));
const ribbonLimitReached = computed(() => ribbonMax.value >= 0 && ribbonCount.value >= ribbonMax.value);
// A warning only where it is ACTIONABLE. On a Roundup, many ribbons are the correct shape of the page,
// and telling a tenant their page is wallpaper for doing the right thing is how a notice stops being read.
const ribbonOverloaded = computed(() => ribbonMax.value >= 0 && ribbonCount.value > ribbonMax.value);

async function commitNewSection() {
  const element = sectionEditor.value?.row?.element;
  sectionEditor.value = null;
  if (!element || builder.elements.length >= 20) return;
  builder.elements.push(element);
  // On a page the tenant has NOT arranged, this deliberately writes nothing: the new section lands at
  // its baseline position, which is the researched sequence and the whole point of having a baseline.
  // Recording an order here would quietly promote "I added a section" into "I have arranged this page
  // myself" and freeze the page against every future baseline change.
  // An AUTHORED element (content block, photo, video, quote, numbered list, info cards) has no baseline
  // slot at all — it has no inherent position because it has no inherent meaning, so where the tenant put
  // it IS the answer (plans/BUILDER_SECTION_ORDER.md 4d). Adding one therefore records the arrangement,
  // which is what makes "three blocks, some other elements, then two more" hold its shape instead of the
  // last two jumping back to join the first three.
  if (builder.section_order?.length || elementOrderMode(element?.type) === "authored") {
    // Once they HAVE arranged it, their order is authoritative — the new section joins THEIR order rather
    // than jumping to a baseline slot they never chose. Keyed the way readers key it: only repeatable
    // types key by element id, everything else by type.
    //
    // It joins above the CLOSING STACK, not at the very end. "The end" put every new element between the
    // trust badges and the footer, so a tenant adding a video had to drag it up past the badges, the
    // price cards and the refund policy every single time. Those four are the page's closure; a new
    // element is a point being made, and points come before the closing (pageComposer.CLOSING_SECTIONS).
    const key = sectionOrderKey(element);
    const rows = sequenceRows.value.filter((row) => row.key !== key);
    const keys = rows.map((row) => row.key);
    const closingAt = rows.findIndex((row) => CLOSING_SECTIONS.includes(row.type));
    builder.section_order = closingAt === -1
      ? [...keys, key]
      : [...keys.slice(0, closingAt), key, ...keys.slice(closingAt)];
  }
  await autoSavePage();
}

// The one line that makes a collapsed row worth scanning. Without it the map is a list of type names.
function rowSummary(row) {
  const e = row.element;
  if (row.type === "trust_badges") {
    const on = (builder.trust_badges.badges || []).filter((b) => b.enabled).length;
    return on ? `${on} showing` : "none showing";
  }
  if (row.type === "refund_policy") return builder.refund_policy.enabled === false ? "hidden" : "shown";
  if (row.type === "checkout_cta") return builder.cta_label || ctaLabelDefault.value;
  if (row.type === "offer_price_selector") return "from the offer";
  if (row.type === "legal_footer") return "generated";
  if (row.type === "countdown_timer") return builder.countdown.enabled ? `${builder.countdown.duration_minutes || 15} min` : "off";
  if (!e) return "";
  if (row.type === "testimonials") return countLabel((e.items || []).filter((i) => (i.quote || "").trim()).length, "quote");
  if (row.type === "faq") return countLabel((e.items || []).filter((i) => (i.question || "").trim()).length, "question");
  if (row.type === "client_marquee") return countLabel((e.logos || []).filter((l) => l.image_url).length, "logo");
  if (row.type === "rating") return `${e.value || 5} stars`;
  // A title-less block is legitimate (it is how a plain paragraph gets on the page), so fall back to the
  // opening words rather than the bare word "text" -- the point of the row is to tell blocks apart.
  if (row.type === "content_block") return e.title?.trim() || excerpt(e.text) || "empty";
  if (row.type === "photo") return countLabel((e.images || []).filter((i) => (i.url || "").trim()).length, "photo");
  if (row.type === "info_cards") return countLabel((e.items || []).filter((i) => (i.title || "").trim()).length, "card");
  if (row.type === "event_date") return resolvedEventDate(e) ? eventDatePreview(e) : "no date set";
  // The author IS the section — whose credibility it borrows is the one thing worth reading off a
  // collapsed row, the way a content block shows its title.
  if (row.type === "author_bio") return e.name?.trim() || e.headline?.trim() || "empty";
  if (row.type === "bragging_points") return countLabel((e.items || []).filter((i) => (i.value || "").trim()).length, "point");
  if (row.type === "quote") return e.attribution?.trim() || (e.text?.trim() ? "quote" : "empty");
  if (row.type === "video") return (e.url || "").trim() ? videoKindLabel(e.url) : "no video yet";
  if (row.type === "before_after") {
    const have = [e.before_url, e.after_url].filter((u) => (u || "").trim()).length;
    return have === 2 ? "pair ready" : `${have} of 2 images`;
  }
  if (row.type === "numbered_list") return countLabel((e.items || []).filter((i) => (i || "").trim()).length, "item");
  if (row.type === "page_ribbon") return e.headline?.trim() || e.eyebrow?.trim() || "empty";
  return "";
}

function countLabel(n, noun) {
  if (!n) return "empty";
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

// The opening words of a body field, for a collapsed row that has no title to show. Newlines collapse to
// spaces here on purpose: this is a one-line summary, not the copy itself.
function excerpt(text, limit = 48) {
  const flat = String(text || "").replace(/\s+/g, " ").trim();
  if (flat.length <= limit) return flat;
  return `${flat.slice(0, limit).trimEnd()}…`;
}

// Sections with no editor still earn a row: a tenant needs to see WHERE they land, even with nothing to set.

const rowDragFrom = ref(-1);

function onRowDragStart(index) {
  rowDragFrom.value = index;
}

async function onRowDrop(index) {
  const from = rowDragFrom.value;
  rowDragFrom.value = -1;
  const rows = sequenceRows.value;
  if (from < 0 || from === index || !rows[from] || !rows[index]) return;
  await moveSectionBefore(rows[from].key, rows[index].key);
}



// Reorder within the FREE band only: a drop onto (or across) a pinned row is ignored rather than
// silently doing nothing surprising, and orderSections re-applies the bands afterwards regardless.
// Reorder by section KEY — used by the drag handles on the form blocks themselves, where there is no
// row index to work from. Same builder.section_order the Section order list writes, so the two controls
// are one mechanism with two surfaces rather than two mechanisms that must agree.
async function moveSectionBefore(dragKey, dropKey) {
  if (!dragKey || !dropKey || dragKey === dropKey) return;
  const rows = sequenceRows.value;
  // The sequence now includes PINNED rows, so this guard is load-bearing again — without it the hero
  // could be dragged out of the top, which is the one thing placement exists to prevent.
  const movable = (key) => rows.find((row) => row.key === key)?.movable;
  if (!movable(dragKey) || !movable(dropKey)) return;
  const keys = rows.map((row) => row.key);
  const from = keys.indexOf(dragKey);
  const to = keys.indexOf(dropKey);
  if (from < 0 || to < 0) return;
  const [moved] = keys.splice(from, 1);
  keys.splice(to, 0, moved);
  builder.section_order = keys;
  // Both drag surfaces (the sequence rows and the form-block handles) route through here, so one call
  // covers them. `composition.overrides` and `section_order` are saved page fields, not view state --
  // before this they persisted only if the tenant happened to do something else that auto-saved
  // afterwards, which made "did my change stick?" depend on what they did next.
  await autoSavePage();
}







// The ribbon's CTA, or nothing. A button needs BOTH a label and somewhere to go, so a half-filled CTA
// renders no button rather than a dead one.
//
// For promote_page the URL is RE-RESOLVED here on every save, not just when the page was picked: the
// target's slug, Site or custom domain can change afterwards, and a stale absolute URL is exactly the
// kind of quietly-wrong link this codebase keeps producing.
function ribbonCta(cta) {
  const action = cta.action || "redirect";
  // NEITHER of these has a target, and the "no target, no button" rule at the bottom would throw both
  // away: the section saved with `cta: null`, so on reload the editor fell back to "redirect" and the
  // choice looked like it would not stick (reported 2026-10-15).
  //
  // `none` needs no label either — the whole point is that no button renders. The label is kept anyway so
  // switching back to a real action does not lose what the tenant typed.
  if (action === "none") return { cta: { action, label: (cta.label || "").trim() } };
  const label = (cta.label || "").trim();
  if (!label) return {};
  // `cta` borrows the page's own ask, so the destination is whatever the page CTA does. Nothing to target.
  if (action === "cta") return { cta: { label, action } };
  if (action === "email_file" && !businessEmailVerified.value) return {};
  if (action === "download" || action === "email_file") {
    // The asset IS the target here. Without a file there is nothing to hand over, so no button renders —
    // the same rule as a link with no URL.
    if (!cta.asset?.bucket_key) return {};
    return { cta: { label, action, asset: cta.asset,
      ...(cta.collect_email ? { collect_email: true } : {}),
      ...(cta.collect_phone ? { collect_phone: true } : {}) } };
  }
  if (action === "promote_page") {
    const page = cta.page_id ? pages.value.find((p) => p.page_id === cta.page_id) : null;
    if (!page) return {};
    return { cta: { label, action, page_id: page.page_id, target: pageUrl(page) } };
  }
  const target = (cta.target || "").trim();
  return target ? { cta: { label, action, target } } : {};
}

function elementSection(element) {
  if (element.type === "content_block") {
    if (!element.title && !element.text && !element.image_url) return null;
    return { id: element.id, type: "content_block", ...(element.centered ? { centered: true } : {}), ...(element.divider ? { divider: true } : {}), blocks: [{ title: formatHeadline(element.title || ""), text: element.text || "", image_url: element.image_url || undefined, image_crop: element.image_crop || undefined }] };
  }
  if (element.type === "event_date") {
    // A derived source is legitimate with no date of its own, so only a CUSTOM source with no date is
    // empty. Dropping a derived one would delete the element the moment the sale's expiry was cleared.
    if (element.source === "custom" && !element.date) return null;
    return { id: element.id, type: "event_date", source: element.source || "auto",
             ...(element.source === "custom" ? { date: Number(element.date) } : {}),
             timezone: element.timezone || undefined,
             show_time: element.show_time !== false,
             presentation: element.presentation || "band",
             label: element.label || undefined, icon: element.icon || undefined };
  }
  if (element.type === "info_cards") {
    const items = (element.items || [])
      .filter((item) => (item.title || "").trim() || (item.body || "").trim())
      .map((item) => ({ title: (item.title || "").trim(), body: (item.body || "").trim() || undefined,
                        label: (item.label || "").trim() || undefined,
                        icon: (item.icon || "").trim() || undefined,
                        badge: (item.badge || "").trim() || undefined,
                        ...(item.featured ? { featured: true } : {}) }));
    if (!items.length) return null;
    return { id: element.id, type: "info_cards", heading: element.heading || undefined,
             presentation: element.presentation || "numbered",
             ...(element.crooked_badges ? { crooked_badges: true } : {}), items };
  }
  if (element.type === "photo") {
    const images = (element.images || [])
      .filter((image) => (image.url || "").trim())
      .map((image) => ({ url: image.url.trim(), crop: image.crop || undefined,
                         caption: (image.caption || "").trim() || undefined,
                         alt: (image.alt || "").trim() || undefined }));
    if (!images.length) return null;   // nothing to show; same rule as an empty testimonials list
    return { id: element.id, type: "photo", heading: element.heading || undefined,
             ...(element.side_by_side ? { side_by_side: true } : {}), images };
  }
  if (element.type === "testimonials") {
    const items = (element.items || []).filter((item) => (item.quote || "").trim());
    if (!items.length) return null;
    return { id: element.id, type: "testimonials", heading: element.heading || undefined,
      items: items.map((item) => ({ quote: item.quote, author: item.author || undefined, role: item.role || undefined, avatar_url: item.avatar_url || undefined })) };
  }
  if (element.type === "rating") {
    return { id: element.id, type: "rating", value: Number(element.value || 0), count: Number(element.count || 0), label: element.label || undefined };
  }
  if (element.type === "client_marquee") {
    // An entry needs a name OR an image — the old filter required an image and silently dropped text.
    const logos = (element.logos || []).filter((l) => (l.name || "").trim() || (l.image_url || "").trim());
    if (!logos.length) return null;
    const scroll = element.scroll === "always" || element.scroll === "never" ? element.scroll : "auto";
    const seconds = Math.max(3, Math.min(60, Number(element.scroll_seconds) || 30));
    return { id: element.id, type: "client_marquee", heading: element.heading || undefined,
      logos: logos.map((l) => ({ name: l.name || "", image_url: l.image_url || undefined })),
      ...(scroll !== "auto" ? { scroll } : {}),
      ...(seconds !== 30 ? { scroll_seconds: seconds } : {}),
      ...(element.logo_backing === "none" ? { logo_backing: "none" } : {}) };
  }
  if (element.type === "faq") {
    const items = (element.items || []).filter((item) => item.question && item.answer);
    if (!items.length) return null;
    return {
      id: element.id,
      type: "faq",
      heading: formatHeadline(element.heading || "") || "Frequently Asked Questions",
      // Written only when OFF. Absent means on, which is what lets a page gain the behaviour on its next
      // publish rather than needing every FAQ re-edited.
      ...(element.one_at_a_time === false ? { one_at_a_time: false } : {}),
      items: items.map((item) => ({ question: formatHeadline(item.question || ""), answer: item.answer })),
    };
  }
  if (element.type === "product_details") {
    return { id: element.id, type: "product_details" };   // content is the current target (offer-driven)
  }
  if (element.type === "social_links") {
    // Its OWN links if the tenant typed any, otherwise none at all -- and "none" is what tells the renderer
    // to fall back to the Site's organization.same_as. Absent rather than empty on purpose: an empty array
    // would be indistinguishable from "override with nothing", which is a page showing no links at all.
    const items = (element.items || []).filter((item) => (item.url || "").trim());
    return {
      id: element.id,
      type: "social_links",
      heading: formatHeadline(element.heading || "") || undefined,
      items: items.length ? items.map((item) => ({ url: item.url.trim() })) : undefined,
    };
  }
  if (element.type === "post_registration_offer") {
    return {
      id: element.id,
      type: "post_registration_offer",
      headline: formatHeadline(element.headline || "") || undefined,
      subheadline: (element.subheadline || "").trim() || undefined,
      claim_label: (element.claim_label || "").trim() || undefined,
      decline_label: (element.decline_label || "").trim() || undefined,
    };
  }
  if (element.type === "tip_jar") {
    // Re-resolve on SAVE, not just at choose-time: a tip button pointing at a page whose slug or domain
    // moved is a dead end the tenant never sees, because they are not the ones tapping it.
    const destination = element.destination || "other";
    const page = destination === "junior_bay"
      ? pages.value.find((candidate) => candidate.page_id === element.page_id)
      : null;
    const url = (
      destination === "junior_bay" ? (page ? pageUrl(page) : "")
      : destination === "other" ? (element.url || "").trim()
      : tipDestinationUrl(destination, element.handle)
    ).trim();
    // No URL, no button. An element that renders a dead control is worse than one that renders nothing.
    if (!url) return null;
    return {
      id: element.id,
      type: "tip_jar",
      heading: formatHeadline(element.heading || "") || undefined,
      url,
      // Recorded so the builder can reopen the choice as the tenant made it. The RENDERER reads none of
      // this -- it only ever reads `url`, which is the one field that has to be right.
      destination,
      handle: (element.handle || "").trim() || undefined,
      page_id: destination === "junior_bay" ? (element.page_id || undefined) : undefined,
      label: (element.label || "").trim() || undefined,
      note: (element.note || "").trim() || undefined,
    };
  }
  if (element.type === "link_cards") {
    // A card needs somewhere to go AND something to call it; either alone is not a card.
    const items = (element.items || []).filter((item) => (item.url || "").trim() && (item.label || "").trim());
    if (!items.length) return null;
    return {
      id: element.id,
      type: "link_cards",
      heading: formatHeadline(element.heading || "") || undefined,
      items: items.map((item) => ({
        url: item.url.trim(),
        label: formatHeadline(item.label || ""),
        description: (item.description || "").trim() || undefined,
        image: (item.image_url || "").trim() || undefined,
      })),
    };
  }
  if (element.type === "page_ribbon") {
    if (!(element.headline || "").trim() && !(element.body || "").trim()) return null;
    const theme = element.theme && element.theme.bg ? element.theme : undefined;
    const cta = element.cta || {};
    return { id: element.id, type: "page_ribbon",
      purpose: element.purpose || "custom",
      presentation: element.presentation || "image_left",
      // centered has no image slot, so the URL is not carried into a document that will ignore it
      image_url: element.presentation === "centered" ? undefined : (element.image_url || undefined),
      // Follows the image: a crop without the image it was framed against means nothing.
      image_crop: element.presentation === "centered" ? undefined : (element.image_crop || undefined),
      eyebrow: element.eyebrow || undefined,
      headline: element.headline || undefined,
      body: element.body || undefined,
      ...ribbonCta(cta),
      theme };
  }
  if (element.type === "video") {
    if (!(element.url || "").trim()) return null;  // nothing to show
    return { id: element.id, type: "video", url: element.url.trim(),
      heading: (element.heading || "").trim() || undefined,
      caption: (element.caption || "").trim() || undefined,
      poster: (element.poster || "").trim() || undefined,
      aspect: Number(element.aspect) || undefined,
      // Omitted when off, the way every other optional field here is: an absent key and `false` mean the
      // same thing to the renderer, and only one of them adds weight to every stored document.
      autoplay: element.autoplay || undefined,
      hide_controls: element.hide_controls || undefined };
  }
  if (element.type === "before_after") {
    // One image is not a comparison, so an incomplete pair is dropped rather than half-rendered.
    if (!(element.before_url || "").trim() || !(element.after_url || "").trim()) return null;
    return { id: element.id, type: "before_after",
      heading: (element.heading || "").trim() || undefined,
      before_url: element.before_url, after_url: element.after_url,
      before_crop: element.before_crop || undefined, after_crop: element.after_crop || undefined,
      before_label: (element.before_label || "").trim() || undefined,
      after_label: (element.after_label || "").trim() || undefined,
      ratio: Number(element.ratio) || undefined, start: Number(element.start) };
  }
  if (element.type === "numbered_list") {
    // Plain strings, capped the way the renderer caps them so the document cannot carry more than shows.
    const items = (element.items || []).map((i) => (i || "").trim()).filter(Boolean).slice(0, 12);
    if (!items.length) return null;
    return { id: element.id, type: "numbered_list", heading: element.heading || undefined, items };
  }
  if (element.type === "quote") {
    if (!(element.text || "").trim()) return null;
    const theme = element.theme && element.theme.bg ? element.theme : undefined;
    return { id: element.id, type: "quote", text: element.text,
      title: element.title || undefined, image_url: element.image_url || undefined,
      attribution: element.attribution || undefined,
      ...(element.style === "fancy" ? { style: "fancy" } : {}), theme };
  }
  if (element.type === "bragging_points") {
    const items = (element.items || []).filter((i) => (i.value || "").trim() || (i.label || "").trim());
    if (!items.length) return null;
    const theme = element.theme && element.theme.bg ? element.theme : undefined;
    return { id: element.id, type: "bragging_points", heading: element.heading || undefined,
      items: items.map((i) => ({ value: i.value || "", label: i.label || "" })), theme };
  }
  if (element.type === "author_bio") {
    if (!element.photo_url && !element.name && !element.headline && !element.body) return null;
    const theme = element.theme && element.theme.bg ? element.theme : undefined;
    return { id: element.id, type: "author_bio", photo_url: element.photo_url || undefined,
      // The crop is part of the image, not decoration: dropping it here left the cropper working
      // in the Live Preview and forgotten on save (2026-10-12).
      image_crop: element.image_crop || undefined,
      name: element.name || undefined, headline: formatHeadline(element.headline || "") || undefined,
      body: element.body || undefined, theme };
  }
  if (element.type === "price_highlight") {
    // Never null: the NUMBERS come from the offer, so this section is meaningful even with no copy at all.
    // The empty-check other elements use would wrongly drop it.
    return { id: element.id, type: "price_highlight",
      main_text: element.main_text || undefined, subtext: element.subtext || undefined };
  }
  if (element.type === "coupon") {
    // Dropped only when there is no CODE: a coupon without one cannot be redeemed, and the renderer
    // returns "" for it anyway, so persisting it would leave an invisible section in the document.
    if (!element.code) return null;
    return { id: element.id, type: "coupon", coupon_id: element.coupon_id || undefined,
      code: element.code, value_text: element.value_text || undefined,
      headline: element.headline || undefined, terms: element.terms || undefined,
      cta_label: element.cta_label || undefined, destination_url: element.destination_url || undefined,
      // The picture, which this serializer never carried: the editor showed a Picture field and the save
      // dropped it, so nothing a tenant typed there ever reached the page (found 2026-10-15).
      style: element.style && element.style !== "modern" ? element.style : undefined,
      image_source: element.image_source === "hero" || element.image_source === "upload"
        ? element.image_source : undefined,
      ...(element.image_source === "upload"
        ? { image_url: element.image_url || undefined, image_crop: element.image_crop || undefined }
        : {}),
      expires_at: element.expires_at || undefined };
  }
  if (element.type === "reviews") {
    return { id: element.id, type: "reviews", heading: element.heading || undefined };
  }
  if (element.type === "related_products") {
    return { id: element.id, type: "related_products", heading: element.heading || undefined };  // cards resolved at publish
  }
  return null;
}

// Rebuild the editable element list from an existing page's sections (round-trip on edit).
function elementsFromPage(sections) {
  const elements = [];
  // KEEP the saved section id. `sectionOrderKey` keys a REPEATABLE type by its id, so regenerating one
  // here silently invalidated every order the tenant had dragged: `section_order` still named the old id,
  // nothing matched it, and the page fell back to the baseline the next time it was opened. Non-repeatable
  // types key by TYPE and never noticed, which is why this survived.
  //
  // A legacy content_block section can hold several blocks and becomes several elements; the first keeps
  // the section's id and the rest get fresh ones, so ids stay unique. `seen` also covers a document that
  // somehow carries a duplicate id, where two elements sharing one would break both the drag keys and
  // Vue's list keys.
  const seen = new Set();
  const keepId = (section) => {
    const id = section?.id;
    if (id && !seen.has(id)) {
      seen.add(id);
      return id;
    }
    return localId("el");
  };
  for (const section of sections || []) {
    if (section.type === "content_block") {
      for (const block of section.blocks || []) {
        elements.push({ id: keepId(section), type: "content_block", title: block.title || "", text: block.text || "", image_url: block.image_url || "", image_crop: block.image_crop || null, centered: Boolean(section.centered), divider: Boolean(section.divider) });
      }
    } else if (section.type === "event_date") {
      elements.push({ id: keepId(section), type: "event_date", source: section.source || "auto",
        date: Number(section.date) || 0,
        timezone: section.timezone || "", show_time: section.show_time !== false,
        presentation: section.presentation || "band",
        label: section.label || "", icon: section.icon || "" });
    } else if (section.type === "info_cards") {
      elements.push({ id: keepId(section), type: "info_cards", heading: section.heading || "",
        presentation: section.presentation || "numbered",
        crooked_badges: Boolean(section.crooked_badges),
        items: (section.items || []).map((item) => ({ label: item.label || "", icon: item.icon || "",
                                                      title: item.title || "", body: item.body || "",
                                                      badge: item.badge || "", featured: Boolean(item.featured) })) });
    } else if (section.type === "photo") {
      elements.push({ id: keepId(section), type: "photo", heading: section.heading || "",
        side_by_side: Boolean(section.side_by_side),
        images: (section.images || []).map((image) => ({ url: image.url || "", crop: image.crop || null,
                                                         caption: image.caption || "", alt: image.alt || "" })) });
    } else if (section.type === "testimonials") {
      elements.push({ id: keepId(section), type: "testimonials", heading: section.heading || "",
        items: (section.items || []).map((item) => ({ quote: item.quote || "", author: item.author || "", role: item.role || "", avatar_url: item.avatar_url || "" })) });
    } else if (section.type === "page_ribbon") {
      elements.push({ id: keepId(section), type: "page_ribbon",
        purpose: section.purpose || "custom", presentation: section.presentation || "image_left",
        image_url: section.image_url || "", image_crop: section.image_crop || null,
        eyebrow: section.eyebrow || "",
        headline: section.headline || "", body: section.body || "",
        cta: { label: section.cta?.label || "", action: section.cta?.action || "redirect",
               page_id: section.cta?.page_id || "", target: section.cta?.target || "",
               asset: section.cta?.asset || null,
               collect_email: Boolean(section.cta?.collect_email),
               collect_phone: Boolean(section.cta?.collect_phone) },
        theme: section.theme ? { ...section.theme } : {} });
    } else if (section.type === "video") {
      elements.push({ id: keepId(section), type: "video", url: section.url || "",
        heading: section.heading || "", caption: section.caption || "", poster: section.poster || "",
        aspect: Number(section.aspect) || 1.7777777778,
        autoplay: Boolean(section.autoplay), hide_controls: Boolean(section.hide_controls) });
    } else if (section.type === "before_after") {
      elements.push({ id: keepId(section), type: "before_after", heading: section.heading || "",
        before_url: section.before_url || "", after_url: section.after_url || "",
        before_crop: section.before_crop || null, after_crop: section.after_crop || null,
        before_label: section.before_label || "Before", after_label: section.after_label || "After",
        ratio: Number(section.ratio) || 1.3333333333,
        start: Number.isFinite(Number(section.start)) ? Number(section.start) : 50 });
    } else if (section.type === "numbered_list") {
      elements.push({ id: keepId(section), type: "numbered_list", heading: section.heading || "",
        items: (section.items || []).map((i) => String(i || "")) });
    } else if (section.type === "quote") {
      elements.push({ id: keepId(section), type: "quote", text: section.text || "",
        title: section.title || "", image_url: section.image_url || "",
        attribution: section.attribution || "", style: section.style === "fancy" ? "fancy" : "minimal",
        theme: section.theme ? { ...section.theme } : {} });
    } else if (section.type === "bragging_points") {
      elements.push({ id: keepId(section), type: "bragging_points", heading: section.heading || "",
        items: (section.items || []).map((i) => ({ value: i.value || "", label: i.label || "" })),
        theme: section.theme ? { ...section.theme } : {} });
    } else if (section.type === "author_bio") {
      elements.push({ id: keepId(section), type: "author_bio", photo_url: section.photo_url || "",
        image_crop: section.image_crop || null,
        name: section.name || "", headline: section.headline || "", body: section.body || "",
        theme: section.theme ? { ...section.theme } : {} });
    } else if (section.type === "price_highlight") {
      elements.push({ id: keepId(section), type: "price_highlight",
        main_text: section.main_text || "", subtext: section.subtext || "" });
    } else if (section.type === "coupon") {
      elements.push({ id: keepId(section), type: "coupon", coupon_id: section.coupon_id || "",
        code: section.code || "", value_text: section.value_text || "", headline: section.headline || "",
        terms: section.terms || "", cta_label: section.cta_label || "",
        destination_url: section.destination_url || "", expires_at: section.expires_at ?? null,
        style: section.style || "modern",
        image_source: section.image_source === "hero" || section.image_source === "upload"
          ? section.image_source : "none",
        image_url: section.image_url || "", image_crop: section.image_crop || null });
    } else if (section.type === "reviews") {
      elements.push({ id: keepId(section), type: "reviews", heading: section.heading || "" });
    } else if (section.type === "rating") {
      elements.push({ id: keepId(section), type: "rating", value: section.value ?? 5, count: section.count ?? 0, label: section.label || "" });
    } else if (section.type === "client_marquee") {
      elements.push({ id: keepId(section), type: "client_marquee", heading: section.heading || "",
        logos: (section.logos || []).map((l) => ({ name: l.name || "", image_url: l.image_url || "" })),
        scroll: section.scroll === "always" || section.scroll === "never" ? section.scroll : "auto",
        scroll_seconds: Number(section.scroll_seconds) || 30,
        logo_backing: section.logo_backing === "none" ? "none" : "card" });
    } else if (section.type === "faq") {
      elements.push({ id: keepId(section), type: "faq", heading: section.heading || "Frequently Asked Questions",
        one_at_a_time: section.one_at_a_time !== false,
        items: (section.items || []).map((item) => ({ question: item.question || "", answer: item.answer || "" })) });
    } else if (section.type === "product_details") {
      elements.push({ id: keepId(section), type: "product_details" });
    } else if (section.type === "related_products") {
      elements.push({ id: keepId(section), type: "related_products", heading: section.heading || "Related products" });
    } else if (section.type === "post_registration_offer") {
      elements.push({
        id: keepId(section), type: "post_registration_offer",
        headline: section.headline || "", subheadline: section.subheadline || "",
        claim_label: section.claim_label || "", decline_label: section.decline_label || "",
      });
    } else if (section.type === "tip_jar") {
      elements.push({
        id: keepId(section), type: "tip_jar", heading: section.heading || "",
        // A page saved before the picker existed has a URL and no destination: read it as "Another link",
        // which is exactly what it was, rather than silently reassigning it to a platform.
        destination: section.destination || "other",
        handle: section.handle || "",
        page_id: section.page_id || "",
        url: section.url || "", label: section.label || "Leave a tip", note: section.note || "",
      });
    } else if (section.type === "social_links") {
      elements.push({ id: keepId(section), type: "social_links", heading: section.heading || "",
        items: (section.items || []).map((item) => ({ url: item.url || "" })) });
    } else if (section.type === "link_cards") {
      // `image` on the wire, `image_url` in the form — the upload helper writes image_url, and every other
      // element in this builder spells it that way.
      elements.push({ id: keepId(section), type: "link_cards", heading: section.heading || "",
        items: (section.items || []).map((item) => ({
          url: item.url || "", label: item.label || "",
          description: item.description || "", image_url: item.image || "",
        })) });
    }
  }
  return elements;
}

async function onBuilderOfferChange() {
  const offer = builderOffer.value;
  if (!offer) return;
  loadOfferObjections(offer.offer_id);  // not awaited: seeding is for a LATER click
  // The offer's presentation (name/description/hero/prices) resolves against products+services;
  // ensure they're loaded before seeding so defaults come from the offer contract, not fallbacks.
  await ensureCatalogLoaded();
  builder.offerName = offer.name || "";
  if (!builder.name) builder.name = `${offer.name || "Offer"} Landing Page`;
  if (!builder.slug) builder.slug = slugify(offer.slug || offer.name || builder.page_id);
  // A listicle sells several distinct products, so seeding the hero with ONE product's copy makes it wrong on
  // every other slide. Leave the hero blank instead — the renderer makes it target-bound (each product's own
  // name/description, swapped per slide). Other offer types seed the single product's copy as before.
  if (deriveOfferType(offer) !== "listicle") {
    builder.headline = formatHeadline(offerHeadline(offer) || builder.headline || builder.name);
    builder.subheadline = offerDescription(offer) || builder.subheadline || "Choose your option and continue.";
  }
  // Leave SEO title/description blank by default so the renderer derives them live (the fields show the
  // derived default as a placeholder). Only a tenant edit is stored.
  if (!builder.seo_image) builder.seo_image = offerImage(offer);
  // A listicle's hero carousel IS the product images — auto-fill the hero media field with one per item.
  if (deriveOfferType(offer) === "listicle") {
    const productImages = conversionTargets.value.map((target) => target.hero_image).filter(Boolean);
    if (productImages.length) builder.hero_media_text = productImages.join("\n");
  } else if (!builder.hero_media_text && offerImage(offer)) {
    builder.hero_media_text = offerImage(offer);
  }
  // The offer is the page's contract: take the CTA label it snapshotted, falling back to a sensible default.
  builder.cta_label = offer.presentation?.cta?.label || offer.presentation?.cta_label
    || ctaLabelDefault.value;
  builder.template = "universal_bundle";
  builder.preset = builder.preset || "clean-slate";
}

async function editOfferlessPage(page) {
  const sections = page.sections || [];
  const brandHero = sections.find((s) => s && s.type === "brand_hero");
  const catalog = sections.find((s) => s && s.type === "catalog_grid");
  const profile = sections.find((s) => s && s.type === "seller_profile");

  // The grid embeds a Collection (its source of truth). Load it to determine kind (category vs storefront) and
  // restore the grid config. A legacy INLINE grid (pre-migration) has no collection_id — read its inline config;
  // saving then mints a Collection and migrates the page (plans/SITE_COLLECTIONS.md P1e).
  collectionsStore.ensureLoaded();  // populate the list so the "use an existing collection" picker has options
  const collection = catalog?.collection_id ? await collectionsStore.get(catalog.collection_id).catch(() => null) : null;
  const kind = profile ? "profile"
    : collection ? (collection.rule === "category" ? "category" : "storefront")
    : (catalog?.category ? "category" : "storefront");

  resetWizard();
  form.pageKind = kind;
  form.page_id = page.page_id;
  form.name = page.name || "";
  form.slug = page.route?.slug || "";
  // Restore the store-name mode: a saved headline matching a business brand edits as a brand selection.
  const savedHeadline = brandHero?.headline || "";
  if (savedHeadline && storeBrands.value.includes(savedHeadline)) {
    form.storefront.nameMode = "brand";
    form.storefront.brand = savedHeadline;
  } else {
    form.storefront.nameMode = "custom";
    form.storefront.headline = savedHeadline;
  }
  form.storefront.tagline = brandHero?.tagline || "";
  form.storefront.logo_url = brandHero?.logo_url || "";
  form.storefront.collection_id = catalog?.collection_id || "";
  if (collection) {
    form.storefront.heading = collection.presentation?.heading || catalog?.heading || "";
    if (kind === "category") form.categoryKey = collection.category || "";
    else {
      form.storefront.autoFill = collection.rule === "all";
      form.storefront.items = collection.rule === "manual" ? [...(collection.members || [])] : [];
      // A storefront embedding a collection SHARED by other pages edits it by reference (source=existing), so a
      // tweak here can't silently rewrite what those other pages show; a 1:1 owned collection stays inline.
      if (collectionUsageCount(collection.collection_id) > 1) {
        form.storefront.source = "existing";
        form.storefront.existingCollectionId = collection.collection_id;
      }
    }
  } else {
    form.storefront.heading = catalog?.heading || profile?.heading || "";
    form.categoryKey = catalog?.category || "";
  }
  editingOfferlessOriginal.value = { ...page };
  wizardOpen.value = true;
  // Straight to Details: step 2 is now the GOAL step, which is a CREATE-time question (P3). The goal of
  // an existing page is changed in the builder's Page Settings, and re-asking it here would also re-run
  // the seeding on a page whose content the tenant already owns.
  wizardStep.value = 3;
  try {
    await ensureCatalogLoaded();
    if (kind === "category") await ensureProductsLoaded();
  } catch (err) {
    wizardError.value = err.message || "Failed to load catalog.";
  }
  // Legacy inline storefront: map the stored {offer_id} items back to page_ids for the picker (needs pages loaded).
  if (kind === "storefront" && !collection) {
    form.storefront.autoFill = catalog?.scope === "all";
    const pageByOffer = new Map((pages.value || []).filter((p) => p.offer_id).map((p) => [p.offer_id, p.page_id]));
    form.storefront.items = (catalog?.items || []).map((it) => pageByOffer.get(it.offer_id)).filter(Boolean);
  }
}

function editPage(page) {
  openMenuId.value = "";
  // Every page kind opens in the builder now, offer-less ones included (plans/OFFERLESS_PAGES_IN_BUILDER.md
  // P2). This used to reroute a storefront / category / store-profile page into the create WIZARD, which
  // offered a store name, a tagline, a logo and a grid heading and no way to write a single sentence -- so
  // those pages sat at 5-15 words and the publisher demoted every one of them to noindex, with the warning
  // that says so unreachable because it only surfaces through the builder's preview.
  //
  // The wizard still CREATES them: picking a Site, a kind and a collection is a good creation flow and is
  // not what was broken. `editOfferlessPage` is kept for the grid-membership edit it still owns.
  populateBuilderFromPage(page);
  loadPageNumbers(page.page_id);
  loadOfferObjections(page.offer_id);
  trackedLabel.value = "";
  trackedCopied.value = false;
  builderExistingPageId.value = page.page_id;
  builderOriginalPage.value = { ...page };
  builderOpen.value = true;
  builderFormHidden.value = false;
}

function requestArchivePage(page) {
  openMenuId.value = "";
  pendingArchivePage.value = page;
}

// Clone a page into a fresh draft: new page_id, "(Copy)" name, a distinct slug, and unattached from any
// Site (the copy is the tenant's to place). Same env — cross-environment copy is a separate action.
async function duplicatePage(page) {
  openMenuId.value = "";
  const now = Math.floor(Date.now() / 1000);
  const copy = cleanObject({
    ...page,
    page_id: localId("page"),
    name: `${page.name || "Landing page"} (Copy)`,
    route: { ...(page.route || {}), slug: slugify(`${page.route?.slug || page.name || "page"}-copy`) },
    status: "draft",
    published_at: null,
    revision: 1,
    created_at: now,
    updated_at: now,
  });
  saving.value = true;
  error.value = "";
  message.value = "";
  try {
    const body = await apiRequest("/pages", { method: "POST", body: copy });
    const saved = body.page || copy;
    pages.value = [saved, ...pages.value.filter((p) => p.page_id !== saved.page_id)];
    message.value = `Duplicated as “${saved.name}” (draft, no Site).`;
  } catch (err) {
    error.value = err.message || "Failed to duplicate the page.";
  } finally {
    saving.value = false;
  }
}

// ---- Copy a page (and its catalog) to the other environment (plans/COPY_TO_ENVIRONMENT.md) ----
const targetEnv = computed(() => getOtherEnvironment());
const targetEnvLabel = computed(() => (targetEnv.value === "live" ? "Live" : "Test"));
const copyBusy = ref(false);
const copyError = ref("");
const copyPlan = ref(null);  // { page, offerDocs, productDocs, existingTarget, hasServices, collectionIds }

async function copyPageToEnvironment(page) {
  openMenuId.value = "";
  copyError.value = "";
  copyBusy.value = true;
  try {
    await ensureCatalogLoaded().catch(() => {});
    const { offerDocs, productDocs, hasServices, collectionIds, couponIds } = await resolvePageDeps(page, { offerCache: offers.value, productCache: products.value });
    // Pre-flight the target PAGE (drives the draft-vs-keep-published rule + overwrite messaging).
    const existingTarget = await apiRequest(`/pages/${encodeURIComponent(page.page_id)}`, { mode: targetEnv.value })
      .then((b) => b.page).catch(() => null);
    copyPlan.value = { page, offerDocs, productDocs, existingTarget, hasServices, collectionIds, couponIds };
  } catch (err) {
    copyError.value = err.message || "Couldn't prepare the copy.";
  } finally {
    copyBusy.value = false;
  }
}

async function executeCopy() {
  const plan = copyPlan.value;
  if (!plan) return;
  const env = targetEnv.value;
  copyError.value = "";
  copyBusy.value = true;
  try {
    // Bottom-up so references resolve in the target: products -> offer(s) -> page.
    await copyCatalogToEnv(plan.productDocs, plan.offerDocs, env);
    await apiRequest("/pages", { method: "POST", body: pageForTarget(plan.page, plan.existingTarget, env), mode: env });
    const n = plan.productDocs.length;
    message.value = `Copied “${plan.page.name}”${plan.offerDocs.length ? ` + its offer and ${n} product${n === 1 ? "" : "s"}` : ""} to ${targetEnvLabel.value}.`;
    copyPlan.value = null;
  } catch (err) {
    copyError.value = err.message || "Copy failed. Some items may have been copied; re-run to finish.";
  } finally {
    copyBusy.value = false;
  }
}

// When the dashboard publishes a page that embeds a manual collection, the server auto-publishes that collection's
// draft members (the cascade in runtime/publishing.py). That runs asynchronously via the publish stream, so those
// members keep showing DRAFT in this list until a manual reload. Reflect it optimistically — mark the collection's
// draft members published locally now. A reload reconciles from the server (the source of truth); this only clears
// the transient stale badge, mirroring the cascade's deterministic rule (manual collection → its draft members).
async function reflectCascadedMembers(savedPage) {
  if (!savedPage || savedPage.status !== "published") return;
  const memberIds = new Set();
  for (const section of savedPage.sections || []) {
    if (section?.type !== "catalog_grid" || !section.collection_id) continue;
    const collection = await collectionsStore.get(section.collection_id).catch(() => null);
    if (collection?.rule === "manual") (collection.members || []).forEach((id) => memberIds.add(String(id)));
  }
  if (!memberIds.size) return;
  const now = Math.floor(Date.now() / 1000);
  pages.value = pages.value.map((p) =>
    memberIds.has(p.page_id) && p.status === "draft"
      ? { ...p, status: "published", published_at: p.published_at || now }
      : p);
}

async function publishPage(page) {
  openMenuId.value = "";
  const publishedPage = applyPageStatus(page, "published");
  saving.value = true;
  error.value = "";
  message.value = "";
  try {
    const body = await apiRequest("/pages", { method: "POST", body: publishedPage });
    const saved = body.page || publishedPage;
    pages.value = pages.value.map((item) => item.page_id === saved.page_id ? saved : item);
    await reflectCascadedMembers(saved);  // reflect the server-side draft-member cascade in the list badges
    const attachedTo = await ensureSiteAttachmentOnPublish(saved);
    message.value = attachedTo
      ? `${saved.name || "Landing page"} was published and attached to ${attachedTo}.`
      : `${saved.name || "Landing page"} was published.`;
  } catch (err) {
    error.value = err.message || "Failed to publish landing page.";
  } finally {
    saving.value = false;
  }
}

async function togglePagePublished(page) {
  if (page.status === "published") return unpublishPage(page);
  return publishPage(page);
}

async function unpublishPage(page) {
  openMenuId.value = "";
  const unpublishedPage = applyPageStatus(page, "draft");
  saving.value = true;
  error.value = "";
  message.value = "";
  try {
    const body = await apiRequest("/pages", { method: "POST", body: unpublishedPage });
    const saved = body.page || unpublishedPage;
    pages.value = pages.value.map((item) => item.page_id === saved.page_id ? saved : item);
    message.value = `${saved.name || "Landing page"} was unpublished.`;
  } catch (err) {
    error.value = err.message || "Failed to unpublish landing page.";
  } finally {
    saving.value = false;
  }
}

async function removePage() {
  if (!pendingArchivePage.value) return;
  const page = pendingArchivePage.value;
  saving.value = true;
  error.value = "";
  message.value = "";
  try {
    // A page leaving the catalog must also leave its Site, or the Site's route map is left pointing at a
    // gone/stale page — a phantom slug, or a homepage that 404s on the custom domain. Detach first so the
    // Site stays consistent even if the archive/delete below fails.
    const site = siteForPage(page);
    if (site) await sitesStore.detachPage(site.site_id, page.page_id, page.tenant_id);
    if (page.status === "published") {
      const archivedPage = applyPageStatus(page, "archived");
      const body = await apiRequest("/pages", { method: "POST", body: archivedPage });
      const saved = body.page || archivedPage;
      pages.value = pages.value.map((item) => item.page_id === saved.page_id ? saved : item);
      message.value = `${saved.name || "Landing page"} was archived.`;
    } else {
      await apiRequest(`/pages/${encodeURIComponent(page.page_id)}`, { method: "DELETE" });
      pages.value = pages.value.filter((item) => item.page_id !== page.page_id);
      message.value = `${page.name || "Landing page"} was deleted.`;
    }
    pendingArchivePage.value = null;
  } catch (err) {
    error.value = err.message || "Failed to remove landing page.";
  } finally {
    saving.value = false;
  }
}

function applyPageStatus(page, statusOverride = "") {
  if (!statusOverride) return { ...page };
  const now = Math.floor(Date.now() / 1000);
  return {
    ...page,
    status: statusOverride,
    published_at: statusOverride === "published" ? (page.published_at || now) : page.published_at,
    archived_at: statusOverride === "archived" ? now : page.archived_at,
    updated_at: now,
  };
}

function servicePricesOf(service) {
  if (Array.isArray(service?.prices) && service.prices.length) return service.prices;
  return service?.price ? [{ price_id: `svcprice_${service.service_id}`, ...service.price }] : [];
}

function normalizedPriceCard(priceRecord, option, model, item, displayIndex) {
  const unitAmount = Number(priceRecord.unit_amount || 0);
  const compareAt = Number(priceRecord.compare_at_unit_amount || 0);
  const calculatedSavings = compareAt > unitAmount && unitAmount > 0
    ? Math.round(((compareAt - unitAmount) / compareAt) * 100)
    : 0;
  return {
    price_id: option?.price_id || priceRecord.price_id || item.price_id,
    label: option?.label || item.display_label || priceRecord.label || model.name || "Option",
    description: option?.description || priceRecord.description || model.description || "",
    badge: option?.badge || "",
    image_url: option?.image_url || priceRecord.image_url || model.image || "",
    unit_amount: unitAmount,
    compare_at_unit_amount: compareAt,
    savings_pct: Number(option?.savings_pct || priceRecord.savings_pct || calculatedSavings || 0),
    currency: priceRecord.currency || "usd",
    quantity: option ? landingPagePriceQuantity(priceRecord, option) : Number(item.quantity || 1),
    display_index: displayIndex,
  };
}

// Single normalization: shape any offer item (product, service, or a future type) into a uniform
// presentation model { type, id, name, description, image, priceCards[] }. Everything else in the
// builder consumes these models and stays blind to the underlying object type — the offer is the
// contract. To support a new item type, add a branch here and nothing else changes.
function offerItemModels(offer) {
  const items = Array.isArray(offer?.items) ? offer.items : [];
  const models = [];
  let displayIndex = 0;
  for (const item of items) {
    let model = null;
    if (item.service_id) {
      const service = servicesById.value.get(item.service_id);
      if (!service) continue;
      model = { type: "service", id: item.service_id, name: service.name || "", description: service.description || "", image: service.presentation?.hero_image_url || "", priceCards: [] };
      const prices = servicePricesOf(service);
      const price = prices.find((candidate) => candidate.price_id === item.price_id) || prices[0];
      if (price && isLandingPagePrice(price)) {
        model.priceCards.push(normalizedPriceCard(price, null, model, item, displayIndex));
        displayIndex += 1;
      }
    } else if (item.product_id) {
      const product = productsById.value.get(item.product_id);
      if (!product) continue;
      model = { type: "product", id: item.product_id, name: product.name || "", description: product.description || "", image: product.images?.[0] || "", priceCards: [] };
      for (const option of item.selectable_prices || []) {
        const price = (product.prices || []).find((candidate) => candidate.price_id === option.price_id);
        if (!price || !isLandingPagePrice(price)) continue;
        model.priceCards.push(normalizedPriceCard(price, option, model, item, displayIndex));
        displayIndex += 1;
      }
    }
    if (model) models.push(model);
  }
  return models;
}

// --- Offer presentation contract: the fields the landing page derives from any offer by default ---
function offerImage(offer) {
  return offer?.presentation?.image_url || offer?.presentation?.hero_image_url || offerItemModels(offer)[0]?.image || "";
}

// A stored hero field, or undefined when it says exactly what the renderer would derive. A listicle keeps
// nothing at all: its hero is target-bound and swaps per slide, so any fixed copy is wrong on every slide
// but one.
function heroOverride(typed, derived) {
  if (isListicleOffer.value) return "";
  const value = String(typed || "").trim();
  if (!value || value === String(derived || "").trim()) return undefined;
  return value;
}

function offerHeadline(offer) {
  return offer?.presentation?.headline || offer?.name || "";
}

function offerDescription(offer) {
  return offer?.presentation?.subheadline || offerItemModels(offer)[0]?.description || "";
}

// The four landing-page copy fields get DISTINCT, product-derived defaults — never the internal offer
// label ("… Single Offer"). Live-derived (plans/LANDING_PAGE_DEFAULT_COPY.md): a tenant edit overrides;
// an untouched field falls back here.

// Brand shown on the page: the offer's picked brand, else the tenant's business name, else the product name.
// presentation.headline is the product-name snapshot stored on the offer — a robust last resort that needs
// no product fetch and is never the internal offer label.
function offerBrandDefault(offer) {
  return offer?.presentation?.brand
    || profileStore.businessName
    || offerProducts(offer)[0]?.name
    || offerItemModels(offer)[0]?.name
    || offer?.presentation?.headline
    || "";
}

// SEO <title> distinct from the H1: "<Product> | <Brand>" (brand = offer's pick / business name / platform).
// Mirrors the renderer's document_title so the placeholder matches what publishes.
function offerSeoTitleDefault(offer) {
  const name = offerProducts(offer)[0]?.name || offer?.presentation?.headline || "";
  const brand = offer?.presentation?.brand || profileStore.businessName || "Junior Bay";
  return name ? `${name} | ${brand}` : brand;
}

// Meta description: the offer subheadline (product description), trimmed — never the offer label.
function offerSeoDescriptionDefault(offer) {
  const text = offer?.presentation?.subheadline || offerProducts(offer)[0]?.description || "";
  return trimForMeta(text);
}

// Old code baked the internal offer label into page.seo (title = "… Single Offer Landing Page",
// description = product name). Treat those as non-overrides on load so the page re-derives — a genuine
// tenant title/description is kept.
function isAutoBakedSeoTitle(page) {
  const title = String(page?.seo?.title || "");
  return !title || /\bSingle Offer\b|\bBundle\b|Landing Page\s*$/i.test(title) || title === page?.name;
}

// Trim to a SERP-friendly length at a word boundary (no mid-word cut, no trailing punctuation).
function trimForMeta(text, max = 155) {
  const clean = String(text || "").replace(/\s+/g, " ").trim();
  if (clean.length <= max) return clean;
  return clean.slice(0, clean.lastIndexOf(" ", max) > 0 ? clean.lastIndexOf(" ", max) : max).replace(/[,;:\s]+$/, "");
}

// ONE answer to "is this offer lead-gen?". Four places asked it and three agreed: deriveOfferType --
// the one driving SECTION VISIBILITY -- read the offer alone, with no product fallback. An offer whose
// intent had to come from its product therefore got a lead-gen CTA and TRANSACTIONAL sections, which is
// a page wearing trust badges and a refund policy while selling nothing.
function offerIntent(offer) {
  return offer?.product_intent || offerProducts(offer)[0]?.product_intent || "transaction";
}

function offerProducts(offer) {
  const items = Array.isArray(offer?.items) ? offer.items : [];
  return items.map((item) => productsById.value.get(item.product_id)).filter(Boolean);
}

function offerIntentLabel(offer) {
  const intent = offerIntent(offer);
  return intent === "lead_gen" ? "Lead generation" : "Transaction";
}

function pageIntentLabel(page) {
  const offer = offers.value.find((item) => item.offer_id === page.offer_id);
  return offer ? offerIntentLabel(offer) : "Offer";
}

function productSummary(offer) {
  return (Array.isArray(offer?.items) ? offer.items : []).map((item) => item.product_id).filter(Boolean).join(", ");
}

function offerItemCount(offer) {
  return Array.isArray(offer?.items) ? offer.items.length : 0;
}

function itemCount(page) {
  const offer = offers.value.find((item) => item.offer_id === page.offer_id);
  return offerItemCount(offer) || "0";
}

// Every page uses the one universal_bundle template, so the template name is noise — show the PRESET
// (the tenant's actual visual choice: Trust Blue, Rose Minimalist, ...) instead.
function templateLabel(page) {
  const preset = page.theme?.preset || "";
  return universalBundlePresets.find((option) => option.value === preset)?.label
    || (preset ? preset : "Clean Slate");
}

function statusLabel(status) {
  return String(status || "draft").replace(/_/g, " ").toUpperCase();
}

function pagePathId(page) {
  return String(page.page_id || "").replace(/^\/+|\/+$/g, "");
}

// Test pages publish under a `test/` prefix so they never collide with the live promotion of the same page_id
// (plans/STRIPE_MODE_DECOUPLING.md P5); live pages keep the root key.
function modePrefix() {
  return getStripeMode() === "live" ? "" : "test/";
}

function artifactPageUrl(page) {
  const pageId = pagePathId(page).split("/").map(encodeURIComponent).join("/");
  return `${getPagesBaseUrl()}/${modePrefix()}${pageId}/index.html`;
}

function previewArtifactPageUrl(page) {
  const tenantId = encodeURIComponent(page.tenant_id || getTenantId());
  const pageId = pagePathId(page).split("/").map(encodeURIComponent).join("/");
  return `${getPreviewPagesBaseUrl()}/preview/${modePrefix()}${tenantId}/${pageId}/index.html`;
}

// Per-card pricing-view selection (Standard / Sale / Flash Sale) for the test viewer, keyed by page_id. The
// URL / Copy / Preview all follow the selected view, mirroring the builder's Live Preview toggle.
const cardViews = reactive({});
function cardViewOptions(page) {
  // Only the test viewer has /sale //flash-sale views, and only when the page enables that context.
  if (getStripeMode() !== "test" || !page.short_code) return [];
  const opts = [{ value: "standard", label: "Standard" }];
  if (page.sale?.enabled) opts.push({ value: "sale", label: "Sale" });
  if (page.flash_sale?.enabled) opts.push({ value: "flash_sale", label: "Flash Sale" });
  return opts;
}
function cardView(page) {
  const chosen = cardViews[page.page_id] || "standard";
  // If the chosen view was toggled off, fall back to Standard.
  return cardViewOptions(page).some((o) => o.value === chosen) ? chosen : "standard";
}
function setCardView(page, view) {
  cardViews[page.page_id] = view;
}

function pageUrl(page) {
  // A published, Site-attached page is served on the Site's navigable host — a verified custom domain or its
  // free platform host ({label}.jbay.uk / .jbay.be), which now resolves in BOTH environments. Prefer that real,
  // navigable store URL (Standard view) over the single-page test viewer, so links land on the actual store
  // where the buyer can navigate (plans/PLATFORM_HOSTNAME_SERVING.md P3).
  const view = cardView(page);
  if (page.status === "published" && view === "standard") {
    const siteUrl = sitePublicUrl(page);
    if (siteUrl) return siteUrl;
  }
  // Sale/Flash-Sale preview views + unattached/draft pages: the platform test viewer, keyed by short_code.
  const testHost = getTestPagesHost();  // {stage}-test.juniorbay.com from app_config
  if (testHost && getStripeMode() === "test" && page.short_code) {
    const seg = page.status === "published" ? "published" : "preview";
    const viewSeg = view === "sale" ? "/sale" : view === "flash_sale" ? "/flash-sale" : "";
    return `https://${testHost}/${seg}/${encodeURIComponent(page.short_code)}${viewSeg}`;
  }
  if (page.status === "published") return sitePublicUrl(page) || artifactPageUrl(page);
  return previewArtifactPageUrl(page);
}

function previewPageUrl(page) {
  return pageUrl(page);
}

// A preview link must be ABSOLUTE or not offered at all. `pageUrl` falls back to a path built from
// `pages_preview_base_url`, and that key was read here for as long as draft previews have existed while
// NOTHING ever wrote it into app_config (fixed 2026-10-12). It resolved to "", the path came out
// relative, and the browser opened it on the dashboard's own host where the SPA router rendered... the
// dashboard. A draft preview looked like a link that goes nowhere, and publishing looked like the only
// way to see a page.
//
// Config can still be missing -- during bootstrap, or on an environment whose config was not uploaded --
// so saying so beats silently reopening the dashboard.
function isOpenableUrl(value) {
  return /^https?:\/\//i.test(String(value || ""));
}

async function copyPageUrl(page) {
  openMenuId.value = "";
  const value = pageUrl(page);
  // Copying a relative path puts a link on the clipboard that works nowhere, which is worse than
  // refusing: it gets pasted into an email before anyone discovers it.
  if (!isOpenableUrl(value)) {
    message.value = "This page has no shareable address yet.";
    return;
  }
  if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(value).catch(() => {});
  message.value = "Landing page URL copied.";
}

function previewPage(page) {
  openMenuId.value = "";
  const url = previewPageUrl(page);
  if (!isOpenableUrl(url)) {
    message.value = page.status === "published"
      ? "This page's address is not configured yet. Reload the dashboard and try again."
      : "Draft previews are not configured for this environment yet, so this page can only be opened once published.";
    return;
  }
  window.open(url, "_blank", "noopener,noreferrer");
}

function viewPage(page) {
  openMenuId.value = "";
  selectedPageDetails.value = page;
}

function toggleMenu(pageId) {
  openMenuId.value = openMenuId.value === pageId ? "" : pageId;
}

// The offer's cta.type is the single source of truth for the on-page CTA; these just label it for the UI.
// ONE cta type ("email" — the inline collector) backs three different lead actions, so the type alone
// cannot name what the page does: a phone capture was announcing itself as "Email — inline capture form"
// in the dialog that edits it (author, 2026-09-16). The action decides when there is one.
const LEAD_ACTION_CTA_LABELS = {
  capture_email: "Email — inline capture form",
  capture_phone: "Phone — outbound calls",
  capture_email_phone: "Email + phone — inline capture form",
};
const LEAD_ACTION_CTA_DESCRIPTIONS = {
  capture_email: "Collects the visitor's email address inline.",
  capture_phone: "Collects the visitor's phone number so you can call them back.",
  capture_email_phone: "Collects the visitor's email address and phone number inline.",
};

function ctaTypeLabel(type, leadAction = "") {
  if (type === "email" && LEAD_ACTION_CTA_LABELS[leadAction]) return LEAD_ACTION_CTA_LABELS[leadAction];
  const labels = {
    buy: "Buy — price + checkout",
    // "inbound phone calls" spelled out, because "click-to-call" reads as the OPPOSITE to anyone who has
    // just configured a phone CAPTURE: one collects a number so the tenant rings the visitor, the other
    // hands the visitor a number to ring. The author lost time to exactly that (2026-09-16).
    call: "Call — inbound phone calls",
    email: "Email — inline capture form",
    external: "External link",
    download: "Download — file",
    booking: "Booking — inline calendar",
    appointment: "Appointment — inline calendar",
  };
  return labels[type] || "Buy — price + checkout";
}

function ctaTypeDescription(type, leadAction = "") {
  if (type === "email" && LEAD_ACTION_CTA_DESCRIPTIONS[leadAction]) return LEAD_ACTION_CTA_DESCRIPTIONS[leadAction];
  const descriptions = {
    buy: "Shows the price card(s) and a Stripe checkout button.",
    call: "Shows your number and a tap-to-dial button, so the visitor calls YOU.",
    email: "Collects the visitor's contact details inline.",
    external: "Sends the visitor to an external URL.",
    download: "Downloads a file for the visitor.",
    booking: "Reveals a booking calendar to schedule the service.",
    appointment: "Reveals a booking calendar to schedule the appointment.",
  };
  return descriptions[type] || descriptions.buy;
}

function productId(product) {
  return product?.product_id || product?.stripe_product_id || product?.name || "";
}

function slugify(value) {
  return String(value || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "") || "landing-page";
}

function localId(prefix = "local") {
  const alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
  const cryptoApi = globalThis.crypto;
  const bytes = cryptoApi?.getRandomValues ? cryptoApi.getRandomValues(new Uint8Array(11)) : null;
  const suffix = Array.from({ length: 11 }, (_, index) => alphabet[(bytes ? bytes[index] : Math.floor(Math.random() * 62)) % alphabet.length]).join("");
  return `${prefix}_${suffix}`;
}

function cleanObject(value) {
  if (Array.isArray(value)) return value.map(cleanObject);
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value)
    .filter(([, item]) => item !== undefined && item !== "" && item !== null)
    .map(([key, item]) => [key, cleanObject(item)]));
}

</script>
