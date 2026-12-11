<template>
  <section class="page">
    <header class="page-header">
      <div>
        <h1>Products</h1>
        <p>Manage your Stripe products and pricing</p>
      </div>
    </header>

    <section class="dashboard-card product-management-card">
      <header class="dashboard-card-header">
        <h2>Product Management</h2>
        <div class="button-row">
          <button class="secondary-action" type="button" :disabled="store.loading" @click="loadAll(true)">
            {{ store.loading ? "Loading..." : "Load Products" }}
          </button>
          <button class="primary-action" type="button" @click="openCreateModal">+ Create New Product</button>
        </div>
      </header>

      <div class="product-filter-bar">
        <label>
          Search
          <input v-model.trim="store.filters.search" type="search" placeholder="Name, tag, category, keyword..." @focus="loadAll()" />
        </label>
        <label>
          Product Type
          <select v-model="store.filters.productType" @focus="loadAll()">
            <option value="">All Types</option>
            <option value="physical">Physical</option>
            <option value="digital">Digital</option>
            <option value="service">Service</option>
          </select>
        </label>
        <label>
          Status
          <select v-model="store.filters.status" @focus="loadAll()">
            <option value="active">Active</option>
            <option value="archived">Archived</option>
            <option value="all">All</option>
          </select>
        </label>
        <div class="product-filter-actions">
          <button type="button" class="secondary-action" @click="store.resetFilters">Reset</button>
        </div>
      </div>

      <div v-if="store.error" class="keys-status-banner error">{{ store.error }}</div>
      <div v-else class="keys-status-banner">{{ statusMessage }}</div>

      <div v-if="!store.filteredProducts.length" class="product-empty-state">
        {{ store.loading ? "Loading products..." : store.loaded ? "No products match the current filters." : "Click Load Products to see products." }}
      </div>

      <div v-else class="product-card-list">
        <ListCard
          v-for="product in store.filteredProducts"
          :key="product.product_id"
          :image="product.images?.[0] || ''"
          :icon-color-key="product.product_id"
          :title="product.name || 'Untitled Product'"
          :description="product.description"
          :status-label="product.__service ? 'Service' : (lifecycleStatus(product) === 'archived' ? 'Archived' : 'Active')"
          :status-tone="lifecycleStatus(product)"
          :archived="lifecycleStatus(product) === 'archived'"
        >
          <template #icon>
            <component v-if="product.lead_capture?.action" :is="leadIcon(product.lead_capture.action)" />
            <span v-else>{{ productInitial(product) }}</span>
          </template>
          <template #subtitle>
            <strong>{{ priceText(product) }}</strong>
            <span v-if="compareAtText(product)" class="product-card-compare">Regular {{ compareAtText(product) }}</span>
          </template>
          <template #actions>
            <!-- A service row is edited in the Services console, which is the tool built for it. Details and
                 Archive are product-shaped operations and are NOT offered here rather than offered and
                 silently ignored: a row that looks like the others and does nothing is worse than a row that
                 is plainly different. -->
            <button v-if="product.__service" type="button" class="secondary-action"
                    @click="editService(product)">Edit in Services →</button>
            <template v-else>
              <button type="button" class="secondary-action" @click="openEditModal(product)">Edit</button>
              <button v-if="canBuildWithAi(product)" type="button" class="secondary-action"
                      @click="aiForProduct = product">Build with AI</button>
              <button type="button" class="secondary-action" @click="selectedProduct = product">Details</button>
              <button type="button" class="secondary-action" :disabled="store.savingStatus" @click="confirmStatusChange(product)">
                {{ lifecycleStatus(product) === "archived" ? "Restore" : "Archive" }}
              </button>
            </template>
          </template>
          <template #footer>
            <div v-if="lifecycleStatus(product) === 'archived'" class="product-archived-label">Archived</div>
          </template>
        </ListCard>
      </div>
    </section>

    <div v-if="selectedProduct" class="modal-backdrop" @click.self="selectedProduct = null">
      <section class="modal-card product-details-modal" role="dialog" aria-modal="true" aria-labelledby="productDetailsTitle">
        <header class="modal-card-header">
          <h2 id="productDetailsTitle">Product Details</h2>
          <button type="button" class="modal-close" aria-label="Close product details" @click="selectedProduct = null">×</button>
        </header>
        <div class="product-details-body">
          <div class="product-details-summary">
            <div
              class="product-details-image"
              :class="{ placeholder: !selectedProduct.images?.[0], 'lead-icon-placeholder': !selectedProduct.images?.[0] && selectedProduct.lead_capture?.action }"
              :style="placeholderStyle(selectedProduct)"
            >
              <img v-if="selectedProduct.images?.[0]" :src="selectedProduct.images[0]" :alt="selectedProduct.name || 'Product image'" />
              <component v-else-if="selectedProduct.lead_capture?.action" :is="leadIcon(selectedProduct.lead_capture.action)" />
              <span v-else>{{ productInitial(selectedProduct) }}</span>
            </div>
            <div>
              <h3>{{ selectedProduct.name || "Untitled Product" }}</h3>
              <p>{{ selectedProduct.description || "No description provided." }}</p>
            </div>
          </div>
          <dl class="product-details-grid">
            <div><dt>Product ID</dt><dd>{{ selectedProduct.product_id }}</dd></div>
            <div><dt>Status</dt><dd>{{ lifecycleStatus(selectedProduct) === "archived" ? "Archived" : "Active" }}</dd></div>
            <div><dt>Type</dt><dd>{{ selectedProduct.product_type || "N/A" }}</dd></div>
            <div><dt>Category</dt><dd>{{ selectedProduct.product_category || "N/A" }}</dd></div>
            <div><dt>Default Price</dt><dd>{{ priceText(selectedProduct) }}</dd></div>
            <div><dt>Prices</dt><dd>{{ selectedProduct.prices?.length || 0 }}</dd></div>
          </dl>
          <div class="product-stripe-sync">
            <div class="product-stripe-sync-status">
              <span class="product-sync-label">Stripe</span>
              <span class="product-status" :class="syncBadgeClass(selectedProduct)">{{ syncBadgeText(selectedProduct) }}</span>
              <small v-if="selectedProduct.sync?.error" class="text-muted">{{ selectedProduct.sync.error }}</small>
              <small v-else-if="selectedProduct.stripe_product_id" class="text-muted font-mono">{{ selectedProduct.stripe_product_id }}</small>
            </div>
            <div class="button-row">
              <!-- Products auto-sync to Stripe on save (plans/SALES_FUNNELS.md P1.5). A manual sync button
                   appears whenever a payment product isn't successfully synced yet — pending (grandfathered,
                   created before auto-sync) or failed — so it never needs a dummy edit-and-save. -->
              <button
                v-if="selectedProduct.stripe_product_id" type="button" class="secondary-action"
                :disabled="syncing" @click="checkDrift(selectedProduct)"
              >Check drift</button>
              <button
                v-if="canSyncProduct(selectedProduct)" type="button" class="secondary-action"
                :disabled="syncing" @click="syncProduct(selectedProduct)"
              >{{ syncing ? "Syncing…" : (selectedProduct.sync?.status === 'failed' ? "Retry sync" : "Sync to Stripe") }}</button>
            </div>
          </div>
          <div v-if="selectedProduct.digital_asset" class="product-details-digital">
            <span class="product-sync-label">Download file</span>
            <span class="font-mono">{{ selectedProduct.digital_asset.filename }}</span>
          </div>
          <div class="product-details-tags">
            <span v-if="!selectedProduct.tags?.length" class="text-muted">No tags</span>
            <template v-else>
              <span v-for="tag in selectedProduct.tags" :key="tag" class="product-tag-pill">{{ tag }}</span>
            </template>
          </div>
          <details class="product-json-details">
            <summary>Raw JSON</summary>
            <pre>{{ JSON.stringify(selectedProduct, null, 2) }}</pre>
          </details>
        </div>
      </section>
    </div>

    <ConfirmDialog
      :open="!!pendingStatusProduct"
      :danger="pendingStatus === 'archived'"
      :title="pendingStatus === 'archived' ? 'Archive product?' : 'Restore product?'"
      :confirm-label="pendingStatus === 'archived' ? 'Archive' : 'Restore'"
      :busy="store.savingStatus"
      @cancel="pendingStatusProduct = null"
      @confirm="applyStatusChange"
    >
      {{ pendingStatus === "archived" ? "Archive" : "Restore" }} "{{ pendingStatusProduct?.name || "this product" }}"?
    </ConfirmDialog>

    <!-- Build with AI: the fork off this wizard, reached either when a product is first created or from
         its row later. It asks the two things nothing else can answer; everything about the product is read
         server-side (plans/AI_PAGE_BRIEF.md v2). -->
    <div v-if="aiForProduct" class="modal-backdrop" @click.self="closeAiPanel">
      <section class="modal-card product-create-modal" role="dialog" aria-modal="true"
               aria-labelledby="buildWithAiTitle">
        <header class="modal-card-header">
          <h2 id="buildWithAiTitle">Build a page with AI</h2>
          <button type="button" class="modal-close" aria-label="Close" @click="closeAiPanel">×</button>
        </header>
        <div class="modal-card-body">
          <BuildWithAi
            :product="aiForProduct"
            :mode="currentStripeMode"
            @open="openGeneratedPage"
            @done="closeAiPanel"
            @cancel="closeAiPanel"
          />
        </div>
      </section>
    </div>

    <div v-if="showCreateModal" class="modal-backdrop" @click.self="closeCreateModal">
      <section class="modal-card product-create-modal" role="dialog" aria-modal="true" aria-labelledby="createProductTitle">
        <header class="modal-card-header">
          <h2 id="createProductTitle">{{ editingProduct ? "Edit Product" : "Create New Product" }}</h2>
          <button type="button" class="modal-close" aria-label="Close create product modal" @click="closeCreateModal">×</button>
        </header>

        <!-- CREATE goes through the wizard; EDIT keeps the full form. A wizard is the wrong shape for
             changing something that already exists -- you want every field at once, not a path through three
             of them -- and keeping edit on the old body holds the blast radius of this change down.
             plans/LEAD_GEN_PAGES.md §10. -->
        <form v-if="wizardMode" class="product-create-body" @submit.prevent="onWizardSubmit">
          <div v-if="formError" class="keys-status-banner error">{{ formError }}</div>

          <WizardSteps :steps="wizardStepLabels" :current="wizardStep" />

          <!-- STEP — intent, asked FIRST because it decides which of the next questions are even real, and
               now also HOW MANY there are: selling something has a price list, identifiers and a package;
               a tip jar has none of those and a lead magnet is not sold at all. -->
          <section v-if="wizardStepKey === 'purpose'" class="wizard-panel">
            <p class="wizard-lede">What is your intended purpose for this product?</p>
            <div class="wizard-choice-list">
              <WizardChoiceCard
                v-for="intent in PRODUCT_INTENTS"
                :key="intent.key"
                :title="intent.label"
                :description="intent.description"
                :selected="wizardIntent === intent.key"
                @select="wizardIntent = intent.key"
              />
            </div>
          </section>

          <!-- STEP — what the thing IS. Name, description, type, category, and for something that ships,
               the variants and the box. Nothing about money and nothing about identifiers: those are their
               own steps now, because one screen asking all of it was the screen this wizard replaced. -->
          <section v-if="wizardStepKey === 'details'" class="wizard-panel">
            <label>
              Product Name <span class="required">*</span>
              <input v-model.trim="form.name" required autocomplete="off" :placeholder="intentNamePlaceholder" />
            </label>
            <label>
              Description
              <textarea v-model.trim="form.description" rows="3" placeholder="Describe it in a line or two..."></textarea>
            </label>
            <!-- THE ONE LINE THAT SELLS IT. The description says what the thing IS -- often pasted from a
                 supplier and written for a marketplace listing -- which is why a page that lists this
                 product beside others cannot argue for it from that alone. Asked once here so every page
                 that mentions the product inherits the same sentence instead of re-deriving one. -->
            <label>
              Best reason to buy it
              <input
                v-model.trim="form.selling_point"
                maxlength="150"
                autocomplete="off"
                placeholder="e.g. Catches what a doorbell cam misses, indoors and at night"
              />
              <span class="field-note">
                One line, in your words. Used wherever this product is listed beside others — on a Roundup
                page it is the line under the picture. Optional.
              </span>
            </label>

            <template v-if="wizardIntent === 'transaction'">
              <div class="modal-inline-grid">
                <label>
                  Type
                  <select v-model="form.product_type">
                    <option value="physical">Physical — requires shipping</option>
                    <option value="digital">Digital — no shipping</option>
                    <option value="service">Service — booked by appointment</option>
                  </select>
                  <span class="field-note">Determines fulfillment behavior and address collection at checkout.</span>
                </label>

                <ProductCategoryField v-model="form.product_category" :product-type="form.product_type" />
              </div>

              <!-- Only for something that ships. A digital download has no box and no size chart, and
                   showing the fields anyway is what made the old single form feel like a tax form. -->
              <section v-if="form.product_type === 'physical'" class="wizard-subsection">
                <ProductVariantsField :form="form" surface="wizard" :consequence="shippingConsequence" :fallback-missing="externalFallbackMissing" @update:management="form.shipping_management = $event" />
              </section>

              <!-- The digital counterpart of the box above: what the buyer actually receives. Asked HERE,
                   while the tenant is describing the product, because the alternative was to save it and
                   reopen it -- and a download product saved without its file sells a receipt and nothing
                   else. Optional: the file can still be attached later from the edit form. -->
              <ProductDownloadField v-if="form.product_type === 'digital'" :form="form"
                                    v-model:uploading="uploadingAsset" @error="formError = $event" />
            </template>

            <template v-else-if="wizardIntent === 'lead_gen'">
              <p class="field-note">
                A lead magnet is never sold, so it has no price, SKU or category — just the action it performs.
              </p>
              <!-- Labelled like every other field on this step. The bare button read as an instruction
                   ("Action: Capture email") rather than as the value of something called Lead Capture
                   Action, which is what it is. -->
              <div class="wizard-field">
                <span class="wizard-field-label">Lead Capture Action <span class="required">*</span></span>
                <button class="secondary-action" type="button" @click="showLeadPicker = true">
                  {{ form.lead_capture.label || "Choose an action…" }}
                </button>
              </div>
              <!-- ONE phone control, the same one the Profile screen uses: country picker, per-country
                   formatting, and a plain E.164 string out. A free-form textbox produced whatever the tenant
                   typed, and a tel: link built from that is only as good as their punctuation. -->
              <label v-if="leadTargetLabel">
                {{ leadTargetLabel }}
                <PhoneInput v-if="leadTargetIsPhone" v-model="form.lead_capture.target" />
                <input v-else v-model.trim="form.lead_capture.target" :placeholder="leadTargetPlaceholder" />
              </label>
              <label v-if="form.lead_capture.action === 'register_event'">
                Which event <span class="required">*</span>
                <select v-model="form.lead_capture.event_id">
                  <option value="">Choose an event…</option>
                  <option v-for="item in eventsStore.events" :key="item.event_id" :value="item.event_id">
                    {{ item.title }}
                  </option>
                </select>
                <span v-if="!eventsStore.events.length" class="field-note">
                  No events yet — create one on the Events screen, then come back.
                </span>
              </label>
            </template>

            <template v-else>
              <p class="field-note">
                A tip jar has no SKU, condition or shipping — nothing about it is a catalogue item, and its
                category is simply “Tip”.
              </p>
              <!-- Fees FIRST, then the amounts: the mode decides what each amount means, and every amount
                   below restates itself when this changes. Asking it afterwards made the tenant type three
                   numbers and then discover they meant something else. -->
              <label>
                Who pays the fees
                <select v-model="form.prices[0].fee_handling">
                  <option value="net_guaranteed">The customer — you keep the full amount</option>
                  <option value="split">Split 50/50</option>
                  <option value="standard">You do — fees come out of the tip</option>
                </select>
                <span class="field-note">
                  Everywhere else, the fees come out of your tip. Here, your customer can cover them.
                </span>
              </label>
              <TipAmountsField :price="form.prices[0]" :product-type="form.product_type" />
            </template>
          </section>

          <!-- STEP — the price list, on its own screen. It carries the pricing model, who pays the fees and
               a live preview of both, which is a decision in its own right rather than a number to type
               beside the product name. -->
          <section v-if="wizardStepKey === 'pricing'" class="wizard-panel">
            <PricingCard
              :prices="form.prices"
              v-model:default-index="form.default_price_index"
              :product-type="form.product_type"
              :product-id="form.product_id"
              subtitle="Product owns the canonical price list. Labels and bundle presentation are set in Offers."
            />
          </section>

          <!-- STEP — how the world identifies this product. Optional to a fault: every field here can be
               left blank and the product still sells. -->
          <section v-if="wizardStepKey === 'identifiers'" class="wizard-panel">
            <p class="wizard-lede">How should shoppers and search engines identify this? <em>(optional)</em></p>
            <ProductIdentifiersField :form="form" sku-open @sku-edited="skuTouched = true" />
            <ProductUnitCostField v-model="form.unit_cost" :unit-amount="editorUnitAmount" :currency="editorCurrency" />
            <ProductTagsField :tags="form.tags" />
          </section>

          <!-- STEP — an image, optional. Last because it is the one step someone may reasonably skip. -->
          <section v-if="wizardStepKey === 'image'" class="wizard-panel">
            <p class="wizard-lede">Add an image <em>(optional)</em></p>
            <p class="field-note">
              You can skip this and add one later. A page with no image is not broken — it is just plainer.
            </p>
            <ProductImagesField
              v-model:uploaded="form.uploaded_images"
              v-model:urls="form.images"
              :status="uploadStatus"
              :status-kind="uploadStatusKind"
              :crop-busy="cropBusy"
              :can-crop="canCrop"
              :short-name="shortImageName"
              @files="handleImageFiles"
              @crop="croppingUrl = $event"
            />
          </section>

          <footer class="product-modal-footer">
            <button class="secondary-action" type="button" @click="wizardStep === 1 ? closeCreateModal() : wizardBack()">
              {{ wizardStep === 1 ? "Cancel" : "Back" }}
            </button>
            <button class="primary-action" type="submit" :disabled="store.savingStatus || !wizardCanAdvance">
              {{ onLastWizardStep ? (store.savingStatus ? "Saving..." : "Create product") : "Continue" }}
            </button>
          </footer>
        </form>

        <form v-else class="product-create-body" @submit.prevent="saveProduct">
          <div v-if="formError" class="keys-status-banner error">{{ formError }}</div>

          <label>
            Product Name <span class="required">*</span>
            <input v-model.trim="form.name" required autocomplete="off" placeholder="e.g. Premium Widget" />
          </label>

          <label>
            Description
            <textarea v-model.trim="form.description" rows="4" placeholder="Describe your product..."></textarea>
          </label>
          <!-- THE ONE LINE THAT SELLS IT. The description says what the thing IS -- often pasted from a
               supplier and written for a marketplace listing -- which is why a page that lists this
               product beside others cannot argue for it from that alone. Asked once here so every page
               that mentions the product inherits the same sentence instead of re-deriving one. -->
          <label>
            Best reason to buy it
            <input
              v-model.trim="form.selling_point"
              maxlength="150"
              autocomplete="off"
              placeholder="e.g. Catches what a doorbell cam misses, indoors and at night"
            />
            <span class="field-note">
              One line, in your words. Used wherever this product is listed beside others — on a Roundup
              page it is the line under the picture. Optional.
            </span>
          </label>

          <div class="modal-inline-grid">
            <label>
              Type
              <select v-model="form.product_type">
                <option value="physical">Physical - Requires shipping</option>
                <option value="digital">Digital - No shipping</option>
                <option value="service">Service - Opens booking flow</option>
              </select>
              <span class="field-note">Determines fulfillment behavior and address collection at checkout.</span>
            </label>
            <ProductCategoryField v-model="form.product_category" :product-type="form.product_type" />
          </div>

          <!-- Both feed the landing page's structured data (schema.org sku / itemCondition). Condition is
               asked rather than assumed: the markup is a machine-readable claim, so it may only state what
               the seller actually told us. -->
          <label>
            Condition
            <select v-model="form.condition">
              <option value="new">New</option>
              <option value="refurbished">Refurbished</option>
              <option value="used">Used</option>
              <option value="damaged">Damaged</option>
            </select>
            <span class="field-note">Stated in search results. Only change this if you are not selling new goods.</span>
          </label>

          <ProductIdentifiersField :form="form" @sku-edited="skuTouched = true" />

          <ProductUnitCostField v-model="form.unit_cost" :unit-amount="editorUnitAmount" :currency="editorCurrency" />

          <!-- Intent alone decides whether payment is collected: "I want a payment" enables the payment
               gateway (Stripe sync); "capture a lead" turns it off. The old "Enable Payment Gateway" toggle
               is derived from this now — "payment gateway" is jargon business owners shouldn't have to reason
               about. -->
          <label>
            Intent
            <select v-model="form.product_intent">
              <option value="transaction">I want a payment</option>
              <option value="lead_gen">I want to capture a lead</option>
            </select>
            <span class="field-note">Choose whether this product collects payment or captures lead information. Payment products are set up to charge through Stripe automatically.</span>
          </label>

          <ProductDownloadField v-if="form.product_type === 'digital' && form.product_intent === 'transaction'"
                                :form="form" v-model:uploading="uploadingAsset" @error="formError = $event" />

          <label v-if="form.product_intent === 'lead_gen' && leadTargetLabelFor(form.lead_capture.action)">
            {{ leadTargetLabelFor(form.lead_capture.action) }}
            <PhoneInput v-if="form.lead_capture.action === 'call_number'" v-model="form.lead_capture.target" />
            <input v-else v-model.trim="form.lead_capture.target"
                   :placeholder="leadTargetPlaceholderFor(form.lead_capture.action)" />
          </label>

          <label v-if="form.product_intent === 'lead_gen' && form.lead_capture.action === 'register_event'">
            Which event
            <select v-model="form.lead_capture.event_id">
              <option value="">Choose an event…</option>
              <option v-for="item in eventsStore.events" :key="item.event_id" :value="item.event_id">
                {{ item.title }}
              </option>
            </select>
            <span v-if="!eventsStore.events.length" class="field-note">
              No events yet — create one on the Events screen, then come back.
            </span>
          </label>

          <div v-if="form.product_intent === 'lead_gen'" class="lead-action-toast">
            <span class="lead-action-info" aria-hidden="true">i</span>
            <div>
              <strong>Lead capture action:</strong>
              <span>{{ form.lead_capture.label }}</span>
              <em v-if="leadTargetPreview">{{ leadTargetPreview }}</em>
            </div>
            <button class="secondary-action" type="button" @click="showLeadPicker = true">Choose action</button>
          </div>

          <ProductTagsField :tags="form.tags" />

          <section v-if="form.product_intent === 'transaction'" class="modal-form-section">
            <PricingCard
              :prices="form.prices"
              v-model:default-index="form.default_price_index"
              :product-type="form.product_type"
              :product-id="form.product_id"
              subtitle="Product owns the canonical price list. Labels and bundle presentation are set in Offers."
            />
          </section>

          <section v-if="form.product_intent === 'transaction'" class="modal-form-section">
            <h3>Refund Policy</h3>
            <label>Policy Source
              <select v-model="form.refund_source">
                <!-- Two options, not three. "user preference default" and "tenant default" named the same
                     thing, and the preference they referred to was never read by anything
                     (plans/REFUND_POLICY.md). -->
                <option value="tenant_default">Use my default for {{ refundClassLabel }}</option>
                <option value="product_override">Override for this product</option>
              </select>
            </label>

            <template v-if="form.refund_source === 'product_override'">
              <div class="refund-override-grid">
                <label>Refund window
                  <select v-model="form.refund_window">
                    <option v-for="w in refundStore.windows" :key="w.value" :value="w.value">{{ w.label }}</option>
                  </select>
                </label>
                <label>Condition required
                  <select v-model="form.refund_condition">
                    <option v-for="c in refundStore.conditions" :key="c.value" :value="c.value">{{ c.label }}</option>
                  </select>
                </label>
                <label>Return handling
                  <select v-model="form.refund_return_method">
                    <option v-for="m in refundStore.returnMethods" :key="m.value" :value="m.value">{{ m.label }}</option>
                  </select>
                </label>
                <!-- Only when something travels back, exactly as on the Configuration card. On a revoked
                     download or a keep-it refund the question does not arise, and offering it there
                     invents a promise about postage. -->
                <label v-if="form.refund_return_method === 'return_required'">Who pays return shipping?
                  <select v-model="form.refund_return_shipping">
                    <option v-for="o in refundStore.returnShipping" :key="o.value" :value="o.value">{{ o.label }}</option>
                  </select>
                </label>
                <!-- The same extra terms the Configuration card offers, in the same order and gated
                     identically: nothing is restocked when nothing comes back, and nothing shipped on a
                     download or a subscription. An override that could not express them would send a
                     tenant back to their default for the one product that needed different terms. -->
                <label v-if="refundClass === 'physical'">What the buyer gets
                  <select v-model="form.refund_resolution">
                    <option v-for="o in refundStore.resolutions" :key="o.value" :value="o.value">{{ o.label }}</option>
                  </select>
                </label>
                <label v-if="form.refund_return_method === 'return_required'">Restocking fee <em>(optional, %)</em>
                  <input v-model="form.refund_restocking_fee" type="text" inputmode="numeric"
                         placeholder="e.g. 15" />
                </label>
                <label v-if="refundClass === 'physical'">Original shipping charge
                  <select v-model="form.refund_original_shipping">
                    <option v-for="o in refundStore.originalShipping" :key="o.value" :value="o.value">{{ o.label }}</option>
                  </select>
                </label>
                <label>Refund issued within <em>(optional, days)</em>
                  <input v-model="form.refund_processing_days" type="text" inputmode="numeric"
                         placeholder="e.g. 7" />
                </label>
              </div>
              <label v-if="form.refund_window === 'custom'">Your policy wording <em>(required)</em>
                <textarea v-model="form.refund_full_policy" rows="3"
                          placeholder="Describe your refund terms in full. This is what buyers read."></textarea>
              </label>
            </template>

            <div class="refund-preview">
              <span class="refund-preview-badge">{{ refundPreview.short_label || "No policy" }}</span>
              <p v-if="refundPreview.full_policy">{{ refundPreview.full_policy }}</p>
              <p v-else class="field-note">Write your wording above — a custom window has nothing to show without it.</p>
              <!-- Server-composed, like the sentence above it. This screen fills in the digit only. -->
              <ul v-if="refundTermPreview.length" class="refund-preview-terms">
                <li v-for="(term, i) in refundTermPreview" :key="i">{{ term }}</li>
              </ul>
              <small class="field-note">{{ refundSourceNote }}</small>
            </div>
          </section>

          <!-- Every WIZARD_FLOWS entry ends in "image", including lead_gen and tip_jar, so all three
               intents are offered a picture when they are CREATED. Gating the edit form on `transaction`
               made that a one-way door: a lead magnet or a tip jar could be given an image and then never
               change or remove it, and a Roundup -- a page whose whole job is to rank -- was stuck with
               the lead-action glyph forever. The product list already prefers images[0] and falls back to
               that glyph, so an image is meaningful for every intent here. -->
          <section class="modal-form-section">
            <ProductImagesField
              heading="Image URLs"
              v-model:uploaded="form.uploaded_images"
              v-model:urls="form.images"
              :status="uploadStatus"
              :status-kind="uploadStatusKind"
              :crop-busy="cropBusy"
              :can-crop="canCrop"
              :short-name="shortImageName"
              @files="handleImageFiles"
              @crop="croppingUrl = $event"
            />
          </section>

          <section v-if="form.product_intent === 'transaction' && form.product_type === 'physical'" class="modal-form-section">
            <ProductVariantsField :form="form" surface="edit" :consequence="shippingConsequence" :fallback-missing="externalFallbackMissing" @update:management="form.shipping_management = $event" />
          </section>

          <footer class="product-modal-footer">
            <button class="secondary-action" type="button" @click="closeCreateModal">Cancel</button>
            <!-- Held while a file is still uploading, for the same reason the wizard holds its step:
                 the save would carry no digital_asset and the tenant would be told it worked. -->
            <button class="primary-action" type="submit" :disabled="store.savingStatus || uploadingAsset">
              {{ store.savingStatus ? "Saving..." : "Save Product" }}
            </button>
          </footer>
        </form>

        <!-- ONE cropper for both bodies (wizard and full form), because both now show image previews and a
             cropper nested inside one of the two <form>s opens nothing from the other. -->
        <ImageCropper
          v-if="croppingUrl"
          :src="cropSourceUrl(croppingUrl)"
          :ratios="imageRatios.asset.product"
          :crop="existingCrop(croppingUrl)"
          title="Crop this product photo"
          :busy="cropBusy"
          @apply="applyProductCrop"
          @cancel="croppingUrl = ''"
        />
      </section>
    </div>

    <div v-if="showLeadPicker" class="modal-backdrop" @click.self="showLeadPicker = false">
      <section class="modal-card lead-picker-modal" role="dialog" aria-modal="true" aria-labelledby="leadPickerTitle">
        <header class="modal-card-header">
          <div>
            <h2 id="leadPickerTitle">Choose a lead capture action</h2>
            <p>Select one action type for this product.</p>
          </div>
          <button type="button" class="modal-close" aria-label="Close lead action picker" @click="showLeadPicker = false">×</button>
        </header>
        <div class="lead-picker-body">
          <button
            v-for="action in leadActions"
            :key="action.action"
            class="lead-action-card"
            :class="{ selected: draftLeadAction.action === action.action }"
            type="button"
            @click="draftLeadAction = { ...action, target: '', platform: 'other' }"
          >
            <span class="lead-action-icon" :class="action.tone"><component :is="leadIcon(action.action)" /></span>
            <strong>{{ action.label }}</strong>
            <small>{{ action.description }}</small>
            <span v-if="draftLeadAction.action === action.action" class="lead-selected-check">✓</span>
          </button>
        </div>
        <footer class="product-modal-footer">
          <p>Selected: <strong>{{ draftLeadAction.label }}</strong></p>
          <div class="lead-picker-actions">
            <button class="secondary-action" type="button" @click="showLeadPicker = false">Cancel</button>
            <button class="primary-action" type="button" @click="applyLeadAction">Apply selection</button>
          </div>
        </footer>
      </section>
    </div>
  </section>
    <!-- Declared LAST on purpose. The product wizard stays open behind this so Cancel returns the tenant
         to where they were, and two fixed backdrops at the same z-index stack in DOM order -- declared
         earlier, this opened underneath it and read as "Continue does nothing". -->
    <div v-if="serviceWizardOpen" class="modal-backdrop" @click.self="serviceWizardOpen = false">
      <section class="modal-card" role="dialog" aria-modal="true" aria-labelledby="serviceFromProductTitle">
        <header class="modal-card-header">
          <h2 id="serviceFromProductTitle">Create a service</h2>
          <button type="button" class="modal-close" aria-label="Close" @click="serviceWizardOpen = false">×</button>
        </header>
        <ServiceWizard :seed="serviceSeed" @created="onServiceCreatedFromProducts"
                       @cancel="serviceWizardOpen = false" />
      </section>
    </div>

