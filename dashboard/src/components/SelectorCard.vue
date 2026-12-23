<!--
  One card for every "pick a thing from a visual grid" surface.

  There were two: the Offers item selector and the Page Ribbon's page picker. The second was written by
  copying the first's CSS classes, and immediately diverged — its images cropped where the original's did
  not, and its title was clipped out of a card whose row heights were sized for a price line it never had.
  That is the duplication pattern this codebase keeps paying for, so the card is a component now.

  The card is the same in both. How a grid LAYS its cards out, and the shape of the picture box, are the
  dialog's (`shared/PickerDialog.vue`, `.picker-dialog-*` in styles.css). An "overlay" variant that laid
  the title over the picture was removed on 2026-12-22 with its only user.

  SAID ALOUD as well as shown: `aria-pressed` carries what the check mark shows. A card that cannot be
  chosen is `aria-disabled`, not `disabled`: a disabled button cannot be reached with the keyboard, so the
  reason it is unavailable could only ever be found with a mouse. It stays reachable, says why, and
  choosing it does nothing.

  Presentational only: it renders, it emits nothing but a click. Selection state, disabled rules and what a
  card MEANS stay with the screen that owns them.
-->
<template>
  <button
    type="button"
    class="selector-card"
    :class="{ selected, disabled }"
    :aria-pressed="selected ? 'true' : 'false'"
    :aria-disabled="disabled ? 'true' : undefined"
    :title="disabledReason || title || fallbackTitle"
    @click="choose"
  >
    <span class="selector-card-media">
      <img v-if="image" :src="image" :alt="title || 'Item image'" />
      <!-- No image: the same id-tinted placeholder ListCard uses, holding whatever glyph the owner
           supplies (a lead-action icon on the Products list, and now here). Falls back to the initial. -->
      <span v-else class="selector-card-initial" :style="idColorStyle(iconColorKey || title)">
        <slot name="icon">{{ initial }}</slot>
      </span>
      <span class="selector-card-check" aria-hidden="true">✓</span>
    </span>

    <span v-if="badge" class="selector-card-badge" :class="badgeClass">{{ badge }}</span>

    <span class="selector-card-body">
      <span class="selector-card-title">{{ title || fallbackTitle }}</span>
      <span v-if="disabled" class="visually-hidden">{{ disabledReason || "Not available" }}</span>
      <!-- The trailing line differs per screen — a price, a slug — so the owner supplies it. -->
      <slot />
    </span>
  </button>
</template>

<script setup>
import { computed } from "vue";
import { idColorStyle } from "../utils/iconColor";

const props = defineProps({
  image: { type: String, default: "" },
  title: { type: String, default: "" },
  fallbackTitle: { type: String, default: "Untitled" },
  badge: { type: String, default: "" },
  badgeClass: { type: String, default: "" },
  selected: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false },
  disabledReason: { type: String, default: "" },
  // Hashed to the placeholder tint, exactly as ListCard does it -- so one product is the same colour in
  // the catalogue list and in the offer selector.
  iconColorKey: { type: String, default: "" },
});

const emit = defineEmits(["choose", "refused"]);

// A card that cannot be chosen still answers a click: with `refused`, so the screen that owns the rule can
// say why where everyone can read it. The tooltip alone needs a mouse and patience.
function choose() {
  emit(props.disabled ? "refused" : "choose");
}

const initial = computed(() => (props.title || props.fallbackTitle || "?").trim().charAt(0).toUpperCase());
</script>
