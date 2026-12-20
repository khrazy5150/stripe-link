// A booked or upcoming session as the dashboard describes it (plans/WEBINAR_SALES.md §5.7, §9.1).
// Lifted verbatim out of Events.vue for P6, where the management screen lists the same sessions: one
// set of words for a session's state, its undelivered mail and its cancellation, wherever it is shown.
// Pure: no Vue, no network. tests/test_webinar_manage.py runs it in Node.
import { sessionWhen } from "./eventForm.js";

export function sessionLabel(row) {
  if (row.status === "cancelled") return "cancelled";
  if (row.phase === "live") return "in progress";
  if (row.phase === "ended" || row.phase === "replay") return "over";
  if (!row.on_schedule && row.registration === "closed") return "kept from an earlier schedule, closed to new sign-ups";
  if (row.registration === "full") return "full";
  return "";
}
// Only what needs somebody: mail that did not reach people. A reminder that went out is not news.
export function sessionProblems(row) {
  const said = [];
  for (const item of row.reminders || []) {
    const name = item.lead_minutes >= 1440 ? "The day-before reminder" : "The one-hour reminder";
    if (item.state === "failed") said.push(`${name} could not be sent after ${item.attempts} tries.`);
    else if (item.missed) said.push(`${name} did not reach ${item.missed} of ${item.recipients + item.missed}.`);
  }
  for (const item of row.notices || []) {
    const name = item.slot === "cancel" ? "The cancellation notice" : "The updated calendar entry";
    if (item.state === "failed") said.push(`${name} could not be sent after ${item.attempts} tries.`);
    else if (item.state !== "sent") said.push(`${name} is still going out.`);
    else if (item.missed) said.push(`${name} did not reach ${item.missed} of ${item.recipients + item.missed}.`);
  }
  // A cancelled session's checkouts: only what the tenant has to do something about.
  const checkouts = row.checkouts || {};
  if (checkouts.gave_up && checkouts.outstanding) {
    said.push(`${checkouts.outstanding} open checkout${checkouts.outstanding === 1 ? "" : "s"} could not be closed at Stripe `
      + `after ${checkouts.attempts} tries. Try again below, or expire ${checkouts.outstanding === 1 ? "it" : "them"} in your Stripe dashboard.`);
  }
  for (const paid of checkouts.paid || []) {
    const amount = paid.currency ? formatMoney(paid.amount_total, paid.currency) : "A payment";
    // Only a payment Stripe timed after the cancellation is said to have happened during it.
    const when = paid.paid_at ? "was paid while this session was being cancelled"
      : "was paid on a checkout for this cancelled session and needs your review";
    said.push(`${amount} ${when}${paid.payment_intent ? ` (${paid.payment_intent})` : ""}. `
      + "Nothing is refunded automatically: review it in your Stripe dashboard.");
  }
  return said;
}
export function formatMoney(amount, currency) {
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: String(currency).toUpperCase() }).format(amount / 100);
  } catch {
    return `${(amount / 100).toFixed(2)} ${String(currency).toUpperCase()}`;
  }
}
export function sessionUnfinished(row) {
  return (row.notices || []).some((item) => item.slot === "cancel" && item.state !== "sent")
    || Boolean(row.checkouts?.gave_up && row.checkouts?.outstanding);
}

// The same question, for the application's dialog (composables/confirmation.js). "Keep session" is the
// way out, because "Cancel" on a dialog about cancelling says two things at once.
export function cancelDialog(row) {
  const [first, ...rest] = cancelQuestion(row).split("\n\n");
  return { title: "Cancel this session?", message: first, notice: rest.join(" "),
           confirmLabel: "Cancel session", cancelLabel: "Keep session", danger: true };
}

// What the tenant is asked before a session is cancelled: who is told, and that it cannot be undone.
export function cancelQuestion(row) {
  const people = row.registered === 1 ? "The 1 person registered" : `The ${row.registered} people registered`;
  return row.registered
    ? `Cancel the session on ${sessionWhen(row)}?\n\n${people} will be emailed and their calendar entry removed. `
      + "Any checkout they have open is closed. A cancelled session cannot be reopened."
    : `Cancel the session on ${sessionWhen(row)}? A cancelled session cannot be reopened.`;
}

// A SESSION ACTION THAT FAILED (plan §26.17): said on the session's own row, where the button is, and for
// a cancellation in a toast as well. It used to be written above the whole list and was wiped by the
// reload that follows every cancellation, so a failed cancellation said nothing at all.
export function sessionFailure(action, error) {
  const cancelling = action === "cancel";
  const text = error?.message || (cancelling ? "Could not cancel the session." : "Could not check this session's figures.");
  return {
    inline: text,
    toast: cancelling
      ? { key: "session-cancel-failed", severity: "error", title: "Unable to cancel session.", message: "The reason is shown on the session." }
      : null,
  };
}
