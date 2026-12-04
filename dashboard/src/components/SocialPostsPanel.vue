<template>
  <section class="dashboard-card" aria-labelledby="social-posts-heading">
    <header class="dashboard-card-header">
      <h2 id="social-posts-heading">Posts for {{ siteName || "this Site" }}</h2>
      <button v-if="isLive" type="button" class="primary-action" :disabled="!accounts.length" @click="composing = true">Create post</button>
    </header>
    <div class="dashboard-card-body">
      <!-- Actionable, not a warning about correct behaviour: the tenant can switch modes, and nothing else
           here would explain why there is no Create button. -->
      <p v-if="!isLive" class="keys-status-banner">Social posts are real posts, so Media Poster publishes from <strong>live mode</strong> only. Switch to live mode to write and schedule posts.</p>
      <template v-else>
        <p v-if="!accounts.length">Connect an account for this Site on the Social accounts tab, then come back to post.</p>
        <p v-if="error" class="keys-status-banner error" role="alert">{{ error }}</p>

        <div class="calendar-nav">
          <button type="button" class="secondary-action compact" aria-label="Previous month" @click="shiftMonth(-1)">‹</button>
          <h3>{{ monthLabel }}</h3>
          <button type="button" class="secondary-action compact" aria-label="Next month" @click="shiftMonth(1)">›</button>
          <button type="button" class="secondary-action compact" @click="goToday">Today</button>
        </div>

        <div class="calendar-grid" role="grid" :aria-label="monthLabel" :aria-busy="loading">
          <div v-for="day in WEEKDAYS" :key="day" class="calendar-weekday" role="columnheader">{{ day }}</div>
          <div v-for="cell in cells" :key="cell.key" class="calendar-cell" role="gridcell"
            :class="{ 'is-other-month': !cell.inMonth, 'is-today': cell.today }">
            <span class="calendar-day">{{ cell.date.getDate() }}</span>
            <button v-for="post in cell.posts" :key="post.post_id" type="button" class="calendar-post"
              :class="`is-${summary(post).tone}`" :aria-pressed="selected?.post_id === post.post_id" @click="selected = post">
              {{ timeOf(post) }} {{ preview(post) }}
            </button>
          </div>
        </div>

        <h3 class="posts-list-heading">This month</h3>
        <p v-if="loading" role="status">Loading…</p>
        <p v-else-if="!monthPosts.length">Nothing scheduled or posted this month.</p>
        <ul v-else class="posts-list">
          <li v-for="post in monthPosts" :key="post.post_id">
            <button type="button" class="posts-list-row" :aria-pressed="selected?.post_id === post.post_id" @click="selected = post">
              <span class="posts-when">{{ dateTimeOf(post) }}</span>
              <span class="posts-text">{{ preview(post) }}</span>
              <span class="social-status" :class="summary(post).tone">{{ summary(post).label }}</span>
            </button>
          </li>
        </ul>

        <article v-if="selected" class="post-detail" aria-labelledby="post-detail-heading">
          <header>
            <h3 id="post-detail-heading">{{ dateTimeOf(selected) }}</h3>
            <button type="button" class="secondary-action compact" @click="selected = null">Close</button>
          </header>
          <p v-if="selected.caption" class="post-detail-caption">{{ selected.caption }}</p>
          <p v-if="selected.link_url"><a :href="selected.link_url" target="_blank" rel="noopener">{{ selected.link_url }}</a></p>
          <ul v-if="(selected.media || []).length" class="post-detail-media">
            <li v-for="item in selected.media" :key="item.url || item">
              <video v-if="(item.kind || '') === 'video'" :src="item.url" muted playsinline preload="metadata"></video>
              <img v-else :src="item.url || item" alt="" loading="lazy" />
            </li>
          </ul>
          <ul class="post-detail-destinations">
            <li v-for="(dest, accountId) in selected.destinations || {}" :key="accountId">
              <strong>{{ networkLabel(dest.network) }}</strong> @{{ dest.username }}
              <span class="social-status" :class="destinationTone(selected, dest)">{{ destinationLabel(selected, dest) }}</span>
              <a v-if="dest.live_url" :href="dest.live_url" target="_blank" rel="noopener">View post</a>
              <p v-if="dest.error" class="post-detail-error">{{ dest.error }}</p>
            </li>
          </ul>
          <p v-if="!selected.destinations" class="composer-muted">A generated campaign post. It is published once it is assigned to an account.</p>
          <p v-if="selected.status === 'over_allowance'" class="keys-status-banner">This post was held because the month's posts ran out. Delete it, or create it again next month.</p>
          <div class="ads-actions">
            <button v-if="canRefresh(selected)" type="button" class="secondary-action" :disabled="busy" @click="refresh(selected)">Check status</button>
            <template v-if="selected.status === 'planned' && selected.destinations">
              <input v-model="moveTo" type="datetime-local" :min="minLocal" aria-label="New date and time" />
              <button type="button" class="secondary-action" :disabled="busy || !moveTo" @click="move(selected)">Move</button>
            </template>
            <button v-if="canDelete(selected)" type="button" class="secondary-action danger-action" :disabled="busy" @click="remove(selected)">Delete</button>
          </div>
        </article>
      </template>
    </div>

    <SocialPostComposer v-if="composing" :accounts="accounts" :site-id="siteId" :site-name="siteName"
      :default-link="defaultLink" :posts="postsAllowance" @close="composing = false" @saved="onSaved" />
  </section>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { cancelSocialPost, fetchSocialPosts, moveSocialPost, networkLabel, refreshSocialPost } from "../api/socialAccounts";
