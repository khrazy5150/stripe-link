<template>
  <!-- THE WEBINAR BUILDER (plans/WEBINAR_SALES.md §8). A guided layer over the Events, Products, Offers
       and Landing Pages screens: every document it makes is the one their own editors make, saved through
       the same endpoints. All of its logic is composables/webinarBuilder.js; this file is the modal, the
       step rail and the wiring to the stores. -->
  <div class="modal-backdrop">
    <section class="modal-card product-create-modal webinar-builder" role="dialog" aria-modal="true"
             aria-labelledby="webinarBuilderTitle">
      <header class="modal-card-header">
        <h2 id="webinarBuilderTitle">{{ managing ? (state.form.title || "Automated Webinar") : state.created ? "Automated Webinar" : "Create Automated Webinar" }}</h2>
        <button type="button" class="modal-close" aria-label="Close" :disabled="busy" @click="close">×</button>
      </header>
      <!-- THE TITLE, THE STEPS AND THE BUTTONS STAY PUT; only the step's own form scrolls (§25.14). A long
           step no longer carries Continue off the bottom of the screen, or the step rail off the top. -->
      <div v-if="!managing" class="webinar-builder-steps">
        <WizardSteps :steps="STEPS" :current="state.step" label="Webinar setup" />
      </div>
      <!-- A click or a keystroke in a step is the tenant's hand on it (`edit.touched`): what "Back to
           overview" needs to know before it asks about unsaved changes (plan §26.31). -->
      <div class="product-create-body webinar-builder-body" @input.capture="touch" @change.capture="touch" @click.capture="touch">
        <p v-if="loading" class="field-note">Loading…</p>
        <template v-else>
          <!-- What the documents say that the ledger did not expect. Named, never repaired silently. -->
          <ul v-if="broken.length" class="webinar-broken">
            <li v-for="item in broken" :key="item.key + item.text">
              {{ item.text }}
              <button type="button" class="secondary-action compact" @click="goTo(item.step)">Fix</button>
            </li>
          </ul>

          <!-- A CREATED WEBINAR OPENS ON ITS MANAGEMENT SCREEN (§9.1, P6); its rows and Fix buttons lead
               into the steps below, and "Back to overview" returns. -->
          <!-- On the management screen what went wrong is said at the TOP: the foot of that screen is
               below the sessions and the figures, out of sight (plan §26.17). -->
          <template v-if="managing">
            <p v-if="error" class="field-error" role="alert">{{ error }}</p>
            <p v-if="stale" class="webinar-stale">
              <button type="button" class="secondary-action" @click="reload">Reload this webinar</button>
              <small>It was changed somewhere else after you opened it. Reloading discards what you changed here.</small>
            </p>
          </template>
          <WebinarManage v-if="managing" />
          <StepDetails v-else-if="state.step === 1" />
          <StepRecording v-else-if="state.step === 2" />
          <StepRegistration v-else-if="state.step === 3" />
          <StepSales v-else-if="state.step === 4" />
          <StepPage v-else-if="state.step === 5" />
          <StepReview v-else />

          <template v-if="!managing">
            <p v-if="error" class="field-error" role="alert">{{ error }}</p>
            <p v-if="stale" class="webinar-stale">
              <button type="button" class="secondary-action" @click="reload">Reload this webinar</button>
              <small>It was changed somewhere else after you opened it. Reloading discards what you changed here.</small>
            </p>
          </template>
        </template>

      </div>
      <footer v-if="managing" class="product-modal-footer webinar-builder-footer">
        <button class="secondary-action" type="button" :disabled="busy" @click="close">Close</button>
      </footer>
      <footer v-else class="product-modal-footer webinar-builder-footer">
        <small v-if="state.step === 1 && !state.event" class="webinar-footer-note">Saved as a draft when you continue.</small>
        <!-- ON EVERY STEP of a webinar that has an overview (plan §26.31); never while one is being
             created, where there is no overview to go back to. -->
        <button v-if="state.created" class="secondary-action webinar-overview" type="button"
                :disabled="busy || loading || uploading" @click="overview">
          Back to overview
        </button>
        <button v-if="state.step > 1" class="secondary-action webinar-back" type="button" :disabled="busy" @click="back">Back</button>
        <button v-if="state.step < 6" class="secondary-action" type="button" :disabled="busy || loading || uploading" @click="saveAndClose">
          Save &amp; close
        </button>
        <button v-if="state.step < 6" class="primary-action" type="button" :disabled="busy || loading || uploading" @click="next">
          {{ saving ? "Saving…" : "Continue" }}
        </button>
        <button v-if="state.step === 6" class="secondary-action" type="button" :disabled="busy" @click="close">Close</button>
      </footer>
    </section>

    <!-- A QUESTION FOR THE TENANT (a new recording length on a booked webinar), in the application's own
         dialog over the step it was asked on. Never the browser's confirm(). -->
    <ConfirmDialog :open="!!question.pending" :title="question.pending?.title" :message="question.pending?.message"
                   :facts="question.pending?.facts" :lists="question.pending?.lists" :notice="question.pending?.notice"
                   :confirm-label="question.pending?.confirmLabel" :cancel-label="question.pending?.cancelLabel"
                   :other-label="question.pending?.otherLabel" :danger="question.pending?.danger"
                   @cancel="asking.answer(false)" @confirm="asking.answer(true)" @other="asking.other()" />

    <!-- THE PRODUCT WIZARD, over step 4 (§8.3): the same component the Products screen mounts, with "Sell
         something" already chosen. The builder's state is untouched underneath. -->
    <div v-if="productFor" class="modal-backdrop webinar-product-layer">
      <section class="modal-card product-create-modal" role="dialog" aria-modal="true" aria-labelledby="webinarProductTitle">
        <header class="modal-card-header">
          <h2 id="webinarProductTitle">Create New Product</h2>
          <button type="button" class="modal-close" aria-label="Close" @click="productFor = ''">×</button>
        </header>
        <ProductWizard starting-purpose="transaction" skip-purpose save-label="Save and return to webinar"
                       @created="onProductCreated" @cancel="productFor = ''" />
      </section>
    </div>
  </div>
