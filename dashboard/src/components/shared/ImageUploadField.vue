<script setup>
/**
 * One image control: preview, upload button, and the ratio-locked cropper behind it.
 *
 * It owns its OWN file input. The builder's inputs were kept in a map keyed by `element.id`, along with the
 * uploading and error flags, which is correct only while no element has two images -- the second input
 * overwrites the first's ref, the spinner appears on both slots, and an error on one shows on both. Owning
 * the input here makes that collision structurally impossible rather than fixed once.
 *
 * Uploading is DELEGATED to the caller. The parent records image dimensions and refreshes the preview as
 * side effects of a successful upload, and those belong with the document, not in a presentation component.
 */
import { computed, inject, onBeforeUnmount, reactive, ref } from "vue";
import ImageCropper from "./ImageCropper.vue";
import { cropBox, cropImage, recoverImageAsset, uploadedImageId } from "../../api/uploads";
import { createImageField, imageFieldState } from "../../composables/imageField";
import { useToastsStore } from "../../stores/toasts";

const props = defineProps({
  modelValue: { type: String, default: "" },
  crop: { type: Object, default: null },
  // What shape this surface allows: a number locks it, an array offers choices, null accepts any shape.
  // Passed straight through from image_ratios.json -- see ImageCropper for the three modes.
  ratios: { type: [Number, Array, String], default: null },
  label: { type: String, default: "Upload image" },
  alt: { type: String, default: "Image preview" },
  uploader: { type: Function, required: true },
  // Some surfaces let a tenant paste a URL instead of uploading. Kept because removing it would be a
  // silent regression for anyone hosting their images elsewhere.
  allowUrl: { type: Boolean, default: false },
  /**
   * ASSET mode. The crop is baked into a new derivative and the stored URL becomes the cropped one.
   *
   * Required wherever the image also feeds `og:image` or Product JSON-LD -- meta tags are URLs, and no
   * stylesheet can reach them, so a CSS crop would leave the uncropped photo going to Facebook and
   * Google. It also means one crop serves every surface the asset appears on, instead of the tenant
   * cropping the same product photo once per placement.
   */
  bake: { type: Boolean, default: false },
  // How the consuming surface presents the image: "rect" or "circle". Passed straight to the cropper,
  // which draws the guide. It changes nothing about what is stored -- a circle IS a square plus CSS.
  shape: { type: String, default: "rect" },
  // The baked output box. Generous, so no surface has to upscale what it is given.
  bakeWidth: { type: Number, default: 1600 },
  urlPlaceholder: { type: String, default: "or paste an image URL" },
});
const emit = defineEmits(["update:modelValue", "update:crop"]);

// The thumbnail shows the shape the crop was actually made at; before any crop, the surface's first
// allowed shape is the honest preview.
const previewRatio = computed(() => {
  if (props.crop?.ar > 0) return props.crop.ar;
  const first = Array.isArray(props.ratios) ? props.ratios[0] : props.ratios;
  return typeof first === "number" && first > 0 ? first : 1;
});

/**
 * Alt text is stored per ASSET on the document's `image_alts` sidecar, not per placement, so the parent
 * owns the keying and this field only renders the input. Injected rather than passed as a prop: there are
 * seven call sites today and every future element that uploads an image would otherwise have to remember
 * to wire one more binding -- which is exactly how images end up shipping without a description.
 *
 * A parent that provides nothing (Services) simply gets no input, rather than an error.
 */
const altStore = inject("imageAltStore", null);
const altText = computed({
  get: () => (altStore && props.modelValue ? altStore.get(props.modelValue) : ""),
  set: (value) => altStore && props.modelValue && altStore.set(props.modelValue, value),
});

const input = ref(null);

// What the field does lives in composables/imageField.js, so it can be exercised without a browser. This
// component hands it the real calls and draws what it says.
const toasts = useToastsStore();
const state = reactive(imageFieldState());
const field = createImageField(state, {
  read: () => ({ value: props.modelValue, crop: props.crop }),
  emit,
  bake: props.bake,
  bakeWidth: props.bakeWidth,
  deps: {
    uploader: (file) => props.uploader(file),
    crop: cropImage,
    box: cropBox,
    recover: recoverImageAsset,
    idFromUrl: uploadedImageId,
    // Above every dialog (ToastHost), so a failure is seen whatever is open.
    notify: ({ title, message }) => toasts.push({ severity: "error", title, message }),
  },
});
// Gone while a crop was still waiting for its image: that crop is never asked for.
onBeforeUnmount(() => field.leave());
const croppable = computed(() => field.croppable());
const cropSource = computed(() => field.source());
const busy = computed(() => state.uploading || state.checking);

