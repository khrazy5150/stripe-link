<template>
  <div v-if="open" class="modal-backdrop" @click.self="onCancel">
    <section class="modal-card confirm-card" role="dialog" aria-modal="true" :aria-labelledby="titleId">
      <header class="confirm-icon" :class="danger ? 'danger' : 'primary'">{{ glyph }}</header>
      <h2 :id="titleId">{{ title }}</h2>
      <p><slot>{{ message }}</slot></p>
      <!-- Optional, for a question that has to show what it is about (createAsk's `facts`, `lists`,
           `notice`): figures as label and value, things named in a list, and what happens next. -->
      <dl v-if="facts.length" class="confirm-facts">
        <div v-for="fact in facts" :key="fact.label"><dt>{{ fact.label }}</dt><dd>{{ fact.value }}</dd></div>
      </dl>
      <div v-for="list in lists" :key="list.label" class="confirm-list">
        <strong>{{ list.label }}</strong>
        <ul><li v-for="item in list.items" :key="item">{{ item }}</li></ul>
      </div>
      <p v-if="notice" class="confirm-notice">{{ notice }}</p>
      <div class="confirm-actions">
        <button type="button" class="secondary-action" :disabled="busy" @click="onCancel">{{ cancelLabel }}</button>
        <!-- A third answer, only for a question that has one (createAsk's `otherLabel`). -->
        <button v-if="otherLabel" type="button" class="secondary-action" :disabled="busy" @click="$emit('other')">{{ otherLabel }}</button>
        <!-- Nothing to confirm when the dialog is telling, not asking (`acknowledge`): one button, which closes. -->
        <button v-if="!acknowledge" type="button" class="primary-action" :disabled="busy" @click="$emit('confirm')">{{ confirmLabel }}</button>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed } from "vue";

// Reusable confirm dialog matching the app's confirm-card styling (styles.css). Presentational:
// the parent owns the target and the async action, and toggles `open`.
//
//   <ConfirmDialog :open="!!pending" danger title="Delete?" confirm-label="Delete"
//                  :busy="store.saving" @cancel="pending = null" @confirm="doIt">
//     Permanently delete "{{ pending?.name }}"? This cannot be undone.
//   </ConfirmDialog>
const props = defineProps({
  open: { type: Boolean, default: false },
  title: { type: String, default: "Are you sure?" },
  message: { type: String, default: "" },
  confirmLabel: { type: String, default: "Confirm" },
  cancelLabel: { type: String, default: "Cancel" },
  otherLabel: { type: String, default: "" }, // a third answer; none unless given
  danger: { type: Boolean, default: false }, // destructive: red icon + × glyph
  icon: { type: String, default: "" }, // override the default glyph
  busy: { type: Boolean, default: false }, // disable buttons while an async action runs
  facts: { type: Array, default: () => [] }, // [{ label, value }]
  lists: { type: Array, default: () => [] }, // [{ label, items: [text] }]
  notice: { type: String, default: "" },
  // SOMETHING THE TENANT HAS TO BE TOLD AND CAN ONLY ACKNOWLEDGE: an action that was refused, with why and
  // what did not happen. The same card with one button (`cancelLabel`, e.g. "Close") and nothing to
  // confirm. Not a second dialog component: there is one, and this is it (CLAUDE.md "Dashboard dialogs").
  acknowledge: { type: Boolean, default: false },
});
const emit = defineEmits(["confirm", "cancel", "other", "update:open"]);

const titleId = `confirm-title-${Math.random().toString(36).slice(2)}`;
const glyph = computed(() => props.icon || (props.danger ? "×" : "↺"));

function onCancel() {
  emit("cancel");
  emit("update:open", false);
}
</script>
