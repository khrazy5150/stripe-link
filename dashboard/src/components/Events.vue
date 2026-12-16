<template>
  <section class="page events-page">
    <header class="page-header">
      <div>
        <h1>Events</h1>
        <p>Live sessions people can register for</p>
      </div>
      <button v-if="!editing" class="primary-action" type="button" @click="startNew">+ Create Event</button>
      <button v-else class="secondary-action" type="button" @click="editing = null">‹ Back to List</button>
    </header>

    <p v-if="store.error" class="field-error">{{ store.error }}</p>

    <section v-if="!editing" class="dashboard-card">
      <header class="dashboard-card-header"><h2>Your events</h2></header>
      <div class="dashboard-card-body">
        <p v-if="store.loading" class="field-note">Loading…</p>
        <p v-else-if="!store.events.length" class="field-note">
          No events yet. An event is a live session — a webinar, a workshop — that visitors register for on a
          landing page.
        </p>
        <ul v-else class="event-list">
          <li v-for="item in store.events" :key="item.event_id" class="event-row">
            <div class="event-row-main">
              <strong>{{ item.title }}</strong>
              <span class="event-row-note">{{ occurrenceSummary(item) }}</span>
            </div>
            <button class="secondary-action compact" type="button" @click="startEdit(item)">Edit</button>
            <button class="danger-action compact" type="button" @click="remove(item)">Delete</button>
          </li>
        </ul>
      </div>
    </section>

    <section v-else class="dashboard-card">
      <header class="dashboard-card-header">
        <h2>{{ editing.event_id ? "Edit event" : "New event" }}</h2>
      </header>

      <div class="dashboard-card-body event-editor">
        <label class="offer-field">
          <span>Title <small>(what the page announces)</small></span>
          <input v-model.trim="editing.title" type="text" placeholder="e.g. How to sell AI tools" />
        </label>

        <label class="offer-field">
          <span>Description <small>(optional)</small></span>
          <textarea v-model.trim="editing.description" rows="2"></textarea>
        </label>

        <!-- AUTO IS FIRST AND IS THE DEFAULT (author, 2026-11-15). The two modes need different fields --
             a recording has no provider and no join link -- so the rest of this block follows the choice. -->
        <div class="offer-two-column">
          <label class="offer-field">
            <span>How it runs</span>
            <select v-model="editing.delivery">
              <option value="auto">Automated — play a recording on schedule</option>
              <option value="live">Live — you host it somewhere else</option>
            </select>
          </label>
          <label class="offer-field">
            <span>How long <small>(minutes, optional)</small></span>
            <input v-model.number="editing.duration_minutes" type="number" min="1" />
          </label>
        </div>

        <label class="offer-field">
          <span>Latest someone can still join <small>(minutes after the start)</small></span>
          <input v-model.number="editing.late_join_minutes" type="number" min="0" placeholder="0 — anyone, any time" />
          <small>
            Leave at 0 and anyone can join at any point, part-way through. Set it if your session builds to
            something: walking in just before the close means seeing the ask without the argument, and that
            is a first impression you cannot repair. Only you know where your content turns, so there is no
            default.
          </small>
        </label>

        <template v-if="editing.delivery !== 'live'">
          <label class="offer-field">
            <span>The recording</span>
            <input ref="videoInput" type="file" accept="video/mp4,video/webm" hidden @change="pickVideo" />
            <div class="event-upload-row">
              <button class="secondary-action" type="button" :disabled="uploading" @click="videoInput?.click()">
                {{ uploading ? uploadLabel : (editing.video_url ? "Replace recording" : "Upload a recording") }}
              </button>
              <button v-if="!uploading" class="secondary-action" type="button" @click.prevent="openImport">
                From a link
              </button>
              <button v-if="editing.video_url && !uploading" class="danger-action compact" type="button"
                      @click="editing.video_url = ''">Remove</button>
            </div>
            <p v-if="videoError" class="keys-status-banner error">{{ videoError }}</p>
            <video v-else-if="editing.video_url" class="event-recording-preview" :src="editing.video_url" controls preload="metadata"></video>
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
          <label class="offer-field">
            <span>Replay</span>
            <select v-model.number="editing.replay_days">
              <option :value="0">No replay — it can only be watched at its time</option>
              <option :value="1">Registrants can replay for 1 day afterwards</option>
              <option :value="2">Registrants can replay for 2 days afterwards</option>
              <option :value="3">Registrants can replay for 3 days afterwards</option>
              <option :value="7">Registrants can replay for 7 days afterwards</option>
              <option :value="30">Registrants can replay for 30 days afterwards</option>
            </select>
            <small>
              A replay opens from the link in each registrant's email once their session has ended, and they
              can skip around in it freely. Leave it off if showing up at the time is the point.
            </small>
          </label>

          <!-- WHAT THE ROOM SELLS (plans/WEBINAR_SALES.md P1). One offer, revealed part-way through the
               recording. Whether that offer CAN be sold from a room is decided by the server at save and
               its reason shown below as written; this form only checks what it can know: the timing. -->
          <label class="offer-field">
            <span>Offer shown while it plays</span>
            <select v-model="editing.room_offer.offer_id">
              <option value="">No offer</option>
              <option v-for="offer in roomOfferChoices" :key="offer.offer_id" :value="offer.offer_id">{{ offer.name }}</option>
            </select>
            <small v-if="store.offersError" class="field-error">{{ store.offersError }}</small>
            <small v-else>
              An offer selling one digital product at a one-time price. It appears beside the recording at the
              moment you choose, for people who registered, and stays for the replay.
            </small>
          </label>
          <template v-if="editing.room_offer.offer_id">
            <div class="offer-two-column">
              <label class="offer-field">
                <span>Show it after</span>
                <span class="event-reveal">
                  <input v-model.number="editing.room_offer.minutes" type="number" min="0" step="1" aria-label="Minutes" />
                  <span>min</span>
                  <input v-model.number="editing.room_offer.seconds" type="number" min="0" max="59" step="1" aria-label="Seconds" />
                  <span>sec</span>
                </span>
                <small v-if="revealProblem" class="field-error">{{ revealProblem }}</small>
                <small v-else>Counted from the start of the recording. 0 shows it from the first second.</small>
              </label>
              <label class="offer-field">
                <span>Button text</span>
                <input v-model.trim="editing.room_offer.button_label" type="text" maxlength="40" placeholder="Get it now" />
                <small>Optional.</small>
              </label>
            </div>
            <!-- THE CLOCK (P2). A number of minutes, counted from the moment the offer appears, during
                 which the room sells the product's flash sale price. Whether the product HAS such a price
                 is the server's to say at save; this form checks only that the time fits the recording. -->
            <label class="offer-field">
              <span>Limited-time price</span>
              <span class="event-reveal">
                <input v-model.number="editing.room_offer.flash_minutes" type="number" min="0" step="1" aria-label="Minutes at the limited-time price" />
                <span>min after it appears</span>
              </span>
              <small v-if="flashProblem" class="field-error">{{ flashProblem }}</small>
              <small v-else>
                0 for none. For that long the room sells the product's flash sale price and counts down;
                afterwards, and in the replay, it sells the standard price. The product needs a flash sale
                price lower than its standard price.
              </small>
            </label>
            <p class="event-terms-note">
              Each session keeps the offer and price it had shortly before it started. A change you make
              here or to the product applies to sessions that have not reached that point yet.
            </p>
          </template>
        </template>

        <template v-else>
          <div class="offer-two-column">
            <label class="offer-field">
              <span>Where it runs</span>
              <select v-model="editing.provider">
                <option value="zoom">Zoom</option>
                <option value="webinarjam">WebinarJam</option>
                <option value="meet">Google Meet</option>
                <option value="teams">Microsoft Teams</option>
                <option value="other">Somewhere else</option>
              </select>
            </label>
            <label class="offer-field">
              <span>Join link <small>(optional for now)</small></span>
              <input v-model.trim="editing.join_url" type="url" placeholder="https://zoom.us/j/…" />
            </label>
          </div>
          <p class="field-note">
            Registrants will be sent this link. You can add it later — the session can be scheduled before the
            meeting exists.
          </p>
        </template>

        <div class="composition-subhead">Sessions</div>
        <p class="field-note">
          One row per time you run it. Two rows is how you cover two time zones.
        </p>
        <div v-for="(row, index) in editing.occurrences" :key="row.occurrence_id" class="event-session">
          <div class="offer-two-column">
            <label class="offer-field">
              <span>Starts</span>
              <input :value="toLocal(row.starts_at)" type="datetime-local"
                     @input="row.starts_at = fromLocal($event.target.value)" />
            </label>
            <label class="offer-field">
              <span>Time zone <small>(how it is announced)</small></span>
              <select v-model="row.timezone">
                <option v-for="zone in timeZoneOptions(row.timezone)" :key="zone" :value="zone">{{ zone }}</option>
              </select>
            </label>
          </div>
          <div class="offer-two-column">
            <label class="offer-field">
              <span>Seats <small>(0 = no limit)</small></span>
              <input v-model.number="row.capacity" type="number" min="0" />
            </label>
            <label class="offer-field">
              <span>Status</span>
              <select v-model="row.status">
                <option value="scheduled">Scheduled</option>
                <option value="cancelled">Cancelled</option>
              </select>
            </label>
          </div>
          <div class="event-session-footer">
            <span class="field-note">
              {{ row.registered_count || 0 }} registered{{ row.capacity ? ` of ${row.capacity}` : "" }}.
              <template v-if="!row.starts_at">Pick a date, or this session is not offered.</template>
            </span>
            <button class="danger-action compact" type="button" @click="editing.occurrences.splice(index, 1)">
              Remove session
            </button>
          </div>
        </div>
        <button class="secondary-action compact event-add-session" type="button" @click="addOccurrence">
          + Add session
        </button>

        <p v-if="saveError" class="field-error">{{ saveError }}</p>
        <!-- The limited-time price has nothing behind it: two ways out, both one click. -->
        <p v-if="flashFix" class="event-flash-fix">
          <button type="button" class="secondary-action" @click="editFlashProduct">Edit the product's prices</button>
          <button type="button" class="secondary-action" @click="turnFlashOff">Turn off the limited-time price</button>
          <small>Editing the product leaves this form; what you changed here is not saved yet.</small>
        </p>
      </div>

      <footer class="builder-footer">
        <button class="secondary-action" type="button" @click="editing = null">Cancel</button>
        <button class="primary-action" type="button" :disabled="saving || !editing.title" @click="save">
          {{ saving ? "Saving…" : "Save Event" }}
        </button>
      </footer>
    </section>
  </section>
