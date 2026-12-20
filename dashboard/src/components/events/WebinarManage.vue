<template>
  <!-- A WEBINAR'S MANAGEMENT SCREEN (plans/WEBINAR_SALES.md §9.1, mock-up E; P6). Where a created webinar
       opens: whether it can be published, what it is made of, its sessions, and how it is doing.

       It adds no second way to do anything. Publishing is the Review step's own panel; each row opens
       the builder step that edits it, or the page's native editor; the sessions are the Events editor's
       list; and every figure is the server's. Presentation only: its words are composables. -->
  <section class="webinar-manage">
    <p class="webinar-manage-lede">
      <span class="composition-tag" :class="published ? 'is-recommended' : 'is-preset'">{{ published ? "Published" : "Draft" }}</span>
      <span class="composition-tag is-optional">{{ deps.mode === "live" ? "Live mode" : "Test mode" }}</span>
      <span>{{ scheduleWords(state.form) }}</span>
      <button type="button" class="secondary-action compact webinar-manage-edit" :disabled="busy" @click="goTo(1)">Edit webinar</button>
    </p>

    <PublishPanel />

    <!-- WHAT IT IS MADE OF: the Review step's own rows, each opening the step that edits it. -->
    <dl class="webinar-manage-rows">
      <div v-for="row in rows" :key="row.key" class="webinar-manage-row">
        <dt>{{ row.label }}</dt>
        <dd>
          <span v-for="(line, index) in row.lines" :key="index" :class="{ 'webinar-manage-sub': index > 0 }">{{ line }}</span>
        </dd>
        <button v-if="row.key === 'page' && state.resources.page?.id" type="button" class="secondary-action compact" :disabled="busy"
                @click="leaveFor('landingPages', { pageId: state.resources.page.id })">Open editor</button>
        <button v-else type="button" class="secondary-action compact" :disabled="busy" @click="goTo(row.step)">Edit</button>
      </div>
    </dl>

    <SessionList :event-id="state.form.event_id" grouped :fallback-currency="currency"
                 @loaded="onSessions" @cancelled="onCancelled" />

    <!-- PERFORMANCE (§9.3): the one panel, also shown in the Advanced Events editor. -->
    <PerformancePanel :performance="performance" :mode="deps.mode" :fallback-currency="currency"
                      :page-id="state.resources.page?.id || ''" />
  </section>
</template>

<script setup>
import { computed, inject, ref } from "vue";
import { reviewRows, scheduleWords } from "../../composables/webinarBuilder";
import { siteStoreUrl } from "../../stores/sites";
import PublishPanel from "./builder/PublishPanel.vue";
import PerformancePanel from "./PerformancePanel.vue";
import SessionList from "./SessionList.vue";

const { state, deps, products, sites, readiness, busy, goTo, leaveFor, adoptEvent } = inject("webinarBuilder");

const published = computed(() => Boolean(readiness.value?.published));
const hostOf = (site) => siteStoreUrl(site).replace(/^https:\/\//, "").replace(/\/$/, "");
const rows = computed(() => reviewRows(state, { products: products.value, sites: sites.value, hostOf }));

// The currency to write money in when no session has been frozen with an offer yet: the room product's
// own standard price, which is what a session would be frozen with.
const currency = computed(() => {
  const product = products.value.find((row) => row.product_id === state.answers.room?.product_id)
    || products.value.find((row) => row.product_id === state.answers.post?.product_id);
  return String(product?.prices?.[0]?.currency || "").toLowerCase();
});

const performance = ref(null);
function onSessions(body) {
  performance.value = body.performance || null;
}
function onCancelled({ body }) {
  adoptEvent(body?.event);
}
</script>

<style scoped>
.webinar-manage { display: grid; gap: 2.4rem; }
.webinar-manage-lede { display: flex; align-items: center; gap: 1rem; flex-wrap: wrap; margin: 0; color: var(--text-muted); }
.webinar-manage-edit { margin-left: auto; }
.webinar-manage-rows { display: grid; margin: 0; }
.webinar-manage-row { display: grid; grid-template-columns: 16rem 1fr auto; align-items: center; gap: 1.2rem;
  padding: 1.2rem 0; border-bottom: 1px solid var(--line); }
.webinar-manage-row:last-child { border-bottom: 0; }
.webinar-manage-row dt { font-weight: 700; }
.webinar-manage-row dd { display: grid; gap: .2rem; margin: 0; min-width: 0; }
.webinar-manage-sub { color: var(--text-muted); font-size: var(--text-hint); }
</style>
