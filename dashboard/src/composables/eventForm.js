// The Events editor's form, and the document it becomes (plans/WEBINAR_SALES.md §8.4).
//
// Pure: no Vue, no store, nothing read from the page. The Events editor ("Advanced Setup") and the
// Webinar Builder both turn their form into an event through `eventDocument`, so the two cannot come to
// save different documents for the same answers; and a test can run this file with plain `node`.
// Anything it needs from the app -- the business's time zone -- is passed in.

// THE SCHEDULE FORM. The stored rule is {kind, timezone, days, times | hours, first, last, starts_on,
// ends_on}; the form always holds every field so switching kinds loses nothing typed, and `ruleDocument`
// sends only what the chosen kind uses. 0 is Monday, as the server counts.
import { lengthFields } from "./recording.js";

export const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
// THE ORDER THE DAYS ARE SHOWN IN: Sunday first, as the Services screen shows a week. Presentation only.
// A day's identifier is still its place in DAY_NAMES (0 = Monday ... 6 = Sunday), which is what a
// schedule stores and what the server's recurrence counts in; nothing stored is renumbered.
export const DAY_ORDER = [6, 0, 1, 2, 3, 4, 5];
// A schedule's days as words, Sunday first.
export function dayWords(days) {
  const chosen = new Set((days || []).map(Number));
  return DAY_ORDER.filter((day) => chosen.has(day)).map((day) => DAY_NAMES[day]);
}
export const HOUR_STEPS = [1, 2, 3, 4, 6, 8, 12];
const RECURRING_KINDS = ["weekly_times", "every_n_hours"];

export function localId(prefix) {
  const alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
  const cryptoApi = globalThis.crypto;
  const bytes = cryptoApi?.getRandomValues ? cryptoApi.getRandomValues(new Uint8Array(11)) : null;
  const suffix = Array.from({ length: 11 }, (_, i) =>
    alphabet[(bytes ? bytes[i] : Math.floor(Math.random() * 62)) % alphabet.length]).join("");
  return `${prefix}_${suffix}`;
}

export function browserTimeZone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

