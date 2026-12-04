<template>
  <div class="modal-backdrop" @click.self="close">
    <section class="modal-card social-wizard" role="dialog" aria-modal="true" aria-labelledby="social-wizard-title">
      <header class="sw-head">
        <div class="sw-title-row">
          <h2 id="social-wizard-title">{{ title }}</h2>
          <button type="button" class="sw-close" aria-label="Close" @click="close">×</button>
        </div>
        <ol class="sw-steps" aria-label="Progress">
          <li v-for="(label, index) in STEP_LABELS" :key="label"
            :class="{ current: index === stepIndex, done: index < stepIndex }" :aria-current="index === stepIndex ? 'step' : undefined">
            <span class="sw-step-dot">{{ index < stepIndex ? "✓" : index + 1 }}</span>
            <span class="sw-step-label">{{ label }}</span>
          </li>
        </ol>
      </header>

      <div class="sw-body">
        <p v-if="error" class="keys-status-banner error" role="alert">{{ error }}</p>

        <!-- 1. Site -->
        <template v-if="step === 'site'">
          <p class="sw-lead">Which business is this social account for?</p>
          <p class="sw-hint">Posts about that Site's offers can go to it. You can link it to more Sites at the end.</p>
          <label class="sw-field">
            <span>Site</span>
            <select v-model="siteId">
              <option v-for="site in sites" :key="site.site_id" :value="site.site_id">{{ siteName(site) }}</option>
            </select>
          </label>
        </template>

        <!-- 2. Reuse an account, or add one. Linking is not reconnecting: one account serves several Sites and
             still counts once against the plan (§6.6 step 2). -->
        <template v-else-if="step === 'choose'">
          <p class="sw-lead">Add a social account to <strong>{{ currentSiteName }}</strong></p>
          <template v-if="otherAccounts.length">
            <p class="sw-hint">Already connected one for another Site? Use it here too. It still counts as one account.</p>
            <ul class="sw-list">
              <li v-for="account in otherAccounts" :key="account.account_id" class="sw-row">
                <span class="sw-badge" :style="{ background: networkColor(account.network) }" aria-hidden="true">{{ networkInitial(account.network) }}</span>
                <span class="sw-row-text"><strong>{{ networkLabel(account.network) }}</strong><span>@{{ account.username || account.nickname }}</span></span>
                <button type="button" class="secondary-action" :disabled="busy" @click="reuse(account)">Use it here</button>
              </li>
            </ul>
          </template>
          <div v-if="allowance.allowance !== null && allowance.allowance !== undefined" class="sw-meter">
            <div class="sw-meter-row">
              <span>Connected accounts</span>
              <strong>{{ allowance.connected }} of {{ allowance.allowance }}</strong>
            </div>
            <div class="sw-meter-bar"><span :style="{ width: `${meterPercent}%` }"></span></div>
            <p v-if="!allowance.allowed" class="sw-hint">{{ allowance.message || "You've connected every account your plan includes." }}</p>
          </div>
        </template>

        <!-- 3a. Platform -->
        <template v-else-if="step === 'platform'">
          <p class="sw-lead">Choose the platform</p>
          <div class="sw-platforms">
            <button v-for="entry in catalogue" :key="entry.network" type="button" class="sw-platform" @click="pick(entry)">
              <span class="sw-badge large" :style="{ background: networkColor(entry.network) }" aria-hidden="true">{{ networkInitial(entry.network) }}</span>
              <span class="sw-platform-name">{{ entry.label }}</span>
              <span v-if="entry.picks_page" class="sw-platform-note">Choose a page</span>
              <span v-else-if="entry.method === 'app_password'" class="sw-platform-note">App password</span>
            </button>
          </div>
        </template>

        <!-- 3b. Before you start, in the platform's own words. -->
        <template v-else-if="step === 'prepare'">
          <div class="sw-platform-head">
            <span class="sw-badge large" :style="{ background: networkColor(chosen.network) }" aria-hidden="true">{{ networkInitial(chosen.network) }}</span>
            <p class="sw-lead">Connect {{ chosen.label }}</p>
          </div>
          <div class="sw-checklist">
            <p class="sw-checklist-title">Before you start</p>
            <ul>
              <li v-for="line in chosen.requirements" :key="line"><span class="sw-tick" aria-hidden="true">✓</span>{{ line }}</li>
            </ul>
            <a v-if="chosen.help_url" :href="chosen.help_url" target="_blank" rel="noopener noreferrer">How to set this up on {{ chosen.label }} ↗</a>
          </div>
          <template v-if="chosen.method === 'app_password'">
            <label class="sw-field"><span>Bluesky handle</span>
              <input v-model.trim="handle" type="text" autocomplete="off" placeholder="yourname.bsky.social" />
            </label>
            <label class="sw-field"><span>App password</span>
              <input v-model.trim="appPassword" type="password" autocomplete="off" placeholder="xxxx-xxxx-xxxx-xxxx" />
            </label>
            <p class="sw-hint">We pass the app password to our publishing partner and never store it. You can revoke it in Bluesky at any time.</p>
          </template>
          <p v-else class="sw-hint">
            {{ chosen.label }} opens in a new tab. Sign in there and allow posting; this window picks it up when you're done.
            <template v-if="chosen.picks_page"> Then you'll choose which page to post as.</template>
          </p>
        </template>

        <!-- 4. Waiting on the other tab. -->
        <template v-else-if="step === 'waiting'">
          <div class="sw-waiting" role="status">
            <span class="sw-spinner" aria-hidden="true"></span>
            <div>
              <p class="sw-lead">Finish in the {{ chosen.label }} tab</p>
              <p class="sw-hint">Sign in and allow posting. This window updates by itself when {{ chosen.label }} sends you back.</p>
            </div>
          </div>
          <p v-if="hint" class="keys-status-banner">{{ hint }}</p>
          <p class="sw-hint">
            Tab didn't open, or closed by mistake? <a :href="authUrl" target="_blank" rel="noopener" @click="hint = ''">Open the {{ chosen.label }} sign-in again</a>.
          </p>
        </template>

        <!-- 4b. Back in this tab after a same-tab sign-in. -->
        <template v-else-if="step === 'returning'">
          <div class="sw-waiting" role="status">
            <span class="sw-spinner" aria-hidden="true"></span>
            <p class="sw-lead">Finishing the connection…</p>
          </div>
        </template>

        <!-- 5. Facebook / LinkedIn: which page to post as. -->
        <template v-else-if="step === 'pages'">
          <p class="sw-lead">Choose the page{{ pages.length > 1 ? "s" : "" }} to post as</p>
          <p class="sw-hint">Each page counts as one connected account.</p>
          <ul class="sw-list">
            <li v-for="page in pages" :key="page.id" class="sw-row">
              <label class="sw-check"><input v-model="pageIds" type="checkbox" :value="page.id" />
                <span><strong>{{ page.name }}</strong><span v-if="page.username"> @{{ page.username }}</span></span>
              </label>
            </li>
          </ul>
        </template>

        <!-- 6. Link to Sites, then the one profile fix we can be specific about. -->
        <template v-else-if="step === 'done'">
          <div v-for="account in connected" :key="account.account_id" class="sw-success">
            <span class="sw-badge large" :style="{ background: networkColor(account.network) }" aria-hidden="true">{{ networkInitial(account.network) }}</span>
            <div>
              <p class="sw-lead">{{ networkLabel(account.network) }} @{{ account.username || account.nickname }} is connected</p>
              <p class="sw-hint">Posts you create in Media Poster can go to it.</p>
            </div>
          </div>
          <template v-if="sites.length > 1">
            <p class="sw-field-label">Post for these Sites</p>
            <ul class="sw-list">
              <li v-for="site in sites" :key="site.site_id" class="sw-row">
                <label class="sw-check"><input v-model="linkedSites" type="checkbox" :value="site.site_id" /> {{ siteName(site) }}</label>
              </li>
            </ul>
          </template>
          <div v-if="bioUrl" class="sw-checklist">
            <p class="sw-checklist-title">Put your store link in your {{ networkLabel(connected[0]?.network) }} profile</p>
            <p class="sw-hint">Captions on Instagram and TikTok can't link. Your profile link is how a viewer gets from a post to buying.</p>
            <div class="sw-copy">
              <code>{{ bioUrl }}</code>
              <button type="button" class="secondary-action" @click="copyBio">{{ copied ? "Copied" : "Copy link" }}</button>
            </div>
          </div>
        </template>
      </div>

      <footer class="sw-foot">
        <template v-if="step === 'site'">
          <button type="button" class="secondary-action" @click="close">Cancel</button>
          <button type="button" class="primary-action" :disabled="!siteId" @click="step = 'choose'">Next</button>
        </template>
        <template v-else-if="step === 'choose'">
          <button type="button" class="secondary-action" @click="sites.length > 1 ? step = 'site' : close()">{{ sites.length > 1 ? "Back" : "Cancel" }}</button>
          <button type="button" class="primary-action" :disabled="!allowance.allowed" @click="step = 'platform'">Connect a new account</button>
        </template>
        <template v-else-if="step === 'platform'">
          <button type="button" class="secondary-action" @click="step = props.reconnect ? 'prepare' : 'choose'">Back</button>
        </template>
        <template v-else-if="step === 'prepare'">
          <button type="button" class="secondary-action" :disabled="busy" @click="step = 'platform'">Back</button>
          <button v-if="chosen.method === 'app_password'" type="button" class="primary-action"
            :disabled="busy || !handle || !appPassword" @click="submitBluesky">{{ busy ? "Connecting…" : "Connect Bluesky" }}</button>
          <button v-else type="button" class="primary-action" :disabled="busy" @click="signIn">
            {{ busy ? `Opening ${chosen.label}…` : `Continue to ${chosen.label}` }}
          </button>
        </template>
        <template v-else-if="step === 'waiting'">
          <button type="button" class="secondary-action" :disabled="busy" @click="startOver">Start over</button>
          <button v-if="!chosen.picks_page" type="button" class="primary-action" :disabled="busy" @click="checkNow(false)">
            {{ busy ? "Checking…" : "I've finished — check now" }}
          </button>
        </template>
        <template v-else-if="step === 'pages'">
          <button type="button" class="secondary-action" :disabled="busy" @click="close">Cancel</button>
          <button type="button" class="primary-action" :disabled="busy || !pageIds.length" @click="submitPages">{{ busy ? "Connecting…" : "Connect" }}</button>
        </template>
        <template v-else-if="step === 'done'">
          <span></span>
          <button type="button" class="primary-action" :disabled="busy" @click="saveLinks">Done</button>
        </template>
      </footer>
    </section>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import {
  NETWORK_COLORS, chooseSocialPages, clearSocialWaiting, connectBluesky, finishSocialConnect, linkAccountSites,
  listenForSocialReturn, markSocialWaiting, networkLabel, startSocialConnect,
} from "../api/socialAccounts";
import { siteStoreUrl } from "../stores/sites";

