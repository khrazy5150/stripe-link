<template>
  <div class="media-list-field">
    <p v-if="hint" class="media-list-hint">{{ hint }}</p>

    <div class="media-list-card">
      <ul v-if="items.length" class="media-list">
        <li
          v-for="(url, index) in items"
          :key="`${url}-${index}`"
          class="media-list-item"
          draggable="true"
          @dragstart="dragFrom = index"
          @dragover.prevent
          @drop="dropOn(index)"
        >
          <span class="media-drag" title="Drag to reorder"><svg width="12" height="16" viewBox="0 0 12 16" fill="currentColor" aria-hidden="true"><circle cx="4" cy="3" r="1.4"></circle><circle cx="4" cy="8" r="1.4"></circle><circle cx="4" cy="13" r="1.4"></circle><circle cx="9" cy="3" r="1.4"></circle><circle cx="9" cy="8" r="1.4"></circle><circle cx="9" cy="13" r="1.4"></circle></svg></span>
          <span class="media-thumb" :class="{ 'is-video': isVideo(url) || isEmbed(url) }">
            <img v-if="thumbFor(url)" :src="thumbFor(url)" alt="" loading="lazy" />
            <span v-else class="media-play"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg></span>
          </span>
          <span class="media-meta">
            <span class="media-kind">{{ mediaKind(url) }}</span>
            <span class="media-name" :title="url">{{ shortName(url) }}</span>
          </span>
          <button
            v-if="isEmbed(url) && upload"
            type="button"
            class="media-crop"
            :disabled="Boolean(busy) || posterBusy"
            :aria-label="`Set poster for ${shortName(url)}`"
            @click="pickPoster(url)"
          >{{ posters[url] ? "Poster" : "Add poster" }}</button>
          <button
            v-if="!isVideo(url) && !isEmbed(url) && assets[url]"
            type="button"
            class="media-crop"
            :disabled="cropBusy"
            :aria-label="`Crop ${shortName(url)}`"
            @click="croppingUrl = url"
          >Crop</button>
          <button type="button" class="media-remove" :aria-label="`Remove ${shortName(url)}`" @click="removeAt(index)"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg></button>
        </li>
      </ul>
      <ImageCropper
        v-if="croppingUrl"
        :src="croppingUrl"
        :ratios="cropRatios"
        title="Crop this hero image"
        :busy="cropBusy"
        :cancellable="cropWaiting"
        :error="cropError"
        @apply="applyCrop"
        @cancel="cancelCrop"
      />
      <!-- Only while NOTHING is stored. `hero_media_images()` returns section.images whenever it has any,
           so one uploaded picture already replaces this whole list -- showing the AUTO rows beside it said
           they were still in play and they were not. -->
      <template v-if="!croppingUrl && !items.length && derived.length">
        <ul class="media-list is-derived">
          <li v-for="(item, index) in derived" :key="`auto-${index}`" class="media-list-item is-derived">
            <span class="media-drag is-placeholder" aria-hidden="true"></span>
            <span class="media-thumb" :class="{ 'is-empty': !item.url }">
              <img v-if="item.url" :src="item.url" alt="" loading="lazy" />
              <span v-else class="media-empty-glyph" title="No image — the page renders a placeholder">▢</span>
            </span>
            <span class="media-meta">
              <span class="media-kind is-auto">AUTO</span>
              <span class="media-name" :title="item.label">{{ item.label }}{{ item.url ? "" : " — no image" }}</span>
            </span>
          </li>
        </ul>
        <p class="media-list-empty">{{ derivedNote }}</p>
        <!-- Takes ownership of the derived list. Until the images are STORED there is no order to change
             and nothing to drag, which is why the AUTO rows carry a placeholder where the handle goes. -->
        <button
          v-if="derivedUrls.length > 1"
          type="button"
          class="secondary-action compact"
          @click="adoptDerived"
        >Use these images (lets you reorder)</button>
      </template>
      <p v-if="!croppingUrl && !items.length && !derived.length" class="media-list-empty">{{ emptyText }}</p>

      <div class="media-actions">
        <input ref="imageInput" type="file" accept="image/*" hidden @change="pickImage" />
        <button type="button" class="secondary-action compact" :disabled="Boolean(busy)" @click="imageInput?.click()">
          <svg class="mlf-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="17 8 12 3 7 8"></polyline><line x1="12" y1="3" x2="12" y2="15"></line></svg><span>{{ busy === "image" ? "Uploading…" : "Upload Image" }}</span>
        </button>

        <!-- Must match VIDEO_UPLOAD_TYPES in api/uploads.js. It offered video/quicktime, which uploadVideo
             then refused -- the picker let a tenant choose a .mov and the upload told them off for it. -->
        <input v-if="allowVideoUpload" ref="videoInput" type="file" accept="video/mp4,video/webm" hidden @change="pickVideo" />
        <button v-if="allowVideoUpload" type="button" class="secondary-action compact" :disabled="Boolean(busy)" @click="videoInput?.click()">
          <svg class="mlf-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="17 8 12 3 7 8"></polyline><line x1="12" y1="3" x2="12" y2="15"></line></svg><span>{{ busy === "video" ? "Uploading…" : "Upload Video" }}</span>
        </button>

        <button v-if="importVideo" type="button" class="secondary-action compact" :disabled="Boolean(busy)" @click="openImportEntry">
          <svg class="mlf-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"></path><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"></path></svg><span>{{ busy === "import" ? "Importing…" : "Video from a Link" }}</span>
        </button>

        <button v-if="allowVideoUrl" type="button" class="secondary-action compact" :disabled="Boolean(busy)" @click="openUrlEntry">
          <svg class="mlf-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg><span>YouTube / Vimeo</span>
        </button>

        <!-- Opt-in per field. The hero wants a striking image; a product gallery wants the product. -->
        <button v-if="allowAiImage" type="button" class="secondary-action compact" :disabled="Boolean(busy)" @click="aiPickerOpen = true">
          <svg class="mlf-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1"></path><circle cx="12" cy="12" r="3"></circle></svg><span>Generate AI Image</span>
        </button>
      </div>

      <AiImagePicker v-if="aiPickerOpen" @close="aiPickerOpen = false" @picked="useGenerated" />

      <div v-if="urlEntryOpen" class="media-url-entry">
        <input
          ref="urlInput"
          v-model.trim="urlDraft"
          type="url"
          placeholder="https://youtube.com/watch?v=… or vimeo.com/…"
          @keyup.enter="commitUrl"
          @keyup.esc="closeUrlEntry"
        />
        <button type="button" class="primary-action compact" @click="commitUrl">Add</button>
        <button type="button" class="secondary-action compact" @click="closeUrlEntry">Cancel</button>
      </div>

      <!-- Copies the FILE into Junior Bay's storage, unlike "YouTube / Vimeo" above, which embeds a player. -->
      <div v-if="importEntryOpen" class="media-import-entry">
        <input
          ref="importInput"
          v-model.trim="importUrl"
          type="url"
          placeholder="Direct link to an .mp4 or .webm file"
          :disabled="busy === 'import'"
          @keyup.enter="commitImport"
          @keyup.esc="importEntryOpen = false"
        />
        <label class="media-import-rights">
          <input v-model="importRights" type="checkbox" :disabled="busy === 'import'" />
          <span>I own this video or have permission to use it.</span>
        </label>
        <small>For a YouTube or Vimeo video, use “YouTube / Vimeo” instead: it plays the video without copying it.</small>
        <div class="media-actions">
          <button type="button" class="primary-action compact" :disabled="!importUrl || !importRights || busy === 'import'" @click="commitImport">
            {{ busy === "import" ? "Importing…" : "Import" }}
          </button>
          <button type="button" class="secondary-action compact" :disabled="busy === 'import'" @click="importEntryOpen = false">Cancel</button>
        </div>
      </div>

      <input ref="posterInput" type="file" accept="image/*" hidden @change="posterPicked" />
      <small v-if="error" class="builder-upload-error">{{ error }}</small>
    </div>

    <div v-if="suggestions.length" class="media-suggestions">
      <button
        v-for="image in suggestions"
        :key="image"
        type="button"
        class="builder-media-thumb"
        :class="{ selected: items.includes(image) }"
        :title="items.includes(image) ? 'Remove from list' : 'Add to list'"
        @click="toggle(image)"
      >
        <img :src="image" alt="" loading="lazy" />
      </button>
    </div>
  </div>