</template>

<script setup>
import { computed, inject, nextTick, onMounted, ref, watch } from "vue";
import { apiRequest, getStripeMode } from "../api/client";
import { defaultProductPrice, ensureProductId, formatMoney, generateSku, normalizeTag, priceSummary, unitCostToInput, useProductsStore } from "../stores/products";
import { useEventsStore } from "../stores/events";
import { useServicesStore } from "../stores/services";
// The lead-action glyph is shared with the Offers selector, so the same product looks the same on both.
import { leadActionIcon as leadIcon } from "../utils/leadActionIcon";
import BuildWithAi from "./BuildWithAi.vue";
import PhoneInput from "./PhoneInput.vue";
import TipAmountsField from "./shared/TipAmountsField.vue";
import WizardChoiceCard from "./shared/WizardChoiceCard.vue";
import WizardSteps from "./shared/WizardSteps.vue";
import { recordImageDims } from "../utils/imageDims";
import { uploadImage } from "../api/uploads";
import { cropBox, cropImage } from "../api/uploads";
import ImageCropper from "./shared/ImageCropper.vue";
import imageRatios from "../../../src/stripe_link/image_ratios.json";
import { TIP_MAX, TIP_MIN, TIP_RULES, maxTipPresets, recommendedTipPresets } from "../config/tips";
import { defaultPriceForm, priceFormFromDocument } from "../utils/priceForm";
import { idColorStyle } from "../utils/iconColor";
import PricingCard from "./shared/PricingCard.vue";
import ConfirmDialog from "./shared/ConfirmDialog.vue";
// The product form's blocks, shared by the create WIZARD and the full EDIT form. Two copies of a field that
// talks to the shared taxonomy, or to Stripe's image limit, is how the two quietly stop agreeing.
import ProductCategoryField from "./products/ProductCategoryField.vue";
import ServiceWizard from "./services/ServiceWizard.vue";
import ProductIdentifiersField from "./products/ProductIdentifiersField.vue";
import ProductUnitCostField from "./products/ProductUnitCostField.vue";
import { useRefundPolicyStore } from "../stores/refundPolicy";
import ProductImagesField from "./products/ProductImagesField.vue";
import ProductTagsField from "./products/ProductTagsField.vue";
import ProductVariantsField from "./products/ProductVariantsField.vue";
import ProductDownloadField from "./products/ProductDownloadField.vue";
import { defaultColorVariant, defaultSizeVariant } from "../utils/productVariants";
import ListCard from "./shared/ListCard.vue";

