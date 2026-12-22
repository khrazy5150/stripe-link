// Runs the Webinar Builder's own logic (dashboard/src/composables/webinarBuilder.js) in plain Node against
// an in-memory stand-in for the endpoints it calls. Driven by tests/test_webinar_builder_flow.py: a list
// of steps on stdin, the resulting world on stdout. The stand-in keeps the two server rules the builder's
// sequencing depends on -- a save is conditional on the event's revision, and a creation run is one
// tab's at a time -- exactly as src/stripe_link/domain/webinar_builder.py states them (that module has
// its own tests; this file tests the dashboard's half).
import * as builder from "../dashboard/src/composables/webinarBuilder.js";
import * as recording from "../dashboard/src/composables/recording.js";
import { lengthChangeQuestion } from "../dashboard/src/composables/eventForm.js";

const input = JSON.parse(await new Promise((resolve) => {
  let text = "";
  process.stdin.on("data", (chunk) => { text += chunk; });
  process.stdin.on("end", () => resolve(text));
}));

// `saves` is every event body the builder SENT, accepted here or not, in order. This stand-in checks the
// revision and the run lease and nothing else about an event, so the Python side gives each of these to
// the server's own validator and handler: a document the real endpoint would refuse must fail a test
// even though it was "saved" here. (It did not, once: plan §25.12.)
const world = { events: {}, products: {}, offers: {}, pages: {}, routes: {}, calls: [], clock: 1000, ids: 0, saves: [],
                booked: 0, answers: [], questions: [], confirms: [], asked: [] };
Object.assign(world.products, input.products || {});
let faults = [];

// A fault fires on a call whose line starts with `match`, after letting `skip` such calls through.
function armed(line) {
  const fault = faults.find((item) => item.times > 0 && line.startsWith(item.match));
  if (!fault) return null;
  if (fault.skip > 0) {
    fault.skip -= 1;
    return null;
  }
  return fault;
}

function refuse(status, error, message, extra = {}) {
  const problem = new Error(message);
  problem.status = status;
  problem.payload = { error, message, ...extra };
  return problem;
}

const lengthOf = (event) => event?.duration_seconds || (event?.duration_minutes || 60) * 60;

function saveEvent(body, params) {
  const stored = world.events[body.event_id];
  // handlers/events.py with domain/event_changes.review: a new length on a webinar with booked sessions
  // is refused until the save carries `?confirm=duration`. `world.booked` is how many people are booked.
  world.confirms.push(params?.confirm || "");
  if (world.booked && stored && lengthOf(stored) !== lengthOf(body) && params?.confirm !== "duration") {
    // With the counts the server sends beside its sentence (event_changes.review: `sessions`, `registrants`).
    throw refuse(409, "confirm_duration_change",
                 `${world.booked} people are booked on sessions still to come. Their sessions will end at a different time.`,
                 { sessions: 1, registrants: world.booked });
  }
  world.saves.push(JSON.parse(JSON.stringify(body)));
  if ((stored?.revision || 0) !== (body.revision || 0)) {
    throw refuse(409, "event_changed", "This event was changed after you opened it.");
  }
  const held = stored?.builder?.run;
  const run = body.builder?.run;
  if (held && held.lease_until > world.clock && held.run_id !== run?.run_id) {
    throw refuse(409, "creation_in_progress", "This webinar is being created in another tab.");
  }
  const document = JSON.parse(JSON.stringify(body));
  if (run?.done) delete document.builder.run;
  else if (run) document.builder.run = { run_id: run.run_id, lease_until: world.clock + 120 };
  if (document.status === "active" && (stored?.status || "draft") === "draft" && input.not_ready) {
    throw refuse(409, "webinar_not_ready", "The recording is not uploaded yet.", { readiness: { ready: false } });
  }
  // handlers/events.py `_status_change`, active -> draft, in the server's own order: people booked on a
  // session that has not finished are the first refusal, a page still published the second. Nothing is
  // written by either. (`world.arrivals`: a registration that lands after the Nth such attempt.)
  if (document.status === "draft" && stored && (stored.status || "draft") !== "draft") {
    world.drafts = (world.drafts || 0) + 1;
    const refused = world.booked
      ? refuse(409, "webinar_has_registrants", `${world.booked} registration${world.booked === 1 ? "" : "s"} on sessions that have not finished. Cancel those sessions first, so the people booked are told.`)
      : Object.values(world.pages).some((page) => page.status === "published")
        ? refuse(409, "webinar_page_published", "A page showing this webinar is still published. Unpublish the page first.")
        : null;
    if (world.arrive_after === world.drafts) world.booked = 1;
    if (refused) throw refused;
  }
  document.revision = (stored?.revision || 0) + 1;
  world.events[body.event_id] = document;
  return { event: JSON.parse(JSON.stringify(document)) };
}

