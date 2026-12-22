import { apiRequest, getApiBase, getAssetBaseUrl, toAssetCdnUrl } from "./client";
import { createReadiness } from "../composables/imageReadiness";
import { assetFromStatus, imageIdFromUrl } from "../utils/imageAsset";
import { ORIGINAL_UNAVAILABLE } from "../composables/imageField";
import { pollVideo } from "../composables/recording";
import { dimsFromStatus } from "../utils/imageDims";

// Shared tenant image-upload flow: presign a POST to the media bucket, upload the file,
// then poll the processing pipeline until a rendition URL is servable. Used by the landing
// page builder and the services catalog. basePrefix groups the object (e.g. "offers",
// "services") within the target bucket. Resolves to { url, dims: [w, h] | null } — dims are the
// processor's source dimensions so callers can record them for CLS-free rendering.
export async function uploadImage(file, { basePrefix = "offers", targetBucket = "images.juniorbay.net" } = {}) {
  if (!file.type.startsWith("image/") || file.size > 10 * 1024 * 1024) throw new Error("Use an image file up to 10MB.");
  const presigned = await apiRequest("/upload/multiple", {
    method: "POST",
    body: {
      fileName: file.name,
      contentType: file.type,
      basePrefix,
      targetBucket,
    },
  });
  const formData = new FormData();
  Object.entries(presigned.upload?.fields || {}).forEach(([key, value]) => formData.append(key, value));
  formData.append("file", file);
  const uploadResponse = await fetch(presigned.upload.url, { method: "POST", body: formData });
  if (!uploadResponse.ok) throw new Error("Failed to upload file.");
  return pollImageUrl(presigned.id);
}

// Whether an image may be CROPPED yet: later than whether it may be shown (composables/imageReadiness.js).
// One for the dashboard, scoped by the API it is talking to, so an answer from one environment is never
// believed about another.
const readiness = createReadiness({
  status: (imageId) => apiRequest(`/upload/status/${encodeURIComponent(imageId)}`),
  scope: () => getApiBase(),
  sleep,
});

async function pollImageUrl(imageId) {
  const deadline = Date.now() + 180000;
  // Same reasoning as the video wait (recording.js `pollVideo`): an image resize is FASTER than a video copy, so an opening delay of
  // 1200ms was overshooting even further past the moment the work was done.
  let delay = 400;
  while (Date.now() < deadline) {
    await sleep(delay);
    delay = Math.min(3000, Math.ceil(delay * 1.3));
    const body = await apiRequest(`/upload/status/${encodeURIComponent(imageId)}`).catch(() => ({}));
    if (body.status === "failed") throw new Error("Image processing failed.");
    // `original` is accepted ONLY once processing has finished. The processor copies the original FIRST
    // and makes the variants afterwards, so the original is servable within milliseconds -- it won this
    // race on the very first poll, the upload reported success, and processing then produced no
    // renditions at all. The page stored `.../original.jpg`, the renderer asked for `.../medium.webp`,
    // and a live author photo rendered as alt text (2026-10-12).
    //
    // A rendition needs no such gate: it cannot load before it has been made. And `complete` with only
    // an original is a real answer -- a PNG/TIFF kept as-is, or a non-image -- so this still resolves.
    const settled = body.status === "complete";
    // Shown early, cropped only once finished: what this poll happens to learn saves the crop its question.
    if (settled) readiness.note(imageId);
    for (const url of imageUrlCandidates(body.urls || {}, { allowOriginal: settled })) {
      const probe = await imageUrlLoads(url);
      if (probe.ok) return { url, dims: dimsFromStatus(body, probe), imageId };
    }
  }
  throw new Error("Timed out waiting for processed image.");
}

function imageUrlCandidates(urls, { allowOriginal = true } = {}) {
  return [...new Set([
    urls.small?.webp,
    urls.small?.jpg,
    urls.medium?.webp,
    urls.medium?.jpg,
    urls.large?.webp,
    urls.large?.jpg,
    allowOriginal ? urls.original : null,
  ].filter(Boolean).map(cdnImageUrl))];
}

function cdnImageUrl(url) {
  return toAssetCdnUrl(url);  // upload bucket host -> configured asset CDN (public_asset_base_url)
}

function imageUrlLoads(url, timeoutMs = 4000) {
  return new Promise((resolve) => {
    const image = new Image();
    const timeout = window.setTimeout(() => finish(false), timeoutMs);
    function finish(ok) {
      window.clearTimeout(timeout);
      const dims = ok ? { width: image.naturalWidth, height: image.naturalHeight } : {};
      image.onload = null;
      image.onerror = null;
      resolve({ ok, ...dims });
    }
    image.onload = () => finish(true);
    image.onerror = () => finish(false);
    image.src = `${url}${url.includes("?") ? "&" : "?"}_probe=${Date.now()}`;
  });
}

function sleep(ms) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}


