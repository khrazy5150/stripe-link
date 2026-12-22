<script setup>
/**
 * Crop / zoom / reposition, in whatever shape the CONSUMING SURFACE allows.
 *
 * Some surfaces demand one ratio -- a circular avatar is not negotiable, and a Before/After pair only
 * aligns because both sides crop to one shape. Others (the page ribbon renders height:auto) never had a
 * shape at all, and forcing one silently discards the framing the tenant chose. So the surface declares
 * what it allows and this adapts: locked, a choice of presets, or the source's own ratio.
 *
 * The value is a NORMALIZED rect ({x, y, w, h} as fractions of the source, 0..1), never pixels. The image
 * service emits thumb/small/medium/large/full and mints more on demand, so a pixel rect is correct against
 * exactly one rendition and silently wrong against every other. Fractions survive all of them, and survive
 * the source being reprocessed. See plans/IMAGE_CROPPER.md.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import {
  centred, clampOffset as clampWithin, cropRect, drawnFrame, maxScale as mostScale, minScale as leastScale,
  referenceFrame, transformOf,
} from "../../composables/cropFrame";

const props = defineProps({
  src: { type: String, required: true },
  /**
   * What shape this crop may be, from image_ratios.json. Three forms, and the UI adapts to each:
   *   a NUMBER          -- locked; the layout demands one shape (a circular avatar is not negotiable)
   *   an ARRAY          -- the tenant picks; "original" means the source image's own ratio
   *   null / undefined  -- the surface accepts any shape, so the source's own ratio is offered
   * A surface that renders height:auto never had one shape, and forcing one silently discards framing
   * the tenant chose. See plans/IMAGE_CROPPER.md.
   */
  ratios: { type: [Number, Array, String], default: null },
  // Reopen with the crop already applied, so a crop is an editable decision rather than a one-shot.
  crop: { type: Object, default: null },
  /**
   * How the SURFACE will present this image: "rect" (the default) or "circle".
   *
   * Purely a guide -- the stored rect is identical either way, because the circle is CSS
   * (`border-radius:50%`) applied to a square. But a square frame over an image destined for a circular
   * mask hides which corners vanish, and the author's photo came out with its head clipped (2026-10-12).
   * Showing the circle makes the crop mean what it will look like.
   */
  shape: { type: String, default: "rect" },
  title: { type: String, default: "Crop, zoom, or move" },
  /*
   * The PARENT's crop is in flight. Applying a crop is a round trip to the image service, and the dialog
   * stays open for it -- so without this the button sat enabled and unchanged while the work happened, which
   * reads as "nothing happened" and invites a second click (reported 2026-09-17). Every caller already had
   * this flag for its own buttons; none of them told the dialog, which is the only place the tenant is
   * looking at that moment.
   */
  busy: { type: Boolean, default: false },
  /*
   * Busy, but nothing has been asked of the image service yet: the parent is waiting to hear that the
   * image has finished processing (composables/imageReadiness.js). That wait can be abandoned, so Cancel
   * works during it; once the crop itself is in flight it cannot, and this is false again.
   */
  cancellable: { type: Boolean, default: false },
  // Why the last attempt failed, said HERE. The field's own message is behind this dialog, where a tenant
  // looking at the cropper never sees it and concludes the button does nothing (§26.33).
  error: { type: String, default: "" },
});
const emit = defineEmits(["apply", "cancel"]);

const FREEFORM = "original";

const natural = ref({ width: 0, height: 0 });
const scale = ref(1);
const offset = ref({ x: 0, y: 0 }); // top-left of the scaled image, relative to the frame
const dragging = ref(false);
const loadFailed = ref(false);
let dragStart = null;


// THE FRAME THE CROP IS WORKED OUT ON, and the size it is drawn at, are two things (composables/cropFrame).
// Everything below -- zoom, position, the rect that is stored -- is in the first, and never changes with
// the window. The second fits the room the dialog has, across AND down, so a tall shape in a short window
// is drawn smaller instead of pushing the zoom and the buttons out of reach (author, 2026-12-21).
const backdropEl = ref(null);
const panelEl = ref(null);
const frameEl = ref(null);
const room = ref({ roomWidth: typeof window !== "undefined" ? window.innerWidth : undefined,
                   roomHeight: typeof window !== "undefined" ? window.innerHeight : undefined });

