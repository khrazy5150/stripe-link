<template>
  <div class="modal-backdrop" @click.self="close">
    <section class="modal-card social-wizard" role="dialog" aria-modal="true" aria-labelledby="social-wizard-title">
      <header class="social-wizard-head">
        <h2 id="social-wizard-title">{{ title }}</h2>
        <ol class="social-wizard-steps" aria-label="Progress">
          <li v-for="(label, index) in STEP_LABELS" :key="label" :class="{ current: index === stepIndex, done: index < stepIndex }">
            {{ label }}
          </li>
        </ol>
      </header>

      <p v-if="error" class="keys-status-banner error" role="alert">{{ error }}</p>

      <!-- 1. Site -->
      <div v-if="step === 'site'" class="social-wizard-body">
        <p>Which business is this social account for? Posts about that Site's offers can go to it.</p>
        <label class="social-field">
          Site
          <select v-model="siteId">
            <option v-for="site in sites" :key="site.site_id" :value="site.site_id">{{ siteName(site) }}</option>
          </select>
        </label>
        <div class="ci-actions">
          <button type="button" class="secondary-action" @click="close">Cancel</button>
          <button type="button" class="primary-action" :disabled="!siteId" @click="step = 'choose'">Next</button>
        </div>
      </div>

      <!-- 2. Reuse an account, or add one. Linking is not reconnecting: one account can serve several Sites and
           still counts once against the plan (§6.6 step 2). -->
      <div v-else-if="step === 'choose'" class="social-wizard-body">
        <template v-if="otherAccounts.length">
          <p>Use an account you've already connected for another Site? It will serve both, and it still counts as one account.</p>
          <ul class="social-account-list">
            <li v-for="account in otherAccounts" :key="account.account_id">
              <span class="social-account-name"><strong>{{ networkLabel(account.network) }}</strong> @{{ account.username || account.nickname }}</span>
              <button type="button" class="secondary-action" :disabled="busy" @click="reuse(account)">Use for {{ currentSiteName }}</button>
            </li>
          </ul>
        </template>
        <p v-else>Connect a social account to {{ currentSiteName }}.</p>
        <p class="social-allowance">{{ allowanceText }}</p>
        <div class="ci-actions">
          <button type="button" class="secondary-action" @click="sites.length > 1 ? step = 'site' : close()">Back</button>
          <button type="button" class="primary-action" :disabled="!allowance.allowed" @click="step = 'platform'">
            Connect a new account
          </button>
        </div>
      </div>

      <!-- 3a. Platform -->
      <div v-else-if="step === 'platform'" class="social-wizard-body">
        <p>Choose the platform.</p>
        <div class="social-platform-grid">
          <button v-for="entry in catalogue" :key="entry.network" type="button" class="social-platform"
                  :class="{ selected: network === entry.network }" @click="pick(entry)">
            {{ entry.label }}
          </button>
        </div>
        <div class="ci-actions">
          <button type="button" class="secondary-action" @click="step = 'choose'">Back</button>
        </div>
      </div>

      <!-- 3b. Before you start, in the platform's own words. -->
      <div v-else-if="step === 'prepare'" class="social-wizard-body">
        <div class="ci-checklist">
          <p class="ci-checklist-title">Before you connect {{ chosen.label }}, have these ready:</p>
          <ul><li v-for="line in chosen.requirements" :key="line">✓ {{ line }}</li></ul>
          <p v-if="chosen.help_url"><a :href="chosen.help_url" target="_blank" rel="noopener noreferrer">How to set this up on {{ chosen.label }}</a></p>
        </div>
        <template v-if="chosen.method === 'app_password'">
          <label class="social-field">Bluesky handle
            <input v-model.trim="handle" type="text" autocomplete="off" placeholder="yourname.bsky.social" />
          </label>
          <label class="social-field">App password
            <input v-model.trim="appPassword" type="password" autocomplete="off" placeholder="xxxx-xxxx-xxxx-xxxx" />
          </label>
          <p class="ci-reassure">We pass the app password to our publishing partner and never store it. You can revoke it in Bluesky at any time.</p>
        </template>
        <p v-else class="ci-reassure">
          You'll sign in on {{ chosen.label }}'s own page, approve posting, and come straight back here.
          <template v-if="chosen.picks_page"> Then you'll choose which page to post as.</template>
        </p>
        <div class="ci-actions">
          <button type="button" class="secondary-action" :disabled="busy" @click="step = 'platform'">Back</button>
          <button v-if="chosen.method === 'app_password'" type="button" class="primary-action"
                  :disabled="busy || !handle || !appPassword" @click="submitBluesky">
            {{ busy ? "Connecting…" : "Connect Bluesky" }}
          </button>
          <button v-else type="button" class="primary-action" :disabled="busy" @click="signIn">
            {{ busy ? `Opening ${chosen.label}…` : `Continue to ${chosen.label}` }}
          </button>
        </div>
      </div>

      <!-- 4. Back from signing in. -->
      <div v-else-if="step === 'returning'" class="social-wizard-body">
        <p role="status">Finishing the connection…</p>
      </div>

      <!-- 5. Facebook / LinkedIn: which page to post as. -->
      <div v-else-if="step === 'pages'" class="social-wizard-body">
        <p>Choose the page{{ pages.length > 1 ? "s" : "" }} to post as. Each page counts as one connected account.</p>
        <ul class="social-account-list">
          <li v-for="page in pages" :key="page.id">
            <label><input v-model="pageIds" type="checkbox" :value="page.id" /> {{ page.name }}<span v-if="page.username"> · @{{ page.username }}</span></label>
          </li>
        </ul>
        <div class="ci-actions">
          <button type="button" class="secondary-action" :disabled="busy" @click="close">Cancel</button>
          <button type="button" class="primary-action" :disabled="busy || !pageIds.length" @click="submitPages">
            {{ busy ? "Connecting…" : "Connect" }}
          </button>
        </div>
      </div>

      <!-- 6. Link to Sites, then the one profile fix we can be specific about. -->
      <div v-else-if="step === 'done'" class="social-wizard-body">
        <p v-for="account in connected" :key="account.account_id" class="keys-status-banner success">
          {{ networkLabel(account.network) }} @{{ account.username || account.nickname }} is connected.
        </p>
        <template v-if="sites.length > 1">
          <p>Which Sites should {{ connected.length > 1 ? "these accounts" : "this account" }} post for?</p>
          <ul class="social-account-list">
            <li v-for="site in sites" :key="site.site_id">
              <label><input v-model="linkedSites" type="checkbox" :value="site.site_id" /> {{ siteName(site) }}</label>
            </li>
          </ul>
        </template>
        <div v-if="bioUrl" class="ci-checklist">
          <p class="ci-checklist-title">One thing that helps people find you:</p>
          <p>Put your store's link in your {{ networkLabel(connected[0]?.network) }} profile, so a visitor can go straight from a post to buying.</p>
          <p class="social-copy-row"><code>{{ bioUrl }}</code>
            <button type="button" class="secondary-action" @click="copyBio">{{ copied ? "Copied" : "Copy link" }}</button>
          </p>
        </div>
        <div class="ci-actions">
          <button type="button" class="primary-action" :disabled="busy" @click="saveLinks">Done</button>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import {
  chooseSocialPages, connectBluesky, finishSocialConnect, linkAccountSites, networkLabel, startSocialConnect,
} from "../api/socialAccounts";
import { siteStoreUrl } from "../stores/sites";

