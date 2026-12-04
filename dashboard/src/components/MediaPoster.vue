<template>
  <UnderConstruction v-if="!configured" feature="Media Poster"
    description="We’re building a place to publish and schedule organic social posts." :logo-url="logoUrl" />

  <!-- This tab is the one a platform's sign-in came back to, and the waiting wizard in the original tab has
       taken the result. Nothing to do here but say so. -->
  <div v-else-if="relayed" class="page media-poster">
    <section class="dashboard-card mp-relayed">
      <div class="dashboard-card-body">
        <span class="mp-relayed-icon" aria-hidden="true">✓</span>
        <h1>Signed in</h1>
        <p>Your Junior Bay tab is finishing the connection. You can close this tab.</p>
        <button type="button" class="secondary-action" @click="relayed = false">Stay here instead</button>
      </div>
    </section>
  </div>

  <div v-else class="page media-poster">
    <header class="page-header">
      <div>
        <h1>Media Poster</h1>
        <p>Connect your social accounts to your Sites, then publish and schedule posts.</p>
      </div>
      <label v-if="sites.length" class="mp-site-picker">
        <span>Site</span>
        <select v-model="siteId">
          <option v-for="site in sites" :key="site.site_id" :value="site.site_id">{{ siteName(site) }}</option>
        </select>
      </label>
    </header>

    <div class="mp-tabs" role="tablist" aria-label="Media Poster">
      <button type="button" role="tab" class="mp-tab" :class="{ active: tab === 'accounts' }" :aria-selected="tab === 'accounts'" @click="tab = 'accounts'">Social accounts</button>
      <button type="button" role="tab" class="mp-tab" :class="{ active: tab === 'posts' }" :aria-selected="tab === 'posts'" @click="tab = 'posts'">Posts &amp; calendar</button>
    </div>

    <p v-if="error" class="keys-status-banner error" role="alert">{{ error }}</p>

    <div v-if="posts || accountAllowance" class="mp-stats">
      <section v-if="posts" class="dashboard-card mp-stat" aria-labelledby="mp-posts-heading">
        <div class="mp-stat-head">
          <h2 id="mp-posts-heading">Posts this month</h2>
          <span v-if="planLabel" class="mp-chip">{{ planLabel }} plan</span>
        </div>
        <p class="mp-stat-number"><strong>{{ posts.used }}</strong><span> / {{ posts.allowance === null ? "unlimited" : posts.allowance }}</span></p>
        <div v-if="posts.allowance" class="mp-bar" role="progressbar" aria-label="Posts used this month"
          :aria-valuenow="posts.used" aria-valuemin="0" :aria-valuemax="posts.allowance">
          <span :class="{ full: posts.remaining === 0 }" :style="{ width: `${Math.min(100, (posts.used / posts.allowance) * 100)}%` }"></span>
        </div>
        <p v-if="posts.allowance === 0" class="mp-stat-note">Your plan doesn't include social posts. Upgrade to publish from Media Poster.</p>
        <p v-else-if="posts.remaining === 0" class="mp-stat-note">You've used this month's posts. Scheduled posts are held until {{ resetDate }}, or upgrade for more.</p>
        <p v-else class="mp-stat-note">{{ posts.remaining === null ? "" : `${posts.remaining} left · ` }}Resets {{ resetDate }} · One post per account it goes to</p>
      </section>
      <section v-if="accountAllowance" class="dashboard-card mp-stat" aria-labelledby="mp-accounts-heading">
        <div class="mp-stat-head"><h2 id="mp-accounts-heading">Connected accounts</h2></div>
        <p class="mp-stat-number"><strong>{{ accountAllowance.connected }}</strong><span> / {{ accountAllowance.allowance }}</span></p>
        <div class="mp-bar"><span :style="{ width: `${Math.min(100, (accountAllowance.connected / Math.max(accountAllowance.allowance, 1)) * 100)}%` }"></span></div>
        <p class="mp-stat-note">Across all your Sites. One account can post for several Sites.</p>
      </section>
    </div>

    <section v-if="tab === 'accounts'" class="dashboard-card" aria-labelledby="social-accounts-heading">
      <header class="dashboard-card-header">
        <h2 id="social-accounts-heading">Accounts for {{ currentSiteName || "this Site" }}</h2>
        <button v-if="sites.length" type="button" class="primary-action" :disabled="loading" @click="openWizard()">Connect account</button>
      </header>
      <div class="dashboard-card-body">
        <p v-if="!sites.length">Create a Site first. A social account posts for a Site, so the posts link to the right store.</p>
        <p v-else-if="loading" role="status">Loading…</p>
        <div v-else-if="!siteAccounts.length" class="mp-empty">
          <p class="mp-empty-title">No social accounts post for this Site yet</p>
          <p>Connect Instagram, TikTok, Facebook and more. The guide walks you through each one.</p>
          <button type="button" class="primary-action" @click="openWizard()">Connect your first account</button>
        </div>
        <ul v-else class="mp-accounts">
          <li v-for="account in siteAccounts" :key="account.account_id" class="mp-account">
            <div class="mp-account-main">
              <span class="mp-badge" :style="{ background: networkColor(account.network) }" aria-hidden="true">{{ networkLabel(account.network).charAt(0) }}</span>
              <img v-if="account.profile_picture_url" :src="account.profile_picture_url" alt="" width="40" height="40" class="mp-avatar" />
              <div class="mp-account-who">
                <strong>@{{ account.username || account.nickname }}</strong>
                <span>{{ networkLabel(account.network) }}<template v-if="otherSiteNames(account)"> · also posts for {{ otherSiteNames(account) }}</template></span>
              </div>
              <span class="mp-pill" :class="account.status">{{ account.status === 'needs_reconnect' ? 'Needs reconnect' : 'Connected' }}</span>
            </div>
            <div class="mp-account-actions">
              <button v-if="account.status === 'needs_reconnect'" type="button" class="primary-action" @click="openWizard({ reconnect: account })">Reconnect</button>
              <button v-else type="button" class="secondary-action" :disabled="busyId === account.account_id" @click="check(account)">Check connection</button>
              <button type="button" class="secondary-action" :disabled="busyId === account.account_id" @click="unlink(account)">Remove from this Site</button>
              <button type="button" class="secondary-action mp-danger-link" :disabled="busyId === account.account_id" @click="leaving = account">Disconnect</button>
            </div>
            <div v-if="leaving?.account_id === account.account_id" class="mp-confirm" role="alertdialog" aria-labelledby="social-disconnect-heading">
              <h3 id="social-disconnect-heading">Disconnect {{ networkLabel(account.network) }} @{{ account.username }}?</h3>
              <p>Junior Bay will stop posting to it for every Site it serves{{ otherSiteNames(account) ? ` (including ${otherSiteNames(account)})` : "" }}. Posts already published stay on {{ networkLabel(account.network) }}.</p>
              <div class="mp-account-actions">
                <button type="button" class="secondary-action" @click="leaving = null">Cancel</button>
                <button type="button" class="secondary-action danger-action" :disabled="busyId === account.account_id" @click="disconnect(account)">Disconnect</button>
              </div>
            </div>
          </li>
        </ul>
      </div>
    </section>

    <SocialPostsPanel v-else :mode="mode" :site-id="siteId" :site-name="currentSiteName" :accounts="siteAccounts"
      :default-link="currentSiteUrl" :posts-allowance="posts" @changed="load" />

    <SocialConnectWizard v-if="wizard" :sites="sites" :initial-site-id="siteId" :overview="overview"
      :returned="wizard.returned" :reconnect="wizard.reconnect" @close="wizard = null" @changed="load" />
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { getAttentionApiBase, loadAppConfigApiBase } from "../api/client";
import {
  NETWORK_COLORS, checkAccountHealth, disconnectAccount, fetchSocialAccounts, linkAccountSites, networkLabel,
  pendingSocialReturn, relaySocialReturn, takeSocialReturn,
} from "../api/socialAccounts";
import { usePlatformBillingStore } from "../stores/platformBilling";
import { siteStoreUrl, useSitesStore } from "../stores/sites";
import SocialConnectWizard from "./SocialConnectWizard.vue";
import SocialPostsPanel from "./SocialPostsPanel.vue";
import UnderConstruction from "./UnderConstruction.vue";

