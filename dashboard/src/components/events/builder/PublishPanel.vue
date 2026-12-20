<template>
  <!-- READY TO PUBLISH? (plans/WEBINAR_SALES.md §9.2, mock-up E). The server's checklist, each failure with
       its fix; Preview; Publish and Unpublish. Lifted whole out of the Review step for P6, so the Review
       step of a created webinar and its management screen show ONE panel: the same checks, the same
       buttons, the same half-published note. Everything it does is the builder's (injected). -->
  <div class="webinar-publish">
    <div class="composition-subhead">
      {{ published ? "Published" : "Ready to publish?" }}
      <small>({{ deps.mode === "live" ? "live" : "test" }} mode)</small>
    </div>
    <p v-if="readinessError" class="field-error">{{ readinessError }}</p>
    <ul v-else-if="readiness" class="webinar-checks">
      <li v-for="check in readiness.checks" :key="check.key" :class="{ 'is-failed': !check.ok }">
        <span class="webinar-run-mark" aria-hidden="true">{{ check.ok ? "✓" : "✕" }}</span>
        <span>{{ check.text }}<small v-if="!check.ok && check.fix"> {{ check.fix }}</small>
          <small v-if="check.ok && check.warning" class="webinar-check-warning"> {{ check.warning }}</small></span>
        <button v-if="!check.ok && check.step" type="button" class="secondary-action compact" :disabled="busy"
                @click="goTo(check.step)">Fix</button>
      </li>
    </ul>
    <p v-else class="field-note">Checking…</p>
    <p v-if="halfPublished" class="field-note">
      The webinar is active but its page is not published, so nothing public points at it yet.
    </p>

    <div class="webinar-review-actions">
      <button class="secondary-action" type="button" :disabled="busy || !previewUrl" @click="open(previewUrl)">Preview page</button>
      <button v-if="showSave" class="secondary-action" type="button" :disabled="busy" @click="create">
        {{ working ? "Saving…" : "Save changes" }}
      </button>
      <button v-if="!published" class="primary-action" type="button" :disabled="busy || !readiness?.ready || Boolean(hold)" @click="publish">
        {{ working ? "Working…" : "Publish" }}
      </button>
      <template v-else>
        <button class="secondary-action" type="button" :disabled="!publicUrl" @click="open(publicUrl)">View published page</button>
        <button class="secondary-action danger-action" type="button" :disabled="busy" @click="unpublish">Unpublish</button>
      </template>
    </div>
    <!-- WHY THE LAST PUBLISH OR UNPUBLISH DID NOT HAPPEN, directly under the buttons that were pressed
         (plan §26.17): the server's own sentence, which stays until the action is tried again. -->
    <p v-if="publishError" class="field-error webinar-publish-error" role="alert">{{ publishError }}</p>
    <small v-if="!published && readiness && !readiness.ready" class="field-note">Publish is available when every line is ticked.</small>
    <!-- A recording on another site is not checked by the server. This browser tries it, here, each
         time this step opens; nothing about the result is stored (§25.13). -->
    <p v-if="!published && hold" :class="browserCheck === 'failed' ? 'field-error' : 'field-note'">
      {{ hold }}
      <button v-if="browserCheck === 'failed'" type="button" class="secondary-action compact" @click="tryRecording">Try again</button>
    </p>
  </div>
</template>

<script setup>
import { computed, inject, onBeforeUnmount, ref, watch } from "vue";
import { getPreviewPagesBaseUrl, getStripeMode, getTenantId, getTestPagesHost } from "../../../api/client";
import { isExternalRecording, publishHold } from "../../../composables/webinarBuilder";
import { siteStoreUrl } from "../../../stores/sites";

defineProps({
  // The Review step saves what the steps changed; the management screen has nothing unsaved to save.
  showSave: { type: Boolean, default: false },
});

