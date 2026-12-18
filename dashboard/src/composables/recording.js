// A webinar's recording: where it stands, and how long it is (plans/WEBINAR_SALES.md §25.13).
//
// Pure: no Vue, no DOM, no network. The upload client (api/uploads.js) asks `videoStatusAnswer` what
// the image service's status means; the recording field (components/shared/VideoUploadField.vue) keeps
// one plain state object and asks `recordingRows` what to show. A test runs this file with plain `node`.
//
// FOUR THINGS ARE TRUE OF A RECORDING SEPARATELY, and each has its own evidence:
//
//   1. the bytes were uploaded          the upload request succeeded
//   2. it is processed and accessible   the image service says `complete`, AND its address answers
//   3. its metadata loaded              the browser read its length
//   4. it is ready to play              the browser has enough of the START to begin playing
//
// Until 2026-12-17 the first was taken for all four: the player was handed the address as soon as the
// upload finished, 12 seconds before the file existed there, got a 403 and stayed dead.

// ---------------------------------------------------------------------------------------------------------
// The image service's status
// ---------------------------------------------------------------------------------------------------------

// What `GET /upload/status/{id}` means for a video. The service writes a `pending` row when the upload
// is AUTHORISED, and that row already carries the address the file will have once it has been copied to
// the CDN. An address is therefore not a sign of anything: only `complete` is.
export function videoStatusAnswer(body) {
  const status = String(body?.status || "");
  if (status === "failed" || status === "error") {
    return { state: "failed", message: String(body?.error || "") };
  }
  const url = String(body?.urls?.original || "");
  if (status === "complete" && url) return { state: "ready", url };
  return { state: "waiting" };
}

// An upload that did not become a recording. `code` is `processing_failed` (the service said so) or
// `processing_timeout` (it has not said anything yet); `uploadId` is what to ask about again.
export class VideoProcessingError extends Error {
  constructor(message, { code, uploadId }) {
    super(message);
    this.code = code;
    this.uploadId = uploadId;
  }
}

// WAIT UNTIL THE SERVICE SAYS `complete`, and return the address. `status(id)` asks the service once;
// `wait(ms)` and `now()` are the clock. A status request that fails says nothing about the video and is
// simply asked again. Repeatable by id: the bytes are already uploaded.
//
// The copy to the CDN is one server-side S3 copy -- about 12 s for 1.2 GB, and the processor is allowed
// 300 s for the 5 GiB ceiling (docs/EXTERNAL_SERVICES.md) -- so six minutes covers it. The checks open
// tight and back off: measured 2026-09-07, a small video is done in ~2 s and the wait a tenant felt was
// almost entirely this schedule.
export async function pollVideo(uploadId, { status, wait, now = Date.now, timeoutMs = 360000 }) {
  const deadline = now() + timeoutMs;
  let delay = 500;
  while (now() < deadline) {
    await wait(delay);
    delay = Math.min(3000, Math.ceil(delay * 1.3));
    const answer = videoStatusAnswer(await Promise.resolve().then(() => status(uploadId)).catch(() => ({})));
    if (answer.state === "failed") {
      throw new VideoProcessingError("The recording was uploaded, but processing it failed.",
                                     { code: "processing_failed", uploadId });
    }
    if (answer.state === "ready") return answer.url;
  }
  throw new VideoProcessingError("The recording was uploaded, but it is taking longer than expected to process.",
                                 { code: "processing_timeout", uploadId });
}

