// Runs composables/imageField.js and utils/imageAsset.js in Node for tests/test_image_field_flow.py.
// A scenario is JSON on stdin: the parent's starting { value, crop }, the mode, what the fakes answer, and
// the steps a tenant takes. The answer is every emit, every toast and the field's state after each step.
import { createImageField, imageFieldState } from "../dashboard/src/composables/imageField.js";
import * as words from "../dashboard/src/composables/imageField.js";
import { assetFromStatus, imageFolder, imageIdFromUrl } from "../dashboard/src/utils/imageAsset.js";

const HOSTS = ["images.juniorbay.net", "https://images.juniorbay.com"];
const input = JSON.parse(await new Promise((resolve) => {
  let text = ""; process.stdin.on("data", (chunk) => (text += chunk)); process.stdin.on("end", () => resolve(text));
}));

if (input.ids) {
  console.log(JSON.stringify({ ids: input.ids.map((url) => imageIdFromUrl(url, HOSTS)),
                               folders: input.ids.map(imageFolder) }));
  process.exit(0);
}
if (input.status) {
  console.log(JSON.stringify({ asset: assetFromStatus(input.url, imageIdFromUrl(input.url, HOSTS), input.status) }));
  process.exit(0);
}

const parent = { value: input.value || "", crop: input.crop || null };
const emits = [], toasts = [], calls = [], trail = [];
const state = imageFieldState();
const gates = [];
const holds = [];
let pressed = null;
const settle = async () => { for (let i = 0; i < 20; i += 1) await Promise.resolve(); };
const fakes = input.fakes || {};
// Each fake answers its queued results in order; "throw:<message>" throws.
const next = (name, fallback) => {
  const queue = fakes[name] || [];
  const answer = queue.length ? queue.shift() : fallback;
  if (typeof answer === "string" && answer.startsWith("throw:")) throw new Error(answer.slice(6));
  return answer;
};
const field = createImageField(state, {
  read: () => ({ value: parent.value, crop: parent.crop }),
  emit: (name, payload) => {
    emits.push([name, payload]);
    if (name === "update:modelValue") parent.value = payload;
    if (name === "update:crop") parent.crop = payload;
  },
  bake: input.bake !== false,
  bakeWidth: 1600,
  deps: {
    uploader: async (file) => { calls.push(["upload", file]); return next("upload", { url: `https://images.juniorbay.com/products/0cNEWupload1/small.webp`, imageId: "0cNEWupload1" }); },
    // The real one (api/uploads.js `cropImage`) waits for the image to be ready before it asks. With
    // `gated`, this waits the same way until a "ready" step, and a Cancel in the meantime ends it; "crop"
    // is recorded only when the request would really have gone out.
    crop: async (id, rect, box, options = {}) => {
      calls.push(["crop-wait", id]);
      if (input.gated) {
        await new Promise((resolve, reject) => {
          gates.push(resolve);
          options.signal?.addEventListener("abort", () => reject(Object.assign(new Error("cancelled"), { code: "crop_cancelled" })));
        });
      }
      options.onSubmit?.();
      calls.push(["crop", id, rect, box]);
      // `held`: the request itself stays in flight until a "release" step.
      if (input.held) await new Promise((resolve) => holds.push(resolve));
      return next("crop", `https://images.juniorbay.com/products/${id}/custom_${box.width}x${box.height}_abc123.webp`);
    },
    box: (ar, edge) => ({ width: edge, height: Math.round(edge / ar) }),
    recover: async (url) => {
      calls.push(["recover", url]);
      const answer = next("recover", undefined);
      if (answer !== undefined) return answer;
      const id = imageIdFromUrl(url, HOSTS);
      return id ? { id, originalUrl: `https://images.juniorbay.com/products/${id}/large.webp` } : null;
    },
    idFromUrl: (url) => imageIdFromUrl(url, HOSTS),
    notify: (toast) => toasts.push(toast),
  },
});

for (const step of input.steps || []) {
  const [action, arg] = Array.isArray(step) ? step : [step];
  if (action === "open") await field.open();
  else if (action === "pick") await field.pick(arg || "photo.png");
  else if (action === "apply") await field.apply(arg || { x: 0, y: 0.1, w: 1, h: 0.5625, ar: 1.77778 });
  else if (action === "cancel") field.cancel();
  // "Use this photo" without waiting for the answer, so the next step can happen while it is in hand.
  else if (action === "press") { pressed = field.apply(arg || { x: 0, y: 0.1, w: 1, h: 0.5625, ar: 1.77778 }); await settle(); }
  // The image has finished processing: every waiting crop goes out.
  else if (action === "ready") { gates.splice(0).forEach((open) => open()); await settle(); if (pressed && !input.held) await pressed; }
  else if (action === "release") { holds.splice(0).forEach((open) => open()); await settle(); if (pressed) await pressed; }
  // The field's screen closes.
  else if (action === "leave") { field.leave(); await settle(); }
  else if (action === "swap") { parent.value = arg; }
  trail.push({ action, croppable: field.croppable(), source: field.source(), cropping: state.cropping,
               error: state.error, pending: Boolean(state.pending), value: parent.value, crop: parent.crop,
               uploading: state.uploading, waiting: state.waiting,
               emits: emits.length, toasts: toasts.length });
}
console.log(JSON.stringify({ emits, toasts, calls, trail, state, parent, croppable: field.croppable(),
                             words: { ...words, createImageField: undefined, imageFieldState: undefined } }));
