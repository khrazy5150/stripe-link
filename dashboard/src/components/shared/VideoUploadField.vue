<template>
  <div class="offer-field recording-card" :data-status="status">
    <span>The recording</span>
    <input ref="videoInput" type="file" accept="video/mp4,video/webm" hidden @change="pickVideo" />

    <template v-if="rec.source">
      <div class="recording-head">
        <div class="recording-file">
          <strong>{{ rec.name || "Recording" }}</strong>
          <small v-if="rec.bytes">{{ sizeWords(rec.bytes) }}</small>
        </div>
        <span class="recording-badge" :class="`is-${status}`">{{ STATUS_WORDS[status] }}</span>
      </div>

      <!-- The player is given the address only once the image service has said the file is THERE
           (`complete`). `:key` re-creates it for "Try again": a <video> that failed does not ask twice. -->
      <video v-if="playerUrl" :key="attempt" class="event-recording-preview" :src="playerUrl" controls preload="metadata"
             @loadedmetadata="onMetadata" @canplay="onCanPlay" @error="onMediaError"></video>

      <ul class="recording-rows">
        <li v-for="row in rows" :key="row.key" :class="`is-${row.state}`">
          <span class="recording-mark" aria-hidden="true">{{ MARKS[row.state] }}</span>
          <span>{{ row.label }}<small v-if="row.note"> {{ row.note }}</small></span>
        </li>
      </ul>
      <small v-if="status === 'ready'" class="recording-caveat">
        "Ready to play" means this browser can start playing it. The whole recording has not been played through.
      </small>
      <small v-if="status === 'processing'" class="recording-caveat">
        The upload is finished. You can set the schedule below while the recording is processed.
      </small>

      <div v-if="retry" class="recording-retry">
        <span>{{ rec.error || "The recording did not load." }}</span>
        <button class="secondary-action compact" type="button" :disabled="busy" @click="tryAgain">
          {{ retry === "status" ? "Check again" : "Try again" }}
        </button>
        <small>Nothing is uploaded again.</small>
      </div>
    </template>
    <p v-if="notice" class="keys-status-banner error">{{ notice }}</p>

    <!-- THE LENGTH (§25.13). Read from the recording when the browser can; typed when it cannot. -->
    <div v-if="form" class="recording-length">
      <template v-if="detected">
        <span>Recording duration</span>
        <strong>{{ clockTime(form.duration_seconds) }}</strong>
        <small>Automatically detected from the recording.</small>
      </template>
      <template v-else>
        <fieldset class="recording-entry">
          <legend>Recording length</legend>
          <label><input v-model="entry.hours" type="number" min="0" max="23" inputmode="numeric" @input="typeLength" /> hours</label>
          <label><input v-model="entry.minutes" type="number" min="0" max="59" inputmode="numeric" @input="typeLength" /> minutes</label>
          <label><input v-model="entry.seconds" type="number" min="0" max="59" inputmode="numeric" @input="typeLength" /> seconds</label>
        </fieldset>
        <small v-if="lengthUnreadable">
          The length could not be read from this recording, so enter it exactly. A session ends when this runs out.
        </small>
        <div v-else-if="offered" class="recording-retry">
          <span>The recording is {{ clockTime(rec.seconds) }} long.</span>
          <button class="secondary-action compact" type="button" @click="useDetected">Use this length</button>
        </div>
      </template>
    </div>

    <div class="event-upload-row">
      <button class="secondary-action" type="button" :disabled="busy" @click="videoInput?.click()">
        {{ modelValue || rec.source ? "Replace recording" : "Upload a recording" }}
      </button>
      <button v-if="!busy" class="secondary-action" type="button" @click.prevent="openImport">
        From a link
      </button>
      <button v-if="modelValue && !busy" class="danger-action compact" type="button" @click="remove">Remove</button>
    </div>
    <small>
      MP4 plays everywhere; WebM will not play on older iPhones. The recording is not converted, so
      whatever you upload is what every attendee has to play. It starts at the scheduled time and
      follows the clock — someone arriving late joins part-way in, exactly as they would a live session.
    </small>
  </div>
  <div v-if="importOpen" class="event-import">
    <input v-model.trim="importUrl" type="url" placeholder="Direct link to an .mp4 or .webm file" :disabled="busy" />
    <label class="event-import-rights">
      <input v-model="importRights" type="checkbox" :disabled="busy" />
      <span>I own this recording or have permission to use it.</span>
    </label>
    <div class="event-upload-row">
      <button class="primary-action" type="button" :disabled="!importUrl || !importRights || busy" @click="importRecording">
        {{ busy ? "Importing…" : "Import" }}
      </button>
      <button class="secondary-action" type="button" :disabled="busy" @click="importOpen = false">Cancel</button>
    </div>
  </div>