const props = defineProps({
  sites: { type: Array, default: () => [] },
  initialSiteId: { type: String, default: "" },
  overview: { type: Object, default: () => ({}) },
  // Set when THIS tab was opened by a return from a platform's sign-in (same-tab fallback).
  returned: { type: Object, default: null },
  // Set to sign an existing account in again; skips straight to the platform's checklist.
  reconnect: { type: Object, default: null },
});
const emit = defineEmits(["close", "changed"]);

const STEP_LABELS = ["Site", "Account", "Platform", "Sign in", "Finish"];
const STEP_INDEX = { site: 0, choose: 1, platform: 2, prepare: 2, waiting: 3, returning: 3, pages: 3, done: 4 };

const step = ref(props.sites.length > 1 && !props.initialSiteId ? "site" : "choose");
const siteId = ref(props.initialSiteId || props.sites[0]?.site_id || "");
const network = ref("");
const handle = ref("");
const appPassword = ref("");
const busy = ref(false);
const error = ref("");
const hint = ref("");
const pages = ref([]);
const pageIds = ref([]);
const state = ref("");
const session = ref("");
const authUrl = ref("");
const connected = ref([]);
const linkedSites = ref([]);
const copied = ref(false);

const catalogue = computed(() => props.overview?.catalogue || []);
const allowance = computed(() => props.overview?.allowance || { allowed: false });
const meterPercent = computed(() => {
  const a = allowance.value;
  return a.allowance ? Math.min(100, Math.round((a.connected / a.allowance) * 100)) : 100;
});
const otherAccounts = computed(() => (props.overview?.accounts || [])
  .filter((account) => !(account.site_ids || []).includes(siteId.value)));
