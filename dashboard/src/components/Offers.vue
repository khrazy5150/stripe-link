<template>
  <section class="page">
    <header class="page-header">
      <div>
        <h1>Offers</h1>
        <p>Configure offers for your clients</p>
      </div>
    </header>

    <section class="dashboard-card offer-management-card">
      <header class="dashboard-card-header">
        <h2>Offer Configuration</h2>
        <div class="button-row">
          <button class="secondary-action" type="button" @click="openOfferModal()">+ Add Offer</button>
          <button class="secondary-action" type="button" :disabled="offersLoading" @click="loadOffers">
            {{ offersLoading ? "Loading..." : "Load Offers" }}
          </button>
          <button class="primary-action" type="button" disabled>Save All</button>
        </div>
      </header>

      <div class="offer-card-body">
        <div v-if="offersError" class="keys-status-banner error">{{ offersError }}</div>
        <div v-else-if="offersMessage" class="keys-status-banner">{{ offersMessage }}</div>

        <div class="offer-status-filter">
          <label>
            <span>Search</span>
            <input
              v-model.trim="offerSearchQuery"
              type="search"
              placeholder="Name, slug, product..."
              @focus="ensureOffersLoaded()"
            />
          </label>
          <label>
            <span>Status</span>
            <select v-model="offerStatusFilter" @focus="ensureOffersLoaded()">
              <option value="active">Active</option>
              <option value="archived">Archived</option>
              <option value="all">All</option>
            </select>
          </label>
        </div>

        <div v-if="!offers.length" class="offer-empty-state">
          {{ offersLoading ? "Loading offers..." : offersLoaded ? 'No offers found. Click "+ Add Offer" to configure one.' : 'Click "Load Offers" to see offers.' }}
        </div>
        <div v-else-if="!visibleOffers.length" class="offer-empty-state">
          No {{ offerStatusFilter === 'all' ? '' : offerStatusFilter }} offers to show.
        </div>

        <div v-else class="product-card-list">
          <ListCard
            v-for="offer in visibleOffers"
            :key="offer.offer_id"
            :image="offerImage(offer)"
            :icon-color-key="offer.offer_id"
            :title="offer.name"
            :archived="offer.status === 'archived'"
          >
            <template #icon>
              <svg class="offer-card-icon" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M20 12v7.5A1.5 1.5 0 0 1 18.5 21h-13A1.5 1.5 0 0 1 4 19.5V12m16 0H4m16 0h-4.5A3.5 3.5 0 0 0 19 8.5 2.5 2.5 0 0 0 14.5 7L12 12m-8 0h4.5A3.5 3.5 0 0 1 5 8.5 2.5 2.5 0 0 1 9.5 7L12 12m0 0v9" />
              </svg>
            </template>
            <template #badge>
              <span class="offer-intent-badge" :class="offer.product_intent">{{ intentLabel(offer.product_intent) }}</span>
            </template>
            <template #description>
              <p><strong>Type:</strong> {{ derivedOfferTypeLabel(offer) }}</p>
              <p :title="itemSummaryTitle(offer)"><strong>Items:</strong> {{ itemSummary(offer) }}</p>
            </template>
            <template #actions>
              <button type="button" class="secondary-action" @click="viewOffer(offer)">View</button>
              <button type="button" class="secondary-action" @click="editOffer(offer)">Edit</button>
              <button type="button" class="secondary-action" @click="setOfferStatus(offer, offer.status === 'archived' ? 'active' : 'archived')">
                {{ offer.status === "archived" ? "Restore" : "Archive" }}
              </button>
              <button
                v-if="offer.status === 'archived'"
                type="button"
                class="secondary-action danger-action"
                @click="requestDeleteOffer(offer)"
              >
                Delete
              </button>
            </template>
          </ListCard>
        </div>
      </div>
    </section>

    <div v-if="showOfferModal" class="modal-backdrop" @click.self="closeOfferModal">
      <section class="modal-card offer-modal" role="dialog" aria-modal="true" aria-labelledby="offerModalTitle">
        <header class="modal-card-header">
          <h2 id="offerModalTitle">{{ editingOfferId ? "Edit Offer" : "Create New Offer" }}</h2>
          <button type="button" class="modal-close" aria-label="Close create offer modal" @click="closeOfferModal">×</button>
        </header>

        <form class="offer-form" @submit.prevent="createOffer">
          <section class="offer-form-section">
            <label class="offer-field">
              <span>1. Select Items <strong>*</strong></span>
              <button type="button" class="secondary-action stretch" @click="openProductSelector">
                Select Items Visually
              </button>
              <small>Pick every product in this offer — landing items plus any order-bump / upsell / downsell products. Each product's role is inferred from its pricing context (set in Products), so there's nothing more to configure here.</small>
            </label>

            <div class="selected-products-list">
              <div v-if="!selectedItems.length" class="selected-products-empty">No items selected</div>
              <template v-else>
                <button
                  v-for="item in selectedItems"
                  :key="item.kind + ':' + item.id"
                  type="button"
                  class="selected-product-badge"
                  @click="removeSelectedItem(item)"
                >
                  <span>{{ item.name }}</span>
                  <span aria-hidden="true">×</span>
                </button>
              </template>
            </div>

            <!-- Products the saved document has nowhere to put. Shown as soon as one is selected, so a
                 tenant learns it before pressing Update rather than by watching the chip disappear. -->
            <div v-if="unplaceableProducts.length" class="keys-status-banner warning offer-unplaceable">
              <p v-for="item in unplaceableProducts" :key="item.id">
                <strong>{{ item.name }}</strong> will not appear anywhere in this offer — it {{ item.reason }}
              </p>
              <p>Set its prices in Products, or remove it from the items above.</p>
            </div>

            <div v-if="landingProducts.length" class="offer-field">
              <span>Detected Offer Type</span>
              <div class="offer-type-row">
                <span class="offer-type-badge">{{ detectedOfferTypeLabel }}</span>
                <small>{{ detectedOfferTypeDescription }}</small>
              </div>
            </div>
          </section>

          <!-- Every service on the offer, complete or not. This used to wait for a COMPLETE row, so a service
               with nothing to charge by was on the offer and nowhere on the form. -->
          <section v-if="serviceEditRows.length" class="offer-form-section">
            <header class="offer-section-header">
              <div>
                <h3>Service Options</h3>
                <p>Choose whether the customer pays first then books, or books first and pays via invoice.</p>
              </div>
            </header>
            <div class="offer-three-column">
              <label class="offer-field">
                <span>Booking flow</span>
                <select v-model="form.service_booking_flow">
                  <option value="pay_then_book">Pay first, then book</option>
                  <option value="book_then_pay">Book first, pay later</option>
                </select>
              </label>
              <label v-if="scheduledServiceCount > 1 && form.service_selection !== 'choice'" class="offer-field">
                <span>Scheduling</span>
                <select v-model="form.service_booking_mode">
                  <option value="single_visit">One combined visit</option>
                  <option value="separate_visits">Separate visits</option>
                </select>
              </label>
              <label v-if="serviceEditRows.length > 1" class="offer-field">
                <span>Item Mode</span>
                <select v-model="form.service_selection">
                  <option value="bundle">All of them (bundle)</option>
                  <option value="choice">Buyer chooses one</option>
                </select>
              </label>
            </div>
            <p v-if="serviceEditRows.length > 1" class="offer-hint">
              {{ form.service_selection === "choice"
                ? "The landing page shows these as alternatives and charges only the one the buyer picks — a 60, 90 or 120 minute massage."
                : "All of these are sold together in one purchase — a massage AND a facial." }}
            </p>

            <div v-if="serviceEditRows.length" class="offer-items-list">
              <article v-for="row in serviceEditRows" :key="row.service_id" class="offer-item-editor">
                <header>
                  <div>
                    <h4>{{ serviceObjFor(row.service_id)?.name || "Untitled Service" }}</h4>
                    <p>{{ row.service_id }}</p>
                  </div>
                </header>
                <p v-if="!servicePricesFor(row.service_id).length" class="field-error" role="alert">
                  {{ serviceWithoutPriceMessage("This service", { hasPrices: false }) }}
                </p>
                <label v-if="servicePricesFor(row.service_id).length > 1" class="offer-field">
                  <span>Item Mode</span>
                  <select v-model="row.mode">
                    <option value="fixed">Fixed price</option>
                    <option value="selectable">Buyer chooses</option>
                  </select>
                </label>

                <label v-if="row.mode !== 'selectable'" class="offer-field">
                  <span>Price</span>
                  <select v-model="row.price_id">
                    <option v-for="price in servicePricesFor(row.service_id)" :key="price.price_id" :value="price.price_id">
                      {{ servicePriceOptionLabel(price) }}
                    </option>
                  </select>
                  <small v-if="servicePricesFor(row.service_id).length > 1">
                    This service has more than one price. The landing page sells the one chosen here.
                  </small>
                </label>

                <div v-if="row.mode === 'selectable'" class="selectable-price-list">
                  <div class="selectable-price-heading">
                    <span>Selectable Prices</span>
                    <small>Default price must be one of the selected options.</small>
                  </div>
                  <label v-for="price in servicePricesFor(row.service_id)" :key="price.price_id" class="selectable-price-row">
                    <input
                      type="checkbox"
                      :checked="row.selectable_price_ids.includes(price.price_id)"
                      @change="toggleServicePrice(row, price.price_id)"
                    />
                    <span>{{ servicePriceOptionLabel(price) }}</span>
                    <input
                      v-model.trim="row.labels[price.price_id]"
                      type="text"
                      placeholder="Label"
                      aria-label="Selectable price label"
                    />
                    <label class="default-price-choice">
                      <input v-model="row.default_price_id" type="radio" :value="price.price_id" />
                      <span>Default</span>
                    </label>
                  </label>
                </div>
                <label v-if="form.service_selection === 'choice' && serviceEditRows.length > 1" class="default-price-choice">
                  <input v-model="form.default_service_id" type="radio" :value="row.service_id" />
                  <span>Default</span>
                </label>
              </article>
            </div>
          </section>

          <section v-if="selectedProducts.length || hasService" class="offer-form-section">
            <div class="offer-two-column">
              <label class="offer-field">
                <span>Offer Label <strong>*</strong></span>
                <input v-model.trim="form.name" type="text" placeholder="Name this offer..." required @input="onLabelInput" />
                <small>Auto-generated label (you can modify it)</small>
              </label>

              <label class="offer-field">
                <span>Slug <strong>*</strong></span>
                <input v-model.trim="form.slug" class="font-mono" type="text" placeholder="auto-generated-from-label" required @input="form.userEditedSlug = true" />
                <small v-if="slugCollisionResolved && !form.userEditedSlug">URL-friendly identifier — another offer already uses that slug, so this one was numbered. Edit it if you'd rather choose.</small>
                <small v-else>URL-friendly identifier</small>
              </label>
            </div>

            <!-- NO BRAND PICKER HERE, deliberately. The offer PRESENTS its products' own brand (Product
                 identifiers -> Product Brand), which the server derives on save (author, 2026-11-29); it is
                 shown here, never typed. The SELLER is the page's Site, and a branded store's own brand is
                 picked in the page builder, scoped to that Site (plans/SITE_AS_BUSINESS_IDENTITY.md §P3b). -->
            <p v-if="landingProducts.length" class="field-note">
              <template v-if="productBrand">Brand: <strong>{{ productBrand }}</strong>, from the product.</template>
              <template v-else>No brand: the product has none. Add one under the product's identifiers if it has a maker's brand.</template>
            </p>

            <div v-if="landingProducts.length" class="detected-offer-type">
              <span>{{ detectedOfferTypeLabel }}</span>
              <strong>{{ detectedOfferTypeDescription }}</strong>
            </div>
          </section>

          <section v-if="landingProducts.length" class="offer-form-section">
            <header class="offer-section-header">
              <div>
                <h3>Offer Items</h3>
                <p>Choose fixed prices or customer-selectable price options.</p>
              </div>
            </header>

            <div class="offer-items-list">
              <article v-for="product in landingProducts" :key="productId(product)" class="offer-item-editor">
                <header>
                  <div>
                    <h4>{{ product.name || "Untitled Product" }}</h4>
                    <p>{{ product.product_id }}</p>
                  </div>
                  <button class="secondary-action compact" type="button" @click="removeSelectedProduct(productId(product))">Remove</button>
                </header>

                <div class="offer-three-column">
                  <label class="offer-field">
                    <span>Item Mode</span>
                    <select v-model="itemConfig(product).mode">
                      <option value="fixed">Fixed price</option>
                      <option value="selectable">Buyer chooses</option>
                    </select>
                  </label>

                  <label v-if="itemConfig(product).mode === 'fixed'" class="offer-field">
                    <span>Price</span>
                    <select v-model="itemConfig(product).price_id">
                      <option v-for="price in landingPrices(product)" :key="price.price_id" :value="price.price_id">
                        {{ priceOptionLabel(price) }}
                      </option>
                    </select>
                  </label>

                  <label v-if="itemConfig(product).mode === 'fixed'" class="offer-field">
                    <span>Line Quantity</span>
                    <input v-model.number="itemConfig(product).quantity" min="1" type="number" />
                  </label>
                </div>

                <div v-if="itemConfig(product).mode === 'selectable'" class="selectable-price-list">
                  <div class="selectable-price-heading">
                    <span>Selectable Prices</span>
                    <small>Default price must be one of the selected options.</small>
                  </div>
                  <label v-for="price in landingPrices(product)" :key="price.price_id" class="selectable-price-row">
                    <input
                      type="checkbox"
                      :checked="itemConfig(product).selectable_price_ids.includes(price.price_id)"
                      @change="toggleSelectablePrice(product, price.price_id)"
                    />
                    <span>{{ priceOptionLabel(price) }}</span>
                    <input
                      v-model.trim="itemConfig(product).labels[price.price_id]"
                      type="text"
                      placeholder="Label"
                      aria-label="Selectable price label"
                    />
                    <input
                      v-model.trim="itemConfig(product).badges[price.price_id]"
                      type="text"
                      placeholder="Badge"
                      aria-label="Selectable price badge"
                    />
                    <label class="default-price-choice">
                      <input v-model="itemConfig(product).default_price_id" type="radio" :value="price.price_id" />
                      <span>Default</span>
                    </label>
                    <div
                      class="selectable-price-image-controls"
                      :class="{ 'has-image-preview': itemConfig(product).price_image_urls[price.price_id] }"
                    >
                      <div
                        v-if="itemConfig(product).price_image_urls[price.price_id]"
                        class="selectable-price-image-preview"
                      >
                        <img
                          :src="itemConfig(product).price_image_urls[price.price_id]"
                          :alt="`${priceOptionLabel(price)} image preview`"
                        />
                      </div>
                      <input
                        :ref="(el) => setPriceImageInput(product, price.price_id, el)"
                        type="file"
                        accept="image/*"
                        hidden
                        @change="handlePriceImagePicked(product, price.price_id, $event)"
                      />
                      <button
                        class="secondary-action compact"
                        type="button"
                        :disabled="Boolean(itemConfig(product).price_image_uploading[price.price_id])"
                        @click.prevent="triggerPriceImageUpload(product, price.price_id)"
                      >
                        {{ itemConfig(product).price_image_uploading[price.price_id] ? "Uploading..." : "Upload Image" }}
                      </button>
                      <input
                        v-model.trim="itemConfig(product).price_image_urls[price.price_id]"
                        type="url"
                        placeholder="Optional price image URL"
                        aria-label="Selectable price image URL"
                      />
                    </div>
                    <div v-if="itemConfig(product).price_image_errors[price.price_id]" class="price-image-error">
                      {{ itemConfig(product).price_image_errors[price.price_id] }}
                    </div>
                    <!-- Says what this image does NOT do. A checkout line sends only the price id, so
                         Stripe renders the image on the synced Stripe PRODUCT and shows the first one;
                         every tier here is a price on that one product, so they cannot differ at
                         checkout. Finding that out otherwise means buying something and looking. -->
                    <small
                      v-if="itemConfig(product).price_image_urls[price.price_id]"
                      class="field-note"
                    >Shown on this price card. Stripe's checkout page shows the product's first image —
                      reorder the images in Products to change that.</small>
                  </label>
                </div>
              </article>
            </div>
          </section>

          <section v-if="landingProducts.length" class="offer-form-section">
            <header class="offer-section-header">
              <div>
                <h3>Discount</h3>
                <p>Coupons are Stripe-first. Display-only discounts still live on products/prices.</p>
              </div>
            </header>

            <div class="offer-three-column">
              <label class="offer-field">
                <span>Discount Mode</span>
                <select v-model="form.discount.mode" :disabled="productIntent === 'lead_gen'">
                  <option value="none">No Discount</option>
                  <option value="auto">Auto Discount</option>
                  <option value="coupon_code">Coupon Code</option>
                </select>
              </label>

              <div v-if="form.discount.mode === 'coupon_code'" class="offer-field">
                <span>Coupon <strong>*</strong></span>
                <div class="coupon-select-row">
                  <input :value="selectedCouponLabel" class="font-mono" type="text" placeholder="Select a coupon" readonly required />
                  <button class="secondary-action compact" type="button" @click="openCouponSelector">
                    Select Coupon
                  </button>
                </div>
              </div>

              <label v-if="form.discount.mode === 'auto'" class="offer-field">
                <span>Discount Type</span>
                <select v-model="form.discount.type">
                  <option value="percent">Percent</option>
                  <option value="fixed">Fixed Amount</option>
                </select>
              </label>

              <label v-if="form.discount.mode === 'auto'" class="offer-field">
                <span>Value <strong>*</strong></span>
                <input v-model.number="form.discount.value" min="0" type="number" required />
              </label>

              <label v-if="form.discount.mode === 'auto'" class="offer-field">
                <span>Duration</span>
                <select v-model="form.discount.duration">
                  <option value="once">Once</option>
                  <option value="repeating">Repeating</option>
                  <option value="forever">Forever</option>
                </select>
              </label>

              <label v-if="form.discount.mode === 'auto' && form.discount.duration === 'repeating'" class="offer-field">
                <span>Duration Months</span>
                <input v-model.number="form.discount.duration_months" min="1" type="number" />
              </label>
            </div>
          </section>

          <section v-if="landingProducts.length && productIntent === 'transaction'" class="offer-form-section">
            <header class="offer-section-header">
              <div>
                <h3>Checkout</h3>
                <p>Payment and subscription behavior comes from checkout mode and selected prices.</p>
              </div>
            </header>

            <div class="offer-three-column">
              <label class="offer-field">
                <span>Phone Number Collection</span>
                <select v-model="form.checkout.phone_number_collection">
                  <option value="inherit">Inherit from tenant settings</option>
                  <option value="enabled">Enabled</option>
                  <option value="disabled">Disabled</option>
                </select>
              </label>

              <label class="checkbox-row offer-checkbox-inline">
                <input v-model="form.checkout.allow_promotion_codes" type="checkbox" />
                <span>Allow promotion codes</span>
              </label>

              <label v-if="form.checkout.allow_promotion_codes" class="offer-field">
                <span>Promotion Code <strong>*</strong></span>
                <input v-model.trim="form.checkout.promotion_code" class="font-mono" type="text" placeholder="SAVE10" required />
              </label>
            </div>
          </section>

          <!-- Deliberately SMALL. The Offer answers only "does this ship, and does it override the default" --
               no zone editor, no carrier config, no second copy of the tenant shipping system, because that
               is how a tenant ends up asking why an offer says $9 when the Shipping screen says $7
               (plans/SHIPPING_ELEMENT.md). Hidden entirely unless something here actually ships. -->
          <section v-if="hasPhysicalItems && productIntent === 'transaction'" class="offer-form-section">
            <header class="offer-section-header">
              <div>
                <h3>Shipping</h3>
                <p>Your shipping zones decide what buyers pay. Set an override here only if this offer should
                  differ —
                  <button v-if="navigateTo" class="link-action" type="button" @click="navigateTo('shipping')">Shipping settings</button>
                  <span v-else>Shipping settings</span>
                  is where zones live.</p>
              </div>
            </header>

            <div class="offer-three-column">
              <label class="offer-field">
                <span>Eligibility</span>
                <select v-model="form.shipping.eligibility">
                  <option value="physical">Ships to the buyer</option>
                  <option value="none">No shipping</option>
                </select>
              </label>

              <label v-if="form.shipping.eligibility === 'physical'" class="offer-field">
                <span>Shipping charge</span>
                <select v-model="form.shipping.override">
                  <option value="none">Use my shipping zones</option>
                  <option value="free">Free for this offer</option>
                  <option value="flat">A flat amount</option>
                  <option value="calculated">Always calculate a rate</option>
                </select>
              </label>

              <label v-if="form.shipping.eligibility === 'physical' && form.shipping.override === 'flat'"
                     class="offer-field">
                <span>Flat amount <strong>*</strong></span>
                <input v-model.trim="form.shipping.amount" type="text" inputmode="decimal" placeholder="12.99" />
              </label>

              <!-- FREE OVER A THRESHOLD. The engine has honoured `free_above_amount` since zones shipped
                   and no screen could set it, so no tenant could offer the one shipping promise every
                   other platform makes (plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P3). -->
              <label v-if="form.shipping.eligibility === 'physical'" class="offer-field">
                <span>Free shipping over</span>
                <input v-model.trim="form.shipping.free_above_amount" type="text" inputmode="decimal"
                       placeholder="No threshold" />
              </label>
            </div>

            <!-- A threshold is a promise to lose MORE the more a buyer buys, unless the cost was recovered
                 in the price. Said plainly, because that is the whole reason Smart Pricing matters and the
                 number looks free either way. -->
            <p v-if="form.shipping.eligibility === 'physical' && thresholdSet" class="field-hint">
              Orders over {{ form.shipping.free_above_amount }} ship free on your cheapest option. Faster
              options stay paid. Bigger orders cost you more to post, so build that into your prices or it
              comes out of your margin.
            </p>

            <p v-if="form.shipping.eligibility === 'none'" class="field-hint">
              Nothing is charged for shipping and no address is needed, whatever your zones say.
            </p>
            <p v-else-if="form.shipping.override !== 'none'" class="field-hint">
              {{ shippingOverrideNote }}
            </p>
          </section>

          <!-- HOW the after-registration offer is illustrated. WHAT it sells is still derived from the
               product's "after registering" price; the picture is this offer's choice, because the same
               product can sit behind several offers (presentation.post_registration). -->
          <section v-if="registrationAddOns.length" class="offer-form-section">
            <header class="offer-section-header">
              <div>
                <h3>After-registration offer</h3>
                <p>Shown once, to people who have just registered: {{ registrationAddOns[0].name }}.</p>
              </div>
            </header>
            <div class="offer-field">
              <span>Offer image <small>(Optional)</small></span>
              <div v-if="form.after_registration.image === 'product'" class="after-registration-image">
                <img v-if="registrationAddOnImage" :src="toAssetCdnUrl(registrationAddOnImage)" alt="Product image" />
                <p class="field-hint">
                  {{ registrationAddOnImage
                    ? "Using the product's image. It follows the product if you change it there."
                    : "This product has no image yet, so the offer shows text only." }}
                </p>
              </div>
              <div class="builder-upload-stack">
                <ImageUploadField
                  :model-value="form.after_registration.image === 'custom' ? form.after_registration.image_url : ''"
                  :crop="form.after_registration.image_crop"
                  :ratios="imageRatios.asset.product"
                  :uploader="uploadAfterRegistrationImage"
                  bake
                  label="Select or upload an image"
                  alt="Offer image preview"
                  @update:model-value="setAfterRegistrationImage"
                  @update:crop="(rect) => (form.after_registration.image_crop = rect)"
                />
                <button
                  v-if="form.after_registration.image !== 'product'"
                  type="button"
                  class="secondary-action compact"
                  @click="useProductImageAfterRegistration"
                >Use existing product image</button>
                <button
                  v-if="form.after_registration.image !== 'none'"
                  type="button"
                  class="secondary-action compact"
                  @click="clearAfterRegistrationImage"
                >Remove image</button>
              </div>
              <p v-if="form.after_registration.image === 'none'" class="field-hint">
                No image: the offer shows its name, description and price only.
              </p>
            </div>
          </section>

          <section v-if="landingProducts.length && productIntent === 'transaction'" class="offer-form-section">
            <header class="offer-section-header">
              <div>
                <h3>Purchase Flow</h3>
                <p>Read-only. Every step is inferred from your selected products' pricing contexts (set in Products → pricing context) — nothing to choose here.</p>
              </div>
            </header>

            <PurchaseFlowDiagram :offer-name="form.name" :stages="offerFunnelStages" />
          </section>

          <!-- WHAT THE PLATFORM UNDERSTANDS about this offer. The deterministic half is computed on every
               read and needs no button; this is the half only a model can answer, and it costs a
               generation, so it is tenant-triggered and the cost is said before the click
               (plans/OFFER_SEMANTIC_P4.md P4.1). Only on an EXISTING offer: enrichment reads the SAVED
               document, so there is nothing to enrich until there is one. -->
          <section v-if="editingOfferId" class="modal-form-section">
            <header class="modal-section-header">
              <div>
                <h3>Understanding</h3>
                <p>
                  What this offer is <em>for</em> — the problems it solves, the objections it meets, who it
                  is aimed at. Your pages and campaigns read this; a catalogue cannot answer it.
                </p>
              </div>
            </header>

            <div class="offer-enrich-row">
              <button class="secondary-action" type="button" :disabled="enriching || !canEnrich"
                      @click="enrichOffer">
                {{ enriching ? "Thinking…" : (enrichedModel ? "Refresh understanding" : "✨ Enhance with AI") }}
              </button>
              <!-- SAID BEFORE THE CLICK, and that includes what is left. Discovering the price
                   afterwards is the entire class of complaint this prevents. -->
              <small v-if="canEnrich" class="field-note">
                Uses one AI generation{{ enrichRemaining }}. Reads the offer as last saved.
              </small>
            </div>

            <!-- DISABLED IS NOT ENOUGH. A greyed button with no explanation tells a tenant nothing and
                 gives them nowhere to go, and the two reasons need different actions -- "not on your
                 plan" is an upgrade, "used them all" is a wait. The server already writes the sentence
                 (`ai_quota.may_generate`), so it is shown rather than reworded here. -->
            <div v-if="!canEnrich && enrichBlockedReason" class="keys-status-banner is-prose">
              <span class="banner-line">{{ enrichBlockedReason }}</span>
            </div>

            <div v-if="enrichError" class="keys-status-banner error">{{ enrichError }}</div>
            <div v-else-if="enrichNotice" class="keys-status-banner is-prose">
              <span class="banner-line">{{ enrichNotice }}</span>
            </div>

            <div v-if="enrichedPositioning" class="offer-enrich-result">
              <div v-for="block in enrichedPositioning" :key="block.key" class="offer-enrich-block">
                <h4>{{ block.label }}</h4>
                <ul>
                  <li v-for="(line, i) in block.items" :key="i">{{ line }}</li>
                </ul>
              </div>
              <p v-if="enrichedAudience" class="field-note">Aimed at: {{ enrichedAudience }}</p>
            </div>
          </section>

          <!-- ATTENTION. Placed immediately AFTER Understanding on purpose: post angles are derived from
               that understanding and nothing else, so when the service refuses for want of one the fix is
               the button directly above, and the banner below says exactly that
               (plans/ATTENTION_PRIMITIVE.md §10a).

               Gated on the service being CONFIGURED for this environment rather than assumed present --
               Attention is a separate stack and its base comes from app_config, so an unconfigured
               dashboard shows nothing instead of failing at a guessed host. Read-only and free: the
               service derives these deterministically, which is why there is no cost sentence here. -->
          <section v-if="editingOfferId && attentionAvailable" class="modal-form-section">
            <header class="modal-section-header">
              <div>
                <h3>Attention</h3>
                <p>
                  Post angles for this offer — one per content pillar, shaped for the platform you pick.
                  Nothing is posted anywhere; copy what you want to use.
                </p>
              </div>
            </header>

            <div class="offer-enrich-row">
              <button class="secondary-action" type="button" :disabled="attentionLoading"
                      @click="loadAttention">
                {{ attentionLoading ? "Deriving…" : (attentionBriefs.length ? "Refresh angles" : "Show post angles") }}
              </button>
              <select v-model="attentionChannel" @change="onAttentionChannelChange">
                <option v-for="channel in attentionChannels" :key="channel.key" :value="channel.key">
                  {{ channel.label }}
                </option>
              </select>
              <small class="field-note">Derived from the understanding above — no AI generation.</small>
            </div>

            <!-- The 409, answered with the action that fixes it. `semantic_model` is written by the button
                 above and by nothing else, so "no analysis yet" is the common first answer here. -->
            <div v-if="attentionNeedsUnderstanding" class="keys-status-banner is-prose">
              <span class="banner-line">
                Run “{{ enrichedModel ? "Refresh understanding" : "Enhance with AI" }}” above first — these
                angles are derived from that understanding, and saving the offer does not produce it.
              </span>
            </div>
            <div v-else-if="attentionError" class="keys-status-banner error">{{ attentionError }}</div>

            <div v-if="attentionBriefs.length" class="offer-enrich-result">
              <div v-for="brief in attentionBriefs" :key="brief.pillar" class="offer-enrich-block">
                <h4>{{ attentionPillarLabel(brief.pillar) }}</h4>
                <p class="field-note">{{ brief.goal }} · {{ attentionShape(brief) }}</p>
                <p class="offer-attention-anchor"><strong>{{ brief.anchor }}</strong></p>
                <ul>
                  <li v-for="(hook, i) in brief.hooks" :key="i">
                    {{ hook }}
                    <button class="link-action" type="button" @click="copyAttentionHook(hook)">
                      {{ attentionCopied === hook ? "Copied" : "Copy" }}
                    </button>
                  </li>
                </ul>
                <p class="field-note">{{ brief.brief }}</p>

                <!-- FINISHED COPY, per angle and on request. Per angle because writing five posts a
                     tenant may want one of would spend five generations on four they discard; the angle
                     above is already usable without this. The cost is said BEFORE the click, which is the
                     whole class of complaint that prevents. -->
                <div class="offer-enrich-row">
                  <button class="secondary-action" type="button"
                          :disabled="attentionWriting === brief.pillar || !canEnrich"
                          @click="writeAttentionPost(brief)">
                    {{ attentionWriting === brief.pillar
                        ? "Writing…"
                        : (attentionCopy[brief.pillar] ? "Rewrite this post" : "Write this post") }}
                  </button>
                  <small v-if="canEnrich" class="field-note">
                    Uses one AI generation{{ enrichRemaining }}.
                  </small>
                </div>
                <div v-if="attentionWriteError[brief.pillar]" class="keys-status-banner error">
                  {{ attentionWriteError[brief.pillar] }}
                </div>
                <div v-if="attentionCopy[brief.pillar]" class="offer-attention-copy">
                  <p><strong>{{ attentionCopy[brief.pillar].hook }}</strong></p>
                  <!-- `white-space: pre-wrap` territory: the model's paragraph breaks are the content,
                       and flattening them is the bug the landing renderer already had once. -->
                  <p v-if="attentionCopy[brief.pillar].body" class="offer-attention-body">{{ attentionCopy[brief.pillar].body }}</p>
                  <ol v-if="attentionCopy[brief.pillar].slides.length">
                    <li v-for="(slide, i) in attentionCopy[brief.pillar].slides" :key="i">{{ slide }}</li>
                  </ol>
                  <button class="link-action" type="button" @click="copyAttentionPost(brief.pillar)">
                    {{ attentionCopied === brief.pillar ? "Copied" : "Copy this post" }}
                  </button>
                </div>
              </div>

              <!-- WHICH PILLARS ARE MISSING, and why. The service answers this; showing four angles
                   instead of five without saying so reads as a bug rather than as an un-enriched field. -->
              <p v-if="attentionMissing.length" class="field-note">
                Not shown: {{ attentionMissing.map(attentionPillarLabel).join(", ") }} — this offer's
                understanding has nothing recorded for {{ attentionMissing.length === 1 ? "it" : "them" }} yet.
              </p>
              <button class="secondary-action" type="button" @click="copyAttentionAll">
                {{ attentionCopied === "__all__" ? "Copied" : "Copy all angles" }}
              </button>
            </div>

            <!-- A3/A4: the angles above become a DATED PLAN. Free and deterministic, like deriving them
                 -- the service decides which pillar lands on which day on which channel, and writing the
                 copy for any one post stays the metered step. -->
            <div class="offer-attention-plan">
              <h4>Plan a month of it</h4>
              <div class="offer-enrich-row">
                <select v-model="planIntensity">
                  <option v-for="level in planIntensities" :key="level.key" :value="level.key">
                    {{ level.label }}
                  </option>
                </select>
                <select v-model.number="planDays">
                  <option v-for="count in planDurations" :key="count" :value="count">
                    {{ count }} days
                  </option>
                </select>
                <button class="secondary-action" type="button" :disabled="planning"
                        @click="planCampaignForOffer">
                  {{ planning ? "Planning…" : (calendar.length ? "Re-plan" : "Build the plan") }}
                </button>
                <small class="field-note">No AI generation — this is a schedule, not copy.</small>
              </div>

              <div v-if="planError" class="keys-status-banner error">{{ planError }}</div>

              <!-- The plan predates the offer's current analysis. Reported, never auto-rebuilt: a
                   scheduled post rewriting itself under the tenant is the surprise A3 refuses. -->
              <div v-if="planOutdated" class="keys-status-banner is-prose">
                <span class="banner-line">
                  This plan was built from an earlier version of this offer's understanding. Re-plan to
                  use the current one.
                </span>
              </div>

              <table v-if="calendar.length" class="attention-calendar">
                <thead>
                  <tr><th>When</th><th>Angle</th><th>Where</th><th>About</th><th></th></tr>
                </thead>
                <tbody>
                  <tr v-for="post in calendar" :key="post.post_id"
                      :class="{ 'is-skipped': post.status === 'skipped' }">
                    <td>{{ formatPostDate(post.due_at) }}</td>
                    <td>{{ attentionPillarLabel(post.pillar) }}</td>
                    <td>{{ post.brief?.format_label || post.channel }}</td>
                    <td>{{ post.brief?.anchor }}</td>
                    <td class="attention-calendar-actions">
                      <button class="link-action" type="button" :disabled="amending === post.post_id"
                              @click="movePost(post, 1)">+1d</button>
                      <button class="link-action" type="button" :disabled="amending === post.post_id"
                              @click="movePost(post, 7)">+1w</button>
                      <button class="link-action" type="button" :disabled="amending === post.post_id"
                              @click="togglePostSkipped(post)">
                        {{ post.status === "skipped" ? "Restore" : "Skip" }}
                      </button>
                    </td>
                  </tr>
                </tbody>
              </table>

              <div v-if="calendar.length" class="offer-enrich-row">
                <button class="secondary-action" type="button" @click="copyCalendar">
                  {{ attentionCopied === "__plan__" ? "Copied" : "Copy the plan" }}
                </button>
                <button class="secondary-action" type="button" @click="downloadCalendar">
                  Download CSV
                </button>
                <small class="field-note">
                  {{ plannedCount }} planned{{ skippedCount ? `, ${skippedCount} skipped` : "" }}.
                </small>
              </div>
            </div>
          </section>

          <div v-if="formError" class="keys-status-banner error">{{ formError }}</div>

          <details v-if="latestDraftOffer" class="offer-json-preview">
            <summary>Generated offer JSON</summary>
            <pre>{{ JSON.stringify(latestDraftOffer, null, 2) }}</pre>
          </details>

          <footer class="modal-footer">
            <button class="secondary-action" type="button" @click="closeOfferModal">Cancel</button>
            <button class="primary-action" type="submit">{{ editingOfferId ? "Update Offer" : "Create Offer" }}</button>
          </footer>
        </form>
      </section>
    </div>

    <div v-if="selectedOfferDetails" class="modal-backdrop" @click.self="closeOfferDetails">
      <section class="modal-card offer-details-modal" role="dialog" aria-modal="true" aria-labelledby="offerDetailsTitle">
        <header class="modal-card-header">
          <h2 id="offerDetailsTitle">{{ selectedOfferDetails.name }}</h2>
          <button type="button" class="modal-close" aria-label="Close offer details" @click="closeOfferDetails">×</button>
        </header>
        <div class="offer-details-body">
          <div class="offer-details-summary">
            <span class="offer-intent-badge" :class="selectedOfferDetails.product_intent">
              {{ intentLabel(selectedOfferDetails.product_intent) }}
            </span>
            <span>{{ derivedOfferTypeLabel(selectedOfferDetails) }}</span>
            <span>{{ itemSummary(selectedOfferDetails) || "No items" }}</span>
          </div>
          <!-- The card line collapses the funnel to counts, and its full breakdown is a hover TITLE, which a
               touch device cannot show. View is the mobile path to the same information, so the flow is
               rendered here in full — same component the Edit form uses, fed from the saved document. -->
          <section v-if="detailsFunnelStages.length" class="offer-details-funnel">
            <h3>Purchase Flow</h3>
            <PurchaseFlowDiagram :offer-name="selectedOfferDetails.name" :stages="detailsFunnelStages" />
          </section>
          <pre>{{ JSON.stringify(selectedOfferDetails, null, 2) }}</pre>
        </div>
        <footer class="modal-footer">
          <button class="secondary-action" type="button" @click="closeOfferDetails">Close</button>
          <button class="primary-action" type="button" @click="editOffer(selectedOfferDetails)">Edit</button>
        </footer>
      </section>
    </div>

    <ConfirmDialog
      :open="!!pendingDeleteOffer"
      danger
      title="Delete offer?"
      confirm-label="Delete"
      :busy="deletingOffer"
      @cancel="pendingDeleteOffer = null"
      @confirm="deleteOffer"
    >
      Delete "{{ pendingDeleteOffer?.name || "this offer" }}"?
    </ConfirmDialog>

    <!-- The dialog is shared (shared/PickerDialog.vue). WHICH items are listed, which cannot be combined,
         the draft set and what Apply does are this screen's. Square pictures, four columns where there
         is room: these are product shots. -->
    <PickerDialog
      v-if="showProductSelector"
      v-model:search="productSearch"
      title="Select Items for Offer"
      title-id="productSelectorTitle"
      close-label="Close item selector"
      search-placeholder="Search items..."
      media-ratio="1 / 1"
      :columns="4"
      :empty="Boolean(productStore.error) || !productStore.loaded || !selectorItems.length"
      @close="closeProductSelector"
    >
      <template #status>
        <div v-if="productStore.error" class="keys-status-banner error">{{ productStore.error }}</div>
        <div v-if="selectorError" class="keys-status-banner error" role="alert">{{ selectorError }}</div>
      </template>
      <template #empty>
        <template v-if="productStore.error" />
        <p v-else-if="!productStore.loaded">{{ productStore.loading ? "Loading products..." : "Products will appear here once loaded." }}</p>
        <template v-else>No items found.</template>
      </template>
      <SelectorCard
        v-for="product in selectorItems"
        :key="productId(product)"
        :image="product.images?.[0] || ''"
        :title="product.name"
        fallback-title="Untitled Product"
        :badge="productIntentLabel(product)"
        :badge-class="productIntentFor(product)"
        :selected="draftSelectedProductIds.has(productId(product))"
        :disabled="isIncompatibleDraftProduct(product)"
        :disabled-reason="CARD_REASONS[draftJoinProblem(product)] || ''"
        :icon-color-key="productId(product)"
        @choose="toggleDraftProduct(productId(product))"
        @refused="explainUnavailable(product)"
      >
        <template v-if="leadActionIcon(product.lead_capture?.action)" #icon>
          <component :is="leadActionIcon(product.lead_capture.action)" />
        </template>
        <!-- A service with no price says so where its price would be. Zero is a price and reads as one. -->
        <strong>{{ isUnpricedService(product) ? "No price set" : priceText(product) }}</strong>
      </SelectorCard>
      <template #footer>
        <button class="secondary-action" type="button" @click="closeProductSelector">Cancel</button>
        <button class="primary-action" type="button" @click="applyProductSelection">
          {{ draftSelectedProductIds.size ? `${draftSelectedProductIds.size} selected` : "Apply Selection" }}
        </button>
      </template>
    </PickerDialog>

    <div v-if="showCouponSelector" class="modal-backdrop offer-selector-backdrop" @click.self="closeCouponSelector">
      <section class="modal-card coupon-selector-modal" role="dialog" aria-modal="true" aria-labelledby="couponSelectorTitle">
        <header class="modal-card-header">
          <h2 id="couponSelectorTitle">Select Coupon for Offer</h2>
          <button type="button" class="modal-close" aria-label="Close coupon selector" @click="closeCouponSelector">×</button>
        </header>

        <div class="offer-product-selector-body">
          <input v-model.trim="couponSearch" class="offer-product-search" type="search" placeholder="Search coupons..." />

          <div v-if="couponStore.error" class="keys-status-banner error">{{ couponStore.error }}</div>
          <div v-if="!couponStore.error && couponStore.loading" class="selector-load-state">
            Loading coupons...
          </div>
          <div v-else-if="!couponStore.error && couponStore.loaded && !couponSelectorCoupons.length" class="selector-load-state">
            No coupons found. Create a coupon before attaching one to an offer.
          </div>

          <div v-else-if="!couponStore.error" class="coupon-selector-grid">
            <button
              v-for="coupon in couponSelectorCoupons"
              :key="coupon.coupon_id"
              type="button"
              class="coupon-selector-card"
              :class="{ selected: form.discount.coupon_id === coupon.coupon_id }"
              @click="selectCoupon(coupon)"
            >
              <span class="coupon-code-pill">{{ coupon.code }}</span>
              <strong>{{ coupon.name || coupon.code }}</strong>
              <small>{{ formatCouponDiscount(coupon) }}</small>
              <span>{{ couponExpiry(coupon) }}</span>
            </button>
          </div>
        </div>

        <footer class="modal-footer">
          <button class="secondary-action" type="button" @click="closeCouponSelector">Cancel</button>
          <button class="primary-action" type="button" :disabled="!form.discount.coupon_id" @click="closeCouponSelector">
            {{ form.discount.coupon_id ? "1 selected" : "Apply Selection" }}
          </button>
        </footer>
      </section>
    </div>
  </section>
