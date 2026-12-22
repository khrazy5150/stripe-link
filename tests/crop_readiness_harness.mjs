// Runs composables/imageReadiness.js in Node for tests/test_crop_readiness.py, on a clock the test moves.
// stdin: { statuses: { <scope>|<imageId>: [answer, ...] }, timeoutMs, steps: [...] }
//   an answer is a status body, "throw:404" (the service says it has no such image) or "throw:net";
//   the last answer repeats. The scope is the API the dashboard is talking to.
// steps:
//   ["press", imageId, name?]  "Use this photo": starts an attempt (createCropAttempt) and does not wait
//   ["tick", n?]               the pending waits' timers fire, n times (default 1)
//   ["cancel", name?]          Cancel / the cropper going away
//   ["scope", value]           the dashboard switches environment
//   ["note", imageId]          the upload's own polling saw `complete`
//   ["crop", "throw:<msg>"]    what the next crop request answers
//   ["hold"] / ["release"]     the crop request stays in flight until released
// The answer: every status question, every crop request, each attempt's outcome and phases, the clock.
import { createCropAttempt, createReadiness, isCancelled } from "../dashboard/src/composables/imageReadiness.js";
import * as words from "../dashboard/src/composables/imageReadiness.js";

let text = "";
for await (const chunk of process.stdin) text += chunk;
const input = JSON.parse(text);

let clock = 0;
let scope = input.scope || "https://dev.api";
const asked = [], sent = [], sleeps = [], timers = [];
const queues = JSON.parse(JSON.stringify(input.statuses || {}));
const cropAnswers = [];
const held = [];
let holding = false;

const readiness = createReadiness({
  scope: () => scope,
  now: () => clock,
  timeoutMs: input.timeoutMs || 60000,
  sleep: (ms) => new Promise((resolve) => { sleeps.push(ms); timers.push({ at: clock + ms, resolve }); }),
  status: async (imageId) => {
    asked.push(`${scope}|${imageId}@${clock}`);
    const queue = queues[`${scope}|${imageId}`] || queues[imageId] || [{ status: "complete" }];
    const answer = queue.length > 1 ? queue.shift() : queue[0];
    if (answer === "throw:404") throw Object.assign(new Error("Image not found"), { status: 404 });
    if (typeof answer === "string" && answer.startsWith("throw:")) throw new Error(answer.slice(6));
    return answer;
  },
});

// api/uploads.js `cropImage`, with the request itself faked: the order is the module's own (`whenReady`).
const crop = (imageId, rect, box, options) => readiness.whenReady(imageId, async () => {
  sent.push(`${scope}|${imageId}@${clock}`);
  if (holding) await new Promise((resolve) => held.push(resolve));
  const answer = cropAnswers.shift();
  if (typeof answer === "string" && answer.startsWith("throw:")) throw new Error(answer.slice(6));
  return `https://cdn/${imageId}/custom_${box.width}x${box.height}.webp`;
}, options);

const attempts = {};
const flush = async () => { for (let i = 0; i < 30; i += 1) await Promise.resolve(); };
const attemptOf = (name) => {
  if (!attempts[name]) {
    const record = { phases: [], outcomes: [] };
    record.attempt = createCropAttempt({ crop, onPhase: (phase) => record.phases.push(phase) });
    attempts[name] = record;
  }
  return attempts[name];
};

for (const [action, a, b] of input.steps || []) {
  if (action === "press") {
    const record = attemptOf(b || "field");
    record.attempt.run(a, { x: 0, y: 0, w: 1, h: 1, ar: 1 }, { width: 1600, height: 1600 }).then(
      (url) => record.outcomes.push(url === null ? "refused: one already in hand" : `applied ${url}`),
      (problem) => record.outcomes.push(isCancelled(problem) ? "cancelled" : `failed: ${problem.code || ""}: ${problem.message}`));
  } else if (action === "tick") {
    for (let i = 0; i < (a || 1); i += 1) {
      const due = timers.splice(0);
      if (!due.length) break;
      clock = Math.max(clock, ...due.map((timer) => timer.at));
      due.forEach((timer) => timer.resolve());
      await flush();
    }
  } else if (action === "cancel") {
    const record = attemptOf(a || "field");
    record.cancelled = [...(record.cancelled || []), record.attempt.cancel()];
  } else if (action === "scope") scope = a;
  else if (action === "note") readiness.note(a);
  else if (action === "crop") cropAnswers.push(a);
  // The crop request itself takes a while: ["hold"] before the press, ["release"] to let it answer.
  else if (action === "hold") holding = true;
  else if (action === "release") { holding = false; held.splice(0).forEach((open) => open()); }
  await flush();
}

process.stdout.write(JSON.stringify({
  asked, sent, sleeps, clock, waiting: timers.length,
  attempts: Object.fromEntries(Object.entries(attempts).map(([name, record]) =>
    [name, { phases: record.phases, outcomes: record.outcomes, cancelled: record.cancelled || [], busy: record.attempt.busy() }])),
  words: { stillProcessing: words.IMAGE_STILL_PROCESSING, failed: words.IMAGE_PROCESSING_FAILED,
           missing: words.IMAGE_RECORD_MISSING, timeout: words.READY_TIMEOUT_MS },
}));
