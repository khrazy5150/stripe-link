// Runs composables/recording.js (and eventForm.js's document) in plain Node for tests/test_recording_field.py:
// a list of steps on stdin, their results on stdout. No DOM and no network: the image service's status
// and the clock are scripted by the test.
import * as recording from "../dashboard/src/composables/recording.js";
import { eventDocument, flashProblem, revealProblem } from "../dashboard/src/composables/eventForm.js";

const input = JSON.parse(await new Promise((resolve) => {
  let text = "";
  process.stdin.on("data", (chunk) => { text += chunk; });
  process.stdin.on("end", () => resolve(text));
}));

const out = [];
let rec = recording.newRecording("");
let form = {};
for (const step of input.steps) {
  try {
    if (step.do === "poll") {
      // `answers` is what the status endpoint says on each successive check; the last one repeats.
      // "throw" is a status request that failed.
      let clock = 0, asked = 0;
      const waits = [];
      const status = async () => {
        const answer = step.answers[Math.min(asked, step.answers.length - 1)];
        asked += 1;
        if (answer === "throw") throw new Error("status request failed");
        return answer;
      };
      const wait = async (ms) => { waits.push(ms); clock += ms; };
      try {
        const url = await recording.pollVideo("up_1", { status, wait, now: () => clock, timeoutMs: step.timeoutMs || 360000 });
        out.push({ url, asked, waited: clock });
      } catch (problem) {
        out.push({ error: problem.message, code: problem.code, uploadId: problem.uploadId, asked, waited: clock });
      }
    } else if (step.do === "call") {
      out.push(recording[step.fn](...(step.args || [])));
    } else if (step.do === "rec") {
      // A new card state, or changes to the one in hand; answers with what the card would show.
      if (step.new !== undefined) rec = recording.newRecording(step.new);
      Object.assign(rec, step.set || {});
      out.push({ rows: Object.fromEntries(recording.recordingRows(rec).map((row) => [row.key, row.state])),
                 notes: Object.fromEntries(recording.recordingRows(rec).map((row) => [row.key, row.note])),
                 labels: recording.recordingRows(rec).map((row) => row.label),
                 status: recording.recordingStatus(rec), retry: recording.retryKind(rec) });
    } else if (step.do === "form") {
      // The event form, as the recording field changes it; answers with the form and its document.
      if (step.new) form = { delivery: "auto", schedule_kind: "manual", rule: {}, occurrences: [], ...step.new };
      Object.assign(form, step.set || {});
      let result;
      if (step.detect) result = recording.applyDetectedLength(form, step.detect);
      if (step.drop) result = recording.dropStaleLength(form);
      if (step.type !== undefined) result = recording.setTypedLength(form, step.type);
      if (step.forget) result = recording.forgetEnteredLength(form);
      const document = JSON.parse(JSON.stringify(eventDocument(form)));
      out.push({ result, form: JSON.parse(JSON.stringify(form)), seconds: recording.formSeconds(form),
                 detected: recording.hasDetectedLength(form), parts: recording.lengthParts(form),
                 document: { duration_seconds: document.duration_seconds, duration_minutes: document.duration_minutes,
                             duration_detected_from: document.duration_detected_from, video_url: document.video_url } });
    } else if (step.do === "timing") {
      out.push({ reveal: revealProblem(step.offer, step.length, { active: true }),
                 flash: flashProblem(step.offer, step.length, { active: true }) });
    }
  } catch (problem) {
    out.push({ crash: String(problem.stack) });
  }
}
process.stdout.write(JSON.stringify(out));
