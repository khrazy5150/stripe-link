<!--
  THE dialog for "choose from a grid of cards" (plans/WEBINAR_SALES.md §26.115).

  There were two, written out in full on two screens: the Page Ribbon's page picker and the Offers item
  picker. The first was corrected on 2026-12-22 (its cards had been squeezed to 48px by a grid that shrank
  its rows) and the second, which had the same grid, went on squeezing. So the corrected layout is HERE
  now, once, and both screens use it. Its rules are `.picker-dialog-*` in styles.css.

  WHAT IT IS: the frame and the mechanics. Backdrop, heading, close button, search field, one scrolling
  grid, footer; Escape, where focus goes on opening and on closing, and Tab staying inside.

  WHAT IT IS NOT: it does not know what is being chosen. It filters nothing, holds no selection, reads no
  store and applies nothing. The owner passes the search STRING and filters its own list; passes its own
  cards, each marked `selected` or `disabled` by the owner's rules; and passes its own footer buttons.
  One choice or many, taken at once or on "Apply", is therefore the owner's, and is not a mode of this
  component: a `multiple` prop would have moved the draft set and the compatibility rule in here.

  The owner mounts it with `v-if`, so mounting is opening and unmounting is closing.
-->
<template>
  <div class="modal-backdrop offer-selector-backdrop" @click.self="$emit('close')">
    <section
      ref="dialog"
      class="modal-card picker-dialog"
      role="dialog"
      aria-modal="true"
      :aria-labelledby="titleId"
      @keydown.esc.stop.prevent="$emit('close')"
      @keydown.tab="keepFocusInside"
    >
      <header class="modal-card-header">
        <h2 :id="titleId">{{ title }}</h2>
        <button type="button" class="modal-close" :aria-label="closeLabel" @click="$emit('close')">×</button>
      </header>

      <div class="picker-dialog-search">
        <input
          ref="searchField"
          v-model="typed"
          class="offer-product-search"
          type="search"
          :placeholder="searchPlaceholder"
          :aria-label="searchLabel || searchPlaceholder"
        />
      </div>

      <!-- The owner's banners and loading line. They stay put: only the cards scroll. -->
      <div v-if="$slots.status" class="picker-dialog-status"><slot name="status" /></div>

      <div v-if="empty" class="selector-load-state picker-dialog-empty"><slot name="empty" /></div>
      <!-- The shape of the picture box and the widest column count are the grid's, set here once. -->
      <div
        v-else
        class="picker-dialog-grid"
        :class="{ 'is-four': Number(columns) === 4 }"
        :style="{ '--picker-media-ratio': mediaRatio }"
      >
        <slot />
      </div>

      <footer class="modal-footer"><slot name="footer" /></footer>
    </section>
  </div>
</template>

<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";

const props = defineProps({
  title: { type: String, required: true },
  // The heading's id, for aria-labelledby. The owner names it, so two dialogs never share one.
  titleId: { type: String, required: true },
  closeLabel: { type: String, default: "Close" },
  // The owner's search string. This component only carries it: the owner filters its own list.
  search: { type: String, default: "" },
  searchPlaceholder: { type: String, default: "Search..." },
  searchLabel: { type: String, default: "" },
  // True when there are no cards to draw; the `empty` slot says why, in the owner's words.
  empty: { type: Boolean, default: false },
  // The picture box of every card, as a CSS ratio. The picture is always shown whole inside it.
  mediaRatio: { type: String, default: "16 / 9" },
  // The most columns, where there is room: 3 or 4. Narrower windows use the same steps either way.
  columns: { type: Number, default: 3 },
});

const emit = defineEmits(["close", "update:search"]);

// What is in the field, spaces and all; the owner gets it trimmed, as `v-model.trim` gave it before. The
// field is not bound straight to the trimmed string, or a space typed between two words would be taken
// back out as it was typed.
const typed = ref(props.search);
watch(typed, (value) => emit("update:search", value.trim()));
// The owner may clear or set the search itself (it does when the dialog opens).
watch(() => props.search, (value) => { if (value !== typed.value.trim()) typed.value = value; });

const dialog = ref(null);
const searchField = ref(null);
// Whatever had focus when the dialog opened: the button that opened it.
let opener = null;

function focusable() {
  if (!dialog.value) return [];
  // A card that cannot be chosen is `aria-disabled`, not `disabled`, so it stays in this list: a keyboard
  // user can reach it and hear why.
  return [...dialog.value.querySelectorAll("button, input, select, textarea, a[href], [tabindex]:not([tabindex='-1'])")]
    .filter((el) => !el.disabled && el.getClientRects().length);
}

// Tab from the last control goes to the first and Shift+Tab from the first to the last, so focus never
// reaches the screen underneath, which a sighted user cannot see or use while the dialog is open.
function keepFocusInside(event) {
  const items = focusable();
  if (!items.length) return;
  const first = items[0];
  const last = items[items.length - 1];
  const inside = dialog.value.contains(document.activeElement);
  if (event.shiftKey && (document.activeElement === first || !inside)) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && (document.activeElement === last || !inside)) {
    event.preventDefault();
    first.focus();
  }
}

onMounted(async () => {
  opener = document.activeElement;
  await nextTick();
  searchField.value?.focus();
});

onBeforeUnmount(() => {
  // Back to the button that opened it, if that button is still on the screen.
  if (opener && typeof opener.focus === "function" && document.contains(opener)) opener.focus();
  opener = null;
});
</script>
