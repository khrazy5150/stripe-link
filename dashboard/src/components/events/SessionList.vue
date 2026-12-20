<template>
  <!-- BOOKED AND UPCOMING SESSIONS of one event, with the counts of the mode the dashboard is in
       (plans/WEBINAR_SALES.md §5.7, §9.1). One list, shown in the Events editor (flat, as it always was)
       and on a webinar's management screen (`grouped`: upcoming and completed apart, each session's
       figures and its registrants one click away). `figures` gives the flat list those two links and
       the event's earlier sessions without changing anything else about it: that is the Advanced editor
       of an automated webinar. Its words are composables/eventSessions.js. -->
  <div class="session-list">
    <div class="composition-subhead">
      {{ grouped ? "Sessions" : "Booked and upcoming sessions" }}
      <small>({{ state.mode === "live" ? "live" : "test" }} mode)</small>
    </div>
    <p v-if="state.error" class="field-error">{{ state.error }}</p>
    <p v-else-if="state.loading && !state.rows.length" class="field-note">Loading…</p>
    <p v-else-if="!state.rows.length" class="field-note">Nothing is booked and nothing is coming up.</p>
    <template v-else>
      <template v-for="group in groups" :key="group.key">
        <p v-if="group.label && group.rows.length" class="session-list-group">{{ group.label }}</p>
        <ul v-if="group.rows.length" class="event-booked">
          <li v-for="row in group.rows" :key="row.occurrence_id" class="event-booked-row">
            <div class="event-booked-main">
              <strong>
                {{ sessionWhen(row) }}
                <span v-for="tag in (grouped ? sessionTags(row) : [])" :key="tag.key"
                      class="session-tag" :class="`is-${tag.tone}`">{{ tag.text }}</span>
              </strong>
              <span class="event-row-note">
                <template v-if="grouped">{{ registeredText(row) }}</template>
                <template v-else>{{ row.registered }} registered{{ row.seat_limit ? ` of ${row.seat_limit}` : "" }}</template><template
                  v-if="row.buyers"> · {{ row.buyers }} bought</template><template
                  v-if="sessionLabel(row)"> · {{ sessionLabel(row) }}</template>
              </span>
              <span v-if="grouped && sessionNote(row, state.now)" class="event-row-note">{{ sessionNote(row, state.now) }}</span>
              <span v-for="problem in sessionProblems(row)" :key="problem" class="event-booked-problem">{{ problem }}</span>
              <!-- What went wrong with THIS session's button, beside it (plan §26.17). -->
              <span v-if="failed.id === row.occurrence_id" class="event-booked-problem" role="alert">{{ failed.text }}</span>

              <!-- THIS SESSION'S FIGURES (§9.3), the server's, opened on request. -->
              <div v-if="detailed && open === row.occurrence_id && row.performance" class="session-figures">
                <PerformanceFigures :performance="row.performance" :fallback-currency="fallbackCurrency" compact />
                <p class="session-figures-check">
                  <button type="button" class="link-action" :disabled="checking === row.occurrence_id" @click="recount(row)">
                    {{ checking === row.occurrence_id ? "Checking…" : "Check these figures" }}
                  </button>
                  <small v-if="checked[row.occurrence_id]"
                         :class="{ 'field-error': !checked[row.occurrence_id].matches }">{{ recountText(checked[row.occurrence_id]) }}</small>
                </p>
              </div>
            </div>
            <div class="session-list-actions">
              <button v-if="detailed && row.performance" type="button" class="link-action"
                      @click="open = open === row.occurrence_id ? '' : row.occurrence_id">
                {{ open === row.occurrence_id ? "Hide figures" : "Figures" }}
              </button>
              <button v-if="detailed && row.registered && navigateTo" type="button" class="link-action"
                      @click="navigateTo('leads', registrantsIntent(eventId, row.occurrence_id))">View registrants</button>
              <!-- On the management screen every upcoming session has one, so it is a quiet link there
                   (§15.3-6); the confirmation it asks for is the same. -->
              <button v-if="row.status !== 'cancelled' && row.starts_at > state.now"
                      :class="grouped ? 'link-action session-cancel' : 'danger-action secondary-action compact'" type="button"
                      :disabled="cancelling === row.occurrence_id" @click="cancelSession(row)">
                {{ cancelling === row.occurrence_id ? "Cancelling…" : "Cancel session" }}
              </button>
              <button v-else-if="row.status === 'cancelled' && sessionUnfinished(row)"
                      class="secondary-action compact" type="button"
                      :disabled="cancelling === row.occurrence_id" @click="cancelSession(row, true)">
                {{ cancelling === row.occurrence_id ? "Working…" : (row.checkouts?.gave_up ? "Try closing checkouts again" : "Finish telling registrants") }}
              </button>
            </div>
          </li>
        </ul>
      </template>
      <p v-if="detailed && historyMoreText(state.history)" class="field-note session-list-more">{{ historyMoreText(state.history) }}</p>
    </template>
    <!-- Cancelling a session is asked in the application's own dialog, never the browser's confirm(). -->
    <ConfirmDialog :open="!!question.pending" :title="question.pending?.title" :message="question.pending?.message"
                   :facts="question.pending?.facts" :lists="question.pending?.lists" :notice="question.pending?.notice"
                   :confirm-label="question.pending?.confirmLabel" :cancel-label="question.pending?.cancelLabel"
                   :danger="question.pending?.danger" @cancel="asking.answer(false)" @confirm="asking.answer(true)" />
  </div>
