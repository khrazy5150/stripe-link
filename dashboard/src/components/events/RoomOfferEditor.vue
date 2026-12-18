<template>
  <slot name="picker"></slot>
  <template v-if="active">
    <div class="offer-two-column">
      <label class="offer-field">
        <span>Show it after</span>
        <span class="event-reveal">
          <input v-model.number="offer.minutes" type="number" min="0" step="1" aria-label="Minutes" />
          <span>min</span>
          <input v-model.number="offer.seconds" type="number" min="0" max="59" step="1" aria-label="Seconds" />
          <span>sec</span>
        </span>
        <small v-if="reveal" class="field-error">{{ reveal }}</small>
        <small v-else>Counted from the start of the recording. 0 shows it from the first second.</small>
      </label>
      <label class="offer-field">
        <span>Button text</span>
        <input v-model.trim="offer.button_label" type="text" maxlength="40" placeholder="Get it now" />
        <small>Optional.</small>
      </label>
    </div>
    <!-- THE CLOCK (P2). A number of minutes, counted from the moment the offer appears, during
         which the room sells the product's flash sale price. Whether the product HAS such a price
         is the server's to say at save; this form checks only that the time fits the recording. -->
    <label class="offer-field">
      <span>Limited-time price</span>
      <span class="event-reveal">
        <input v-model.number="offer.flash_minutes" type="number" min="0" step="1" aria-label="Minutes at the limited-time price" />
        <span>min after it appears</span>
      </span>
      <small v-if="flash" class="field-error">{{ flash }}</small>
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
    <slot name="after"></slot>
  </template>
</template>

<script setup>
/**
 * WHAT THE ROOM SELLS, and when (plans/WEBINAR_SALES.md §6.1, §8.4): the moment the offer appears, its
 * button, and how long the limited-time price runs. Used by the Events editor and the Webinar Builder.
 *
 * WHAT is sold is the host's to choose, in the `picker` slot: the Events editor lists offers there, the
 * builder a product. Whether it CAN be sold from a room is decided by the server at save; this checks
 * only what a form can know, the timing against the recording's length.
 *
 * Mutates the room-offer form it is given (`roomOfferForm` in composables/eventForm.js); the host saves.
 * Several root nodes on purpose: each field is a direct child of the host's form grid.
 */
import { computed } from "vue";
import { flashProblem, revealProblem } from "../../composables/eventForm";

const props = defineProps({
  // {offer_id, minutes, seconds, button_label, flash_minutes}
  offer: { type: Object, required: true },
  // The recording's length in SECONDS (recording.js `formSeconds`); 0 or absent means it is not known,
  // and nothing is checked against it.
  lengthSeconds: { type: [Number, String], default: 0 },
  // Whether there is an offer to time. The timing fields, and the `after` slot, show only then.
  active: { type: Boolean, default: false },
});

const reveal = computed(() => revealProblem(props.offer, props.lengthSeconds, { active: props.active }));
const flash = computed(() => flashProblem(props.offer, props.lengthSeconds, { active: props.active }));
</script>

<style scoped>
/* 1rem is 10px in this dashboard. */
.event-reveal { display: flex; align-items: center; gap: .8rem; }
.event-reveal input { width: 8rem; }
.event-terms-note { margin: 0 0 1.6rem; color: var(--muted); font-size: 1.3rem; line-height: 1.5; }
</style>