const KEYS = { products: "product", offers: "offer", pages: "page", events: "event" };

async function api(path, { method = "GET", body = null, params = null } = {}) {
  const line = `${method} ${path}`;
  world.calls.push(line);
  world.clock += 1;
  const fault = armed(line);
  if (fault && !fault.after) {
    fault.times -= 1;
    throw refuse(fault.status || 502, fault.error || "upstream", fault.message || "The request failed.");
  }
  const [, kind, id, rest] = path.split("?")[0].split("/");
  let answer;
  if (kind === "sites" && rest === "pages") {
    if (method === "DELETE") delete world.routes[`${id}:${params.page_id}`];
    else world.routes[`${id}:${body.page_id}`] = body.slug;
    answer = { site: { site_id: id } };
  } else if (kind === "products" && rest === "status") {
    world.products[id] = { ...world.products[id], status: body.status };
    answer = { product: world.products[id] };
  } else if (method === "GET") {
    const found = world[kind]?.[id];
    if (!found) throw refuse(404, "not_found", "Not found.");
    answer = { [KEYS[kind]]: JSON.parse(JSON.stringify(found)) };
  } else if (method === "DELETE") {
    delete world[kind][id];
    answer = { deleted: true };
  } else if (kind === "events") {
    answer = saveEvent(body, params);
  } else {
    const key = `${KEYS[kind]}_id`;
    // handlers/pages.py: a published page takes a change of status and nothing else.
    const held = kind === "pages" ? world.pages[body[key]] : null;
    if (held && held.status === "published") {
      const strip = (page) => JSON.stringify({ ...page, status: "", updated_at: 0, published_at: 0 });
      if (body.status === "published" ? JSON.stringify(body) !== JSON.stringify(held) : strip(body) !== strip(held)) {
        throw refuse(400, "invalid_page", "Published pages cannot be modified. Unpublish this page before editing.");
      }
    }
    // handlers/pages.py `webinar_publish_refusal`: a page is not published over a webinar that is a draft.
    if (kind === "pages" && body.status === "published" && held?.status !== "published"
        && Object.values(world.events).some((event) => (event.status || "draft") === "draft")) {
      throw refuse(409, "webinar_is_draft", "This webinar is still a draft.");
    }
    world[kind][body[key]] = JSON.parse(JSON.stringify(body));
    answer = { [KEYS[kind]]: world[kind][body[key]] };
  }
  if (fault && fault.after) {
    // The write happened and the answer was lost: what a timeout after success looks like from here.
    fault.times -= 1;
    throw refuse(504, "timeout", "The request timed out.");
  }
  return answer;
}

function tab() {
  return {
    api, tenantId: "tenant_1", mode: input.mode || "test", defaultZone: "America/Los_Angeles",
    newId: (prefix) => `${prefix}_${++world.ids}`, now: () => world.clock,
    rules: input.rules,
    productForm: () => ({ prices: [{ sales_price: 0 }], lead_capture: {} }),
    registerAction: { action: "register_event" },
    // The tenant's answer. What is recorded is what the SCREEN would have at that moment: the dialog the
    // application shows (eventForm.lengthChangeQuestion), the step the wizard is on behind it, and what
    // is stored -- so "asked before anything moved or was saved" is read, not assumed.
    confirm: (question, details) => {
      world.questions.push(question);
      const mine = Object.values(tabs).find((tab) => tab.state.event && tab.state.event.event_id === details?.proposed?.event_id);
      world.asked.push({
        step: mine?.state.step, dialog: lengthChangeQuestion(details || {}),
        stored_seconds: lengthOf(world.events[details?.proposed?.event_id]),
        saves_so_far: world.saves.length,
      });
      return world.answers.length ? world.answers.shift() : false;
    },
    createProduct: async (form) => {
      const line = `POST /products ${form.product_id}`;
      world.calls.push(line);
      const fault = armed(line);
      if (fault && !fault.after) {
        fault.times -= 1;
        throw refuse(502, "upstream", fault.message || "The request failed.");
      }
      world.products[form.product_id] = {
        product_id: form.product_id, name: form.name, description: form.description, product_intent: form.product_intent,
        product_type: form.product_type, images: form.uploaded_images, default_price_id: form.prices[0].price_id,
        prices: [{ price_id: form.prices[0].price_id, context: "standard", unit_amount: 0, currency: "usd" }],
        lead_capture: { action: form.lead_capture.action, event_id: form.lead_capture.event_id },
      };
      if (fault && fault.after) {
        fault.times -= 1;
        throw refuse(504, "timeout", "The request timed out.");
      }
      return world.products[form.product_id];
    },
  };
}