// What the dialog really has, and what everything in it but the frame really takes. Measured, because the
// shapes wrap on a phone and a refusal adds a line; the backdrop is the visible area even where a phone's
// own bars make the window's height a different number.
function measure() {
  const backdrop = backdropEl.value;
  const panel = panelEl.value;
  const frame = frameEl.value;
  if (!backdrop || !panel || !frame || typeof getComputedStyle !== "function") return;
  const padding = getComputedStyle(backdrop);
  const edge = (side) => parseFloat(padding[side]) || 0;
  const chromeHeight = panel.scrollHeight - frame.offsetHeight;
  if (!(backdrop.clientHeight > 0) || !(chromeHeight >= 0)) return;
  room.value = {
    roomWidth: backdrop.clientWidth,
    roomHeight: backdrop.clientHeight - edge("paddingTop") - edge("paddingBottom"),
    chromeHeight,
  };
}
const remeasure = () => nextTick(measure);
onMounted(() => {
  measure();
  window.addEventListener("resize", measure);
  window.visualViewport?.addEventListener("resize", measure);
});
onBeforeUnmount(() => {
  window.removeEventListener("resize", measure);
  window.visualViewport?.removeEventListener("resize", measure);
});

const options = computed(() => {
  const raw = props.ratios;
  if (raw === null || raw === undefined || raw === "") return [FREEFORM];
  const list = Array.isArray(raw) ? raw : [raw];
  const usable = list.filter((r) => r === FREEFORM || (typeof r === "number" && r > 0));
  return usable.length ? usable : [FREEFORM];
});
const locked = computed(() => options.value.length === 1);
const chosen = ref(null);

// "original" resolves only once the image has loaded and its own shape is known.
const activeRatio = computed(() => {
  const pick = chosen.value ?? options.value[0];
  if (pick === FREEFORM) {
    return natural.value.width && natural.value.height
      ? natural.value.width / natural.value.height
      : 1;
  }
  return pick;
});
const frame = computed(() => referenceFrame(activeRatio.value));
const frameWidth = computed(() => frame.value.width);
const frameHeight = computed(() => frame.value.height);
// As drawn. `factor` is the only thing that knows the window; pointer distances are divided by it.
const drawn = computed(() => drawnFrame(activeRatio.value, room.value));

// A circle is only honest on a SQUARE frame: drawn over any other ratio it would promise a circle the
// surface cannot produce. `author_bio` is locked to 1, so this holds -- and if a surface ever offers the
// tenant a choice, the guide steps back to a rectangle rather than lying about the result.
const isCircle = computed(() => props.shape === "circle" && Math.abs(activeRatio.value - 1) < 0.001);

function ratioLabel(option) {
  if (option === FREEFORM) return "Original";
  const named = { 1: "1:1", 1.3333333333: "4:3", 1.7777777778: "16:9", 0.8: "4:5", 0.5625: "9:16" };
  const hit = Object.keys(named).find((k) => Math.abs(Number(k) - option) < 0.001);
  return hit ? named[hit] : `${Math.round(option * 100) / 100}`;
}

// Below this the image cannot cover the frame and gaps appear at the edges, so it is the floor for zoom.
const minScale = computed(() => leastScale(natural.value, frame.value));
// Never enlarge past native resolution: upscaling produces a soft image the tenant cannot diagnose. An
// image smaller than the frame is the exception -- it has to be enlarged to cover at all.
const maxScale = computed(() => mostScale(natural.value, frame.value));

const canZoom = computed(() => maxScale.value - minScale.value > 0.001);

function clampOffset(next, atScale) {
  return clampWithin(next, atScale, natural.value, frame.value);
}

function centreOn(atScale) {
  offset.value = centred(atScale, natural.value, frame.value);
}

function onImageLoad(event) {
  loadFailed.value = false;
  natural.value = { width: event.target.naturalWidth, height: event.target.naturalHeight };
  if (props.crop?.ar > 0) {
    const match = options.value.find(
      (o) => o !== FREEFORM && Math.abs(o - props.crop.ar) < 0.001,
    );
    chosen.value = match ?? (options.value.includes(FREEFORM) ? FREEFORM : options.value[0]);
  }
  if (props.crop && props.crop.w > 0 && props.crop.h > 0) {
    // Reopening: recover the transform the stored rect describes.
    const restored = transformOf(props.crop, natural.value, frame.value);
    scale.value = restored.scale;
    offset.value = restored.offset;
  } else {
    scale.value = minScale.value;
    centreOn(scale.value);
  }
}

