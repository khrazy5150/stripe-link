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
    crop: async (id, rect, box) => { calls.push(["crop", id, rect, box]); return next("crop", `https://images.juniorbay.com/products/${id}/custom_${box.width}x${box.height}_abc123.webp`); },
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
  else if (action === "swap") { parent.value = arg; }
  trail.push({ action, croppable: field.croppable(), source: field.source(), cropping: state.cropping,
               error: state.error, pending: Boolean(state.pending), value: parent.value, crop: parent.crop,
               emits: emits.length, toasts: toasts.length });
}
console.log(JSON.stringify({ emits, toasts, calls, trail, state, parent, croppable: field.croppable(),
                             words: { ...words, createImageField: undefined, imageFieldState: undefined } }));