</template>

<script setup>
import { computed, inject, onMounted, reactive, ref } from "vue";
import { sessionWhen } from "../../composables/eventForm";
import { createAsk } from "../../composables/confirmation";
import { cancelDialog, sessionFailure, sessionLabel, sessionProblems, sessionUnfinished } from "../../composables/eventSessions";
import { historyMoreText, recountText, registeredText, registrantsIntent, sessionNote, sessionTags, splitSessions,
         withHistory } from "../../composables/webinarManage";
import { useEventsStore } from "../../stores/events";
import { useToastsStore } from "../../stores/toasts";
import ConfirmDialog from "../shared/ConfirmDialog.vue";
import PerformanceFigures from "./PerformanceFigures.vue";

const props = defineProps({
  eventId: { type: String, required: true },
  // The management screen's arrangement: upcoming and completed apart, figures and registrants per row.
  grouped: { type: Boolean, default: false },
  fallbackCurrency: { type: String, default: "" },
  // The flat list, with each session's figures and registrants and the event's earlier sessions: the
  // Advanced editor of an automated webinar. (`grouped` always has them.)
  figures: { type: Boolean, default: false },
});
const detailed = computed(() => props.grouped || props.figures);
// `loaded` carries the whole answer (the event's figures ride it); `cancelled` the cancellation's.
const emit = defineEmits(["loaded", "cancelled"]);

const store = useEventsStore();
const navigateTo = inject("navigateTo", null);
const state = reactive({ rows: [], history: null, mode: "", now: 0, loading: false, error: "" });
const cancelling = ref("");
const question = reactive({ pending: null });
const asking = createAsk(question);
const open = ref("");
const checking = ref("");
const checked = reactive({});
// The one session whose last action failed, and why. Kept apart from `state.error` (the list could not be
// READ), which the reload after every cancellation clears: it used to take the cancellation's failure
// with it.
const failed = reactive({ id: "", text: "" });
const toasts = useToastsStore();
function fail(action, row, error) {
  const said = sessionFailure(action, error);
  failed.id = row.occurrence_id;
  failed.text = said.inline;
  if (said.toast) toasts.push(said.toast);
}

