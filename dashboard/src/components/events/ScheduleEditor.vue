<template>
  <label v-if="form.delivery !== 'live'" class="offer-field">
    <span>When it runs</span>
    <select v-model="form.schedule_kind">
      <option value="manual">On dates I pick</option>
      <option value="weekly_times">Every week, on set days and times</option>
      <option value="every_n_hours">Every few hours, through the day</option>
    </select>
  </label>

  <template v-if="recurring">
    <div class="offer-two-column">
      <label class="offer-field">
        <span>Time zone <small>(the schedule runs on this clock)</small></span>
        <select v-model="form.rule.timezone">
          <option v-for="zone in timeZoneOptions(form.rule.timezone)" :key="zone" :value="zone">{{ zone }}</option>
        </select>
      </label>
      <label v-if="form.schedule_kind === 'every_n_hours'" class="offer-field">
        <span>A session starts every</span>
        <select v-model.number="form.rule.hours">
          <option v-for="n in HOUR_STEPS" :key="n" :value="n">{{ n === 1 ? "hour" : `${n} hours` }}</option>
        </select>
      </label>
    </div>
    <fieldset class="event-days">
      <legend>{{ form.schedule_kind === "weekly_times" ? "Days" : "Days (none ticked = every day)" }}</legend>
      <label v-for="day in DAY_ORDER" :key="day">
        <input v-model="form.rule.days" type="checkbox" :value="day" /> {{ DAY_NAMES[day] }}
      </label>
    </fieldset>
    <div v-if="form.schedule_kind === 'weekly_times'" class="event-times">
      <span class="event-times-label">Start times</span>
      <span v-for="(time, index) in form.rule.times" :key="index" class="event-time">
        <input v-model="form.rule.times[index]" type="time" :aria-label="`Start time ${index + 1}`" />
        <button v-if="form.rule.times.length > 1" class="secondary-action compact" type="button"
                :aria-label="`Remove start time ${index + 1}`" @click="form.rule.times.splice(index, 1)">×</button>
      </span>
      <button class="secondary-action compact" type="button" @click="form.rule.times.push('')">+ Add a time</button>
    </div>
    <div v-else class="offer-two-column">
      <label class="offer-field">
        <span>First start of the day</span>
        <input v-model="form.rule.first" type="time" />
      </label>
      <label class="offer-field">
        <span>Last start of the day</span>
        <input v-model="form.rule.last" type="time" />
      </label>
    </div>
    <div class="offer-two-column">
      <label class="offer-field">
        <span>From <small>(optional)</small></span>
        <input v-model="form.rule.starts_on" type="date" />
      </label>
      <label class="offer-field">
        <span>Until <small>(optional)</small></span>
        <input v-model="form.rule.ends_on" type="date" />
      </label>
    </div>
    <div v-if="registrationFields" class="offer-two-column">
      <label class="offer-field">
        <span>Sessions offered on the page</span>
        <select v-model.number="form.sessions_shown">
          <option v-for="n in 5" :key="n" :value="n">{{ n === 1 ? "The next one" : `The next ${n}` }}</option>
        </select>
      </label>
      <label class="offer-field">
        <span>Seats in each session <small>(0 = no limit)</small></span>
        <input v-model.number="form.seat_limit" type="number" min="0" />
      </label>
    </div>
    <div class="event-preview" aria-live="polite">
      <strong>Next sessions</strong>
      <p v-if="preview.error" class="field-error">{{ preview.error }}</p>
      <p v-else-if="preview.loading && !preview.sessions.length" class="field-note">Working them out…</p>
      <ol v-else-if="preview.sessions.length">
        <li v-for="row in preview.sessions" :key="row.occurrence_id">{{ sessionWhen(row) }}</li>
      </ol>
      <p v-else class="field-note">Choose days and times to see when it would run.</p>
    </div>
  </template>

  <template v-else>
    <p class="field-note">
      One row per time you run it. Two rows is how you cover two time zones.
    </p>
    <div v-for="(row, index) in form.occurrences" :key="row.occurrence_id" class="event-session">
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
          <select v-model="row.status" :disabled="storedStatus(row) === 'cancelled'">
            <option value="scheduled">Scheduled</option>
            <option value="cancelled">Cancelled</option>
          </select>
        </label>
      </div>
      <div class="event-session-footer">
        <span class="field-note">
          <template v-if="!row.starts_at">Pick a date, or this session is not offered.</template>
          <template v-else-if="storedStatus(row) === 'cancelled'">Cancelled. A cancelled session cannot be reopened.</template>
        </span>
        <button class="danger-action compact" type="button" @click="form.occurrences.splice(index, 1)">
          Remove session
        </button>
      </div>
    </div>
    <button class="secondary-action compact event-add-session" type="button" @click="addOccurrence">
      + Add session
    </button>
  </template>