defineProps({ mode: String, logoUrl: String });

const sitesStore = useSitesStore();
const billing = usePlatformBillingStore();
// The Attention base comes from app config, which may still be loading when a sign-in return opens this screen
// at start-up; so it is checked again after loading rather than decided once.
const configured = ref(Boolean(getAttentionApiBase()));
const relayed = ref(false);
const tab = ref("accounts");
const siteId = ref("");
const overview = ref({});
const loading = ref(false);
const error = ref("");
const busyId = ref("");
const leaving = ref(null);
const wizard = ref(null);

const sites = computed(() => (sitesStore.sites || []).filter((site) => site.status !== "archived"));
const currentSiteUrl = computed(() => {
  const site = sites.value.find((s) => s.site_id === siteId.value);
  return site ? siteStoreUrl(site) || "" : "";
});
const currentSiteName = computed(() => siteName(sites.value.find((site) => site.site_id === siteId.value)));
const siteAccounts = computed(() => (overview.value.accounts || [])
  .filter((account) => (account.site_ids || []).includes(siteId.value)));
const posts = computed(() => overview.value.posts || null);
const accountAllowance = computed(() => {
  const a = overview.value.allowance;
  return a && a.allowance !== null && a.allowance !== undefined ? a : null;
});
const planLabel = computed(() => {
  const key = billing.current?.billing_plan_key;
  return key ? (billing.plans || []).find((plan) => plan.plan_key === key)?.label || "" : "";
});
// The count restarts at 00:00 UTC on the 1st; shown as that calendar date, which is what a tenant checks.
const resetDate = computed(() => (posts.value?.resets_at
  ? new Date(posts.value.resets_at * 1000).toLocaleDateString(undefined, { month: "long", day: "numeric", timeZone: "UTC" })
  : "the 1st of next month"));