const store = useProductsStore();
const selectedProduct = ref(null);
const pendingStatusProduct = ref(null);
const pendingStatus = ref("archived");
const editingProduct = ref(null);
// A SKU is an identifier, so it is generated once and then left alone. It follows the name only while a NEW
// product is still being named; once the product exists, renaming it must never re-identify it.
const skuTouched = ref(false);
// The default price, in cents, purely so the cost field can show a live margin as the tenant types.
// `sales_price` is dollars at form level; the component formats cents, so convert once here rather than
// teaching the component about this form's units.
const editorUnitAmount = computed(() => {
  const prices = form.value?.prices || [];
  const price = prices[form.value?.default_price_index ?? 0] || prices[0] || {};
  const amount = Number(price.sales_price || 0);
  return Number.isFinite(amount) && amount > 0 ? Math.round(amount * 100) : 0;
});
const editorCurrency = computed(() => {
  const prices = form.value?.prices || [];
  return (prices[form.value?.default_price_index ?? 0] || prices[0] || {}).currency || "usd";
});

const showCreateModal = ref(false);

// --- Product creation wizard (plans/LEAD_GEN_PAGES.md §10) ---
// Intent is asked FIRST because it decides which of the later questions are even real: a tip jar has no SKU,
// category, condition or shipping; a lead magnet has no price. Asking everything and hiding most of it is how
// the single form got to 1,200 lines.
//
// "Tip jar" is NOT a third product_intent. It is a transaction product whose price is customer_chooses --
// mapping it that way means Offers, the fee class and the index projection need no new shape
// (plans/PAY_WHAT_YOU_WANT.md §4). The wizard's three answers are a UI vocabulary, not a document field.
// The flow DEPENDS on the intent, because the intent decides which questions are real. Selling something
// has a price list, identifiers and (if it ships) a package; a tip jar has none of those and a lead magnet is
// never sold at all. Steps are addressed by KEY rather than by number so a panel cannot drift onto the wrong
// screen the next time a flow gains or loses one.
const WIZARD_STEP_LABELS = {
  purpose: "Purpose",
  details: "Product details",
  pricing: "Pricing",
  identifiers: "Identifiers",
  image: "Image",
};
const WIZARD_FLOWS = {
  transaction: ["purpose", "details", "pricing", "identifiers", "image"],
  lead_gen: ["purpose", "details", "image"],
  tip_jar: ["purpose", "details", "image"],
};
const PRODUCT_INTENTS = [
  // No icons, deliberately: three tinted glyphs made a list of three sentences read as a toolbar, and the
  // titles already carry the meaning (author, 2026-09-13).
  { key: "transaction", label: "Sell something",
    description: "A product or service people pay a set price for." },
  { key: "lead_gen", label: "Capture a lead",
    description: "A free download, a call, or a link. Never sold." },
  { key: "tip_jar", label: "Receive tips",
    description: "Supporters choose what to pay. You can have them cover the fees." },
];
// Provided by the shell (App.vue). Absent in a test harness or a stray mount, hence the fallback.
const navigateTo = inject("navigateTo", null);
// Arriving from "+ Add package info" on the Orders screen: open that product's editor rather than a list
// to search through. Read once and cleared, so returning later does not reopen it.
const takeViewIntent = inject("takeViewIntent", null);
// What leaving a product unmeasured costs THIS tenant, decided by the server from their own zones
// (plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P0b). Empty when shipping is not configured, which is the
// honest answer for a tenant who has not made that decision yet.
const shippingConsequence = ref({});
// Zones that cannot price a product shipped outside Junior Bay, whether or not the catalogue has one yet:
// the editor warns the moment "Managed externally" is chosen, not after the first refused order.
const externalFallbackMissing = ref([]);