</template>

<script setup>
// Reusable ordered media list (images + videos) for builder fields — the stripe-cart "HERO MEDIA" pattern.
// Deliberately presentational: it owns NO upload transport and NO business rules. The parent passes an
// `upload` function and receives a plain string[] of URLs, so the stored shape (and therefore the renderer
// and Page schema) is unchanged — a hero_media section still stores `images: [url, ...]`.
//
// Media KIND is derived from the URL extension, never stored — mirroring the server's is_video_url()
// in runtime/html.py. Keep VIDEO_EXTENSIONS below in sync with that list.
import { computed, nextTick, onBeforeUnmount, ref } from "vue";
import AiImagePicker from "./AiImagePicker.vue";
import ImageCropper from "./ImageCropper.vue";
import { cropBox, cropImage } from "../../api/uploads";
import { createCropAttempt, isCancelled } from "../../composables/imageReadiness";
import { useToastsStore } from "../../stores/toasts";

const VIDEO_EXTENSIONS = [".mp4", ".webm", ".mov", ".m4v", ".ogv"];

const props = defineProps({
  modelValue: { type: Array, default: () => [] },
  hint: { type: String, default: "" },
  emptyText: { type: String, default: "No media yet — upload an image or add a video." },
  // Quick-pick thumbnails (e.g. the offer's product images) the tenant can toggle in/out of the list.
  suggestions: { type: Array, default: () => [] },
  // What the page will render when the list is EMPTY — the renderer falls back to the offer's own media
  // (runtime/html.py hero_media_images). Shown read-only as AUTO rows so the field never claims "no media"
  // while the carousel is actually showing slides. Shape: [{ url, label }]; a blank url renders as the
  // page's own "no image" placeholder.
  derived: { type: Array, default: () => [] },
  derivedNote: { type: String, default: "Auto — from your offer. Upload or add media to override." },
  /**
   * Per-image crop, for the ones this field UPLOADED. A hero image is an ASSET -- it also feeds og:image
   * and Product JSON-LD, which are URLs no stylesheet can reach -- so the crop is baked and the listed URL
   * becomes the cropped one. AUTO rows are not croppable here: they belong to the product, and cropping
   * them there means every surface inherits it (plans/IMAGE_CROPPER.md).
   */
  cropRatios: { type: [Number, Array, String], default: null },
  // url -> asset id, for images this field uploaded. Without an id there is no original to crop from.
  assets: { type: Object, default: () => ({}) },
  // embed url -> poster image url. YouTube has a deterministic thumbnail; Vimeo has none without an
  // oEmbed lookup, so a tenant can supply one. An uploaded poster wins for either.
  posters: { type: Object, default: () => ({}) },
  // async (file) => url. Required for the Upload Image action.
  upload: { type: Function, default: null },
  // async (file) => url. Video file upload works (image-processing handles it, verified 2026-08-30).
  uploadVideo: { type: Function, default: null },
  allowVideoUrl: { type: Boolean, default: true },
  allowVideoUpload: { type: Boolean, default: false },
  // (url) => Promise<cdnUrl>. When given, offers "Video from a Link" (copy a video file in by its link).
  importVideo: { type: Function, default: null },
  // OFF by default. The hero is the field that wants a generated image -- the product shots belong to
  // the product, and offering to invent one beside them would invite replacing a photograph of a real
  // thing with a picture of a thing that does not exist.
  allowAiImage: { type: Boolean, default: false },
});
const emit = defineEmits(["update:modelValue", "crop-applied", "poster-set"]);