</template>

<script setup>
import { computed, inject, onMounted, reactive, ref, watch } from "vue";
import SelectorCard from "./SelectorCard.vue";
import PickerDialog from "./shared/PickerDialog.vue";
import { leadActionIcon } from "../utils/leadActionIcon";
import { recurringSuffix } from "../utils/priceForm";
import { apiRequest, getStripeMode, getTenantId, toAssetCdnUrl } from "../api/client";
import {
  CHANNELS as ATTENTION_CHANNELS,
  DURATIONS as ATTENTION_DURATIONS,
  INTENSITIES as ATTENTION_INTENSITIES,
  NO_SEMANTIC_MODEL,
  STATUS_PLANNED,
  STATUS_SKIPPED,
  attentionConfigured,
  fetchBriefs,
  fetchCalendar,
  fetchCampaigns,
  fetchContext,
  pillarLabel,
  planCampaign,
  reschedulePost,
  setPostStatus,
} from "../api/attention";
import { formatCouponDiscount, useCouponsStore } from "../stores/coupons";
import { defaultProductPrice, formatMoney, priceSummary, serviceFlowCard, useProductsStore } from "../stores/products";
import { defaultCtaLabel } from "../composables/pageComposer";
import { useServicesStore } from "../stores/services";
import { useAiProviderStore } from "../stores/aiProvider";
import { sanitizeSlug, slugTokens, uniqueSlug } from "../composables/slugs";
import { itemSummary as offerItemSummary, itemSummaryTitle as offerItemSummaryTitle, searchableItemText } from "../composables/offerItems";
import { stagesFromSavedOffer, isIndexRow, landingChips, MAX_SEQUENTIAL_UPSELLS } from "../composables/purchaseFlow";
import { filterRows, loadIndex } from "../composables/indexedList";
import ConfirmDialog from "./shared/ConfirmDialog.vue";
import ListCard from "./shared/ListCard.vue";
import PurchaseFlowDiagram from "./PurchaseFlowDiagram.vue";
import ImageUploadField from "./shared/ImageUploadField.vue";
import imageRatios from "../../../src/stripe_link/image_ratios.json";
import { uploadImage } from "../api/uploads";
// What may share an offer. The rule itself is a composable so the one list of cases the server's rule is
// tested with can be run against it too; everything about the picker stays in this file.
import {
  CARD_REASONS, SECOND_AFTER_REGISTERING, SELECTION_MESSAGES, UNPRICED_SERVICE, isRegistrationAddOn, isUnpricedService,
  joinProblem, productIntentFor, selectionIsCompatible, selectionProblem, serviceWithoutPriceMessage,
} from "../composables/offerCompatibility";
import { imageDimsForUrls, recordImageDims } from "../utils/imageDims";

