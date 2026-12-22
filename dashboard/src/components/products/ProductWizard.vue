<template>
  <!-- THE PRODUCT FORM (plans/WEBINAR_SALES.md §8.3), on the ServiceWizard model: this component is the
       body, the HOST supplies the backdrop, the .modal-card and its header. With no `product` it is the
       create wizard; given a product's full document it is the edit form over the SAME form state,
       validation, image handling and save, so the two cannot drift apart. -->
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
      <button class="secondary-action" type="button" @click="wizardStep === 1 ? emit('cancel') : wizardBack()">
        {{ wizardStep === 1 ? "Cancel" : "Back" }}
      </button>
      <button class="primary-action" type="submit" :disabled="store.savingStatus || !wizardCanAdvance">
        {{ onLastWizardStep ? (store.savingStatus ? "Saving..." : saveLabel) : "Continue" }}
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
      <button class="secondary-action" type="button" @click="emit('cancel')">Cancel</button>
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
    :cancellable="cropWaiting"
    :error="cropError"
    @apply="applyProductCrop"
    @cancel="cancelProductCrop"
  />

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
  <!-- Declared LAST on purpose. The product wizard stays open behind this so Cancel returns the tenant
       to where they were, and two fixed backdrops at the same z-index stack in DOM order -- declared
       earlier, this opened underneath it and read as "Continue does nothing". -->
  <div v-if="serviceWizardOpen" class="modal-backdrop" @click.self="serviceWizardOpen = false">
    <section class="modal-card" role="dialog" aria-modal="true" aria-labelledby="serviceFromProductTitle">
      <header class="modal-card-header">
        <h2 id="serviceFromProductTitle">Create a service</h2>
        <button type="button" class="modal-close" aria-label="Close" @click="serviceWizardOpen = false">×</button>
      </header>
      <ServiceWizard :seed="serviceSeed" @created="onServiceCreated"
                     @cancel="serviceWizardOpen = false" />
    </section>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { apiRequest } from "../../api/client";
import { ensureProductId, formatMoney, generateSku, useProductsStore } from "../../stores/products";
import { useEventsStore } from "../../stores/events";
import { useServicesStore } from "../../stores/services";
import { useRefundPolicyStore } from "../../stores/refundPolicy";
// The lead-action glyph is shared with the Offers selector, so the same product looks the same on both.
import { leadActionIcon as leadIcon } from "../../utils/leadActionIcon";
import { recordImageDims } from "../../utils/imageDims";
import { cropBox, cropImage, uploadImage } from "../../api/uploads";
import { createCropAttempt, isCancelled } from "../../composables/imageReadiness";
import { useToastsStore } from "../../stores/toasts";
import imageRatios from "../../../../src/stripe_link/image_ratios.json";
import { TIP_MAX, TIP_MIN, TIP_RULES, maxTipPresets, recommendedTipPresets } from "../../config/tips";
import { defaultLeadAction, defaultProductForm, leadActions, leadTargetLabelFor, leadTargetPlaceholderFor,
         productFormFromDocument } from "../../composables/productForm";
import PhoneInput from "../PhoneInput.vue";
import ServiceWizard from "../services/ServiceWizard.vue";
import ImageCropper from "../shared/ImageCropper.vue";
import PricingCard from "../shared/PricingCard.vue";
import TipAmountsField from "../shared/TipAmountsField.vue";
import WizardChoiceCard from "../shared/WizardChoiceCard.vue";
import WizardSteps from "../shared/WizardSteps.vue";
// The product form's blocks, shared by the create WIZARD and the full EDIT form. Two copies of a field that
// talks to the shared taxonomy, or to Stripe's image limit, is how the two quietly stop agreeing.
import ProductCategoryField from "./ProductCategoryField.vue";
import ProductDownloadField from "./ProductDownloadField.vue";
import ProductIdentifiersField from "./ProductIdentifiersField.vue";
import ProductImagesField from "./ProductImagesField.vue";
import ProductTagsField from "./ProductTagsField.vue";
import ProductUnitCostField from "./ProductUnitCostField.vue";
import ProductVariantsField from "./ProductVariantsField.vue";

const props = defineProps({
  // The FULL document of the product being edited (`store.fetchFull(row)`), or null to create one.
  product: { type: Object, default: null },
  // One of the wizard's intents ("transaction", "lead_gen", "tip_jar"); "" starts on "Sell something",
  // as the Products screen always has.
  startingPurpose: { type: String, default: "" },
  // The purpose step is not shown and `startingPurpose` is applied: for a host that already knows.
  skipPurpose: { type: Boolean, default: false },
  saveLabel: { type: String, default: "Create product" },
});
// created(saved): a new product was saved. saved(saved): an existing one was. service-created: the
// tenant chose type "service" and finished the service wizard instead; no product was made.
const emit = defineEmits(["created", "saved", "service-created", "cancel"]);

const store = useProductsStore();
// EDIT keeps the full form; CREATE goes through the wizard. Fixed for the life of the component: the host
// mounts it per opening (`v-if`), which is also what resets the form.
const wizardMode = !props.product;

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