/**
 * A generated image enters the list exactly like an uploaded one.
 *
 * It CAN, because the image service stores through the same image-processing pipeline as a manual
 * upload: the URL that comes back is the same shape, with the same variants, on the same CDN. There is
 * no second media type and the renderer needs no special case.
 */
function useGenerated({ url }) {
  aiPickerOpen.value = false;
  if (!url || items.value.includes(url)) return;
  emit("update:modelValue", [...items.value, url]);
}

const aiPickerOpen = ref(false);
const imageInput = ref(null);
const videoInput = ref(null);
const urlInput = ref(null);
const busy = ref("");
const error = ref("");
const dragFrom = ref(null);
const urlEntryOpen = ref(false);
const importEntryOpen = ref(false);
const importUrl = ref("");
const importRights = ref(false);
const importInput = ref(null);
const urlDraft = ref("");

const items = computed(() => (Array.isArray(props.modelValue) ? props.modelValue : []));

function isVideo(url) {
  const clean = String(url || "").split("?")[0].toLowerCase();
  return VIDEO_EXTENSIONS.some((ext) => clean.endsWith(ext));
}

function shortName(url) {
  const clean = String(url || "").split("?")[0];
  const tail = clean.slice(clean.lastIndexOf("/") + 1) || clean;
  return tail.length > 42 ? `${tail.slice(0, 39)}…` : tail;
}

function commit(next) {
  emit("update:modelValue", next);
}

function append(url) {
  const value = String(url || "").trim();
  if (!value || items.value.includes(value)) return;
  commit([...items.value, value]);
}