const props = defineProps({
  sites: { type: Array, default: () => [] },
  initialSiteId: { type: String, default: "" },
  overview: { type: Object, default: () => ({}) },
  // Set when the dashboard was opened by a return from a platform's sign-in.
  returned: { type: Object, default: null },
  // Set to sign an existing account in again; skips straight to the platform's checklist.
  reconnect: { type: Object, default: null },
});
const emit = defineEmits(["close", "changed"]);

const STEP_LABELS = ["Site", "Account", "Platform", "Sign in", "Finish"];
const STEP_INDEX = { site: 0, choose: 1, platform: 2, prepare: 2, returning: 3, pages: 3, done: 4 };

const step = ref(props.sites.length > 1 && !props.initialSiteId ? "site" : "choose");
const siteId = ref(props.initialSiteId || props.sites[0]?.site_id || "");
const network = ref("");
const handle = ref("");
const appPassword = ref("");
const busy = ref(false);
const error = ref("");
const pages = ref([]);
const pageIds = ref([]);
const state = ref("");
const session = ref("");
const connected = ref([]);
const linkedSites = ref([]);
const copied = ref(false);

const catalogue = computed(() => props.overview?.catalogue || []);
const allowance = computed(() => props.overview?.allowance || { allowed: false });
const otherAccounts = computed(() => (props.overview?.accounts || [])
  .filter((account) => !(account.site_ids || []).includes(siteId.value)));
const chosen = computed(() => catalogue.value.find((entry) => entry.network === network.value) || {});
const stepIndex = computed(() => STEP_INDEX[step.value] ?? 0);
const currentSite = computed(() => props.sites.find((site) => site.site_id === siteId.value));
const currentSiteName = computed(() => siteName(currentSite.value));
const title = computed(() => (props.reconnect ? `Reconnect ${networkLabel(props.reconnect.network)}` : "Connect a social account"));
const bioUrl = computed(() => siteStoreUrl(props.sites.find((site) => linkedSites.value.includes(site.site_id))));
const allowanceText = computed(() => {
  const a = allowance.value;
  if (a.allowance === null || a.allowance === undefined) return "";
  if (!a.allowed) return a.message || "You've connected every account your plan includes.";
  return `${a.connected} of ${a.allowance} connected accounts used.`;
});

function siteName(site) {
  return site?.organization?.name || site?.name || site?.site_id || "";
}

function fail(err, fallback) {
  error.value = err?.message || fallback;
}