</template>

<script setup>
import { computed, inject, onMounted, ref } from "vue";
import { importVideoFromUrl, uploadVideo } from "../api/uploads";
import { useEventsStore } from "../stores/events";
import { useProfileStore } from "../stores/profile";
import { timeZoneOptions } from "../utils/timezones";

const store = useEventsStore();
const profileStore = useProfileStore();
const editing = ref(null);
const saving = ref(false);
const saveError = ref("");
// Set when the server refused the save because the product has no usable flash sale price: the product
// to edit, so the fix is a click away rather than a search through the Products screen.
const flashFix = ref(null);
const navigateTo = inject("navigateTo", null);
function editFlashProduct() {
  if (flashFix.value?.product_id) navigateTo?.("products", { edit: flashFix.value.product_id });
}
function turnFlashOff() {
  if (editing.value?.room_offer) editing.value.room_offer.flash_minutes = 0;
  flashFix.value = null;
  saveError.value = "";
}
const videoInput = ref(null);
const videoError = ref("");
const uploading = ref(false);
const uploadLabel = ref("Uploading…");
const importOpen = ref(false);
const importUrl = ref("");
const importRights = ref(false);

onMounted(() => store.ensureLoaded());

function localId(prefix) {
  const alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
  const cryptoApi = globalThis.crypto;
  const bytes = cryptoApi?.getRandomValues ? cryptoApi.getRandomValues(new Uint8Array(11)) : null;
  const suffix = Array.from({ length: 11 }, (_, i) =>
    alphabet[(bytes ? bytes[i] : Math.floor(Math.random() * 62)) % alphabet.length]).join("");
  return `${prefix}_${suffix}`;
}