const croppingUrl = ref("");
const cropBusy = ref(false);
// Busy, but the crop has not been asked for: the image is still being checked for readiness, and Cancel
// still works (composables/imageReadiness.js).
const cropWaiting = ref(false);
// Said IN the cropper, which is what the tenant is looking at, and as a toast above it.
const cropError = ref("");
const toasts = useToastsStore();
const cropAttempt = createCropAttempt({
  crop: cropImage,
  onPhase: (phase) => { cropBusy.value = Boolean(phase); cropWaiting.value = phase === "waiting"; },
});
function cancelCrop() {
  if (!cropAttempt.cancel()) return;      // the crop has been asked for and cannot be called back
  cropError.value = "";
  croppingUrl.value = "";
}
// Gone while a crop was still waiting for its image: that crop is never asked for.
onBeforeUnmount(() => cropAttempt.cancel());

// Baked, not clipped: this URL travels into og:image and JSON-LD, which CSS cannot reach. The service
// always crops the ORIGINAL it holds by id, so re-cropping never compounds the previous crop.
async function applyCrop(rect) {
  const oldUrl = croppingUrl.value;
  const id = props.assets[oldUrl];
  cropError.value = "";
  try {
    const url = await cropAttempt.run(id, rect, cropBox(rect.ar));
    if (!url) return;                       // a second press while the first is in hand
    emit("update:modelValue", items.value.map((item) => (item === oldUrl ? url : item)));
    emit("crop-applied", { oldUrl, url, imageId: id, rect });
    croppingUrl.value = "";
  } catch (err) {
    if (isCancelled(err)) return;           // the tenant cancelled; nothing to say
    // The ref is `error`; naming the catch parameter the same would shadow it and the message would be
    // assigned to the exception instead of the component's state. The cropper stays open with its framing.
    cropError.value = err?.message || "The crop could not be applied.";
    error.value = cropError.value;
    toasts.push({ severity: "error", title: "The crop was not applied", message: cropError.value });
  }
}

// The AUTO rows as a plain URL list, blanks dropped: an item with no image occupies a slide on the page
// (the renderer draws a placeholder) but there is no URL to store for it.
const derivedUrls = computed(() => props.derived.map((item) => item?.url || "").filter(Boolean));

function adoptDerived() {
  if (!derivedUrls.value.length) return;
  commit(derivedUrls.value);
}

function removeAt(index) {
  commit(items.value.filter((_, i) => i !== index));
}

function toggle(url) {
  if (items.value.includes(url)) commit(items.value.filter((item) => item !== url));
  else append(url);
}

function dropOn(index) {
  const from = dragFrom.value;
  dragFrom.value = null;
  if (from === null || from === index) return;
  const next = [...items.value];
  next.splice(index, 0, next.splice(from, 1)[0]);
  commit(next);
}

async function runUpload(file, kind, uploader) {
  if (!file || !uploader) return;
  error.value = "";
  busy.value = kind;
  try {
    append(await uploader(file));
  } catch (err) {
    error.value = err?.message || `${kind === "video" ? "Video" : "Image"} upload failed.`;
  } finally {
    busy.value = "";
  }
}

async function pickImage(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  await runUpload(file, "image", props.upload);
}

async function pickVideo(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  await runUpload(file, "video", props.uploadVideo || props.upload);
}

async function openImportEntry() {
  importEntryOpen.value = true;
  importUrl.value = "";
  importRights.value = false;
  await nextTick();
  importInput.value?.focus();
}

async function commitImport() {
  if (!importUrl.value || !importRights.value || busy.value) return;
  error.value = "";
  busy.value = "import";
  try {
    append(await props.importVideo(importUrl.value));
    importEntryOpen.value = false;
  } catch (err) {
    error.value = err?.message || "The video couldn't be imported.";
  } finally {
    busy.value = "";
  }
}

async function openUrlEntry() {
  urlEntryOpen.value = true;
  await nextTick();
  urlInput.value?.focus();
}

function closeUrlEntry() {
  urlEntryOpen.value = false;
  urlDraft.value = "";
}

// Only a recognised YouTube or Vimeo link. The field used to accept anything, so pasting the obvious
// thing -- a YouTube link -- was stored and then rendered as a BROKEN IMAGE on the published page. Refusing
// it here is the difference between a message the tenant can act on and a page they discover is broken.
const VIDEO_LINK = /^(?:https?:\/\/)?(?:www\.|m\.)?(?:youtube\.com\/(?:watch\?.*v=|embed\/|shorts\/|live\/|v\/)|youtu\.be\/|(?:www\.)?vimeo\.com\/|player\.vimeo\.com\/video\/)/i;

// The row label should say what the entry IS, so a tenant can tell a hosted file from a linked one at a
// glance -- they behave differently (one is served by us, the other by the provider on click).
const posterBusy = ref(false);
const posterInput = ref(null);
let posterFor = "";

