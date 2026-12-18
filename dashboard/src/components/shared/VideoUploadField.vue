<template>
  <label class="offer-field">
    <span>The recording</span>
    <input ref="videoInput" type="file" accept="video/mp4,video/webm" hidden @change="pickVideo" />
    <div class="event-upload-row" :data-status="status">
      <button class="secondary-action" type="button" :disabled="uploading" @click="videoInput?.click()">
        {{ uploading ? uploadLabel : (modelValue ? "Replace recording" : "Upload a recording") }}
      </button>
      <button v-if="!uploading" class="secondary-action" type="button" @click.prevent="openImport">
        From a link
      </button>
      <button v-if="modelValue && !uploading" class="danger-action compact" type="button"
              @click="emit('update:modelValue', '')">Remove</button>
    </div>
    <p v-if="videoError" class="keys-status-banner error">{{ videoError }}</p>
    <video v-else-if="modelValue" class="event-recording-preview" :src="modelValue" controls preload="metadata"></video>
    <small>
      MP4 plays everywhere; WebM will not play on older iPhones. The recording is not converted, so
      whatever you upload is what every attendee has to play. It starts at the scheduled time and
      follows the clock — someone arriving late joins part-way in, exactly as they would a live session.
    </small>
  </label>
  <div v-if="importOpen" class="event-import">
    <input v-model.trim="importUrl" type="url" placeholder="Direct link to an .mp4 or .webm file" :disabled="uploading" />
    <label class="event-import-rights">
      <input v-model="importRights" type="checkbox" :disabled="uploading" />
      <span>I own this recording or have permission to use it.</span>
    </label>
    <div class="event-upload-row">
      <button class="primary-action" type="button" :disabled="!importUrl || !importRights || uploading" @click="importRecording">
        {{ uploading ? "Importing…" : "Import" }}
      </button>
      <button class="secondary-action" type="button" :disabled="uploading" @click="importOpen = false">Cancel</button>
    </div>
  </div>
</template>

<script setup>
/**
 * A recording: uploaded, or copied in from a direct link to the file (plans/WEBINAR_SALES.md §8.4).
 * `v-model` is the recording's address. Used by the Events editor and the Webinar Builder.
 *
 * Where it stands is one of five things, and the host is told each time it changes (§15.3-1):
 * `empty`, `uploading`, `processing`, `ready`, `failed`. A host that must wait for the recording waits
 * for `ready`; one that only needs to know work is in flight listens to `uploading`.
 *
 * Two root nodes on purpose: the field and its import panel are each a direct child of the host's grid.
 */
import { computed, ref, watch } from "vue";
import { importVideoFromUrl, uploadVideo } from "../../api/uploads";

const props = defineProps({
  modelValue: { type: String, default: "" },
  // The image service's folder for it (docs/EXTERNAL_SERVICES.md).
  basePrefix: { type: String, default: "events" },
});
const emit = defineEmits(["update:modelValue", "uploading", "status"]);

const videoInput = ref(null);
const videoError = ref("");
const uploading = ref(false);
const phase = ref("");
const uploadLabel = ref("Uploading…");
const importOpen = ref(false);
const importUrl = ref("");
const importRights = ref(false);

const status = computed(() => {
  if (uploading.value) return phase.value === "processing" ? "processing" : "uploading";
  if (videoError.value) return "failed";
  return props.modelValue ? "ready" : "empty";
});
watch(uploading, (value) => emit("uploading", value));
watch(status, (value) => emit("status", value), { immediate: true });

// The recording, copied in from a direct link to the file. The image service streams it and refuses video
// pages, private addresses, other formats and oversize files with a message shown here as written.
function openImport() {
  importOpen.value = true;
  importUrl.value = "";
  importRights.value = false;
}

async function importRecording() {
  if (!importUrl.value || !importRights.value || uploading.value) return;
  videoError.value = "";
  phase.value = "";
  uploading.value = true;
  uploadLabel.value = "Importing…";
  try {
    emit("update:modelValue", await importVideoFromUrl(importUrl.value, { basePrefix: props.basePrefix }));
    importOpen.value = false;
  } catch (err) {
    videoError.value = err?.message || "That video could not be imported.";
  } finally {
    uploading.value = false;
  }
}

// The recording. uploadVideo owns the format gate and the size ceiling -- the ceiling is a parameter on
// the image-processing stack, never a number copied into this repo (docs/EXTERNAL_SERVICES.md).
async function pickVideo(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (!file) return;
  videoError.value = "";
  phase.value = "";
  uploading.value = true;
  uploadLabel.value = "Uploading…";
  try {
    emit("update:modelValue", await uploadVideo(file, {
      basePrefix: props.basePrefix,
      onProgress: ({ phase: step, percent }) => {
        phase.value = step || "";
        uploadLabel.value = step === "processing" ? "Processing…" : `Uploading ${Math.round(percent || 0)}%`;
      },
    }));
  } catch (err) {
    videoError.value = err?.message || "That video could not be uploaded.";
  } finally {
    uploading.value = false;
  }
}
</script>

<style scoped>
.event-import { display: grid; gap: .5rem; margin: .25rem 0 1rem; }
.event-import-rights { display: flex; align-items: center; gap: .5rem; }
.event-upload-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.8rem;
}
</style>