onMounted(() => {
  // The vocabulary and the tenant's resolved defaults, so the pickers and the preview have something to
  // show. Not awaited: a failure here must not stop the form from opening.
  refundStore.load();
  loadShippingConsequence();
  eventsStore.ensureLoaded();
});

const servicesStore = useServicesStore();
// The "Register for an event" action picks one of these. Loaded alongside the rest rather than on demand,
// so the dropdown is populated the moment the tenant chooses that action.
const eventsStore = useEventsStore();
const serviceWizardOpen = ref(false);
const serviceSeed = ref({});

const wizardStep = ref(1);
const wizardIntent = ref(WIZARD_FLOWS[props.startingPurpose] ? props.startingPurpose : "transaction");
// A host that already knows the purpose does not ask for it: the same flow, without its first step.
const wizardFlow = computed(() => (WIZARD_FLOWS[wizardIntent.value] || WIZARD_FLOWS.transaction)
  .filter((key) => !(props.skipPurpose && key === "purpose")));
const wizardStepLabels = computed(() => wizardFlow.value.map((key) => WIZARD_STEP_LABELS[key]));
const wizardStepKey = computed(() => wizardFlow.value[wizardStep.value - 1] || wizardFlow.value[0]);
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

function onServiceCreated() {
  serviceWizardOpen.value = false;
  servicesStore.load();
  emit("service-created");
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
const uploadingAsset = ref(false);

const form = ref(props.product ? productFormFromDocument(props.product) : defaultProductForm());
// Products created before SKUs existed get one now, from the same name+id inputs a new product would use.
if (props.product && !form.value.sku) form.value.sku = generateSku(props.product.name, props.product.product_id);
const draftLeadAction = ref(props.product ? { ...form.value.lead_capture } : { ...defaultLeadAction });

// Refund policy, declared AFTER `form` on purpose: `watch` evaluates its getter immediately to establish the
// dependency, and a const referenced before its line throws a TDZ error -- the same hazard the thank-you
// cards comment in Configuration.vue records.
const refundStore = useRefundPolicyStore();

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
function seedRefundOverride(source) {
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
}
watch(() => form.value.refund_source, seedRefundOverride);
// The form used to be one long-lived object that opening a product REPLACED, so this watcher fired when
// an overridden product was opened over a form on the default. Each opening is now its own component, so
// the same seeding is asked for once here.
if (props.product) seedRefundOverride(form.value.refund_source);
const hydratingForm = ref(false);
// The purpose was decided by the host: apply it now, as leaving the purpose step would have.
if (wizardMode && props.skipPurpose) applyWizardIntent();

const leadTargetLabel = computed(() => leadTargetLabelFor(draftLeadAction.value.action));
const leadTargetIsPhone = computed(() => draftLeadAction.value.action === "call_number");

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

// Auto-SKU while a new product is being named. Guarded three ways so it can never re-identify a product:
// only when creating, only if the tenant hasn't typed their own, and never once the product exists.
watch(() => form.value.name, (name) => {
  if (props.product || skuTouched.value) return;
  form.value.sku = generateSku(name, ensureProductId(form.value));
});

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
  const categoryAsked = !wizardMode || wizardIntent.value === "transaction";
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
    // What follows a save (closing, the Build-with-AI fork) is the host's: it knows where it was opened.
    emit(props.product ? "saved" : "created", saved);
  } catch (error) {
    formError.value = error.message;
  }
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

// Busy, but the crop has not been asked for: the image is still being checked for readiness, and Cancel
// still works (composables/imageReadiness.js). The reason a crop failed is said IN the cropper, which is
// what the tenant is looking at, and as a toast above it.
const cropWaiting = ref(false);
const cropError = ref("");
const cropToasts = useToastsStore();
const cropAttempt = createCropAttempt({
  crop: cropImage,
  onPhase: (phase) => { cropBusy.value = Boolean(phase); cropWaiting.value = phase === "waiting"; },
});
function cancelProductCrop() {
  if (!cropAttempt.cancel()) return;      // the crop has been asked for and cannot be called back
  cropError.value = "";
  uploadStatus.value = "";
  croppingUrl.value = "";
}
// Gone while a crop was still waiting for its image: that crop is never asked for.
onBeforeUnmount(() => cropAttempt.cancel());

async function applyProductCrop(rect) {
  const oldUrl = croppingUrl.value;
  const id = cropAssetId(oldUrl);
  const original = cropSourceUrl(oldUrl);
  cropError.value = "";
  uploadStatusKind.value = "";
  uploadStatus.value = "Applying crop...";
  try {
    const url = await cropAttempt.run(id, rect, cropBox(rect.ar));
    if (!url) return;                       // a second press while the first is in hand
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
    if (isCancelled(error)) return;         // the tenant cancelled; nothing to say
    cropError.value = error.message || "The crop could not be applied.";
    uploadStatusKind.value = "error";
    uploadStatus.value = cropError.value;
    cropToasts.push({ severity: "error", title: "The crop was not applied", message: cropError.value });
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
</script>