function isEmbed(url) {
  return VIDEO_LINK.test(String(url || ""));
}

// YouTube's thumbnail is deterministic, so it needs no upload and no API call. Vimeo's is not, which is
// exactly the gap the manual poster fills. Mirrors domain/video_embeds.py -- the id character class is
// kept identical so the two cannot disagree about what a valid id looks like.
function youtubeId(url) {
  const text = String(url || "");
  const match = text.match(/(?:youtu\.be\/|[?&]v=|\/embed\/|\/shorts\/|\/live\/|\/v\/)([A-Za-z0-9_-]{6,20})/);
  return match ? match[1] : "";
}

function thumbFor(url) {
  if (props.posters[url]) return props.posters[url];
  if (isEmbed(url)) {
    const id = youtubeId(url);
    return id ? `https://i.ytimg.com/vi/${id}/hqdefault.jpg` : "";
  }
  return isVideo(url) ? "" : url;
}

async function pickPoster(url) {
  posterFor = url;
  await nextTick();
  posterInput.value?.click();
}

async function posterPicked(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (!file || !posterFor) return;
  error.value = "";
  posterBusy.value = true;
  try {
    const result = await props.upload(file);
    const posterUrl = typeof result === "string" ? result : result?.url;
    emit("poster-set", { url: posterFor, poster: posterUrl });
  } catch (err) {
    error.value = err?.message || "Poster upload failed.";
  } finally {
    posterBusy.value = false;
    posterFor = "";
  }
}

function mediaKind(url) {
  if (VIDEO_LINK.test(String(url || ""))) return /vimeo/i.test(url) ? "VIMEO" : "YOUTUBE";
  return isVideo(url) ? "VIDEO" : "IMAGE";
}

function commitUrl() {
  const value = (urlDraft.value || "").trim();
  if (!value) return closeUrlEntry();
  if (!VIDEO_LINK.test(value)) {
    error.value = "Paste a YouTube or Vimeo link. To use your own video file, choose Upload Video.";
    return;
  }
  error.value = "";
  append(value);
  closeUrlEntry();
}
</script>

<style scoped>
.media-list-hint { margin: 0 0 0.8rem; color: var(--muted); font-size: var(--text-hint); }
.media-list-card { border: 1px solid var(--line); border-radius: var(--radius-md); padding: 1rem; display: grid; gap: 1rem; }
.media-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.6rem; }
.media-list-item {
  display: grid;
  grid-template-columns: auto auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 1rem;
  padding: 0.6rem;
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  background: var(--panel);
  cursor: grab;
}
.media-drag { color: var(--text-muted); cursor: grab; }
.media-thumb { width: 4rem; height: 4rem; border-radius: var(--radius-md); overflow: hidden; border: 1px solid var(--line); display: grid; place-items: center; background: #f3f4f6; }
.media-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
.media-thumb.is-video { background: #111827; color: #fff; font-size: 1.4rem; }
.media-meta { display: grid; min-width: 0; }
.media-kind { font-size: var(--text-micro); font-weight: var(--weight-bold); letter-spacing: 0.06em; color: var(--accent); }
.media-name { font-size: var(--text-hint); color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.media-remove { border: 0; background: transparent; color: var(--text-muted); cursor: pointer; padding: 0.4rem; }
.media-remove:hover { color: #dc2626; }
.media-list-empty { margin: 0; color: var(--text-muted); font-size: var(--text-hint); }
.media-list-item.is-derived { cursor: default; border-style: dashed; background: transparent; }
.media-drag.is-placeholder { width: 1.2rem; }
.media-kind.is-auto { color: var(--text-muted); }
.media-thumb.is-empty { background: #f3f4f6; color: var(--text-muted); }
.media-empty-glyph { font-size: 1.6rem; }
.media-actions { display: flex; flex-wrap: wrap; gap: 0.8rem; }
.media-actions button { display: inline-flex; align-items: center; gap: 0.6rem; }
.mlf-icon { flex: 0 0 auto; }
.media-drag { display: inline-flex; }
.media-play { display: inline-flex; }
.media-remove { display: inline-flex; align-items: center; }
.media-url-entry { display: flex; gap: 0.8rem; align-items: center; }
.media-url-entry input { flex: 1; min-width: 0; }
.media-suggestions { display: flex; flex-wrap: wrap; gap: 0.8rem; margin-top: 1rem; }
.media-import-entry { display: grid; gap: .5rem; margin-top: .5rem; }
.media-import-rights { display: flex; align-items: center; gap: .5rem; }
</style>