async function loadShippingConsequence() {
  try {
    const body = await apiRequest("/shipping");
    shippingConsequence.value = body?.dimensions_consequence || {};
    externalFallbackMissing.value = Array.isArray(body?.external_fallback_missing) ? body.external_fallback_missing : [];
  } catch {
    // 404 = no shipping config at all, and any other failure is the same answer: say nothing. A warning
    // this screen could not verify is exactly the kind this one exists to stop showing.
    shippingConsequence.value = {};
    externalFallbackMissing.value = [];
  }
}

onMounted(async () => {
  // The vocabulary and the tenant's resolved defaults, so the pickers and the preview have something to
  // show. Not awaited with the rest: a failure here must not stop the product list from loading.
  refundStore.load();
  loadShippingConsequence();
  eventsStore.ensureLoaded();
  const intent = takeViewIntent?.();
  if (!intent?.edit) return;
  if (!store.loaded) await store.load();
  const row = (store.products || []).find((product) => product.product_id === intent.edit);
  if (row) await openEditModal(row);
});
// Services appear in this list (stores/products.js filteredProducts adapts them), so this screen fetches
// them. Held on the products store rather than reached for inside the getter, which stays pure over state.
const servicesStore = useServicesStore();
// The "Register for an event" action picks one of these. Loaded alongside the rest rather than on demand,
// so the dropdown is populated the moment the tenant chooses that action.
const eventsStore = useEventsStore();
const serviceWizardOpen = ref(false);
const serviceSeed = ref({});
watch(() => servicesStore.services, (rows) => store.setServices(rows), { immediate: true });
// Editing a service from the product list: the Services console opens with that service already up. The
// shell's navigateTo carries the payload, so the destination does not have to guess why it was opened.
// One call for both documents, since one list now shows both.
function loadAll(force = false) {
  if (force) store.load(); else store.ensureLoaded();
  if (force || (!servicesStore.loaded && !servicesStore.loading)) servicesStore.load();
}

