<template>
  <section class="wizard-panel">
    <p class="wizard-lede">
      {{ state.created ? "This is what is set up." : "Here is what will be set up. Nothing is published yet." }}
    </p>

    <!-- EVERYTHING, IN WORDS (§8.1), each thing marked New or Existing. -->
    <dl class="webinar-review">
      <div v-for="row in rows" :key="row.key" class="webinar-review-row">
        <dt>{{ row.label }}</dt>
        <dd>
          <span v-for="(line, index) in row.lines" :key="index" :class="{ 'webinar-review-sub': index > 0 }">{{ line }}</span>
        </dd>
        <span v-if="row.tag" class="composition-tag" :class="row.tag === 'New' ? 'is-recommended' : 'is-preset'">{{ row.tag }}</span>
        <button type="button" class="link-action" :disabled="busy" @click="goTo(row.step)">Edit</button>
      </div>
    </dl>

    <!-- THE RUN (§15.3-3): one line per thing made, ticked as its endpoint answers. A line that fails
         says why and offers to carry on from it; lines already ticked are not repeated. -->
    <ul v-if="working || state.failed || (!state.created && lines.some((line) => line.done))" class="webinar-run">
      <li v-for="line in lines" :key="line.key"
          :class="{ 'is-done': line.done, 'is-failed': state.failed?.step === line.key, 'is-running': state.running === line.key }">
        <span class="webinar-run-mark" aria-hidden="true">{{ line.done ? "✓" : state.failed?.step === line.key ? "✕" : "·" }}</span>
        <span>{{ line.label }} <small>({{ line.origin }})</small></span>
        <small v-if="state.failed?.step === line.key" class="field-error">{{ state.failed.message }}</small>
        <small v-else-if="state.running === line.key">Working…</small>
      </li>
    </ul>
    <p v-if="state.failed && !lines.some((line) => line.key === state.failed.step)" class="field-error">{{ state.failed.message }}</p>

    <div v-if="!state.created" class="webinar-review-actions">
      <button class="primary-action" type="button" :disabled="busy" @click="create">
        {{ working ? "Creating…" : state.failed ? "Try again" : "Create as draft" }}
      </button>
      <small v-if="state.failed">Carries on from the line that failed. Nothing already made is made twice.</small>
    </div>

    <!-- CREATED. Publishing is its own decision, and the checklist is the server's (§9.2, §15.3-8).
         The same panel heads the management screen (builder/PublishPanel.vue). -->
    <PublishPanel v-else show-save />
  </section>
</template>

<script setup>
import { computed, inject } from "vue";
import { reviewRows, runLines } from "../../../composables/webinarBuilder";
import { siteStoreUrl } from "../../../stores/sites";
import PublishPanel from "./PublishPanel.vue";

const { state, products, sites, working, busy, goTo, create } = inject("webinarBuilder");

const hostOf = (site) => siteStoreUrl(site).replace(/^https:\/\//, "").replace(/\/$/, "");
const rows = computed(() => reviewRows(state, { products: products.value, sites: sites.value, hostOf }));
const lines = computed(() => runLines(state));
</script>

<style scoped>
.webinar-review { display: grid; margin: 0; }
.webinar-review-row { display: grid; grid-template-columns: 16rem 1fr auto auto; align-items: center; gap: 1.2rem;
  padding: 1.2rem 0; border-bottom: 1px solid var(--line); }
.webinar-review-row:last-child { border-bottom: 0; }
.webinar-review-row dt { font-weight: 700; }
.webinar-review-row dd { display: grid; gap: .2rem; margin: 0; min-width: 0; }
.webinar-review-sub { color: var(--text-muted); font-size: var(--text-hint); }
.webinar-run { display: grid; gap: .8rem; margin: 0; padding: 0; list-style: none; }
.webinar-run li { display: flex; align-items: baseline; gap: 1rem; flex-wrap: wrap; }
.webinar-run small { color: var(--text-muted); font-size: var(--text-hint); }
.webinar-run-mark { width: 1.6rem; color: var(--text-muted); font-weight: 800; }
.is-done .webinar-run-mark { color: #16a34a; }
.is-failed .webinar-run-mark { color: #dc2626; }
.webinar-review-actions { display: flex; align-items: center; gap: 1.2rem; flex-wrap: wrap; justify-content: flex-end; }
.webinar-review-actions small { color: var(--text-muted); font-size: var(--text-hint); margin-right: auto; }
</style>
