<template>
  <section class="wizard-panel">
    <p class="wizard-lede">Where should people register?</p>
    <!-- After creation the page and its address belong to the Landing Page editor and the Sites screen:
         shown here as they are, changed there. -->
    <template v-if="state.created">
      <p class="field-note">
        {{ address || "This page has no address yet." }}
      </p>
      <p class="field-note">
        The page exists, so its address and look are changed where every page's are.
        <button type="button" class="link-action" @click="leaveFor('landingPages', { pageId: state.resources.page?.id })">
          Open the Landing Page editor
        </button>
      </p>
    </template>
    <template v-else>
      <div class="wizard-choice-list">
        <WizardChoiceCard v-for="site in sites" :key="site.site_id" :title="site.name || 'Untitled Site'"
                          :description="host(site)" :selected="!creating && state.answers.page.site_id === site.site_id"
                          @select="choose(site)" />
        <WizardChoiceCard title="+ New Site" description="Create a new website to hold this page."
                          :selected="creating" @select="openCreate" />
      </div>
      <div v-if="creating || !sites.length" class="wizard-inline-site-create">
        <label class="offer-field">
          <span>Site name</span>
          <input v-model.trim="newName" type="text" placeholder="My Shop" />
        </label>
        <StoreAddressField v-model="newSubdomain" v-model:available="available" v-model:normalized="normalized"
                           :name="newName" :hosting-domain="sitesStore.hostingDomain || 'jbay.uk'"
                           label="Store address" placeholder="my-shop" />
        <button type="button" class="secondary-action" :disabled="!newSubdomain || !available || making" @click="createSite">
          {{ making ? "Creating…" : "Create Site" }}
        </button>
        <p v-if="siteError" class="field-error">{{ siteError }}</p>
      </div>

      <div class="offer-two-column">
        <label class="offer-field">
          <span>Page address</span>
          <input v-model.trim="state.answers.page.slug" type="text" :placeholder="suggested" />
          <small>{{ address }}</small>
        </label>
        <label class="offer-field">
          <span>Look</span>
          <select v-model="state.answers.page.preset">
            <option v-for="option in universalBundlePresets" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>
      </div>
      <p class="field-note">
        The page is created as a draft. You can preview it after this step and change anything in the
        Landing Page editor.
      </p>
    </template>
  </section>
</template>

<script setup>
import { computed, inject, ref } from "vue";
import { DEFAULT_PRESET } from "../../../composables/pageDocument";
import { universalBundlePresets } from "../../../composables/pagePresets";
import { pageSlug } from "../../../composables/webinarBuilder";
import { useProfileStore } from "../../../stores/profile";
import { siteStoreUrl, useSitesStore } from "../../../stores/sites";
import StoreAddressField from "../../StoreAddressField.vue";
import WizardChoiceCard from "../../shared/WizardChoiceCard.vue";

const { state, sites, leaveFor } = inject("webinarBuilder");
const sitesStore = useSitesStore();
const profileStore = useProfileStore();

// Only while the page is still to be made: on a webinar that exists this step shows the page and changes
// nothing, and an answer written here would read as an unsaved change on a step the tenant only walked past.
if (!state.created && !state.answers.page.preset) state.answers.page.preset = DEFAULT_PRESET;
// One Site and nothing chosen yet: it is the answer.
if (!state.answers.page.site_id && sites.value.length === 1) state.answers.page.site_id = sites.value[0].site_id;

const creating = ref(false);
const making = ref(false);
const newName = ref("");
const newSubdomain = ref("");
const available = ref(false);
const normalized = ref("");
const siteError = ref("");

function host(site) {
  return siteStoreUrl(site).replace(/^https:\/\//, "").replace(/\/$/, "");
}
const suggested = computed(() => pageSlug({ answers: { page: { slug: "" } }, form: state.form }));
const address = computed(() => {
  const site = sites.value.find((row) => row.site_id === (state.resources.site_route?.id || state.answers.page.site_id));
  const slug = state.created ? String(state.resources.site_route?.slug || "").replace(/^\//, "") : pageSlug(state);
  return site && slug ? `${host(site)}/${slug}` : "";
});

function choose(site) {
  creating.value = false;
  state.answers.page.site_id = site.site_id;
}
function openCreate() {
  creating.value = true;
  if (!newName.value) newName.value = profileStore.business?.name || "";
}
async function createSite() {
  siteError.value = "";
  making.value = true;
  try {
    const business = { ...(profileStore.business || {}), name: newName.value || profileStore.business?.name };
    const site = await sitesStore.createDefault([], business, normalized.value || newSubdomain.value);
    state.answers.page.site_id = site.site_id;
    creating.value = false;
  } catch (problem) {
    siteError.value = problem.message || "Failed to create the Site.";
  } finally {
    making.value = false;
  }
}
</script>
