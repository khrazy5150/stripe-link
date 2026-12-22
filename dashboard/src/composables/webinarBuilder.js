// The Webinar Builder's logic (plans/WEBINAR_SALES.md §8): its answers, the documents they become, the
// ledger on the event, the creation run, retry, publishing in the safe order, and deletion.
//
// A guided layer over the existing screens. It owns no data: every document it makes is saved through the
// endpoint the native editor saves through (`POST /events`, `/products`, `/offers`, `/pages`,
// `/sites/{id}/pages`), and reopening it reads those documents back. What it must remember between visits
// lives on the event, in `event.builder` (domain/webinar_builder.py holds the shape and the two-tab rules).
//
// Pure: no Vue, no store, no network of its own. Everything it does to the world goes through `deps`:
//
//   deps.api(path, { method, body, params })   the dashboard's apiRequest (it carries tenant and mode)
//   deps.createProduct(form)                   the products store's createProduct: one product save
//   deps.productForm()                         defaultProductForm() of composables/productForm.js
//   deps.registerAction                        the `register_event` entry of leadActions
//   deps.tenantId, deps.mode                   who and which Stripe mode ("test" | "live")
//   deps.newId(prefix), deps.now()             ids and seconds
//   deps.rules                                 { sections, sectionDefaults }: the page's composition
//   deps.defaultZone                           the business's time zone
//   deps.confirm(question, details)            puts a yes/no question to the tenant, in the application's
//                                              own dialog; `details` = { counts, current, proposed }
//
// so a test can run the whole thing with plain `node` against a fake of each.
import { dayWords, eventDocument, lengthWords, revealSeconds, ruleForm, saveWithLengthConfirmation, scheduleGap, scheduleKind } from "./eventForm.js";
import { clockTime, formSeconds, isPlatformRecording } from "./recording.js";
import { buildPageDocument, cleanObject, slugify, webinarPageSections } from "./pageDocument.js";

export const STEPS = ["Details", "Recording & schedule", "Registration", "Sales", "Landing page", "Review"];
export const STEP = { details: 1, recording: 2, registration: 3, sales: 4, page: 5, review: 6 };
// Bottom-up (§8.2): products, offers, the event's own pointer at its room offer, the page, its route.
export const RUN_ORDER = ["registration_product", "post_registration_product", "room_product",
                          "registration_offer", "room_offer", "event", "page", "site_route"];
// A SAVE OF CHANGES brings the page into line BEFORE the registration offer is rewritten (§26.63). The
// offer is then the last record to take a new cover, title or description, which makes the STORED offer
// the record of what the page was last brought into line with -- including after a save that stopped
// half-way and a wizard that was closed and reopened. Creation keeps RUN_ORDER: a page needs its offer.
export const SAVE_ORDER = ["registration_product", "post_registration_product", "room_product",
                           "page", "registration_offer", "room_offer", "event", "site_route"];
export const DEFAULT_BUTTON = "Reserve my free seat";

// ---------------------------------------------------------------------------------------------------------
// Answers
// ---------------------------------------------------------------------------------------------------------

function emptySale() {
  return { enabled: false, product_id: "", origin: "" };
}

export function emptyAnswers() {
  return {
    cover_image: "", cover_dims: {},
    button_label: DEFAULT_BUTTON,
    // After registering. The image is the offer's own setting (presentation.post_registration); a webinar
    // the builder creates starts with the slot empty, which is `none` (§8.1).
    post: { ...emptySale(), image: "none", image_url: "", image_dims: {}, claim_label: "" },
    // During the webinar. Timing is held as the Events editor holds it: minutes and seconds.
    room: { ...emptySale(), minutes: 0, seconds: 0, button_label: "", flash_minutes: 0 },
    page: { site_id: "", slug: "", preset: "" },
  };
}

function merged(base, stored) {
  const out = { ...base };
  for (const [key, value] of Object.entries(stored || {})) {
    out[key] = value && typeof value === "object" && !Array.isArray(value) && base[key] && typeof base[key] === "object"
      ? merged(base[key], value) : value;
  }
  return out;
}

export function eventForm(stored, defaultZone) {
  const item = stored || {};
  return {
    schema_version: "1.0.0", document_type: "event",
    title: "", description: "", video_url: "", duration_minutes: 60, late_join_minutes: 15, replay_days: 0,
    ...item,
    delivery: "auto",
    occurrences: (item.occurrences || []).map((row) => ({ ...row })),
    schedule_kind: item.event_id && !item.schedule ? ((item.occurrences || []).length ? "manual" : "weekly_times")
      : (scheduleKind(item) === "manual" && !item.event_id ? "weekly_times" : scheduleKind(item)),
    rule: ruleForm(item.schedule, defaultZone),
    sessions_shown: Number(item.sessions_shown) || 3, seat_limit: Number(item.seat_limit) || 0,
  };
}

// A new webinar, or one read back from its event. `state.event` is the last copy the server returned:
// its revision is what the next save is conditional on.
export function newState({ newId, defaultZone = "" }) {
  const form = eventForm(null, defaultZone);
  form.event_id = newId("ev");
  return { event: null, form, goal: "sell", answers: emptyAnswers(), resources: {}, step: 1, created: false };
}