// The server's own list (domain/recording_check.PLATFORM_HOSTS): only these does Junior Bay check
// before publishing. Anything else is the tenant's own link, checked in their browser and nowhere else.
const PLATFORM_HOSTS = ["images.juniorbay.com", "images.juniorbay.net"];
export function isPlatformRecording(url) {
  try {
    const parts = new URL(String(url || "").trim());
    return parts.protocol === "https:" && !parts.port && !parts.username && !parts.password
      && PLATFORM_HOSTS.includes(parts.hostname.toLowerCase()) && parts.pathname.replace(/\//g, "") !== "";
  } catch {
    return false;
  }
}

// ---------------------------------------------------------------------------------------------------------
// Length
// ---------------------------------------------------------------------------------------------------------

// The whole seconds that hold a recording: 3421.55 (57:01.55) is 3422. Rounded UP so nothing that
// depends on the length ends before the recording does. 0 when the browser could not say (a stream, a
// file with no index it can reach): the length is then typed in.
export function detectedSeconds(duration) {
  const value = Number(duration);
  if (!Number.isFinite(value) || value <= 0) return 0;
  return Math.ceil(value - 0.001);          // 3422.0000001 is 3422: float noise is not a second
}

// The whole minutes that hold that many seconds: 3422 is 58. Mirrors events.minutes_for.
export function minutesFor(seconds) {
  return Math.max(1, Math.ceil((Number(seconds) || 0) / 60));
}

// 00:57:02
export function clockTime(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(Math.floor(total / 3600))}:${pad(Math.floor((total % 3600) / 60))}:${pad(total % 60)}`;
}

// THE LENGTH OF AN EVENT FORM, in seconds: the one the server would use (events.duration_seconds). The
// detected length counts only while it belongs to the recording the form holds.
export function hasDetectedLength(form) {
  return Boolean(form?.video_url) && form?.duration_detected_from === form.video_url
    && Number(form.duration_seconds) > 0;
}
// A length the tenant ENTERED to the second (hours, minutes, seconds), for a recording whose length could
// not be read. It carries no `duration_detected_from`: nothing detected it.
export function hasTypedSeconds(form) {
  return !form?.duration_detected_from && Number(form?.duration_seconds) > 0;
}
export function formSeconds(form) {
  if (hasDetectedLength(form) || hasTypedSeconds(form)) return Math.round(Number(form.duration_seconds));
  return Math.max(0, Math.round(Number(form?.duration_minutes) || 0)) * 60;
}

// The recording's own length becomes the event's: seconds, the minutes that hold them, and which
// recording they were read from.
export function applyDetectedLength(form, { seconds, url }) {
  const whole = detectedSeconds(seconds);
  if (!whole || !url || url !== form.video_url) return false;
  form.duration_seconds = whole;
  form.duration_minutes = minutesFor(whole);
  form.duration_detected_from = url;
  return true;
}

// A length read from one recording never stays on another: replacing or removing the recording drops
// it. The whole minutes stay as the typed value they then are.
export function dropStaleLength(form) {
  // Only a DETECTED length names its recording, so only that can be seen to be stale here. An entered
  // one is dropped by the field itself when the recording is replaced or removed (forgetEnteredLength).
  if (!form || !form.duration_detected_from || hasDetectedLength(form)) return false;
  delete form.duration_seconds;
  delete form.duration_detected_from;
  return true;
}

// The length entered by hand, as hours, minutes and seconds: stored to the second, with the whole minutes
// that hold it, and no detected length beside it. Nothing entered is no length at all.
export function setTypedLength(form, { hours = 0, minutes = 0, seconds = 0 } = {}) {
  const part = (value) => Math.max(0, Math.floor(Number(value) || 0));
  const total = part(hours) * 3600 + part(minutes) * 60 + part(seconds);
  delete form.duration_detected_from;
  if (!total) {
    delete form.duration_seconds;
    form.duration_minutes = "";
    return 0;
  }
  form.duration_seconds = total;
  form.duration_minutes = minutesFor(total);
  return total;
}

// The form's length as the three numbers the entry shows.
export function lengthParts(form) {
  const total = formSeconds(form);
  return { hours: Math.floor(total / 3600), minutes: Math.floor((total % 3600) / 60), seconds: total % 60 };
}

// The recording was replaced or removed: a length ENTERED for the old one is not the new one's. Its whole
// minutes stay, as the rough figure they are, until the new recording's length is read or entered.
export function forgetEnteredLength(form) {
  if (!form || !hasTypedSeconds(form)) return false;
  delete form.duration_seconds;
  return true;
}

// What the event document carries for its length (`eventDocument` spreads this over the form's fields).
export function lengthFields(form) {
  if (form?.delivery !== "live" && hasDetectedLength(form)) {
    const seconds = Math.round(Number(form.duration_seconds));
    return { duration_seconds: seconds, duration_minutes: minutesFor(seconds), duration_detected_from: form.video_url };
  }
  if (form?.delivery !== "live" && hasTypedSeconds(form)) {
    const seconds = Math.round(Number(form.duration_seconds));
    return { duration_seconds: seconds, duration_minutes: minutesFor(seconds), duration_detected_from: undefined };
  }
  return { duration_seconds: undefined, duration_detected_from: undefined,
           duration_minutes: Number(form?.duration_minutes) || undefined };
}

// ---------------------------------------------------------------------------------------------------------
// Where a recording stands
// ---------------------------------------------------------------------------------------------------------

// source      "" | "upload" | "import" | "stored" (it was already on the event when the field opened)
// upload      "" | "working" | "done" | "failed"
// processing  "" | "working" | "done" | "failed" | "timeout"
// access      "" | "checking" | "ok" | "failed" | "unknown" (another site that does not answer a script)
// media       "" | "loading" | "metadata" | "ready" | "failed"
export function newRecording(url = "") {
  return {
    source: url ? "stored" : "", url: url || "", name: "", bytes: 0, percent: 0,
    upload: url ? "done" : "", processing: url ? "done" : "", access: "", media: url ? "loading" : "",
    seconds: 0, uploadId: "", error: "", mediaError: "",
  };
}

const ROW = (key, label, state, note = "") => ({ key, label, state, note });

// The four lines of the card: each `done`, `working`, `failed` or `waiting` (not reached yet).
export function recordingRows(rec) {
  const imported = rec.source === "import";
  const rows = [];

  rows.push(ROW("upload", imported ? "Copied from the link" : "Upload completed",
    rec.upload === "done" ? "done" : rec.upload === "failed" ? "failed" : rec.upload === "working" ? "working" : "waiting",
    rec.upload === "working" && !imported && rec.percent ? `${rec.percent}%` : ""));

  // Processed (the service's word) AND accessible (the address's own answer). Where the address cannot
  // be asked from a script -- another site -- the player having loaded it is the evidence.
  let access = "waiting", note = "";
  if (rec.upload === "done") {
    const loaded = rec.media === "metadata" || rec.media === "ready";
    if (rec.processing === "failed") [access, note] = ["failed", "Processing failed."];
    else if (rec.processing === "timeout") [access, note] = ["failed", "Processing is taking longer than expected."];
    else if (rec.processing === "working") [access, note] = ["working", "Processing…"];
    else if (rec.access === "failed") [access, note] = ["failed", "Its address did not answer."];
    else if (rec.access === "ok" || loaded) access = "done";
    else if (rec.media === "failed") [access, note] = ["failed", "It could not be loaded."];
    else access = "working";
  }
  rows.push(ROW("access", "Recording processed and accessible", access, note));

  const reached = access === "done";
  rows.push(ROW("metadata", "Video metadata loaded",
    !reached ? "waiting" : (rec.media === "metadata" || rec.media === "ready")
      ? (rec.seconds ? "done" : "failed") : rec.media === "failed" ? "failed" : "working",
    reached && (rec.media === "metadata" || rec.media === "ready") && !rec.seconds
      ? "The recording does not say how long it is. Enter its length below." : ""));

  rows.push(ROW("ready", "Ready to play",
    !reached ? "waiting" : rec.media === "ready" ? "done" : rec.media === "failed" ? "failed" : "working",
    reached && rec.media === "failed" ? (rec.mediaError || "This browser could not play it.") : ""));
  return rows;
}

// One word for the card's corner, and for a host that only needs to know whether to wait.
export function recordingStatus(rec) {
  if (!rec.source) return "empty";
  if (rec.upload === "working") return "uploading";
  if (rec.upload === "failed") return "failed";
  if (rec.processing === "working") return "processing";
  const rows = recordingRows(rec);
  if (rows.some((row) => row.state === "failed")) return "failed";
  return rows.every((row) => row.state === "done") ? "ready" : "checking";
}

// What can be tried again WITHOUT uploading again, or "".
//   "status"  ask the image service again (processing failed to report, or ran out of time)
//   "load"    point the player at the address again (it did not answer, or did not load)
export function retryKind(rec) {
  if (rec.upload !== "done") return "";
  if ((rec.processing === "timeout" || rec.processing === "failed") && rec.uploadId) return "status";
  if (rec.processing === "done" && (rec.access === "failed" || rec.media === "failed")) return "load";
  return "";
}

// A browser's media error, said plainly. Code 4 is what a 403 looks like to a <video>.
export function mediaErrorText(code) {
  if (code === 2) return "The connection dropped while it was loading.";
  if (code === 3) return "The file is damaged, or encoded in a way this browser cannot play.";
  if (code === 4) return "Its address did not return a video this browser can play.";
  return "This browser could not play it.";
}