function editService(row) {
  if (navigateTo) navigateTo("services", { edit: row.service_id });
}

const wizardMode = ref(false);
const wizardStep = ref(1);
const wizardIntent = ref("transaction");
const wizardFlow = computed(() => WIZARD_FLOWS[wizardIntent.value] || WIZARD_FLOWS.transaction);
const wizardStepLabels = computed(() => wizardFlow.value.map((key) => WIZARD_STEP_LABELS[key]));
const wizardStepKey = computed(() => wizardFlow.value[wizardStep.value - 1] || "purpose");
const onLastWizardStep = computed(() => wizardStep.value >= wizardFlow.value.length);

// Every tip jar is filed under the same category (author, 2026-09-13), so tips group together in the list and
// nobody is asked to invent a taxonomy entry for one. It is a real category, not a blank: the shared taxonomy
// counts DISTINCT tenants before promoting a key to a suggestion, and "tip" is a key that deserves promoting.
const TIP_CATEGORY = "tip";

// Where a lead magnet is filed. Curated, neutral, and public-facing-safe -- see applyWizardIntent.
const LEAD_CATEGORY = "other";

const intentNamePlaceholder = computed(() => ({
  transaction: "e.g. Premium Widget",
  lead_gen: "e.g. Free Starter Guide",
  // Deliberately not the coffee example: it names a competitor (author, 2026-09-13).
  tip_jar: "e.g. Support the cause",
}[wizardIntent.value] || "e.g. Premium Widget"));

// Step 1 needs a choice; step 2 needs a name, and a lead product needs its action -- without one there is
// nothing for the page to do. Everything else on step 2 has a workable default.
const wizardCanAdvance = computed(() => {
  // An upload in flight holds the step open. Advancing mid-upload leaves the file to land on a form that
  // has already moved on -- or, on the last step, to land after the save, which is how a download product
  // gets created with nothing to deliver.
  if (uploadingAsset.value) return false;
  if (wizardStepKey.value === "purpose") return Boolean(wizardIntent.value);
  if (wizardStepKey.value === "pricing") {
    return !form.value.prices.some((price) => price.pricing_model === "recurring" && !price.billing_interval);
  }
  if (wizardStepKey.value === "details") {
    if (!form.value.name.trim()) return false;
    // A category is what files the product in the shared taxonomy, and the Details step now ASKS for one --
    // so it can be required here rather than discovered as a save error pointing at an off-screen field.
    if (wizardIntent.value === "transaction" && !form.value.product_category) return false;
    if (wizardIntent.value === "lead_gen") {
      if (!form.value.lead_capture.action) return false;
      // Same reasoning as the category above: the step now ASKS which event, so it is required HERE
      // rather than discovered two steps later as "lead_capture.event_id must be a non-empty string" --
      // a save error naming a field the tenant never saw (reported 2026-10-14).
      if (form.value.lead_capture.action === "register_event") return Boolean(form.value.lead_capture.event_id);
      return true;
    }
    if (wizardIntent.value === "tip_jar") {
      return form.value.prices[0].allow_custom || (form.value.prices[0].presets || []).some((a) => Number(a) > 0);
    }
  }
  return true;
});

function onWizardSubmit() {
  if (onLastWizardStep.value) return saveProduct();
  return wizardNext();
}

function wizardNext() {
  if (!wizardCanAdvance.value) return;
  // Apply the intent as soon as it is chosen, so the next step edits a form that already matches it.
  if (wizardStepKey.value === "purpose") applyWizardIntent();
  // A service is not a product with a duration bolted on: it needs hours, a calendar and who performs it,
  // and it is stored as its own document. So leaving Details with type "service" hands over to the service
  // wizard, carrying what has already been answered rather than asking for it twice.
  if (wizardStepKey.value === "details" && form.value.product_type === "service") {
    serviceSeed.value = {
      name: form.value.name || "",
      description: form.value.description || "",
      product_category: form.value.product_category || "",
    };
    serviceWizardOpen.value = true;
    return;
  }
  wizardStep.value = Math.min(wizardFlow.value.length, wizardStep.value + 1);
}

function onServiceCreatedFromProducts() {
  serviceWizardOpen.value = false;
  closeCreateModal();
  servicesStore.load();
}

function wizardBack() {
  wizardStep.value = Math.max(1, wizardStep.value - 1);
}

function applyWizardIntent() {
  const price = form.value.prices[0];
  if (wizardIntent.value === "lead_gen") {
    form.value.product_intent = "lead_gen";
    price.pricing_model = "one_time";
    // A lead magnet FILES ITSELF, the same way a tip jar does. The wizard never shows a category field on
    // this flow -- there is nothing to categorise, nothing is sold -- but `product_category` is required of
    // every product server-side, so without this the wizard produced a document the API rejected with
    // "Product product_category must be a non-empty string": an error naming a field that was never on the
    // screen (author, 2026-09-15).
    //
    // "other" rather than a "lead_gen" key of its own, on the author's preference and for a reason worth
    // keeping: product_category is PUBLIC. It becomes schema.org `category`, a breadcrumb label and the key
    // a Site's category rail groups by. "Other" is meaningless there but harmless; "Lead Gen" would put
    // internal jargon on a buyer-facing label. It is also already curated, so unlike "tip" it needs no
    // exclusion from the suggestion list.
    //
    // hydratingForm suppresses the product_type watcher, which clears the category when the type changes --
    // the same trap the tip branch below hit, where the watcher undid the line that had just run.
    hydratingForm.value = true;
    form.value.product_type = "digital";
    form.value.product_category = LEAD_CATEGORY;
    nextTick(() => { hydratingForm.value = false; });
  } else if (wizardIntent.value === "tip_jar") {
    // A transaction product, priced customer_chooses. Digital because nothing ships and nothing is booked.
    form.value.product_intent = "transaction";
    // hydratingForm suppresses the product_type watcher, which clears the category and SKU when the type
    // changes. Here the type and the category are both set BY the intent, so the watcher would undo the
    // second assignment and the tenant would be asked for a category the wizard never shows -- which is
    // exactly what blocked every tip jar from being created.
    hydratingForm.value = true;
    form.value.product_type = "digital";
    form.value.product_category = TIP_CATEGORY;
    nextTick(() => { hydratingForm.value = false; });
    price.pricing_model = "customer_chooses";
    // The pitch's default: the customer covers the fees, so the creator keeps the full amount. Editable, and
    // the trade-off is visible -- the buyer sees a slightly higher number.
    price.fee_handling = "net_guaranteed";
    // The same ladder the "Use recommended amounts" button writes -- a second hardcoded seed here would be
    // two answers to "what should a new tip jar offer?".
    if (!price.presets.length) {
      price.presets = recommendedTipPresets(false, price.allow_custom !== false, price.currency);
    }
  } else {
    form.value.product_intent = "transaction";
    price.pricing_model = "one_time";
    // Going BACK and picking "Sell something" after one of the self-filing intents must not leave their
    // category behind. Its field is shown on this flow, so inheriting "Tip" from an abandoned pass would
    // pre-fill a category the picker no longer even offers -- and a product for sale filed under "Tip" is
    // wrong in the product list, the breadcrumb and the schema alike.
    if ([TIP_CATEGORY, LEAD_CATEGORY].includes(form.value.product_category)) {
      form.value.product_category = "";
    }
  }
}

const showLeadPicker = ref(false);
const formError = ref("");
const uploadStatus = ref("");
const uploadStatusKind = ref("");
const syncing = ref(false);
const uploadingAsset = ref(false);

const leadActions = [
  { action: "capture_email", label: "Capture email", description: "Collect the visitor's email address.", tone: "blue" },
  { action: "capture_phone", label: "Capture phone", description: "Collect the visitor's phone number.", tone: "green" },
  { action: "capture_email_phone", label: "Capture email + phone", description: "Collect both primary contact channels.", tone: "purple" },
  { action: "call_number", label: "Call a number", description: "Prompt the visitor to call directly.", tone: "amber" },
  { action: "external_url", label: "Go to URL", description: "Send the visitor to an external page.", tone: "red" },
  { action: "social_redirect", label: "Social page", description: "Direct the visitor to a social profile.", tone: "pink" },
  { action: "register_event", label: "Register for an event", description: "Save the visitor a seat at a live session.", tone: "teal" },
  // Captures nothing, like "Go to URL" and "Social page" above it: this list is in practice "what does
  // this non-transacting page do" (plans/ROUNDUP_PAGES.md §2a).
  { action: "roundup", label: "Roundup", description: "List your own landing pages under a headline that counts itself.", tone: "indigo" },
];

