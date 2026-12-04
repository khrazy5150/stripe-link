<template>
  <div class="modal-backdrop" @click.self="$emit('close')">
    <section class="modal-card social-composer" role="dialog" aria-modal="true" aria-labelledby="composer-heading">
      <header class="dashboard-card-header">
        <h2 id="composer-heading">Create post</h2>
        <button type="button" class="secondary-action compact" @click="$emit('close')">Close</button>
      </header>

      <form class="modal-card-body composer-form" @submit.prevent="submit">
        <fieldset class="composer-fieldset">
          <legend>Publish to</legend>
          <p v-if="!accounts.length">No accounts post for {{ siteName }} yet. Connect one on the Social accounts tab first.</p>
          <label v-for="account in accounts" :key="account.account_id" class="composer-account">
            <input v-model="chosen" type="checkbox" :value="account.account_id" :disabled="account.status === 'needs_reconnect'" />
            <strong>{{ networkLabel(account.network) }}</strong>
            <span>@{{ account.username || account.nickname }}</span>
            <span v-if="account.status === 'needs_reconnect'" class="composer-muted">needs reconnect</span>
          </label>
        </fieldset>

        <label class="offer-field">
          <span>Caption</span>
          <textarea v-model="caption" rows="5" maxlength="5000" placeholder="What do you want to say?"></textarea>
          <small :class="{ 'composer-over': overLimit }">{{ captionLength }} / {{ textLimit }} characters{{ limitNetwork ? ` (${networkLabel(limitNetwork)}'s limit)` : "" }}</small>
        </label>

        <label class="offer-field">
          <span>Link</span>
          <input v-model.trim="linkUrl" type="url" inputmode="url" placeholder="https://" />
          <small>Added to the post where links work. Instagram and TikTok captions can't link, so use your bio link there.</small>
        </label>

        <div class="offer-field">
          <span>Images or video</span>
          <MediaListField v-model="media" :upload="uploadPostImage" :upload-video="uploadPostVideo"
            :import-video="importPostVideo" :allow-video-url="false" allow-video-upload allow-ai-image
            :hint="mediaHint" empty-text="No media yet. Upload an image or a video." />
        </div>

        <fieldset v-if="has('instagram')" class="composer-fieldset">
          <legend>Instagram format</legend>
          <label><input v-model="instagramFormat" type="radio" value="post" /> Post <small class="composer-muted">(a single video posts as a Reel; several items make a carousel)</small></label>
          <label><input v-model="instagramFormat" type="radio" value="story" /> Story <small class="composer-muted">(one image or video, gone after 24 hours)</small></label>
          <label><input v-model="instagramFormat" type="radio" value="trial_reel" /> Trial Reel <small class="composer-muted">(one video, shown to non-followers first; Instagram shares it with your followers if it does well)</small></label>
        </fieldset>

        <label v-if="has('youtube')" class="offer-field">
          <span>YouTube title</span>
          <input v-model.trim="youtubeTitle" type="text" maxlength="100" :placeholder="caption.split('\n')[0].slice(0, 100) || 'Video title'" />
        </label>

        <label v-if="has('pinterest')" class="offer-field">
          <span>Pinterest board</span>
          <select v-model="pinterestBoard" :disabled="boardsLoading">
            <option value="">{{ boardsLoading ? "Loading boards…" : "Choose a board" }}</option>
            <option v-for="board in boards" :key="board.board_id" :value="board.board_id">{{ board.name }}</option>
          </select>
        </label>

        <fieldset class="composer-fieldset">
          <legend>When</legend>
          <label><input v-model="when" type="radio" value="now" /> Post now</label>
          <label><input v-model="when" type="radio" value="later" /> Schedule</label>
          <input v-if="when === 'later'" v-model="scheduledFor" type="datetime-local" :min="minLocal" required aria-label="Date and time" />
        </fieldset>

        <p v-if="postsLeftText" class="composer-muted">{{ postsLeftText }}</p>
        <p v-if="error" class="keys-status-banner error" role="alert">{{ error }}</p>

        <div class="ads-actions">
          <button type="submit" class="primary-action" :disabled="busy || !chosen.length">
            {{ busy ? (when === "now" ? "Posting…" : "Scheduling…") : (when === "now" ? "Post now" : "Schedule post") }}
          </button>
          <button type="button" class="secondary-action" :disabled="busy" @click="$emit('close')">Cancel</button>
        </div>
      </form>
    </section>
  </div>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { createSocialPost, fetchPinterestBoards, networkLabel } from "../api/socialAccounts";
import { importVideoFromUrl, uploadImage, uploadVideo } from "../api/uploads";
import MediaListField from "./shared/MediaListField.vue";

const props = defineProps({
  accounts: { type: Array, default: () => [] },   // the Site's accounts
  siteId: { type: String, required: true },
  siteName: { type: String, default: "" },
  defaultLink: { type: String, default: "" },
  posts: { type: Object, default: null },        // the month's allowance, from the accounts overview
});
const emit = defineEmits(["close", "saved"]);

// Mirrors the service's TEXT_LIMITS for a live counter; the service is what refuses.
const TEXT_LIMITS = { instagram: 2200, tiktok: 2200, threads: 500, bluesky: 300, linkedin: 3000, pinterest: 500, facebook: 63206, youtube: 5000 };
const LINKLESS = new Set(["instagram", "tiktok", "pinterest"]);

