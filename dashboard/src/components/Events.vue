<template>
  <section class="page events-page">
    <header class="page-header">
      <div>
        <h1>Events</h1>
        <p>Live sessions people can register for</p>
      </div>
      <button v-if="!editing" class="primary-action" type="button" @click="choosing = true">+ Create Event</button>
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
              <strong>{{ item.title }}
                <span v-if="item.status === 'draft'" class="composition-tag is-optional">Draft</span>
              </strong>
              <span class="event-row-note">{{ occurrenceSummary(item) }}</span>
              <!-- Nothing is removed automatically (plans/WEBINAR_SALES.md §8.2): the tenant is told. -->
              <span v-if="isStaleDraft(item)" class="event-row-note event-row-stale">
                A draft nobody has touched in 30 days. Delete it if you no longer need it.
              </span>
            </div>
            <!-- A webinar made in the builder opens in the builder; the editor stays one click away. -->
            <button v-if="item.builder" class="secondary-action compact" type="button" @click="openBuilder(item)">
              {{ item.status === "draft" ? "Continue setup" : "Open webinar" }}
            </button>
            <button class="secondary-action compact" type="button" @click="startEdit(item)">
              {{ item.builder ? "Advanced" : "Edit" }}
            </button>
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
          <!-- A recorded webinar's length belongs to its recording, and is asked there (below). -->
          <label v-if="editing.delivery === 'live'" class="offer-field">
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
          <VideoUploadField v-model="editing.video_url" :form="editing" />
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
          <RoomOfferEditor :offer="editing.room_offer" :length-seconds="formSeconds(editing)"
                           :active="Boolean(editing.room_offer.offer_id)">
            <template #picker>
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
            </template>
          </RoomOfferEditor>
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
        <ScheduleEditor :form="editing" :default-zone="defaultZone()" />

        <!-- WHAT IS BOOKED, in the mode the dashboard is in. Only for an event that has been saved: an
             unsaved one has no sessions anybody could have registered for. -->
        <template v-if="isSaved">
          <div class="composition-subhead">
            Booked and upcoming sessions <small>({{ sessions.mode === "live" ? "live" : "test" }} mode)</small>
          </div>
          <p v-if="sessions.error" class="field-error">{{ sessions.error }}</p>
          <p v-else-if="sessions.loading && !sessions.rows.length" class="field-note">Loading…</p>
          <p v-else-if="!sessions.rows.length" class="field-note">Nothing is booked and nothing is coming up.</p>
          <ul v-else class="event-booked">
            <li v-for="row in sessions.rows" :key="row.occurrence_id" class="event-booked-row">
              <div class="event-booked-main">
                <strong>{{ sessionWhen(row) }}</strong>
                <span class="event-row-note">
                  {{ row.registered }} registered{{ row.seat_limit ? ` of ${row.seat_limit}` : "" }}<template
                    v-if="row.buyers"> · {{ row.buyers }} bought</template><template
                    v-if="sessionLabel(row)"> · {{ sessionLabel(row) }}</template>
                </span>
                <span v-for="problem in sessionProblems(row)" :key="problem" class="event-booked-problem">{{ problem }}</span>
              </div>
              <button v-if="row.status !== 'cancelled' && row.starts_at > sessions.now"
                      class="danger-action secondary-action compact" type="button"
                      :disabled="cancelling === row.occurrence_id" @click="cancelSession(row)">
                {{ cancelling === row.occurrence_id ? "Cancelling…" : "Cancel session" }}
              </button>
              <button v-else-if="row.status === 'cancelled' && sessionUnfinished(row)"
                      class="secondary-action compact" type="button"
                      :disabled="cancelling === row.occurrence_id" @click="cancelSession(row, true)">
                {{ cancelling === row.occurrence_id ? "Working…" : (row.checkouts?.gave_up ? "Try closing checkouts again" : "Finish telling registrants") }}
              </button>
            </li>
          </ul>
        </template>

        <p v-if="saveError" class="field-error">{{ saveError }}</p>
        <p v-if="staleSave" class="event-flash-fix">
          <button type="button" class="secondary-action" @click="reloadEvent">Reload this event</button>
          <small>Reloading discards what you changed here.</small>
        </p>
        <!-- The limited-time price has nothing behind it: two ways out, both one click. -->
        <p v-if="flashFix" class="event-flash-fix">
          <button type="button" class="secondary-action" @click="editFlashProduct">Edit the product's prices</button>
          <button type="button" class="secondary-action" @click="turnFlashOff">Turn off the limited-time price</button>
          <small>Editing the product leaves this form; what you changed here is not saved yet.</small>
        </p>
      </div>

      <footer class="builder-footer">
        <button class="secondary-action" type="button" @click="editing = null">Cancel</button>
        <button class="primary-action" type="button" :disabled="saving || !editing.title" @click="save()">
          {{ saving ? "Saving…" : "Save Event" }}
        </button>
      </footer>
    </section>

    <EventTypeChooser v-if="choosing" @cancel="choosing = false" @choose="chosen" />
    <!-- Keyed by event, so every opening is a fresh builder reading that event's documents. -->
    <WebinarBuilder v-if="building" :key="building.key" :event="building.event" @close="closeBuilder" />
  </section>