const productStore = useProductsStore();
const couponStore = useCouponsStore();
const servicesStore = useServicesStore();
function serviceObjFor(serviceId) {
  return servicesStore.services.find((s) => s.service_id === serviceId) || null;
}
// One shape for a service row, built in three places (selector, load, reset). A row missing `labels` or
// `selectable_price_ids` throws the moment the template renders a checkbox against it.
function isMoneyLabel(label, price) {
  if (!label || !price) return false;
  const squash = (value) => String(value).replace(/\s+/g, "").toLowerCase();
  const money = formatMoney(price.unit_amount, price.currency);
  return [money, `${money}${recurringSuffix(price)}`].map(squash).includes(squash(label));
}

function serviceRow(serviceId, saved = {}) {
  const prices = servicePricesFor(serviceId);
  const selectable = (saved.selectable_prices || []).map((option) => option.price_id).filter(Boolean);
  const fallback = serviceObjFor(serviceId)?.default_price_id || prices[0]?.price_id || "";
  return {
    service_id: serviceId,
    price_id: saved.price_id || fallback,
    mode: selectable.length ? "selectable" : "fixed",
    selectable_price_ids: selectable.length ? selectable : prices.map((price) => price.price_id).filter(Boolean),
    default_price_id: saved.default_price_id || saved.price_id || fallback,
    // Drop a label that is just the price: offers saved before this carried the money string, and keeping
    // it would put the amount in the card title AND the price row on every re-save.
    labels: Object.fromEntries((saved.selectable_prices || []).map((option) => [
      option.price_id,
      isMoneyLabel(option.label, prices.find((price) => price.price_id === option.price_id)) ? "" : (option.label || ""),
    ])),
  };
}

function toggleServicePrice(row, priceId) {
  if (row.selectable_price_ids.includes(priceId)) {
    row.selectable_price_ids = row.selectable_price_ids.filter((id) => id !== priceId);
    if (row.default_price_id === priceId) row.default_price_id = row.selectable_price_ids[0] || "";
  } else {
    row.selectable_price_ids.push(priceId);
    if (!row.default_price_id) row.default_price_id = priceId;
  }
}

function servicePricesFor(serviceId) {
  const s = serviceObjFor(serviceId);
  if (!s) return [];
  if (Array.isArray(s.prices) && s.prices.length) return s.prices;
  // Legacy single-price service: synthesize the same price_id the backend adapter uses
  // (domain/service_pricing._legacy_price_to_price -> `svcprice_{service_id}`) so it resolves.
  if (s.price) return [{ price_id: `svcprice_${s.service_id}`, ...s.price }];
  return [];
}
const serviceRows = computed(() => (form.services || []).filter((r) => r.service_id && r.price_id));
// Rows to EDIT: a service with no price chosen yet still needs its picker rendered, which serviceRows
// (which gates the rest of the form on a complete row) deliberately excludes.
const serviceEditRows = computed(() => (form.services || []).filter((r) => r.service_id));
const hasService = computed(() => serviceRows.value.length > 0);
// no_booking services never book; only scheduled ones need a single/separate-visit choice.
const scheduledServiceCount = computed(() =>
  serviceRows.value.filter((r) => (serviceObjFor(r.service_id)?.fulfillment_mode || "scheduled") !== "no_booking").length,
);
const showOfferModal = ref(false);
const showProductSelector = ref(false);
const showCouponSelector = ref(false);
const productSearch = ref("");
const couponSearch = ref("");
const selectedProductIds = ref([]);
const draftSelectedProductIds = ref(new Set());
const formError = ref("");
const selectorError = ref("");
const offers = ref([]);
const offersLoading = ref(false);
const offersLoaded = ref(false);
const offersError = ref("");
const offersMessage = ref("");
const latestDraftOffer = ref(null);
const editingOfferId = ref("");
const selectedOfferDetails = ref(null);
const pendingDeleteOffer = ref(null);
const deletingOffer = ref(false);
const offerStatusFilter = ref("active");
const offerSearchQuery = ref("");

// What an offer is searchable by, beyond the items joined in below.
const OFFER_SEARCH_FIELDS = ["name", "slug", "offer_type", "product_intent"];

const visibleOffers = computed(() => filterRows(offers.value, {
  term: offerSearchQuery.value,
  fields: OFFER_SEARCH_FIELDS,
  // Every item name and id, across every stage — the join that makes "shaker" find the offer containing
  // it. Passing it as extraText keeps it configuration rather than a bespoke filter
  // (plans/OFFER_ITEM_VISIBILITY.md).
  extraText: (offer) => searchableItemText(offer, resolveItemProduct),
  statusOf: (offer) => (offer.status === "archived" ? "archived" : "active"),
  status: offerStatusFilter.value,
}));

// Load on first interaction so filtering "just works" without clicking Load Offers first (mirrors Products).
function ensureOffersLoaded() {
  if (!offersLoaded.value && !offersLoading.value) loadOffers();
}

// Auto-load on mount so the list is fresh immediately, and reloads on an env switch (this view is keyed on
// the environment → Vue remounts → this re-runs). The "Load Offers" button remains for a manual refresh.
onMounted(() => {
  ensureOffersLoaded();
  // The list needs the catalog too: item NAMES on each card, and offerImage's product-image fallback,
  // which already read productsById but never had it populated on this screen.
  if (!productStore.loaded && !productStore.loading) productStore.load();
  if (!servicesStore.loaded && !servicesStore.loading) servicesStore.load();
});
const form = reactive(defaultOfferForm());
const itemConfigs = reactive({});
const priceImageInputs = new Map();
let productsLoadPromise = null;

const activeProducts = computed(() => productStore.products.filter((product) => product.status !== "archived" && product.active !== false));
const productsById = computed(() => new Map(productStore.products.map((product) => [productId(product), product])));
const selectedProducts = computed(() => activeProducts.value.filter((product) => selectedProductIds.value.includes(productId(product))));

// The offer INFERS every product's role from its pricing contexts — the tenant assigns contexts once on the
// Products screen and never re-decides bumps/upsells/downsells per offer (plans/OFFER_MODEL_REDESIGN.md §6).
// A product's presence in the offer + its contexts fully determine WHERE it appears:
//   standard/sale/flash_sale -> landing card · order_bump -> checkout bump · upsell/downsell -> post-purchase
//   · post_registration -> offered the moment someone registers for a free event.
// A product may fill several roles at once (e.g. standard + order_bump = a landing card that can also be bumped).
//
// THIS LIST IS A DENYLIST further down (landingPrices takes everything NOT in it), so a context missing
// here becomes a buyable card on the landing page. That is how the $27 post-registration add-on would have
// appeared as a landing price -- the offer showing up before the registration it is meant to follow. Same
// shape as pricing._LISTICLE_EXCLUDED_CONTEXTS, which had to be told about the same context server-side.
const FUNNEL_CONTEXTS = ["order_bump", "upsell", "downsell", "post_registration"];
function contextPrice(product, context) {
  return (product.prices || []).find((price) => (price.context || "standard") === context) || null;
}
// Only the FIRST price in a funnel context is used per product (contextPrice above). Count them so the funnel
// can warn a tenant when extras are being silently ignored — multiple upsells belong on multiple products.
function contextPriceCount(product, context) {
  return (product.prices || []).filter((price) => (price.context || "standard") === context).length;
}
function contextSynced(product, context) {
  return Boolean(contextPrice(product, context)?.stripe_price_id);
}
function formatContextAmount(product, context) {
  const price = contextPrice(product, context);
  return price ? `$${(Number(price.unit_amount || 0) / 100).toFixed(2)}` : "";
}
// Landing prices are the non-funnel (display) contexts — what a product can be sold for on the landing page.
function landingPrices(product) {
  return productPrices(product).filter((price) => !FUNNEL_CONTEXTS.includes(price.context || "standard"));
}
// Only products with a landing price are landing items. A product priced ONLY as a bump/upsell/downsell is a
// funnel-only product (selected in Select Items, but never rendered as a landing card).
// The shell's navigation. This app has NO vue-router -- App.vue provides this, and a <router-link> here would
// have built cleanly and rendered nothing (Orders.vue:385 says so in as many words).
const navigateTo = inject("navigateTo", null);