function siteName(site) {
  return site?.organization?.name || site?.name || site?.site_id || "";
}

function networkColor(name) {
  return NETWORK_COLORS[name] || "#6b7280";
}

function otherSiteNames(account) {
  return (account.site_ids || []).filter((id) => id !== siteId.value)
    .map((id) => siteName(sites.value.find((site) => site.site_id === id)) || "another Site").join(", ");
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    overview.value = await fetchSocialAccounts();
    return true;
  } catch (err) {
    error.value = err.message || "Could not load your social accounts.";
    return false;
  } finally {
    loading.value = false;
  }
}

function openWizard({ reconnect = null, returned = null } = {}) {
  error.value = "";
  wizard.value = { reconnect, returned };
}

async function guarded(account, work, fallback) {
  busyId.value = account.account_id;
  error.value = "";
  try {
    await work();
    await load();
  } catch (err) {
    error.value = err.message || fallback;
  } finally {
    busyId.value = "";
  }
}

function check(account) {
  return guarded(account, () => checkAccountHealth(account.account_id), "Could not check that account.");
}

function unlink(account) {
  const rest = (account.site_ids || []).filter((id) => id !== siteId.value);
  return guarded(account, () => linkAccountSites(account.account_id, rest), "Could not update that account.");
}

function disconnect(account) {
  return guarded(account, async () => {
    await disconnectAccount(account.account_id);
    leaving.value = null;
  }, "Could not disconnect that account.");
}

watch(sites, (list) => {
  if (!list.find((site) => site.site_id === siteId.value)) siteId.value = list[0]?.site_id || "";
}, { immediate: true });

// The app's start-up refresh resets the Sites store; reload it rather than showing "Create a Site first".
watch(() => sitesStore.loaded, (loaded) => {
  if (!loaded && configured.value) sitesStore.ensureLoaded();
});

onMounted(async () => {
  // A sign-in tab hands its result to the wizard waiting in the original tab, then closes. Only if no wizard
  // acknowledges it (popup was blocked, wizard closed) does this tab finish the connection itself.
  const pending = pendingSocialReturn();
  if (pending && await relaySocialReturn(pending)) {
    takeSocialReturn();
    relayed.value = true;
    window.close();   // allowed for a tab the wizard opened; otherwise the message above stands
    return;
  }
  if (!configured.value) {
    await loadAppConfigApiBase().catch(() => {});
    configured.value = Boolean(getAttentionApiBase());
    if (!configured.value) return;
  }
  await sitesStore.ensureLoaded();
  // Taken only once the accounts load: a mount before the login session resolves fails here, leaves the
  // return waiting, and the remount that follows sign-in finishes it.
  if (await load()) {
    const returned = takeSocialReturn();
    if (returned) openWizard({ returned });
  }
});
</script>