export function toLocal(secs) {
  if (!secs) return "";
  const d = new Date(secs * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
export function fromLocal(value) {
  if (!value) return 0;
  const ms = new Date(value).getTime();
  return Number.isNaN(ms) ? 0 : Math.floor(ms / 1000);
}

// When a session is, said in ITS time zone -- the one registrants are told -- not the browser's.
export function sessionWhen(row) {
  const options = { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
                    timeZoneName: "short" };
  try {
    return new Date(row.starts_at * 1000).toLocaleString(undefined, { ...options, timeZone: row.timezone || undefined });
  } catch {
    return new Date(row.starts_at * 1000).toLocaleString(undefined, options);
  }
}

// `defaultZone` is the zone a new rule or session starts on: the store's own, which the caller knows.
export function ruleForm(stored, defaultZone) {
  const rule = stored && typeof stored === "object" ? stored : {};
  return {
    timezone: rule.timezone || defaultZone || browserTimeZone(),
    days: Array.isArray(rule.days) ? [...rule.days] : [],
    times: Array.isArray(rule.times) && rule.times.length ? [...rule.times] : ["19:00"],
    hours: HOUR_STEPS.includes(rule.hours) ? rule.hours : 2,
    first: rule.first || "08:00", last: rule.last || "20:00",
    starts_on: rule.starts_on || "", ends_on: rule.ends_on || "",
  };
}
export function ruleDocument(form, kind) {
  if (kind !== "weekly_times" && kind !== "every_n_hours") return undefined;
  const days = [...new Set(form.rule.days)].sort((a, b) => a - b);
  const rule = { kind, timezone: form.rule.timezone };
  if (kind === "weekly_times") {
    rule.days = days;
    rule.times = [...new Set(form.rule.times.filter(Boolean))].sort();
  } else {
    rule.hours = Number(form.rule.hours);
    rule.first = form.rule.first;
    rule.last = form.rule.last;
    if (days.length) rule.days = days;
  }
  if (form.rule.starts_on) rule.starts_on = form.rule.starts_on;
  if (form.rule.ends_on) rule.ends_on = form.rule.ends_on;
  return rule;
}
// What a schedule still lacks before it can run, in the server's own words (event_schedule.validate), or
// "". Asked by the Webinar Builder on leaving its schedule step: a DRAFT is saved with the schedule
// unfinished, so the server no longer says this for it and the step has to. Only what is MISSING is
// answered here; whether a finished rule is a good one (sessions overlapping, none in the next year) is
// still the server's to say, on every save.
export function scheduleGap(form) {
  if (!form || form.delivery === "live") return "";
  if (form.schedule_kind === "manual") {
    return (form.occurrences || []).some((row) => row.starts_at) ? "" : "Add at least one session date.";
  }
  const rule = form.rule || {};
  if (!rule.timezone) return "Choose the time zone the schedule runs in.";
  if (form.schedule_kind === "weekly_times") {
    if (!(rule.days || []).length) return "Choose at least one day of the week.";
    if (!(rule.times || []).filter(Boolean).length) return "Choose between 1 and 24 start times.";
    return "";
  }
  return rule.first && rule.last ? "" : "Give the first and last start time of the day, like 08:00 and 22:00.";
}
// The form's `schedule_kind` for a stored event: its rule's kind, or "manual" (dates picked by hand).
export function scheduleKind(stored) {
  return RECURRING_KINDS.includes(stored?.schedule?.kind) ? stored.schedule.kind : "manual";
}
// A live event has no rule: somebody hosts it, on the dates they pick.
export function isRecurringForm(form) {
  return Boolean(form) && form.delivery !== "live" && form.schedule_kind !== "manual";
}

export function emptyOccurrence(defaultZone) {
  return { occurrence_id: localId("occ"), starts_at: 0, timezone: defaultZone || browserTimeZone(), capacity: 0,
           registered_count: 0, status: "scheduled" };
}

// The stored room offer is {offer_id, appears_at_seconds, button_label}; the form holds the position as
// minutes and seconds because nobody thinks of "41 minutes in" as 2460.
export function roomOfferForm(stored) {
  const at = Math.max(0, Math.round(Number(stored?.appears_at_seconds) || 0));
  return { offer_id: stored?.offer_id || "", minutes: Math.floor(at / 60), seconds: at % 60,
           button_label: stored?.button_label || "",
           flash_minutes: Math.max(0, Math.round(Number(stored?.flash_minutes) || 0)) };
}
export function revealSeconds(form) {
  return Math.max(0, Math.round(Number(form?.minutes) || 0)) * 60 + Math.max(0, Math.round(Number(form?.seconds) || 0));
}
// "No offer" removes the field rather than storing an empty one, so the server never has to tell an
// absent offer from a blank one.
export function roomOfferDocument(form) {
  if (!form?.offer_id) return undefined;
  return {
    offer_id: form.offer_id,
    appears_at_seconds: revealSeconds(form),
    button_label: form.button_label || undefined,
    flash_minutes: Math.max(0, Math.round(Number(form.flash_minutes) || 0)) || undefined,
  };
}
// Mirrors webinar_sales.validate_room_offer: the offer has to appear before the recording ends.
// `active` is whether there is an offer to time at all; by default, whether one is chosen.
// `lengthSeconds` is the recording's length as the event has it (recording.js `formSeconds`): exact when
// it was read from the file, whole minutes when it was typed. 0 means not known; nothing is checked.
export function lengthWords(lengthSeconds) {
  const total = Math.max(0, Math.round(Number(lengthSeconds) || 0));
  const seconds = total % 60;
  return seconds ? `${Math.floor(total / 60)}:${String(seconds).padStart(2, "0")}` : `${total / 60} minutes`;
}
export function revealProblem(form, lengthSeconds, { active = Boolean(form?.offer_id) } = {}) {
  if (!form || !active) return "";
  const length = Math.max(0, Math.round(Number(lengthSeconds) || 0));
  return length && revealSeconds(form) >= length
    ? `The recording is ${lengthWords(length)} long, so the offer must appear before then.` : "";
}
// And the limited-time price has to end by the time the recording does: after that the room sells the
// standard price, so a clock still running then would promise time the buyer does not get.
export function flashProblem(form, lengthSeconds, { active = Boolean(form?.offer_id) } = {}) {
  const minutes = Math.max(0, Math.round(Number(form?.flash_minutes) || 0));
  if (!form || !active || !minutes) return "";
  const length = Math.max(0, Math.round(Number(lengthSeconds) || 0));
  return length && revealSeconds(form) + minutes * 60 > length
    ? "The limited-time price must end before the recording does. Shorten it, or show the offer earlier." : "";
}

// THE DOCUMENT A FORM BECOMES. `recurring` is whether the form's rule applies (`isRecurringForm`).
// THE SERVER ASKS BEFORE IT MOVES PEOPLE'S CALENDARS: a new recording length changes when booked sessions
// end, so the save is refused (`confirm_duration_change`) with a message that says how many people are
// booked. Yes sends the SAME save again carrying the answer; no saves nothing. One implementation, used
// by the Events editor and the Webinar Builder, so the question is asked the same way wherever the
// length is changed. `send(confirm)` makes the save; `ask(question, counts)` puts it to the tenant, with
// the server's own counts (`sessions`, `registrants`) beside its sentence.
export async function saveWithLengthConfirmation(send, ask) {
  try {
    return await send("");
  } catch (error) {
    if (error?.payload?.error !== "confirm_duration_change") throw error;
    if (!(await ask(error.message, error.payload || {}))) {
      throw Object.assign(new Error("Nothing was saved."), { declined: true, payload: { error: "not_confirmed" } });
    }
    return send("duration");
  }
}

// A length as hours, minutes and seconds, the way the recording card writes one: 00:57:02.
export function lengthClock(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(Math.floor(total / 3600))}:${pad(Math.floor((total % 3600) / 60))}:${pad(total % 60)}`;
}
// A stored event's length in seconds, as the server reads it (events.duration_seconds): the seconds
// when it has them, else its minutes.
export function storedLengthSeconds(event) {
  const seconds = Math.round(Number(event?.duration_seconds) || 0);
  return seconds > 0 ? seconds : Math.max(0, Math.round(Number(event?.duration_minutes) || 0)) * 60;
}

// THE LENGTH-CHANGE QUESTION, as Junior Bay's dialog shows it (author, 2026-12-20): the length now, the
// length proposed, how many booked sessions and registrants it moves, and that they are told. The two
// counts are the SERVER's (it is the one that knows who is booked); the lengths are the stored event's
// and the document being saved. One wording for the Webinar Builder and the Advanced editor.
export function lengthChangeQuestion({ counts = {}, current = null, proposed = null } = {}) {
  const sessions = Math.max(0, Number(counts.sessions) || 0);
  const registrants = Math.max(0, Number(counts.registrants) || 0);
  return {
    title: "Change the recording length?",
    message: "This moves the end time of sessions people are already booked on.",
    facts: [
      { label: "Current length", value: lengthClock(storedLengthSeconds(current)) },
      { label: "New length", value: lengthClock(storedLengthSeconds(proposed)) },
      { label: "Booked sessions affected", value: String(sessions) },
      { label: "Registrants affected", value: String(registrants) },
    ],
    notice: registrants === 1 ? "The registrant will be sent a calendar update."
      : "Each registrant will be sent a calendar update.",
    confirmLabel: "Confirm change",
    cancelLabel: "Cancel",
  };
}

export function eventDocument(form, { recurring = isRecurringForm(form) } = {}) {
  const kind = recurring ? form.schedule_kind : "manual";
  // The form's own fields, which are not the document's.
  const { schedule_kind: _kind, rule: _rule, ...fields } = form;
  // Sessions with no date are dropped rather than refused: a half-filled row is a tenant who added one
  // and changed their mind, and failing the save over it would lose everything else they typed.
  return {
    ...fields,
    // A rule, or none: "on dates I pick" removes it. The server keeps every booked session either way.
    schedule: ruleDocument(form, kind),
    sessions_shown: kind === "manual" ? undefined : Math.min(5, Math.max(1, Number(form.sessions_shown) || 3)),
    seat_limit: kind === "manual" ? undefined : Math.max(0, Math.round(Number(form.seat_limit) || 0)),
    // One length (§25.13): the recording's own seconds while they belong to the recording the form
    // holds, with the minutes that hold them; otherwise the minutes that were typed, and no seconds.
    ...lengthFields(form),
    delivery: form.delivery === "live" ? "live" : "auto",
    // 0 is a real value here ("anyone, any time"), so it must survive rather than become undefined the
    // way an optional number normally would.
    late_join_minutes: Math.max(0, Number(form.late_join_minutes) || 0),
    // The OTHER mode's fields are dropped on save rather than carried along invisibly. An auto event
    // holding a stale join_url would have the page offer a room nobody is in, and the renderer prefers
    // the recording -- so the link would sit in the document being wrong and never being seen.
    join_url: form.delivery === "live" ? (form.join_url || undefined) : undefined,
    provider: form.delivery === "live" ? (form.provider || undefined) : undefined,
    video_url: form.delivery === "live" ? undefined : (form.video_url || undefined),
    // Only a recording can be replayed, so a live event carries no replay window at all.
    replay_days: form.delivery === "live" ? undefined
      : Math.max(0, Math.round(Number(form.replay_days) || 0)),
    // Only a recording has a room to sell in.
    room_offer: form.delivery === "live" ? undefined : roomOfferDocument(form.room_offer),
    occurrences: (form.occurrences || [])
      .filter((row) => row.starts_at)
      .map((row) => ({ ...row, capacity: Number(row.capacity) || 0,
                       registered_count: Number(row.registered_count) || 0 })),
  };
}
