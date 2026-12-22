/**
 * When an uploaded image may be CROPPED, which is later than when it may be SHOWN.
 *
 * An upload is shown as soon as one rendition loads (api/uploads.js `pollImageUrl`): that is right for
 * showing it and is reached part-way through processing. A crop needs more. The image service finds the
 * original through the newest record it holds for the image, and the record its processor writes WHILE
 * it works does not say where the original is; only the one written at the end does. So from the start
 * of processing to its end a crop is refused "Original not found" (9:03:52 PM, 2026-12-21: a crop two
 * seconds before a 3000 x 4000 photograph finished; plans/WEBINAR_SALES.md 26.82 C). That is the image
 * service's defect and is to be corrected there when it is next opened. Until then, and afterwards as the
 * honest thing to do, the dashboard asks the service whether processing has FINISHED before it asks for
 * a crop.
 *
 * Readiness, not patience: the wait ends on the service's own answer (`complete`, or a failure), is
 * bounded, and nothing is retried blind. An image already known to be complete is not asked about again.
 */

export const IMAGE_STILL_PROCESSING =
  "This image is still being prepared, so the crop was not applied. Your image was not changed. Try again in a moment.";
export const IMAGE_PROCESSING_FAILED =
  "This image could not be processed, so it cannot be cropped. Your image was not changed. Upload it again.";
export const IMAGE_RECORD_MISSING =
  "The original of this image is not available, so it cannot be cropped. Your image was not changed. Upload the image again to crop it.";

export const READY_TIMEOUT_MS = 60000;
const FIRST_DELAY_MS = 400;
const LONGEST_DELAY_MS = 3000;

// Cancel, or leaving the cropper, while it was waiting. Not a failure: nothing is said about it.
export class CropCancelled extends Error {
  constructor() {
    super("The crop was cancelled.");
    this.code = "crop_cancelled";
  }
}
export const isCancelled = (problem) => problem?.code === "crop_cancelled";

function problem(message, code) {
  return Object.assign(new Error(message), { code });
}

/**
 * `status(imageId)` answers the service's status body, or throws (with `.status` when the service
 * answered). `scope()` names where an image id is being asked about -- the API the dashboard is talking
 * to -- so what one environment said is never believed about another.
 */
export function createReadiness({ status, scope = () => "", sleep, now = () => Date.now(), timeoutMs = READY_TIMEOUT_MS }) {
  const complete = new Set();     // `${scope}|${id}`: the service has said this image finished
  const waits = new Map();        // one question in flight per image, however many are waiting on it

  const keyOf = (imageId) => `${scope()}|${imageId}`;

  async function ask(imageId, key) {
    const deadline = now() + timeoutMs;
    let delay = FIRST_DELAY_MS;
    for (;;) {
      let body = null;
      try {
        body = await status(imageId);
      } catch (refusal) {
        // The service answered that it holds no such image: waiting cannot change that.
        if (refusal?.status === 404) throw problem(IMAGE_RECORD_MISSING, "image_not_found");
        // Anything else (the network, a gateway) says nothing about the image; ask again while there is time.
      }
      if (body?.status === "complete") {
        complete.add(key);
        return;
      }
      // The processor writes "error"; "failed" is what older callers looked for. Either is the end.
      if (body?.status === "error" || body?.status === "failed") throw problem(IMAGE_PROCESSING_FAILED, "image_processing_failed");
      if (now() + delay > deadline) throw problem(IMAGE_STILL_PROCESSING, "image_not_ready");
      await sleep(delay);
      delay = Math.min(LONGEST_DELAY_MS, Math.ceil(delay * 1.3));
    }
  }

  // Resolves once the image is complete. Rejects with the reason it never will be, with a timeout, or
  // with CropCancelled the moment `signal` is aborted (the question itself may finish unheard).
  async function until(imageId, { signal } = {}) {
    if (signal?.aborted) throw new CropCancelled();
    const key = keyOf(imageId);
    if (complete.has(key)) return;
    let wait = waits.get(key);
    if (!wait) {
      wait = ask(imageId, key).finally(() => waits.delete(key));
      wait.catch(() => {});       // every waiter may have left; a refusal nobody hears is not an error
      waits.set(key, wait);
    }
    await new Promise((resolve, reject) => {
      const stop = () => reject(new CropCancelled());
      signal?.addEventListener?.("abort", stop, { once: true });
      wait.then(resolve, reject).finally(() => signal?.removeEventListener?.("abort", stop));
    });
    if (signal?.aborted) throw new CropCancelled();
  }

  // The whole rule, in order: ready, still wanted, then -- and only then -- `send()`. `onSubmit` is told
  // at the moment the request goes out, after which it cannot be called back.
  async function whenReady(imageId, send, { signal, onSubmit } = {}) {
    await until(imageId, { signal });
    if (signal?.aborted) throw new CropCancelled();
    onSubmit?.();
    return send();
  }

  return {
    until,
    whenReady,
    // The upload's own polling saw `complete`: nothing more to ask.
    note: (imageId) => { if (imageId) complete.add(keyOf(imageId)); },
    known: (imageId) => complete.has(keyOf(imageId)),
  };
}

/**
 * One press of "Use this photo", from the press to the answer. `crop(id, rect, box, { signal, onSubmit })`
 * is api/uploads.js `cropImage`. `onPhase(phase)` hears "waiting" (the image is not known to be ready;
 * Cancel still works), "sending" (the crop has been asked for and cannot be called back) and "" (over).
 *
 * A second press while one is in hand is refused (null), and `cancel()` answers whether the cropper may
 * close: yes when nothing is in hand or the wait was abandoned, no once the crop has been sent.
 */
export function createCropAttempt({ crop, onPhase = () => {} }) {
  let current = null;

  async function run(imageId, rect, box) {
    if (current) return null;
    const attempt = { controller: new AbortController(), phase: "waiting" };
    current = attempt;
    onPhase("waiting");
    try {
      return await crop(imageId, rect, box, {
        signal: attempt.controller.signal,
        onSubmit: () => {
          attempt.phase = "sending";
          if (current === attempt) onPhase("sending");
        },
      });
    } finally {
      if (current === attempt) {
        current = null;
        onPhase("");
      }
    }
  }

  function cancel() {
    if (!current) return true;
    if (current.phase !== "waiting") return false;
    current.controller.abort();
    current = null;
    onPhase("");
    return true;
  }

  return { run, cancel, busy: () => Boolean(current) };
}