const chosen = ref(props.accounts.filter((a) => a.status !== "needs_reconnect").map((a) => a.account_id));
const caption = ref("");
const linkUrl = ref(props.defaultLink);
const media = ref([]);
const instagramFormat = ref("post");
const youtubeTitle = ref("");
const pinterestBoard = ref("");
const boards = ref([]);
const boardsLoading = ref(false);
const when = ref("now");
const scheduledFor = ref("");
const busy = ref(false);
const error = ref("");

const chosenAccounts = computed(() => props.accounts.filter((a) => chosen.value.includes(a.account_id)));
const networks = computed(() => new Set(chosenAccounts.value.map((a) => a.network)));
const has = (network) => networks.value.has(network);

// The tightest limit among the chosen networks, counting the link where that network will carry it.
const limitNetwork = computed(() => [...networks.value].sort((a, b) => (TEXT_LIMITS[a] || 1e9) - (TEXT_LIMITS[b] || 1e9))[0] || "");
const textLimit = computed(() => TEXT_LIMITS[limitNetwork.value] || 2200);
const captionLength = computed(() => {
  const network = limitNetwork.value;
  const link = linkUrl.value && !LINKLESS.has(network) ? linkUrl.value.length + (caption.value ? 2 : 0) : 0;
  return caption.value.length + link;
});
const overLimit = computed(() => captionLength.value > textLimit.value);

const mediaHint = computed(() => {
  const needs = ["instagram", "tiktok", "youtube", "pinterest"].filter(has).map(networkLabel);
  return needs.length ? `${needs.join(", ")} ${needs.length > 1 ? "need" : "needs"} an image or video.` : "";
});

const postsLeftText = computed(() => {
  const p = props.posts;
  if (!p || p.remaining === null || p.remaining === undefined) return "";
  const n = chosen.value.length || 1;
  return `Uses ${n} of your ${p.remaining} remaining posts this month (one per account).`;
});

const minLocal = computed(() => toLocalInput(new Date(Date.now() + 5 * 60000)));

function toLocalInput(date) {
  const pad = (v) => String(v).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

watch(() => has("pinterest"), async (needed) => {
  if (!needed || boards.value.length) return;
  const account = chosenAccounts.value.find((a) => a.network === "pinterest");
  boardsLoading.value = true;
  try {
    boards.value = (await fetchPinterestBoards(account.account_id)).boards || [];
  } catch (err) {
    error.value = err.message || "Could not load your Pinterest boards.";
  } finally {
    boardsLoading.value = false;
  }
}, { immediate: true });

async function uploadPostImage(file) {
  return (await uploadImage(file, { basePrefix: "social" })).url;
}

function uploadPostVideo(file) {
  return uploadVideo(file, { basePrefix: "social" });
}

function importPostVideo(url) {
  return importVideoFromUrl(url, { basePrefix: "social" });
}

async function submit() {
  error.value = "";
  const options = {};
  if (has("instagram")) options.instagram_format = instagramFormat.value;
  if (has("youtube") && youtubeTitle.value) options.youtube_title = youtubeTitle.value;
  if (has("pinterest")) options.pinterest_board_id = pinterestBoard.value;
  let dueAt = "now";
  if (when.value === "later") {
    const at = new Date(scheduledFor.value);
    if (Number.isNaN(at.getTime())) {
      error.value = "Choose when this should go out.";
      return;
    }
    dueAt = Math.floor(at.getTime() / 1000);
  }
  busy.value = true;
  try {
    const result = await createSocialPost({
      site_id: props.siteId, account_ids: chosen.value, caption: caption.value, link_url: linkUrl.value,
      media: media.value, options, due_at: dueAt,
    });
    if (when.value === "now" && !result.published) {
      // Stored, and its status says why; the calendar shows it. Keep the composer open with the reason.
      error.value = result.error ? `The networks refused this post: ${result.error}` : "The post could not go out yet. It will be retried.";
      emit("saved", result.post);
      return;
    }
    emit("saved", result.post);
    emit("close");
  } catch (err) {
    error.value = err.message || "Could not save this post.";
  } finally {
    busy.value = false;
  }
}
</script>

<style scoped>
.social-composer { width: min(100%, 72rem); }
.social-composer > .dashboard-card-header h2 { margin: 0; font-size: var(--text-card); }
.composer-form { display: grid; gap: 1.8rem; font-size: var(--text-body); }
.composer-fieldset { border: 1px solid var(--line); border-radius: var(--radius-md); padding: 1.2rem 1.6rem 1.4rem; display: grid; gap: 1rem; margin: 0; }
.composer-fieldset legend { font-weight: var(--weight-semibold); font-size: var(--text-label); padding: 0 0.6rem; }
.composer-fieldset label { display: flex; align-items: baseline; gap: 0.8rem; flex-wrap: wrap; cursor: pointer; }
.composer-account { align-items: center !important; }
.composer-muted { color: var(--muted); font-size: var(--text-hint); }
.composer-over { color: #b91c1c; font-weight: var(--weight-semibold); }
</style>
