<template>
  <!-- A WEBINAR'S PERFORMANCE (plans/WEBINAR_SALES.md §9.3; P6): the heading, the figures and the notes
       under them. ONE panel, on the webinar's management screen and in the Advanced Events editor above
       its sessions (author, 2026-12-20), so the two ways into a webinar show the same analytics.

       It fetches nothing of the figures: `performance` is the event's, from the sessions answer the
       session list beside it already loaded (GET /events/{id}/sessions). Test and live are never shown
       together: these are the mode the dashboard is in. -->
  <div class="performance-panel">
    <div class="composition-subhead">
      Performance <small>({{ mode === "live" ? "live" : "test" }} mode)</small>
    </div>
    <p v-if="!performance" class="field-note">Loading…</p>
    <template v-else>
      <PerformanceFigures :performance="performance" :fallback-currency="fallbackCurrency" />
      <p class="field-note performance-panel-note">
        Sales from the replay and right after registering are counted separately from the scheduled session.
        <template v-if="visits"> {{ visits }}.</template>
      </p>
    </template>
  </div>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { apiRequest } from "../../api/client";
import { visitsText } from "../../composables/webinarManage";
import PerformanceFigures from "./PerformanceFigures.vue";

const props = defineProps({
  performance: { type: Object, default: null },
  mode: { type: String, default: "test" },
  fallbackCurrency: { type: String, default: "" },
  // The webinar's landing page, when the caller knows it: its visits are shown beside the figures.
  pageId: { type: String, default: "" },
});

// THE PAGE'S VISITS, under their own label and never as a rate (decision I, §15.2). Read from the Landing
// Pages listing, which already carries them; absent rather than zero when it cannot be read.
const visits = ref("");
onMounted(async () => {
  if (!props.pageId) return;
  try {
    const body = await apiRequest("/pages");
    const page = (body.pages || []).find((row) => row.page_id === props.pageId);
    if (page?.analytics_summary?.views !== undefined) visits.value = visitsText(page.analytics_summary.views);
  } catch {
    visits.value = "";
  }
});
</script>

<style scoped>
.composition-subhead small { color: var(--muted); font-weight: var(--weight-normal, 400); }
.performance-panel-note { margin: 1.6rem 0 0; color: var(--muted); }
</style>