const tabs = {};
const out = { errors: [], results: {} };

function apply(state, changes) {
  for (const [path, value] of Object.entries(changes || {})) {
    const parts = path.split(".");
    let target = state;
    for (const part of parts.slice(0, -1)) target = target[part];
    target[parts.at(-1)] = value;
  }
}

for (const step of input.steps) {
  const name = step.tab || "a";
  try {
    if (step.do === "new") {
      const deps = tab();
      tabs[name] = { deps, state: builder.newState(deps) };
      apply(tabs[name].state, step.set);
    } else if (step.do === "open") {
      // A reload: nothing is carried over but the stored event.
      const deps = tabs[name]?.deps || tab();
      const stored = JSON.parse(JSON.stringify(world.events[step.event_id || Object.keys(world.events)[0]]));
      tabs[name] = { deps, state: builder.stateFromEvent(stored, { defaultZone: deps.defaultZone }) };
      if (step.inspect) {
        const seen = await builder.inspect(tabs[name].state, deps);
        tabs[name].found = seen.found;
        builder.answersFromDocuments(tabs[name].state, seen.found);
        out.results[step.as || "inspect"] = { problems: seen.problems, answers: tabs[name].state.answers };
      }
    } else if (step.do === "enter") {
      // "Edit" on the overview: the step opens, and what it held is noted (WebinarBuilder.vue `startEdit`).
      tabs[name].state.step = step.step;
      tabs[name].edit = { touched: false, baseline: builder.editSnapshot(tabs[name].state) };
    } else if (step.do === "touch") {
      // The tenant clicks or types in the step; `set` is what that changed, if anything.
      tabs[name].edit.touched = true;
      apply(tabs[name].state, step.set);
    } else if (["overview", "saveclose", "x", "editor"].includes(step.do)) {
      // The three doors out of the steps of a webinar that exists: "Back to overview", "Save & close" and
      // the X. `answer` is the tenant's when a door asks: true (save), "other" (Discard changes) or false
      // (Keep editing). "Save & close" asks nothing.
      // "editor" is a step's link to another editor: it asks too, with two answers.
      const door = { overview: builder.returnToOverview, saveclose: builder.saveAndClose, x: builder.closeBuilder,
                     editor: builder.leaveForEditor }[step.do];
      const asked = [];
      const before = world.calls.length;
      const record = (done) => {
        out.results[step.as || step.do] = {
          ...done, asked, step: tabs[name].state.step, title: tabs[name].state.form.title,
          answers: JSON.parse(JSON.stringify(tabs[name].state.answers)),
          form: JSON.parse(JSON.stringify(tabs[name].state.form)),
          writes: world.calls.slice(before).filter((line) => !line.startsWith("GET")),
          dirty: builder.hasUnsavedEdits(tabs[name].state, tabs[name].edit),
        };
      };
      try {
        const done = await door(tabs[name].state, tabs[name].deps, {
          edit: tabs[name].edit, found: tabs[name].found || {}, defaultZone: tabs[name].deps.defaultZone,
          ask: async (question) => { asked.push(question); return step.answer; },
        });
        // What the screen does after a save: reads the documents again and notes them as the new baseline.
        if (done.how === "saved") {
          const seen = await builder.inspect(tabs[name].state, tabs[name].deps);
          tabs[name].found = seen.found;
          builder.answersFromDocuments(tabs[name].state, seen.found);
          tabs[name].edit = { touched: false, baseline: builder.editSnapshot(tabs[name].state) };
        }
        record(done);
      } catch (problem) {
        record({ left: false, how: "refused", code: problem.code || "", message: problem.message, at: problem.step || "" });
        throw problem;
      }
    } else if (step.do === "saveall") {
      // The Review step's "Save changes" on a webinar that exists.
      const before = world.calls.length;
      try {
        await builder.saveEverything(tabs[name].state, tabs[name].deps);
      } finally {
        out.results[step.as || "saveall"] = { writes: world.calls.slice(before).filter((line) => !line.startsWith("GET")) };
      }
    } else if (step.do === "back") {
      // The Back button: it moves, and that is all.
      tabs[name].state.step -= 1;
    } else if (step.do === "set") {
      apply(tabs[name].state, step.set);
    } else if (step.do === "save") {
      await builder.saveDraft(tabs[name].state, tabs[name].deps);
    } else if (step.do === "next") {
      // The Continue button.
      const before = world.calls.length;
      try {
        await builder.advance(tabs[name].state, tabs[name].deps);
      } finally {
        if (step.as) out.results[step.as] = { calls: world.calls.slice(before), step: tabs[name].state.step };
      }
    } else if (step.do === "close") {
      // Save & close.
      await builder.saveForLater(tabs[name].state, tabs[name].deps);
    } else if (step.do === "recording") {
      // What the recording field does to the form: a new address (or none), the stale length dropped,
      // and -- when the browser could read it -- the new recording's own length.
      const form = tabs[name].state.form;
      form.video_url = step.url || "";
      recording.dropStaleLength(form);
      if (step.seconds) recording.applyDetectedLength(form, { seconds: step.seconds, url: form.video_url });
    } else if (step.do === "hold") {
      out.results[step.as || "hold"] = {
        external: builder.isExternalRecording(tabs[name].state),
        hold: builder.publishHold(tabs[name].state, step.readiness, step.browser || ""),
      };
    } else if (step.do === "gap") {
      out.results[step.as || "gap"] = builder.firstGap(tabs[name].state);
    } else if (step.do === "fault") {
      faults = step.faults || [];
    } else if (step.do === "create") {
      await builder.runCreation(tabs[name].state, tabs[name].deps);
    } else if (step.do === "apply") {
      await builder.applyChanges(tabs[name].state, tabs[name].deps);
    } else if (step.do === "publish") {
      await builder.publish(tabs[name].state, tabs[name].deps);
    } else if (step.do === "unpublish") {
      await builder.unpublish(tabs[name].state, tabs[name].deps);
    } else if (step.do === "clock") {
      world.clock += step.seconds;
    } else if (step.do === "world") {
      apply(world, step.set);
      for (const path of step.delete || []) {
        const [kind, id] = path.split(".");
        delete world[kind][id];
      }
    } else if (step.do === "problem") {
      out.results[step.as || "problem"] = builder.stepProblem(tabs[name].state, step.step);
    } else if (step.do === "review") {
      out.results[step.as || "review"] = {
        rows: builder.reviewRows(tabs[name].state, { products: Object.values(world.products), sites: step.sites || [] }),
        lines: builder.runLines(tabs[name].state),
      };
    } else if (step.do === "delete") {
      const plan = builder.deletionPlan(tabs[name].state, { offers: Object.values(world.offers), pages: Object.values(world.pages) });
      out.results[step.as || "delete"] = { plan, done: await builder.removeWebinar(tabs[name].state, tabs[name].deps, plan) };
    } else if (step.do === "snapshot") {
      out.results[step.as] = JSON.parse(JSON.stringify({ world, state: tabs[name]?.state }));
    }
  } catch (problem) {
    out.errors.push({ at: step.do, tab: name, code: problem.code || problem.payload?.error || "", step: problem.step || "",
                      message: problem.message, failed: tabs[name]?.state?.failed || null,
                      crash: problem instanceof builder.BuilderError || problem.payload ? undefined : String(problem.stack) });
  }
}
out.world = world;
out.states = Object.fromEntries(Object.entries(tabs).map(([name, value]) => [name, value.state]));
process.stdout.write(JSON.stringify(out));