</template>

<script setup>
/**
 * A recording: uploaded, or copied in from a direct link to the file (plans/WEBINAR_SALES.md §8.4, §25.13).
 * `v-model` is the recording's address. Used by the Events editor and the Webinar Builder, so what is
 * corrected here is corrected in both.
 *
 * Everything this decides is composables/recording.js (run by tests in plain node): what the image
 * service's status means, the four lines of the card, what can be retried, the length. This file wires
 * that to the upload client and to a <video>.
 *
 * `form`, when given, is the event form (as ScheduleEditor takes it): the field then also owns the
 * recording's LENGTH on it -- `duration_seconds`, `duration_minutes`, `duration_detected_from`.
 *
 * The host is told where the recording stands (`status`): `empty`, `uploading`, `processing`,
 * `checking`, `ready` or `failed`; and whether work is in flight that leaving would lose (`uploading`).
 *
 * Two root nodes on purpose: the field and its import panel are each a direct child of the host's grid.
 */
import { computed, reactive, ref, watch } from "vue";
import { importVideoFromUrl, uploadVideo, waitForVideo } from "../../api/uploads";
import {
  applyDetectedLength, clockTime, detectedSeconds, dropStaleLength, forgetEnteredLength, formSeconds, hasDetectedLength,
  lengthParts, mediaErrorText, newRecording, recordingRows, recordingStatus, retryKind, setTypedLength,
} from "../../composables/recording";

const props = defineProps({
  modelValue: { type: String, default: "" },
  // The image service's folder for it (docs/EXTERNAL_SERVICES.md).
  basePrefix: { type: String, default: "events" },
  // The event form, when this field should also keep the recording's length on it.
  form: { type: Object, default: null },
});
const emit = defineEmits(["update:modelValue", "uploading", "status"]);

const STATUS_WORDS = { empty: "", uploading: "Uploading", processing: "Processing", checking: "Checking",
                       ready: "Ready", failed: "Needs attention" };
const MARKS = { done: "✓", working: "…", failed: "✕", waiting: "○" };

const videoInput = ref(null);
const rec = reactive(newRecording(props.modelValue));
const attempt = ref(0);
const notice = ref("");
const importOpen = ref(false);
const importUrl = ref("");
const importRights = ref(false);

const rows = computed(() => recordingRows(rec));
const status = computed(() => recordingStatus(rec));
const retry = computed(() => retryKind(rec));
const busy = computed(() => rec.upload === "working" || rec.processing === "working");
// Never an address the service has not said is complete.
const playerUrl = computed(() => (rec.processing === "done" ? rec.url : ""));
const detected = computed(() => hasDetectedLength(props.form));
// The recording is THERE and still does not say how long it is. (One whose address does not answer is
// a different problem, said by the card above, and typing a length is not its fix.)
const lengthUnreadable = computed(() => Boolean(rec.url) && rec.access !== "failed" && (
  (rec.media === "failed" && rec.access !== "checking")
  || ((rec.media === "metadata" || rec.media === "ready") && !rec.seconds)));
// A recording that was already on the event: its length is offered, never applied unasked. Changing
// the length of a webinar people are booked on is the tenant's decision, and the save asks them again.
const offered = computed(() => rec.source === "stored" && rec.seconds > 0 && !detected.value);

watch(busy, (value) => emit("uploading", value));
watch(status, (value) => emit("status", value), { immediate: true });