const groups = computed(() => {
  // The Advanced editor's list is exactly what it was; its earlier sessions follow it under their own heading.
  if (!props.grouped) {
    const earlier = props.figures ? withHistory([], state.history) : [];
    return [{ key: "all", label: "", rows: state.rows }, { key: "earlier", label: "Earlier sessions", rows: earlier }];
  }
  const { upcoming, completed } = splitSessions(state.rows, state.now);
  return [{ key: "upcoming", label: "Upcoming", rows: upcoming },
          { key: "completed", label: "Completed", rows: withHistory(completed, state.history) }];
});

async function load() {
  state.loading = true;
  state.error = "";
  try {
    const body = await store.loadSessions(props.eventId);
    state.rows = Array.isArray(body.sessions) ? body.sessions : [];
    state.history = body.history || null;
    state.mode = body.mode || "";
    state.now = Number(body.now) || Math.floor(Date.now() / 1000);
    emit("loaded", body);
  } catch (error) {
    state.error = error.message || "Could not load this event's sessions.";
  } finally {
    state.loading = false;
  }
}

async function cancelSession(row, again = false) {
  if (cancelling.value) return;                      // one cancellation at a time
  if (!again && !(await asking.ask(cancelDialog(row)))) return;
  cancelling.value = row.occurrence_id;
  failed.id = "";
  try {
    const body = await store.cancelSession(props.eventId, row.occurrence_id);
    emit("cancelled", { body, occurrenceId: row.occurrence_id });
  } catch (error) {
    fail("cancel", row, error);
  } finally {
    cancelling.value = "";
    await load();
  }
}

// A RECOUNT (§9.3): this session's figures rebuilt by the server from its registrations and orders,
// beside what is stored. It reports; it changes nothing.
async function recount(row) {
  checking.value = row.occurrence_id;
  if (failed.id === row.occurrence_id) failed.id = "";
  try {
    const body = await store.loadSessions(props.eventId, { recount: row.occurrence_id });
    checked[row.occurrence_id] = body.recount || null;
  } catch (error) {
    fail("recount", row, error);
  } finally {
    checking.value = "";
  }
}

onMounted(load);
defineExpose({ load });
</script>

<style scoped>
.composition-subhead small { color: var(--muted); font-weight: var(--weight-normal, 400); }
.session-list-more { margin: 1.2rem 0 0; }
.session-list-group { margin: 1.2rem 0 0; color: var(--muted); font-size: var(--text-hint); font-weight: 700;
  text-transform: uppercase; letter-spacing: .04em; }
/* BOOKED SESSIONS: the list's own rows, so the two lists on the Events screen read alike. */
.event-booked { display: grid; gap: 0; margin: 0; padding: 0; list-style: none; }
.event-booked-row { display: flex; align-items: center; gap: 1.2rem; padding: 1.2rem 0;
  border-bottom: 1px solid var(--line); }
.event-booked-row:last-child { border-bottom: 0; }
.event-booked-main { display: grid; gap: .3rem; flex: 1 1 auto; min-width: 0; }
.event-booked-problem { color: #b91c1c; font-size: var(--text-hint); }
.event-row-note { color: var(--muted); font-size: var(--text-hint); font-weight: var(--weight-normal); }
.session-list-actions { display: flex; align-items: center; gap: 1.2rem; flex: 0 0 auto; flex-wrap: wrap; justify-content: flex-end; }
.session-tag { display: inline-block; margin-left: .8rem; padding: .1rem .8rem; border-radius: 99rem;
  font-size: var(--text-hint); font-weight: 700; vertical-align: middle; }
.session-tag.is-locked { background: #e0e7ff; color: #3730a3; }
.session-tag.is-warn { background: #fef3c7; color: #92400e; }
.session-tag.is-muted { background: #f3f4f6; color: #4b5563; }
.session-cancel { color: #b91c1c; }
.session-figures { margin-top: .8rem; padding: 1.2rem 1.6rem; border: 1px solid var(--line); border-radius: .8rem; }
.session-figures-check { display: flex; align-items: baseline; gap: 1rem; flex-wrap: wrap; margin: 1.2rem 0 0; }
.session-figures-check small { color: var(--muted); font-size: var(--text-hint); }
</style>