// `event_id` is in the default shape so the field exists before anything is chosen — a v-model binding
// onto an absent key works, but every reader then has to cope with `undefined`.
const defaultLeadAction = { ...leadActions[0], target: "", platform: "other", event_id: "" };
const draftLeadAction = ref({ ...defaultLeadAction });
const form = ref(defaultProductForm());

// Refund policy, declared AFTER `form` on purpose: `watch` evaluates its getter immediately to establish the
// dependency, and a const referenced before its line throws a TDZ error -- the same hazard the thank-you
// cards comment in Configuration.vue records.
const refundStore = useRefundPolicyStore();

function isRefundOverride(policy) {
  return (policy || {}).source === "product_override";
}

/**
 * Which of the three policy classes this form describes.
 *
 * Mirrors `domain/refund_policy.product_class`, and the server's answer is the authoritative one -- it
 * regenerates the stored policy on save. This copy exists only to pick which default to SHOW and which
 * sentence basis to preview, so a disagreement misleads the preview for a moment and never the stored data.
 */
const refundClass = computed(() => {
  const prices = form.value.prices || [];
  const recurring = prices.filter((price) => price.pricing_model === "recurring" || price.recurring_interval);
  // Subscription only when it is the ONLY way to buy: a product sold both ways makes two different promises,
  // and the one-time buyers are not renewing anything.
  if (prices.length && recurring.length === prices.length) return "subscription";
  return form.value.product_type === "physical" ? "physical" : "digital";
});

const refundClassLabel = computed(() => refundStore.classLabels[refundClass.value] || refundClass.value);

const refundPreview = computed(() => {
  if (form.value.refund_source !== "product_override") {
    const effective = refundStore.effective(refundClass.value);
    return { short_label: effective.short_label || "", full_policy: effective.full_policy || "" };
  }
  return refundStore.preview(refundClass.value, {
    refund_window: form.value.refund_window,
    condition: form.value.refund_condition,
    full_policy: form.value.refund_full_policy,
  });
});

// The three extra clauses, from the form while overriding and from the resolved default otherwise. Shared
// with the Configuration card through the store so the two screens cannot answer the same question
// differently -- and so neither of them owns a word of the wording.
const refundTermPreview = computed(() => {
  if (form.value.refund_source !== "product_override") {
    return refundStore.termsPreview(refundClass.value, refundStore.effective(refundClass.value));
  }
  return refundStore.termsPreview(refundClass.value, {
    refund_window: form.value.refund_window,
    return_method: form.value.refund_return_method,
    restocking_fee_percent: form.value.refund_restocking_fee,
    original_shipping: form.value.refund_original_shipping,
    refund_processing_days: form.value.refund_processing_days,
    resolution: form.value.refund_resolution,
  });
});

const refundSourceNote = computed(() => {
  if (form.value.refund_source === "product_override") {
    return "Only this product. Your default still applies to everything else.";
  }
  return refundStore.sourceNote(refundClass.value);
});

// Switching to "Override" starts from what the product already promises, not from blanks -- a tenant
// narrowing a window should see the current one first.
watch(() => form.value.refund_source, (source) => {
  if (source !== "product_override") return;
  const effective = refundStore.effective(refundClass.value);
  if (!form.value.refund_window) form.value.refund_window = effective.refund_window || "";
  if (!form.value.refund_condition) form.value.refund_condition = effective.condition || "";
  if (!form.value.refund_return_method) form.value.refund_return_method = effective.return_method || "";
  if (!form.value.refund_return_shipping) form.value.refund_return_shipping = effective.return_shipping || "";
  // Seeded from the default like the rest: a tenant narrowing ONE product's terms should start from what
  // it promises today. Blank in the default stays blank here -- there is nothing to copy.
  if (!form.value.refund_restocking_fee && effective.restocking_fee_percent) {
    form.value.refund_restocking_fee = String(effective.restocking_fee_percent);
  }
  if (form.value.refund_original_shipping === "unstated" && effective.original_shipping) {
    form.value.refund_original_shipping = effective.original_shipping;
  }
  if (form.value.refund_resolution === "refund_only" && effective.resolution) {
    form.value.refund_resolution = effective.resolution;
  }
  if (!form.value.refund_processing_days && effective.refund_processing_days) {
    form.value.refund_processing_days = String(effective.refund_processing_days);
  }
});
const hydratingForm = ref(false);

const statusMessage = computed(() => {
  if (!store.loaded) return store.message;
  return `${store.shownCount} of ${store.products.length} product${store.products.length === 1 ? "" : "s"} shown.`;
});

const leadTargetLabel = computed(() => leadTargetLabelFor(draftLeadAction.value.action));
const leadTargetIsPhone = computed(() => draftLeadAction.value.action === "call_number");

// By ACTION rather than off the draft, because the full edit form asks for the same destination without a
// draft in play. The phone case is absent: PhoneInput supplies its own per-country placeholder.
function leadTargetPlaceholderFor(action) {
  if (action === "external_url") return "https://example.com";
  if (action === "social_redirect") return "https://instagram.com/example";
  return "";
}

const leadTargetPlaceholder = computed(() => leadTargetPlaceholderFor(draftLeadAction.value.action));

const leadTargetPreview = computed(() => form.value.lead_capture.target || "");

watch(() => form.value.product_type, () => {
  if (hydratingForm.value) return;
  form.value.product_category = "";
  form.value.sku = "";
  form.value.condition = "new";
});

watch(() => form.value.product_intent, (intent) => {
  if (intent === "lead_gen") form.value.canonical = "false";
});

function lifecycleStatus(product) {
  return product?.status === "archived" || product?.active === false ? "archived" : "active";
}

function priceText(product) {
  // priceSummary, not formatMoney: a tip jar has no unit_amount and would otherwise read "No price".
  return priceSummary(defaultProductPrice(product));
}

function compareAtText(product) {
  const price = defaultProductPrice(product);
  return price?.compare_at_unit_amount ? formatMoney(price.compare_at_unit_amount, price.currency) : "";
}

function productInitial(product) {
  return (product?.name || "P").slice(0, 1).toUpperCase();
}

function placeholderStyle(product) {
  return product?.lead_capture?.action ? idColorStyle(product.product_id || product.name || "") : {};
}

function defaultProductForm() {
  return {
    product_id: "",
    stripe_product_id: null,
    stripe_mode: "",
    status: "active",
    created_at: null,
    name: "",
    description: "",
    selling_point: "",
    product_type: "physical",
    product_category: "",
    sku: "",
    unit_cost: "",
    condition: "new",
    brand: "",
    mpn: "",
    gtin: "",
    canonical: "false",
    product_intent: "transaction",
    tags: [],
    prices: [defaultPriceForm()],
    default_price_index: 0,
    // No policy literals here. These were "30_days"/"unused"/"30-day money-back" and the full sentence,
    // which is how a browser file came to be the author of every product's refund promise
    // (plans/REFUND_POLICY.md). Blank means "the tenant's default applies", resolved on the SERVER; the
    // override pickers seed themselves from that default when the tenant switches to one.
    refund_source: "tenant_default",
    refund_window: "",
    refund_condition: "",
    refund_return_method: "",
    refund_return_shipping: "",
    refund_restocking_fee: "",
    refund_original_shipping: "unstated",
    refund_processing_days: "",
    refund_resolution: "refund_only",
    refund_full_policy: "",
    images: "",
    uploaded_images: [],
    image_assets: {},
    image_crops: {},
    image_dims: {},
    digital_asset: null,
    size_enabled: false,
    color_enabled: false,
    sizes: [],
    colors: [],
    // NO DEFAULT, for the box either. 10x8x4 @ 1 lb has been pre-filled here since the legacy app, and
    // the reasoning below -- a guessed size picks a box for contents nobody measured -- applies to the
    // BOX just as much: the same four numbers were sitting on a paint set, a shaker bottle and whey
    // protein in real data, and until 2026-10-01 they were rated and charged for (P0a). A prefilled
    // number a tenant did not type reads as a measurement they made.
    length_in: null,
    width_in: null,
    height_in: null,
    weight_lb: null,
    // No default: 10x8x4 is a reasonable guess at a BOX and a meaningless guess at a product's own size,
    // and a guessed item size would pick a box for contents nobody measured.
    item_length_in: null,
    item_width_in: null,
    item_height_in: null,
    item_weight_lb: null,
    // Both default OFF. Rigid is the safe assumption — a jar mis-flagged as soft is refused at the
    // counter after the label is paid for — and a declared box that is not opted into must not swallow
    // the rest of the order.
    compressible: false,
    ships_alone: false,
    shipping_management: "platform",
    lead_capture: { ...defaultLeadAction },
  };
}

// Auto-SKU while a new product is being named. Guarded three ways so it can never re-identify a product:
// only when creating, only if the tenant hasn't typed their own, and never once the product exists.
watch(() => form.value.name, (name) => {
  if (editingProduct.value || skuTouched.value) return;
  form.value.sku = generateSku(name, ensureProductId(form.value));
});

function openCreateModal() {
  editingProduct.value = null;
  skuTouched.value = false;
  form.value = defaultProductForm();
  draftLeadAction.value = { ...defaultLeadAction };
  formError.value = "";
  uploadStatus.value = "";
  uploadStatusKind.value = "";
  wizardMode.value = true;
  wizardStep.value = 1;
  wizardIntent.value = "transaction";
  showCreateModal.value = true;
}

