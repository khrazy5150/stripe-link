// What the shared image control DOES: upload, crop, recover, fail. `ImageUploadField.vue` draws it.
//
// Three rules, each of which was a defect found signed in on 2026-12-20 (plans/WEBINAR_SALES.md §26.33):
//
// 1. NOTHING IS STORED UNTIL "USE THIS PHOTO". An upload is held here while the tenant frames it. Cancel,
//    or a crop that fails, leaves the image and the crop the document already had. Before this, picking a
//    file replaced the stored image at once and cancelling left the tenant with a photo they never chose.
// 2. A CROP ALWAYS READS THE ORIGINAL. The id of the upload is in the stored URL (utils/imageAsset.js),
//    so an image whose id was never kept is looked up, not refused.
// 3. A FAILURE IS SAID WHERE THE TENANT IS LOOKING: inside the cropper when it is open, beside the field
//    when it is not, and as a toast above everything either way. And it is withdrawn the moment they try
//    again, cancel or succeed -- a message that outlives its cause is a second defect.
//
// No Vue and no network here: the component passes `reactive` state and the real calls, the tests pass a
// plain object and fakes (tests/image_field_harness.mjs).

export const ORIGINAL_UNAVAILABLE =
  "The original of this image is not available, so it cannot be cropped again. Upload the image again to crop it.";
export const ORIGINAL_UNCHECKED =
  "We could not reach the image service to open this image for cropping. Nothing was changed. Try again.";
export const CROP_FAILED = "The crop could not be applied. Your image was not changed. Try again.";
export const UPLOAD_FAILED = "The image could not be uploaded. Your image was not changed. Try again.";

export function imageFieldState() {
  return {
    uploading: false,   // a file is on its way up, or a crop is being baked
    waiting: false,     // ...and the crop has not been asked for yet: the image is still being checked
                        // for readiness (composables/imageReadiness.js), so Cancel still works
    checking: false,    // the service is being asked which original this image came from
    cropping: false,    // the cropper is open
    error: "",
    pending: null,      // { url, id, originalUrl }: uploaded, shown in the cropper, not yet the tenant's choice
    asset: { url: "", id: "", originalUrl: "" },   // what is known about the STORED image, and for which URL
  };
}

/**
 * `read()` answers `{ value, crop }` as the parent has them now. `emit(name, payload)` is the component's.
 * `deps`: `uploader(file)`, `crop(id, rect, box)`, `box(ar, longEdge)`, `recover(url)`, `idFromUrl(url)`,
 * `notify({title, message})`.
 */