</template>

<script setup>
import { computed, inject, onMounted, reactive, ref } from "vue";
import {
  DAY_NAMES, emptyOccurrence, eventDocument, flashProblem as flashProblemFor, isRecurringForm, localId,
  revealProblem as revealProblemFor, roomOfferForm, ruleForm, scheduleKind, sessionWhen, browserTimeZone,
} from "../composables/eventForm";
import { useEventsStore } from "../stores/events";
import { useProfileStore } from "../stores/profile";
import { deletionPlan, removeWebinar, stateFromEvent } from "../composables/webinarBuilder";
import { apiRequest, getTenantId } from "../api/client";
import EventTypeChooser from "./events/EventTypeChooser.vue";
import RoomOfferEditor from "./events/RoomOfferEditor.vue";
import WebinarBuilder from "./events/WebinarBuilder.vue";
import ScheduleEditor from "./events/ScheduleEditor.vue";
import { formSeconds } from "../composables/recording";
import VideoUploadField from "./shared/VideoUploadField.vue";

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

onMounted(() => store.ensureLoaded());

// "+ CREATE EVENT" asks what kind first (plans/WEBINAR_SALES.md §8.1). Live Event and Advanced Setup
// are today's editor, opened on Live or as it is; Automated Webinar is the builder.
const choosing = ref(false);
const building = ref(null);
function chosen(kind) {
  choosing.value = false;
  if (kind === "webinar") {
    building.value = { key: `new-${Date.now()}`, event: null };
    return;
  }
  startNew();
  if (kind === "live") editing.value.delivery = "live";
}
function openBuilder(item) {
  building.value = { key: `${item.event_id}-${item.revision || 0}`, event: item };
}
function closeBuilder() {
  building.value = null;
}
const STALE_DRAFT_SECONDS = 30 * 24 * 3600;
function isStaleDraft(item) {
  return item.status === "draft" && Number(item.updated_at) > 0
    && Date.now() / 1000 - Number(item.updated_at) > STALE_DRAFT_SECONDS;
}

// The store's own zone is the right first guess; each session can override it, because a business in
// Denver can run one sitting announced in EST and another in AEST.
function defaultZone() {
  return profileStore.business?.timezone || browserTimeZone();
}

// THE FORM <-> DOCUMENT helpers live in composables/eventForm.js, shared with the Webinar Builder; the
// schedule's fields are events/ScheduleEditor.vue and the room offer's timing events/RoomOfferEditor.vue.
const recurring = computed(() => isRecurringForm(editing.value));
const isSaved = computed(() => Boolean(editing.value && store.byId(editing.value.event_id)));