</template>

<script setup>
/**
 * When an event runs: a rule and the sessions it would produce, or the dates picked by hand
 * (plans/WEBINAR_SALES.md §5.1, §8.4). Used by the Events editor and by the Webinar Builder.
 *
 * Mutates the form it is given, the way PricingCard mutates `prices`: the host owns the event being
 * edited and saves it. This owns only the preview, which is the SERVER's answer -- the schedule's
 * arithmetic is not reimplemented in the browser.
 *
 * Several root nodes on purpose: each field is a direct child of the host's own form grid, exactly as
 * when these fields were written inline.
 */
import { computed, reactive, watch } from "vue";
import { DAY_NAMES, DAY_ORDER, HOUR_STEPS, emptyOccurrence, fromLocal, isRecurringForm, ruleDocument, scheduleGap, sessionWhen, toLocal } from "../../composables/eventForm";
import { lengthFields } from "../../composables/recording";
import { useEventsStore } from "../../stores/events";
import { timeZoneOptions } from "../../utils/timezones";

const props = defineProps({
  // The event form: delivery, schedule_kind, rule, occurrences, duration_minutes, sessions_shown,
  // seat_limit, event_id.
  form: { type: Object, required: true },
  // "Sessions offered on the page" and "Seats in each session". The builder asks those on another step.
  registrationFields: { type: Boolean, default: true },
  // The zone a session added here starts on (the business's own); the browser's when not given.
  defaultZone: { type: String, default: "" },
});

const store = useEventsStore();
const recurring = computed(() => isRecurringForm(props.form));

function storedStatus(row) {
  const stored = store.byId(props.form?.event_id)?.occurrences || [];
  return stored.find((item) => item.occurrence_id === row.occurrence_id)?.status || "scheduled";
}

function addOccurrence() {
  props.form.occurrences.push(emptyOccurrence(props.defaultZone));
}

// THE PREVIEW is the server's answer, asked a moment after the last keystroke. `asked` discards an
// answer that arrives after a newer question.
const preview = reactive({ sessions: [], error: "", loading: false });
let previewTimer = 0;
let previewAsked = 0;
// A rule that is not finished yet (no day ticked) is not sent to be judged: the note under the fields
// already says what to choose, and an error in red before anything has been chosen is the server
// answering a question nobody asked. A FINISHED rule is always the server's to accept or refuse.
watch(() => (recurring.value && !scheduleGap(props.form) ? JSON.stringify([ruleDocument(props.form, props.form.schedule_kind),
                                               lengthFields(props.form)]) : ""), (wanted) => {
  clearTimeout(previewTimer);
  if (!wanted) {
    preview.sessions = [];
    preview.error = "";
    return;
  }
  preview.loading = true;
  previewTimer = setTimeout(async () => {
    const asked = ++previewAsked;
    const [schedule, length] = JSON.parse(wanted);
    try {
      const rows = await store.previewSchedule(schedule, length);
      if (asked !== previewAsked) return;
      preview.sessions = rows;
      preview.error = "";
    } catch (error) {
      if (asked !== previewAsked) return;
      preview.sessions = [];
      preview.error = error.message || "This schedule cannot be used.";
    } finally {
      if (asked === previewAsked) preview.loading = false;
    }
  }, 350);
  // Immediate: this mounts with the event already open, so there is no first change to wait for.
}, { immediate: true });
</script>

<style scoped>
/* THE SCHEDULE. 1rem is 10px in this dashboard. */
.event-days { display: flex; flex-wrap: wrap; gap: .6rem 1.6rem; margin: 0; padding: 0; border: 0; }
.event-days legend { padding: 0; margin-bottom: .6rem; color: var(--muted); font-weight: var(--weight-medium, 500); }
.event-days label { display: inline-flex; align-items: center; gap: .5rem; }
.event-times { display: flex; flex-wrap: wrap; align-items: center; gap: .8rem; }
.event-times-label { flex-basis: 100%; color: var(--muted); font-weight: var(--weight-medium, 500); }
.event-time { display: inline-flex; align-items: center; gap: .4rem; }
.event-time input { width: 13rem; }
.event-preview { display: grid; gap: .6rem; border: 1px solid var(--line); border-radius: var(--radius-md, 10px);
  padding: 1.4rem 1.6rem; background: var(--bg); }
.event-preview ol { margin: 0; padding-left: 2rem; display: grid; gap: .3rem; }
.event-preview .field-note, .event-preview .field-error { margin: 0; }

/* The host's form is a grid, so a bare <button> child would stretch its full width. */
.event-add-session {
  justify-self: start;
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
</style>
