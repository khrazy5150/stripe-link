<template>
  <section class="wizard-panel">
    <p v-if="state.goal === 'educate' && !answers.post.enabled && !answers.room.enabled" class="field-note">
      This webinar is for leads and education, so both offers start switched off. Add one if you like.
    </p>

    <!-- AFTER REGISTERING. One product, at its own after-registration price, shown once. -->
    <label class="webinar-toggle">
      <input v-model="answers.post.enabled" type="checkbox" />
      <span><strong>Offer something right after registration</strong>
        <small>Shown once, the moment someone registers.</small></span>
    </label>
    <div v-if="answers.post.enabled" class="webinar-offer-card">
      <div class="webinar-product-row">
        <label class="offer-field">
          <span>Product</span>
          <select v-model="answers.post.product_id" @change="answers.post.origin = 'selected'">
            <option value="">Choose a product</option>
            <option v-for="product in choices(answers.post.product_id)" :key="product.product_id" :value="product.product_id">{{ product.name }}</option>
          </select>
        </label>
        <button type="button" class="secondary-action" @click="openProductWizard('post')">+ Create a new product</button>
      </div>
      <template v-if="postProduct">
        <p v-if="postPrice" class="field-note">
          After-registration price {{ money(postPrice.unit_amount, postPrice.currency) }}. {{ PRICE_NOTE }}
          <button type="button" class="link-action" @click="editPrices(postProduct)">Edit this product's prices</button>
        </p>
        <p v-else class="field-error">
          {{ postProduct.name }} has no after-registration price. Add one in the product's pricing, or choose another product.
          <button type="button" class="link-action" @click="editPrices(postProduct)">Edit this product's prices</button>
        </p>

        <!-- THE OFFER'S IMAGE: the Registration Offer's own setting, presentation.post_registration
             (§8.1). Empty is `none`; the product's image is followed, not copied; an upload is `custom`. -->
        <div class="offer-field">
          <span>Offer image <small>(Optional)</small></span>
          <div v-if="answers.post.image === 'product'" class="after-registration-image">
            <img v-if="postImage" :src="toAssetCdnUrl(postImage)" alt="Product image" />
            <p class="field-hint">Using the product's image. It follows the product if you change it there.</p>
          </div>
          <div class="builder-upload-stack">
            <ImageUploadField :model-value="answers.post.image === 'custom' ? answers.post.image_url : ''"
                              :crop="crop" :ratios="imageRatios.asset.product" :uploader="uploadOfferImage" bake
                              label="Select or upload an image" alt="Offer image preview"
                              @update:model-value="setImage" @update:crop="(rect) => (crop = rect)" />
            <button v-if="postImage && answers.post.image !== 'product'" type="button" class="secondary-action compact"
                    @click="useProductImage">Use existing product image</button>
            <button v-if="answers.post.image !== 'none'" type="button" class="secondary-action compact"
                    @click="setImage('')">Remove image</button>
          </div>
          <small>Leave empty to display a text-only offer.</small>
        </div>
        <label class="offer-field">
          <span>Button text <small>(optional)</small></span>
          <input v-model.trim="answers.post.claim_label" type="text" maxlength="40" placeholder="Yes, add it" />
        </label>

        <div class="composition-subhead">What people see after registering</div>
        <div class="webinar-preview-card">
          <img v-if="shownPostImage" :src="toAssetCdnUrl(shownPostImage)" alt="" />
          <div>
            <strong>{{ postProduct.name }}</strong>
            <p v-if="postProduct.description">{{ postProduct.description }}</p>
            <span v-if="postPrice" class="webinar-preview-price">{{ money(postPrice.unit_amount, postPrice.currency) }}</span>
          </div>
        </div>
      </template>
    </div>

    <!-- DURING THE WEBINAR. The Events editor's own timing fields and checks (RoomOfferEditor). -->
    <label class="webinar-toggle">
      <input v-model="answers.room.enabled" type="checkbox" />
      <span><strong>Sell during the webinar</strong>
        <small>An offer appears beside the recording at the moment you choose.</small></span>
    </label>
    <div v-if="answers.room.enabled" class="webinar-offer-card">
      <RoomOfferEditor :offer="answers.room" :length-seconds="length" :active="Boolean(roomProduct)">
        <template #picker>
          <div class="webinar-product-row">
            <label class="offer-field">
              <span>Product</span>
              <select v-model="answers.room.product_id" @change="answers.room.origin = 'selected'">
                <option value="">Choose a product</option>
                <option v-for="product in choices(answers.room.product_id)" :key="product.product_id" :value="product.product_id">{{ product.name }}</option>
              </select>
            </label>
            <button type="button" class="secondary-action" @click="openProductWizard('room')">+ Create a new product</button>
          </div>
        </template>
        <template #after>
          <p :class="pricing.problem ? 'field-error' : 'field-note'">
            <template v-if="pricing.problem">{{ pricing.problem }}</template>
            <template v-else>
              Regular price {{ money(pricing.standard.unit_amount, pricing.standard.currency) }}<template
                v-if="pricing.hasFlash"> · limited-time price {{ money(pricing.flash.unit_amount, pricing.flash.currency) }}</template><template
                v-else> · this product has no limited-time price</template>.
            </template>
            {{ PRICE_NOTE }}
            <button type="button" class="link-action" @click="editPrices(roomProduct)">Edit this product's prices</button>
          </p>

          <!-- THE TIMELINE (§15.3-2): the recording, the moment the offer appears, the limited-time window
               and the regular price after it. A timing that does not fit is marked on it. -->
          <div v-if="length" class="webinar-timeline" :class="{ 'is-invalid': Boolean(timing) }" role="img"
               :aria-label="timelineWords">
            <div class="webinar-timeline-bar">
              <span class="webinar-timeline-before" :style="{ width: pct(reveal) }"></span>
              <span v-if="flashSeconds" class="webinar-timeline-flash" :style="{ width: pct(flashSeconds) }"></span>
              <span class="webinar-timeline-regular"></span>
            </div>
            <div class="webinar-timeline-legend">
              <span>0:00 start</span>
              <span>{{ clock(reveal) }} offer appears</span>
              <span v-if="flashSeconds">{{ clock(reveal + flashSeconds) }} regular price</span>
              <span>{{ clock(length) }} end</span>
            </div>
            <p v-if="timing" class="field-error">{{ timing }}</p>
          </div>

          <div class="composition-subhead">What attendees see</div>
          <div class="webinar-preview-card">
            <img v-if="(roomProduct.images || [])[0]" :src="toAssetCdnUrl(roomProduct.images[0])" alt="" />
            <div>
              <strong>{{ roomProduct.name }}</strong>
              <span v-if="showsClock" class="webinar-preview-clock">{{ clock(flashSeconds) }} remaining</span>
              <p v-if="pricing.standard" class="webinar-preview-prices">
                <s v-if="showsClock">{{ money(pricing.standard.unit_amount, pricing.standard.currency) }}</s>
                <span class="webinar-preview-price">{{ money((showsClock ? pricing.flash : pricing.standard).unit_amount, pricing.standard.currency) }}</span>
                <span class="primary-action compact webinar-preview-button">{{ answers.room.button_label || "Get it now" }}</span>
              </p>
            </div>
          </div>
          <p v-if="showsClock" class="field-note">
            After {{ answers.room.flash_minutes }} minutes the card shows {{ money(pricing.standard.unit_amount, pricing.standard.currency) }}.
            People watching the replay see {{ money(pricing.standard.unit_amount, pricing.standard.currency) }}.
          </p>
        </template>
      </RoomOfferEditor>
    </div>
  </section>
