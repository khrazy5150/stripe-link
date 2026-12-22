// Runs the cropper's arithmetic (dashboard/src/composables/cropFrame.js) for tests/test_cropper_viewport.py.
// stdin: { cases: [{ ratio, room: { roomWidth, roomHeight, chromeHeight }, natural: { width, height },
//                    zoom: 0..1 (how far between least and most), at: { x, y } 0..1 (where in its range the
//                    picture is dragged to), crop: a stored rect to reopen }] }
import * as frames from "../dashboard/src/composables/cropFrame.js";

let text = "";
for await (const chunk of process.stdin) text += chunk;
const { cases } = JSON.parse(text);

const out = cases.map((one) => {
  const frame = frames.referenceFrame(one.ratio);
  const drawn = frames.drawnFrame(one.ratio, one.room || {});
  const result = { frame, drawn };
  if (one.natural) {
    const least = frames.minScale(one.natural, frame);
    const most = frames.maxScale(one.natural, frame);
    let scale = least + (most - least) * (one.zoom || 0);
    let offset;
    if (one.crop) ({ scale, offset } = frames.transformOf(one.crop, one.natural, frame));
    else if (one.at) {
      offset = frames.clampOffset({ x: (frame.width - one.natural.width * scale) * one.at.x,
                                    y: (frame.height - one.natural.height * scale) * one.at.y }, scale, one.natural, frame);
    } else offset = frames.centred(scale, one.natural, frame);
    // A drag of (dx, dy) pixels ON SCREEN, as the component turns it into the reference frame's.
    if (one.drag) {
      offset = frames.clampOffset({ x: offset.x + one.drag.x / drawn.factor, y: offset.y + one.drag.y / drawn.factor },
                                  scale, one.natural, frame);
    }
    result.least = least;
    result.most = most;
    result.rect = frames.cropRect({ scale, offset }, one.natural, frame, one.ratio);
    // What is drawn: the image's box and where it sits, in screen pixels.
    result.image = { width: one.natural.width * scale * drawn.factor, height: one.natural.height * scale * drawn.factor,
                     x: offset.x * drawn.factor, y: offset.y * drawn.factor };
  }
  return result;
});
process.stdout.write(JSON.stringify(out));