async function openEditModal(row) {
  // The list holds index ROWS; the editor needs the whole document (refund policy, variants, identifiers,
  // per-price fee data the projection drops). One fetch, for the one product being opened.
  const product = await store.fetchFull(row);
  editingProduct.value = product;
  hydratingForm.value = true;
  skuTouched.value = false;
  form.value = productFormFromDocument(product);
  // Products created before SKUs existed get one now, from the same name+id inputs a new product would use.
  if (!form.value.sku) form.value.sku = generateSku(product.name, product.product_id);
  draftLeadAction.value = { ...form.value.lead_capture };
  formError.value = "";
  uploadStatus.value = "";
  uploadStatusKind.value = "";
  wizardMode.value = false;   // editing shows every field at once; a wizard is the wrong shape for that
  showCreateModal.value = true;
  await nextTick();
  hydratingForm.value = false;
}

function closeCreateModal() {
  showCreateModal.value = false;
  wizardMode.value = false;
  showLeadPicker.value = false;
  editingProduct.value = null;
}

function productFormFromDocument(product) {
  const base = defaultProductForm();
  const productType = product.product_type || "physical";
  const prices = Array.isArray(product.prices) && product.prices.length
    ? product.prices.map((price) => priceFormFromDocument(price))
    : [defaultPriceForm()];
  const defaultPriceIndex = Math.max(0, prices.findIndex((price) => price.price_id === product.default_price_id));
  const refundPolicy = product.refund_policy || {};
  const fulfillment = product.fulfillment || {};
  const dimensions = fulfillment.dimensions || {};
  const itemDimensions = fulfillment.item_dimensions || {};
  const images = Array.isArray(product.images) ? product.images : [];
  const variants = product.variants || {};
  const leadCapture = leadActionFromDocument(product.lead_capture);
  return {
    ...base,
    product_id: product.product_id || "",
    stripe_product_id: product.stripe_product_id || null,
    stripe_mode: product.stripe_mode || "",
    status: lifecycleStatus(product),
    created_at: product.created_at || null,
    name: product.name || "",
    description: product.description || "",
    selling_point: product.selling_point || "",
    product_type: productType,
    product_category: product.product_category || "",
    sku: product.sku || "",
    // Dollars as a STRING, so a product with no recorded cost loads as blank rather than
    // as "0" -- which would silently promote "unknown" to "free" on the next save.
    unit_cost: unitCostToInput(product.unit_cost),
    condition: product.condition || "new",
    brand: product.brand || "",
    mpn: product.mpn || "",
    gtin: product.gtin || "",
    canonical: product.canonical ? "true" : "false",
    product_intent: product.lead_capture ? "lead_gen" : product.product_intent || "transaction",
    tags: customTagsFromProduct(product),
    prices,
    default_price_index: defaultPriceIndex >= 0 ? defaultPriceIndex : 0,
    // Only a DELIBERATE override counts as one. 29 live products carry a policy stamped
    // `user_preference_default` by the old literal, and showing those as overrides would freeze it: the
    // product would keep promising 30 days whatever the tenant later set (plans/REFUND_POLICY.md).
    refund_source: refundPolicy.source === "product_override" ? "product_override" : "tenant_default",
    refund_window: isRefundOverride(refundPolicy) ? refundPolicy.refund_window || "" : "",
    refund_condition: isRefundOverride(refundPolicy) ? refundPolicy.condition || "" : "",
    refund_return_method: isRefundOverride(refundPolicy) ? refundPolicy.return_method || "" : "",
    refund_return_shipping: isRefundOverride(refundPolicy) ? refundPolicy.return_shipping || "" : "",
    // Absent unless the tenant set them, so they hydrate as blank rather than from the default -- a
    // restocking fee nobody chose must not appear in the box of a product being edited for some other
    // reason, which is how the old literal spread in the first place.
    refund_restocking_fee: isRefundOverride(refundPolicy) && refundPolicy.restocking_fee_percent
      ? String(refundPolicy.restocking_fee_percent) : "",
    refund_original_shipping: (isRefundOverride(refundPolicy) && refundPolicy.original_shipping) || "unstated",
    refund_resolution: (isRefundOverride(refundPolicy) && refundPolicy.resolution) || "refund_only",
    refund_processing_days: isRefundOverride(refundPolicy) && refundPolicy.refund_processing_days
      ? String(refundPolicy.refund_processing_days) : "",
    refund_full_policy: isRefundOverride(refundPolicy) ? refundPolicy.full_policy || "" : "",
    uploaded_images: images,
    images: "",
    image_dims: { ...(product.image_dims || {}) },
    digital_asset: product.digital_asset || null,
    size_enabled: Boolean(variants.size_enabled || variants.sizes?.length),
    color_enabled: Boolean(variants.color_enabled || variants.colors?.length),
    sizes: variantSizesFromDocument(variants.sizes),
    colors: variantColorsFromDocument(variants.colors),
    length_in: dimensions.length_in ?? base.length_in,
    width_in: dimensions.width_in ?? base.width_in,
    height_in: dimensions.height_in ?? base.height_in,
    weight_lb: fulfillment.weight_lb ?? base.weight_lb,
    // Left blank when the product has none, NOT defaulted: an empty field reads as "not measured", and
    // a number there would claim a size nobody entered.
    item_length_in: itemDimensions.length_in ?? null,
    item_width_in: itemDimensions.width_in ?? null,
    item_height_in: itemDimensions.height_in ?? null,
    item_weight_lb: itemDimensions.weight_lb ?? null,
    compressible: Boolean(fulfillment.compressible),
    ships_alone: Boolean(fulfillment.ships_alone),
    // Absent on every product saved before the choice existed, and absent means Junior Bay ships it.
    shipping_management: fulfillment.shipping_management === "external" ? "external" : "platform",
    lead_capture: leadCapture,
  };
}

function variantSizesFromDocument(values = []) {
  return values.map((value) => {
    if (typeof value === "string") return { ...defaultSizeVariant(), label: value, description: "" };
    return {
      ...defaultSizeVariant(),
      label: value?.label || "",
      description: value?.description || "",
    };
  });
}

function variantColorsFromDocument(values = []) {
  return values.map((value) => {
    if (typeof value === "string") return { ...defaultColorVariant(), label: value, hex_color: "#000000", description: "" };
    return {
      ...defaultColorVariant(),
      label: value?.label || "",
      hex_color: value?.hex_color || "#000000",
      description: value?.description || "",
    };
  });
}

function leadActionFromDocument(leadCapture) {
  if (!leadCapture) return { ...defaultLeadAction };
  const definition = leadActions.find((action) => action.action === leadCapture.action) || leadActions[0];
  const target = leadCapture.target || {};
  return {
    ...definition,
    title: leadCapture.title || definition.label,
    description: leadCapture.description || definition.description,
    target: target.value || target.form_id || "",
    platform: target.platform || "other",
  };
}

function customTagsFromProduct(product) {
  const autoTags = new Set([
    normalizeTag(product.name),
    ...normalizeTag(product.name).split(" ").filter((part) => part.length > 2),
    product.product_category === "other" ? "" : normalizeTag(product.product_category),
  ].filter(Boolean));
  return (product.tags || []).map(normalizeTag).filter((tag) => tag && !autoTags.has(tag));
}

function applyLeadAction() {
  // The picker chooses WHICH action; the destination is asked once, on the step that follows (author,
  // 2026-09-16 -- it used to be asked in both places, which meant two phone controls to build and keep
  // agreeing). Re-opening the picker and confirming the same action therefore has to KEEP what was typed;
  // switching to a different one drops it, because a phone number is not a URL.
  const sameAction = form.value.lead_capture.action === draftLeadAction.value.action;
  const target = sameAction ? form.value.lead_capture.target : "";
  // Same rule as `target`: re-confirming the same action keeps what was chosen, switching away drops it.
  const eventId = sameAction ? form.value.lead_capture.event_id || "" : "";
  form.value.lead_capture = { ...draftLeadAction.value, target, event_id: eventId };
  showLeadPicker.value = false;
}

// Which actions need ONE destination typed here. A Social Page is deliberately absent: its links live on the
// page as cards, so asking for a profile URL here would be asking which of them is the real one
// (plans/LEAD_GEN_PAGES.md §8). Also the form's required-field check, so removing it from this map is what
// lets a Social Page save with nothing typed.
function leadTargetLabelFor(action) {
  if (action === "call_number") return "Phone number";
  if (action === "external_url") return "Destination URL";
  return "";
}

// Tip amounts, checked where the tenant can read the reason. The server enforces the same rules (it owns
// the range outright and overwrites it), so this is the message, not the guard.
function validateTipAmounts() {
  const price = form.value.prices[0];
  if (!price || price.pricing_model !== "customer_chooses") return "";
  const presets = (price.presets || []).map(Number).filter((amount) => amount > 0);
  if (presets.some((amount) => amount < TIP_MIN || amount > TIP_MAX)) {
    return `Tip amounts must be between ${formatMoney(TIP_RULES.min_amount, "usd")} and ${formatMoney(TIP_RULES.max_amount, "usd")}.`;
  }
  if (new Set(presets).size !== presets.length) return "Each tip amount must be different.";
  const cap = maxTipPresets(price.allow_custom !== false);
  if (presets.length > cap) {
    return `At most ${cap} tip amounts fit in the row${price.allow_custom !== false ? " alongside “enter your own”" : ""}.`;
  }
  return "";
}