</template>

<script setup>
import { computed, inject, nextTick, onMounted, provide, reactive, ref } from "vue";
import rules from "../../../../src/stripe_link/composition_rules.json";
import { apiRequest, getStripeMode, getTenantId } from "../../api/client";
import { createAsk } from "../../composables/confirmation";
import { browserTimeZone, lengthChangeQuestion, localId } from "../../composables/eventForm";
import { defaultProductForm, leadActions, productFormFromDocument } from "../../composables/productForm";
import {
  STEPS, advance, answersFromDocuments, closeBuilder, editSnapshot, leaveForEditor, firstGap, inspect, newState,
  publish as publishWebinar, publishingFailure, returnToOverview, runCreation, saveAndClose as saveAndCloseSteps,
  saveDraft, saveEverything, saveForLater, stateFromEvent,
  unpublish as unpublishWebinar,
} from "../../composables/webinarBuilder";
import { useEventsStore } from "../../stores/events";
import { useProductsStore } from "../../stores/products";
import { useProfileStore } from "../../stores/profile";
import { useSitesStore } from "../../stores/sites";
import { useToastsStore } from "../../stores/toasts";
import ProductWizard from "../products/ProductWizard.vue";
import ConfirmDialog from "../shared/ConfirmDialog.vue";
import WizardSteps from "../shared/WizardSteps.vue";
import WebinarManage from "./WebinarManage.vue";
import StepDetails from "./builder/StepDetails.vue";
import StepPage from "./builder/StepPage.vue";
import StepRecording from "./builder/StepRecording.vue";
import StepRegistration from "./builder/StepRegistration.vue";
import StepReview from "./builder/StepReview.vue";
import StepSales from "./builder/StepSales.vue";

const props = defineProps({
  // The stored event when a webinar is reopened; null for a new one.
  event: { type: Object, default: null },
});
const emit = defineEmits(["close"]);

const eventsStore = useEventsStore();
const productsStore = useProductsStore();
const profileStore = useProfileStore();
const sitesStore = useSitesStore();
const toasts = useToastsStore();
const navigateTo = inject("navigateTo", null);

const defaultZone = profileStore.business?.timezone || browserTimeZone();
const deps = {
  api: apiRequest,
  // One product save, through the store every product is saved through. A registration product takes no
  // payment, so the store asks for no Stripe sync; a product that does is synced by the server on save.
  createProduct: (form) => productsStore.createProduct(form),
  productForm: defaultProductForm,
  productFormFrom: productFormFromDocument,
  registerAction: leadActions.find((action) => action.action === "register_event"),
  tenantId: getTenantId(),
  mode: getStripeMode(),
  newId: localId,
  now: () => Math.floor(Date.now() / 1000),
  rules: { sections: rules.offer_types?.lead_event?.sections || [], sectionDefaults: rules.section_defaults || {} },
  defaultZone,
  // The length-change question for a booked webinar: the same dialog Advanced Setup shows.
  confirm: (_sentence, details) => asking.ask(lengthChangeQuestion(details)),
};

