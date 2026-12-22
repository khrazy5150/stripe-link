/**
 * The cropper's arithmetic, apart from the cropper (components/shared/ImageCropper.vue).
 *
 * TWO SIZES, KEPT APART (author, 2026-12-21, plans/WEBINAR_SALES.md 26.81). The crop is worked out on a
 * REFERENCE frame that is always 420 wide and as tall as the shape makes it. What is on screen is that
 * frame DRAWN at whatever size the window leaves room for, in both directions. Zoom, position and the
 * stored rect are reference-frame numbers and never see the drawn size, so the same framing gives the
 * same crop in a tall window, a short one and on a phone, and resizing the window while the cropper is
 * open changes the picture's size and nothing else.
 *
 * Before this the frame was sized by the window's WIDTH alone: a portrait shape made it 420 x 630 and
 * taller, which in an ordinary laptop window pushed the zoom and the buttons below the fold.
 */

// The frame the crop is worked out on. Also the widest it is ever drawn.
export const REFERENCE_WIDTH = 420;
// What the dialog keeps beside the frame: the backdrop's and the panel's own padding, and a little air.
export const SIDE_ROOM = 96;
// Below this the picture cannot be seen well enough to place. A window too small even for this scrolls
// the dialog, as it always could, rather than drawing a frame nobody can use.
export const SMALLEST_SIDE = 96;
// What the title, the shapes, the zoom and the buttons take when they cannot be measured (no layout yet).
export const USUAL_CHROME_HEIGHT = 260;

export function referenceFrame(ratio) {
  const shape = ratio > 0 ? ratio : 1;
  return { width: REFERENCE_WIDTH, height: Math.round(REFERENCE_WIDTH / shape) };
}

// How large the frame is DRAWN: as wide as the reference, unless the room -- across, or down once
// everything else in the dialog has its place -- is less. `factor` is drawn / reference.
export function drawnFrame(ratio, { roomWidth, roomHeight, chromeHeight = USUAL_CHROME_HEIGHT } = {}) {
  const frame = referenceFrame(ratio);
  const across = Number.isFinite(roomWidth) ? roomWidth - SIDE_ROOM : frame.width;
  const down = Number.isFinite(roomHeight) ? roomHeight - chromeHeight : frame.height;
  // The HEIGHT never shrinks it so far that the shorter side cannot be used. The width always wins: a
  // frame wider than the window was the one thing the old sizing already prevented.
  const floor = SMALLEST_SIDE / Math.min(frame.width, frame.height);
  const factor = Math.max(0.01, Math.min(1, across / frame.width, Math.max(down / frame.height, floor)));
  return { width: Math.round(frame.width * factor), height: Math.round(frame.height * factor), factor };
}

// Below this the image cannot cover the frame and gaps appear at the edges, so it is the floor for zoom.
export function minScale(natural, frame) {
  if (!natural.width || !natural.height) return 1;
  return Math.max(frame.width / natural.width, frame.height / natural.height);
}

// Never enlarge past native resolution: upscaling produces a soft image the tenant cannot diagnose. An
// image smaller than the frame is the exception -- it has to be enlarged to cover at all.
export function maxScale(natural, frame) {
  return Math.max(1, minScale(natural, frame));
}

export function clampOffset(next, atScale, natural, frame) {
  const w = natural.width * atScale;
  const h = natural.height * atScale;
  return {
    x: Math.min(0, Math.max(frame.width - w, next.x)),
    y: Math.min(0, Math.max(frame.height - h, next.y)),
  };
}

export function centred(atScale, natural, frame) {
  return clampOffset({
    x: (frame.width - natural.width * atScale) / 2,
    y: (frame.height - natural.height * atScale) / 2,
  }, atScale, natural, frame);
}

// Reopening: the transform a stored rect describes.
export function transformOf(crop, natural, frame) {
  const least = minScale(natural, frame);
  const scale = Math.min(maxScale(natural, frame), Math.max(least, frame.width / (crop.w * natural.width)));
  return {
    scale,
    offset: clampOffset({ x: -crop.x * natural.width * scale, y: -crop.y * natural.height * scale }, scale, natural, frame),
  };
}

// The frame shows the region starting at -offset; as fractions of the source. Rounded to the fifth
// decimal: enough precision for any real image, and it keeps the stored document and the generated cache
// key stable instead of churning on floating-point noise.
export function cropRect({ scale, offset }, natural, frame, ratio) {
  const w = natural.width * scale;
  const h = natural.height * scale;
  const round = (n) => Math.round(n * 1e5) / 1e5;
  return {
    x: round(Math.min(Math.max(-offset.x / w, 0), 1)),
    y: round(Math.min(Math.max(-offset.y / h, 0), 1)),
    w: round(Math.min(frame.width / w, 1)),
    h: round(Math.min(frame.height / h, 1)),
    ar: round(ratio),
  };
}