// The address changed from OUTSIDE (the host opened another event, or reset the form).
watch(() => props.modelValue, (value) => {
  if ((value || "") !== rec.url && !busy.value) show(value || "");
  // A length read from one recording never stays on another (composables/recording.js).
  if (props.form) dropStaleLength(props.form);
}, { flush: "post" });

function show(url, extra = {}) {
  Object.assign(rec, newRecording(url), extra);
  attempt.value += 1;
  if (url) checkAccess(url);
}
if (rec.url) checkAccess(rec.url);

// DOES THE ADDRESS ANSWER? Asked of the address itself, separately from the player: a HEAD, which
// downloads nothing. Our CDN answers a script; another site may not, and then this says nothing
// ("unknown") and the player having loaded it is the evidence instead.
async function checkAccess(url) {
  rec.access = "checking";
  let outcome = "unknown";
  let bytes = 0;
  try {
    const response = await fetch(url, { method: "HEAD", cache: "no-store" });
    outcome = response.ok ? "ok" : "failed";
    bytes = Number(response.headers.get("content-length")) || 0;
  } catch {
    outcome = "unknown";
  }
  if (rec.url !== url) return;
  rec.access = outcome;
  if (bytes && !rec.bytes) rec.bytes = bytes;
  if (!rec.name) rec.name = decodeURIComponent(url.split("?")[0].split("/").pop() || "");
}

function onMetadata(event) {
  rec.media = "metadata";
  rec.seconds = detectedSeconds(event.target.duration);
  // A recording put here just now IS the webinar's length. One that was already on the event is offered.
  if (props.form && rec.seconds && rec.source !== "stored") applyDetectedLength(props.form, { seconds: rec.seconds, url: rec.url });
}
function onCanPlay() {
  rec.media = "ready";
}
function onMediaError(event) {
  rec.media = "failed";
  rec.mediaError = mediaErrorText(event.target?.error?.code);
  rec.error = rec.mediaError;
}

function arrived(url, source) {
  rec.url = url;
  rec.upload = "done";
  rec.processing = "done";
  rec.media = "loading";
  rec.access = "";
  rec.error = "";
  rec.source = source;
  attempt.value += 1;
  if (props.form) forgetEnteredLength(props.form);      // entered for the recording this one replaces
  emit("update:modelValue", url);
  checkAccess(url);
}

// The recording. uploadVideo owns the format gate and the size ceiling -- the ceiling is a parameter on
// the image-processing stack, never a number copied into this repo (docs/EXTERNAL_SERVICES.md).
async function pickVideo(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (!file) return;
  notice.value = "";
  // The recording the event already has stays its recording until the new one is THERE.
  Object.assign(rec, newRecording(""), { source: "upload", upload: "working", name: file.name, bytes: file.size });
  try {
    const url = await uploadVideo(file, {
      basePrefix: props.basePrefix,
      onProgress: ({ phase, percent, id }) => {
        if (phase === "processing") Object.assign(rec, { upload: "done", processing: "working", uploadId: id || rec.uploadId });
        else rec.percent = Math.round(percent || 0);
      },
    });
    arrived(url, "upload");
  } catch (err) {
    failed(err, "That video could not be uploaded.");
  }
}

// What went wrong AFTER the bytes were uploaded can be tried again by id; anything before that cannot,
// and the card goes back to the recording the event already had.
function failed(err, fallback) {
  if (err?.uploadId && rec.upload === "done") {
    rec.uploadId = err.uploadId;
    rec.processing = err.code === "processing_timeout" ? "timeout" : "failed";
    rec.error = err.message;
    return;
  }
  show(props.modelValue || "");
  notice.value = err?.message || fallback;
}

async function tryAgain() {
  notice.value = "";
  if (retry.value === "status") {
    rec.processing = "working";
    rec.error = "";
    try {
      arrived(await waitForVideo(rec.uploadId), rec.source);
    } catch (err) {
      failed(err, "The recording is still not ready.");
    }
    return;
  }
  // The same address, asked again: by the access check and by a new player.
  rec.media = "loading";
  rec.error = "";
  rec.mediaError = "";
  attempt.value += 1;
  checkAccess(rec.url);
}

// The recording, copied in from a direct link to the file. The image service streams it and refuses video
// pages, private addresses, other formats and oversize files with a message shown here as written.
function openImport() {
  importOpen.value = true;
  importUrl.value = "";
  importRights.value = false;
}