watch(scale, (next, previous) => {
  if (!natural.value.width || next === previous) return;
  // Zoom about the frame's centre, so the subject the tenant framed stays framed.
  const cx = (frameWidth.value / 2 - offset.value.x) / previous;
  const cy = (frameHeight.value / 2 - offset.value.y) / previous;
  offset.value = clampOffset({ x: frameWidth.value / 2 - cx * next, y: frameHeight.value / 2 - cy * next }, next);
});

watch(activeRatio, () => {
  if (!natural.value.width) return;
  // A new frame shape can leave the old scale too small to cover it, which would show bare background.
  scale.value = Math.max(minScale.value, Math.min(maxScale.value, scale.value));
  centreOn(scale.value);
});

// Whatever changes what the dialog holds changes the room the frame has: a shape (the shapes may wrap, the
// frame is another height), a refusal's line, the zoom appearing once the image has loaded.
watch([activeRatio, () => props.error, () => props.busy, loadFailed, () => natural.value.width, () => options.value.length],
      remeasure, { flush: "post" });

function startDrag(event) {
  if (!natural.value.width) return;
  dragging.value = true;
  // The pointer moves in drawn pixels; the crop is placed in the reference frame's.
  dragStart = { x: event.clientX / drawn.value.factor - offset.value.x, y: event.clientY / drawn.value.factor - offset.value.y };
  event.currentTarget.setPointerCapture?.(event.pointerId);
}
function onDrag(event) {
  if (!dragging.value || !dragStart) return;
  offset.value = clampOffset({ x: event.clientX / drawn.value.factor - dragStart.x,
                               y: event.clientY / drawn.value.factor - dragStart.y }, scale.value);
}
function endDrag(event) {
  dragging.value = false;
  dragStart = null;
  event.currentTarget.releasePointerCapture?.(event.pointerId);
}

// Keyboard panning, because a drag-only cropper is unusable without a pointer.
function nudge(dx, dy) {
  offset.value = clampOffset({ x: offset.value.x + dx, y: offset.value.y + dy }, scale.value);
}

// The one place the reference frame becomes pixels on screen.
const imageStyle = computed(() => ({
  width: `${natural.value.width * scale.value * drawn.value.factor}px`,
  height: `${natural.value.height * scale.value * drawn.value.factor}px`,
  transform: `translate(${offset.value.x * drawn.value.factor}px, ${offset.value.y * drawn.value.factor}px)`,
}));
const frameStyle = computed(() => ({ width: `${drawn.value.width}px`, height: `${drawn.value.height}px` }));

function apply() {
  if (!natural.value.width) return;
  if (props.busy) return;   // a second apply mid-flight would upload the same crop twice
  // Fractions of the source, from the reference frame: the size the frame is drawn at is not in it.
  emit("apply", cropRect({ scale: scale.value, offset: offset.value }, natural.value, frame.value, activeRatio.value));
}
</script>