// Tenant video upload. Same presign-POST-then-poll flow as uploadImage, with mediaType "video" so the
// processor routes it to the videos/ prefix and copies the original through untouched. There is NO
// transcode (see docs/EXTERNAL_SERVICES.md), so the file we accept is the file visitors download.
//
// The SIZE LIMIT IS NOT DEFINED HERE. The service returns `maxBytes` for this upload and bakes the same
// number into the presigned POST's content-length-range, so S3 enforces it. Raising the ceiling (course
// video, say) is a stack parameter on image-processing — no code change here, no dashboard release.
// We presign first and check second: presigning is one fast call, uploading the bytes is the slow part,
// so this still fails fast without a client-side copy of the limit.
const VIDEO_UPLOAD_TYPES = ["video/mp4", "video/webm"];

export async function uploadVideo(file, { basePrefix = "offers", targetBucket = "images.juniorbay.net", onProgress = null } = {}) {
  if (!VIDEO_UPLOAD_TYPES.includes(file.type)) {
    throw new Error("Use an MP4 or WebM video. Other formats aren't converted, so they may not play for every visitor.");
  }
  const presigned = await apiRequest("/upload/multiple", {
    method: "POST",
    body: {
      fileName: file.name,
      contentType: file.type,
      basePrefix,
      targetBucket,
      mediaType: "video",
    },
  });
  const maxBytes = Number(presigned.maxBytes) || 0;
  if (maxBytes && file.size > maxBytes) {
    throw new Error(`This video is ${formatMb(file.size)}. The limit is ${formatMb(maxBytes)}.`);
  }
  const formData = new FormData();
  Object.entries(presigned.upload?.fields || {}).forEach(([key, value]) => formData.append(key, value));
  formData.append("file", file);
  // S3 rejects an oversize body itself via content-length-range, so a failure here covers a stale presign.
  await postWithProgress(presigned.upload.url, formData, onProgress);
  // The bytes have landed; what remains is the processor, which cannot report a percentage. Saying so is
  // more honest than leaving "Uploading" on screen while nothing is uploading.
  // `id` goes out with the phase: from here on the bytes are safe with the service, and a wait that
  // fails or runs out of time can be taken up again by id (`waitForVideo`) without uploading again.
  if (onProgress) onProgress({ phase: "processing", percent: 100, id: presigned.id });
  return waitForVideo(presigned.id);
}

/**
 * POST to S3 with real progress.
 *
 * fetch() cannot report upload progress, so the whole transfer was opaque -- the button read "Uploading..."
 * from the first byte until processing finished, covering two phases of very different length with one
 * word. A 500MB ceiling makes that potentially minutes of silence, which is what makes an upload feel
 * broken rather than slow.
 */
function postWithProgress(url, formData, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress({ phase: "uploading", percent: Math.round((event.loaded / event.total) * 100) });
      }
    });
    xhr.onload = () => (xhr.status >= 200 && xhr.status < 300
      ? resolve()
      : reject(new Error("Failed to upload the video.")));
    xhr.onerror = () => reject(new Error("Failed to upload the video."));
    xhr.send(formData);
  });
}

/**
 * Import a video from a direct link to the file (an .mp4/.webm, S3, a CDN, Dropbox ?dl=1).
 *
 * The image service streams it into storage itself (image-processing `video_import/handler.py`), so nothing
 * passes through the browser. It refuses video PAGES (YouTube, Vimeo...), private addresses, anything that
 * isn't MP4/WebM, and anything over the same limit as an upload; its message is shown as written.
 * `rights_confirmed` is the tenant's answer to "I own this video or have permission to use it".
 */
export async function importVideoFromUrl(url, { basePrefix = "offers", onProgress = null } = {}) {
  const started = await apiRequest("/upload/multiple", {
    method: "POST",
    body: { action: "import_video", url, rights_confirmed: true, basePrefix },
  });
  if (onProgress) onProgress({ phase: "importing" });
  return pollImportedVideo(started.id);
}

// Waits for status "complete", as an upload's wait now does too (`waitForVideo`). An import's rows carry
// no URL until the processor has published the file, and a large one can take minutes to stream in (the
// importer allows 15), so it keeps its own, longer schedule.
async function pollImportedVideo(importId) {
  const deadline = Date.now() + 16 * 60 * 1000;
  let delay = 1500;
  while (Date.now() < deadline) {
    await sleep(delay);
    delay = Math.min(5000, Math.ceil(delay * 1.3));
    const body = await apiRequest(`/upload/status/${encodeURIComponent(importId)}`).catch(() => ({}));
    if (body.status === "error" || body.status === "failed") throw new Error(body.error || "The video couldn't be imported.");
    if (body.status === "complete" && body.urls?.original) return toAssetCdnUrl(body.urls.original);
  }
  throw new Error("The import is taking longer than expected. Check back in a few minutes.");
}