// BOOKED AND UPCOMING SESSIONS, with the counts of the mode the dashboard is in.
const sessions = reactive({ rows: [], mode: "", now: 0, loading: false, error: "" });
const cancelling = ref("");
async function loadSessions() {
  if (!isSaved.value) {
    sessions.rows = [];
    return;
  }
  sessions.loading = true;
  sessions.error = "";
  try {
    const body = await store.loadSessions(editing.value.event_id);
    sessions.rows = Array.isArray(body.sessions) ? body.sessions : [];
    sessions.mode = body.mode || "";
    sessions.now = Number(body.now) || Math.floor(Date.now() / 1000);
  } catch (error) {
    sessions.error = error.message || "Could not load this event's sessions.";
  } finally {
    sessions.loading = false;
  }
}
function sessionLabel(row) {
  if (row.status === "cancelled") return "cancelled";
  if (row.phase === "live") return "in progress";
  if (row.phase === "ended" || row.phase === "replay") return "over";
  if (!row.on_schedule && row.registration === "closed") return "kept from an earlier schedule, closed to new sign-ups";
  if (row.registration === "full") return "full";
  return "";
}
// Only what needs somebody: mail that did not reach people. A reminder that went out is not news.
function sessionProblems(row) {
  const said = [];
  for (const item of row.reminders || []) {
    const name = item.lead_minutes >= 1440 ? "The day-before reminder" : "The one-hour reminder";
    if (item.state === "failed") said.push(`${name} could not be sent after ${item.attempts} tries.`);
    else if (item.missed) said.push(`${name} did not reach ${item.missed} of ${item.recipients + item.missed}.`);
  }
  for (const item of row.notices || []) {
    const name = item.slot === "cancel" ? "The cancellation notice" : "The updated calendar entry";
    if (item.state === "failed") said.push(`${name} could not be sent after ${item.attempts} tries.`);
    else if (item.state !== "sent") said.push(`${name} is still going out.`);
    else if (item.missed) said.push(`${name} did not reach ${item.missed} of ${item.recipients + item.missed}.`);
  }
  // A cancelled session's checkouts: only what the tenant has to do something about.
  const checkouts = row.checkouts || {};
  if (checkouts.gave_up && checkouts.outstanding) {
    said.push(`${checkouts.outstanding} open checkout${checkouts.outstanding === 1 ? "" : "s"} could not be closed at Stripe `
      + `after ${checkouts.attempts} tries. Try again below, or expire ${checkouts.outstanding === 1 ? "it" : "them"} in your Stripe dashboard.`);
  }
  for (const paid of checkouts.paid || []) {
    const amount = paid.currency ? formatMoney(paid.amount_total, paid.currency) : "A payment";
    // Only a payment Stripe timed after the cancellation is said to have happened during it.
    const when = paid.paid_at ? "was paid while this session was being cancelled"
      : "was paid on a checkout for this cancelled session and needs your review";
    said.push(`${amount} ${when}${paid.payment_intent ? ` (${paid.payment_intent})` : ""}. `
      + "Nothing is refunded automatically: review it in your Stripe dashboard.");
  }
  return said;
}
function formatMoney(amount, currency) {
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: String(currency).toUpperCase() }).format(amount / 100);
  } catch {
    return `${(amount / 100).toFixed(2)} ${String(currency).toUpperCase()}`;
  }
}
function sessionUnfinished(row) {
  return (row.notices || []).some((item) => item.slot === "cancel" && item.state !== "sent")
    || Boolean(row.checkouts?.gave_up && row.checkouts?.outstanding);
}
async function cancelSession(row, again = false) {
  const people = row.registered === 1 ? "The 1 person registered" : `The ${row.registered} people registered`;
  const question = row.registered
    ? `Cancel the session on ${sessionWhen(row)}?\n\n${people} will be emailed and their calendar entry removed. `
      + "Any checkout they have open is closed. A cancelled session cannot be reopened."
    : `Cancel the session on ${sessionWhen(row)}? A cancelled session cannot be reopened.`;
  if (!again && !globalThis.confirm(question)) return;
  cancelling.value = row.occurrence_id;
  sessions.error = "";
  try {
    const body = await store.cancelSession(editing.value.event_id, row.occurrence_id);
    // The cancellation is a save: the event has a new revision, and this form must carry it or its own
    // next save would be refused as stale. Nothing typed here is touched.
    if (body.event) {
      editing.value.revision = body.event.revision;
      const stored = (body.event.occurrences || []).find((item) => item.occurrence_id === row.occurrence_id);
      const mine = editing.value.occurrences.find((item) => item.occurrence_id === row.occurrence_id);
      if (stored && mine) mine.status = stored.status;
    }
  } catch (error) {
    sessions.error = error.message || "Could not cancel the session.";
  } finally {
    cancelling.value = "";
    await loadSessions();
  }
}