import SocialPostComposer from "./SocialPostComposer.vue";

const props = defineProps({
  mode: { type: String, default: "test" },
  siteId: { type: String, default: "" },
  siteName: { type: String, default: "" },
  accounts: { type: Array, default: () => [] },   // the Site's connected accounts
  defaultLink: { type: String, default: "" },
  postsAllowance: { type: Object, default: null },
});
const emit = defineEmits(["changed"]);

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const isLive = computed(() => props.mode === "live");
const month = ref(startOfMonth(new Date()));
const posts = ref([]);
const loading = ref(false);
const busy = ref(false);
const error = ref("");
const selected = ref(null);
const composing = ref(false);
const moveTo = ref("");

function startOfMonth(date) {
  return new Date(date.getFullYear(), date.getMonth(), 1);
}

const monthLabel = computed(() => month.value.toLocaleDateString(undefined, { month: "long", year: "numeric" }));

// Posts for THIS Site. A generated campaign post has no Site yet; it shows on every Site's calendar rather
// than on none, since the tenant still needs to see it.
const sitePosts = computed(() => posts.value.filter((p) => !p.site_id || p.site_id === props.siteId));
const monthPosts = computed(() => {
  const start = month.value.getTime() / 1000;
  const end = new Date(month.value.getFullYear(), month.value.getMonth() + 1, 1).getTime() / 1000;
  return sitePosts.value.filter((p) => p.due_at >= start && p.due_at < end).sort((a, b) => a.due_at - b.due_at);
});

const cells = computed(() => {
  const first = new Date(month.value);
  first.setDate(1 - first.getDay());
  const todayKey = new Date().toDateString();
  return Array.from({ length: 42 }, (_, i) => {
    const date = new Date(first.getFullYear(), first.getMonth(), first.getDate() + i);
    const key = date.toDateString();
    return {
      key, date, inMonth: date.getMonth() === month.value.getMonth(), today: key === todayKey,
      posts: sitePosts.value.filter((p) => new Date(p.due_at * 1000).toDateString() === key),
    };
  });
});

const minLocal = computed(() => {
  const d = new Date(Date.now() + 5 * 60000);
  const pad = (v) => String(v).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
});

function timeOf(post) {
  return new Date(post.due_at * 1000).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
}