function browserTimeZone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

// The store's own zone is the right first guess; each session can override it, because a business in
// Denver can run one sitting announced in EST and another in AEST.
function defaultZone() {
  return profileStore.business?.timezone || browserTimeZone();
}

function toLocal(secs) {
  if (!secs) return "";
  const d = new Date(secs * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
function fromLocal(value) {
  if (!value) return 0;
  const ms = new Date(value).getTime();
  return Number.isNaN(ms) ? 0 : Math.floor(ms / 1000);
}

function emptyOccurrence() {
  return { occurrence_id: localId("occ"), starts_at: 0, timezone: defaultZone(), capacity: 0,
           registered_count: 0, status: "scheduled" };
}

function startNew() {
  saveError.value = "";
  flashFix.value = null;
  editing.value = {
    schema_version: "1.0.0", document_type: "event", event_id: localId("ev"),
    title: "", description: "", delivery: "auto", provider: "zoom", join_url: "", video_url: "",
    duration_minutes: 60, late_join_minutes: 0, replay_days: 0,
    room_offer: roomOfferForm(null),
    occurrences: [emptyOccurrence()],
  };
  store.loadOffers();
}

// The stored room offer is {offer_id, appears_at_seconds, button_label}; the form holds the position as
// minutes and seconds because nobody thinks of "41 minutes in" as 2460.
function roomOfferForm(stored) {
  const at = Math.max(0, Math.round(Number(stored?.appears_at_seconds) || 0));
  return { offer_id: stored?.offer_id || "", minutes: Math.floor(at / 60), seconds: at % 60,
           button_label: stored?.button_label || "",
           flash_minutes: Math.max(0, Math.round(Number(stored?.flash_minutes) || 0)) };
}
function revealSeconds(form) {
  return Math.max(0, Math.round(Number(form?.minutes) || 0)) * 60 + Math.max(0, Math.round(Number(form?.seconds) || 0));
}

function startEdit(item) {
  saveError.value = "";
  flashFix.value = null;
  videoError.value = "";
  // A deep-ish copy so Cancel really cancels: editing the stored object would leave the list showing
  // changes that were never saved.
  // `delivery` is defaulted HERE as well as on the server, and to the same value, so an event saved
  // before the field existed opens on Automated rather than on an empty select.
  editing.value = {
    delivery: "auto", video_url: "", late_join_minutes: 0, replay_days: 0,
    ...item,
    room_offer: roomOfferForm(item.room_offer),
    occurrences: (item.occurrences || []).map((row) => ({ ...row })),
  };
  store.loadOffers();
}

// The saved offer stays selectable even when it is missing from this mode's list (archived since, or
// made in the other mode), so opening the editor never silently changes what the event points at.
const roomOfferChoices = computed(() => {
  const chosen = editing.value?.room_offer?.offer_id || "";
  const known = store.offers;
  return !chosen || known.some((offer) => offer.offer_id === chosen)
    ? known : [...known, { offer_id: chosen, name: `${chosen} (not in this mode's offers)` }];
});
// Mirrors webinar_sales.validate_room_offer: the offer has to appear before the recording ends.
const revealProblem = computed(() => {
  const form = editing.value?.room_offer;
  if (!form?.offer_id) return "";
  const length = (Number(editing.value.duration_minutes) || 0) * 60;
  return length && revealSeconds(form) >= length
    ? `The recording is ${editing.value.duration_minutes} minutes long, so the offer must appear before then.` : "";
});
// And the limited-time price has to end by the time the recording does: after that the room sells the
// standard price, so a clock still running then would promise time the buyer does not get.
const flashProblem = computed(() => {
  const form = editing.value?.room_offer;
  const minutes = Math.max(0, Math.round(Number(form?.flash_minutes) || 0));
  if (!form?.offer_id || !minutes) return "";
  const length = (Number(editing.value.duration_minutes) || 0) * 60;
  return length && revealSeconds(form) + minutes * 60 > length
    ? "The limited-time price must end before the recording does. Shorten it, or show the offer earlier." : "";
});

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
  uploading.value = true;
  uploadLabel.value = "Importing…";
  try {
    editing.value.video_url = await importVideoFromUrl(importUrl.value, { basePrefix: "events" });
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
  uploading.value = true;
  uploadLabel.value = "Uploading…";
  try {
    editing.value.video_url = await uploadVideo(file, {
      basePrefix: "events",
      onProgress: ({ phase, percent }) => {
        uploadLabel.value = phase === "processing" ? "Processing…" : `Uploading ${Math.round(percent || 0)}%`;
      },
    });
  } catch (err) {
    videoError.value = err?.message || "That video could not be uploaded.";
  } finally {
    uploading.value = false;
  }
}

function addOccurrence() {
  editing.value.occurrences.push(emptyOccurrence());
}

function occurrenceSummary(item) {
  const rows = (item.occurrences || []).filter((row) => row.starts_at);
  if (!rows.length) return "no sessions scheduled";
  const next = [...rows].sort((a, b) => a.starts_at - b.starts_at)[0];
  const when = new Date(next.starts_at * 1000).toLocaleString(undefined, {
    weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  });
  return rows.length === 1 ? when : `${when} + ${rows.length - 1} more`;
}

async function save() {
  if (editing.value.delivery !== "live" && (revealProblem.value || flashProblem.value)) {
    saveError.value = revealProblem.value || flashProblem.value;
    return;
  }
  saving.value = true;
  saveError.value = "";
  flashFix.value = null;
  try {
    // Sessions with no date are dropped rather than refused: a half-filled row is a tenant who added one
    // and changed their mind, and failing the save over it would lose everything else they typed.
    const document = {
      ...editing.value,
      duration_minutes: Number(editing.value.duration_minutes) || undefined,
      delivery: editing.value.delivery === "live" ? "live" : "auto",
      // 0 is a real value here ("anyone, any time"), so it must survive rather than become undefined the
      // way an optional number normally would.
      late_join_minutes: Math.max(0, Number(editing.value.late_join_minutes) || 0),
      // The OTHER mode's fields are dropped on save rather than carried along invisibly. An auto event
      // holding a stale join_url would have the page offer a room nobody is in, and the renderer prefers
      // the recording -- so the link would sit in the document being wrong and never being seen.
      join_url: editing.value.delivery === "live" ? (editing.value.join_url || undefined) : undefined,
      provider: editing.value.delivery === "live" ? (editing.value.provider || undefined) : undefined,
      video_url: editing.value.delivery === "live" ? undefined : (editing.value.video_url || undefined),
      // Only a recording can be replayed, so a live event carries no replay window at all.
      replay_days: editing.value.delivery === "live" ? undefined
        : Math.max(0, Math.round(Number(editing.value.replay_days) || 0)),
      // Only a recording has a room to sell in; and "No offer" removes the field rather than storing an
      // empty one, so the server never has to tell an absent offer from a blank one.
      room_offer: editing.value.delivery === "live" || !editing.value.room_offer?.offer_id ? undefined : {
        offer_id: editing.value.room_offer.offer_id,
        appears_at_seconds: revealSeconds(editing.value.room_offer),
        button_label: editing.value.room_offer.button_label || undefined,
        flash_minutes: Math.max(0, Math.round(Number(editing.value.room_offer.flash_minutes) || 0)) || undefined,
      },
      occurrences: editing.value.occurrences
        .filter((row) => row.starts_at)
        .map((row) => ({ ...row, capacity: Number(row.capacity) || 0,
                         registered_count: Number(row.registered_count) || 0 })),
    };
    await store.save(document);
    editing.value = null;
  } catch (error) {
    saveError.value = error.message || "Could not save the event.";
    flashFix.value = error.payload?.error === "room_offer_no_flash_price"
      ? { product_id: error.payload.product_id || "" } : null;
  } finally {
    saving.value = false;
  }
}

async function remove(item) {
  const registered = (item.occurrences || []).reduce((n, row) => n + (Number(row.registered_count) || 0), 0);
  const warning = registered
    ? `"${item.title}" has ${registered} registration${registered === 1 ? "" : "s"}. Delete it anyway?`
    : `Delete "${item.title}"?`;
  if (!globalThis.confirm(warning)) return;
  try {
    await store.remove(item.event_id);
  } catch (error) {
    store.error = error.message || "Could not delete the event.";
  }
}
</script>

<style scoped>
.event-import { display: grid; gap: .5rem; margin: .25rem 0 1rem; }
.event-import-rights { display: flex; align-items: center; gap: .5rem; }
/* 1rem is 10px in this dashboard. */
.event-reveal { display: flex; align-items: center; gap: .8rem; }
.event-reveal input { width: 8rem; }
.event-flash-fix { display: flex; flex-wrap: wrap; align-items: center; gap: 1rem; margin: 0 0 1.6rem; }
.event-flash-fix small { flex-basis: 100%; color: var(--muted); font-size: 1.3rem; }
.event-terms-note { margin: 0 0 1.6rem; color: var(--muted); font-size: 1.3rem; line-height: 1.5; }
/* This screen used six class names that were never given any CSS, inside a .dashboard-card that carries no
   padding of its own -- the body padding lives on .dashboard-card-body, which the template now uses. The
   visible result was a form flush against the card border while its own header sat inset, and help text
   pulled up over the input above it by the global `.field-note { margin-top: -1rem }`. */

/* THE LIST */
.event-list {
  display: grid;
  gap: 0;
  margin: 0;
  padding: 0;
  list-style: none;
}

.event-row {
  display: flex;
  align-items: center;
  gap: 1.2rem;
  padding: 1.4rem 0;
  border-bottom: 1px solid var(--line);
}

.event-row:first-child {
  padding-top: 0;
}

.event-row:last-child {
  border-bottom: 0;
  padding-bottom: 0;
}

.event-row-main {
  display: grid;
  gap: 0.3rem;
  flex: 1 1 auto;
  min-width: 0;
}

.event-row-note {
  color: var(--text-muted);
  font-size: var(--text-hint);
  font-weight: var(--weight-normal);
}

/* THE EDITOR.
   .dashboard-card-body is a grid, so a bare <button> child would stretch the full width of the card --
   which is how "Remove session" read as a full-width red bar. Buttons sit at their natural width. */
.event-editor > button,
.event-add-session {
  justify-self: start;
}

/* Help text belongs to the field above it, so the template puts it INSIDE the label, where it rides
   .offer-field's own 0.5rem gap and inherits --leading-label. That is also what keeps it clear of the
   input: the global .field-note pulls itself up by 1rem, which is only safe where the gap it eats is
   larger than that.

   The cap is a reading measure, not a layout choice: these are the longest help texts on the screen, and
   at the full width of the card a line runs past 180 characters, which is roughly three times what the
   eye tracks back from comfortably. */
.event-editor .offer-field > small {
  max-width: 78ch;
}

.event-upload-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.8rem;
}

/* A sitting is one object, so it reads as one card rather than as four loose fields. */
.event-session {
  display: grid;
  gap: 1.4rem;
  border: 1px solid var(--line);
  border-radius: var(--radius-md, 10px);
  padding: 1.6rem;
  background: var(--bg);
}

.event-session-footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 1.2rem;
}

/* Inside the session card the gap is 1.4rem and this line is a footer, not a note hanging off a field --
   the global -1rem would lift it into the row above. */
.event-session-footer .field-note {
  margin-top: 0;
}

/* Matches .landing-builder-footer, the other builder with a save bar: full-bleed rule, buttons right. */
.builder-footer {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 1rem;
  border-top: 1px solid var(--line);
  padding: 1.6rem 2rem;
}
</style>