// The one question this screen can have open (composables/confirmation.js).
const question = reactive({ pending: null });
const asking = createAsk(question);

const state = reactive(props.event ? stateFromEvent(props.event, { defaultZone }) : newState(deps));
const loading = ref(Boolean(props.event));
const saving = ref(false);
const working = ref(false);            // a creation run, or publishing
const uploading = ref(false);
const error = ref("");
const stale = ref(false);
const broken = ref([]);
const found = ref({});
const readiness = ref(null);
const readinessError = ref("");
// Why the last Publish or Unpublish did not happen: shown under those buttons by the panel, until the
// action is tried again, something that could change the answer happens, or the screen is left.
const publishError = ref("");
const productFor = ref("");            // "post" | "room": which card asked for the product wizard
const busy = computed(() => saving.value || working.value);
// THE MANAGEMENT SCREEN (§9.1, P6) is where a webinar that has been created opens. A new webinar, and a
// draft whose creation has not finished, open on the steps exactly as before.
const view = ref(props.event && state.created ? "manage" : "wizard");
const managing = computed(() => view.value === "manage" && state.created && !loading.value);

onMounted(async () => {
  productsStore.ensureLoaded();
  sitesStore.ensureLoaded();
  if (props.event) await readDocuments();
  loading.value = false;
});

// Reopening: the documents are read, and what they say is what the steps show (§8.2).
async function readDocuments() {
  try {
    const result = await inspect(state, deps);
    found.value = result.found;
    broken.value = result.problems;
    answersFromDocuments(state, result.found);
    if (state.created) await refreshReadiness();
  } catch (problem) {
    error.value = problem.message || "Could not read this webinar's page and offers.";
  }
}

function fail(problem, fallback) {
  stale.value = problem?.code === "event_changed";
  error.value = problem?.code === "creation_in_progress"
    ? "This webinar is being created in another tab. Wait a couple of minutes, then try again."
    : (problem?.message || fallback);
}

async function save(how = saveDraft) {
  // ONE SAVE AT A TIME. The buttons are disabled while one runs; this holds it for anything that is not
  // a button (a key held down, a second handler), so a save is never sent twice.
  if (saving.value) return false;
  saving.value = true;
  error.value = "";
  stale.value = false;
  try {
    const saved = await how(state, deps);
    eventsStore.upsert(saved);
    return true;
  } catch (problem) {
    fail(problem, "Could not save the webinar.");
    return false;
  } finally {
    saving.value = false;
  }
}