// THE ONE PAID THING ON A REGISTRATION OFFER (plans/WEBINAR_SALES.md P1). A registration offer gives its
// landing product away, and may also hold a paid product carrying an "After registering" price: that
// product is shown once somebody has registered and at no other time. It is therefore not a landing
// item and does not decide what kind of offer this is -- without these two exclusions the offer was
// refused as "mixed", and a paid product with a standard price would have appeared on the page as a
// card to buy before anyone had registered.
// (`isRegistrationAddOn` is composables/offerCompatibility.js.)
const isRegistrationOffer = computed(() => selectedProducts.value.some((product) => productIntentFor(product) === "lead_gen"));
const registrationAddOns = computed(() => (isRegistrationOffer.value ? selectedProducts.value.filter(isRegistrationAddOn) : []));
// The picture the product itself would supply -- the same pick the renderer makes
// (funnels.post_registration_image): the price's image, else the product's first.
const registrationAddOnImage = computed(() => {
  const product = registrationAddOns.value[0];
  if (!product) return "";
  return contextPrice(product, "post_registration")?.image_url || (product.images || [])[0] || "";
});

async function uploadAfterRegistrationImage(file) {
  const result = await uploadImage(file, { basePrefix: "offers" });
  recordImageDims(form.image_dims, result.url, result.dims);
  return result;
}

function setAfterRegistrationImage(url) {
  form.after_registration.image_url = url || "";
  form.after_registration.image = url ? "custom" : "none";
}

function useProductImageAfterRegistration() {
  form.after_registration = { image: "product", image_url: "", image_crop: null };
}

function clearAfterRegistrationImage() {
  form.after_registration = { image: "none", image_url: "", image_crop: null };
}

// `undefined` for "product": absent already means that, and an offer nobody configured stays unmarked.
function buildAfterRegistrationPresentation() {
  if (!registrationAddOns.value.length) return undefined;
  const { image, image_url: imageUrl } = form.after_registration;
  if (image === "custom" && imageUrl) return { image: "custom", image_url: imageUrl };
  if (image === "none" || image === "custom") return { image: "none" };
  return undefined;
}

const offerDefiningProducts = computed(() => (
  isRegistrationOffer.value ? selectedProducts.value.filter((product) => !isRegistrationAddOn(product)) : selectedProducts.value
));

const landingProducts = computed(() => offerDefiningProducts.value.filter((product) => landingPrices(product).length > 0));

// Whether anything in this offer actually needs posting. The section stays hidden otherwise, because a
// shipping override on a digital course is a control with nothing to act on. Reads `requires_shipping` first
// -- the fulfilment field the packer and checkout both use -- and falls back to product_type for documents
// written before it existed.
const hasPhysicalItems = computed(() => selectedProducts.value.some((product) => {
  const requires = product?.fulfillment?.requires_shipping;
  if (typeof requires === "boolean") return requires;
  return product?.product_type === "physical";
}));

const shippingOverrideNote = computed(() => ({
  free: "Buyers pay nothing for shipping on this offer, in every country you ship to.",
  flat: "Every buyer pays this one amount, whatever their country and whichever speed they pick.",
  calculated: "A rate is worked out per order even where a zone sets a flat price. Needs a connected carrier, or box prices.",
}[form.shipping.override] || ""));

const thresholdSet = computed(() => Number(String(form.shipping.free_above_amount || "")
  .replace(/[$,]/g, "")) > 0);

// Every landing price a tip? Then the offer is a tip jar, and its page composes as one.
function landingPricesAreTips() {
  const products = landingProducts.value;
  return products.length > 0
    && products.every((product) => landingPrices(product).every((price) => price.pricing_model === "customer_chooses"));
}

// Inferred funnel roles — read-only, derived from the selected products' contexts (§6).
const inferredOrderBumps = computed(() => selectedProducts.value.filter((product) => contextPrice(product, "order_bump")));
const inferredUpsells = computed(() => selectedProducts.value.filter((product) => contextPrice(product, "upsell")));
// Sequence for ≤ MAX_SEQUENTIAL_UPSELLS upsell slots; a forced carousel of ALL upsells above it (§6).
// One definition, shared with the flow diagram (composables/purchaseFlow.js), mirroring domain/funnels.py.
const inferredUpsellStrategy = computed(() => (inferredUpsells.value.length > MAX_SEQUENTIAL_UPSELLS ? "carousel" : "sequence"));

// Intent = a friendly, DERIVED label over placement.surface (no new stored field) — it names WHY a product is
// at its stage. primary=main buy · cross_sell=order bump · upgrade=upsell · recovery=downsell.
// Pricing-option chips for a landing product (standard / N quantity tiers / subscription / sale / flash).
// Delegates to the SHARED chip builder so the edit form and the saved views cannot describe the same
// product differently — the drift that showed up as "3 quantity tiers" here and "$24.22 – $55.71" there.
function landingPricingChips(product) {
  const config = itemConfig(product);
  const chips = landingChips({
    product,
    selectablePriceIds: config.mode === "selectable" ? (config.selectable_price_ids || []) : [],
    priceId: config.price_id,
    formatAmount: (amount, currency) => formatMoney(amount, currency),
  });
  return chips.length ? chips : ["standard"];
}

// The offer's purchase flow as staged nodes — a visual funnel over the SAME inferred data (§6). Read-only.
const offerFunnelStages = computed(() => {
  const stages = [];
  // Services sit in `form.services`, not in the product list, so a service-only offer had an EMPTY landing
  // stage and the diagram did not render at all (reported 2026-09-20). They are bought on the landing page
  // exactly like a product is; only where the tenant picked them differs.
  const landing = [
    ...landingProducts.value.map((product) => ({
      key: productId(product), intent: "primary", product, chips: landingPricingChips(product),
    })),
    ...(form.services || [])
      .filter((entry) => entry && entry.service_id && serviceObjFor(entry.service_id))
      .map((entry) => ({
        key: entry.service_id, intent: "primary",
        product: serviceFlowCard(serviceObjFor(entry.service_id)),
      })),
  ];
  if (landing.length) stages.push({ key: "landing", label: "Landing page", hint: "what the customer buys", items: landing });

  const bumps = inferredOrderBumps.value.map((product) => ({
    key: productId(product), intent: "cross_sell", product,
    amount: formatContextAmount(product, "order_bump"), synced: contextSynced(product, "order_bump"),
    extra: contextPriceCount(product, "order_bump") > 1 ? contextPriceCount(product, "order_bump") : 0,
  }));
  if (bumps.length) stages.push({ key: "checkout", label: "At checkout", hint: "Stripe order bump", items: bumps });

  const upsells = inferredUpsells.value.map((product) => ({
    key: productId(product), intent: "upgrade", product,
    amount: formatContextAmount(product, "upsell"), synced: contextSynced(product, "upsell"),
    extra: contextPriceCount(product, "upsell") > 1 ? contextPriceCount(product, "upsell") : 0,
    downsell: contextPrice(product, "downsell")
      ? {
          amount: formatContextAmount(product, "downsell"), synced: contextSynced(product, "downsell"),
          extra: contextPriceCount(product, "downsell") > 1 ? contextPriceCount(product, "downsell") : 0,
        }
      : null,
  }));
  if (upsells.length) stages.push({
    key: "post_purchase", label: "After purchase",
    hint: inferredUpsellStrategy.value === "carousel" ? `carousel · ${upsells.length} upsells` : "one at a time",
    items: upsells,
  });
  // One, not a sequence: only the first is offered (funnels.post_registration_offer), so only it is drawn.
  const afterRegistering = registrationAddOns.value.slice(0, 1).map((product) => ({
    key: productId(product), intent: "upgrade", product,
    amount: formatContextAmount(product, "post_registration"), synced: contextSynced(product, "post_registration"),
    extra: contextPriceCount(product, "post_registration") > 1 ? contextPriceCount(product, "post_registration") : 0,
  }));
  if (afterRegistering.length) stages.push({
    key: "post_registration", label: "After registering", hint: "shown once, to people who registered",
    items: afterRegistering,
  });
  return stages;
});

// Funnel stages for the read-only View modal. The BUILDER is shared with the Landing Pages flow view
// (composables/purchaseFlow.js) — both describe a saved offer, and they previously read different fields.
// offerFunnelStages above stays separate on purpose: it describes an offer being composed, not a saved one.
const detailsFunnelStages = computed(() => {
  const offer = selectedOfferDetails.value;
  if (!offer) return [];
  return stagesFromSavedOffer(offer, {
    // ...falling back to SERVICES, or a service entry renders as its raw `svc_...` id: the diagram's
    // lookup only ever knew products, so every service card showed an id where a name belongs.
    resolveProduct: (id) => productsById.value.get(id)
      || (servicesStore.services.find((service) => service.service_id === id)
          ? serviceFlowCard(servicesStore.services.find((service) => service.service_id === id))
          : null),
    formatAmount: (amount, currency) => formatMoney(amount, currency),
  });
});

function funnelEntriesFromProducts(context, requireUpsell = false) {
  return selectedProducts.value
    .filter((product) => contextPrice(product, context) && (!requireUpsell || contextPrice(product, "upsell")))
    .map((product) => ({ product_id: productId(product), price_id: contextPrice(product, context).price_id }));
}
function buildFunnelBlock() {
  const block = {};
  const orderBumps = funnelEntriesFromProducts("order_bump");
  if (orderBumps.length) block.order_bumps = orderBumps;
  const upsells = funnelEntriesFromProducts("upsell");
  if (upsells.length) block.upsells = upsells;
  // Downsell = the SAME product's downsell-context price, the in-place second-chance when its upsell is
  // declined; require an upsell so a downsell-only product is never surfaced (documented gap, §6). Pairing by
  // product_id.
  const downsells = funnelEntriesFromProducts("downsell", true);
  if (downsells.length) block.downsells = downsells;
  return Object.keys(block).length ? block : undefined;
}

// Mirror of domain/opportunities.opportunities_from_offer's legacy mapping (plans/OFFER_MODEL_REDESIGN.md):
// normalize items[] + funnel.* into one purchase_opportunities[] so the offer carries the new model directly.
// Built from the SAME items/funnel we still write, so the Python read-side adapter (which prefers this array)
// sees identical data — dual-write during migration; P4 drops the legacy fields.
function buildPurchaseOpportunities(items, funnel, registrationAddOn = null) {
  const opportunities = [];
  // Written so the product is PART of the offer: which products participate is the offer's to say, and
  // what each one does is derived from its prices (funnels.offer_product_ids).
  const addOnPrice = registrationAddOn ? contextPrice(registrationAddOn, "post_registration") : null;
  (items || []).forEach((item, index) => {
    opportunities.push({
      ...item,
      opportunity_id: `opp_landing_primary_${index}`,
      stage: "landing",
      placement: { surface: "primary", group: "main_offer", order: index, strategy: "" },
    });
  });
  const funnelStage = {
    order_bumps: ["checkout", "order_bump", "single"],
    upsells: ["post_purchase", "upsell", "sequence"],
    downsells: ["post_purchase", "downsell", "single"],
  };
  Object.entries(funnelStage).forEach(([key, [stage, surface, strategy]]) => {
    (funnel?.[key] || []).forEach((entry, index) => {
      opportunities.push({
        opportunity_id: `opp_${stage}_${surface}_${index}`,
        stage,
        placement: { surface, group: surface, order: index, strategy },
        product_id: entry.product_id || "",
        price_id: entry.price_id || "",
        quantity: 1,
      });
    });
  });
  if (addOnPrice) {
    opportunities.push({
      opportunity_id: "opp_post_registration_upsell_0",
      stage: "post_registration",
      placement: { surface: "upsell", group: "upsell", order: 0, strategy: "single" },
      product_id: productId(registrationAddOn),
      price_id: addOnPrice.price_id || "",
      quantity: 1,
    });
  }
  return opportunities;
}

function serviceSelectorCard(service) {
  // Shape a service into a product-compatible card so the visual selector + its helpers
  // (productId/priceText/productIntentFor/defaultProductPrice) work unchanged. Services are transactional.
  const prices = servicePricesFor(service.service_id);
  return {
    __service: true,
    product_id: service.service_id,
    service_id: service.service_id,
    name: service.name || "Untitled Service",
    description: service.description || "",
    images: service.presentation?.hero_image_url ? [service.presentation.hero_image_url] : [],
    product_intent: "transaction",
    prices,
    default_price_id: service.default_price_id || prices[0]?.price_id || "",
  };
}
const activeServices = computed(() => servicesStore.services.filter((service) => service.active !== false));
// Products and services are both "items"; the visual selector treats them as one list.
//
// EVERY item the picker can offer, whatever is typed in its search. The rules about what may share an
// offer read THIS list. They used to read the searched one, so a search that hid the chosen items hid the
// rule with them: choose a paid item, search for a free registration, and it was offered, accepted and
// applied beside it (plans/WEBINAR_SALES.md §26.116, §26.117).
const allSelectorItems = computed(() => [...activeProducts.value, ...activeServices.value.map(serviceSelectorCard)]);
// What the search SHOWS. Presentation only: nothing below decides anything from it.
const selectorItems = computed(() => {
  const items = allSelectorItems.value;
  const term = productSearch.value.toLowerCase();
  if (!term) return items;
  return items.filter((item) => [
    item.name, item.description, item.product_id, item.service_id, item.product_category,
    ...(Array.isArray(item.tags) ? item.tags : []),
  ].filter(Boolean).join(" ").toLowerCase().includes(term));
});
const selectedItems = computed(() => [
  ...selectedProducts.value.map((product) => ({ id: productId(product), name: product.name || "Untitled Product", kind: "product" })),
  // Every service row, not only the complete ones: what is on the offer is listed, priced or not.
  ...serviceEditRows.value.map((row) => ({ id: row.service_id, name: serviceObjFor(row.service_id)?.name || "Service", kind: "service" })),
]);
const couponSelectorCoupons = computed(() => {
  const term = couponSearch.value.toLowerCase();
  const coupons = couponStore.usableCoupons;
  if (!term) return coupons;
  return coupons.filter((coupon) => [
    coupon.name,
    coupon.code,
    coupon.coupon_id,
    coupon.stripe_coupon_id,
    coupon.stripe_promo_code_id,
    coupon.discount?.type,
  ].filter(Boolean).join(" ").toLowerCase().includes(term));
});
const selectedCouponLabel = computed(() => {
  if (!form.discount.coupon_id) return "";
  const coupon = couponStore.coupons.find((item) => item.coupon_id === form.discount.coupon_id);
  if (!coupon) return form.discount.coupon_id;
  return `${coupon.code} - ${coupon.name || formatCouponDiscount(coupon)}`;
});
const detectedOfferType = computed(() => detectOfferType(landingProducts.value));
const productIntent = computed(() => {
  const intents = new Set(offerDefiningProducts.value.map(productIntentFor));
  return intents.size === 1 ? [...intents][0] : "mixed";
});
// A service-only offer has no products, so productIntent -- derived from the selected PRODUCTS -- reads
// "mixed" (an empty Set is not size 1). The document calls such an offer a transaction regardless, and
// checkout.mode is required whenever product_intent is "transaction". Two definitions of the same question
// is how the offer came to be saved claiming to be a transaction with no mode at all, which the backend
// refuses. One definition, read by both.
const effectiveProductIntent = computed(() => (landingProducts.value.length ? productIntent.value : "transaction"));
// Everything chosen in the picker, shown or not.
const draftSelectedItems = computed(() => allSelectorItems.value.filter((item) => draftSelectedProductIds.value.has(productId(item))));
// Selected products the saved document has nowhere to put, and why -- in the tenant's terms rather than
// the model's. The panel invites the tenant to pick "any order-bump / upsell / downsell products", so it
// has to say when it cannot honour one.
//
// This MIRRORS buildFunnelBlock and the items loop instead of re-deciding placement. A warning that
// disagrees with what save actually writes is worse than no warning at all, because the tenant learns to
// ignore it. A product earns a place as a landing card (a landing price), a checkout bump (order_bump) or
// a post-purchase upsell (upsell). A downsell rides its OWN product's upsell, so a downsell-only product
// is placed nowhere -- the accepted gap this warning exists to name (plans/OFFER_MODEL_REDESIGN.md §6).
const unplaceableProducts = computed(() => {
  // `funnel` is only written for a transaction offer, so on a lead-gen offer a funnel-only product is
  // dropped as well -- by a different route, to the same invisible end.
  const funnelIsWritten = effectiveProductIntent.value === "transaction";
  const reasonFor = (product) => {
    if (landingPrices(product).length) return "";
    const funnelPlaced = Boolean(contextPrice(product, "order_bump") || contextPrice(product, "upsell"));
    if (funnelPlaced) {
      return funnelIsWritten
        ? ""
        : "is priced only as a bump or upsell, and this offer captures leads rather than selling";
    }
    if (!productPrices(product).length) return "has no prices yet";
    if (contextPrice(product, "downsell")) {
      return "is priced only as a downsell, which is offered only when the same product's own upsell is declined";
    }
    return "has no landing, bump or upsell price";
  };
  return selectedProducts.value
    .map((product) => ({
      id: productId(product),
      name: product.name || "Untitled Product",
      reason: reasonFor(product),
    }))
    .filter((item) => item.reason);
});