function validateProductForm() {
  if (!form.value.name.trim()) return "Product name is required.";
  // Required wherever it is ASKED FOR, and nowhere else. The full form always asks. The wizard asks only on
  // the flow that has one -- a tip jar files itself under "tip" and a lead magnet is never sold -- and
  // demanding one on those pointed the tenant at a field that was not on their screen, which rejected every
  // product the wizard could produce (2026-09-13).
  const categoryAsked = !wizardMode.value || wizardIntent.value === "transaction";
  if (categoryAsked && !form.value.product_category) return "Choose a product category.";
  const tipError = validateTipAmounts();
  if (tipError) return tipError;
  if (form.value.product_intent === "lead_gen" && leadTargetLabelFor(form.value.lead_capture.action) && !form.value.lead_capture.target) {
    return `${form.value.lead_capture.label} requires a target.`;
  }
  if (form.value.product_intent === "transaction" && form.value.prices.some((price) => Number(price.quantity || 0) < 1)) return "Each price quantity must be at least 1.";
  // Caught here as well as server-side, so the tenant is told on the screen holding the field rather than by
  // a rejected save. A recurring price with no interval used to save happily and then charge once.
  if (form.value.prices.some((price) => price.pricing_model === "recurring" && !price.billing_interval)) {
    return "Choose a billing interval for your recurring price.";
  }
  return "";
}

async function saveProduct() {
  formError.value = validateProductForm();
  if (formError.value) return;
  try {
    const saved = await store.createProduct(form.value);
    const wasNew = !editingProduct.value;
    closeCreateModal();
    // The fork: the product exists, so the only thing left to ask is what the AI may say about it. Offered
    // rather than forced, and only for something that is actually SOLD — a lead magnet or a tip jar has no
    // landing page of this shape (plans/AI_PAGE_BRIEF.md v2 §4).
    if (wasNew && canBuildWithAi(saved)) aiForProduct.value = saved;
  } catch (error) {
    formError.value = error.message;
  }
}

const aiForProduct = ref(null);
// The tenant's active Stripe mode, so a page generated in sandbox lands in the sandbox partition rather
// than beside live data.
const currentStripeMode = computed(() => getStripeMode());

function closeAiPanel() {
  aiForProduct.value = null;
}

function openGeneratedPage(page) {
  // The generated page is a DRAFT, so the useful next stop is the builder rather than a preview. Reload
  // first: the product now carries the ai_context the step just saved, and a stale row would prefill the
  // panel with the old answers next time.
  aiForProduct.value = null;
  loadAll(true);
  if (page?.page_id && navigateTo) navigateTo("landingPages", { pageId: page.page_id });
}

// A page is generated around a price and a thing being sold. Services are their own document with their own
// wizard and a booking CTA, so v1 of the fork is products only.
function canBuildWithAi(product) {
  if (!product || product.__service) return false;
  if (product.product_type === "service") return false;
  return product.product_intent !== "lead_gen" && product.product_intent !== "tip_jar";
}

function canSyncProduct(product) {
  // Payment products push to Stripe; lead-gen (non-canonical) products never sync. Offer a manual sync whenever
  // the product isn't successfully synced yet — this covers grandfathered products stuck in "pending" (created
  // before auto-sync existed) as well as "failed" retries, so neither needs a dummy edit-and-save.
  if (product?.product_intent === "lead_gen" || product?.canonical === false) return false;
  return product?.sync?.status !== "success";
}

async function syncProduct(product) {
  syncing.value = true;
  try {
    const body = await store.syncToStripe(product);
    if (body?.product) selectedProduct.value = body.product;
  } catch {
    /* store surfaces the error banner */
  } finally {
    syncing.value = false;
  }
}

async function checkDrift(product) {
  syncing.value = true;
  try {
    const body = await store.checkDrift(product);
    if (body?.product) selectedProduct.value = body.product;
  } catch {
    /* store surfaces the error banner */
  } finally {
    syncing.value = false;
  }
}

function syncBadgeText(product) {
  if (product?.sync?.status === "drift") return "Drift";
  if (product?.sync?.status === "failed") return "Sync failed";
  if (product?.sync?.status === "success" || product?.stripe_product_id) return "Synced";
  return "Not synced";
}

function syncBadgeClass(product) {
  if (product?.sync?.status === "drift") return "warning";
  if (product?.sync?.status === "failed") return "archived";
  if (product?.sync?.status === "success" || product?.stripe_product_id) return "active";
  return "inactive";
}

async function handleImageFiles(files) {
  if (!files.length) return;
  const validFiles = files.filter((file) => file.type.startsWith("image/") && file.size <= 10 * 1024 * 1024);
  const rejected = files.length - validFiles.length;
  if (rejected) {
    uploadStatus.value = `${rejected} file${rejected === 1 ? "" : "s"} skipped. Use image files up to 10MB.`;
    uploadStatusKind.value = "error";
  }
  const remainingSlots = 8 - imageUrlList().length;
  if (remainingSlots <= 0) {
    uploadStatus.value = "Stripe products support a maximum of 8 images.";
    uploadStatusKind.value = "error";
    return;
  }
  const uploadFiles = validFiles.slice(0, remainingSlots);
  if (!uploadFiles.length) return;
  uploadStatusKind.value = "uploading";
  uploadStatus.value = `Uploading ${uploadFiles.length} image${uploadFiles.length === 1 ? "" : "s"}...`;
  let completed = 0;
  for (const file of uploadFiles) {
    try {
      const { url, dims, imageId } = await uploadProductImage(file);
      addUploadedImage(url, dims, imageId);
      completed += 1;
      uploadStatus.value = `Uploaded ${completed}/${uploadFiles.length} image${uploadFiles.length === 1 ? "" : "s"}...`;
    } catch (error) {
      uploadStatus.value = `Failed to upload ${file.name}: ${error.message}`;
      uploadStatusKind.value = "error";
      return;
    }
  }
  uploadStatus.value = `Uploaded ${completed} image${completed === 1 ? "" : "s"}.`;
  uploadStatusKind.value = "success";
}

// The SHARED uploader (api/uploads.js), not a second copy. Products carried its own presign-upload-poll
// with its own candidate list and its own poll timings, and the only thing that kept it working was a
// larger opening delay: the shared one probed at 400ms, accepted the `original` before any rendition
// existed, and a page then asked for a rendition that was never made (2026-10-12). One flow, one fix.
async function uploadProductImage(file) {
  return uploadImage(file, { basePrefix: "products" });
}

function addUploadedImage(url, dims, imageId) {
  if (!url) return;
  // Keep the asset id against the URL so this image stays croppable after the modal closes.
  if (imageId) form.value.image_assets = { ...(form.value.image_assets || {}), [url]: imageId };
  form.value.uploaded_images = [...new Set([...form.value.uploaded_images, url])].slice(0, 8);
  form.value.images = [...new Set([...String(form.value.images || "").split(/\n+/).map((line) => line.trim()).filter(Boolean), url])].slice(0, 8).join("\n");
  recordImageDims(form.value.image_dims, url, dims);
}

// A product photo is an ASSET: it appears on the hero carousel, price cards, listicle slides AND in
// og:image and Product JSON-LD. Meta tags are URLs no stylesheet can reach, so the crop is baked into a
// derivative and the stored URL becomes the cropped one (plans/IMAGE_CROPPER.md).
const croppingUrl = ref("");
const cropBusy = ref(false);

function cropAssetId(url) {
  return (form.value.image_assets || {})[url] || (form.value.image_crops || {})[url]?.image_id || "";
}
function cropSourceUrl(url) {
  return (form.value.image_crops || {})[url]?.original_url || url;
}
function existingCrop(url) {
  return (form.value.image_crops || {})[url] || null;
}
function canCrop(url) {
  // Pasted URLs and images uploaded before cropping existed have no asset id, so there is nothing to
  // crop from -- the service crops the original it holds, not whatever a URL happens to point at.
  return Boolean(cropAssetId(url));
}

function replaceImageUrl(oldUrl, newUrl) {
  form.value.uploaded_images = form.value.uploaded_images.map((u) => (u === oldUrl ? newUrl : u));
  form.value.images = String(form.value.images || "")
    .split(/\n+/).map((line) => (line.trim() === oldUrl ? newUrl : line.trim())).filter(Boolean).join("\n");
}

async function applyProductCrop(rect) {
  const oldUrl = croppingUrl.value;
  const id = cropAssetId(oldUrl);
  const original = cropSourceUrl(oldUrl);
  cropBusy.value = true;
  uploadStatusKind.value = "";
  uploadStatus.value = "Applying crop...";
  try {
    const url = await cropImage(id, rect, cropBox(rect.ar));
    replaceImageUrl(oldUrl, url);
    const assets = { ...(form.value.image_assets || {}) };
    delete assets[oldUrl];
    assets[url] = id;
    form.value.image_assets = assets;
    const crops = { ...(form.value.image_crops || {}) };
    delete crops[oldUrl];
    crops[url] = { ...rect, image_id: id, original_url: original };
    form.value.image_crops = crops;
    uploadStatus.value = "Crop applied.";
    croppingUrl.value = "";
  } catch (error) {
    uploadStatusKind.value = "error";
    uploadStatus.value = error.message || "The crop could not be applied.";
  } finally {
    cropBusy.value = false;
  }
}

function imageUrlList() {
  return [...new Set([
    ...form.value.uploaded_images,
    ...String(form.value.images || "").split(/\n+/).map((line) => line.trim()).filter(Boolean),
  ])];
}

function shortImageName(url) {
  try {
    const parsed = new URL(url);
    return parsed.pathname.split("/").filter(Boolean).pop() || parsed.hostname;
  } catch {
    return url;
  }
}

function confirmStatusChange(product) {
  pendingStatusProduct.value = product;
  pendingStatus.value = lifecycleStatus(product) === "archived" ? "active" : "archived";
}

async function applyStatusChange() {
  if (!pendingStatusProduct.value) return;
  await store.setStatus(pendingStatusProduct.value, pendingStatus.value);
  pendingStatusProduct.value = null;
}
</script>