</template>

<script setup>
import { formSeconds } from "../../../composables/recording";
import { computed, inject, ref } from "vue";
import imageRatios from "../../../../../src/stripe_link/image_ratios.json";
import { toAssetCdnUrl } from "../../../api/client";
import { uploadImage } from "../../../api/uploads";
import { revealSeconds } from "../../../composables/eventForm";
import { clock, money, priceIn, roomPricing, roomTimingProblem } from "../../../composables/webinarBuilder";
import { recordImageDims } from "../../../utils/imageDims";
import ImageUploadField from "../../shared/ImageUploadField.vue";
import RoomOfferEditor from "../RoomOfferEditor.vue";

const { state, products, openProductWizard, leaveFor } = inject("webinarBuilder");
const answers = state.answers;
const PRICE_NOTE = "Prices belong to the product: a change applies everywhere the product is sold.";

// What a webinar may sell (§16.1): one digital product, charged once. The chosen one stays listed even
// if it no longer qualifies, so opening the step never silently changes the choice.
function choices(chosen) {
  return products.value.filter((product) => product.product_id === chosen
    || ((product.product_intent || "transaction") === "transaction" && product.product_type === "digital"
        && product.status !== "archived" && product.active !== false));
}
const byId = (id) => products.value.find((product) => product.product_id === id) || null;