// What the event and its ledger say on their own, with nothing fetched: which products are sold, when
// the room offer appears, which Site holds the page. A created webinar has no `pending`, so without
// this a state opened and saved before its documents were read would describe a webinar with no
// offers -- and the save would drop the event's room offer (found on DEV, 2026-12-17).
function answersFromEvent(stored, resources) {
  const answers = emptyAnswers();
  const post = resources.post_registration_product;
  if (post) answers.post = { ...answers.post, enabled: true, product_id: post.id, origin: post.origin };
  const room = resources.room_product;
  const pointer = stored.room_offer;
  if (room && pointer) {
    const at = Math.max(0, Math.round(Number(pointer.appears_at_seconds) || 0));
    answers.room = { enabled: true, product_id: room.id, origin: room.origin, minutes: Math.floor(at / 60),
                     seconds: at % 60, button_label: pointer.button_label || "",
                     flash_minutes: Math.max(0, Math.round(Number(pointer.flash_minutes) || 0)) };
  }
  answers.page.site_id = resources.site_route?.id || "";
  answers.page.slug = String(resources.site_route?.slug || "").replace(/^\//, "");
  return answers;
}

export function stateFromEvent(stored, { defaultZone = "" } = {}) {
  const ledger = stored.builder || {};
  const resources = JSON.parse(JSON.stringify(ledger.resources || {}));
  // Created = the run finished: nothing is pending any more and the documents are the truth.
  // NOT read from the `done` marks alone: `pending` leaves the ledger only when a run has finished, and
  // that is the fact. (A save of changes that failed half-way once cleared a mark and the webinar
  // reopened as if it had never been created: DEV, 2026-12-17.)
  const created = Boolean(stored.builder) && !ledger.pending && Boolean(resources.page && resources.registration_offer);
  return {
    event: stored,
    form: eventForm(stored, defaultZone),
    goal: ledger.goal === "educate" ? "educate" : "sell",
    answers: created ? answersFromEvent(stored, resources) : merged(emptyAnswers(), ledger.pending || {}),
    resources,
    step: Math.min(6, Math.max(1, Number(ledger.step) || 1)),
    created,
    // The pointer is already on the event.
    eventPointed: created && Boolean(stored.room_offer),
  };
}

export function isComplete(resources) {
  const required = ["registration_product", "registration_offer", "page", "site_route"];
  return required.every((name) => resources?.[name]?.done);
}

export function isDraft(event) {
  return (event?.status || "") === "draft";
}

// ---------------------------------------------------------------------------------------------------------
// What each step needs before it lets you on
// ---------------------------------------------------------------------------------------------------------

export function roomTimingProblem(state) {
  const room = state.answers.room;
  if (!room.enabled) return "";
  // The recording's length as the server will have it: exact when it was read from the file.
  const length = formSeconds(state.form);
  const at = revealSeconds(room);
  if (length && at >= length) {
    return `The recording is ${lengthWords(length)} long, so the offer must appear before then.`;
  }
  const flash = Math.max(0, Math.round(Number(room.flash_minutes) || 0));
  if (length && flash && at + flash * 60 > length) {
    return "The limited-time price must end before the recording does. Shorten it, or show the offer earlier.";
  }
  return "";
}

// EACH STEP ANSWERS FOR ITSELF, and for nothing after it. Continue asks the step being left; the draft
// saved on the way is an unfinished webinar and the server takes it as one (a title is all it needs).
// Until 2026-12-17 the schedule was checked by nobody here and by the server on EVERY save, so step 1's
// Continue was refused for the days of the week that step 2 asks for (plan §25.12).
export function stepProblem(state, step) {
  const { form, answers } = state;
  if (step === STEP.details) return String(form.title || "").trim() ? "" : "Give the webinar a title.";
  if (step === STEP.recording) {
    if (!(formSeconds(form) > 0)) return "Say how many minutes the recording runs.";
    return scheduleGap(form);
  }
  if (step === STEP.registration) {
    return String(answers.button_label || "").trim() ? "" : "The registration button needs a label.";
  }
  if (step === STEP.sales) {
    if (answers.post.enabled && !answers.post.product_id) return "Choose what to offer after registration, or switch that offer off.";
    if (answers.post.enabled && answers.post.image === "custom" && !answers.post.image_url) {
      return "Upload the offer image, or leave it empty.";
    }
    if (answers.room.enabled && !answers.room.product_id) return "Choose what to sell during the webinar, or switch that offer off.";
    return roomTimingProblem(state);
  }
  if (step === STEP.page) {
    if (!answers.page.site_id) return "Choose the Site this page belongs to.";
    return slugify(answers.page.slug || form.title) ? "" : "Give the page an address.";
  }
  return "";
}

// ---------------------------------------------------------------------------------------------------------
// The event document, with its ledger
// ---------------------------------------------------------------------------------------------------------

function ledgerPending(state) {
  // What has not been turned into documents yet. Deleted once creation has finished (§8.2): from then on
  // the documents are read, and a copy here could only disagree with them.
  return state.created ? undefined : cleanObject(JSON.parse(JSON.stringify(state.answers)));
}

function roomOfferPointer(state) {
  const entry = state.resources.room_offer;
  const room = state.answers.room;
  if (!room.enabled || !entry?.done) return undefined;
  return cleanObject({
    offer_id: entry.id,
    appears_at_seconds: revealSeconds(room),
    button_label: String(room.button_label || "").trim() || undefined,
    flash_minutes: Math.max(0, Math.round(Number(room.flash_minutes) || 0)) || undefined,
  });
}

export function eventDocumentFor(state, { tenantId, run = undefined, status = undefined, step = undefined } = {}) {
  const document = eventDocument({ ...state.form, room_offer: null });
  delete document.room_offer;
  const builder = cleanObject({
    step: step || state.step,
    goal: state.goal,
    pending: ledgerPending(state),
    resources: Object.keys(state.resources).length ? state.resources : undefined,
  });
  if (run) builder.run = run;
  return {
    ...document,
    tenant_id: tenantId,
    // A webinar made here is a draft until Publish makes it active (§8.2). Never silently reactivated.
    status: status || state.event?.status || "draft",
    revision: state.event?.revision,
    room_offer: roomOfferPointer(state),
    builder,
  };
}

export class BuilderError extends Error {
  constructor(message, { code = "", step = "", payload = null } = {}) {
    super(message);
    this.code = code;
    this.step = step;
    this.payload = payload;
  }
}

function refusal(error, step = "") {
  const payload = error?.payload || {};
  return new BuilderError(error?.message || "That could not be saved.", { code: payload.error || "", step, payload });
}

// Save the EVENT and its ledger. For a webinar still being created that is the whole draft: every answer
// is in the ledger (`builder.pending`), so this is what Continue and "Save & close" call. For a webinar
// that EXISTS it is one line of the full save (`runCreation`) and never a save on its own: the ledger no
// longer holds the answers, so the cover image, the button and the offers would not be in it, and the
// title would reach the event without reaching the product, the offer or the page (`saveEverything`).
// Conditional on the revision this tab last read; a stale tab is refused (`event_changed`) and told to reload.
export async function saveDraft(state, deps, extra = {}) {
  const document = eventDocumentFor(state, { tenantId: deps.tenantId, ...extra });
  await releaseZoneCopy(state, deps, document);
  let body;
  try {
    // A new recording length on a webinar with booked sessions is asked about first, exactly as in
    // Advanced Setup; with nobody to ask, the answer is no and nothing is saved.
    body = await saveWithLengthConfirmation(
      (confirm) => deps.api("/events", { method: "POST", body: document, params: confirm ? { confirm } : {} }),
      (question, counts) => (deps.confirm
        ? deps.confirm(question, { counts, current: state.event, proposed: document }) : false),
    );
  } catch (error) {
    throw refusal(error, "event");
  }
  state.event = body.event || document;
  return state.event;
}

// CONTINUE: the step being left says what it still needs; if nothing, the draft is saved on the next
// step. A refusal -- the step's own, or the server's -- leaves the builder where it was.
//
// ON A WEBINAR THAT EXISTS, CONTINUE ONLY MOVES (author, 2026-12-21, plan 26.81). It used to save the
// event at every step, alone: a new title was stored on the event while the product, the offer and the
// page kept the old one, and whatever lives only in those documents (a new cover image, the button's
// words) was stored nowhere, so closing the wizard lost it. Now nothing is stored until one of the three
// saves (`saveEverything`), each of which stores everything.
export async function advance(state, deps) {
  const problem = stepProblem(state, state.step);
  if (problem) throw new BuilderError(problem, { code: "step_incomplete", step: state.step });
  if (state.created) {
    state.step += 1;
    return state.event;
  }
  // THE STEP MOVES ONLY AFTER THE SAVE HAS SUCCEEDED (author, 2026-12-20). It used to move first and move
  // back on a refusal, so while the server's question about a new recording length was waiting for an
  // answer the wizard already showed the next step behind it. The draft is saved AS being on the next
  // step, which is what reopening it reads; the screen follows once that is stored.
  const saved = await saveDraft(state, deps, { step: state.step + 1 });
  state.step += 1;
  return saved;
}

// SAVE & CLOSE, while a webinar is being created: whatever has been answered so far, on any step, finished
// or not. Only a title is needed, because that is all a draft is listed by. A webinar that exists has no
// such thing as a partial save, so there this is the full one.
export async function saveForLater(state, deps) {
  if (state.created) {
    await saveEverything(state, deps);
    return state.event;
  }
  if (!String(state.form.title || "").trim()) {
    throw new BuilderError("Give the webinar a title so it can be saved as a draft.", { code: "step_incomplete", step: STEP.details });
  }
  return saveDraft(state, deps);
}

// The first step that still needs something, as { step, problem }, or null. Asked before creation: the
// steps are normally passed in order, but a draft can also be edited in Advanced Setup, or reopened on
// a later step than the one it is missing something on.
export function firstGap(state) {
  for (let step = STEP.details; step < STEP.review; step += 1) {
    const problem = stepProblem(state, step);
    if (problem) return { step, problem };
  }
  return null;
}

// ---------------------------------------------------------------------------------------------------------
// The documents the run creates
// ---------------------------------------------------------------------------------------------------------

// `existing` is the stored product when the step is repeated: whatever its own editor changed is kept, and
// only what the builder asks (title, description, cover image, which webinar) is written over it.
export function registrationProductForm(state, deps, existing = null) {
  const productId = state.resources.registration_product.id;
  const base = existing && deps.productFormFrom ? deps.productFormFrom(existing) : deps.productForm();
  const cover = state.answers.cover_image;
  const others = existing ? (existing.images || []).slice(1).filter((url) => url !== cover) : [];
  return {
    ...base,
    product_id: productId,
    name: state.form.title,
    description: state.form.description || "",
    product_type: "digital",
    product_category: base.product_category || "other",
    product_intent: "lead_gen",
    // The price id follows the product id, so repeating the step rewrites the same free price.
    prices: [{ ...(base.prices?.[0] || {}), price_id: base.prices?.[0]?.price_id || freePriceId(productId) }],
    default_price_index: 0,
    uploaded_images: cover ? [cover, ...others] : others,
    image_dims: { ...(base.image_dims || {}), ...(cover ? (state.answers.cover_dims || {}) : {}) },
    lead_capture: { ...(deps.registerAction || {}), ...(base.lead_capture || {}), action: "register_event",
                    event_id: state.form.event_id },
  };
}

export function freePriceId(productId) {
  return `price_${String(productId).replace(/^local_/, "")}`;
}

export function priceIn(product, context) {
  return (product?.prices || []).find((price) => (price.context || "standard") === context && price.status !== "archived") || null;
}

function opportunity(index, item) {
  return { ...item, opportunity_id: `opp_landing_primary_${index}`, stage: "landing",
           placement: { surface: "primary", group: "main_offer", order: index, strategy: "" } };
}

// presentation.post_registration, written EXPLICITLY (§8.1): an offer with no stored setting means "the
// product's image", so a builder-made offer whose slot is empty has to say `none`.
export function afterRegistrationPresentation(post) {
  if (!post?.enabled) return undefined;
  if (post.image === "custom" && post.image_url) return { image: "custom", image_url: post.image_url };
  if (post.image === "product") return { image: "product" };
  return { image: "none" };
}

// The REGISTRATION OFFER: a lead offer whose landing item is the free registration product and whose
// optional `post_registration` item is the product sold the moment someone registers. The same document
// the Offers editor saves for the same choices (its buildOfferDocument), built here for exactly this shape.
export function registrationOfferDocument(state, { registration, post = null, existing = null, deps }) {
  const offerId = state.resources.registration_offer.id;
  const now = deps.now();
  const label = String(state.answers.button_label || "").trim() || DEFAULT_BUTTON;
  const priceId = registration.default_price_id || registration.prices?.[0]?.price_id;
  const items = [{ product_id: registration.product_id, price_id: priceId, quantity: 1 }];
  const opportunities = items.map((item, index) => opportunity(index, item));
  const postPrice = state.answers.post.enabled && post ? priceIn(post, "post_registration") : null;
  if (postPrice) {
    opportunities.push({
      opportunity_id: "opp_post_registration_upsell_0", stage: "post_registration",
      placement: { surface: "upsell", group: "upsell", order: 0, strategy: "single" },
      product_id: post.product_id, price_id: postPrice.price_id, quantity: 1,
    });
  }
  const after = postPrice ? afterRegistrationPresentation(state.answers.post) : undefined;
  const dims = after?.image === "custom" ? { ...(state.answers.post.image_dims || {}) } : {};
  return cleanObject({
    // Anything the tenant set on the offer in its own editor is kept; only what the builder asks is written.
    ...(existing || {}),
    schema_version: "2026-05-29", document_type: "offer", tenant_id: deps.tenantId, offer_id: offerId,
    // Blank on a new offer, so the server derives both from one semantic model; an existing offer keeps its own.
    slug: existing?.slug || "", name: existing?.name || "",
    status: "active", product_intent: "lead_gen", lead_capture_action: "register_event",
    offer_type: "single", stripe_mode: deps.mode,
    items, purchase_opportunities: opportunities,
    discount: { mode: "none" },
    eligibility: { requires_prior_purchase: false, allowed_price_contexts: ["standard"], starts_at: null, ends_at: null },
    presentation: cleanObject({
      ...(existing?.presentation || {}),
      headline: registration.name || state.form.title,
      subheadline: registration.description || undefined,
      hero_image_url: (registration.images || [])[0] || undefined,
      cta_label: label,
      cta: { type: "email", label },
      post_registration: after,
    }),
    image_dims: Object.keys(dims).length ? dims : undefined,
    sync: existing?.sync || { status: "pending", last_synced_at: null, error: null },
    created_at: existing?.created_at || now, updated_at: now,
  });
}

// The ROOM OFFER: an ordinary sales offer whose one landing item is the product sold in the room, at its
// standard price. It lists only the `standard` context, so the limited-time price cannot be asked for
// through any ordinary checkout link (§4, §6.2).
export function roomOfferDocumentFor(state, { product, existing = null, deps }) {
  const offerId = state.resources.room_offer.id;
  const now = deps.now();
  const standard = priceIn(product, "standard");
  if (!standard) {
    throw new BuilderError(`${product.name || "That product"} has no standard price to sell during the webinar.`,
                           { code: "no_standard_price", step: "room_offer" });
  }
  const items = [{ product_id: product.product_id, price_id: standard.price_id, quantity: 1 }];
  return cleanObject({
    ...(existing || {}),
    schema_version: "2026-05-29", document_type: "offer", tenant_id: deps.tenantId, offer_id: offerId,
    slug: existing?.slug || "", name: existing?.name || "",
    status: "active", product_intent: "transaction", offer_type: "single", stripe_mode: deps.mode,
    items, purchase_opportunities: items.map((item, index) => opportunity(index, item)),
    discount: existing?.discount || { mode: "none" },
    eligibility: { requires_prior_purchase: false, allowed_price_contexts: ["standard"], starts_at: null, ends_at: null },
    presentation: cleanObject({
      ...(existing?.presentation || {}),
      headline: product.name, subheadline: product.description || undefined,
      hero_image_url: (product.images || [])[0] || undefined,
      cta_label: "Buy Now", cta: { type: "buy", label: "Buy Now" },
    }),
    checkout: existing?.checkout || { mode: "payment", phone_number_collection: "inherit", allow_promotion_codes: false,
                                      metadata: { offer_id: offerId } },
    sync: existing?.sync || { status: "pending", last_synced_at: null, error: null },
    created_at: existing?.created_at || now, updated_at: now,
  });
}

export function pageDocumentFor(state, { offer, deps }) {
  const post = state.answers.post;
  const sections = webinarPageSections({
    sectionTypes: deps.rules.sections, sectionDefaults: deps.rules.sectionDefaults, offer,
    // No zone on the date band: it announces each session in the session's own (withoutZoneCopy).
    coverImage: state.answers.cover_image, timezone: "",
    afterRegistration: post.enabled ? { claim_label: post.claim_label } : null,
  });
  return buildPageDocument({
    offer, intent: "lead_gen", tenantId: deps.tenantId, now: deps.now(), newId: deps.newId,
    form: { page_id: state.resources.page.id, name: `${state.form.title} Landing Page`,
            slug: pageSlug(state), preset: state.answers.page.preset },
    description: offer.presentation?.subheadline || state.form.description || "",
    image: offer.presentation?.hero_image_url || state.answers.cover_image || "",
    sections,
  });
}

// ---------------------------------------------------------------------------------------------------------
// What the page COPIED from the builder when it was created, and how it is kept in line (§26.63)
// ---------------------------------------------------------------------------------------------------------
//
// A page stores its own copy of four things the builder asks about. Each has one source of truth, and each
// can also be changed in the Landing Page editor, where it is the tenant's own from then on:
//
//   the hero's picture, seo.image    the cover: the registration product's first image
//   the page's name, seo.title       "<the webinar's title> Landing Page"
//   seo.description                  the webinar's description
//
// (A fifth, the date band's time zone, is not kept in line: the copy is REMOVED. See withoutZoneCopy.)
//
// NOTHING ON THE PAGE SAYS WHO WROTE A VALUE. So ownership is INFERRED, conservatively: a stored value is
// the builder's own copy only if it EQUALS a value the builder itself last held for that field. Anything
// else is taken to be the tenant's and is never touched. Two sources say what the builder last held:
//
//   * `state.sync`, in memory: what the documents and the event said each time this tab read them.
//   * the STORED registration offer (headline, subheadline, hero image), which every save of changes
//     rewrites LAST (SAVE_ORDER). After a save that failed at the page, or after the wizard was closed
//     and reopened, the product already holds the new value and the offer still holds the old one -- so a
//     page still showing the old one is recognised as the builder's stale copy, not as a customisation.

const PAGE_SUFFIX = " Landing Page";

// What the page should say, from the builder's answers as they stand.
export function pageTargets(state, deps) {
  return {
    cover: String(state.answers.cover_image || ""),
    title: String(state.form.title || ""),
    description: String(state.form.description || ""),
  };
}

// THE DATE BAND'S TIME ZONE IS NOT COPIED (§26.65). A band that announces the event's session and stores
// no zone of its own is rendered in the session's zone (runtime/html.py, render_event_date), and saving
// an event re-renders its published pages. A stored copy of the schedule's zone adds nothing to that and
// goes stale the moment the schedule moves -- from this wizard's Continue, from Advanced Setup, from
// anywhere. So the builder's copy is taken OFF the page, and nothing is left to keep in line.
//
// `zones` are the zones the builder's copy could hold: a band's stored zone is the builder's only if it
// EQUALS one of them. Any other zone is one the tenant chose in the page editor and stays. Only the
// `timezone` key is removed: the band's source, style, label, icon and "include the time" are untouched,
// and a band about anything but the event's session is not looked at. Null when there is nothing to do.
export function withoutZoneCopy(page, zones, deps) {
  const known = zones.map((zone) => String(zone || "")).filter(Boolean);
  let changed = false;
  const sections = (page.sections || []).map((section) => {
    if (section.type !== "event_date" || section.source !== "event" || !known.includes(String(section.timezone || ""))) {
      return section;
    }
    const { timezone: _copy, ...rest } = section;
    changed = true;
    return rest;
  });
  return changed ? { ...page, sections, updated_at: deps.now() } : null;
}

// BEFORE AN EVENT SAVE THAT MOVES THE SCHEDULE'S ZONE: the page's copy of the OLD zone is removed first.
// `state.event` is the event as stored, so the old zone is known here with nothing remembered between
// visits -- this works from Continue, Save & close, a reopened wizard and another browser alike.
//
// The order is what makes every half-way outcome correct. Page write fails: the event is not saved, and
// nothing has changed. Page written and the event save then refused: the band follows the stored
// schedule, which still holds the old zone. A published page cannot be modified, so there the save is
// refused before anything is written, exactly as for any change that has to reach a published page.
async function releaseZoneCopy(state, deps, document) {
  const pageId = state.resources.page?.done ? state.resources.page.id : "";
  const was = String(state.event?.schedule?.timezone || "");
  if (!pageId || !was || was === String(document.schedule?.timezone || "")) return;
  let page;
  try {
    page = await fetchOptional(deps, `/pages/${encodeURIComponent(pageId)}`, "page");
  } catch (error) {
    throw new BuilderError("The landing page could not be read, so the new time zone was not saved. Try again.",
                           { code: error?.payload?.error || "", step: "page", payload: error?.payload || null });
  }
  const freed = page ? withoutZoneCopy(page, [was], deps) : null;
  if (!freed) return;
  if (page.status === "published") {
    throw new BuilderError("The page is published, and a published page cannot be changed. Unpublish the webinar, "
                           + "save your changes, then publish it again. Nothing was saved.", { code: "page_published" });
  }
  try {
    await deps.api("/pages", { method: "POST", body: freed });
  } catch (error) {
    throw new BuilderError("The landing page could not be updated, so the new time zone was not saved. Try again.",
                           { code: error?.payload?.error || "", step: "page", payload: error?.payload || null });
  }
}

// Note what the builder holds for each copied field. Accumulates: the event can be saved (Continue) and
// read again while the page is still behind, and the older value is the one the page still shows.
function noteHeld(state, held) {
  const sync = state.sync || { cover: [], title: [], description: [] };
  for (const [key, value] of Object.entries(held)) {
    const text = String(value ?? "");
    if (!sync[key].includes(text)) sync[key].push(text);
  }
  state.sync = sync;
}

// The page has just been brought into line (or deliberately left): from here on, only these are held.
function noteInLine(state, deps) {
  delete state.sync;
  noteHeld(state, pageTargets(state, deps));
}

function heldValues(state, offer) {
  const held = { cover: [], title: [], description: [] };
  for (const key of Object.keys(held)) held[key] = [...(state.sync?.[key] || [])];
  if (offer) {
    const shown = offer.presentation || {};
    held.cover.push(String(shown.hero_image_url || ""));
    if (shown.headline !== undefined) held.title.push(String(shown.headline || ""));
    held.description.push(String(shown.subheadline || ""));
  }
  return held;
}

// An existing page, with what the builder asks about that lives on the page itself: the registration
// button's label, the after-registration element's button text, whether that element is there at all (a
// page shows only the elements it stores), and the copied fields above where they are still the
// builder's own. Every other section, every other property of a section, and every other field is
// returned as it was. Null when nothing differs, so nothing is saved.
//
// `offer` is the registration offer AS STORED, read before this save rewrites it. `tidy` also takes the
// builder's copy of the schedule's zone off the date band (withoutZoneCopy): housekeeping that no save
// depends on, so the caller asks for it only on a page that may be written (never a published one).
export function pageWithAnswers(page, state, deps, { offer = null, tidy = false } = {}) {
  const sections = (page.sections || []).map((section) => ({ ...section }));
  const label = String(state.answers.button_label || "").trim() || DEFAULT_BUTTON;
  const post = state.answers.post;
  const claim = String(post.claim_label || "").trim();
  let changed = false;
  const cta = sections.find((section) => section.type === "checkout_cta");
  if (cta && cta.label !== label) {
    cta.label = label;
    changed = true;
  }
  const index = sections.findIndex((section) => section.type === "post_registration_offer");
  if (post.enabled && index < 0) {
    const footer = sections.findIndex((section) => section.type === "legal_footer");
    const element = cleanObject({ id: "post-registration-offer", type: "post_registration_offer", claim_label: claim || undefined });
    sections.splice(footer < 0 ? sections.length : footer, 0, element);
    changed = true;
  } else if (!post.enabled && index >= 0) {
    sections.splice(index, 1);
    changed = true;
  } else if (post.enabled && (sections[index].claim_label || "") !== claim) {
    if (claim) sections[index].claim_label = claim;
    else delete sections[index].claim_label;
    changed = true;
  }

  const want = pageTargets(state, deps);
  const held = heldValues(state, offer);
  const seo = { ...(page.seo || {}) };
  let name = page.name;

  // THE HERO'S PICTURE. The builder's own only when the element holds exactly ONE image and it is one the
  // builder held. Several images, or another image, are the tenant's. Only `images` is written: the
  // element's layout, styling and every other property stay as they are.
  const heroAt = sections.findIndex((section) => section.type === "hero_media");
  if (heroAt >= 0) {
    const hero = sections[heroAt];
    const images = Array.isArray(hero.images) ? hero.images : [];
    if (images.length === 1 && images[0] !== want.cover && held.cover.includes(String(images[0] || ""))) {
      if (want.cover) hero.images = [want.cover];
      // The cover was removed. A bare element goes, as a webinar created without a cover has none; one
      // that carries anything else keeps it and only loses the picture.
      else if (Object.keys(hero).every((key) => ["id", "type", "images"].includes(key))) sections.splice(heroAt, 1);
      else delete hero.images;
      changed = true;
    }
  } else if (want.cover && held.cover.includes("")) {
    // No element, and the builder held NO cover: the page was made without one, and now there is one.
    // A page whose element the tenant removed while a cover existed holds no "" here, and gets none back.
    const before = sections.findIndex((section) => section.type === "hero");
    sections.splice(before < 0 ? 0 : before, 0, { id: "hero-media", type: "hero_media", images: [want.cover] });
    changed = true;
  }
  const shared = String(seo.image || "");
  if (shared !== want.cover && held.cover.includes(shared)) {
    if (want.cover) seo.image = want.cover;
    else delete seo.image;
    changed = true;
  }

  // THE NAME AND THE BROWSER TITLE: each the builder's own only while it is still "<a title it held> Landing Page".
  const wantName = `${want.title}${PAGE_SUFFIX}`;
  const wasName = (value) => held.title.some((title) => String(value || "") === `${title}${PAGE_SUFFIX}`);
  if (want.title && name !== wantName && wasName(name)) {
    name = wantName;
    changed = true;
  }
  if (want.title && seo.title !== wantName && wasName(seo.title)) {
    seo.title = wantName;
    changed = true;
  }

  // THE DESCRIPTION.
  const described = String(seo.description || "");
  if (described !== want.description && held.description.includes(described)) {
    if (want.description) seo.description = want.description;
    else delete seo.description;
    changed = true;
  }

  // THE DATE BAND'S ZONE: the copy of the schedule's zone comes off (see withoutZoneCopy).
  let kept = sections;
  if (tidy) {
    const freed = withoutZoneCopy({ sections }, [state.event?.schedule?.timezone, state.form.rule?.timezone || deps.defaultZone], deps);
    if (freed) {
      kept = freed.sections;
      changed = true;
    }
  }
  return changed ? { ...page, name, seo, sections: kept, updated_at: deps.now() } : null;
}

export function pageSlug(state) {
  return slugify(state.answers.page.slug || state.form.title);
}

// ---------------------------------------------------------------------------------------------------------
// The plan the Review step shows, and the ledger it is kept in
// ---------------------------------------------------------------------------------------------------------

// Every id is minted HERE, before anything is created, and saved in the ledger by the run's first write
// (§8.2). Repeating a step therefore rewrites the same document instead of making a second one.
export function planResources(state, deps) {
  const { answers, resources } = state;
  const keep = (name, wanted, make) => {
    if (!wanted) {
      delete resources[name];
      return;
    }
    const proposed = make();
    const held = resources[name];
    // A different product chosen since the ledger was written is a different resource.
    if (held && held.origin === "selected" && held.id !== proposed.id) delete resources[name];
    if (held && held.origin === "created" && proposed.origin === "selected") delete resources[name];
    if (!resources[name]) resources[name] = { ...proposed, done: false };
  };
  keep("registration_product", true, () => ({ id: deps.newId("local"), origin: "created" }));
  keep("post_registration_product", answers.post.enabled,
       () => ({ id: answers.post.product_id, origin: answers.post.origin === "created" ? "created" : "selected" }));
  keep("room_product", answers.room.enabled,
       () => ({ id: answers.room.product_id, origin: answers.room.origin === "created" ? "created" : "selected" }));
  keep("registration_offer", true, () => ({ id: deps.newId("offer"), origin: "created" }));
  keep("room_offer", answers.room.enabled, () => ({ id: deps.newId("offer"), origin: "created" }));
  keep("page", true, () => ({ id: deps.newId("page"), origin: "created" }));
  keep("site_route", true, () => ({ id: answers.page.site_id, origin: "selected", slug: `/${pageSlug(state)}` }));
  if (resources.site_route) {
    if (resources.site_route.id !== answers.page.site_id || resources.site_route.slug !== `/${pageSlug(state)}`) {
      resources.site_route = { id: answers.page.site_id, origin: "selected", slug: `/${pageSlug(state)}`, done: false };
    }
  }
  return resources;
}

const LINE_LABELS = {
  registration_product: "Registration", post_registration_product: "Product offered after registering",
  room_product: "Product sold during the webinar", registration_offer: "Registration offer",
  room_offer: "Offer during the webinar", event: "Webinar", page: "Landing page", site_route: "Page address",
};

// One line per thing the run does, in order, each New or Existing, each ticked or not (§15.3-3).
export function runLines(state) {
  return RUN_ORDER.filter((name) => name === "event" ? Boolean(state.resources.room_offer) : Boolean(state.resources[name]))
    .map((name) => {
      const entry = name === "event" ? { origin: "selected", done: state.eventPointed === true } : state.resources[name];
      return { key: name, label: LINE_LABELS[name],
               origin: name === "event" ? "Updated" : entry.origin === "created" ? "New" : "Existing",
               done: Boolean(entry.done) };
    });
}

// ---------------------------------------------------------------------------------------------------------
// The creation run
// ---------------------------------------------------------------------------------------------------------

async function fetchProduct(deps, productId) {
  const body = await deps.api(`/products/${encodeURIComponent(productId)}`);
  return body.product || body;
}

async function fetchOptional(deps, path, key) {
  try {
    const body = await deps.api(path);
    return body[key] || null;
  } catch (error) {
    if (error?.status === 404 || error?.payload?.error === "not_found") return null;
    throw error;
  }
}

const STEPS_OF_RUN = {
  async registration_product(state, deps) {
    const existing = await fetchOptional(deps, `/products/${encodeURIComponent(state.resources.registration_product.id)}`, "product");
    await deps.createProduct(registrationProductForm(state, deps, existing));
  },
  // A product chosen from the catalogue, or made in the product wizard on step 4: it exists already. The
  // run only confirms it is still there and can still be sold this way, so a deletion is reported here
  // and never papered over.
  async post_registration_product(state, deps) {
    const product = await fetchOptional(deps, `/products/${encodeURIComponent(state.resources.post_registration_product.id)}`, "product");
    if (!product || product.status === "archived") {
      throw new BuilderError("The product offered after registering no longer exists. Choose another on the Sales step.",
                             { code: "product_gone", step: "post_registration_product" });
    }
    if (!priceIn(product, "post_registration")) {
      throw new BuilderError(`${product.name || "That product"} has no after-registration price. Add one on the product, or choose another.`,
                             { code: "no_post_registration_price", step: "post_registration_product" });
    }
  },
  async room_product(state, deps) {
    const product = await fetchOptional(deps, `/products/${encodeURIComponent(state.resources.room_product.id)}`, "product");
    if (!product || product.status === "archived") {
      throw new BuilderError("The product sold during the webinar no longer exists. Choose another on the Sales step.",
                             { code: "product_gone", step: "room_product" });
    }
  },
  async registration_offer(state, deps) {
    const registration = await fetchProduct(deps, state.resources.registration_product.id);
    const post = state.resources.post_registration_product
      ? await fetchProduct(deps, state.resources.post_registration_product.id) : null;
    const existing = await fetchOptional(deps, `/offers/${encodeURIComponent(state.resources.registration_offer.id)}`, "offer");
    await deps.api("/offers", { method: "POST",
                                body: registrationOfferDocument(state, { registration, post, existing, deps }) });
  },
  async room_offer(state, deps) {
    const product = await fetchProduct(deps, state.resources.room_product.id);
    const existing = await fetchOptional(deps, `/offers/${encodeURIComponent(state.resources.room_offer.id)}`, "offer");
    await deps.api("/offers", { method: "POST", body: roomOfferDocumentFor(state, { product, existing, deps }) });
  },
  // The page is created once and belongs to its tenant from then on: the Landing Page editor may have
  // changed anything on it. Saving changes from the builder touches only what the builder asks about
  // and the page stores (pageWithAnswers below), and writes nothing when that already agrees.
  async page(state, deps) {
    const stored = await fetchOptional(deps, `/pages/${encodeURIComponent(state.resources.page.id)}`, "page");
    if (stored) {
      if (!state.created) return;
      // The page is read HERE, not when the wizard opened: whatever the Landing Page editor saved in
      // between is what is merged onto. The offer is read as stored, before this save rewrites it.
      const held = await fetchOptional(deps, `/offers/${encodeURIComponent(state.resources.registration_offer.id)}`, "offer");
      const changed = pageWithAnswers(stored, state, deps, { offer: held, tidy: stored.status !== "published" });
      if (changed) await deps.api("/pages", { method: "POST", body: changed });
      noteInLine(state, deps);
      return;
    }
    const offer = (await deps.api(`/offers/${encodeURIComponent(state.resources.registration_offer.id)}`)).offer;
    await deps.api("/pages", { method: "POST", body: pageDocumentFor(state, { offer, deps }) });
    noteInLine(state, deps);
  },
  async site_route(state, deps) {
    const route = state.resources.site_route;
    await deps.api(`/sites/${encodeURIComponent(route.id)}/pages`, {
      method: "POST",
      body: { tenant_id: deps.tenantId, page_id: state.resources.page.id, slug: route.slug, page_type: "landing" },
    });
  },
};

// Create everything, bottom-up, resuming from wherever an earlier attempt stopped.
//
//  * The run first TAKES the event (`builder.run`) on the revision this tab holds. A second tab is
//    refused there; a stale tab is refused there.
//  * A step is marked done only after its endpoint has answered, by a save of the ledger that also
//    renews the run's lease. A failure stops the run, names the step, and leaves it not done: Try again
//    calls this function again and it continues from that step.
//  * Nothing is published. The event stays a draft and the page is created as a draft.
export async function runCreation(state, deps, onProgress = () => {}, { redo = new Set() } = {}) {
  const runId = deps.newId("run");
  planResources(state, deps);
  state.failed = null;
  state.step = STEP.review;
  await saveDraft(state, deps, { run: { run_id: runId } });       // ids are in the ledger before anything exists
  onProgress(state);
  try {
    // A save of changes (the page among what is repeated) uses SAVE_ORDER; creation and its retry do not.
    for (const name of (redo.has("page") ? SAVE_ORDER : RUN_ORDER)) {
      if (name === "event") {
        // The event points at its room offer (§4) only once that offer exists.
        if (state.resources.room_offer?.done && !redo.has("room_offer") && !state.eventPointed) {
          await saveDraft(state, deps, { run: { run_id: runId } });
          state.eventPointed = true;
          onProgress(state);
        }
        continue;
      }
      const entry = state.resources[name];
      // `redo` is this call's own list of steps to repeat (saving changes). It is never stored: the
      // ledger's marks say what EXISTS, and a save of changes that stops half-way has un-made nothing.
      if (!entry || (entry.done && !redo.has(name))) continue;
      state.running = name;
      onProgress(state);
      try {
        await STEPS_OF_RUN[name](state, deps);
      } catch (error) {
        throw error instanceof BuilderError ? error
          : new BuilderError(error?.message || "That step could not be completed.",
                             { code: error?.payload?.error || "", step: name, payload: error?.payload || null });
      }
      entry.done = true;
      redo.delete(name);
      await saveDraft(state, deps, { run: { run_id: runId } });
      onProgress(state);
    }
  } catch (error) {
    state.running = "";
    state.failed = { step: error.step || state.running || "", message: error.message, code: error.code || "" };
    // Give the run back so Try again, in this tab or another, is not held off by this one's lease.
    // If even that cannot be written the lease simply runs out.
    try {
      await saveDraft(state, deps, { run: { run_id: runId, done: true } });
    } catch { /* the lease expires on its own */ }
    onProgress(state);
    throw error;
  }
  state.running = "";
  state.created = true;                                            // `pending` leaves the ledger with this save
  await saveDraft(state, deps, { run: { run_id: runId, done: true } });
  onProgress(state);
  return state;
}

// After creation, the builder's answers are written back through the same run: the registration product
// and the two offers are saved again (same ids, their own edits kept), the event's pointer follows, and
// the page -- the tenant's from the moment it exists -- has only its two button labels and its
// after-registration element brought into line (pageWithAnswers).
export async function applyChanges(state, deps, onProgress = () => {}) {
  // The cover image, the button and the offer's image setting live only in the documents. Saving
  // before they were read would write this state's blanks over them.
  if (!state.read) {
    throw new BuilderError("This webinar's page and offers have not been read yet. Reload it and try again.",
                           { code: "not_read" });
  }
  // A PUBLISHED PAGE CANNOT BE MODIFIED: the platform's rule for every page (handlers/pages.py). So a
  // change that has to reach the page is refused here, before anything is written -- otherwise the
  // offer would be saved with a new button or a new item and the page, refused, would not show it.
  const pageId = state.resources.page?.id;
  const page = pageId ? await fetchOptional(deps, `/pages/${encodeURIComponent(pageId)}`, "page") : null;
  const offerId = state.resources.registration_offer?.id;
  const offer = page && page.status === "published" && offerId
    ? await fetchOptional(deps, `/offers/${encodeURIComponent(offerId)}`, "offer") : null;
  if (page && page.status === "published" && pageWithAnswers(page, state, deps, { offer })) {
    throw new BuilderError("The page is published, and a published page cannot be changed. Unpublish the webinar, "
                           + "save your changes, then publish it again. Nothing was saved.", { code: "page_published" });
  }
  state.eventPointed = false;
  return runCreation(state, deps, onProgress, { redo: new Set(["registration_product", "post_registration_product",
                                                               "room_product", "registration_offer", "room_offer", "page"]) });
}

// ---------------------------------------------------------------------------------------------------------
// Back to the overview, from any step of a webinar that has one (plans/WEBINAR_SALES.md §26.31)
// ---------------------------------------------------------------------------------------------------------
// A created webinar opens on its management screen, and "Edit" there opens one step. The way back used to
// exist on the Review step only, so a tenant who opened Registration to look at it had to walk through
// three more steps to return (author's signed-in walkthrough, 2026-12-20). It is now on every step.
//
// What it must never do is decide for the tenant. With nothing changed it returns at once. With something
// changed it asks, and there are three answers: save and return, discard, or stay.

// Everything a step can change, as one comparable string.
export function editSnapshot(state) {
  return JSON.stringify({ form: state.form, goal: state.goal, answers: state.answers });
}

// `edit` is what the screen noted when the steps were entered: `baseline`, the snapshot then, and
// `touched`, whether the tenant has clicked or typed in a step since. BOTH are needed. A step can change
// the state by itself (a recording's length is read when its card loads), and that is not the tenant's
// change: nobody should be asked whether to save something they did not do.
export function hasUnsavedEdits(state, edit) {
  return Boolean(edit?.touched) && editSnapshot(state) !== edit.baseline;
}

// The question's words (CLAUDE.md "Dashboard dialogs": a composable's, so they are tested). Confirm is
// the save; the dialog's own Cancel, and a click outside it, is the answer that changes nothing.
export function overviewQuestion() {
  return {
    title: "Save your changes?",
    message: "You changed this webinar's settings and have not saved them.",
    confirmLabel: "Save and return",
    otherLabel: "Discard changes",
    cancelLabel: "Keep editing",
  };
}

// The steps as they are STORED: the event this tab last saved or read, and the documents it last read.
// Not the snapshot taken on the way in: Continue saves the event as it goes, so what was true on the way
// in can already be out of date, and showing it would be showing something that is no longer stored.
// Reads nothing and writes nothing.
export function discardEdits(state, { found = {}, edit = null, defaultZone = "" } = {}) {
  const step = state.step;
  const read = state.read;
  if (state.event) {
    const stored = stateFromEvent(state.event, { defaultZone });
    for (const key of ["form", "goal", "answers", "resources", "created", "eventPointed"]) state[key] = stored[key];
    if (read) answersFromDocuments(state, found);
  }
  if (!read && edit?.baseline) {
    // The documents were never read (their request failed), so the cover image and the button exist
    // only in what this tab held on the way in.
    const before = JSON.parse(edit.baseline);
    state.answers = before.answers;
  }
  delete state.failed;
  delete state.running;
  state.step = step;
  return state;
}

// THE ONE SAVE OF A WEBINAR THAT EXISTS (author, 2026-12-21, plan 26.81). "Save & close", "Back to
// overview -> Save and return" and the Review step's "Save changes" are this function and nothing else,
// so they cannot store different things: every step's own rule first (`firstGap`), then the products,
// the page, the offers and the event, with the page brought into line (`applyChanges`). A refusal -- a
// step's, the server's, a published page's -- throws and leaves the tenant on the step they were on, with
// what they typed and the reason. A run puts the builder on Review; only a run that fails puts it back.
export async function saveEverything(state, deps, onProgress = () => {}) {
  if (!state.created) {
    throw new BuilderError("This webinar is still being created. Finish creating it first.", { code: "not_created" });
  }
  const gap = firstGap(state);
  if (gap) throw new BuilderError(gap.problem, { code: "step_incomplete", step: gap.step });
  const step = state.step;
  try {
    await applyChanges(state, deps, onProgress);
  } catch (problem) {
    state.step = step;
    throw problem;
  }
  return state;
}

// The question when the wizard is closed with its X while it holds something unsaved. Same three answers
// as the way back to the overview, and the same rule: nothing is decided for the tenant.
export function closeQuestion() {
  return { ...overviewQuestion(), confirmLabel: "Save and close" };
}

// The question when a step's link to ANOTHER editor (a product's prices, the Landing Page editor) is
// pressed while the wizard holds something unsaved (author, 2026-12-21). Going there saves first, and the
// tenant is told so before anything is sent. Two answers: there is no "discard and go", because the other
// editor would then open on documents the tenant believes they changed.
export function editorQuestion() {
  return {
    title: "Save your changes first?",
    message: "You changed this webinar's settings and have not saved them. They will be saved before the other editor opens.",
    confirmLabel: "Save and open",
    cancelLabel: "Keep editing",
  };
}

// LEAVING THE STEPS of a webinar that exists, by any door. Returns `{ left, how }`: how is "clean"
// (nothing unsaved, nothing asked, nothing written), "kept" (stay on the step), "discarded" or "saved".
// `question` is the door's own words; with none the tenant has already said "save" by pressing the button.
async function leaveSteps(state, deps, { edit, ask, question = null, found = {}, defaultZone = "", onSave = () => {} } = {}) {
  if (!hasUnsavedEdits(state, edit)) return { left: true, how: "clean" };
  if (question) {
    const answer = await ask(question);
    if (answer === "other") {
      discardEdits(state, { found, edit, defaultZone });
      return { left: true, how: "discarded" };
    }
    if (answer !== true) return { left: false, how: "kept" };
  }
  const gap = firstGap(state);
  if (gap) throw new BuilderError(gap.problem, { code: "step_incomplete", step: gap.step });
  onSave();
  await saveEverything(state, deps);
  return { left: true, how: "saved" };
}

// "Back to overview": asks when something is unsaved.
export async function returnToOverview(state, deps, options = {}) {
  if (!state.created) {
    throw new BuilderError("This webinar has no overview yet. Finish creating it first.", { code: "no_overview" });
  }
  return leaveSteps(state, deps, { ...options, question: overviewQuestion() });
}

// "Save & close". While a webinar is being created it saves the draft, as it always did (`how: "draft"`).
// On one that exists it is the full save, with no question: the button is the answer.
export async function saveAndClose(state, deps, options = {}) {
  if (!state.created) {
    await saveForLater(state, deps);
    return { left: true, how: "draft" };
  }
  return leaveSteps(state, deps, { ...options, question: null });
}

// A step's link to another editor. Nothing unsaved: through at once, nothing written. Something unsaved:
// asks (`editorQuestion`), and Yes is the full save -- refused or failed, the tenant stays where they are.
// A webinar still being created saves its draft first, as it always did (`how: "draft"`).
export async function leaveForEditor(state, deps, options = {}) {
  if (!state.created) {
    if (state.step < STEP.review) await saveDraft(state, deps);
    return { left: true, how: "draft" };
  }
  return leaveSteps(state, deps, { ...options, question: editorQuestion() });
}

// The X. A webinar being created closes as it always did, without saving (its draft is what Continue and
// "Save & close" last stored). One that exists asks before anything unsaved is lost.
export async function closeBuilder(state, deps, options = {}) {
  if (!state.created) return { left: true, how: "clean" };
  return leaveSteps(state, deps, { ...options, question: closeQuestion() });
}

// ---------------------------------------------------------------------------------------------------------
// Publishing, in the order that leaves no harmful half-state (§8.2)
// ---------------------------------------------------------------------------------------------------------

// 1. the event is made active (the server refuses unless the checklist passes); 2. the page is published.
// If 2 fails the event is active and nothing public points at it; calling this again repeats only 2.
export async function publish(state, deps) {
  if (isDraft(state.event)) {
    try {
      await saveDraft(state, deps, { status: "active" });
    } catch (error) {
      throw new BuilderError(error.message, { code: error.code, step: "activate", payload: error.payload });
    }
  }
  const pageId = state.resources.page?.id;
  let page;
  try {
    page = (await deps.api(`/pages/${encodeURIComponent(pageId)}`)).page;
    if (page.status !== "published") {
      const now = deps.now();
      const body = await deps.api("/pages", {
        method: "POST", body: { ...page, status: "published", published_at: page.published_at || now, updated_at: now },
      });
      page = body.page || page;
    }
  } catch (error) {
    throw new BuilderError(error?.message || "The page could not be published.",
                           { code: error?.payload?.error || "", step: "page", payload: error?.payload || null });
  }
  return page;
}

// UNPUBLISHING, and what a refusal must leave behind: both the page and the webinar, as they were
// (plan §25.21, D7). The server takes these in one order only -- the page down first, then the event back
// to draft -- and refuses the second while anybody is booked on a session that has not finished. Done
// naively, that refusal arrived AFTER the page was already down: the registration page and every
// registrant's room link were offline, behind an error message.
//
//  1. ASK FIRST, with the page still up. The event is offered as a draft; the server answers from its own
//     rule and writes nothing. "People are booked" stops here, nothing touched. "Its page is still
//     published" is the answer that means nobody is booked: go on. (The server checks bookings before it
//     looks at the page: tests/test_webinar_builder_backend.py holds that order.)
//  2. The page down.
//  3. The event to draft. If THAT is refused or fails -- somebody registered in between, or the network
//     did -- the page is put back up, so a failed unpublish is not an outage. If the answer was only
//     lost and the event did become a draft, that is success and the page stays down.
export async function unpublish(state, deps) {
  const pageId = state.resources.page?.id;
  const page = pageId ? await fetchOptional(deps, `/pages/${encodeURIComponent(pageId)}`, "page") : null;
  const published = Boolean(page && page.status === "published");
  let drafted = isDraft(state.event);
  if (!drafted && published) {
    try {
      await saveDraft(state, deps, { status: "draft" });
      drafted = true;
    } catch (problem) {
      if (problem.code !== "webinar_page_published") throw problem;
    }
  }
  if (published) {
    await deps.api("/pages", { method: "POST", body: { ...page, status: "draft", updated_at: deps.now() } });
  }
  if (drafted) return;
  try {
    await saveDraft(state, deps, { status: "draft" });
  } catch (problem) {
    if (!published) throw problem;
    const stored = await fetchOptional(deps, `/events/${encodeURIComponent(state.form.event_id)}`, "event").catch(() => null);
    if (stored && isDraft(stored)) {
      state.event = stored;
      return;
    }
    try {
      await deps.api("/pages", { method: "POST", body: { ...page, updated_at: deps.now() } });
    } catch (restore) {
      throw new BuilderError(
        `${problem.message} The page was taken down and could not be put back (${restore?.message || "no answer"}). `
        + "The webinar is still active: press Publish to put its page back.",
        { code: problem.code, step: "page_restore", payload: problem.payload });
    }
    throw new BuilderError(`${problem.message} The page is published again; the webinar was not unpublished.`,
                           { code: problem.code, step: "event", payload: problem.payload });
  }
}

// WHAT A FAILED PUBLISH OR UNPUBLISH SAYS, AND WHERE (plan §26.17). Pressing Unpublish on a booked webinar
// is refused by the server, and the refusal used to be written at the foot of the screen, below the
// sessions and the figures: the button appeared to do nothing. Two things now answer the press:
//   toast   a passing one, at once, wherever the screen is scrolled to; keyed, so pressing again does
//           not stack a second;
//   inline  the server's own sentence (it carries the number of registrations), which stays directly
//           under the buttons until the action is tried again, succeeds, or the screen is left.
// Nothing here decides anything: the refusal is the server's, and this only words it.
export function publishingFailure(action, problem) {
  const unpublishing = action === "unpublish";
  const fallback = unpublishing ? "Could not unpublish the webinar." : "Could not publish the webinar.";
  let inline = problem?.message || fallback;
  if (problem?.code === "creation_in_progress") {
    inline = "This webinar is being created in another tab. Wait a couple of minutes, then try again.";
  } else if (!unpublishing && problem?.step === "page" && problem?.code !== "event_changed") {
    inline = `The webinar is ready, but its page was not published: ${problem.message} Press Publish to try the page again.`;
  }
  const booked = unpublishing && problem?.code === "webinar_has_registrants";
  return {
    inline,
    toast: {
      key: `webinar-${unpublishing ? "unpublish" : "publish"}-failed`,
      severity: "error",
      title: unpublishing ? "Unable to unpublish webinar." : "Unable to publish webinar.",
      message: booked ? "Upcoming sessions have existing registrations." : "The reason is shown under the publishing buttons.",
    },
  };
}

// ---------------------------------------------------------------------------------------------------------
// Reopening: the documents are the truth; the ledger only says where to look (§8.2)
// ---------------------------------------------------------------------------------------------------------

// Read what the ledger points at and report every relationship that is gone. Nothing is repaired here.
export async function inspect(state, deps) {
  const found = {};
  const problems = [];
  const get = async (name, path, key) => {
    const entry = state.resources[name];
    if (!entry) return null;
    const document = await fetchOptional(deps, path(entry.id), key);
    found[name] = document;
    return document;
  };
  const registration = await get("registration_product", (id) => `/products/${encodeURIComponent(id)}`, "product");
  const post = await get("post_registration_product", (id) => `/products/${encodeURIComponent(id)}`, "product");
  const roomProduct = await get("room_product", (id) => `/products/${encodeURIComponent(id)}`, "product");
  const offer = await get("registration_offer", (id) => `/offers/${encodeURIComponent(id)}`, "offer");
  const roomOffer = await get("room_offer", (id) => `/offers/${encodeURIComponent(id)}`, "offer");
  const page = await get("page", (id) => `/pages/${encodeURIComponent(id)}`, "page");
  const sells = (candidate, productId) => (candidate?.purchase_opportunities || candidate?.items || [])
    .some((item) => item.product_id === productId);
  const done = (name) => state.resources[name]?.done;

  if (done("registration_product")) {
    if (!registration || registration.status === "archived") {
      problems.push({ key: "registration_product", step: STEP.registration,
                      text: "The registration product was deleted or archived." });
    } else if (registration.lead_capture?.event_id !== state.form.event_id) {
      problems.push({ key: "registration_product", step: STEP.registration,
                      text: "The registration product no longer registers people for this webinar." });
    }
  }
  if (done("registration_offer")) {
    if (!offer || offer.status === "archived") {
      problems.push({ key: "registration_offer", step: STEP.page, text: "The registration offer was deleted or archived." });
    } else if (registration && !sells(offer, registration.product_id)) {
      problems.push({ key: "registration_offer", step: STEP.page,
                      text: "The registration offer no longer contains the registration product." });
    }
  }
  if (done("post_registration_product") && (!post || post.status === "archived")) {
    problems.push({ key: "post_registration_product", step: STEP.sales,
                    text: "The product offered after registering was deleted or archived." });
  } else if (done("post_registration_product") && offer && !sells(offer, post.product_id)) {
    problems.push({ key: "post_registration_product", step: STEP.sales,
                    text: `${post.name || "The product"} is no longer on the registration offer.` });
  }
  if (done("room_product") && (!roomProduct || roomProduct.status === "archived")) {
    problems.push({ key: "room_product", step: STEP.sales,
                    text: "The product sold during the webinar was deleted or archived." });
  }
  if (done("room_offer")) {
    if (!roomOffer || roomOffer.status === "archived") {
      problems.push({ key: "room_offer", step: STEP.sales, text: "The offer shown during the webinar was deleted or archived." });
    } else if (roomProduct && !sells(roomOffer, roomProduct.product_id)) {
      problems.push({ key: "room_offer", step: STEP.sales,
                      text: `${roomProduct.name || "The product"} is no longer on the offer shown during the webinar.` });
    }
  }
  if (done("page")) {
    if (!page || page.status === "archived") {
      problems.push({ key: "page", step: STEP.page, text: "The landing page was deleted or archived." });
    } else if (offer && page.offer_id !== offer.offer_id) {
      problems.push({ key: "page", step: STEP.page, text: "The landing page now points at a different offer." });
    }
  }
  return { found, problems };
}

// Show what the documents say now. After creation nothing is pending, so the Sales and Landing-page
// answers are rebuilt from the documents themselves: a product renamed or repriced in its own editor,
// an image changed in the Offers editor, is simply what the builder shows.
export function answersFromDocuments(state, found) {
  if (!state.created) return state.answers;
  const answers = answersFromEvent(state.event || {}, state.resources);
  const registration = found.registration_product;
  const offer = found.registration_offer;
  const page = found.page;
  answers.cover_image = (registration?.images || [])[0] || "";
  // What the builder holds for the fields the page copied, as stored now (pageWithAnswers).
  noteHeld(state, { cover: answers.cover_image, title: state.event?.title, description: state.event?.description });
  // What the page's own button says is what a visitor reads; the offer's label is its default.
  const button = (page?.sections || []).find((section) => section.type === "checkout_cta");
  answers.button_label = button?.label || offer?.presentation?.cta?.label || offer?.presentation?.cta_label || DEFAULT_BUTTON;
  if (answers.post.enabled) {
    const setting = offer?.presentation?.post_registration || {};
    const element = (page?.sections || []).find((section) => section.type === "post_registration_offer") || {};
    // Absent means the product's image: what every offer saved before the setting showed.
    answers.post.image = ["none", "custom"].includes(setting.image) ? setting.image : "product";
    answers.post.image_url = setting.image === "custom" ? (setting.image_url || "") : "";
    answers.post.image_dims = offer?.image_dims || {};
    answers.post.claim_label = element.claim_label || "";
  }
  answers.page.slug = page?.route?.slug || answers.page.slug;
  answers.page.preset = page?.theme?.preset || "";
  state.answers = answers;
  state.read = true;
  return answers;
}

// ---------------------------------------------------------------------------------------------------------
// Deleting a webinar (§8.2): the event goes; a resource goes only if the builder made it AND nothing else
// uses it. Everything else is listed as kept.
// ---------------------------------------------------------------------------------------------------------

export function deletionPlan(state, { offers = [], pages = [] } = {}) {
  const { resources } = state;
  const mine = new Set(["registration_offer", "room_offer"].map((name) => resources[name]?.id).filter(Boolean));
  const usedElsewhere = (productId) => offers.some((offer) => !mine.has(offer.offer_id) && offer.status !== "archived"
    && (offer.purchase_opportunities || offer.items || []).some((item) => item.product_id === productId));
  const pageId = resources.page?.id;
  const builtElsewhere = (offerId) => pages.some((page) => page.offer_id === offerId && page.page_id !== pageId
    && page.status !== "archived");
  const remove = [];
  const keep = [];
  const decide = (name, label, shared, why) => {
    const entry = resources[name];
    if (!entry || !entry.done) return;
    if (entry.origin !== "created") keep.push({ key: name, id: entry.id, label, why: "It existed before this webinar." });
    else if (shared(entry.id)) keep.push({ key: name, id: entry.id, label, why });
    else remove.push({ key: name, id: entry.id, label });
  };
  decide("page", "Landing page", () => false, "");
  decide("registration_offer", "Registration offer", builtElsewhere, "Another page is built on it.");
  decide("room_offer", "Offer during the webinar", builtElsewhere, "Another page is built on it.");
  decide("registration_product", "Registration product", usedElsewhere, "Another offer contains it.");
  decide("post_registration_product", "Product offered after registering", usedElsewhere, "Another offer contains it.");
  decide("room_product", "Product sold during the webinar", usedElsewhere, "Another offer contains it.");
  return { remove, keep };
}

// The event first: once it is gone nothing can register, and what follows is tidying. A product has no
// delete on this platform, so a product the builder made is archived.
// THE DELETION QUESTION, for the application's dialog: how many people are registered, what goes with
// the event because this webinar made it and nothing else uses it, and what is kept. `plan` is
// `deletionPlan`'s, or null for an event the builder did not make.
export function deletionQuestion(item, plan = null) {
  const registered = (item?.occurrences || []).reduce((n, row) => n + (Number(row.registered_count) || 0), 0);
  const named = (rows) => rows.map((row) => `${row.label}${row.why ? ` (${row.why})` : ""}`);
  const lists = [];
  if (plan?.remove?.length) {
    lists.push({ label: "Also removed, because this webinar made them and nothing else uses them:", items: named(plan.remove) });
  }
  if (plan?.keep?.length) lists.push({ label: "Kept:", items: named(plan.keep) });
  return {
    title: `Delete "${item?.title || "this event"}"?`,
    message: registered ? `It has ${registered} registration${registered === 1 ? "" : "s"}. Delete it anyway?`
      : "This cannot be undone.",
    lists, confirmLabel: "Delete", cancelLabel: "Cancel", danger: true,
  };
}

export async function removeWebinar(state, deps, plan) {
  await deps.api(`/events/${encodeURIComponent(state.form.event_id)}`, { method: "DELETE" });
  const failed = [];
  for (const item of plan.remove) {
    try {
      if (item.key === "page") {
        const route = state.resources.site_route;
        if (route?.done) {
          await deps.api(`/sites/${encodeURIComponent(route.id)}/pages`, {
            method: "DELETE", params: { tenant_id: deps.tenantId, page_id: item.id } }).catch(() => {});
        }
        await deps.api(`/pages/${encodeURIComponent(item.id)}`, { method: "DELETE" });
      } else if (item.key.endsWith("_offer")) {
        await deps.api(`/offers/${encodeURIComponent(item.id)}`, { method: "DELETE" });
      } else {
        await deps.api(`/products/${encodeURIComponent(item.id)}/status`, {
          method: "PATCH", body: { tenant_id: deps.tenantId, status: "archived", updated_at: deps.now() } });
      }
    } catch (error) {
      failed.push({ ...item, message: error?.message || "could not be removed" });
    }
  }
  return { removed: plan.remove.filter((item) => !failed.some((miss) => miss.key === item.key)), kept: plan.keep, failed };
}

// ---------------------------------------------------------------------------------------------------------
// Words for the Review step
// ---------------------------------------------------------------------------------------------------------

export function money(amount, currency = "usd") {
  const value = (Number(amount) || 0) / 100;
  try {
    return new Intl.NumberFormat("en-US", { style: "currency", currency: String(currency).toUpperCase(),
                                            minimumFractionDigits: value % 1 ? 2 : 0 }).format(value);
  } catch {
    return `${value.toFixed(2)} ${String(currency).toUpperCase()}`;
  }
}

export function clock(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const pad = (n) => String(n).padStart(2, "0");
  const hours = Math.floor(total / 3600);
  return hours ? `${hours}:${pad(Math.floor((total % 3600) / 60))}:${pad(total % 60)}`
    : `${pad(Math.floor(total / 60))}:${pad(total % 60)}`;
}

// What the room sells and for how much, as the server will judge it. The prices are the product's:
// shown here, never edited (§8.1).
export function roomPricing(product, flashMinutes) {
  const standard = priceIn(product, "standard");
  const flash = priceIn(product, "flash_sale");
  const wantsClock = Math.max(0, Math.round(Number(flashMinutes) || 0)) > 0;
  let problem = "";
  if (!standard) problem = "This product has no standard price.";
  else if (wantsClock && !flash) problem = "This product has no limited-time price.";
  else if (wantsClock && flash.unit_amount >= standard.unit_amount) {
    problem = "This product's limited-time price is not lower than its regular price.";
  }
  return { standard, flash, hasFlash: Boolean(flash) && Boolean(standard) && flash.unit_amount < standard.unit_amount,
           problem };
}

export function scheduleWords(form) {
  const rule = form.rule || {};
  if (form.schedule_kind === "weekly_times") {
    const days = (rule.days || []).length === 7 ? "every day"
      : dayWords(rule.days).join(", ");
    const times = (rule.times || []).filter(Boolean).join(", ");
    return days && times ? `${days} at ${times}` : "no days or times chosen yet";
  }
  if (form.schedule_kind === "every_n_hours") {
    const step = Number(rule.hours) === 1 ? "hour" : `${rule.hours} hours`;
    return `every ${step}, ${rule.first || "?"}–${rule.last || "?"}`;
  }
  const count = (form.occurrences || []).filter((row) => row.starts_at).length;
  return count ? `${count} session${count === 1 ? "" : "s"} on dates you picked` : "no sessions scheduled yet";
}

// The Review step, in words (§8.1): one row per thing, each marked New or Existing. `products` is the
// catalogue and `sites` the tenant's Sites; a row never invents what they do not say.
export function reviewRows(state, { products = [], sites = [], hostOf = () => "" } = {}) {
  const { form, answers } = state;
  const byId = (id) => products.find((product) => product.product_id === id) || null;
  const origin = (entry) => (entry?.origin === "selected" ? "Existing product" : "New");
  const recurring = form.schedule_kind !== "manual";
  const rows = [{
    key: "webinar", label: "Webinar", step: STEP.details, tag: state.event && state.created ? "" : "New",
    lines: [form.title || "Untitled webinar",
            `${form.duration_seconds && formSeconds(form) % 60 ? clockTime(formSeconds(form)) : `${Math.round(formSeconds(form) / 60)} minutes`} · ${scheduleWords(form)}`,
            `${form.rule?.timezone && recurring ? `${form.rule.timezone} · ` : ""}${Number(form.replay_days) ? `replay for ${form.replay_days} day${Number(form.replay_days) === 1 ? "" : "s"}` : "no replay"}`],
  }, {
    key: "registration", label: "Registration", step: STEP.registration, tag: state.created ? "" : "New",
    lines: [`Free · name and email${recurring ? ` · ${Number(form.seat_limit) ? `${form.seat_limit} seats` : "unlimited seats"}` : ""}`,
            recurring ? `Shows the next ${Number(form.sessions_shown) || 3} sessions` : "Shows the sessions you picked",
            `Button: ${answers.button_label || DEFAULT_BUTTON}`],
  }];
  const post = answers.post.enabled ? byId(answers.post.product_id) : null;
  const postPrice = post ? priceIn(post, "post_registration") : null;
  rows.push({
    key: "post", label: "After registering", step: STEP.sales,
    tag: answers.post.enabled ? origin({ origin: answers.post.origin }) : "",
    lines: !answers.post.enabled ? ["No offer"]
      : [post?.name || "A product that can no longer be found",
         postPrice ? money(postPrice.unit_amount, postPrice.currency) : "No after-registration price",
         { none: "Text only, no image", product: "With the product's image", custom: "With its own image" }[answers.post.image] || "Text only, no image"],
  });
  const room = answers.room.enabled ? byId(answers.room.product_id) : null;
  const pricing = room ? roomPricing(room, answers.room.flash_minutes) : null;
  const flashMinutes = Math.max(0, Math.round(Number(answers.room.flash_minutes) || 0));
  rows.push({
    key: "room", label: "During the webinar", step: STEP.sales,
    tag: answers.room.enabled ? origin({ origin: answers.room.origin }) : "",
    lines: !answers.room.enabled ? ["No offer"]
      : [`${room?.name || "A product that can no longer be found"} · appears at ${clock(revealSeconds(answers.room))}`,
         !pricing?.standard ? "No standard price"
           : flashMinutes && pricing.flash
             ? `${money(pricing.flash.unit_amount, pricing.flash.currency)} for ${flashMinutes} minutes, then ${money(pricing.standard.unit_amount, pricing.standard.currency)}`
             : money(pricing.standard.unit_amount, pricing.standard.currency)],
  });
  const siteId = state.resources.site_route?.id || answers.page.site_id;
  const site = sites.find((row) => row.site_id === siteId);
  const slug = state.created ? String(state.resources.site_route?.slug || "").replace(/^\//, "") : pageSlug(state);
  rows.push({
    key: "page", label: "Landing page", step: STEP.page, tag: state.created ? "" : "New",
    lines: [site ? `${hostOf(site) || site.name}/${slug}` : "No Site chosen"],
  });
  return rows;
}

// A recording linked from another site is not checked by the server (§25.13): it is the tenant's own
// address, and the server does not fetch what a tenant typed. Whether it LOADS is known only in the
// browser, and only for as long as this builder is open; nothing about that is stored.
export function isExternalRecording(state) {
  const url = String(state.form.video_url || "").trim();
  return Boolean(url) && !isPlatformRecording(url);
}

// Why Publish is held back here although the server's checklist passes, or "". `browser` is what this
// browser found when it tried the recording: "" (not tried yet), "checking", "ok" or "failed".
export function publishHold(state, readiness, browser) {
  if (!readiness?.ready || !isExternalRecording(state)) return "";
  if (browser === "failed") {
    return "The recording did not load in this browser, so it would not play for attendees either. "
      + "Check its address on the recording step.";
  }
  if (browser !== "ok") return "Checking that the recording loads…";
  return "";
}
