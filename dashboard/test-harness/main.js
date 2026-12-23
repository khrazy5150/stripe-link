// The dashboard's REAL screens, mounted alone, for browser tests (tests/test_picker_dialog_behaviour.py).
//
// Why a harness and not the app: the app needs a sign-in. A screen needs only a session in localStorage
// and an API to talk to, and the test's own server is that API (the client sends everything to `/api` on
// localhost, as it does under `vite dev`). Nothing here stands in for a screen's logic: the component
// mounted is the one that ships.
//
//   ?screen=offers|pages   which screen
//   ?fixture=<name>        which answers the stand-in API gives (it is part of the API's address)
//   ?scenario=<name>       which walk through the screen to make (scenarios.js)
import { createApp, h } from "vue";
import { createPinia } from "pinia";
import "../src/styles.css";
import { scenarios, tools } from "./scenarios.js";

const params = new URLSearchParams(location.search);
const fixture = params.get("fixture") || "n46";

localStorage.clear();
localStorage.setItem("stripeLinkSession", JSON.stringify({ id_token: "harness", tenant_id: "tenant_harness", client_id: "tenant_harness" }));
localStorage.setItem("stripeLinkVueStripeMode", "test");
localStorage.setItem("stripeLinkVueApiBase:dev", `/api/${fixture}`);

function say(result) {
  const text = JSON.stringify(result);
  document.getElementById("out").textContent = text;
  if (parent !== window) parent.postMessage(text, "*");
}

async function start() {
  const screen = params.get("screen") || "offers";
  const component = screen === "pages"
    ? (await import("../src/components/LandingPages.vue")).default
    : (await import("../src/components/Offers.vue")).default;
  const app = createApp({ render: () => h(component) });
  app.use(createPinia());
  app.provide("navigateTo", () => {});
  app.provide("takeViewIntent", () => null);
  app.config.errorHandler = (error) => { window.__errors.push(String(error && error.stack || error)); };
  app.mount("#app");
  const scenario = scenarios[params.get("scenario") || ""];
  if (!scenario) throw new Error(`no scenario named ${params.get("scenario")}`);
  const result = await scenario(tools);
  say({ ...result, errors: window.__errors, width: innerWidth, height: innerHeight });
}

window.__errors = [];
addEventListener("error", (event) => window.__errors.push(String(event.message)));
addEventListener("unhandledrejection", (event) => window.__errors.push(String(event.reason && event.reason.stack || event.reason)));
start().catch((error) => say({ error: String(error && error.stack || error), errors: window.__errors }));