const postProduct = computed(() => byId(answers.post.product_id));
const postPrice = computed(() => (postProduct.value ? priceIn(postProduct.value, "post_registration") : null));
const postImage = computed(() => (postProduct.value?.images || [])[0] || "");
const shownPostImage = computed(() => (answers.post.image === "custom" ? answers.post.image_url
  : answers.post.image === "product" ? postImage.value : ""));
const crop = ref(null);
async function uploadOfferImage(file) {
  const result = await uploadImage(file, { basePrefix: "offers" });
  recordImageDims(answers.post.image_dims, result.url, result.dims);
  return result;
}
function setImage(url) {
  answers.post.image_url = url || "";
  answers.post.image = url ? "custom" : "none";
  if (!url) crop.value = null;
}
function useProductImage() {
  answers.post.image = "product";
  answers.post.image_url = "";
  crop.value = null;
}

const roomProduct = computed(() => byId(answers.room.product_id));
const pricing = computed(() => roomPricing(roomProduct.value, answers.room.flash_minutes));
const length = computed(() => formSeconds(state.form));
const reveal = computed(() => revealSeconds(answers.room));
const flashSeconds = computed(() => Math.max(0, Math.round(Number(answers.room.flash_minutes) || 0)) * 60);
const showsClock = computed(() => Boolean(flashSeconds.value) && pricing.value.hasFlash);
const timing = computed(() => roomTimingProblem(state));
function pct(seconds) {
  return `${Math.min(100, Math.max(0, (seconds / (length.value || 1)) * 100))}%`;
}
const timelineWords = computed(() => `The offer appears at ${clock(reveal.value)} of ${clock(length.value)}`
  + (flashSeconds.value ? `, at the limited-time price until ${clock(reveal.value + flashSeconds.value)}` : ""));

function editPrices(product) {
  leaveFor("products", { edit: product.product_id });
}
</script>

<style scoped>
.webinar-toggle { display: flex; align-items: flex-start; gap: 1rem; cursor: pointer; }
.webinar-toggle input { margin-top: .4rem; }
.webinar-toggle span { display: grid; gap: .2rem; }
.webinar-toggle small { color: var(--text-muted); font-size: var(--text-hint); font-weight: var(--weight-normal, 400); }
.webinar-offer-card { display: grid; gap: 1.6rem; padding: 1.6rem; border: 1px solid var(--line); border-radius: .8rem; }
.webinar-product-row { display: flex; align-items: flex-end; gap: 1.2rem; flex-wrap: wrap; }
.webinar-product-row .offer-field { flex: 1 1 24rem; }
.webinar-preview-card { display: flex; gap: 1.6rem; align-items: flex-start; padding: 1.6rem;
  border: 1px solid var(--line); border-radius: .8rem; }
.webinar-preview-card img { width: 9.6rem; height: auto; border-radius: .6rem; }
.webinar-preview-card > div { display: grid; gap: .6rem; flex: 1 1 auto; min-width: 0; }
.webinar-preview-card p { margin: 0; color: var(--text-muted); }
.webinar-preview-prices { display: flex; align-items: center; gap: 1rem; }
.webinar-preview-price { font-size: 2rem; font-weight: 800; color: var(--text, inherit); }
.webinar-preview-button { margin-left: auto; pointer-events: none; }
.webinar-preview-clock { justify-self: start; padding: .2rem .8rem; border: 1px solid #fecaca; border-radius: 99rem;
  color: #b91c1c; font-size: var(--text-hint); font-weight: 700; }
.webinar-timeline { display: grid; gap: .6rem; }
.webinar-timeline-bar { display: flex; height: 1rem; border-radius: 99rem; overflow: hidden; background: var(--line); }
.webinar-timeline-before { background: var(--line-strong); }
.webinar-timeline-flash { background: #f59e0b; }
.webinar-timeline-regular { flex: 1 1 auto; background: #4f46e5; }
.webinar-timeline.is-invalid .webinar-timeline-bar { outline: 2px solid #dc2626; }
.webinar-timeline-legend { display: flex; justify-content: space-between; gap: 1rem; flex-wrap: wrap;
  color: var(--text-muted); font-size: var(--text-hint); }
</style>
