<template>
  <section class="wizard-panel">
    <p class="wizard-lede">What do people give you to register?</p>
    <label class="webinar-check"><input type="checkbox" checked disabled /> Full name (required)</label>
    <label class="webinar-check"><input type="checkbox" checked disabled /> Email address (required)</label>

    <div v-if="recurring" class="offer-two-column">
      <label class="offer-field">
        <span>Seats per session <small>(0 = unlimited)</small></span>
        <input v-model.number="state.form.seat_limit" type="number" min="0" step="1" />
      </label>
      <label class="offer-field">
        <span>Upcoming sessions shown</span>
        <select v-model.number="state.form.sessions_shown">
          <option v-for="n in 5" :key="n" :value="n">{{ n }}</option>
        </select>
      </label>
    </div>
    <p v-else class="field-note">
      This webinar runs on dates you picked, so each session's seats are set beside its date on the previous step.
    </p>

    <label class="offer-field">
      <span>Registration button</span>
      <input v-model.trim="state.answers.button_label" type="text" maxlength="40" />
    </label>
    <p class="field-note">
      Each person who registers gets a confirmation with a calendar invitation and their own link to the
      webinar, then a reminder a day before and an hour before.
    </p>
  </section>
</template>

<script setup>
import { computed, inject } from "vue";
import { isRecurringForm } from "../../../composables/eventForm";

const { state } = inject("webinarBuilder");
const recurring = computed(() => isRecurringForm(state.form));
</script>

<style scoped>
.webinar-check { display: flex; align-items: center; gap: .8rem; color: var(--text-muted); }
</style>