export function createImageField(state, { read, emit, bake = false, bakeWidth = 1600, deps }) {
  // The id is trusted only for the URL it was learned for. A parent can swap the image under the field
  // ("use the product's image"), and cropping the previous upload's original would then replace it.
  const storedId = () => {
    const { value, crop } = read();
    if (state.asset.id && state.asset.url === value) return state.asset.id;
    return crop?.image_id || "";
  };
  const storedOriginal = () => {
    const { value, crop } = read();
    if (state.asset.originalUrl && state.asset.url === value) return state.asset.originalUrl;
    return crop?.original_url || value || "";
  };

  function fail(title, message) {
    state.error = message;
    deps.notify?.({ title, message });
  }

  // The crop in hand, if any. Its `signal` is how Cancel, or the field going away, stops a crop that is
  // still waiting for its image from ever being asked for.
  let attempt = null;

  // Can Crop be offered at all? Answered without a request, so the button is right before it is pressed.
  function croppable() {
    const { value } = read();
    if (!value) return false;
    if (!bake) return true;   // a placement crop is CSS over whatever the URL shows
    return Boolean(storedId() || deps.idFromUrl(value));
  }

  // What the cropper shows: the upload being framed, else the whole original, else the stored image.
  function source() {
    if (state.pending) return state.pending.originalUrl || state.pending.url;
    return storedOriginal();
  }

  async function open() {
    if (state.uploading || state.checking) return;
    state.error = "";
    const { value } = read();
    if (!value) return;
    if (!bake || storedId()) { state.cropping = true; return; }
    state.checking = true;
    try {
      const found = await deps.recover(value);
      if (!found) { fail("This image cannot be cropped", ORIGINAL_UNAVAILABLE); return; }
      state.asset = { url: value, id: found.id, originalUrl: found.originalUrl };
      state.cropping = true;
    } catch (err) {
      // Not being able to ASK is not the same as the original being gone. Saying "upload it again" here
      // would send the tenant to redo work because of a dropped connection.
      fail("This image could not be opened", ORIGINAL_UNCHECKED);
    } finally {
      state.checking = false;
    }
  }

  async function pick(file) {
    if (!file || state.uploading) return;
    state.error = "";
    state.uploading = true;
    try {
      const result = await deps.uploader(file);
      const url = typeof result === "string" ? result : result?.url;
      if (!url) throw new Error(UPLOAD_FAILED);
      const id = (typeof result === "object" && result?.imageId) || "";
      if (bake && !id) {
        // Nothing to crop from (an uploader that answers a bare URL): the upload is the whole choice.
        emit("update:modelValue", url);
        emit("update:crop", null);
        return;
      }
      state.pending = { url, id, originalUrl: url };
      state.cropping = true;
    } catch (err) {
      fail("The image was not uploaded", err?.message || UPLOAD_FAILED);
    } finally {
      state.uploading = false;
    }
  }

  async function apply(rect) {
    if (state.uploading) return;
    const pending = state.pending;
    if (!bake) {
      if (pending) emit("update:modelValue", pending.url);
      emit("update:crop", rect);
      close();
      return;
    }
    const id = pending ? pending.id : storedId();
    const original = pending ? pending.originalUrl : storedOriginal();
    state.error = "";
    if (!id) { fail("This image cannot be cropped", ORIGINAL_UNAVAILABLE); return; }
    state.uploading = true;
    state.waiting = true;
    const mine = { controller: new AbortController() };
    attempt = mine;
    try {
      const url = await deps.crop(id, rect, deps.box(rect.ar, bakeWidth), {
        signal: mine.controller.signal,
        onSubmit: () => { if (attempt === mine) state.waiting = false; },
      });
      // Cancelled while it waited, and whatever answered did so anyway: nothing is changed.
      if (attempt !== mine) return;
      if (!url) throw new Error(CROP_FAILED);
      emit("update:modelValue", url);
      // The rect is kept so the crop stays re-editable, alongside what it needs to crop the ORIGINAL again.
      emit("update:crop", { ...rect, image_id: id, original_url: original });
      state.asset = { url, id, originalUrl: original };
      close();
    } catch (err) {
      // Cancelled: the tenant did that, and is told nothing.
      if (attempt !== mine || err?.code === "crop_cancelled") return;
      // The cropper stays open with its framing: the tenant retries without starting again.
      fail("The crop was not applied", err?.message || CROP_FAILED);
    } finally {
      if (attempt === mine) {
        attempt = null;
        state.uploading = false;
        state.waiting = false;
      }
    }
  }

  // Stop a crop that is still waiting for its image. False once the crop has been asked for.
  function abandon() {
    if (!attempt) return !state.uploading;
    if (!state.waiting) return false;
    attempt.controller.abort();
    attempt = null;
    state.uploading = false;
    state.waiting = false;
    return true;
  }

  // Leaving the cropper, by Cancel or by success. An upload that was never confirmed is let go.
  function close() {
    state.cropping = false;
    state.pending = null;
    state.error = "";
  }

  function cancel() {
    // A crop that has been asked for cannot be called back (see ImageCropper); one still waiting for its
    // image can, and is then never asked for.
    if (!abandon()) return;
    close();
  }

  // The field is going away (its screen closed, its step left): a waiting crop must not arrive later.
  function leave() {
    abandon();
  }

  return { croppable, source, open, pick, apply, cancel, leave };
}