const chosen = computed(() => catalogue.value.find((entry) => entry.network === network.value) || {});
const stepIndex = computed(() => STEP_INDEX[step.value] ?? 0);
const currentSiteName = computed(() => siteName(props.sites.find((site) => site.site_id === siteId.value)));
const title = computed(() => (props.reconnect ? `Reconnect ${networkLabel(props.reconnect.network)}` : "Connect a social account"));
const bioUrl = computed(() => siteStoreUrl(props.sites.find((site) => linkedSites.value.includes(site.site_id))));

function siteName(site) {
  return site?.organization?.name || site?.name || site?.site_id || "";
}

function networkColor(name) {
  return NETWORK_COLORS[name] || "#6b7280";
}

function networkInitial(name) {
  return (networkLabel(name) || "?").charAt(0);
}

function fail(err, fallback) {
  error.value = err?.message || fallback;
}

function close() {
  clearSocialWaiting();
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
  // Opened NOW, inside the click: a tab opened after an `await` is a popup the browser blocks.
  const tab = window.open("", "_blank");
  busy.value = true;
  error.value = "";
  hint.value = "";
  try {
    const result = await startSocialConnect({
      network: network.value, siteId: siteId.value, reconnect: props.reconnect?.account_id,
    });
    state.value = result.state;
    authUrl.value = result.auth_url;
    if (!tab) {
      // Popups blocked: fall back to this tab. The dashboard reopens the wizard from `?social_state=`.
      window.location.assign(result.auth_url);
      return;
    }
    markSocialWaiting(result.state);
    tab.opener = null;   // the platform's page gets no handle on this window
    tab.location.href = result.auth_url;
    step.value = "waiting";
  } catch (err) {
    if (tab) tab.close();
    fail(err, "Could not start the connection.");
  } finally {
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

// A return -- relayed from the sign-in tab, or this tab's own after a same-tab sign-in.
async function finishReturn(back) {
  error.value = "";
  hint.value = "";
  if (back.failed) {
    error.value = back.message || "The sign-in was cancelled or did not finish. You can try again.";
    step.value = "prepare";
    clearSocialWaiting();
    return;
  }
  state.value = back.state;
  session.value = back.session;
  busy.value = true;
  try {
    const result = await finishSocialConnect({ state: back.state, accountId: back.accountId, session: back.session });
    clearSocialWaiting();
    if (result.pages) {
      pages.value = result.pages;
      pageIds.value = result.pages.length === 1 ? [result.pages[0].id] : [];
      step.value = "pages";
      return;
    }
    showDone(result.accounts || []);
  } catch (err) {
    fail(err, "Could not finish the connection.");
    if (step.value === "returning") step.value = "choose";
  } finally {
    busy.value = false;
  }
}

// Ask the service directly whether the platform finished, for when the sign-in tab never comes back --
// Instagram can leave a tenant on their own feed instead of handing back (2026-12-03).
async function checkNow(quiet) {
  if (busy.value || step.value !== "waiting" || chosen.value.picks_page) return;
  busy.value = true;
  if (!quiet) error.value = "";
  try {
    const result = await finishSocialConnect({ state: state.value });
    clearSocialWaiting();
    showDone(result.accounts || []);
  } catch (err) {
    if (err.code === "social_account_not_found") {
      if (!quiet) {
        hint.value = `${chosen.value.label} hasn't confirmed the connection yet. If it left you on your feed instead of asking you to allow posting, close that tab and choose Start over. Signing in to ${chosen.value.label} in this browser first usually avoids it.`;
      }
    } else {
      fail(err, "Could not check the connection.");
    }
  } finally {
    busy.value = false;
  }
}

function startOver() {
  clearSocialWaiting();
  hint.value = "";
  error.value = "";
  step.value = "prepare";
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
  // After a same-tab sign-in the page reloaded, so the Site picked before it is gone from here; the service
  // kept it and it is already in `site_ids`. Adding the screen's current Site would link one never chosen.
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

function onFocus() {
  if (step.value === "waiting") checkNow(true);
}

const stopListening = listenForSocialReturn((payload) => {
  if (step.value !== "waiting" || payload.state !== state.value) return false;
  finishReturn(payload);
  return true;
});

onMounted(() => {
  window.addEventListener("focus", onFocus);
  if (props.returned) {
    step.value = "returning";
    finishReturn(props.returned);
  } else if (props.reconnect) {
    network.value = props.reconnect.network;
    step.value = "prepare";
  }
});

onBeforeUnmount(() => {
  window.removeEventListener("focus", onFocus);
  stopListening();
});
</script>

<style scoped>
.social-wizard { width: min(100%, 60rem); display: flex; flex-direction: column; }
.sw-head { padding: 2rem 2.4rem 1.6rem; border-bottom: 1px solid var(--line); }
.sw-title-row { display: flex; align-items: center; justify-content: space-between; gap: 1.6rem; }
.sw-title-row h2 { margin: 0; font-size: var(--text-card); line-height: var(--leading-card); }
.sw-close { border: 0; background: none; font-size: 2.6rem; line-height: 1; color: var(--muted); cursor: pointer; padding: 0 0.4rem; }
.sw-close:hover { color: var(--text); }
.sw-steps { display: flex; list-style: none; padding: 0; margin: 1.6rem 0 0; gap: 0.4rem; }
.sw-steps li { flex: 1; display: flex; flex-direction: column; align-items: center; gap: 0.6rem; position: relative; color: var(--muted); font-size: var(--text-hint); }
.sw-steps li:not(:first-child)::before { content: ""; position: absolute; top: 1.3rem; right: 50%; width: 100%; height: 2px; background: var(--line); z-index: 0; }
.sw-steps li.done:not(:first-child)::before, .sw-steps li.current:not(:first-child)::before { background: var(--accent); }
.sw-step-dot { position: relative; z-index: 1; width: 2.6rem; height: 2.6rem; border-radius: 50%; display: grid; place-items: center; font-weight: var(--weight-bold); font-size: var(--text-hint); background: var(--panel); border: 2px solid var(--line-strong); }
.sw-steps li.current { color: var(--text); font-weight: var(--weight-semibold); }
.sw-steps li.current .sw-step-dot { border-color: var(--accent); color: var(--accent); }
.sw-steps li.done .sw-step-dot { background: var(--accent); border-color: var(--accent); color: #fff; }
.sw-body { padding: 2.2rem 2.4rem; display: grid; gap: 1.4rem; font-size: var(--text-body); }
.sw-lead { margin: 0; font-size: 1.6rem; font-weight: var(--weight-semibold); }
.sw-hint { margin: 0; color: var(--muted); font-size: var(--text-body); line-height: 1.5; }
.sw-field { display: grid; gap: 0.6rem; font-weight: var(--weight-semibold); font-size: var(--text-label); }
.sw-field-label { margin: 0; font-weight: var(--weight-semibold); }
.sw-list { list-style: none; padding: 0; margin: 0; display: grid; gap: 0.8rem; }
.sw-row { display: flex; align-items: center; gap: 1.2rem; padding: 1.2rem 1.4rem; border: 1px solid var(--line); border-radius: var(--radius-md); }
.sw-row-text { flex: 1; display: grid; }
.sw-row-text span { color: var(--muted); }
.sw-check { display: flex; align-items: center; gap: 1rem; cursor: pointer; flex: 1; }
.sw-badge { flex: none; width: 3.2rem; height: 3.2rem; border-radius: 0.9rem; display: grid; place-items: center; color: #fff; font-weight: var(--weight-bold); font-size: 1.5rem; }
.sw-badge.large { width: 4.4rem; height: 4.4rem; border-radius: 1.2rem; font-size: 2rem; }
.sw-meter { padding: 1.4rem 1.6rem; border-radius: var(--radius-md); background: var(--bg); display: grid; gap: 0.8rem; }
.sw-meter-row { display: flex; justify-content: space-between; }
.sw-meter-bar { height: 0.8rem; border-radius: 999px; background: var(--line); overflow: hidden; }
.sw-meter-bar span { display: block; height: 100%; background: var(--accent); }
.sw-platforms { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 1rem; }
.sw-platform { display: flex; flex-direction: column; align-items: center; gap: 0.8rem; padding: 1.6rem 0.8rem 1.4rem; border: 1px solid var(--line); border-radius: var(--radius-lg); background: var(--panel); cursor: pointer; color: var(--text); transition: border-color .15s, box-shadow .15s, transform .15s; }
.sw-platform:hover, .sw-platform:focus-visible { border-color: var(--accent); box-shadow: 0 0.4rem 1.2rem rgba(79, 70, 181, .14); transform: translateY(-1px); }
.sw-platform-name { font-weight: var(--weight-semibold); font-size: var(--text-body); }
.sw-platform-note { font-size: var(--text-micro); color: var(--muted); }
.sw-platform-head { display: flex; align-items: center; gap: 1.4rem; }
.sw-checklist { padding: 1.6rem 1.8rem; border-radius: var(--radius-md); background: var(--accent-soft); display: grid; gap: 1rem; }
.sw-checklist-title { margin: 0; font-weight: var(--weight-bold); }
.sw-checklist ul { list-style: none; padding: 0; margin: 0; display: grid; gap: 0.8rem; }
.sw-checklist li { display: flex; gap: 1rem; line-height: 1.5; }
.sw-tick { flex: none; width: 2rem; height: 2rem; border-radius: 50%; background: var(--accent); color: #fff; display: grid; place-items: center; font-size: 1.1rem; margin-top: 0.1rem; }
.sw-checklist a { color: var(--accent); font-weight: var(--weight-semibold); }
.sw-waiting { display: flex; align-items: center; gap: 1.6rem; padding: 1.8rem; border-radius: var(--radius-md); background: var(--bg); }
.sw-spinner { flex: none; width: 3rem; height: 3rem; border-radius: 50%; border: 3px solid var(--line); border-top-color: var(--accent); animation: sw-spin 0.9s linear infinite; }
@keyframes sw-spin { to { transform: rotate(360deg); } }
.sw-success { display: flex; align-items: center; gap: 1.4rem; padding: 1.6rem; border-radius: var(--radius-md); background: #ecfdf5; border: 1px solid #a7f3d0; }
.sw-copy { display: flex; align-items: center; gap: 1rem; flex-wrap: wrap; }
.sw-copy code { padding: 0.8rem 1rem; background: var(--panel); border: 1px solid var(--line); border-radius: 0.6rem; font-size: var(--text-body); }
.sw-foot { display: flex; justify-content: space-between; gap: 1.2rem; padding: 1.6rem 2.4rem; border-top: 1px solid var(--line); background: var(--bg); }
@media (max-width: 640px) {
  .sw-platforms { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .sw-step-label { display: none; }
}
</style>
