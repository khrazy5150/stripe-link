// The webinar's management screen (plans/WEBINAR_SALES.md §9.1, §9.3; P6), as decisions and words.
// No Vue and no network: components/events/WebinarManage.vue and SessionList.vue draw what this returns,
// and tests/test_webinar_manage.py runs it in Node.
//
// EVERY NUMBER IS THE SERVER'S (§15.3-8). `GET /events/{id}/sessions` returns each session's figures and
// the event's, already divided by the denominator each was approved with (domain/webinar_performance.py).
// Nothing here counts, adds or divides anything a tenant is shown as a result; it chooses which of the
// server's lines to show and how a number is written.
import { formatMoney } from "./eventSessions.js";

// UPCOMING AND COMPLETED, each in time order (§15.3-5). Upcoming runs soonest first and includes a
// session that is on now; completed runs most recent first, because that is the one being looked for.
export function splitSessions(rows, now) {
  const upcoming = [];
  const completed = [];
  for (const row of rows || []) {
    (Number(row.ends_at) > Number(now) ? upcoming : completed).push(row);
  }
  upcoming.sort((a, b) => a.starts_at - b.starts_at);
  completed.sort((a, b) => b.starts_at - a.starts_at);
  return { upcoming, completed };
}

// The marks beside a session's time. "Locked" is shown from the session's STORED state (`frozen`: it
// has been frozen with its terms), never from a countdown, and promises no number of minutes (§15.1).
export function sessionTags(row) {
  const tags = [];
  if (row.status === "cancelled") tags.push({ key: "cancelled", text: "Cancelled", tone: "muted" });
  else if (row.frozen) tags.push({ key: "locked", text: "Locked", tone: "locked" });
  if (row.status !== "cancelled" && !row.on_schedule && !row.hand_added && row.registration === "closed") {
    tags.push({ key: "earlier", text: "Earlier schedule", tone: "warn" });
  }
  return tags;
}

// The sentence under a marked session: what the mark means for the tenant.
export function sessionNote(row, now) {
  if (row.status === "cancelled") return "";
  const upcoming = Number(row.ends_at) > Number(now);
  if (row.frozen && upcoming) {
    return "Its recording, offer and prices can no longer change. Edits apply from the next session.";
  }
  if (!row.on_schedule && !row.hand_added && row.registration === "closed" && upcoming) {
    return "Booked before you changed the schedule. It still runs for them and takes no new registrations.";
  }
  return "";
}

export function registeredText(row) {
  if (!row.registered) return "No one registered yet";
  return `${row.registered} registered${row.seat_limit ? ` of ${row.seat_limit}` : ""}`;
}

// The Leads screen's own session filter value (stores/leads.js `filterSession`).
export function registrantsIntent(eventId, occurrenceId) {
  return { session: `${eventId}::${occurrenceId || ""}` };
}

// A rate as the tenant reads it. Null (nothing to divide by) is said in words, never as 0%.
export function percent(rate) {
  if (rate === null || rate === undefined || Number.isNaN(Number(rate))) return "";
  const value = Number(rate) * 100;
  return `${value > 0 && value < 1 ? "<1" : Math.round(value)}%`;
}
export function stageDetail(stage) {
  if (!stage || stage.of === undefined) return "";
  const share = percent(stage.rate);
  return share ? `${share} ${stage.of_label}` : "";
}

export function stageOf(performance, key) {
  for (const group of performance?.groups || []) {
    const found = (group.stages || []).find((row) => row.key === key);
    if (found) return found;
  }
  return null;
}
export function sourceOf(performance, key) {
  return (performance?.sources || []).find((row) => row.key === key) || null;
}

// Money in the currency the figures are in: the frozen offer's, else the one the caller knows (the
// product's own price), else US dollars as everywhere else in the dashboard.
export function money(amount, performance, fallbackCurrency = "") {
  return formatMoney(Number(amount) || 0, performance?.currency || fallbackCurrency || "usd");
}

// THE SUMMARY (mock-up E): four figures, each the server's line. Sales made after registering and from
// the replay are not in them; the breakdown below the summary carries those.
export function summaryCards(performance, fallbackCurrency = "") {
  if (!performance) return [];
  const attended = stageOf(performance, "live_attended");
  const reached = stageOf(performance, "live_pitch");
  const bought = stageOf(performance, "live_bought");
  const room = sourceOf(performance, "webinar_room");
  return [
    { key: "registered", label: "Registered", value: String(performance.registered || 0), detail: "" },
    { key: "attended", label: attended.label, value: String(attended.count), detail: stageDetail(attended) },
    { key: "reached", label: reached.label, value: String(reached.count), detail: stageDetail(reached) },
    { key: "bought", label: bought.label, value: String(bought.count),
      detail: [stageDetail(bought), room && room.paid ? `${money(room.net_sales, performance, fallbackCurrency)} net collected` : ""]
        .filter(Boolean).join(" · ") },
  ];
}