<style scoped>
.mp-site-picker { display: grid; gap: 0.6rem; font-weight: var(--weight-semibold); font-size: var(--text-label); min-width: 24rem; }
.mp-tabs { display: flex; gap: 0.4rem; border-bottom: 1px solid var(--line); margin-bottom: 0.4rem; }
.mp-tab { border: 0; background: none; padding: 1.2rem 1.6rem; font-size: 1.5rem; font-weight: var(--weight-semibold); color: var(--muted); cursor: pointer; border-bottom: 3px solid transparent; margin-bottom: -1px; }
.mp-tab:hover { color: var(--text); }
.mp-tab.active { color: var(--accent); border-bottom-color: var(--accent); }
.mp-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(28rem, 1fr)); gap: 1.6rem; }
.mp-stat { padding: 1.8rem 2rem; display: grid; gap: 1rem; }
.mp-stat-head { display: flex; justify-content: space-between; align-items: center; gap: 1rem; }
.mp-stat-head h2 { margin: 0; font-size: var(--text-label); font-weight: var(--weight-semibold); color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
.mp-chip { font-size: var(--text-micro); font-weight: var(--weight-semibold); padding: 0.3rem 0.9rem; border-radius: 999px; background: var(--accent-soft); color: var(--accent); }
.mp-stat-number { margin: 0; font-size: 1.6rem; color: var(--muted); }
.mp-stat-number strong { font-size: 3.2rem; color: var(--text); font-weight: var(--weight-bold); }
.mp-bar { height: 0.8rem; border-radius: 999px; background: var(--line); overflow: hidden; }
.mp-bar span { display: block; height: 100%; background: var(--accent); border-radius: inherit; transition: width .3s; }
.mp-bar span.full { background: #dc2626; }
.mp-stat-note { margin: 0; color: var(--muted); font-size: var(--text-hint); line-height: 1.5; }
.mp-empty { display: grid; justify-items: center; gap: 1rem; text-align: center; padding: 2.4rem 1rem; }
.mp-empty p { margin: 0; color: var(--muted); }
.mp-empty .mp-empty-title { color: var(--text); font-size: 1.6rem; font-weight: var(--weight-semibold); }
.mp-empty .primary-action { justify-self: center; }
.mp-accounts { list-style: none; padding: 0; margin: 0; display: grid; gap: 1.2rem; }
.mp-account { border: 1px solid var(--line); border-radius: var(--radius-lg); padding: 1.4rem 1.6rem; display: grid; gap: 1.2rem; }
.mp-account-main { display: flex; align-items: center; gap: 1.2rem; }
.mp-badge { flex: none; width: 4rem; height: 4rem; border-radius: 1.1rem; display: grid; place-items: center; color: #fff; font-weight: var(--weight-bold); font-size: 1.8rem; }
.mp-avatar { border-radius: 50%; }
.mp-account-who { flex: 1; display: grid; gap: 0.2rem; min-width: 0; }
.mp-account-who strong { font-size: 1.5rem; }
.mp-account-who span { color: var(--muted); font-size: var(--text-hint); }
.mp-pill { font-size: var(--text-micro); font-weight: var(--weight-semibold); padding: 0.4rem 1rem; border-radius: 999px; background: #dcfce7; color: #166534; white-space: nowrap; }
.mp-pill.needs_reconnect { background: #fee2e2; color: #991b1b; }
.mp-account-actions { display: flex; flex-wrap: wrap; gap: 0.8rem; }
.mp-danger-link { color: #b91c1c; border-color: #fecaca; }
.mp-confirm { border-radius: var(--radius-md); background: #fef2f2; border: 1px solid #fecaca; padding: 1.4rem 1.6rem; display: grid; gap: 1rem; }
.mp-confirm h3, .mp-confirm p { margin: 0; }
.mp-relayed { max-width: 52rem; margin: 6rem auto; text-align: center; }
.mp-relayed .dashboard-card-body { justify-items: center; padding: 3.2rem; }
.mp-relayed h1 { margin: 0; }
.mp-relayed p { margin: 0; color: var(--muted); }
.mp-relayed-icon { width: 5.6rem; height: 5.6rem; border-radius: 50%; background: #dcfce7; color: #166534; display: grid; place-items: center; font-size: 2.8rem; font-weight: var(--weight-bold); }
</style>