function dateTimeOf(post) {
  return new Date(post.due_at * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function preview(post) {
  // A generated campaign post carries its brief as an object ({ brief, pillar, ... }), not text.
  const brief = typeof post.brief === "object" && post.brief ? post.brief.brief : post.brief;
  const text = String(post.caption || brief || "");
  return text.length > 60 ? `${text.slice(0, 60)}…` : text || "(media only)";
}

const PENDING = new Set(["", "planned", "pending"]);

// The post's overall state, from its destinations once it has gone out: "Published" while one network
// refused it would be the calendar telling the tenant something untrue.
function summary(post) {
  const status = post.status || "planned";
  // A generated post is an idea until it is bound to an account; the sweep does not send it, so calling
  // it "Scheduled" would promise a post that will not go out.
  if (!post.destinations) return { label: "Idea", tone: "scheduled" };
  if (status === "planned") return { label: "Scheduled", tone: "scheduled" };
  if (status === "publishing") return { label: "Sending", tone: "pending" };
  if (status === "failed") return { label: "Failed", tone: "needs_reconnect" };
  if (status === "over_allowance") return { label: "Held", tone: "needs_reconnect" };
  if (status === "skipped") return { label: "Skipped", tone: "scheduled" };
  if (status === "needs_reconnect") return { label: "Needs reconnect", tone: "needs_reconnect" };
  const dests = Object.values(post.destinations || {});
  if (dests.some((d) => d.status === "failed")) {
    return { label: dests.every((d) => d.status === "failed") ? "Failed" : "Partly failed", tone: "needs_reconnect" };
  }
  if (dests.some((d) => PENDING.has(d.status || ""))) return { label: "Pending", tone: "pending" };
  return { label: "Published", tone: "active" };
}

function destinationLabel(post, dest) {
  if (post.status === "planned") return "Scheduled";
  return { published: "Published", failed: "Failed", deleted: "Removed" }[dest.status] || "Pending";
}

function destinationTone(post, dest) {
  if (dest.status === "failed") return "needs_reconnect";
  if (dest.status === "published") return "active";
  return post.status === "planned" ? "scheduled" : "pending";
}

function canRefresh(post) {
  return post.status === "published" && Object.values(post.destinations || {}).some((d) => PENDING.has(d.status || ""));
}

function canDelete(post) {
  return Boolean(post.destinations) && ["planned", "over_allowance", "failed", "skipped"].includes(post.status);
}

async function load() {
  if (!isLive.value) return;
  loading.value = true;
  error.value = "";
  const from = Math.floor(new Date(month.value.getFullYear(), month.value.getMonth() - 1, 20).getTime() / 1000);
  const to = Math.floor(new Date(month.value.getFullYear(), month.value.getMonth() + 1, 12).getTime() / 1000);
  try {
    posts.value = (await fetchSocialPosts({ from, to })).posts || [];
    if (selected.value) selected.value = posts.value.find((p) => p.post_id === selected.value.post_id) || null;
  } catch (err) {
    error.value = err.message || "Could not load your posts.";
  } finally {
    loading.value = false;
  }
}

function replace(updated) {
  posts.value = posts.value.map((p) => (p.post_id === updated.post_id ? updated : p));
  if (selected.value?.post_id === updated.post_id) selected.value = updated;
}

async function act(work, fallback) {
  busy.value = true;
  error.value = "";
  try {
    await work();
  } catch (err) {
    error.value = err.message || fallback;
  } finally {
    busy.value = false;
  }
}

function refresh(post) {
  return act(async () => replace((await refreshSocialPost(post)).post), "Could not check that post.");
}

function move(post) {
  return act(async () => {
    const to = Math.floor(new Date(moveTo.value).getTime() / 1000);
    replace((await moveSocialPost(post, to)).post);
    moveTo.value = "";
  }, "Could not move that post.");
}

function remove(post) {
  return act(async () => {
    await cancelSocialPost(post);
    posts.value = posts.value.filter((p) => p.post_id !== post.post_id);
    selected.value = null;
    emit("changed");
  }, "Could not delete that post.");
}

function onSaved(post) {
  if (post) {
    month.value = startOfMonth(new Date(post.due_at * 1000));
    posts.value = [...posts.value.filter((p) => p.post_id !== post.post_id), post];
    selected.value = post;
  }
  emit("changed");   // the allowance card counts what just went out
}

function shiftMonth(step) {
  month.value = new Date(month.value.getFullYear(), month.value.getMonth() + step, 1);
}

function goToday() {
  month.value = startOfMonth(new Date());
}

watch([month, () => props.mode], load, { immediate: true });
</script>

<style scoped>
.calendar-nav { display: flex; align-items: center; gap: 0.8rem; }
.calendar-nav h3 { margin: 0 0.8rem; min-width: 18rem; text-align: center; font-size: 1.7rem; }
.calendar-grid { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 1px; background: var(--line); border: 1px solid var(--line); border-radius: var(--radius-md); overflow: hidden; }
.calendar-weekday { background: var(--bg); font-size: var(--text-hint); font-weight: var(--weight-semibold); color: var(--muted); padding: 0.8rem; text-align: center; }
.calendar-cell { background: var(--panel); min-height: 9.6rem; padding: 0.6rem; display: flex; flex-direction: column; gap: 0.4rem; min-width: 0; }
.calendar-cell.is-other-month { background: var(--bg); }
.calendar-cell.is-other-month .calendar-day { color: var(--text-muted); }
.calendar-day { font-size: var(--text-hint); font-weight: var(--weight-semibold); align-self: flex-start; padding: 0.1rem 0.6rem; }
.calendar-cell.is-today .calendar-day { background: var(--accent); color: #fff; border-radius: 999px; }
.calendar-post { font-size: var(--text-micro); text-align: left; border: 0; border-left: 3px solid currentColor; border-radius: 0.4rem; padding: 0.3rem 0.6rem; cursor: pointer; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; background: #eef2ff; color: #3730a3; }
.calendar-post[aria-pressed="true"] { outline: 2px solid var(--accent); }
.calendar-post.is-active { background: #ecfdf5; color: #166534; }
.calendar-post.is-pending { background: #fefce8; color: #854d0e; }
.calendar-post.is-needs_reconnect { background: #fef2f2; color: #991b1b; }
.posts-list-heading { margin: 0.8rem 0 0; font-size: 1.6rem; }
.posts-list { list-style: none; padding: 0; margin: 0; display: grid; gap: 0.6rem; }
.posts-list-row { width: 100%; display: grid; grid-template-columns: 17rem 1fr auto; gap: 1.2rem; align-items: center; text-align: left; background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius-md); padding: 1rem 1.4rem; cursor: pointer; color: inherit; font-size: var(--text-body); }
.posts-list-row:hover, .posts-list-row[aria-pressed="true"] { border-color: var(--accent); }
.posts-when { font-size: var(--text-hint); color: var(--muted); }
.posts-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.post-detail { border: 1px solid var(--line); border-radius: var(--radius-lg); padding: 1.8rem 2rem; display: grid; gap: 1.2rem; background: var(--bg); }
.post-detail header { display: flex; justify-content: space-between; align-items: center; }
.post-detail h3 { margin: 0; font-size: 1.6rem; }
.post-detail-caption { white-space: pre-wrap; margin: 0; }
.post-detail-media { list-style: none; padding: 0; margin: 0; display: flex; gap: 0.8rem; flex-wrap: wrap; }
.post-detail-media img, .post-detail-media video { width: 9.6rem; height: 9.6rem; object-fit: cover; border-radius: var(--radius-md); }
.post-detail-destinations { list-style: none; padding: 0; margin: 0; display: grid; gap: 0.8rem; }
.post-detail-destinations li { display: flex; flex-wrap: wrap; gap: 0.8rem; align-items: center; padding: 1rem 1.2rem; background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius-md); }
.post-detail-destinations a { color: var(--accent); font-weight: var(--weight-semibold); }
.post-detail-error { flex-basis: 100%; margin: 0; color: #991b1b; font-size: var(--text-hint); }
.social-status { font-size: var(--text-micro); font-weight: var(--weight-semibold); padding: 0.4rem 1rem; border-radius: 999px; background: #dcfce7; color: #166534; white-space: nowrap; }
.social-status.needs_reconnect { background: #fee2e2; color: #991b1b; }
.social-status.pending { background: #fef9c3; color: #854d0e; }
.social-status.scheduled { background: #e0e7ff; color: #3730a3; }
.composer-muted { color: var(--muted); font-size: var(--text-hint); }
</style>