const {
  state, deps, sites, readiness, readinessError, publishError, working, busy, goTo, create, publish, unpublish,
} = inject("webinarBuilder");

// Does a recording on another site LOAD, in this browser, now? A detached <video> asked for its
// metadata: nothing is shown and nothing is downloaded beyond what the browser needs to answer.
const browserCheck = ref("");
let probe = null;
function stopProbe() {
  if (!probe) return;
  probe.onloadedmetadata = null;
  probe.onerror = null;
  probe.removeAttribute("src");
  probe.load();
  probe = null;
}
function tryRecording() {
  stopProbe();
  if (!isExternalRecording(state)) {
    browserCheck.value = "";
    return;
  }
  browserCheck.value = "checking";
  probe = document.createElement("video");
  probe.preload = "metadata";
  probe.onloadedmetadata = () => { browserCheck.value = "ok"; stopProbe(); };
  probe.onerror = () => { browserCheck.value = "failed"; stopProbe(); };
  probe.src = state.form.video_url;
}
watch(() => state.form.video_url, tryRecording, { immediate: true });
onBeforeUnmount(stopProbe);
const hold = computed(() => publishHold(state, readiness.value, browserCheck.value));

// "Published" is derived from the two documents by the server, never stored (§8.2).
const published = computed(() => Boolean(readiness.value?.published));
const halfPublished = computed(() => readiness.value?.event_status === "active" && readiness.value?.page?.status !== "published");

const publicUrl = computed(() => {
  const site = sites.value.find((row) => row.site_id === state.resources.site_route?.id);
  const base = siteStoreUrl(site);
  return base ? `${base}${String(state.resources.site_route?.slug || "").replace(/^\//, "")}` : "";
});
// The draft's own preview, at the address the Landing Pages screen opens for it.
const previewUrl = computed(() => {
  const page = readiness.value?.page;
  if (!page?.page_id) return "";
  const testHost = getTestPagesHost();
  if (testHost && getStripeMode() === "test" && page.short_code) {
    return `https://${testHost}/${page.status === "published" ? "published" : "preview"}/${encodeURIComponent(page.short_code)}`;
  }
  if (page.status === "published") return publicUrl.value;
  const base = getPreviewPagesBaseUrl();
  const prefix = getStripeMode() === "live" ? "" : "test/";
  return base ? `${base}/preview/${prefix}${encodeURIComponent(getTenantId())}/${encodeURIComponent(page.page_id)}/index.html` : "";
});
function open(url) {
  if (/^https?:\/\//i.test(url)) window.open(url, "_blank", "noopener,noreferrer");
}
</script>

<style scoped>
.webinar-publish { display: grid; gap: 1.2rem; }
.webinar-checks { display: grid; gap: .8rem; margin: 0; padding: 0; list-style: none; }
.webinar-checks li { display: flex; align-items: baseline; gap: 1rem; flex-wrap: wrap; }
.webinar-checks small { color: var(--text-muted); font-size: var(--text-hint); }
.webinar-run-mark { width: 1.6rem; color: var(--text-muted); font-weight: 800; }
.webinar-checks li:not(.is-failed) .webinar-run-mark { color: #16a34a; }
.is-failed .webinar-run-mark { color: #dc2626; }
.webinar-checks li.is-failed > span:nth-child(2) { font-weight: 700; }
.webinar-checks li small { margin-left: .6rem; font-weight: var(--weight-normal, 400); }
.webinar-checks button { margin-left: auto; }
.webinar-checks li small.webinar-check-warning { color: #92400e; }
.webinar-review-actions { display: flex; align-items: center; gap: 1.2rem; flex-wrap: wrap; justify-content: flex-end; }
.webinar-review-actions small { color: var(--text-muted); font-size: var(--text-hint); margin-right: auto; }
.composition-subhead small { color: var(--text-muted); font-weight: var(--weight-normal, 400); }
.webinar-publish-error { margin: 0; text-align: right; }
</style>