/**
 * Wait until the image service says an uploaded video is COMPLETE, and return its address.
 *
 * NOT "until the status has an address": the service writes the address the file WILL have when the
 * upload is authorised, in a `pending` row, long before the file is there. Returning on that handed the
 * player an address that answered 403 for the next 12 seconds (DEV, 2026-12-17, a 1.18 GB recording;
 * plan §25.13), and a <video> does not ask twice. The rule and the loop are composables/recording.js
 * (`videoStatusAnswer`, `pollVideo`), where tests run them.
 *
 * Exported so a wait that failed or ran out can be repeated by id: the bytes are already uploaded.
 * Throws `VideoProcessingError` ({code, uploadId}).
 */
export async function waitForVideo(uploadId, options = {}) {
  const url = await pollVideo(uploadId, {
    status: (id) => apiRequest(`/upload/status/${encodeURIComponent(id)}`),
    wait: sleep,
    ...options,
  });
  return toAssetCdnUrl(url);
}

function formatMb(bytes) {
  return `${Math.round((Number(bytes) || 0) / (1024 * 1024))}MB`;
}


/**
 * Bake a crop into a new derivative and return its URL.
 *
 * For ASSET images -- product, service, landing hero -- the crop cannot live in CSS: the same photo also
 * feeds `og:image` and Product JSON-LD, which are URLs in meta tags that no stylesheet can reach. A
 * CSS-cropped product would still send the uncropped image to Facebook and Google.
 *
 * Always cropped from the ORIGINAL (the service reads the source by id), so re-cropping never compounds
 * a previous crop.
 */
// The output box for a baked crop, for an aspect ratio and the longest edge we want out of it.
// The service refuses an edge over 2048 (upload.py CROP_MAX_EDGE), so the long edge is the one that gets the
// budget: a 3:4 portrait asked for 1600 wide used to ask for 2133 tall and come back a 400.
export function cropBox(aspectRatio, longEdge = 1600) {
  const ar = Number(aspectRatio) > 0 ? Number(aspectRatio) : 1;
  const width = ar >= 1 ? longEdge : Math.round(longEdge * ar);
  const height = ar >= 1 ? Math.round(longEdge / ar) : longEdge;
  return { width: Math.max(16, width), height: Math.max(16, height) };
}

// A crop answers with a FLAT {format: url} map, because it renders exactly the box that was asked for --
// unlike /upload/status, which answers with the nested small/medium/large sizes it generated. Reading a crop
// response with the status reader finds nothing at all, which is why every crop failed with "the cropped
// image could not be generated" while the request itself had succeeded.
function croppedUrlCandidates(urls) {
  return [urls.webp, urls.jpg, urls.jpeg, urls.png, urls.avif]
    .filter((url) => typeof url === "string" && url)
    .map(cdnImageUrl);
}

export async function cropImage(imageId, crop, { width = 1600, height = 1600 } = {}, { signal, onSubmit } = {}) {
  // Reached only when nothing could say which upload this is. It used to say the image "was added before
  // cropping existed", which was untrue of every image it was ever shown for (§26.33).
  if (!imageId) throw new Error(ORIGINAL_UNAVAILABLE);
  // NOT BEFORE THE IMAGE HAS FINISHED PROCESSING. Every crop in the dashboard comes through here, so the
  // rule is in one place. `signal` is Cancel, or the cropper going away, while this waits: the crop is
  // then never asked for. `onSubmit` says the wait is over and the request is going out, after which it
  // cannot be called back.
  const body = await readiness.whenReady(imageId, () => apiRequest("/upload/crop", {
    method: "POST",
    body: {
      image_id: imageId,
      width: Math.round(width),
      height: Math.round(height),
      crop: { x: crop.x, y: crop.y, w: crop.w, h: crop.h },
    },
  }), { signal, onSubmit });
  const urls = body.urls || {};
  const url = croppedUrlCandidates(urls)[0] || imageUrlCandidates(urls)[0];
  if (!url) throw new Error("The cropped image could not be generated.");
  return url;
}

// The hosts the image service's files are served from: the upload bucket's own name and the asset CDN.
const UPLOAD_BUCKET_HOST = "images.juniorbay.net";

// Which upload a stored image URL belongs to, read from the URL alone. "" for a pasted or foreign URL.
export function uploadedImageId(url) {
  return imageIdFromUrl(url, [UPLOAD_BUCKET_HOST, getAssetBaseUrl()]);
}

// The original behind a stored image, so it can be cropped again without the document having kept its id.
// Resolves null when there is no such upload (a foreign URL, a deleted image, a record filed elsewhere).
// THROWS when the service could not be asked: "we could not check" must never be reported as "it is gone".
export async function recoverImageAsset(url) {
  const id = uploadedImageId(url);
  if (!id) return null;
  let status;
  try {
    status = await apiRequest(`/upload/status/${encodeURIComponent(id)}`);
  } catch (err) {
    if (err?.status === 404) return null;
    throw err;
  }
  return assetFromStatus(toAssetCdnUrl(url), id, status, cdnImageUrl);
}