const detectedOfferTypeLabel = computed(() => {
  const labels = {
    single_product: "SINGLE OFFER",
    bundle: "BUNDLE",
  };
  return labels[detectedOfferType.value] || "OFFER";
});
const detectedOfferTypeDescription = computed(() => {
  const descriptions = {
    single_product: "One product or one customer-selectable product family",
    bundle: "Multiple products sold together in one offer",
  };
  return descriptions[detectedOfferType.value] || "";
});

// SEO-descriptive slug preview — a JS MIRROR of the server's smart_offer_slug (src/handlers/offers.py). The
// server is authoritative on save; this just shows the tenant the slug they'll get, so it must stay in parity.
// single product -> [brand] + product name; bundle w/ shared category -> [brand] + category + "bundle"; bundle
// mixed -> [brand] + top-2 product names + "bundle". [brand] is the PRODUCTS' brand, never the seller's name.

// JS MIRROR of semantic.product_brand: the one brand every landing product names, else none.
const productBrand = computed(() => {
  const products = landingProducts.value || [];
  const brands = products.map((p) => String(p.brand || "").trim());
  return products.length && brands.every((b) => b) && new Set(brands).size === 1 ? brands[0] : "";
});

function smartOfferSlug() {
  const products = landingProducts.value || [];
  const brandTokens = slugTokens(productBrand.value, 2);
  let core = [], suffix = [];
  if (products.length <= 1) {
    core = slugTokens(products[0]?.name || form.name || "offer", 5);
  } else {
    const cats = products.map((p) => String(p.product_category || "").trim().toLowerCase());
    const shared = cats.length && cats.every((c) => c) && new Set(cats).size === 1;
    if (shared) core = slugTokens(cats[0]);
    else products.slice(0, 2).forEach((p) => { core = core.concat(slugTokens(p.name, 3)); });
    suffix = ["bundle"];
  }
  const seen = new Set(), tokens = [];
  [...brandTokens, ...core].forEach((t) => { if (!seen.has(t)) { seen.add(t); tokens.push(t); } });
  return tokens.slice(0, 6 - suffix.length).concat(suffix).join("-") || "offer";
}
function humanizeCat(machine) {
  return String(machine || "").toLowerCase().split(/[^a-z0-9]+/).filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
}
// JS MIRROR of the server's label_from_model (domain/semantic.py) — reads the SAME model as the slug, so the
// label and slug can't diverge and a bundle gets a representative label, not just product #1.
function smartOfferLabel() {
  const products = landingProducts.value || [];
  if (products.length <= 1) {
    const serviceName = serviceRows.value[0] ? (serviceObjFor(serviceRows.value[0].service_id)?.name || "") : "";
    return products[0]?.name || serviceName || form.name || "Offer";
  }
  const cats = products.map((p) => String(p.product_category || "").trim().toLowerCase());
  const shared = cats.length && cats.every((c) => c) && new Set(cats).size === 1;
  if (shared) return humanizeCat(cats[0]) + " Bundle";
  return [products[0]?.name, products[1]?.name].filter(Boolean).join(" + ") + " Bundle";
}

// A typed label re-derives the slug (server mirror: handlers/offers.py sends the name as the slug source
// when the tenant renamed but left the slug auto). Uses the field's own @input like the other edit flags --
// a value-compare watcher races the programmatic auto-fills. Never touches a slug the tenant typed, and
// loadOfferIntoForm marks an existing offer's slug edited, so published URLs stay put.
function onLabelInput() {
  form.userEditedName = true;
  if (!form.userEditedSlug) form.slug = uniqueSlugPreview(sanitizeSlug(form.name));
}
// Collision preview needs NO network call: offers.value already holds every offer for this tenant in this
// Stripe mode, and offerCardModel keeps the whole document, slug included. The server still decides on
// save -- it must, since another tab could claim the slug in between. This only stops the modal showing a
// slug the tenant will not actually get. Rules live in composables/slugs.js (mirrored from domain/slugs.py
// and parity-tested against it), NOT re-implemented here.
const slugCollisionResolved = ref(false);
function uniqueSlugPreview(base) {
  const self = String(editingOfferId.value || "");
  const taken = new Set(
    (offers.value || [])
      .filter((offer) => String(offer?.offer_id || "") !== self)
      .map((offer) => String(offer?.slug || "")),
  );
  const resolved = uniqueSlug(base, taken);
  slugCollisionResolved.value = resolved !== sanitizeSlug(base);
  return resolved;
}

watch(selectedItems, () => {
  syncItemConfigs(landingProducts.value);
  if (!selectedItems.value.length) return;
  if (!form.userEditedName) form.name = smartOfferLabel();
  if (!form.userEditedSlug) form.slug = uniqueSlugPreview(smartOfferSlug());  // product-driven SEO slug/label from the model
}, { immediate: true });

// A tenant edit is flagged by the field's own @input (see the Label/Slug inputs), NOT a value-compare watcher:
// the latter races with these programmatic auto-fills and can wrongly mark the slug "edited", freezing it empty
// (observed on rapid multi-select). A change to the products' brand still re-derives the slug while it's auto.
watch(productBrand, () => {
  if (!form.userEditedSlug) form.slug = uniqueSlugPreview(smartOfferSlug());
});

watch(productIntent, (intent) => {
  if (intent === "lead_gen") form.discount.mode = "none";
});

function defaultOfferForm() {
  return {
    name: "",
    slug: "",
    services: [{ service_id: "", price_id: "" }],
    service_booking_flow: "pay_then_book",
    service_booking_mode: "single_visit",
    // "bundle" is the default for the same reason the document's absent field means bundle: it is what
    // every offer already means, and a new offer must not quietly behave differently from an old one.
    service_selection: "bundle",
    default_service_id: "",
    discount: {
      mode: "none",
      coupon_id: "",
      type: "percent",
      value: 0,
      duration: "once",
      duration_months: 1,
      first_time_only: false,
    },
    checkout: {
      phone_number_collection: "inherit",
      allow_promotion_codes: false,
      promotion_code: "",
    },
    // "physical" + "none" means: this ships, and the tenant's zones decide -- the state an offer should be in
    // unless someone deliberately says otherwise.
    shipping: { eligibility: "physical", override: "none", amount: "", free_above_amount: "" },
    // How the after-registration offer is illustrated. "product" is what an offer with no stored setting
    // means, so a new offer and an old one behave alike.
    after_registration: { image: "product", image_url: "", image_crop: null },
    image_dims: {},
    userEditedName: false,
    userEditedSlug: false,
  };
}

function resetForm() {
  Object.assign(form, defaultOfferForm());
  editingOfferId.value = "";
  selectedProductIds.value = [];
  draftSelectedProductIds.value = new Set();
  formError.value = "";
  latestDraftOffer.value = null;
  Object.keys(itemConfigs).forEach((key) => delete itemConfigs[key]);
  priceImageInputs.clear();
  showCouponSelector.value = false;
  couponSearch.value = "";
}

// The same usage object the AI settings screen reads: { used, allowance, remaining, can_generate,
// reason, billed_to }. Loaded lazily when an offer modal opens rather than on every Offers visit, because
// a tenant who never touches this panel should not pay for the call.
const aiProviderStore = useAiProviderStore();
const enrichUsage = computed(() => aiProviderStore.usage || {});

// PERMISSIVE WHEN UNKNOWN, deliberately. If the usage call has not answered -- or failed -- the button
// stays enabled and the SERVER refuses, which it does anyway and with the better message. Disabling on an
// absent answer would block a perfectly entitled tenant because an unrelated fetch was slow, which is the
// fault of reading an absence as a verdict.
const canEnrich = computed(() => enrichUsage.value.can_generate !== false);
const enrichBlockedReason = computed(() => String(enrichUsage.value.reason || ""));

// "2 left" only where there is a finite number to count down. A tenant on their own key has an allowance
// that is a safety ceiling rather than a ration, and counting it down would read as a limit they bought.
const enrichRemaining = computed(() => {
  const left = enrichUsage.value.remaining;
  if (aiProviderStore.billedToTenant || typeof left !== "number" || left < 0) return "";
  return ` — ${left} left`;
});

const enriching = ref(false);
const enrichError = ref("");
const enrichNotice = ref("");
// The model as the SERVER last stored it, seeded when the modal opens so a tenant sees what exists before
// deciding whether to spend a generation refreshing it.
const enrichedModel = ref(null);

const POSITIONING_LABELS = [
  ["problems", "Problems it solves"],
  ["objections", "Objections to meet"],
  ["misconceptions", "Misconceptions to correct"],
  ["transformations", "Before and after"],
];

const enrichedPositioning = computed(() => {
  const positioning = enrichedModel.value?.facts?.positioning;
  if (!positioning) return null;
  const blocks = POSITIONING_LABELS
    .map(([key, label]) => ({ key, label, items: positioning[key] || [] }))
    .filter((block) => block.items.length);
  return blocks.length ? blocks : null;
});

const enrichedAudience = computed(() => enrichedModel.value?.facts?.intent?.audience || "");

/** Spend one generation to fill what the catalogue cannot say. */
async function enrichOffer() {
  if (!editingOfferId.value || enriching.value) return;
  enriching.value = true;
  enrichError.value = "";
  enrichNotice.value = "";
  try {
    const body = await apiRequest("/ai/generate", {
      method: "POST",
      body: { operation: "enrich_offer", offer_id: editingOfferId.value, mode: getStripeMode() },
    });
    enrichedModel.value = body.semantic_model || null;
    if (!body.enriched) {
      // The server already refunded the generation. Say so, because "nothing happened" and "you were
      // charged for nothing" are different things and only one of them needs an apology.
      enrichNotice.value = "Nothing could be added this time — your generation was not used.";
    } else if (body.saved === false) {
      enrichNotice.value = "Enhanced, but it could not be saved. Try again shortly.";
    }
  } catch (error) {
    enrichError.value = error.message || "Could not enhance this offer.";
  } finally {
    enriching.value = false;
  }
}

// ---------------------------------------------------------------------------------------------------
// ATTENTION. A thin view over ../sam/attention: it decides which pillars an offer supports, what each
// post is anchored to and how it opens per platform. Nothing here re-derives any of that -- a second
// derivation in a Vue component is exactly what ATTENTION_PRIMITIVE.md §2 forbids.
// ---------------------------------------------------------------------------------------------------
const attentionChannels = ATTENTION_CHANNELS;
// RE-CHECKED WHEN THE MODAL OPENS, not snapshotted at setup. `attentionConfigured()` reads the Attention
// base out of the cached app_config, and App.vue loads that config ASYNCHRONOUSLY on mount -- deliberately
// in the background, so a slow fetch cannot block the first paint. A value read once at component setup is
// therefore `false` on any load where localStorage did not already hold the base, and stays false for the
// whole page session: the panel never appears even after the config lands. That is how this shipped to dev
// invisible.
//
// A `computed` would not fix it. Its source is localStorage, which Vue cannot track, so the cache would
// never be invalidated either. A ref refreshed at the moment it matters is both correct and honest about
// where the value comes from.
const attentionAvailable = ref(attentionConfigured());
const attentionChannel = ref(ATTENTION_CHANNELS[0].key);
const attentionBriefs = ref([]);
const attentionMissing = ref([]);
const attentionLoading = ref(false);
const attentionError = ref("");
// Its OWN flag rather than a substring match on the error text: this one refusal has an action attached
// (the button above), and matching on a message would break the moment the service rewords it.
const attentionNeedsUnderstanding = ref(false);
const attentionCopied = ref("");

const attentionPillarLabel = pillarLabel;

function attentionShape(brief) {
  // The platform's native format, in the units that platform uses. A carousel has no duration and a
  // video has no slide count, so neither is invented -- the service omits whichever does not apply.
  const parts = [brief.format_label];
  if (brief.seconds?.length === 2) parts.push(`${brief.seconds[0]}–${brief.seconds[1]}s`);
  if (brief.slides?.length === 2) parts.push(`${brief.slides[0]}–${brief.slides[1]} slides`);
  return parts.filter(Boolean).join(" · ");
}

function resetAttention() {
  attentionBriefs.value = [];
  attentionCopy.value = {};
  attentionWriteError.value = {};
  resetPlan();
  attentionMissing.value = [];
  attentionError.value = "";
  attentionNeedsUnderstanding.value = false;
  attentionCopied.value = "";
}

async function loadAttention() {
  if (!editingOfferId.value || attentionLoading.value) return;
  attentionLoading.value = true;
  attentionError.value = "";
  attentionNeedsUnderstanding.value = false;
  try {
    // Both calls, because they answer different halves and only one of them is per-channel: the context
    // says which pillars this offer CANNOT support (so the panel can explain a short list instead of
    // looking broken), and the briefs are the posts for the chosen platform. The context is cached
    // service-side on the offer's own model, so asking for it again costs a key lookup.
    const [context, briefs] = await Promise.all([
      fetchContext(editingOfferId.value),
      fetchBriefs(editingOfferId.value, attentionChannel.value),
    ]);
    attentionMissing.value = context.missing_pillars || [];
    attentionBriefs.value = briefs.briefs || [];
    contextModelKey.value = context.context?.cache_key || "";
    // A plan built in an earlier session is invisible otherwise -- the tenant would press "Build the
    // plan" again and wonder why nothing looked new. Best-effort: a missing plan is the common case and
    // must not make the angles fail.
    loadExistingPlan().catch(() => {});
  } catch (error) {
    if (error.code === NO_SEMANTIC_MODEL) attentionNeedsUnderstanding.value = true;
    else attentionError.value = error.message || "Could not derive post angles.";
    attentionBriefs.value = [];
    attentionMissing.value = [];
  } finally {
    attentionLoading.value = false;
  }
}

function onAttentionChannelChange() {
  // Only re-fetch if angles are already on screen. Changing the platform before pressing the button
  // should not fire a request the tenant did not ask for.
  if (!attentionBriefs.value.length) return;
  // Copy written for the previous platform is not copy for this one -- a 7-second TikTok script shown
  // under an Instagram carousel brief would be wrong in a way that looks right.
  attentionCopy.value = {};
  attentionWriteError.value = {};
  loadAttention();
}

async function copyAttentionText(text, token) {
  if (!text) return;
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text).catch(() => {});
  }
  attentionCopied.value = token;
  setTimeout(() => { if (attentionCopied.value === token) attentionCopied.value = ""; }, 2000);
}

function copyAttentionHook(hook) {
  return copyAttentionText(hook, hook);
}

// FINISHED COPY. Generated in stripe-link, not in Attention: the provider adapter, the BYOK config and
// the usage counter all live on that function, so writing it elsewhere would mean a second service
// re-reaching all three (author decision 2026-11-02). The brief travels there as DATA -- the service
// composes the prompt from named fields, so nothing the dashboard sends becomes an instruction.
const attentionCopy = ref({});
const attentionWriting = ref("");
const attentionWriteError = ref({});

async function writeAttentionPost(brief) {
  if (!brief?.pillar || attentionWriting.value) return;
  attentionWriting.value = brief.pillar;
  attentionWriteError.value = { ...attentionWriteError.value, [brief.pillar]: "" };
  try {
    const body = await apiRequest("/ai/generate", {
      method: "POST",
      body: { operation: "generate_copy", brief, mode: getStripeMode() },
    });
    if (body.generated && body.copy) {
      attentionCopy.value = { ...attentionCopy.value, [brief.pillar]: body.copy };
    } else {
      // The server already refunded the generation. Said plainly, because "nothing came back" and "you
      // paid for nothing" are different things and only one of them needs an apology.
      attentionWriteError.value = {
        ...attentionWriteError.value,
        [brief.pillar]: "Nothing usable came back — your generation was not used.",
      };
    }
    // The allowance just moved, so the counter beside every button is now stale.
    aiProviderStore.load().catch(() => {});
  } catch (error) {
    attentionWriteError.value = {
      ...attentionWriteError.value,
      [brief.pillar]: error.message || "Could not write that post.",
    };
  } finally {
    attentionWriting.value = "";
  }
}

// A3/A4. The plan is the service's: which pillar lands on which day, on which channel, anchored to
// which of the offer's problems. This holds the rows and the two amendments, and nothing else -- a
// component that started deciding the schedule would be the second derivation §2 forbids.
const planIntensities = ATTENTION_INTENSITIES;
const planDurations = ATTENTION_DURATIONS;
const planIntensity = ref("standard");
const planDays = ref(30);
const planning = ref(false);
const planError = ref("");
const campaignId = ref("");
// The model key the plan was built from, and the one the offer has NOW. Compared rather than acted on:
// the service deliberately does not rebuild a plan when an offer changes, because a scheduled post
// rewriting itself under the tenant is the surprise A3 refuses. So the panel reports it.
const planModelKey = ref("");
const contextModelKey = ref("");
const planOutdated = computed(() => Boolean(planModelKey.value && contextModelKey.value
                                            && planModelKey.value !== contextModelKey.value));
const calendar = ref([]);
const amending = ref("");

const plannedCount = computed(() => calendar.value.filter((p) => p.status !== STATUS_SKIPPED).length);
const skippedCount = computed(() => calendar.value.filter((p) => p.status === STATUS_SKIPPED).length);