<template>
  <!-- Dismissal is blocked while a crop is in flight: cancelling does not abort the request, so it would
       leave the tenant looking at the old image while the new one was still being written. -->
  <div ref="backdropEl" class="cropper-backdrop" role="dialog" aria-modal="true" :aria-label="title" :aria-busy="busy"
       @click.self="(busy && !cancellable) || emit('cancel')">
    <div ref="panelEl" class="cropper-panel">
      <h3 class="cropper-title">{{ title }}</h3>

      <p v-if="loadFailed" class="field-error">That image could not be loaded.</p>
      <p v-if="error" class="field-error cropper-error" role="alert">{{ error }}</p>

      <!-- Only when there is a decision to make. A locked surface showing a one-option picker invites the
           tenant to look for a choice that does not exist. -->
      <div v-if="!locked" class="cropper-ratios" role="group" aria-label="Shape">
        <button
          v-for="option in options"
          :key="String(option)"
          type="button"
          class="cropper-ratio"
          :class="{ 'is-active': (chosen ?? options[0]) === option }"
          :aria-pressed="(chosen ?? options[0]) === option"
          @click="chosen = option"
        >{{ ratioLabel(option) }}</button>
      </div>

      <div
        ref="frameEl"
        class="cropper-frame"
        :class="{ 'is-circle': isCircle }"
        :style="frameStyle"
        tabindex="0"
        role="application"
        aria-label="Drag to reposition. Arrow keys nudge."
        @pointerdown.prevent="startDrag"
        @pointermove="onDrag"
        @pointerup="endDrag"
        @pointercancel="endDrag"
        @keydown.left.prevent="nudge(12, 0)"
        @keydown.right.prevent="nudge(-12, 0)"
        @keydown.up.prevent="nudge(0, 12)"
        @keydown.down.prevent="nudge(0, -12)"
      >
        <img
          :src="src"
          alt=""
          draggable="false"
          :style="imageStyle"
          class="cropper-image"
          @load="onImageLoad"
          @error="loadFailed = true"
        />
      </div>

      <div v-if="canZoom" class="cropper-zoom">
        <button type="button" class="cropper-zoom-step" aria-label="Zoom out"
                @click="scale = Math.max(minScale, scale - (maxScale - minScale) / 10)">−</button>
        <input v-model.number="scale" type="range" :min="minScale" :max="maxScale"
               :step="(maxScale - minScale) / 100" aria-label="Zoom" />
        <button type="button" class="cropper-zoom-step" aria-label="Zoom in"
                @click="scale = Math.min(maxScale, scale + (maxScale - minScale) / 10)">+</button>
      </div>
      <p v-else class="cropper-hint">This image is only large enough for one framing.</p>

      <div class="cropper-actions">
        <button type="button" class="secondary-action" :disabled="busy && !cancellable" @click="emit('cancel')">Cancel</button>
        <button type="button" class="primary-action" :disabled="!natural.width || busy" @click="apply">
          {{ busy ? (cancellable ? "Preparing image…" : "Applying…") : "Use this photo" }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cropper-backdrop {
  position: fixed; inset: 0; z-index: 1200;
  display: flex; align-items: center; justify-content: center;
  background: rgba(15, 23, 42, 0.55); padding: 1rem;
}
.cropper-panel {
  background: #fff; border-radius: 14px; padding: 1.5rem;
  box-shadow: 0 20px 50px rgba(15, 23, 42, 0.25);
  max-width: 100%; max-height: 100%; overflow: auto;
}
.cropper-title { margin: 0 0 1rem; text-align: center; font-size: 1.05rem; }
.cropper-frame {
  position: relative; overflow: hidden; margin: 0 auto;
  max-width: 100%; background: #0f172a; border-radius: 8px;
  cursor: grab; touch-action: none; user-select: none;
}
/* The circular guide. The frame stays SQUARE and the stored rect is unchanged -- this only shows the
   tenant what the surface's `border-radius:50%` will keep. Clipping the frame itself (rather than
   overlaying a ring) means the corners are visibly gone, so there is nothing to misread. */
.cropper-frame.is-circle { border-radius: 50%; }
/* The ring sits ON the clip so the edge reads as deliberate rather than as a rendering artefact, and it
   is `inset` so it cannot change the frame's size and therefore the crop maths. */
.cropper-frame.is-circle::after {
  content: ""; position: absolute; inset: 0; border-radius: 50%;
  box-shadow: inset 0 0 0 2px rgba(255, 255, 255, 0.85);
  pointer-events: none;
}
.cropper-frame:active { cursor: grabbing; }
.cropper-frame:focus-visible { outline: 2px solid #4f46e5; outline-offset: 2px; }
.cropper-image { position: absolute; top: 0; left: 0; max-width: none; transform-origin: 0 0; }
.cropper-ratios { display: flex; justify-content: center; gap: 0.4rem; flex-wrap: wrap; margin-bottom: 0.9rem; }
.cropper-ratio {
  border: 1px solid #e2e8f0; background: #fff; border-radius: 999px;
  padding: 0.25rem 0.7rem; font-size: 0.8rem; cursor: pointer; color: #475569;
}
.cropper-ratio.is-active { border-color: #4f46e5; color: #4f46e5; font-weight: 600; }
.cropper-zoom { display: flex; align-items: center; gap: 0.75rem; margin: 1rem auto 0; max-width: 420px; }
.cropper-zoom input[type="range"] { flex: 1; }
.cropper-zoom-step {
  border: 1px solid #e2e8f0; background: #fff; border-radius: 6px;
  width: 2rem; height: 2rem; font-size: 1.1rem; line-height: 1; cursor: pointer;
}
.cropper-hint { margin: 1rem 0 0; text-align: center; font-size: 0.85rem; color: #64748b; }
.cropper-actions { display: flex; justify-content: flex-end; gap: 0.75rem; margin-top: 1.25rem; }
</style>