// Continue asks only the step being left (composables/webinarBuilder.js `advance`).
async function next() {
  await save(advance);
}
async function back() {
  error.value = "";
  state.step -= 1;
}
function goTo(step) {
  error.value = "";
  publishError.value = "";
  // Coming IN from the overview is where "changed since" starts. Moving between steps is not.
  const entering = view.value !== "wizard";
  state.step = step;
  view.value = "wizard";
  if (entering) startEdit();
}
// WHAT THE STEPS HELD WHEN THEY WERE ENTERED, and whether the tenant has touched one since
// (composables `hasUnsavedEdits`). Taken again once the step has drawn, because a step may tidy what it
// is given as it mounts; never after the tenant has touched it.
const edit = reactive({ touched: false, baseline: "" });
function startEdit() {
  edit.touched = false;
  edit.baseline = editSnapshot(state);
  nextTick(() => {
    if (!edit.touched) edit.baseline = editSnapshot(state);
  });
}
function touch() {
  edit.touched = true;
}
// The overview itself. It saves nothing: whoever calls it has already settled what was typed.
async function manage() {
  error.value = "";
  publishError.value = "";
  view.value = "manage";
  await refreshReadiness();
}
// LEAVING THE STEPS OF A WEBINAR THAT EXISTS (composables `returnToOverview`, `saveAndClose`,
// `closeBuilder`; plans §26.31, §26.81). Three doors, one rule. Nothing changed: through at once, nothing
// written. Something changed: "Back to overview" and the X ask (save, discard, keep editing) and "Save &
// close" is itself the answer; a save is always the WHOLE save, the Review step's own, behind every
// step's own rule. A refusal leaves the tenant on the step, with what they typed and the reason.
// Returns how the door was passed ("clean", "saved", "discarded") or "" when it was not.
async function leaveSteps(door) {
  if (busy.value) return "";
  error.value = "";
  stale.value = false;
  try {
    const done = await door(state, deps, {
      edit, found: found.value, defaultZone, ask: (asked) => asking.ask(asked),
      onSave: () => { working.value = true; },
    });
    if (!done.left) return "";
    if (done.how === "saved") {
      eventsStore.upsert(state.event);
      await readDocuments();
      // A product made here must be in the catalogue the other screens read.
      productsStore.load();
      // Saved: the steps hold nothing unsaved any more.
      startEdit();
    }
    return done.how;
  } catch (problem) {
    if (problem?.code === "step_incomplete" && problem.step) state.step = problem.step;
    // A line of the save that failed says why; a stale or busy event, or a refusal before any line, is
    // said as it is everywhere else on this screen.
    if (["event_changed", "creation_in_progress"].includes(problem?.code) || !state.failed) {
      fail(problem, "Could not save the webinar.");
    } else {
      error.value = state.failed.message || problem?.message || "Could not save the webinar.";
    }
    if (state.event) eventsStore.upsert(state.event);
    return "";
  } finally {
    working.value = false;
  }
}
async function overview() {
  if (await leaveSteps(returnToOverview)) await manage();
}
// While a webinar is being created, whatever is answered so far is kept as a draft, on any step. With no
// title there is nothing to list the draft by, and that is said rather than the builder closing on what
// was typed. On a webinar that exists this is the full save, and it closes only once that has succeeded.
async function saveAndClose() {
  if (!state.created) {
    if (await save(saveForLater)) emit("close");
    return;
  }
  if (await leaveSteps(saveAndCloseSteps)) emit("close");
}
// The X. A webinar being created closes without saving, as it always did. One that exists, open on its
// steps, asks first if anything is unsaved; on its overview there is nothing to ask about.
async function close() {
  if (!state.created || managing.value) {
    emit("close");
    return;
  }
  if (await leaveSteps(closeBuilder)) emit("close");
}
async function reload() {
  await eventsStore.load();
  const fresh = eventsStore.byId(state.form.event_id);
  if (!fresh) {
    emit("close");
    return;
  }
  Object.assign(state, stateFromEvent(fresh, { defaultZone }));
  stale.value = false;
  error.value = "";
  publishError.value = "";
  await readDocuments();
  // What was just read is what is stored: nothing here is an unsaved change any more.
  startEdit();
}

// THE RUN. Progress is the ledger itself, so the Review step redraws from `state` as each line is ticked.
async function create() {
  const gap = state.created ? null : firstGap(state);
  if (gap) {
    goTo(gap.step);
    error.value = gap.problem;
    return;
  }
  working.value = true;
  error.value = "";
  publishError.value = "";
  stale.value = false;
  try {
    // A webinar that exists is saved by the one save every other door uses (`saveEverything`).
    await (state.created ? saveEverything(state, deps) : runCreation(state, deps));
    eventsStore.upsert(state.event);
    await readDocuments();
    // A product made here must be in the catalogue the other screens read.
    productsStore.load();
    // Saved: the steps hold nothing unsaved, so "Back to overview" has nothing to ask about.
    startEdit();
  } catch (problem) {
    // A step that still needs something is opened, with what it needs.
    if (problem?.code === "step_incomplete" && problem.step) state.step = problem.step;
    // The failed line says what went wrong; a stale or busy event is said here.
    if (["event_changed", "creation_in_progress"].includes(problem?.code) || !state.failed) {
      fail(problem, "Could not save the webinar.");
    }
    if (state.event) eventsStore.upsert(state.event);
  } finally {
    working.value = false;
  }
}

async function refreshReadiness() {
  readinessError.value = "";
  try {
    readiness.value = await apiRequest(`/events/${encodeURIComponent(state.form.event_id)}/readiness`);
  } catch (problem) {
    readinessError.value = problem.message || "Could not check whether this webinar is ready.";
  }
}

