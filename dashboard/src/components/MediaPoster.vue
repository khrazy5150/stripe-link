<template>
  <UnderConstruction v-if="!configured" feature="Media Poster"
    description="We’re building a place to publish and schedule organic social posts." :logo-url="logoUrl" />
  <div v-else class="page media-poster">
    <header class="page-header">
      <div>
        <h1>Media Poster</h1>
        <p>Connect your social accounts to your Sites, then publish and schedule posts.</p>
      </div>
      <label v-if="sites.length" class="media-site-picker">
        Site
        <select v-model="siteId">
          <option v-for="site in sites" :key="site.site_id" :value="site.site_id">{{ siteName(site) }}</option>
        </select>
      </label>
    </header>

    <nav class="ads-actions" aria-label="Media Poster">
      <button type="button" :class="tab === 'accounts' ? 'primary-action' : 'secondary-action'" :aria-pressed="tab === 'accounts'" @click="tab = 'accounts'">Social accounts</button>
      <button type="button" :class="tab === 'posts' ? 'primary-action' : 'secondary-action'" :aria-pressed="tab === 'posts'" @click="tab = 'posts'">Posts &amp; calendar</button>
    </nav>

    <p v-if="error" class="keys-status-banner error" role="alert">{{ error }}</p>

    <section v-if="tab === 'accounts'" class="dashboard-card" aria-labelledby="social-accounts-heading">
      <header class="dashboard-card-header">
        <h2 id="social-accounts-heading">Accounts for {{ currentSiteName || "this Site" }}</h2>
        <button v-if="sites.length" type="button" class="primary-action" :disabled="loading" @click="openWizard()">Connect account</button>
      </header>
      <div class="dashboard-card-body">
        <p v-if="!sites.length">Create a Site first. A social account posts for a Site, so the posts link to the right store.</p>
        <p v-else-if="loading" role="status">Loading…</p>
        <template v-else>
          <p v-if="!siteAccounts.length">No social accounts post for this Site yet. Choose <strong>Connect account</strong> to add one.</p>
          <ul v-else class="social-account-rows">
            <li v-for="account in siteAccounts" :key="account.account_id">
              <img v-if="account.profile_picture_url" :src="account.profile_picture_url" alt="" width="36" height="36" />
              <div class="social-account-who">
                <strong>{{ networkLabel(account.network) }}</strong>
                <span>@{{ account.username || account.nickname }}</span>
                <span v-if="otherSiteNames(account)" class="social-account-also">Also posts for {{ otherSiteNames(account) }}</span>
              </div>
              <span class="social-status" :class="account.status">{{ account.status === 'needs_reconnect' ? 'Needs reconnect' : 'Connected' }}</span>
              <div class="ads-actions">
                <button v-if="account.status === 'needs_reconnect'" type="button" class="primary-action" @click="openWizard({ reconnect: account })">Reconnect</button>
                <button v-else type="button" class="secondary-action" :disabled="busyId === account.account_id" @click="check(account)">Check</button>
                <button type="button" class="secondary-action" :disabled="busyId === account.account_id" @click="unlink(account)">Remove from this Site</button>
                <button type="button" class="danger-action" :disabled="busyId === account.account_id" @click="leaving = account">Disconnect</button>
              </div>
              <div v-if="leaving?.account_id === account.account_id" class="ads-confirm" role="alertdialog" aria-labelledby="social-disconnect-heading">
                <h3 id="social-disconnect-heading">Disconnect {{ networkLabel(account.network) }} @{{ account.username }}?</h3>
                <p>Junior Bay will stop posting to it for every Site it serves{{ otherSiteNames(account) ? ` (including ${otherSiteNames(account)})` : "" }}. Posts already published stay on {{ networkLabel(account.network) }}.</p>
                <div class="ads-actions">
                  <button type="button" class="danger-action" :disabled="busyId === account.account_id" @click="disconnect(account)">Disconnect</button>
                  <button type="button" class="secondary-action" @click="leaving = null">Cancel</button>
                </div>
              </div>
            </li>
          </ul>
          <p class="social-allowance">{{ allowanceText }}</p>
        </template>
      </div>
    </section>

    <section v-else class="dashboard-card">
      <div class="dashboard-card-body">
        <p>Writing, scheduling and the content calendar come next. Connect your accounts first, so they're ready.</p>
      </div>
    </section>

    <SocialConnectWizard v-if="wizard" :sites="sites" :initial-site-id="siteId" :overview="overview"
      :returned="wizard.returned" :reconnect="wizard.reconnect" @close="wizard = null" @changed="load" />
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { getAttentionApiBase, loadAppConfigApiBase } from "../api/client";
import {
  checkAccountHealth, disconnectAccount, fetchSocialAccounts, linkAccountSites, networkLabel, takeSocialReturn,
} from "../api/socialAccounts";
import { useSitesStore } from "../stores/sites";
import SocialConnectWizard from "./SocialConnectWizard.vue";
import UnderConstruction from "./UnderConstruction.vue";

defineProps({ mode: String, logoUrl: String });

const sitesStore = useSitesStore();
// The Attention base comes from app config, which may still be loading when a sign-in return opens this screen
// at start-up; so it is checked again after loading rather than decided once.
const configured = ref(Boolean(getAttentionApiBase()));
const tab = ref("accounts");
const siteId = ref("");
const overview = ref({});
const loading = ref(false);
const error = ref("");
const busyId = ref("");
const leaving = ref(null);
const wizard = ref(null);

const sites = computed(() => (sitesStore.sites || []).filter((site) => site.status !== "archived"));
const currentSiteName = computed(() => siteName(sites.value.find((site) => site.site_id === siteId.value)));
const siteAccounts = computed(() => (overview.value.accounts || [])
  .filter((account) => (account.site_ids || []).includes(siteId.value)));
const allowanceText = computed(() => {
  const a = overview.value.allowance;
  if (!a || a.allowance === null || a.allowance === undefined) return "";
  return `${a.connected} of ${a.allowance} connected accounts used across all your Sites.`;
});

function siteName(site) {
  return site?.organization?.name || site?.name || site?.site_id || "";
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
.media-site-picker { display: grid; gap: 0.3rem; font-weight: 600; min-width: 220px; }
.social-account-rows { list-style: none; padding: 0; margin: 0; display: grid; gap: 0.9rem; }
.social-account-rows li { display: grid; grid-template-columns: auto 1fr auto; gap: 0.5rem 0.9rem; align-items: center; }
.social-account-rows li > .ads-actions, .social-account-rows li > .ads-confirm { grid-column: 1 / -1; }
.social-account-rows img { border-radius: 50%; }
.social-account-who { display: grid; }
.social-account-also { font-size: 0.85rem; color: var(--text-muted, #6b7280); }
.social-status { font-size: 0.8rem; font-weight: 600; padding: 0.2rem 0.6rem; border-radius: 999px; background: #dcfce7; color: #166534; }
.social-status.needs_reconnect { background: #fee2e2; color: #991b1b; }
.social-allowance { color: var(--text-muted, #6b7280); font-size: 0.9rem; margin-top: 1rem; }
</style>
