// Runs the page's own session-player script (the block runtime/html.py emits) in Node against a stand-in
// video element and a clock the test controls, for tests/test_webinar_playback_sync.py.
//
// Input on stdin: { script, late, length, skew, steps }. Time moves only when a step says so. A "tick" is
// one second: the clock advances, a playing and unstalled video advances with it, then the page's
// once-a-second timer runs (unless the tab is hidden, when a browser holds timers back).
// Output: every position the SCRIPT set on the player, with the second it did so, and a row per step.
const input = JSON.parse(await new Promise((resolve) => {
  let text = ""; process.stdin.on("data", (chunk) => (text += chunk)); process.stdin.on("end", () => resolve(text));
}));

let nowMs = 1_900_000_000_000;
const start = nowMs;
const RealDate = Date;
globalThis.Date = class extends RealDate { static now() { return nowMs; } };
const second = () => Math.round((nowMs - start) / 1000);

const listeners = { video: {}, document: {} };
const fire = (where, name) => (listeners[where][name] || []).forEach((fn) => fn({ preventDefault() {} }));
const sets = [];      // positions the script set
let position = 0, simulating = false, stalled = false;
const startsAt = Math.floor(nowMs / 1000) + (input.skew || 0) - (input.late || 0);
const video = {
  dataset: { startsAt: String(startsAt), endsAt: String(startsAt + (input.length || 600)) },
  paused: true, muted: false, seeking: false, readyState: 4, offsetParent: {},
  get currentTime() { return position; },
  set currentTime(value) {
    if (simulating) { position = value; return; }
    sets.push({ at: second(), from: Math.round(position * 10) / 10, to: Math.round(value * 10) / 10 });
    position = value;
    video.seeking = true; fire("video", "seeking"); video.seeking = false;
  },
  getAttribute: (name) => (name === "src" ? "https://cdn.example/v.mp4" : null),
  addEventListener: (name, fn) => (listeners.video[name] = (listeners.video[name] || []).concat(fn)),
  closest: () => null,
  play() { video.paused = false; fire("video", "play"); fire("video", "playing"); return Promise.resolve(); },
  pause() { video.paused = true; fire("video", "pause"); },
};
const timers = [];
const doc = {
  hidden: false,
  querySelector: (selector) => (selector === "[data-event-player]" ? video : null),
  addEventListener: (name, fn) => (listeners.document[name] = (listeners.document[name] || []).concat(fn)),
};
const sent = [];
const run = new Function("document", "window", "setInterval", "roomSkew", "knownRegistrant", "roomSend", input.script);
run(doc, { addEventListener() {} }, (fn) => timers.push(fn), input.skew || 0, false, (body) => sent.push(body));
await Promise.resolve();

const edge = () => Math.max(0, Math.min(Math.floor(nowMs / 1000) + (input.skew || 0), Number(video.dataset.endsAt)) - startsAt);
const rows = [];
for (const step of input.steps || []) {
  const [action, arg] = Array.isArray(step) ? step : [step];
  if (action === "tick") {
    for (let i = 0; i < (arg || 1); i++) {
      nowMs += 1000;
      if (!video.paused && !stalled) { simulating = true; video.currentTime = position + 1; simulating = false; }
      if (!doc.hidden) timers.forEach((fn) => fn());
      await Promise.resolve();
    }
  } else if (action === "stall") { stalled = true; video.readyState = 2; fire("video", "waiting"); }
  else if (action === "resume") { stalled = false; video.readyState = 4; fire("video", "playing"); }
  else if (action === "stutter") { fire("video", "waiting"); }                // a stall too short to lose a second
  else if (action === "hide") { doc.hidden = true; fire("document", "visibilitychange"); }
  else if (action === "show") { doc.hidden = false; fire("document", "visibilitychange"); }
  else if (action === "pause") { video.pause(); }
  else if (action === "drag") { video.currentTime = arg; }                     // a seek the script did not ask for
  else if (action === "lose") { simulating = true; video.currentTime = position - arg; simulating = false; }
  rows.push({ action, at: second(), clock: edge(), player: Math.round(position * 10) / 10,
              behind: Math.round((edge() - position) * 10) / 10, paused: video.paused, sets: sets.length });
}
console.log(JSON.stringify({ sets, rows, sent, behind: Math.round((edge() - position) * 10) / 10, paused: video.paused }));