// A Publish or Unpublish that did not happen answers twice (composables `publishingFailure`): a toast at
// once, and the reason under the buttons. Neither moves the screen.
function refused(action, problem) {
  stale.value = problem?.code === "event_changed";
  const said = publishingFailure(action, problem);
  publishError.value = said.inline;
  toasts.push(said.toast);
}

async function publish() {
  if (working.value) return;
  working.value = true;
  error.value = "";
  publishError.value = "";
  try {
    await publishWebinar(state, deps);
  } catch (problem) {
    // Half-way is safe (§8.2): an active event with an unpublished page has nothing public pointing at
    // it, and Publish repeats only the page.
    if (problem.payload?.readiness) readiness.value = { ...(readiness.value || {}), ...problem.payload.readiness };
    refused("publish", problem);
  } finally {
    if (state.event) eventsStore.upsert(state.event);
    working.value = false;
    await refreshReadiness();
  }
}

async function unpublish() {
  if (working.value) return;
  working.value = true;
  error.value = "";
  publishError.value = "";
  try {
    await unpublishWebinar(state, deps);
  } catch (problem) {
    refused("unpublish", problem);
  } finally {
    if (state.event) eventsStore.upsert(state.event);
    working.value = false;
    await refreshReadiness();
  }
}

function onProductCreated(saved) {
  const slot = productFor.value;
  productFor.value = "";
  if (!saved?.product_id || !state.answers[slot]) return;
  state.answers[slot].product_id = saved.product_id;
  state.answers[slot].origin = "created";
  // The product wizard sits outside the step's own markup, so its result is marked by hand.
  touch();
}

// Leaving for another screen (a product's prices, the page editor): what is typed here is saved first.
// A draft being created saves its draft. A webinar that exists, with nothing unsaved, goes at once and
// writes nothing; with something unsaved the tenant is told it will be saved first (composables
// `leaveForEditor`), and a save that is refused or fails keeps them here.
async function leaveFor(screen, params) {
  if (state.created) {
    if (!managing.value && !(await leaveSteps(leaveForEditor))) return;
  } else if (state.step < 6 && !(await save())) return;
  emit("close");
  navigateTo?.(screen, params);
}

provide("webinarBuilder", {
  state, deps, defaultZone, found, readiness, readinessError, publishError, working, busy,
  products: computed(() => productsStore.products),
  sites: computed(() => sitesStore.sites),
  setUploading: (value) => { uploading.value = Boolean(value); },
  openProductWizard: (slot) => { productFor.value = slot; },
  goTo, create, publish, unpublish, refreshReadiness, leaveFor,
  // A session cancelled from the management screen is a save of the event: the builder must hold the
  // new revision, or its own next save would be refused as stale.
  // It is also what an Unpublish refusal asked for ("cancel those sessions first"), so that refusal is
  // no longer true and is taken down.
  adoptEvent: (saved) => {
    if (saved?.event_id !== state.form.event_id) return;
    state.event = saved;
    eventsStore.upsert(saved);
    publishError.value = "";
  },
});
</script>

<style scoped>
.webinar-builder { width: min(100%, 76rem); display: flex; flex-direction: column; overflow: hidden; }
.webinar-builder > .modal-card-header, .webinar-builder-steps, .webinar-builder-footer { flex: 0 0 auto; }
.webinar-builder-steps { padding: 1.6rem 2.4rem; border-bottom: 1px solid var(--line); }
.webinar-builder-body { flex: 1 1 auto; min-height: 0; overflow-y: auto; }
.webinar-builder-footer { flex-wrap: wrap; margin: 0; }
.webinar-back { margin-right: auto; }
/* With "Back to overview" beside it, that button takes the left and Back joins the others on the right. */
.webinar-overview { margin-right: auto; }
.webinar-overview + .webinar-back { margin-right: 0; }
.webinar-footer-note { margin-right: auto; color: var(--text-muted); font-size: var(--text-hint); }
.webinar-product-layer { z-index: 60; }
.webinar-broken { display: grid; gap: .8rem; margin: 0; padding: 1.2rem 1.6rem; list-style: none;
  border: 1px solid #fecaca; border-radius: .8rem; background: #fef2f2; color: #991b1b; }
.webinar-broken li { display: flex; align-items: center; justify-content: space-between; gap: 1.2rem; }
.webinar-stale { display: flex; flex-wrap: wrap; align-items: center; gap: 1rem; margin: 0; }
.webinar-stale small { color: var(--text-muted); font-size: var(--text-hint); }
</style>
