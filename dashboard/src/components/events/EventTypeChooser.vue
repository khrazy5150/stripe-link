<template>
  <!-- The chooser behind "+ Create Event" (plans/WEBINAR_SALES.md §8.1). Three ways in, one screen each:
       the builder, or today's editor opened on Live or as it is. -->
  <div class="modal-backdrop" @click.self="$emit('cancel')">
    <section class="modal-card event-chooser-modal" role="dialog" aria-modal="true" aria-labelledby="eventChooserTitle">
      <header class="modal-card-header">
        <h2 id="eventChooserTitle">Create New Event</h2>
        <button type="button" class="modal-close" aria-label="Close" @click="$emit('cancel')">×</button>
      </header>
      <div class="product-create-body">
        <p class="wizard-lede">What type of event would you like to create?</p>
        <div class="wizard-choice-list">
          <WizardChoiceCard v-for="choice in CHOICES" :key="choice.kind" :title="choice.title"
                            :description="choice.description" :selected="kind === choice.kind"
                            @select="kind = choice.kind" />
        </div>
        <footer class="product-modal-footer">
          <button class="secondary-action" type="button" @click="$emit('cancel')">Cancel</button>
          <button class="primary-action" type="button" @click="$emit('choose', kind)">Continue</button>
        </footer>
      </div>
    </section>
  </div>
</template>

<script setup>
import { ref } from "vue";
import WizardChoiceCard from "../shared/WizardChoiceCard.vue";

defineEmits(["choose", "cancel"]);

const CHOICES = [
  { kind: "live", title: "Live Event",
    description: "Host a live session on Zoom, Google Meet or another meeting platform." },
  { kind: "webinar", title: "Automated Webinar",
    description: "Turn a recorded presentation into scheduled sessions people register for, with an optional offer." },
  { kind: "advanced", title: "Advanced Setup", description: "Configure an event by hand in the Events editor." },
];
const kind = ref("webinar");
</script>

<style scoped>
.event-chooser-modal { width: min(100%, 62rem); }
</style>