// A SAVE THE SERVER REFUSED AS STALE: somebody (or another tab, or a cancellation) changed the event
// after this form opened. Nothing was saved; reloading is the way on.
const staleSave = ref(false);
async function reloadEvent() {
  const eventId = editing.value?.event_id;
  await store.load();
  const fresh = store.byId(eventId);
  if (fresh) startEdit(fresh);
  else editing.value = null;
}

function startNew() {
  saveError.value = "";
  flashFix.value = null;
  editing.value = {
    schema_version: "1.0.0", document_type: "event", event_id: localId("ev"),
    title: "", description: "", delivery: "auto", provider: "zoom", join_url: "", video_url: "",
    duration_minutes: 60, late_join_minutes: 0, replay_days: 0,
    room_offer: roomOfferForm(null),
    occurrences: [emptyOccurrence(defaultZone())],
    schedule_kind: "manual", rule: ruleForm(null, defaultZone()), sessions_shown: 3, seat_limit: 0,
  };
  staleSave.value = false;
  sessions.rows = [];
  store.loadOffers();
}

function startEdit(item) {
  saveError.value = "";
  flashFix.value = null;
  // A deep-ish copy so Cancel really cancels: editing the stored object would leave the list showing
  // changes that were never saved.
  // `delivery` is defaulted HERE as well as on the server, and to the same value, so an event saved
  // before the field existed opens on Automated rather than on an empty select.
  editing.value = {
    delivery: "auto", video_url: "", late_join_minutes: 0, replay_days: 0,
    ...item,
    room_offer: roomOfferForm(item.room_offer),
    occurrences: (item.occurrences || []).map((row) => ({ ...row })),
    schedule_kind: scheduleKind(item),
    rule: ruleForm(item.schedule, defaultZone()),
    sessions_shown: Number(item.sessions_shown) || 3, seat_limit: Number(item.seat_limit) || 0,
  };
  staleSave.value = false;
  sessions.rows = [];
  loadSessions();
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
// What a form can know before the server is asked: that the offer, and its limited-time price, fit
// inside the recording (composables/eventForm.js; the fields show the same two sentences as typed).
const revealProblem = computed(() => revealProblemFor(editing.value?.room_offer, formSeconds(editing.value)));
const flashProblem = computed(() => flashProblemFor(editing.value?.room_offer, formSeconds(editing.value)));

function occurrenceSummary(item) {
  if (item.delivery !== "live" && item.schedule?.kind === "weekly_times") {
    const days = (item.schedule.days || []).map((day) => DAY_NAMES[day]).filter(Boolean).join(", ");
    return `every week: ${days} at ${(item.schedule.times || []).join(", ")}`;
  }
  if (item.delivery !== "live" && item.schedule?.kind === "every_n_hours") {
    const step = item.schedule.hours === 1 ? "hour" : `${item.schedule.hours} hours`;
    return `every ${step}, ${item.schedule.first}–${item.schedule.last}`;
  }
  const rows = (item.occurrences || []).filter((row) => row.starts_at);
  if (!rows.length) return "no sessions scheduled";
  const next = [...rows].sort((a, b) => a.starts_at - b.starts_at)[0];
  const when = new Date(next.starts_at * 1000).toLocaleString(undefined, {
    weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  });
  return rows.length === 1 ? when : `${when} + ${rows.length - 1} more`;
}

async function save(confirm = "") {
  if (editing.value.delivery !== "live" && (revealProblem.value || flashProblem.value)) {
    saveError.value = revealProblem.value || flashProblem.value;
    return;
  }
  saving.value = true;
  saveError.value = "";
  flashFix.value = null;
  staleSave.value = false;
  try {
    // The same function the Webinar Builder saves through (composables/eventForm.js).
    const document = eventDocument(editing.value, { recurring: recurring.value });
    await store.save(document, { confirm: typeof confirm === "string" ? confirm : "" });
    editing.value = null;
  } catch (error) {
    // THE SERVER ASKS BEFORE IT MOVES PEOPLE'S CALENDARS: a new recording length changes when booked
    // sessions end. Its message says how many people; yes sends the same save again with the answer.
    if (error.payload?.error === "confirm_duration_change" && confirm !== "duration") {
      saving.value = false;
      if (globalThis.confirm(error.message)) return save("duration");
      saveError.value = "Nothing was saved.";
      return;
    }
    staleSave.value = error.payload?.error === "event_changed";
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
  if (item.builder) return removeBuilt(item, warning);
  if (!globalThis.confirm(warning)) return;
  try {
    await store.remove(item.event_id);
  } catch (error) {
    store.error = error.message || "Could not delete the event.";
  }
}

// A WEBINAR THE BUILDER MADE (§8.2). The event goes. Of what its ledger lists, only what the builder
// created AND nothing else uses goes with it; the rest is named as kept, before anything is deleted.
async function removeBuilt(item, warning) {
  try {
    const state = stateFromEvent(item);
    const [offers, pages] = await Promise.all([apiRequest("/offers"), apiRequest("/pages")]);
    const plan = deletionPlan(state, { offers: offers.offers || [], pages: pages.pages || [] });
    const list = (rows) => rows.map((row) => `  • ${row.label}${row.why ? ` (${row.why})` : ""}`).join("\n");
    const question = [warning,
      plan.remove.length ? `\nAlso removed, because this webinar made them and nothing else uses them:\n${list(plan.remove)}` : "",
      plan.keep.length ? `\nKept:\n${list(plan.keep)}` : ""].join("");
    if (!globalThis.confirm(question)) return;
    const deps = { api: apiRequest, tenantId: getTenantId(), now: () => Math.floor(Date.now() / 1000) };
    const result = await removeWebinar(state, deps, plan);
    store.events = store.events.filter((row) => row.event_id !== item.event_id);
    if (result.failed.length) {
      store.error = `The webinar was deleted, but ${result.failed.map((row) => row.label.toLowerCase()).join(", ")} could not be removed.`;
    }
  } catch (error) {
    store.error = error.message || "Could not delete the webinar.";
  }
}
</script>

<style scoped>
.event-row-stale { color: #b45309; }
.event-flash-fix { display: flex; flex-wrap: wrap; align-items: center; gap: 1rem; margin: 0 0 1.6rem; }
.event-flash-fix small { flex-basis: 100%; color: var(--muted); font-size: 1.3rem; }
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
.event-editor > button {
  justify-self: start;
}

/* Help text belongs to the field above it, so the template puts it INSIDE the label, where it rides
   .offer-field's own 0.5rem gap and inherits --leading-label. That is also what keeps it clear of the
   input: the global .field-note pulls itself up by 1rem, which is only safe where the gap it eats is
   larger than that.

   The cap is a reading measure, not a layout choice: these are the longest help texts on the screen, and
   at the full width of the card a line runs past 180 characters, which is roughly three times what the
   eye tracks back from comfortably. */
.event-editor :deep(.offer-field > small) {
  max-width: 78ch;
}

.composition-subhead small { color: var(--muted); font-weight: var(--weight-normal, 400); }

/* BOOKED SESSIONS: the list's own rows, so the two lists on this screen read alike. */
.event-booked { display: grid; gap: 0; margin: 0; padding: 0; list-style: none; }
.event-booked-row { display: flex; align-items: center; gap: 1.2rem; padding: 1.2rem 0;
  border-bottom: 1px solid var(--line); }
.event-booked-row:last-child { border-bottom: 0; }
.event-booked-main { display: grid; gap: .3rem; flex: 1 1 auto; min-width: 0; }
.event-booked-problem { color: #b91c1c; font-size: var(--text-hint); }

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
