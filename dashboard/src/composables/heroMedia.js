// What a hero's media entries ARE, and the picture that stands for one.
//
// A hero_media section stores `images: [url, ...]`, and an entry may be a picture, a hosted video file, or a
// YouTube / Vimeo link. The kind is read from the URL, never stored -- mirroring the server's is_video_url()
// in runtime/html.py; keep VIDEO_EXTENSIONS in sync with that list.
//
// This lived inside components/shared/MediaListField.vue, which draws each entry's thumbnail. It moved here
// on 2026-12-22 so the Landing Pages card could ask the same question the same way, rather than keep a
// second opinion about which picture a page leads with (plans/WEBINAR_SALES.md §26.103).

export const VIDEO_EXTENSIONS = [".mp4", ".webm", ".mov", ".m4v", ".ogv"];

// Only a recognised YouTube or Vimeo link. The field used to accept anything, so pasting the obvious
// thing -- a YouTube link -- was stored and then rendered as a BROKEN IMAGE on the published page. Refusing
// it here is the difference between a message the tenant can act on and a page they discover is broken.
export const VIDEO_LINK = /^(?:https?:\/\/)?(?:www\.|m\.)?(?:youtube\.com\/(?:watch\?.*v=|embed\/|shorts\/|live\/|v\/)|youtu\.be\/|(?:www\.)?vimeo\.com\/|player\.vimeo\.com\/video\/)/i;

export function isVideo(url) {
  const clean = String(url || "").split("?")[0].toLowerCase();
  return VIDEO_EXTENSIONS.some((ext) => clean.endsWith(ext));
}

export function isEmbed(url) {
  return VIDEO_LINK.test(String(url || ""));
}

// YouTube's thumbnail is deterministic, so it needs no upload and no API call. Vimeo's is not, which is
// exactly the gap the manual poster fills. Mirrors domain/video_embeds.py -- the id character class is
// kept identical so the two cannot disagree about what a valid id looks like.
export function youtubeId(url) {
  const text = String(url || "");
  const match = text.match(/(?:youtu\.be\/|[?&]v=|\/embed\/|\/shorts\/|\/live\/|\/v\/)([A-Za-z0-9_-]{6,20})/);
  return match ? match[1] : "";
}

// The still picture that stands for one entry, or "" when it has none: a poster the tenant set, YouTube's
// own thumbnail, the picture itself -- and nothing for a video file or a Vimeo link without a poster.
export function mediaThumb(url, posters = {}) {
  if (posters?.[url]) return posters[url];
  if (isEmbed(url)) {
    const id = youtubeId(url);
    return id ? `https://i.ytimg.com/vi/${id}/hqdefault.jpg` : "";
  }
  return isVideo(url) ? "" : String(url || "");
}

// The picture a page's OWN hero leads with: the first entry that has one. A video with no poster is passed
// over for the next entry, because a card cannot show it. "" when the page keeps no hero of its own, which
// is the ordinary case: the renderer then derives the hero from the offer.
export function heroPicture(page) {
  const hero = (page?.sections || []).find((section) => section && section.type === "hero_media");
  const entries = Array.isArray(hero?.images) ? hero.images : [];
  for (const url of entries) {
    const picture = typeof url === "string" && url.trim() ? mediaThumb(url.trim(), page?.video_posters || {}) : "";
    if (picture) return picture;
  }
  return "";
}

// Whether a card should be the STORE'S MARK instead of a picture of the page. `offerlessShape` is the
// caller's answer to "which offer-less shape is this page?" (pageComposer.js `offerlessComposition`, ""
// for none). A page with an offer is never one, whatever sections it carries: the offer wins.
export function showsStoreMark(page, offerlessShape) {
  return Boolean(page) && !page.offer_id && Boolean(offerlessShape);
}

// What a Landing Pages card shows: the page's EFFECTIVE hero.
//   1. the page's own hero, when it keeps one;
//   2. otherwise the automatic hero, which comes from its offer (`automatic` is the caller's offerImage);
//   3. otherwise the social image, so a page with neither still shows what it always has.
// The social image used to come FIRST, so a page whose hero was changed in the editor kept its old card,
// and a webinar's page showed the webinar's cover whatever its own hero was. Reading only: nothing is stored.
export function pageCardImage(page, automatic = "") {
  return heroPicture(page) || String(automatic || "") || String(page?.seo?.image || "");
}