function close() {
  emit("close");
}

function pick(entry) {
  network.value = entry.network;
  error.value = "";
  step.value = "prepare";
}

async function reuse(account) {
  busy.value = true;
  error.value = "";
  try {
    await linkAccountSites(account.account_id, [...(account.site_ids || []), siteId.value]);
    emit("changed");
    close();
  } catch (err) {
    fail(err, "Could not link that account.");
  } finally {
    busy.value = false;
  }
}

async function signIn() {
  busy.value = true;
  error.value = "";
  try {
    const result = await startSocialConnect({
      network: network.value, siteId: siteId.value, reconnect: props.reconnect?.account_id,
    });
    // Same tab, like Stripe Connect: the platform sends the tenant back to this dashboard, which reopens the
    // wizard from `?social_state=`. The service holds the Site and network meanwhile.
    window.location.assign(result.auth_url);
  } catch (err) {
    fail(err, "Could not start the connection.");
    busy.value = false;
  }
}

async function submitBluesky() {
  busy.value = true;
  error.value = "";
  try {
    const result = await connectBluesky({ handle: handle.value, appPassword: appPassword.value, siteId: siteId.value });
    appPassword.value = "";
    showDone(result.accounts || []);
  } catch (err) {
    fail(err, "Bluesky could not be connected.");
  } finally {
    busy.value = false;
  }
}

async function finishReturn() {
  const back = props.returned;
  step.value = "returning";
  if (back.failed) {
    error.value = back.message || "The sign-in was cancelled or did not finish. You can try again.";
    step.value = "platform";
    return;
  }
  state.value = back.state;
  session.value = back.session;
  try {
    const result = await finishSocialConnect({ state: back.state, accountId: back.accountId, session: back.session });
    if (result.pages) {
      pages.value = result.pages;
      pageIds.value = result.pages.length === 1 ? [result.pages[0].id] : [];
      step.value = "pages";
      return;
    }
    showDone(result.accounts || []);
  } catch (err) {
    fail(err, "Could not finish the connection.");
    step.value = "choose";
  }
}

async function submitPages() {
  busy.value = true;
  error.value = "";
  try {
    const result = await chooseSocialPages({ state: state.value, session: session.value, pageIds: pageIds.value });
    showDone(result.accounts || []);
  } catch (err) {
    fail(err, "Could not connect those pages.");
  } finally {
    busy.value = false;
  }
}

function showDone(accounts) {
  connected.value = accounts;
  const links = new Set(accounts.flatMap((account) => account.site_ids || []));
  // After a sign-in the page reloaded, so the Site picked before it is gone from here; the service kept it
  // and it is already in `site_ids`. Adding the screen's current Site would link one the tenant never chose.
  if (siteId.value && !props.returned) links.add(siteId.value);
  linkedSites.value = [...links];
  step.value = "done";
  emit("changed");
}

async function saveLinks() {
  busy.value = true;
  error.value = "";
  try {
    await Promise.all(connected.value
      .filter((account) => String([...(account.site_ids || [])].sort()) !== String([...linkedSites.value].sort()))
      .map((account) => linkAccountSites(account.account_id, linkedSites.value)));
    emit("changed");
    close();
  } catch (err) {
    fail(err, "Could not save which Sites this account posts for.");
  } finally {
    busy.value = false;
  }
}

async function copyBio() {
  try {
    await navigator.clipboard.writeText(bioUrl.value);
    copied.value = true;
  } catch {
    copied.value = false;
  }
}

onMounted(() => {
  if (props.returned) {
    finishReturn();
  } else if (props.reconnect) {
    network.value = props.reconnect.network;
    step.value = "prepare";
  }
});
</script>

<style scoped>
.social-wizard { max-width: 560px; }
.social-wizard-head h2 { margin: 0 0 0.5rem; }
.social-wizard-steps { display: flex; gap: 0.75rem; list-style: none; padding: 0; margin: 0 0 1rem; font-size: 0.8rem; color: var(--text-muted, #6b7280); }
.social-wizard-steps li.current { color: var(--text, #111827); font-weight: 600; }
.social-wizard-steps li.done::before { content: "✓ "; }
.social-wizard-body { display: grid; gap: 0.9rem; }
.social-field { display: grid; gap: 0.35rem; font-weight: 600; }
.social-platform-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); gap: 0.5rem; }
.social-platform { padding: 0.8rem; border: 1px solid var(--border, #d1d5db); border-radius: 8px; background: var(--surface, #fff); cursor: pointer; font-weight: 600; }
.social-platform.selected, .social-platform:hover { border-color: var(--accent, #4f46e5); }
.social-account-list { list-style: none; padding: 0; margin: 0; display: grid; gap: 0.5rem; }
.social-account-list li { display: flex; justify-content: space-between; align-items: center; gap: 0.75rem; }
.social-allowance { color: var(--text-muted, #6b7280); font-size: 0.9rem; }
.social-copy-row { display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap; }
</style>