function resetPlan() {
  calendar.value = [];
  campaignId.value = "";
  planModelKey.value = "";
  contextModelKey.value = "";
  planError.value = "";
  amending.value = "";
}

function formatPostDate(due) {
  // The VIEWER's timezone. `due_at` is a UTC epoch and stays one; a date is only ever rendered local,
  // because a tenant reading "Tue 3 Nov" means their Tuesday.
  const date = new Date(Number(due || 0) * 1000);
  return date.toLocaleString(undefined, {
    weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit",
  });
}

async function planCampaignForOffer() {
  if (!editingOfferId.value || planning.value) return;
  planning.value = true;
  planError.value = "";
  try {
    // No `channels`: the service plans across all three and rotates them, which is the point of the
    // rotation. Narrowing is a setting worth adding when a tenant asks for it, not a guess made here.
    const body = await planCampaign(editingOfferId.value, {
      days: planDays.value,
      intensity: planIntensity.value,
    });
    campaignId.value = body.campaign?.campaign_id || "";
    planModelKey.value = body.campaign?.model_key || "";
    // Read the calendar back rather than trusting the create response: the rows a tenant then amends
    // must be the STORED ones, or a skip would be addressing a key that does not exist.
    await loadCalendar();
  } catch (error) {
    if (error.code === NO_SEMANTIC_MODEL || error.code === "nothing_to_plan") {
      attentionNeedsUnderstanding.value = true;
    } else {
      planError.value = error.message || "Could not build the plan.";
    }
  } finally {
    planning.value = false;
  }
}

async function loadExistingPlan() {
  const body = await fetchCampaigns();
  // The service returns them newest first, so the first match is the current plan for this offer.
  const mine = (body.campaigns || []).find((c) => c.offer_id === editingOfferId.value);
  if (!mine) return;
  campaignId.value = mine.campaign_id;
  planModelKey.value = mine.model_key || "";
  if (mine.intensity) planIntensity.value = mine.intensity;
  if (mine.days) planDays.value = Number(mine.days);
  await loadCalendar();
}

async function loadCalendar() {
  if (!campaignId.value) return;
  try {
    const body = await fetchCalendar({ campaignId: campaignId.value });
    calendar.value = body.posts || [];
  } catch (error) {
    planError.value = error.message || "Could not read the plan.";
  }
}

async function togglePostSkipped(post) {
  if (amending.value) return;
  amending.value = post.post_id;
  planError.value = "";
  try {
    const next = post.status === STATUS_SKIPPED ? STATUS_PLANNED : STATUS_SKIPPED;
    const body = await setPostStatus(post, next);
    replacePost(post, body.post);
  } catch (error) {
    planError.value = error.message || "Could not update that post.";
  } finally {
    amending.value = "";
  }
}

async function movePost(post, days) {
  if (amending.value) return;
  amending.value = post.post_id;
  planError.value = "";
  try {
    const body = await reschedulePost(post, Number(post.due_at) + days * 86400);
    replacePost(post, body.post);
    // Moving changes the order, and the service returns the calendar in due order -- so re-sort rather
    // than leaving a row where it was and letting the dates read as shuffled.
    calendar.value = [...calendar.value].sort((a, b) => Number(a.due_at) - Number(b.due_at));
  } catch (error) {
    planError.value = error.message || "Could not move that post.";
  } finally {
    amending.value = "";
  }
}

function replacePost(original, updated) {
  if (!updated) return;
  calendar.value = calendar.value.map((p) => (p.post_id === original.post_id ? updated : p));
}

function calendarRows() {
  return calendar.value.map((p) => ({
    when: formatPostDate(p.due_at),
    angle: attentionPillarLabel(p.pillar),
    where: p.brief?.format_label || p.channel || "",
    about: p.brief?.anchor || "",
    status: p.status || STATUS_PLANNED,
  }));
}

function copyCalendar() {
  const text = calendarRows()
    .map((r) => `${r.when} — ${r.angle} (${r.where})\n  ${r.about}${r.status === STATUS_SKIPPED ? "  [skipped]" : ""}`)
    .join("\n\n");
  return copyAttentionText(text, "__plan__");
}

