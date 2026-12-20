// Runs the management screen's pure logic (composables/webinarManage.js, eventSessions.js) outside a
// browser. Reads one JSON document from stdin: { performance, rows, now, recounts }, where `performance`
// is the server's own report (domain/webinar_performance.py), and prints what the screen would show.
import * as manage from "../dashboard/src/composables/webinarManage.js";
import * as sessions from "../dashboard/src/composables/eventSessions.js";

let text = "";
for await (const chunk of process.stdin) text += chunk;
const input = JSON.parse(text);
const out = {};
if (input.performance !== undefined) {
  out.cards = manage.summaryCards(input.performance, input.fallback || "");
  out.groups = manage.funnelGroups(input.performance);
  out.sales = manage.salesRows(input.performance, input.fallback || "");
  out.totals = manage.salesTotals(input.performance, input.fallback || "");
}
if (input.rows) {
  const split = manage.splitSessions(input.rows, input.now);
  out.upcoming = split.upcoming.map((row) => row.occurrence_id);
  out.completed = split.completed.map((row) => row.occurrence_id);
  out.rows = Object.fromEntries(input.rows.map((row) => [row.occurrence_id, {
    tags: manage.sessionTags(row).map((tag) => tag.text),
    note: manage.sessionNote(row, input.now),
    registered: manage.registeredText(row),
    label: sessions.sessionLabel(row),
    problems: sessions.sessionProblems(row),
    unfinished: sessions.sessionUnfinished(row),
    question: sessions.cancelQuestion({ ...row, timezone: "UTC" }),
  }]));
}
if (input.recounts) out.recounts = input.recounts.map((report) => manage.recountText(report));
out.percent = (input.rates || []).map((rate) => manage.percent(rate));
out.visits = (input.views || []).map((views) => manage.visitsText(views));
out.intent = manage.registrantsIntent("ev_1", "occ_9");
out.help = manage.COLUMN_HELP;
if (input.history) {
  out.withHistory = manage.withHistory(input.completed || [], input.history).map((row) => row.occurrence_id);
  out.more = manage.historyMoreText(input.history);
}
console.log(JSON.stringify(out));