async function importRecording() {
  if (!importUrl.value || !importRights.value || busy.value) return;
  notice.value = "";
  Object.assign(rec, newRecording(""), { source: "import", upload: "working", name: "Recording from a link" });
  try {
    const url = await importVideoFromUrl(importUrl.value, { basePrefix: props.basePrefix });
    rec.name = "";
    arrived(url, "import");
    importOpen.value = false;
  } catch (err) {
    show(props.modelValue || "");
    notice.value = err?.message || "That video could not be imported.";
  }
}

function remove() {
  notice.value = "";
  Object.assign(rec, newRecording(""));
  if (props.form) forgetEnteredLength(props.form);
  emit("update:modelValue", "");
}

// The three boxes are the tenant's own typing; the form holds their total. They are refilled only when
// the form's length changes from somewhere else (another event opened, a detected length taken back).
const entry = reactive({ hours: 0, minutes: 0, seconds: 0 });
let entered = -1;
watch(() => (props.form ? formSeconds(props.form) : 0), (total) => {
  if (total === entered) return;
  entered = total;
  Object.assign(entry, props.form ? lengthParts(props.form) : { hours: 0, minutes: 0, seconds: 0 });
}, { immediate: true });
function typeLength() {
  entered = setTypedLength(props.form, entry);
}
function useDetected() {
  applyDetectedLength(props.form, { seconds: rec.seconds, url: rec.url });
}

function sizeWords(bytes) {
  return bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(2)} GB` : `${Math.max(1, Math.round(bytes / 1024 ** 2))} MB`;
}
</script>

<style scoped>
/* 1rem is 10px in this dashboard. */
.event-import { display: grid; gap: .5rem; margin: .25rem 0 1rem; }
.event-import-rights { display: flex; align-items: center; gap: .5rem; }
.event-upload-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.8rem;
}
.recording-card { display: grid; gap: 1.2rem; }
.recording-head { display: flex; align-items: center; justify-content: space-between; gap: 1.2rem; }
.recording-file { display: grid; gap: .2rem; min-width: 0; }
.recording-file strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.recording-file small, .recording-caveat { color: var(--text-muted); font-size: var(--text-hint); }
.recording-badge { padding: .3rem 1rem; border-radius: 99rem; font-size: var(--text-hint); font-weight: 600;
  background: #eef2ff; color: #3730a3; white-space: nowrap; }
.recording-badge.is-ready { background: #dcfce7; color: #166534; }
.recording-badge.is-failed { background: #fef2f2; color: #991b1b; }
.recording-rows { display: grid; gap: .6rem; margin: 0; padding: 0; list-style: none; }
.recording-rows li { display: flex; align-items: baseline; gap: .8rem; }
.recording-rows small { margin-left: .6rem; color: var(--text-muted); font-size: var(--text-hint); }
.recording-mark { flex: 0 0 1.8rem; text-align: center; font-weight: 700; color: var(--text-muted); }
.recording-rows .is-done .recording-mark { color: #16a34a; }
.recording-rows .is-failed { color: #991b1b; }
.recording-rows .is-failed .recording-mark, .recording-rows .is-failed small { color: #991b1b; }
.recording-rows .is-waiting { color: var(--text-muted); }
.recording-retry { display: flex; flex-wrap: wrap; align-items: center; gap: 1rem; }
.recording-retry small { color: var(--text-muted); font-size: var(--text-hint); }
.recording-entry { display: flex; flex-wrap: wrap; gap: .8rem 1.6rem; margin: 0; padding: 0; border: 0; }
.recording-entry legend { padding: 0; margin-bottom: .6rem; }
.recording-entry label { display: inline-flex; align-items: center; gap: .6rem; }
.recording-entry input { width: 8rem; }
.recording-length { display: grid; gap: .4rem; padding-top: 1.2rem; border-top: 1px solid var(--border, #e5e7eb); }
.recording-length strong { font-size: 2rem; font-variant-numeric: tabular-nums; }
.recording-length small { color: var(--text-muted); font-size: var(--text-hint); }
</style>
