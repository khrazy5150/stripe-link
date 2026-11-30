<template>
  <div class="ad-preview">
    <h4>How your ad could look on Google</h4>
    <p class="ad-preview-note">
      Examples only. Google chooses which headlines and descriptions to show, in what order, and may show fewer.
    </p>
    <p v-if="!samples.length" class="ad-preview-note">Add at least one headline and one description to see a preview.</p>
    <ol class="ad-preview-list">
      <li v-for="(sample, index) in samples" :key="index" class="ad-preview-card">
        <span class="ad-preview-sponsored">Sponsored</span>
        <span class="ad-preview-url">{{ displayUrl }}</span>
        <span class="ad-preview-headline">{{ sample.headline }}</span>
        <span class="ad-preview-description">{{ sample.description }}</span>
      </li>
    </ol>
  </div>
</template>

<script setup>
import { computed } from "vue";

const props = defineProps({
  headlines: { type: Array, required: true },
  descriptions: { type: Array, required: true },
  url: { type: String, default: "" },
});

const SAMPLES = 3;

function clean(list) {
  return list.map((line) => String(line || "").trim()).filter(Boolean);
}

// Host plus the first path segment, as Google shortens it. The tracking query is never shown.
const displayUrl = computed(() => {
  try {
    const url = new URL(props.url);
    const first = url.pathname.split("/").filter(Boolean)[0];
    return `${url.hostname}${first ? ` › ${first}` : ""}`;
  } catch {
    return "";
  }
});

// Rotates through the assets so each example leads with a different headline and description, the way
// Google's own combinations vary. Three headlines and two descriptions is the most Google shows at once.
const samples = computed(() => {
  const headlines = clean(props.headlines);
  const descriptions = clean(props.descriptions);
  if (!headlines.length || !descriptions.length) return [];
  const count = Math.min(SAMPLES, Math.max(headlines.length, descriptions.length));
  return Array.from({ length: count }, (_, index) => {
    const pick = (list, size) => Array.from({ length: Math.min(size, list.length) }, (__, offset) => list[(index + offset) % list.length]);
    return { headline: pick(headlines, 3).join(" | "), description: pick(descriptions, 2).join(" ") };
  });
});
</script>

<style scoped>
.ad-preview { display: grid; gap: .5rem; }
.ad-preview h4 { margin: 0; }
.ad-preview-note { margin: 0; font-size: .9em; color: var(--muted, #667085); }
.ad-preview-list { display: grid; gap: .9rem; margin: .4rem 0 0; padding: 0; list-style: none; }
.ad-preview-card { display: grid; gap: .2rem; padding: 1rem 1.2rem; border: 1px solid var(--border, #d0d5dd); border-radius: 10px; background: #fff; font-family: Arial, sans-serif; }
.ad-preview-sponsored { font-size: 12px; font-weight: 700; color: #202124; }
.ad-preview-url { font-size: 12px; color: #202124; }
.ad-preview-headline { font-size: 20px; line-height: 1.3; color: #1a0dab; }
.ad-preview-description { font-size: 14px; line-height: 1.58; color: #4d5156; }
</style>