// THE FUNNEL (§15.3-4): the server's groups, with the replay and after-registration groups left out
// when the webinar has nothing in them, so an event with no replay is not shown a column of zeros.
export function funnelGroups(performance) {
  return (performance?.groups || [])
    .filter((group) => group.key === "scheduled" || group.stages.some((row) => row.count > 0))
    .map((group) => ({
      // How the group's figures were collected, when that differs from what its labels say (§26.42).
      key: group.key, label: group.label, note: group.note || "",
      stages: group.stages.map((row) => ({ key: row.key, label: row.label, count: row.count, detail: stageDetail(row) })),
    }));
}

// SALES, by where they were made. Purchases and buyers side by side, never added together (§9.3); what
// was refunded beside what was sold; the two prices apart when the limited-time price sold anything.
export function salesRows(performance, fallbackCurrency = "") {
  return (performance?.sources || []).filter((row) => row.purchases > 0).map((row) => ({
    key: row.key, label: row.label,
    purchases: row.purchases, buyers: row.buyers,
    refunded: row.refunded_purchases
      ? `${row.refunded_purchases} refunded (${money(row.refunded, performance, fallbackCurrency)})` : "",
    paid: money(row.paid, performance, fallbackCurrency),
    net: money(row.net_sales, performance, fallbackCurrency),
    prices: (row.by_price || []).filter((price) => price.paid > 0 && row.by_price.filter((one) => one.paid > 0).length > 1)
      .map((price) => `${price.label}: ${money(price.paid, performance, fallbackCurrency)}`),
  }));
}

// THE TOTALS ROW under the sales table. Purchases and money are the server's own totals. BUYERS is the
// server's count of people (`totals.buyers`: each registrant once, however many places they bought in),
// never the rows above it added up, which would count such a person twice. When the server sent no such
// count the cell is left empty: a wrong number is worse than none.
export function salesTotals(performance, fallbackCurrency = "") {
  const totals = performance?.totals;
  if (!totals || !(totals.purchases > 0)) return null;
  return {
    purchases: totals.purchases,
    buyers: totals.buyers === undefined || totals.buyers === null ? "" : String(totals.buyers),
    refunded: totals.refunded_purchases
      ? `${totals.refunded_purchases} refunded (${money(totals.refunded, performance, fallbackCurrency)})` : "",
    paid: money(totals.paid, performance, fallbackCurrency),
    net: money(totals.net_sales, performance, fallbackCurrency),
  };
}

// What the columns mean, said where they are read (author, 2026-12-20). One set of words for the
// header's tooltip and for anything else that explains them.
export const COLUMN_HELP = {
  paid: "What customers were charged, including any tax.",
  net: "Total paid less refunds. Processing fees and platform fees are NOT deducted, so this is more than "
    + "your payout: it is what was collected from customers and kept, before fees.",
  // EXACTLY what is counted (author, 2026-12-20): a buyer is a REGISTRATION that bought. Within one
  // registration, buying in more than one place is one buyer in the Total row. The same person registered
  // for two sessions is two registrations, and so two buyers: nothing here identifies a person across them.
  buyers: "Registrations that bought, not purchases. In the Total row a registration that bought in more than "
    + "one place is counted once. Someone registered for two sessions counts once for each registration.",
};

// COMPLETED SESSIONS, with the earlier ones the list has let go of (`history`, the server's, most recent
// first) after them. A session is never shown twice.
export function withHistory(completed, history) {
  const seen = new Set((completed || []).map((row) => row.occurrence_id));
  return [...(completed || []), ...((history?.sessions || []).filter((row) => !seen.has(row.occurrence_id)))];
}
export function historyMoreText(history) {
  const more = Number(history?.more) || 0;
  return more > 0 ? `${more} earlier session${more === 1 ? " is" : "s are"} not listed. Their sales are in the totals above.` : "";
}

// A recount's answer, in a sentence. The figures shown are never changed from here.
export function recountText(report) {
  if (!report) return "";
  if (report.matches) return "Checked: these figures match this session's registrations and orders.";
  const count = (report.differences || []).length;
  return `${count} figure${count === 1 ? "" : "s"} for this session ${count === 1 ? "does" : "do"} not match its registrations and orders. `
    + "Nothing has been changed. Please contact support so it can be looked at.";
}

// The page's visits, under their own label. NOT a rate: no store counts visitors in a way registrations
// can be divided by (decision I, §15.2), so the two numbers are shown apart and never as a percentage.
export function visitsText(views) {
  const count = Number(views);
  if (!Number.isFinite(count) || count < 0) return "";
  return `${count} page visit${count === 1 ? "" : "s"}, all time`;
}
