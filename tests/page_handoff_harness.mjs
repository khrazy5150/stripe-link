// Runs the Landing Pages hand-off (dashboard/src/composables/pageHandoff.js) for tests/test_landing_page_handoff.py,
// against the shell's OWN two functions: `navigateTo` and `takeViewIntent` are passed in as source, cut from
// App.vue by the test, so a change to how the shell keeps an intent is a change to what runs here.
//
// stdin: { shell: { navigateTo, takeViewIntent }   // the two arrow functions, as written in App.vue
//          steps: [ { navigate: [view, intent] }    // one screen sends the tenant to another
//                 | { menu: view }                  // the tenant picks a screen from the menu: no intent
//                 | { visit: { load: true|false|"throws", pages: [...], busy: bool, busyAfterLoad: bool,
//                              mode: "test"|"live" } } ] }   // the Landing Pages screen mounts
// stdout: one entry per visit: { outcome, opened, said, takes, order }
import { openRequestedPage } from "../dashboard/src/composables/pageHandoff.js";

let text = "";
for await (const chunk of process.stdin) text += chunk;
const { shell, steps } = JSON.parse(text);

const activeView = { value: "dashboard" };
const viewIntent = { value: null };
const build = (source) => new Function("activeView", "viewIntent", `return (${source});`)(activeView, viewIntent);
const navigateTo = build(shell.navigateTo);
const takeViewIntent = build(shell.takeViewIntent);

const visits = [];
for (const step of steps) {
  if (step.navigate) navigateTo(...step.navigate);
  else if (step.menu) activeView.value = step.menu;
  else if (step.visit) {
    const visit = step.visit;
    const order = [];
    let takes = 0, opened = null, said = "", loaded = false;
    const run = openRequestedPage({
      take: () => { takes += 1; order.push("take"); return takeViewIntent(); },
      load: async () => {
        order.push("load:start");
        await new Promise((resolve) => setTimeout(resolve, 5));
        loaded = true;
        order.push("load:end");
        if (visit.load === "throws") throw new Error("network");
        return visit.load !== false;
      },
      pages: () => { order.push("pages"); return visit.pages || []; },
      busy: () => Boolean(visit.busy) || (loaded && Boolean(visit.busyAfterLoad)),
      open: (page) => { order.push("open"); opened = page.page_id; },
      say: (words) => { order.push("say"); said = words; },
      mode: () => visit.mode || "test",
    });
    // What happened before anything was waited for: the intent must already be spent by here.
    const takenAtOnce = takes;
    const leftBehind = viewIntent.value;
    const outcome = await run;
    visits.push({ outcome, opened, said, takes, takenAtOnce, leftBehind, order, view: activeView.value });
  }
}
process.stdout.write(JSON.stringify(visits));