function downloadCalendar() {
  // A FILE, because a month of posts is something a tenant takes into whatever they already use -- which
  // is A4's whole point while publishing is still gated on the vendor spike.
  const escape = (value) => `"${String(value ?? "").replace(/"/g, '""')}"`;
  const header = ["When", "Angle", "Where", "About", "Status"];
  const body = calendarRows().map((r) => [r.when, r.angle, r.where, r.about, r.status]);
  const csv = [header, ...body].map((row) => row.map(escape).join(",")).join("\r\n");
  // BOM, so Excel opens a UTF-8 CSV without mangling the accented characters an anchor may contain.
  const blob = new Blob([`\ufeff${csv}`], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `attention-plan-${editingOfferId.value || "offer"}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

function copyAttentionPost(pillar) {
  const copy = attentionCopy.value[pillar];
  if (!copy) return;
  const text = [copy.hook, copy.body, ...(copy.slides || [])].filter(Boolean).join("\n\n");
  return copyAttentionText(text, pillar);
}

function copyAttentionAll() {
  // Plain text, grouped the way it is shown. This is the whole deliverable until A5 can publish: a
  // tenant pastes it into whatever they already use, which is worth more than nothing by a long way.
  const text = attentionBriefs.value
    .map((brief) => [
      `${attentionPillarLabel(brief.pillar)} — ${brief.goal} (${attentionShape(brief)})`,
      `Anchor: ${brief.anchor}`,
      ...(brief.hooks || []).map((hook) => `  • ${hook}`),
      brief.brief,
    ].join("\n"))
    .join("\n\n");
  return copyAttentionText(text, "__all__");
}

function openOfferModal(offer = null) {
  resetForm();
  // Best-effort and not awaited: the panel renders immediately and the allowance fills in when it
  // arrives. A slow settings call must not hold up opening an offer.
  if (!aiProviderStore.loading && !Object.keys(aiProviderStore.usage || {}).length) {
    aiProviderStore.load().catch(() => {});
  }
  enriching.value = false;
  enrichError.value = "";
  enrichNotice.value = "";
  // Angles belong to ONE offer. Carrying the previous offer's over would show a tenant someone else's
  // post plan for the thing they just opened.
  resetAttention();
  attentionAvailable.value = attentionConfigured();
  // Only an AI model is shown. The deterministic one is recomputed on every read and says nothing here
  // that the form above does not already show.
  const stored = offer?.semantic_model;
  enrichedModel.value = stored?.interpretation?.source === "ai" ? stored : null;
  if (offer) loadOfferIntoForm(offer);
  showOfferModal.value = true;
  if (!servicesStore.loaded && !servicesStore.loading) servicesStore.load();
}

function closeOfferModal() {
  showOfferModal.value = false;
  showProductSelector.value = false;
  showCouponSelector.value = false;
}

async function openProductSelector() {
  // Seed the draft from both already-selected products and services (both are items now).
  // Every service on the form, priced or not (serviceEditRows): seeding from the complete rows alone would
  // take a service whose price is not chosen yet off the offer the moment the picker was opened.
  draftSelectedProductIds.value = new Set([...selectedProductIds.value, ...serviceEditRows.value.map((row) => row.service_id)]);
  productSearch.value = "";
  selectorError.value = "";
  showProductSelector.value = true;
  if (!productStore.loaded && !productStore.loading) await productStore.load();
  if (!servicesStore.loaded && !servicesStore.loading) servicesStore.load();
}

function closeProductSelector() {
  showProductSelector.value = false;
  selectorError.value = "";
}

async function openCouponSelector() {
  couponSearch.value = "";
  showCouponSelector.value = true;
  if (!couponStore.loaded && !couponStore.loading) {
    await couponStore.load({ status: "all" });
  }
}

function closeCouponSelector() {
  showCouponSelector.value = false;
}

function applyProductSelection() {
  // The WHOLE selection, including what a search is hiding, whatever the cards allowed on the way here.
  const problem = selectionProblem(draftSelectedItems.value);
  if (problem) {
    selectorError.value = selectionMessage(problem, draftSelectedItems.value.find(isUnpricedService));
    return;
  }
  // Split the selection back into products and services, by asking which ids ARE services.
  //
  // This used to split on absence -- anything not in the loaded product list was taken to be a service --
  // which turns a short catalogue into silent data loss twice over: the offer's other products vanish
  // from the selection, AND they are written into `form.services` as services that do not exist. An id
  // we cannot currently see is an id we know nothing about, which is not the same as a service.
  //
  // So: services are the ids present in the SERVICES list; everything else stays a product, including
  // ids this page could not resolve. A product the user never touched is never removed by opening a
  // picker and pressing Apply.
  const selectedIds = [...draftSelectedProductIds.value];
  const serviceIdSet = new Set(activeServices.value.map((service) => service.service_id).filter(Boolean));
  selectedProductIds.value = selectedIds.filter((id) => !serviceIdSet.has(id));
  const serviceIds = selectedIds.filter((id) => serviceIdSet.has(id));
  form.services = serviceIds.length
    ? serviceIds.map((serviceId) => {
        const existing = (form.services || []).find((row) => row.service_id === serviceId);
        return existing || serviceRow(serviceId);
      })
    : [{ service_id: "", price_id: "" }];
  // Booking flow is offer-level (one payment posture); seed it from the first service chosen.
  if (serviceIds.length) form.service_booking_flow = serviceObjFor(serviceIds[0])?.booking_flow || "pay_then_book";
  showProductSelector.value = false;
  selectorError.value = "";
}

function toggleDraftProduct(id) {
  const next = new Set(draftSelectedProductIds.value);
  if (next.has(id)) {
    next.delete(id);
    // The refusal is withdrawn with its cause: once what is left may share an offer, it no longer applies.
    if (selectionIsCompatible(allSelectorItems.value.filter((item) => next.has(productId(item))))) selectorError.value = "";
  } else {
    const product = allSelectorItems.value.find((item) => productId(item) === id);
    if (!product) return;
    if (isIncompatibleDraftProduct(product)) {
      explainUnavailable(product);
      return;
    }
    selectorError.value = "";
    next.add(id);
  }
  draftSelectedProductIds.value = next;
}

function removeSelectedProduct(id) {
  selectedProductIds.value = selectedProductIds.value.filter((productIdValue) => productIdValue !== id);
}

function removeSelectedItem(item) {
  if (item.kind === "service") {
    form.services = form.services.filter((row) => row.service_id !== item.id);
    if (!form.services.length) form.services.push({ service_id: "", price_id: "" });
  } else {
    removeSelectedProduct(item.id);
  }
}

async function loadOffers() {
  offersLoading.value = true;
  offersError.value = "";
  offersMessage.value = "";
  try {
    // The slim list projection: ~10% of a full document, so the whole catalogue still loads at once —
    // which is what keeps client-side search instant AND complete. View/Edit fetch the one full document
    // they need. plans/OFFER_ITEM_VISIBILITY.md §7.
    offers.value = (await loadIndex("offers")).map(offerCardModel);
    offersLoaded.value = true;
    offersMessage.value = offers.value.length
      ? `${offers.value.length} offer${offers.value.length === 1 ? "" : "s"} loaded.`
      : "";
    ensureProductsLoaded().catch(() => {});
  } catch (error) {
    offersError.value = error.message || "Failed to load offers.";
  } finally {
    offersLoading.value = false;
  }
}

// The list holds index ROWS, which carry ids but no sections, prices or funnel. View and Edit need the
// real document, so they fetch the one they are opening. That single-document fetch is what lets the list
// stop loading full documents at all.
async function fullOffer(offer) {
  if (!isIndexRow(offer)) return offer;
  const body = await apiRequest(`/offers/${encodeURIComponent(offer.offer_id)}`);
  return body.offer || body || offer;
}

async function viewOffer(offer) {
  offersError.value = "";
  try {
    selectedOfferDetails.value = await fullOffer(offer);
  } catch (error) {
    offersError.value = error.message || "Failed to load this offer.";
  }
}

function closeOfferDetails() {
  selectedOfferDetails.value = null;
}

async function editOffer(offer) {
  selectedOfferDetails.value = null;
  offersError.value = "";
  try {
    await ensureProductsLoaded();
  } catch (error) {
    offersError.value = error.message || "Failed to load products for this offer.";
    return;
  }
  openOfferModal(await fullOffer(offer));
}

async function setOfferStatus(offer, status) {
  offersError.value = "";
  offersMessage.value = "";
  try {
    const body = await apiRequest(`/offers/${encodeURIComponent(offer.offer_id)}/status`, {
      method: "PATCH",
      body: { tenant_id: offer.tenant_id || getTenantId(), status, updated_at: Math.floor(Date.now() / 1000) },
    });
    const updated = body.offer ? offerCardModel(body.offer) : { ...offer, status };
    offers.value = offers.value.map((item) => (item.offer_id === offer.offer_id ? updated : item));
    offersMessage.value = `${offer.name || "Offer"} was ${status === "archived" ? "archived" : "restored"}.`;
  } catch (error) {
    offersError.value = error.message || "Failed to update the offer.";
  }
}

// Names of non-archived landing pages built on this offer — deleting it would break them (publishing
// raises "Offer not found"). Best-effort: on a fetch failure we return none rather than hard-block.
async function pagesReferencing(offerId) {
  try {
    const body = await apiRequest("/pages");
    const pages = Array.isArray(body.pages) ? body.pages : [];
    return pages
      .filter((page) => page.offer_id === offerId && page.status !== "archived")
      .map((page) => page.name || page.page_id);
  } catch {
    return [];
  }
}

function requestDeleteOffer(offer) {
  pendingDeleteOffer.value = offer; // open the modal instantly; the reference check runs on confirm
}

async function deleteOffer() {
  if (!pendingDeleteOffer.value) return;
  const offer = pendingDeleteOffer.value;
  const offerName = offer?.name || "this offer";
  offersError.value = "";
  offersMessage.value = "";
  deletingOffer.value = true;
  try {
    const pages = await pagesReferencing(offer.offer_id);
    if (pages.length) {
      offersError.value = offersMessage.value =
        `Can't delete "${offerName}" — it's used by ${pages.length} landing page(s): ${pages.join(", ")}. Archive or delete those pages first.`;
      pendingDeleteOffer.value = null;
      return;
    }
    await apiRequest(`/offers/${encodeURIComponent(offer.offer_id)}`, { method: "DELETE" });
    offers.value = offers.value.filter((item) => item.offer_id !== offer.offer_id);
    pendingDeleteOffer.value = null;
    offersMessage.value = `${offerName} was deleted.`;
  } catch (error) {
    offersError.value = error.message || "Failed to delete offer.";
  } finally {
    deletingOffer.value = false;
  }
}

async function ensureProductsLoaded() {
  if (productStore.loaded) return;
  if (productsLoadPromise) return productsLoadPromise;
  if (productStore.loading) {
    await waitForProductsLoaded();
    return;
  }
  productsLoadPromise = productStore.load().finally(() => {
    productsLoadPromise = null;
  });
  return productsLoadPromise;
}

async function waitForProductsLoaded() {
  while (productStore.loading) {
    await sleep(50);
  }
  if (!productStore.loaded && productStore.error) {
    throw new Error(productStore.error);
  }
}

async function createOffer() {
  formError.value = "";
  const result = buildOfferDocument();
  if (result.error) {
    formError.value = result.error;
    return;
  }
  latestDraftOffer.value = result.offer;
  try {
    const body = await apiRequest("/offers", { method: "POST", body: result.offer });
    const savedOffer = offerCardModel(body.offer || result.offer);
    offers.value = editingOfferId.value
      ? offers.value.map((offer) => offer.offer_id === editingOfferId.value ? savedOffer : offer)
      : [savedOffer, ...offers.value];
    offersLoaded.value = true;
    offersMessage.value = `${result.offer.name} was ${editingOfferId.value ? "updated" : "saved"}.`;
    showOfferModal.value = false;
  } catch (error) {
    formError.value = error.message || "Failed to save offer.";
  }
}

function primaryOfferItemDisplay() {
  // The first landing item (products come before services) supplies the offer's default hero name/copy/image.
  const product = landingProducts.value[0];
  if (product) {
    return { name: product.name || "", description: product.description || "", image: (product.images || [])[0] || "" };
  }
  const row = serviceRows.value[0];
  if (row) {
    const service = serviceObjFor(row.service_id);
    return { name: service?.name || "", description: service?.description || "", image: service?.presentation?.hero_image_url || "" };
  }
  return { name: "", description: "", image: "" };
}

// The default verb per capture action. Deliberately modest: the tenant can overwrite it in the builder, so
// these have to be true of every business using the action rather than the most persuasive thing to say.
// "Request a Callback" is a promise the tenant keeps; "Get Instant Access" would not be.
const CAPTURE_CTA_LABELS = {
  capture_email: "Get Instant Access",
  capture_phone: "Request a Callback",
  capture_email_phone: "Get in Touch",
};

function primaryCtaContract() {
  // Snapshot the CTA the landing page should render, derived from the primary landing item. The offer is the
  // page's contract, so cta.type (buy/call/email/external/booking) drives which CTA component renders.
  const product = landingProducts.value[0];
  if (product) {
    // A tip jar is a transaction, but nothing is bought: the button says so, from the shared rules file the
    // renderer reads, so the snapshot the offer carries is the verb the page will show.
    if (landingPricesAreTips()) return { type: "buy", label: defaultCtaLabel("tip_jar") || "Send tip" };
    if ((product.product_intent || "transaction") !== "lead_gen") return { type: "buy", label: "Buy Now" };
    const lc = product.lead_capture || {};
    const target = lc.target?.value || "";
    // NOT `lc.title`. That field holds the ACTION's picker label -- "Capture email" -- which is vocabulary
    // for the tenant choosing an action, not a verb to put in front of a visitor. Using it here is how the
    // page came to sport a button reading "Capture email", telling the visitor what the FORM does to them
    // (author, 2026-09-15). The defaults below were already sitting right there, shadowed.
    if (lc.action === "call_number") return { type: "call", label: "Call Now", target };
    // A bridge page REDIRECTS, full stop (author, 2026-09-17). This used to sniff the target's file
    // extension and switch to a download CTA -- inferring what the tenant meant from a string they typed as
    // a destination. It was wrong twice over: it overrode their chosen button label with "Download", and the
    // `download` attribute it emitted is ignored by browsers for cross-origin URLs anyway, so the "download"
    // navigated like a link while claiming otherwise. Real file delivery is the page ribbon's download
    // action, which is backed by an uploaded asset rather than a guess.
    if (lc.action === "external_url" || lc.action === "social_redirect") {
      return { type: "external", label: "Learn More", target };
    }
    // capture_email / capture_phone / capture_email_phone -> inline collector (Phase 2). One CTA TYPE, three
    // different promises: an email capture SENDS something, a phone capture means someone rings you back, and
    // asking for both is a conversation rather than a delivery. "Get Instant Access" on a form that only
    // takes a phone number promises a download that is never coming.
    return { type: "email", label: CAPTURE_CTA_LABELS[lc.action] || "Get Instant Access" };
  }
  const row = serviceRows.value[0];
  if (row) {
    const service = serviceObjFor(row.service_id);
    if ((service?.fulfillment_mode || "scheduled") === "no_booking") return { type: "buy", label: "Buy Now" };
    return { type: "booking", label: "Book Now", target: row.service_id };
  }
  return { type: "buy", label: "Buy Now" };
}

function buildOfferDocument() {
  // A service on the offer with nothing to charge by is REFUSED, not left out. It used to be dropped from
  // what was saved with nothing said (only complete rows are written), so the tenant saved an offer that
  // was missing something they had chosen.
  const unpriced = serviceEditRows.value.find((row) => !row.price_id);
  if (unpriced) {
    return { error: serviceWithoutPriceMessage(serviceObjFor(unpriced.service_id)?.name,
      { hasPrices: servicePricesFor(unpriced.service_id).length > 0 }) };
  }
  // One After registering product, and only the first was ever written: a second is refused, not ignored.
  if (registrationAddOns.value.length > 1) return { error: SELECTION_MESSAGES[SECOND_AFTER_REGISTERING] };
  if (!landingProducts.value.length && !hasService.value) {
    return { error: selectedProducts.value.length
      ? "This offer needs at least one product with a landing price (standard/sale/flash) or a service — the selected products are funnel-only."
      : "Select at least one product or service for this offer." };
  }
  if (!form.name || !form.slug) return { error: "Offer label and slug are required." };
  if (selectedProducts.value.length && productIntent.value === "mixed") return { error: "An offer cannot mix transaction and lead generation products." };
  // A mix only matters when ONE Checkout Session could carry both kinds of price.
  //
  // With a single landing item the buyer picks exactly one of its prices, so a one-time price beside a
  // subscription is a CHOICE, not a mix -- one line reaches Stripe and the session's mode follows it.
  // With several items they are charged together (a listicle's cart checks its lines out in one session),
  // and there a one-time line priced inline -- any product without a synced stripe_price_id, and every
  // service line -- is something Stripe refuses in subscription mode.
  let checkoutMode = sessionLineCount() ? inferredCheckoutMode() : "payment";
  if (checkoutMode === "mixed") {
    if (sessionLineCount() > 1) {
      return { error: "An offer whose items are bought together cannot mix one-time and recurring prices. "
                      + "Split them into separate offers, or price them the same way." };
    }
    // One line, so the stored mode is simply the mode of the option the page shows checked. The session's
    // real mode is derived from the resolved line at checkout either way.
    checkoutMode = defaultSelectionIsRecurring() ? "subscription" : "payment";
  }
  if (form.discount.mode === "coupon_code" && !form.discount.coupon_id) return { error: "Select a coupon or choose No Discount." };
  if (form.checkout.allow_promotion_codes && !form.checkout.promotion_code) return { error: "Promotion code is required when promotion codes are enabled." };

  const now = Math.floor(Date.now() / 1000);
  const offerId = editingOfferId.value || localId("offer");
  // Landing items come from landing-priced products only; a funnel-only product (bump/upsell/downsell price,
  // no landing price) is selected in the offer but never a landing card — its role is inferred into funnel.
  const items = [];
  for (const product of landingProducts.value) {
    const config = itemConfig(product);
    const prices = landingPrices(product);
    if (!prices.length) return { error: `${product.name || product.product_id} has no landing price to attach to this offer.` };

    if (config.mode === "fixed") {
      if (!config.price_id) return { error: `Choose a fixed price for ${product.name || product.product_id}.` };
      items.push(cleanObject({
        product_id: productId(product),
        price_id: config.price_id,
        quantity: Math.max(1, Number(config.quantity || 1)),
      }));
    } else {
      const selectedPriceIds = config.selectable_price_ids.filter((priceId) => prices.some((price) => price.price_id === priceId));
      if (!selectedPriceIds.length) return { error: `Choose at least one selectable price for ${product.name || product.product_id}.` };
      if (!selectedPriceIds.includes(config.default_price_id)) return { error: `Default price for ${product.name || product.product_id} must be selected.` };
      items.push(cleanObject({
        product_id: productId(product),
        selectable_prices: selectedPriceIds.map((priceId) => {
          const price = prices.find((item) => item.price_id === priceId);
          return cleanObject({
            price_id: priceId,
            quantity: price?.quantity || 1,
            label: config.labels[priceId] || selectablePriceDefaultLabel(price),
            badge: config.badges[priceId],
            image_url: config.price_image_urls[priceId],
            display_discount_pct: displayDiscountPct(price),
          });
        }),
        default_price_id: config.default_price_id,
      }));
    }
  }
  // One or more bookable services; the Offer's service_booking_mode coordinates scheduled ones.
  const serviceContexts = [];
  for (const row of serviceRows.value) {
    const servicePrice = servicePricesFor(row.service_id).find((p) => p.price_id === row.price_id);
    serviceContexts.push(servicePrice?.context || "standard");
    const selectable = row.mode === "selectable"
      ? (row.selectable_price_ids || []).filter((id) => servicePricesFor(row.service_id).some((p) => p.price_id === id))
      : [];
    items.push(cleanObject({
      service_id: row.service_id,
      // A selectable item is addressed by its options, not by one price_id; keeping both would leave two
      // answers to "what does this sell" with nothing forcing them to agree.
      price_id: selectable.length ? undefined : row.price_id,
      selectable_prices: selectable.length
        ? selectable.map((priceId) => cleanObject({
            price_id: priceId,
            // NOT servicePriceOptionLabel: that is the money string, which is right in the tenant's
            // dropdown and wrong as the buyer-facing card title -- the card shows the amount again
            // directly below it. How often it charges is what tells the options apart.
            label: row.labels?.[priceId] || serviceOptionDefaultLabel(servicePricesFor(row.service_id).find((p) => p.price_id === priceId)),
          }))
        : undefined,
      default_price_id: selectable.length ? (selectable.includes(row.default_price_id) ? row.default_price_id : selectable[0]) : undefined,
      quantity: 1,
      booking_flow: form.service_booking_flow || "pay_then_book",
    }));
  }

  const priceContexts = landingProducts.value.length ? selectedPriceContexts() : (serviceContexts.length ? [...new Set(serviceContexts)] : ["standard"]);
  const effectiveIntent = effectiveProductIntent.value;
  // Snapshot the primary item's copy/image onto the offer so it is a self-contained contract for the
  // landing page (suggestions the tenant/AI can override later). Only price stays resolved-live.
  const primary = primaryOfferItemDisplay();
  const cta = primaryCtaContract();
  const funnel = effectiveIntent === "transaction" ? buildFunnelBlock() : undefined;
  // The offer carries the normalized model directly (source of truth for the read side) alongside the legacy
  // items/funnel that pre-migration consumers still read (plans/OFFER_MODEL_REDESIGN.md P2b dual-write).
  const purchaseOpportunities = buildPurchaseOpportunities(items, funnel, registrationAddOns.value[0] || null);
  const afterRegistration = buildAfterRegistrationPresentation();
  const offerImageDims = imageDimsForUrls(form.image_dims, afterRegistration?.image_url ? [afterRegistration.image_url] : []);

  const offer = cleanObject({
    schema_version: "2026-05-29",
    document_type: "offer",
    tenant_id: getTenantId(),
    offer_id: offerId,
    // Leave slug + name empty unless the tenant actually edited them, so the SERVER derives both from one
    // OfferSemanticModel (source of truth; they stay coherent). A manual edit is sent + respected; an existing
    // offer keeps its slug/name server-side (loadOfferIntoForm marks them edited), so URLs + naming stay stable.
    slug: form.userEditedSlug ? form.slug : "",
    name: form.userEditedName ? form.name : "",
    status: "active",
    product_intent: effectiveIntent,
    // Denormalised onto the offer for the same reason product_intent already is: compose_page() receives
    // the OFFER and not its products, and publish runs from a stream holding only the page. Without this
    // the composer cannot tell a link-in-bio page from an email-capture one, and they are different pages.
    lead_capture_action: effectiveIntent === "lead_gen"
      ? (landingProducts.value[0]?.lead_capture?.action || undefined)
      : undefined,
    // Denormalised for the same reason: a tip jar composes differently from a sales page (no trust badges),
    // and the composer sees the offer without its products. The renderer derives it too, so an offer saved
    // before this existed still composes right -- this only saves it the lookup.
    pricing_model: landingPricesAreTips() ? "customer_chooses" : undefined,
    offer_type: inferOfferType(),
    stripe_mode: getStripeMode(),
    items,
    purchase_opportunities: purchaseOpportunities,
    // Only meaningful with 2+ scheduled services; omit otherwise to keep the document clean. A CHOICE
    // offer charges exactly one service, so there is never more than one visit to coordinate.
    service_booking_mode: (scheduledServiceCount.value > 1 && form.service_selection !== "choice")
      ? form.service_booking_mode : undefined,
    // Absent means bundle. Only written when the tenant actually picked "buyer chooses" AND there is more
    // than one service to choose between, so a single-service offer never carries a meaningless field.
    service_selection: (serviceRows.value.length > 1 && form.service_selection === "choice") ? "choice" : undefined,
    default_service_id: (serviceRows.value.length > 1 && form.service_selection === "choice")
      ? (form.default_service_id || serviceRows.value[0]?.service_id || "") : undefined,
    discount: buildDiscountBlock(),
    eligibility: {
      // order_bump is PRE-purchase (it rides the initial checkout as a Stripe optional_item), so it does NOT
      // require a prior purchase — only upsell/downsell do (plans/SALES_FUNNELS.md P2).
      requires_prior_purchase: priceContexts.some((context) => ["upsell", "downsell"].includes(context)),
      allowed_price_contexts: priceContexts,
      starts_at: null,
      ends_at: null,
    },
    presentation: cleanObject({
      headline: primary.name || form.name,
      subheadline: primary.description || undefined,
      // No `brand`: the server derives presentation.brand from the products on every save (2026-11-29).
      hero_image_url: primary.image || undefined,
      cta_label: cta.label || "Buy Now",
      cta: cleanObject({ type: cta.type, label: cta.label, target: cta.target || undefined }),
      post_registration: afterRegistration,
    }),
    image_dims: Object.keys(offerImageDims).length ? offerImageDims : undefined,
    // Only sent when there is something to say. An offer that ships and defers to the tenant's zones is the
    // DEFAULT, and storing that would turn "not configured" into a decision nobody made -- the same reason
    // the Shipping screen does not save a lone catch-all.
    shipping: effectiveIntent === "transaction" ? buildShippingBlock() : undefined,
    checkout: effectiveIntent === "transaction" ? {
      mode: checkoutMode,
      phone_number_collection: form.checkout.phone_number_collection,
      allow_promotion_codes: Boolean(form.checkout.allow_promotion_codes),
      metadata: {
        offer_id: offerId,
      },
    } : undefined,
    // Order bumps + post-purchase upsells/downsells; omitted when none selected (cleanObject strips undefined).
    funnel,
    sync: {
      status: "pending",
      last_synced_at: null,
      error: null,
    },
    created_at: now,
    updated_at: now,
  });
  return { offer };
}

/** `undefined` when the offer ships, defers to the tenant's zones AND sets no threshold -- the default. */
function buildShippingBlock() {
  const eligibility = form.shipping.eligibility === "none" ? "none" : "physical";
  const override = form.shipping.override;
  if (eligibility === "none") return { eligibility: "none" };
  const threshold = toCents(form.shipping.free_above_amount);
  // A THRESHOLD IS INDEPENDENT of the override: "use my zones, but free over $50" is the commonest
  // shape there is. Returning undefined whenever the override was "none" would have silently dropped it.
  if ((!override || override === "none") && !threshold) return undefined;
  const block = {};
  if (override && override !== "none") {
    block.override = { type: override };
    if (override === "flat") {
      // Typed in dollars, stored in CENTS like every other amount in this codebase.
      block.override.amount = toCents(form.shipping.amount);
    }
  }
  if (threshold) block.free_above_amount = threshold;
  return block;
}

function toCents(typed) {
  return Math.max(0, Math.round(Number(String(typed || "").replace(/[$,]/g, "")) * 100) || 0);
}

function loadOfferIntoForm(offer) {
  editingOfferId.value = offer.offer_id;
  form.name = offer.name || "";
  form.slug = offer.slug || slugify(offer.name);
  // Bumps/upsells/downsells are not loaded into form state — they're re-inferred from the selected products'
  // pricing contexts on save (plans/OFFER_MODEL_REDESIGN.md §6). loadOfferIntoForm restores the product
  // selection below (from items[]); any funnel roles those products carry re-derive automatically.
  form.userEditedName = true;
  form.userEditedSlug = true;
  const storedAfterRegistration = offer.presentation?.post_registration || {};
  form.after_registration = {
    image: ["none", "custom"].includes(storedAfterRegistration.image) ? storedAfterRegistration.image : "product",
    image_url: storedAfterRegistration.image === "custom" ? (storedAfterRegistration.image_url || "") : "",
    image_crop: null,
  };
  form.image_dims = { ...(offer.image_dims || {}) };
  form.discount = {
    ...defaultOfferForm().discount,
    ...(offer.discount || {}),
    type: offer.discount?.type || "percent",
    value: Number(offer.discount?.value || 0),
    duration: offer.discount?.duration || "once",
    duration_months: Number(offer.discount?.duration_months || 1),
    first_time_only: Boolean(offer.discount?.first_time_only),
  };
  const shipping = offer.shipping || {};
  form.shipping = {
    eligibility: shipping.eligibility === "none" ? "none" : "physical",
    override: shipping.override?.type || "none",
    amount: shipping.override?.amount ? (Number(shipping.override.amount) / 100).toFixed(2) : "",
    free_above_amount: shipping.free_above_amount
      ? (Number(shipping.free_above_amount) / 100).toFixed(2) : "",
  };
  form.checkout = {
    ...defaultOfferForm().checkout,
    ...(offer.checkout || {}),
  };

  const items = Array.isArray(offer.items) ? offer.items : [];
  // Re-select landing products AND funnel-only products (bump/upsell/downsell products live in offer.funnel,
  // not items[]) so their inferred roles survive a re-save. Roles themselves re-derive from contexts.
  const funnelProductIds = ["order_bumps", "upsells", "downsells"]
    .flatMap((key) => (offer.funnel?.[key] || []).map((entry) => entry.product_id));
  // The paid product of a registration offer lives only in purchase_opportunities (stage post_registration).
  const afterRegistrationIds = (offer.purchase_opportunities || [])
    .filter((entry) => entry.stage === "post_registration").map((entry) => entry.product_id);
  selectedProductIds.value = [...new Set(
    [...items.map((item) => item.product_id), ...funnelProductIds, ...afterRegistrationIds].filter(Boolean))];
  const serviceItems = items.filter((item) => item.service_id);
  if (serviceItems.length) {
    form.services = serviceItems.map((item) => serviceRow(item.service_id, item));
    form.service_booking_flow = serviceItems[0].booking_flow || "pay_then_book";
    form.service_booking_mode = offer.service_booking_mode || "single_visit";
    // Absent means bundle, exactly as the renderer and resolver read it -- so loading an offer written
    // before this field existed cannot flip it into a choice.
    form.service_selection = offer.service_selection === "choice" ? "choice" : "bundle";
    form.default_service_id = offer.default_service_id || "";
    if (!servicesStore.loaded && !servicesStore.loading) servicesStore.load();
  }
  Object.keys(itemConfigs).forEach((key) => delete itemConfigs[key]);

  items.forEach((item) => {
    const product = productsById.value.get(item.product_id);
    if (!product) return;
    const config = itemConfig(product);
    if (Array.isArray(item.selectable_prices) && item.selectable_prices.length) {
      config.mode = "selectable";
      config.selectable_price_ids = item.selectable_prices.map((price) => price.price_id).filter(Boolean);
      config.default_price_id = item.default_price_id || config.selectable_price_ids[0] || "";
      config.labels = Object.fromEntries(item.selectable_prices.map((price) => [price.price_id, price.label || selectablePriceDefaultLabel(price)]));
      config.badges = Object.fromEntries(item.selectable_prices.map((price) => [price.price_id, price.badge || ""]));
      config.price_image_urls = Object.fromEntries(item.selectable_prices.map((price) => [price.price_id, price.image_url || ""]));
    } else {
      config.mode = "fixed";
      config.price_id = item.price_id || "";
      config.quantity = Number(item.quantity || 1);
    }
  });
}

function buildDiscountBlock() {
  if (productIntent.value === "lead_gen") return { mode: "none" };
  if (form.checkout.allow_promotion_codes) {
    return {
      mode: "promotion_code",
      promotion_code: form.checkout.promotion_code,
      coupon_id: form.discount.mode === "coupon_code" ? form.discount.coupon_id : undefined,
    };
  }
  if (form.discount.mode === "none") return { mode: "none" };
  if (form.discount.mode === "coupon_code") {
    return {
      mode: "coupon_code",
      coupon_id: form.discount.coupon_id,
    };
  }
  const discount = {
    mode: "auto",
    type: form.discount.type,
    value: Number(form.discount.value || 0),
    duration: form.discount.duration,
    first_time_only: Boolean(form.discount.first_time_only),
  };
  if (form.discount.type === "fixed") discount.currency = inferredCurrency();
  if (form.discount.duration === "repeating") discount.duration_months = Math.max(1, Number(form.discount.duration_months || 1));
  return discount;
}

function syncItemConfigs(products) {
  const productIds = new Set(products.map(productId));
  Object.keys(itemConfigs).forEach((id) => {
    if (!productIds.has(id)) delete itemConfigs[id];
  });
  products.forEach((product) => {
    itemConfig(product);
  });
}

function itemConfig(product) {
  const id = productId(product);
  if (!itemConfigs[id]) {
    // Landing tiers exclude funnel-context prices — an order_bump/upsell/downsell price is a role, never a
    // selectable landing price (plans/OFFER_MODEL_REDESIGN.md §6).
    const prices = landingPrices(product);
    const preferred = defaultProductPrice(product);
    const defaultPrice = prices.find((price) => price.price_id === preferred?.price_id) || prices[0] || {};
    itemConfigs[id] = {
      mode: prices.length > 1 ? "selectable" : "fixed",
      price_id: defaultPrice.price_id || "",
      quantity: 1,
      selectable_price_ids: prices.map((price) => price.price_id).filter(Boolean),
      default_price_id: defaultPrice.price_id || prices[0]?.price_id || "",
      labels: Object.fromEntries(prices.map((price) => [price.price_id, selectablePriceDefaultLabel(price)])),
      badges: {},
      price_image_urls: {},
      price_image_uploading: {},
      price_image_errors: {},
    };
  }
  return itemConfigs[id];
}

function toggleSelectablePrice(product, priceId) {
  const config = itemConfig(product);
  if (config.selectable_price_ids.includes(priceId)) {
    config.selectable_price_ids = config.selectable_price_ids.filter((id) => id !== priceId);
    if (config.default_price_id === priceId) config.default_price_id = config.selectable_price_ids[0] || "";
  } else {
    config.selectable_price_ids.push(priceId);
    if (!config.default_price_id) config.default_price_id = priceId;
  }
}

function selectCoupon(coupon) {
  form.discount.coupon_id = coupon.coupon_id;
  showCouponSelector.value = false;
}

function couponExpiry(coupon) {
  const expiresAt = coupon?.restrictions?.expires_at;
  if (!expiresAt) return "Never expires";
  return `Expires ${new Intl.DateTimeFormat("en-US", { dateStyle: "medium" }).format(new Date(Number(expiresAt) * 1000))}`;
}

function setPriceImageInput(product, priceId, element) {
  const key = priceImageInputKey(product, priceId);
  if (element) priceImageInputs.set(key, element);
  else priceImageInputs.delete(key);
}

function triggerPriceImageUpload(product, priceId) {
  priceImageInputs.get(priceImageInputKey(product, priceId))?.click();
}

async function handlePriceImagePicked(product, priceId, event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (!file) return;
  const config = itemConfig(product);
  config.price_image_errors[priceId] = "";
  if (!file.type.startsWith("image/") || file.size > 10 * 1024 * 1024) {
    config.price_image_errors[priceId] = "Use an image file up to 10MB.";
    return;
  }
  config.price_image_uploading[priceId] = true;
  try {
    config.price_image_urls[priceId] = await uploadOfferPriceImage(file);
  } catch (error) {
    config.price_image_errors[priceId] = error.message || "Image upload failed.";
  } finally {
    config.price_image_uploading[priceId] = false;
  }
}

function priceImageInputKey(product, priceId) {
  return `${productId(product)}:${priceId}`;
}

async function uploadOfferPriceImage(file) {
  const presigned = await apiRequest("/upload/multiple", {
    method: "POST",
    body: {
      fileName: file.name,
      contentType: file.type,
      basePrefix: "offers",
      targetBucket: "images.juniorbay.net",
    },
  });
  const formData = new FormData();
  Object.entries(presigned.upload?.fields || {}).forEach(([key, value]) => formData.append(key, value));
  formData.append("file", file);
  const uploadResponse = await fetch(presigned.upload.url, { method: "POST", body: formData });
  if (!uploadResponse.ok) throw new Error("Failed to upload file");
  return pollOfferImageUrl(presigned.id);
}

async function pollOfferImageUrl(imageId) {
  const deadline = Date.now() + 180000;
  let delay = 1200;
  while (Date.now() < deadline) {
    await sleep(delay);
    delay = Math.min(8000, Math.ceil(delay * 1.35));
    const body = await apiRequest(`/upload/status/${encodeURIComponent(imageId)}`).catch(() => ({}));
    if (body.status === "failed") throw new Error("Image processing failed");
    for (const url of imageUrlCandidates(body.urls || {})) {
      if (await imageUrlLoads(url)) return url;
    }
  }
  throw new Error("Timed out waiting for processed image");
}

function imageUrlCandidates(urls) {
  return [...new Set([
    urls.small?.webp,
    urls.small?.jpg,
    urls.medium?.webp,
    urls.medium?.jpg,
    urls.large?.webp,
    urls.large?.jpg,
    urls.original,
  ].filter(Boolean).map(cdnImageUrl))];
}

function cdnImageUrl(url) {
  return toAssetCdnUrl(url);  // upload bucket host -> configured asset CDN (public_asset_base_url)
}

function imageUrlLoads(url, timeoutMs = 4000) {
  return new Promise((resolve) => {
    const image = new Image();
    const timeout = setTimeout(() => finish(false), timeoutMs);
    function finish(result) {
      clearTimeout(timeout);
      image.onload = null;
      image.onerror = null;
      resolve(result);
    }
    image.onload = () => finish(true);
    image.onerror = () => finish(false);
    image.src = `${url}${url.includes("?") ? "&" : "?"}_probe=${Date.now()}`;
  });
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function productId(product) {
  return product.product_id || product.id || product.stripe_product_id || product.name;
}

function intentLabel(intent) {
  return intent === "lead_gen" ? "Lead generation" : "Transaction";
}

function productIntentLabel(product) {
  return intentLabel(productIntentFor(product));
}

// WHAT MAY SHARE AN OFFER is `selectionIsCompatible` (composables/offerCompatibility.js). One rule, asked
// three times here: when a card is drawn (may this one join?), when it is clicked, and again on Apply.
// The card and the click used to ask a narrower question than Apply ("is it the same kind as what is
// chosen?"), which refused the allowed mixture: with a registration chosen, its After registering product
// could not be clicked, and the only way to build what Apply accepts was the search that hid the rule.

// A card that could not join what is chosen. A chosen card is never one: it must stay clickable to be
// taken back out, which is how an unavailable card becomes available again.
function draftJoinProblem(product) {
  if (draftSelectedProductIds.value.has(productId(product))) return "";
  return joinProblem(draftSelectedItems.value, product);
}

function isIncompatibleDraftProduct(product) {
  return Boolean(draftJoinProblem(product));
}

// The refusal in words, naming the item where that helps find it.
function selectionMessage(problem, item) {
  if (problem === UNPRICED_SERVICE && item?.name) return `${item.name}: ${SELECTION_MESSAGES[problem]}`;
  return SELECTION_MESSAGES[problem] || "";
}

// A click on a card that cannot be chosen: say why, in the dialog's own status line.
function explainUnavailable(product) {
  selectorError.value = selectionMessage(draftJoinProblem(product), product);
}


function productPrices(product) {
  return (Array.isArray(product?.prices) ? product.prices : []).filter((price) => price && price.price_id);
}

function selectedOfferPrices() {
  const selectedPrices = [];
  for (const product of landingProducts.value) {
    const config = itemConfig(product);
    const prices = landingPrices(product);
    if (config.mode === "fixed") {
      const price = prices.find((item) => item.price_id === config.price_id);
      if (price) selectedPrices.push(price);
    } else {
      for (const priceId of config.selectable_price_ids) {
        const price = prices.find((item) => item.price_id === priceId);
        if (price) selectedPrices.push(price);
      }
    }
  }
  return selectedPrices;
}

function selectedPriceContexts() {
  const contexts = selectedOfferPrices().map((price) => price.context || "standard");
  return [...new Set(contexts.length ? contexts : ["standard"])];
}

function inferredCurrency() {
  const currencies = selectedOfferPrices().map((price) => String(price.currency || "usd").toLowerCase());
  return [...new Set(currencies)][0] || "usd";
}

// How many lines one Checkout Session could carry. Services live in form.services rather than in the
// product list, and become line items in the SAME session, so they count here too.
function sessionLineCount() {
  return landingProducts.value.length + serviceRows.value.length;
}

// Every price one session could charge. selectedOfferPrices() is product-only and is shared with the
// currency/context helpers, so services are added here rather than widening it underneath them.
function sessionCandidatePrices() {
  const prices = [...selectedOfferPrices()];
  for (const row of serviceRows.value) {
    const price = servicePricesFor(row.service_id).find((item) => item.price_id === row.price_id);
    if (price) prices.push(price);
  }
  return prices;
}

// The option the page shows CHECKED for a single-item offer — what the stored mode should describe.
function defaultSelectionIsRecurring() {
  const product = landingProducts.value[0];
  if (product) {
    const config = itemConfig(product);
    const prices = landingPrices(product);
    const chosenId = config.mode === "fixed" ? config.price_id : config.default_price_id;
    const price = prices.find((item) => item.price_id === chosenId) || prices[0];
    return (price?.pricing_model || "one_time") === "recurring";
  }
  const row = serviceRows.value[0];
  const price = row && servicePricesFor(row.service_id).find((item) => item.price_id === row.price_id);
  return (price?.pricing_model || "one_time") === "recurring";
}

function inferredCheckoutMode() {
  if (effectiveProductIntent.value !== "transaction") return undefined;
  const models = new Set(sessionCandidatePrices().map((price) => price.pricing_model || "one_time"));
  const hasRecurring = models.has("recurring") || models.has("subscription");
  const hasOneTime = [...models].some((model) => !["recurring", "subscription"].includes(model));
  if (hasRecurring && hasOneTime) return "mixed";
  return hasRecurring ? "subscription" : "payment";
}

function priceText(product) {
  // priceSummary, not formatMoney: a tip jar has no unit_amount and would otherwise read "No price".
  return priceSummary(defaultProductPrice(product));
}

function priceOptionLabel(price) {
  const quantity = Number(price?.quantity || 1);
  const context = price?.context && price.context !== "standard" ? ` - ${contextLabel(price.context)}` : "";
  // The suffix is what separates a subscription from a one-off in this list; without it both read as a
  // bare amount and the tenant picks the wrong one without ever knowing there was a choice.
  return `${quantity} ${quantity === 1 ? "item" : "items"} - ${formatMoney(price?.unit_amount, price?.currency)}${recurringSuffix(price)}${context}`;
}

// A service sells one booking, so the "N items" count products carry would only be noise here. The
// recurring suffix is the part that matters: it is what separates a plan from a single appointment.
function servicePriceOptionLabel(price) {
  const context = price?.context && price.context !== "standard" ? ` - ${contextLabel(price.context)}` : "";
  return `${formatMoney(price?.unit_amount, price?.currency)}${recurringSuffix(price)}${context}`;
}

// The counterpart of selectablePriceDefaultLabel for services: a booking has no quantity to count, so
// how often it charges is the thing that distinguishes one option from another. Mirrors _frequency_label
// in runtime/html.py, which is what an option with no label falls back to on the page.
function serviceOptionDefaultLabel(price) {
  const recurring = price?.pricing_model === "recurring" ? price.recurring : null;
  if (!recurring?.interval) return "One time";
  const count = Number(recurring.interval_count || 1);
  return count > 1 ? `Every ${count} ${recurring.interval}s` : `Every ${recurring.interval}`;
}

function selectablePriceDefaultLabel(price) {
  // A repeating option is named by its FREQUENCY, not by a quantity. Pairing a one-time price with a
  // subscription is the main reason to offer a choice at all, and defaulting both cards to "1 Item" hides
  // the very difference the buyer is being asked to choose between. Still editable; this is just the seed.
  const recurring = price?.pricing_model === "recurring" ? price.recurring : null;
  if (recurring?.interval) {
    const count = Number(recurring.interval_count || 1);
    return count > 1 ? `Every ${count} ${recurring.interval}s` : `Every ${recurring.interval}`;
  }
  const quantity = Number(price?.quantity || 1);
  return `${quantity} ${quantity === 1 ? "Item" : "Items"}`;
}

function displayDiscountPct(price) {
  const compareAt = Number(price?.compare_at_unit_amount || 0);
  const amount = Number(price?.unit_amount || 0);
  if (!compareAt || compareAt <= amount) return undefined;
  return Math.round(((compareAt - amount) / compareAt) * 100);
}

function detectOfferType(products) {
  if (!products.length) return "single_product";
  if (products.length > 1) return "bundle";
  return "single_product";
}


// Internal offer name — brainless by default: just the primary item's product name, NO type suffix
// (offer_type is derived now, so "… Single Offer / … Bundle" is gone). Sticky until the tenant edits it.
// This is the tenant's dashboard label only; the customer-facing headline is offer.presentation.headline.
// plans/OFFER_MODEL_REDESIGN.md §7.

function contextLabel(value) {
  const labels = {
    standard: "Standard",
    sale: "Sale",
    flash_sale: "Flash Sale",
    upsell: "Upsell",
    downsell: "Downsell",
    order_bump: "Order Bump",
  };
  return labels[value] || titleCase(value);
}

function titleCase(value) {
  return String(value || "").replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function offerCardModel(offer) {
  // offer_type is now a real persisted field; only strip the legacy UI-computed display fields.
  const {
    intentLabel,
    image,
    productSummary,
    ...document
  } = offer || {};
  return document;
}

function offerImage(offer) {
  const firstLandingId = isIndexRow(offer)
    ? (offer.landing_ids || [])[0]
    : (Array.isArray(offer?.items) ? offer.items : [])[0]?.product_id;
  const firstProduct = productsById.value.get(firstLandingId);
  return offer?.image_url
    || offer?.presentation?.image_url
    || offer?.presentation?.hero_image_url
    || firstProduct?.images?.[0]
    || "";
}

// Resolve a catalog id to its display name for THIS screen's stores. The composable owns the rules;
// each screen owns its lookup.
function resolveItemProduct(id) {
  return productsById.value.get(id) || serviceObjFor(id) || null;
}
function itemSummary(offer) {
  return offerItemSummary(offer, resolveItemProduct);
}
function itemSummaryTitle(offer) {
  return offerItemSummaryTitle(offer, resolveItemProduct);
}

function inferOfferType() {
  // Offer type is inferred from the LANDING items only (funnel-only bump/upsell products don't count).
  // Multiple landing items -> listicle. One product buyable in 2+ units -> bundle. One product, one price -> single.
  const total = landingProducts.value.length + serviceRows.value.length;
  if (total > 1) return "listicle";
  const product = landingProducts.value[0];
  if (product) {
    const config = itemConfig(product);
    if (config.mode === "selectable" && (config.selectable_price_ids || []).length > 1) return "bundle";
  }
  return "single";
}

// How many landing items an offer has, and whether a lone one is tiered — read from either a full
// document or an index row. The RULE below stays in one place; only the facts it needs are projected.
function landingShape(offer) {
  if (isIndexRow(offer)) {
    return { count: (offer.landing_ids || []).length, tiers: Number(offer.landing_tier_count || 0) };
  }
  const items = Array.isArray(offer?.items) ? offer.items : [];
  return { count: items.length, tiers: (items[0]?.selectable_prices || []).length };
}

function derivedOfferType(offer) {
  const { count, tiers } = landingShape(offer);
  if (count === 1 && tiers) return "single_product_selector";
  return count > 1 ? "bundle" : "single_product";
}

function derivedOfferTypeLabel(offer) {
  return titleCase(derivedOfferType(offer));
}

function slugify(value) {
  return String(value || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

function cleanObject(value) {
  if (Array.isArray(value)) return value.map(cleanObject);
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value)
    .filter(([, item]) => item !== undefined && item !== "")
    .map(([key, item]) => [key, cleanObject(item)]));
}

function localId(prefix = "local") {
  const alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
  const cryptoApi = globalThis.crypto;
  const bytes = cryptoApi?.getRandomValues ? cryptoApi.getRandomValues(new Uint8Array(11)) : null;
  const suffix = Array.from({ length: 11 }, (_, index) => alphabet[(bytes ? bytes[index] : Math.floor(Math.random() * 62)) % alphabet.length]).join("");
  return `${prefix}_${suffix}`;
}
</script>