function choose() {
  input.value?.click();
}

function picked(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  return field.pick(file);
}

// A pasted URL is a different image, so any crop framed against the old one no longer means anything.
function onUrlTyped(event) {
  const next = event.target.value.trim();
  if (next === props.modelValue) return;
  state.error = "";
  emit("update:modelValue", next);
  emit("update:crop", null);
}

// The stored rect describes which part of the source survives. Reproduce it in the preview by scaling the
// image so the crop fills the box and offsetting it -- object-position alone cannot express a zoom.
function previewStyle() {
  // A baked image IS its crop, so it is shown whole, in its own shape. Forced into the surface's first
  // shape it was cut to a square, and a 16:9 crop that had just succeeded looked as if nothing happened.
  if (props.bake) return { width: "100%", height: "auto" };
  const c = props.crop;
  if (!c || !(c.w > 0) || !(c.h > 0)) return { width: "100%", height: "100%", objectFit: "cover" };
  return {
    position: "absolute",
    width: `${100 / c.w}%`,
    height: `${100 / c.h}%`,
    left: `${(-c.x / c.w) * 100}%`,
    top: `${(-c.y / c.h) * 100}%`,
    maxWidth: "none",
  };
}
</script>

<template>
  <div class="image-upload-field">
    <div v-if="modelValue" class="image-upload-preview" :style="bake ? {} : { aspectRatio: String(previewRatio) }">
      <img :src="modelValue" :alt="alt" :style="previewStyle()" />
    </div>

    <input ref="input" type="file" accept="image/*" hidden @change="picked" />

    <div class="image-upload-actions">
      <button type="button" class="secondary-action compact" :disabled="busy" @click.prevent="choose">
        {{ state.uploading && !state.cropping ? "Uploading..." : label }}
      </button>
      <!-- Offered only when there is something to crop FROM. A button that can only fail teaches the tenant
           that cropping is broken; the note below says what to do instead. -->
      <button
        v-if="modelValue && croppable"
        type="button"
        class="secondary-action compact"
        :disabled="busy"
        @click.prevent="field.open()"
      >
        {{ state.checking ? "Opening..." : "Crop" }}
      </button>
    </div>
    <p v-if="modelValue && !croppable" class="field-note">
      This image was not uploaded here, so it cannot be cropped. Upload the image to crop it.
    </p>

    <input
      v-if="allowUrl"
      :value="modelValue"
      type="url"
      :placeholder="urlPlaceholder"
      @input="onUrlTyped"
    />

    <label v-if="altStore && modelValue" class="image-alt-field">
      <span>Describe this image</span>
      <input
        v-model="altText"
        type="text"
        maxlength="250"
        placeholder="e.g. Bottle of NAD+ capsules on a mossy rock"
      />
      <small>Read aloud by screen readers and used by search engines. Leave blank to use the name nearby.</small>
    </label>

    <!-- While the cropper is open the message is shown INSIDE it; here it would be behind the dialog. -->
    <p v-if="state.error && !state.cropping" class="field-error" role="alert">{{ state.error }}</p>

    <ImageCropper
      v-if="state.cropping && cropSource"
      :src="cropSource"
      :ratios="ratios"
      :crop="state.pending ? null : crop"
      :shape="shape"
      :busy="state.uploading"
      :cancellable="state.waiting"
      :error="state.error"
      @apply="field.apply"
      @cancel="field.cancel"
    />
  </div>
</template>

<style scoped>
.image-upload-field { display: flex; flex-direction: column; gap: 0.5rem; }
.image-upload-preview {
  position: relative; overflow: hidden;
  width: 120px; border-radius: 8px; background: #f1f5f9;
}
.image-upload-preview img { display: block; }
.image-upload-actions { display: flex; gap: 0.5rem; flex-wrap: wrap; }
.image-alt-field { display: flex; flex-direction: column; gap: 0.25rem; }
.image-alt-field input { width: 100%; }
.image-alt-field small { color: #64748b; font-size: 0.75rem; }
</style>
