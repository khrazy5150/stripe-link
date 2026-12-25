// Walks through the REAL screens, made the way a tenant makes them: by clicking what is on the screen.
// Each returns plain facts for tests/test_picker_dialog_behaviour.py to judge. Nothing here reaches into a
// component's state; what a scenario knows is what the page shows.

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function until(test, what, timeout = 8000) {
  const started = Date.now();
  for (;;) {
    const found = test();
    if (found) return found;
    if (Date.now() - started > timeout) throw new Error(`timed out waiting for ${what}`);
    await sleep(25);
  }
}

const all = (selector, root = document) => [...root.querySelectorAll(selector)];
const one = (selector, root = document) => root.querySelector(selector);
const byText = (selector, text, root = document) => all(selector, root).find((el) => el.textContent.trim().includes(text));
const box = (el) => { const r = el.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; };

async function settle() {
  // Timers, not requestAnimationFrame: a headless page on a virtual clock is not promised a frame.
  await sleep(30);
}

async function click(el) {
  if (!el) throw new Error("nothing to click");
  el.focus();
  el.click();
  await settle();
}

async function type(input, text) {
  input.focus();
  input.value = text;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  await settle();
}

async function key(el, name, more = {}) {
  el.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true, ...more }));
  await settle();
}

const dialog = () => one(".picker-dialog");
const cards = () => all(".picker-dialog .selector-card");
const names = (list) => list.map((card) => one(".selector-card-title", card).textContent.trim());
const pressed = () => names(cards().filter((card) => card.getAttribute("aria-pressed") === "true"));
const unavailable = () => names(cards().filter((card) => card.getAttribute("aria-disabled") === "true"));
const focusName = () => {
  const el = document.activeElement;
  if (!el || el === document.body) return "";
  if (el.classList.contains("selector-card")) return "card:" + one(".selector-card-title", el).textContent.trim();
  return (el.getAttribute("aria-label") || el.getAttribute("placeholder") || el.textContent || el.tagName).trim().replace(/\s+/g, " ");
};

// Everything the layout tests judge, measured from the dialog as drawn.
function drawn() {
  const d = dialog();
  if (!d) return { open: false };
  const grid = one(".picker-dialog-grid", d);
  const header = one(".modal-card-header", d), search = one(".picker-dialog-search", d), footer = one(".modal-footer", d);
  const status = one(".picker-dialog-status", d), empty = one(".picker-dialog-empty", d);
  const inView = (el) => { const b = box(el); return b.t >= 0 && Math.round(b.b) <= innerHeight && b.l >= 0 && Math.round(b.r) <= innerWidth; };
  const list = cards();
  const firstTop = list.length ? Math.round(box(list[0]).t) : 0;
  const out = {
    open: true, cards: list.length,
    headerInView: inView(header), searchInView: inView(search), footerInView: inView(footer),
    dialogScrolls: d.scrollHeight > d.clientHeight + 1, pageScrollsSideways: document.documentElement.scrollWidth > innerWidth + 1,
    dialog: box(d), status: status ? status.textContent.trim().replace(/\s+/g, " ") : "", statusInView: status ? inView(status) : true,
    empty: empty ? empty.textContent.trim().replace(/\s+/g, " ") : null, emptyShown: empty ? getComputedStyle(empty).display !== "none" : false,
    footerButtons: all("button", footer).map((b) => b.textContent.trim().replace(/\s+/g, " ")),
    title: one("h2", d).textContent.trim(), labelledBy: d.getAttribute("aria-labelledby") === one("h2", d).id, modal: d.getAttribute("aria-modal"),
  };
  if (grid) {
    out.gridScrolls = grid.scrollHeight > grid.clientHeight + 1;
    out.gridOverflow = getComputedStyle(grid).overflowY;
    out.gridInsideDialog = box(grid).b <= box(footer).t + 1;
    out.columns = list.filter((card) => Math.round(box(card).t) === firstTop).length;
  }
  out.measured = list.map((card) => {
    const media = one(".selector-card-media", card), img = one("img", media), title = one(".selector-card-title", card);
    const c = box(card), m = box(media), t = box(title), trailing = one(".selector-card-body strong, .selector-card-sub", card), badge = one(".selector-card-badge", card);
    const seen = {
      h: Math.round(c.h), w: Math.round(c.w), mediaRatio: Math.round(m.w / m.h * 100) / 100,
      titleShown: t.h > 10 && t.t >= c.t && t.b <= c.b + 1, titleLines: Math.round(t.h / parseFloat(getComputedStyle(title).lineHeight)),
      titleBelowPicture: t.t >= m.b - 1, insideDialog: c.l >= out.dialog.l && c.r <= out.dialog.r + 1,
      trailing: trailing ? trailing.textContent.trim() : "", trailingShown: trailing ? box(trailing).h > 8 && box(trailing).b <= c.b + 1 : false,
      badge: badge ? badge.textContent.trim() : "", placeholder: Boolean(one(".selector-card-initial", media)),
    };
    seen.name = title.textContent.trim();
    seen.picture = img ? new URL(img.src).pathname : "";
    if (img && img.naturalWidth) {
      const natural = img.naturalWidth / img.naturalHeight, scale = Math.min(m.w / img.naturalWidth, m.h / img.naturalHeight);
      seen.fit = getComputedStyle(img).objectFit;
      seen.natural = Math.round(natural * 100) / 100;
      // `contain` scales the picture whole: its drawn shape is its own, and it never spills out of the box.
      seen.drawnInsideBox = img.naturalWidth * scale <= m.w + 1 && img.naturalHeight * scale <= m.h + 1;
      seen.imgFillsBox = Math.abs(box(img).w - m.w) < 1 && Math.abs(box(img).h - m.h) < 1;
    }
    return seen;
  });
  return out;
}

async function picturesLoaded() {
  await until(() => all(".picker-dialog img").every((img) => img.complete), "the pictures");
  await settle();
}

// ---- Offers -----------------------------------------------------------------------------------------

async function openOfferForm() {
  await click(await until(() => byText("button", "+ Add Offer"), "the Add Offer button"));
  return until(() => byText("button", "Select Items Visually"), "the offer form");
}

async function openItemPicker() {
  const opener = await until(() => byText("button", "Select Items Visually"), "the picker button");
  await click(opener);
  await until(dialog, "the picker");
  return opener;
}

const chips = () => all(".selected-product-badge span:first-child").map((el) => el.textContent.trim());
const applyButton = () => all(".picker-dialog .modal-footer button").at(-1);
const cancelButton = () => byText(".picker-dialog .modal-footer button", "Cancel");
const searchField = () => one(".picker-dialog input[type=search]");
const cardNamed = (name) => cards().find((card) => one(".selector-card-title", card).textContent.trim() === name);
// What the picker shows of the selection right now.
const look = () => ({ pressed: pressed(), unavailable: unavailable().length, button: applyButton().textContent.trim(), status: drawn().status });
const can = (name) => { const card = cardNamed(name); return card ? card.getAttribute("aria-disabled") !== "true" : null; };
const reason = (name) => (one(".visually-hidden", cardNamed(name)) || {}).textContent || "";

export const scenarios = {
  async "offers-layout"() {
    await openOfferForm();
    await openItemPicker();
    await until(() => cards().length || one(".picker-dialog-empty"), "cards or a message");
    await picturesLoaded();
    return drawn();
  },

  // Loading, a failed load and an empty catalogue: what the dialog says, and that it is still a dialog.
  async "offers-states"() {
    // No timer between mounting and the first look: on a virtual clock a timer waits for the catalogue
    // request to finish, and the state being looked for is the one BEFORE it finishes.
    const flush = async () => { for (let i = 0; i < 20; i += 1) await Promise.resolve(); };
    byText("button", "+ Add Offer").click();
    await flush();
    byText("button", "Select Items Visually").click();
    await flush();
    const first = drawn();
    // Let the quick requests (the services among them) finish while the catalogue is still on its way.
    // Requests, not a timer: on a virtual clock a timer would wait for the catalogue too.
    for (let i = 0; i < 3; i += 1) await fetch(`/api/${new URLSearchParams(location.search).get("fixture")}/ping`).then((r) => r.text());
    await flush();
    const meanwhile = drawn();
    await sleep(1500);
    await settle();
    return { first, meanwhile, later: drawn() };
  },

  async "offers-select"() {
    const steps = {};
    await openOfferForm();
    const opener = await openItemPicker();
    await until(() => cards().length, "cards");
    steps.focusOnOpen = focusName();
    steps.openerIsTheButton = opener.textContent.trim();
    steps.pressedAtStart = pressed();

    // Two transaction items.
    await click(cardNamed("Item 1"));
    await click(cardNamed("Item 2"));
    steps.afterTwo = { pressed: pressed(), button: applyButton().textContent.trim(), unavailable: unavailable().length };
    const shows = (card) => getComputedStyle(one(".selector-card-check", card)).display !== "none";
    steps.checks = { chosen: shows(cardNamed("Item 1")), other: shows(cardNamed("Item 4")) };

    // An item that cannot be combined: reachable, says why, and choosing it changes nothing.
    const lead = cards().find((card) => card.getAttribute("aria-disabled") === "true");
    steps.incompatible = {
      name: one(".selector-card-title", lead).textContent.trim(), nativelyDisabled: lead.disabled, focusable: lead.tabIndex >= 0,
      says: (one(".visually-hidden", lead) || {}).textContent || "", faded: Number(getComputedStyle(lead).opacity) < 1,
      cursor: getComputedStyle(lead).cursor, tooltip: lead.title, badge: (one(".selector-card-badge", lead) || {}).textContent || "",
    };
    await click(lead);
    steps.afterIncompatible = { pressed: pressed(), button: applyButton().textContent.trim() };

    // Deselect and reselect: a card toggles.
    await click(cardNamed("Item 2"));
    steps.afterDeselect = pressed();
    await click(cardNamed("Item 2"));

    // Search narrows what is SHOWN and never what is chosen.
    await type(searchField(), "Item 5");
    steps.searching = { shown: names(cards()).slice(0, 5), count: cards().length, button: applyButton().textContent.trim(), pressedShown: pressed() };
    await type(searchField(), "no such item at all");
    steps.searchingNothing = { cards: cards().length, empty: (one(".picker-dialog-empty") || {}).textContent?.trim() || "", button: applyButton().textContent.trim() };
    await type(searchField(), " Item 12 ");
    steps.searchWithSpaces = { field: searchField().value, shown: names(cards()) };
    await type(searchField(), "");
    steps.afterSearch = pressed();

    // Apply WHILE a search hides the chosen cards.
    await type(searchField(), "Item 5");
    await click(applyButton());
    await until(() => !dialog(), "the picker to close");
    steps.applied = { chips: chips(), focus: focusName() };

    // Reopen: the draft starts from what was applied. Choose a third, then Escape: nothing changes.
    await openItemPicker();
    await until(() => cards().length, "cards");
    steps.reopened = { pressed: pressed(), search: searchField().value, focus: focusName() };
    await click(cardNamed("Item 6"));
    steps.beforeEscape = pressed();
    await key(document.activeElement, "Escape");
    await until(() => !dialog(), "Escape to close the picker");
    steps.afterEscape = { chips: chips(), focus: focusName(), offerFormStillOpen: Boolean(byText("button", "Select Items Visually")) };

    // The same with Cancel, and with the close button.
    await openItemPicker();
    await until(() => cards().length, "cards");
    steps.reopenedAgain = pressed();
    await click(cardNamed("Item 9"));
    await click(cancelButton());
    await until(() => !dialog(), "Cancel to close the picker");
    steps.afterCancel = { chips: chips(), focus: focusName() };
    await openItemPicker();
    await until(() => cards().length, "cards");
    await click(cardNamed("Item 9"));
    await click(one(".picker-dialog .modal-close"));
    await until(() => !dialog(), "the close button to close the picker");
    steps.afterClose = { chips: chips(), focus: focusName() };

    // Deselect everything and apply: an offer may be emptied on purpose.
    await openItemPicker();
    await until(() => cards().length, "cards");
    await click(cardNamed("Item 1"));
    await click(cardNamed("Item 2"));
    steps.emptied = { pressed: pressed(), button: applyButton().textContent.trim() };
    await click(applyButton());
    await until(() => !dialog(), "the picker to close");
    steps.afterEmptied = { chips: chips(), none: Boolean(one(".selected-products-empty")) };
    return steps;
  },

  // Keyboard mechanics: where Tab goes at the two ends, and what is said aloud.
  async "offers-keyboard"() {
    const steps = {};
    await openOfferForm();
    await openItemPicker();
    await until(() => cards().length, "cards");
    const inside = all("button, input", dialog()).filter((el) => !el.disabled);
    steps.order = inside.map((el) => (el.classList.contains("selector-card") ? "card" : (el.getAttribute("aria-label") || el.getAttribute("placeholder") || el.textContent.trim())))
      .filter((name, index, list) => name !== list[index - 1]);
    const first = inside[0], last = inside.at(-1);
    last.focus();
    await key(last, "Tab");
    steps.tabFromLast = focusName();
    first.focus();
    await key(first, "Tab", { shiftKey: true });
    steps.shiftTabFromFirst = focusName();
    // In the middle Tab is the browser's own: the dialog does not take it over.
    const middle = cards()[1];
    middle.focus();
    const event = new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true });
    middle.dispatchEvent(event);
    steps.tabInMiddleLeftAlone = !event.defaultPrevented;
    // The last card can be brought into view by focus alone.
    const lastCard = cards().at(-1);
    lastCard.focus();
    await settle();
    const g = box(one(".picker-dialog-grid")), c = box(lastCard);
    steps.lastCardReachable = c.t >= g.t - 1 && c.b <= g.b + 1;
    steps.focusRing = getComputedStyle(lastCard).outlineStyle;
    steps.cardsAreButtons = cards().every((card) => card.tagName === "BUTTON" && card.type === "button");
    steps.pressedSaid = cards().every((card) => ["true", "false"].includes(card.getAttribute("aria-pressed")));
    // A click on the dimmed screen around the dialog closes it, as it always did, and keeps nothing.
    await click(cardNamed("Item 2"));
    dialog().parentElement.click();   // the picker's own backdrop; the offer form under it has another
    await settle();
    steps.backdrop = { closed: !dialog(), chips: chips() };
    await openItemPicker();
    await until(() => cards().length, "cards");
    steps.afterBackdrop = pressed();
    // Escape from a card, not only from the search field.
    await click(cardNamed("Item 1"));
    await key(cardNamed("Item 1"), "Escape");
    await until(() => !dialog(), "Escape to close the picker");
    steps.afterEscape = { chips: chips(), focus: focusName() };
    return steps;
  },

  // ---- The mixing rule (fixture "mix") ---------------------------------------------------------------
  // Item 3, 10, 17, 24, 31, 38 and 45 are lead generation. Item 4 is paid WITH an After registering
  // price, the one thing a registration may carry. "A Service" is a transaction item like any other.

  async "mix-transaction-then-lead"() {
    const steps = {};
    await openOfferForm();
    await openItemPicker();
    await until(() => cards().length, "cards");
    await click(cardNamed("Item 1"));
    steps.chosen = look();
    await type(searchField(), "Item 3");                 // hides Item 1; shows Item 3 and Item 30 to 39
    steps.searching = { ...look(), shown: names(cards()), item3: can("Item 3"), says: reason("Item 3") };
    await click(cardNamed("Item 3"));
    steps.afterClick = look();
    await type(searchField(), "");
    steps.cleared = look();
    await type(searchField(), "Item 3");
    await click(applyButton());
    await until(() => !dialog(), "the picker to close");
    steps.applied = chips();
    return steps;
  },

  async "mix-lead-then-transaction"() {
    const steps = {};
    await openOfferForm();
    await openItemPicker();
    await until(() => cards().length, "cards");
    await click(cardNamed("Item 3"));
    steps.chosen = { ...look(), lead: can("Item 17"), paid: can("Item 5"), service: can("A Service") };
    await type(searchField(), "Item 5");                 // hides Item 3
    steps.searching = { ...look(), item5: can("Item 5") };
    await click(cardNamed("Item 5"));
    steps.afterClick = look();
    // Several chosen, all hidden.
    await type(searchField(), "");
    await click(cardNamed("Item 17"));
    await type(searchField(), "Item 2");                 // shows Item 2 and Item 20 to 29; 24 is lead generation
    steps.manyHidden = { ...look(), shown: names(cards()).length, lead: can("Item 24") };
    await click(cardNamed("Item 2"));
    await click(cardNamed("Item 24"));
    steps.manyHiddenAfter = look();
    await type(searchField(), "");
    steps.cleared = look();
    // Taking the registrations back out makes the paid items available again.
    await click(cardNamed("Item 24"));
    await click(cardNamed("Item 17"));
    await type(searchField(), "Item 1");                 // hides Item 3 again
    steps.oneLeft = { ...look(), item1: can("Item 1") };
    await type(searchField(), "");
    await click(cardNamed("Item 3"));
    steps.noneLeft = look();
    await click(cardNamed("Item 1"));
    steps.paidNow = { ...look(), lead: can("Item 3") };
    // Escape while a search is on: nothing reaches the offer.
    await type(searchField(), "Item 9");
    await key(searchField(), "Escape");
    await until(() => !dialog(), "Escape to close the picker");
    steps.afterEscape = chips();
    await openItemPicker();
    await until(() => cards().length, "cards");
    steps.reopened = look();
    return steps;
  },

  async "mix-exception"() {
    const steps = {};
    await openOfferForm();
    await openItemPicker();
    await until(() => cards().length, "cards");
    await click(cardNamed("Item 3"));
    steps.withRegistration = { addOn: can("Item 4"), paid: can("Item 5") };
    await click(cardNamed("Item 4"));
    steps.both = { ...look(), paid: can("Item 5"), lead: can("Item 17"), service: can("A Service") };
    await type(searchField(), "Item 5");                 // hides both
    await click(cardNamed("Item 5"));
    steps.hidden = { ...look(), paid: can("Item 5") };
    await click(applyButton());
    await until(() => !dialog(), "the picker to close");
    steps.applied = chips();
    // The other way round: the paid add-on first. Alone it is an ordinary paid item.
    await openItemPicker();
    await until(() => cards().length, "cards");
    steps.reopened = look();
    await click(cardNamed("Item 3"));
    steps.addOnAlone = { ...look(), lead: can("Item 3"), paid: can("Item 1") };
    await click(cardNamed("Item 1"));
    steps.withPaid = { ...look(), lead: can("Item 3") };
    await click(cardNamed("Item 1"));
    await click(cardNamed("Item 17"));
    steps.withLead = { ...look(), paid: can("Item 1") };
    await click(cancelButton());
    await until(() => !dialog(), "Cancel to close the picker");
    steps.afterCancel = chips();
    return steps;
  },

  async "mix-compatible"() {
    const steps = {};
    await openOfferForm();
    await openItemPicker();
    await until(() => cards().length, "cards");
    for (const name of ["Item 1", "Item 2", "Item 4", "A Service"]) await click(cardNamed(name));
    steps.paid = look();
    await click(applyButton());
    await until(() => !dialog(), "the picker to close");
    steps.paidApplied = chips();
    await openItemPicker();
    await until(() => cards().length, "cards");
    for (const name of ["Item 1", "Item 2", "Item 4", "A Service"]) await click(cardNamed(name));
    steps.emptied = look();
    for (const name of ["Item 3", "Item 17", "Item 45"]) await click(cardNamed(name));
    steps.leads = look();
    await click(applyButton());
    await until(() => !dialog(), "the picker to close");
    steps.leadsApplied = chips();
    return steps;
  },

  // An offer stored with two paid items beside a registration. Apply is the last word, whatever the cards
  // allowed, and it reads everything chosen, searched for or not.
  async "mix-stored"() {
    const steps = {};
    const row = await until(() => all("button").find((b) => b.textContent.trim() === "Edit"), "the stored offer");
    await click(row);
    await openItemPicker();
    await until(() => cards().length, "cards");
    steps.opened = look();
    await click(applyButton());
    steps.refused = { open: Boolean(dialog()), ...look(), chips: chips() };
    await type(searchField(), "Item 9");                 // hides both chosen items
    await click(applyButton());
    steps.refusedWhileHidden = { open: Boolean(dialog()), ...look() };
    await type(searchField(), "");
    await click(cardNamed("Item 2"));                    // one paid item out: still a paid item beside a registration
    steps.stillMixed = look();
    await click(cardNamed("Item 3"));
    steps.repaired = look();
    await click(applyButton());
    await until(() => !dialog(), "the picker to close");
    steps.applied = chips();
    return steps;
  },

  // ---- What each product does in the offer (fixture `roles`; plans/WEBINAR_SALES.md §26.133) --------

  // Create: the unused-product warning follows the product's ROLE in this offer. A product whose only
  // price is After registering has a role on a registration offer and none on a paid one.
  async "roles-create"() {
    const steps = {};
    await openOfferForm();
    steps.help = one(".offer-form-section .offer-field small").textContent.trim().replace(/\s+/g, " ");
    const choose = async (names) => {
      await openItemPicker();
      await until(() => cardNamed("After Only"), "the cards");
      for (const name of names) await click(cardNamed(name));
      await click(applyButton());
      await until(() => !dialog(), "the picker to close");
      await settle();
      return roleFacts();
    };
    await openItemPicker();
    await until(() => cardNamed("After Only"), "the cards");
    await click(cardNamed("Item 3"));
    steps.besideARegistration = { afterOnly: can("After Only"), downsellOnly: can("Downsell Only"), bumpOnly: can("Bump Only"), noPrices: can("No Prices") };
    await click(cancelButton());
    await until(() => !dialog(), "Cancel to close the picker");
    steps.registration = await choose(["Item 3", "After Only"]);
    steps.registrationAlone = await choose(["After Only"]);                      // taken out: the registration on its own
    steps.paid = await choose(["Item 3", "Item 1", "Bump Only"]);                // registration out; an ordinary paid offer
    steps.paidWithUnused = await choose(["After Only", "Downsell Only", "No Prices"]);
    steps.unusedTakenOut = await choose(["After Only", "Downsell Only", "No Prices"]);
    return steps;
  },

  // Edit: the same answers for offers that are already stored.
  async "roles-edit-registration"() {
    await editOffer("Registration with an after-only product");
    await settle();
    return roleFacts();
  },
  async "roles-edit-bump"() {
    await editOffer("Offer with an order bump");
    await settle();
    return roleFacts();
  },
  async "roles-edit-unused"() {
    await editOffer("Offer with an item nothing can use");
    await settle();
    return roleFacts();
  },

  // ---- Rules added after the mixing rule (fixture `rules`; plans/WEBINAR_SALES.md §26.119) -----------

  // A service with no price cannot be chosen and says why; a free one (a price of zero) can.
  async "rules-services"() {
    const steps = {};
    await openOfferForm();
    await openItemPicker();
    await until(() => cardNamed("An Unpriced Service"), "the services");
    const seen = (name) => ({ can: can(name), reason: reason(name), line: lineOf(name), tooltip: cardNamed(name).title });
    steps.unpriced = seen("An Unpriced Service");
    steps.free = seen("A Free Service");
    steps.priced = seen("A Service");
    await click(cardNamed("An Unpriced Service"));
    steps.clicked = look();
    await type(searchField(), "Unpriced");
    steps.searched = { shown: names(cards()), can: can("An Unpriced Service") };
    await click(cardNamed("An Unpriced Service"));
    steps.clickedWhileSearching = look();
    await type(searchField(), "");
    for (const name of ["A Free Service", "A Service", "Item 1"]) await click(cardNamed(name));
    steps.chosen = { ...look(), unpricedStill: can("An Unpriced Service") };
    await click(applyButton());
    await until(() => !dialog(), "the picker to close");
    steps.applied = { chips: chips(), form: serviceNames() };
    return steps;
  },

  // One After registering product on a registration offer. A second cannot be chosen, whichever order
  // things are chosen in, and whatever a search is hiding.
  async "rules-after"() {
    const steps = {};
    await openOfferForm();
    await openItemPicker();
    await until(() => cards().length, "cards");
    await click(cardNamed("Item 3"));
    steps.registration = { first: can("Item 4"), second: can("Item 8") };
    await click(cardNamed("Item 4"));
    steps.one = { ...look(), second: can("Item 8"), reason: reason("Item 8"), tooltip: cardNamed("Item 8").title };
    await click(cardNamed("Item 8"));
    steps.refused = look();
    await type(searchField(), "Item 8");                 // hides the registration and the one already chosen
    steps.hidden = { shown: names(cards()), second: can("Item 8") };
    await click(cardNamed("Item 8"));
    steps.refusedWhileHidden = look();
    await type(searchField(), "");
    await click(cardNamed("Item 4"));                    // the first one out: the other may now be chosen
    steps.released = { ...look(), second: can("Item 8") };
    await click(cardNamed("Item 8"));
    steps.swapped = { ...look(), first: can("Item 4"), reason: reason("Item 4") };
    await click(applyButton());
    await until(() => !dialog(), "the picker to close");
    steps.applied = chips();
    // The other order: two such products first are two paid products. It is the registration that cannot join.
    await openItemPicker();
    await until(() => cards().length, "cards");
    await click(cardNamed("Item 3"));
    await click(cardNamed("Item 4"));
    steps.twoPaid = { ...look(), registration: can("Item 3"), reason: reason("Item 3") };
    await click(cardNamed("Item 3"));
    steps.registrationRefused = look();
    await click(cancelButton());
    await until(() => !dialog(), "Cancel to close the picker");
    steps.afterCancel = chips();
    return steps;
  },

  // A legitimate registration with its one After registering product saves as it always did.
  async "rules-stored-one"() {
    await editOffer("Registration with one after");
    await click(byText("button", "Update Offer"));
    await until(() => formErrors().length || !byText("button", "Update Offer"), "the save to answer");
    return { errors: formErrors() };
  },

  // Stored with two (only a direct request could have done it). Save refuses; so does Apply; taking one
  // out lets both through.
  async "rules-stored-two"() {
    const steps = {};
    await editOffer("Registration with two after");
    await click(byText("button", "Update Offer"));
    steps.save = { errors: formErrors(), formOpen: Boolean(byText("button", "Update Offer")) };
    await openItemPicker();
    await until(() => cards().length, "cards");
    steps.opened = look();
    await click(applyButton());
    steps.apply = { open: Boolean(dialog()), ...look() };
    await type(searchField(), "Item 9");
    await click(applyButton());
    steps.applyWhileHidden = { open: Boolean(dialog()), ...look() };
    await type(searchField(), "");
    await click(cardNamed("Item 8"));
    steps.repaired = look();
    await click(applyButton());
    await until(() => !dialog(), "the picker to close");
    steps.applied = chips();
    await click(byText("button", "Update Offer"));
    await until(() => formErrors().length || !byText("button", "Update Offer"), "the save to answer");
    steps.saved = { errors: formErrors() };
    return steps;
  },

  // An offer holding a service that has no price. It is on the form, it is not left out on Save, and the
  // offer is not saved until it is taken off.
  async "rules-stored-unpriced"() {
    const steps = {};
    await editOffer("Offer with an unpriced service");
    steps.form = { services: serviceNames(), chips: chips(), note: all(".offer-item-editor .field-error").map((el) => el.textContent.trim().replace(/\s+/g, " ")) };
    await click(byText("button", "Update Offer"));
    steps.save = { errors: formErrors(), formOpen: Boolean(byText("button", "Update Offer")) };
    await openItemPicker();
    await until(() => cardNamed("An Unpriced Service"), "the services");
    steps.opened = { ...look(), chosenCanBeTakenOut: can("An Unpriced Service") };
    await click(applyButton());
    steps.apply = { open: Boolean(dialog()), ...look() };
    await click(cardNamed("An Unpriced Service"));
    steps.removed = { ...look(), unpriced: can("An Unpriced Service") };
    await click(applyButton());
    await until(() => !dialog(), "the picker to close");
    steps.applied = chips();
    await click(byText("button", "Update Offer"));
    await until(() => formErrors().length || !byText("button", "Update Offer"), "the save to answer");
    steps.saved = { errors: formErrors() };
    return steps;
  },

  // ---- Copy to the other mode (fixture `copy`) --------------------------------------------------------

  async "copy-refused"() {
    const steps = {};
    steps.both = said(await copyPage("Page with a service"));
    await click(byText(".confirm-card button", "Close"));
    await until(() => !one(".confirm-card"), "Close to close the dialog");
    steps.service = said(await copyPage("Page of a service"));
    await click(byText(".confirm-card button", "Close"));
    await until(() => !one(".confirm-card"), "Close to close the dialog");
    steps.closed = !one(".confirm-card");
    return steps;
  },

  async "copy-products"() {
    const steps = {};
    const card = await copyPage("Page of products");
    steps.asked = said(card);
    await click(one(".primary-action", card));
    await until(() => !one(".confirm-card"), "the copy to finish");
    steps.finished = true;
    return steps;
  },

  // The Sites screen's copy of a whole Site (fixtures `siteblocked`, `siteplain`).
  async "site-copy-refused"() {
    const steps = {};
    await click(await until(() => all("button").find((b) => /^Copy to/.test(b.textContent.trim())), "the Copy button"));
    steps.told = said(await until(() => one(".confirm-card"), "a dialog"));
    await click(byText(".confirm-card button", "Close"));
    await until(() => !one(".confirm-card"), "Close to close the dialog");
    steps.closed = !one(".confirm-card");
    return steps;
  },

  async "site-copy-products"() {
    const steps = {};
    await click(await until(() => all("button").find((b) => /^Copy to/.test(b.textContent.trim())), "the Copy button"));
    const card = await until(() => one(".confirm-card"), "a dialog");
    steps.asked = said(card);
    await click(one(".primary-action", card));
    await until(() => !one(".confirm-card"), "the copy to finish");
    steps.finished = true;
    return steps;
  },

  // ---- Landing Pages ---------------------------------------------------------------------------------

  async "pages-layout"() {
    await openPagePicker();
    await until(() => cards().length || one(".picker-dialog-empty"), "cards or a message");
    await picturesLoaded();
    return drawn();
  },

  async "pages-select"() {
    const steps = {};
    const opener = await openPagePicker();
    await until(() => cards().length, "cards");
    steps.focusOnOpen = focusName();
    steps.pressedAtStart = pressed();
    steps.listed = { count: cards().length, drafts: names(cards()).filter((name) => name.includes("Draft")).length, self: names(cards()).includes("The page being edited") };
    await type(searchField(), "Page 7");
    steps.searching = names(cards());
    await type(searchField(), "");
    // Escape first: nothing is chosen.
    await key(searchField(), "Escape");
    await until(() => !dialog(), "Escape to close the picker");
    steps.afterEscape = { chosen: chosenPage(), focus: focusName(), openerText: opener.textContent.trim() };
    // Choosing is immediate: one click closes the dialog with that page chosen.
    await openPagePicker();
    await until(() => cards().length, "cards");
    await click(cardNamed("Page 3"));
    await until(() => !dialog(), "the choice to close the picker");
    steps.afterChoice = { chosen: chosenPage(), focus: focusName() };
    // Reopen: the chosen page carries the check; Cancel keeps it.
    await openPagePicker();
    await until(() => cards().length, "cards");
    steps.reopened = pressed();
    await click(cancelButton());
    await until(() => !dialog(), "Cancel to close the picker");
    steps.afterCancel = chosenPage();
    return steps;
  },
};

// The trailing line of a card: its price, or what stands where the price would be.
const lineOf = (name) => (one(".selector-card-body strong", cardNamed(name)) || {}).textContent?.trim() || "";
// The services the offer form is holding, by name, complete or not.
const serviceNames = () => ["A Service", "A Free Service", "An Unpriced Service"]
  .filter((name) => all(".offer-item-editor, .selected-product-badge").some((el) => el.textContent.includes(name)));
// What the offer form (not the picker) is refusing with.
const formErrors = () => all(".keys-status-banner.error").filter((el) => !el.closest(".picker-dialog"))
  .map((el) => el.textContent.trim().replace(/\s+/g, " "));

// Open a stored offer for editing: the Edit button of the row that names it.
async function editOffer(name) {
  const button = await until(() => all("button").filter((b) => b.textContent.trim() === "Edit").find((b) => {
    for (let el = b.parentElement, depth = 0; el && depth < 8; el = el.parentElement, depth += 1) {
      const text = el.textContent;
      if (text.includes("Registration with") || text.includes("Offer with an")) return text.includes(name) && !siblingsNamed(text, name);
    }
    return false;
  }), `the stored offer ${name}`);
  await click(button);
  return until(() => byText("button", "Update Offer"), "the offer form");
}
const OFFER_NAMES = ["Registration with one after", "Registration with two after", "Offer with an unpriced service",
  "Registration with an after-only product", "Offer with an order bump", "Offer with an item nothing can use"];
// What the offer form says of the selected products: the unused-product warning's lines (the last is the
// advice, not a product), whether the After-registration section is drawn, and the words above the items.
const unusedWarnings = () => all(".offer-unplaceable p").slice(0, -1).map((el) => el.textContent.trim().replace(/\s+/g, " "));
const roleFacts = () => ({ chips: chips(), warnings: unusedWarnings(), afterSection: all(".offer-form h3").some((el) => el.textContent.trim() === "After-registration offer") });
const siblingsNamed = (text, name) => OFFER_NAMES.some((other) => other !== name && text.includes(other));

// A page's "Copy to <the other mode>" action. Answers with whichever dialog the screen opens.
async function copyPage(name) {
  const card = await until(() => all(".offer-kebab-button").map((b) => b.closest("article, li, .landing-page-card, .landing-page-row") || b.parentElement.parentElement.parentElement)
    .find((el) => el.textContent.includes(name)), `the page ${name}`);
  await click(one(".offer-kebab-button", card));
  await click(await until(() => all("[role=menuitem]").find((el) => /^Copy to/.test(el.textContent.trim())), "the Copy action"));
  return until(() => one(".confirm-card"), "a dialog");
}
const said = (card) => ({
  title: one("h2", card).textContent.trim(),
  text: all("p", card).map((el) => el.textContent.trim().replace(/\s+/g, " ")).filter(Boolean),
  list: all("li", card).map((el) => el.textContent.trim()),
  buttons: all("button", card).map((el) => el.textContent.trim()),
  modal: card.getAttribute("role") + "/" + card.getAttribute("aria-modal"),
});

const chosenPage = () => { const el = one(".ribbon-page-chosen strong"); return el ? el.textContent.trim() : ""; };

// The page ribbon's picker is three steps into the editor: the page, its ribbon element, the button.
async function openPagePicker() {
  let opener = byText("button", "Choose a page") || byText(".ribbon-page-choice button", "Change");
  if (!opener) {
    const card = await until(() => all(".offer-kebab-button").map((b) => b.closest("article, li, .landing-page-card, .landing-page-row") || b.parentElement.parentElement.parentElement)
      .find((el) => el.textContent.includes("The page being edited")), "the page in the list");
    await click(one(".offer-kebab-button", card));
    await click(await until(() => all("[role=menuitem]").find((el) => /^Edit/.test(el.textContent.trim())), "the Edit action"));
    const row = await until(() => all(".content-section").find((el) => one(".danger-action", el)), "the ribbon's row");
    await click(byText("button", "Edit", row));
    opener = await until(() => byText("button", "Choose a page") || byText(".ribbon-page-choice button", "Change"),
      "the picker button; the screen says: " + all("button").map((b) => b.textContent.trim()).filter(Boolean).slice(0, 60).join(" | "));
  }
  await click(opener);
  await until(dialog, "the picker");
  return opener;
}

// ---- The builder's destination feedback (composables/outboundLinks.js) ---------------------------------

// What is said under each address field of the element being edited, and whether it sits clear of the field.
function linkFeedbackShown() {
  return all("[data-link-feedback]").map((el) => {
    const row = el.closest(".element-subrow, .offer-field") || el.parentElement;
    const field = all("input", row).filter((input) => box(input).h > 0 && box(input).b <= box(el).t + 0.5).at(-1);
    const next = el.nextElementSibling;
    return { state: el.getAttribute("data-link-state"), text: el.textContent.trim().replace(/\s+/g, " "),
             error: el.classList.contains("field-error"), note: el.classList.contains("field-note"),
             address: field ? field.value : null,
             clearOfField: Boolean(field) && box(el).t >= box(field).b - 0.5,
             clearOfNext: !next || box(next).h === 0 || box(next).t >= box(el).b - 0.5,
             insideRow: box(el).l >= box(row).l - 0.5 && box(el).r <= box(row).r + 0.5, height: box(el).h };
  });
}

async function openElement(label) {
  if (!one(".content-section")) {
    const card = await until(() => all(".offer-kebab-button").map((b) => b.closest("article, li, .landing-page-card, .landing-page-row") || b.parentElement.parentElement.parentElement)
      .find((el) => el.textContent.includes("The page being edited")), "the page in the list");
    await click(one(".offer-kebab-button", card));
    await click(await until(() => all("[role=menuitem]").find((el) => /^Edit/.test(el.textContent.trim())), "the Edit action"));
  }
  const row = await until(() => all(".content-section").find((el) => el.textContent.includes(label)),
    `the ${label} row; the rows are: ` + all(".content-section").map((el) => el.textContent.trim().replace(/\s+/g, " ").slice(0, 40)).join(" | "));
  const edit = byText("button", "Edit", row);
  if (!edit) throw new Error("ROWS: " + all(".content-section").map((el) => el.className + " :: " + el.textContent.trim().replace(/\s+/g, " ").slice(0, 90) + " :: " + all("button", el).map((b) => b.textContent.trim()).join(",")).join(" || "));
  await click(edit);
  await until(() => one(".section-editor-footer"), "the element editor");
}

async function closeElement() {
  await click(byText(".section-editor-footer button", "Cancel"));
  await until(() => !one(".section-editor-footer"), "the editor to close");
}

scenarios.linkFeedback = async () => {
  const out = {};
  await openElement("Link cards");
  out.cards = linkFeedbackShown();
  // Said while it is typed, not on save: the second card's address is changed four times.
  const address = all(".element-subrow input[type=url]").filter((input) => input.value === "https://google.com")[0];
  out.typed = [];
  for (const value of ["https://etsy.com/shop/acme", "https://cash.app/$acme", "etsy.com/shop/acme", "", "/another-page"]) {
    await type(address, value);
    const said = linkFeedbackShown().find((entry) => entry.address === value);
    out.typed.push(said ? said.state : null);
  }
  out.cardsAfterEmpty = linkFeedbackShown().length;
  await closeElement();
  await openElement("Social");
  out.social = linkFeedbackShown();
  await closeElement();
  // The tip jar, added the way a tenant adds one: "+ Tip jar", then "Another link", then the address.
  const addTip = all(".element-add-row button").find((b) => /Tip jar/.test(b.textContent));
  out.tipOffered = Boolean(addTip);
  if (addTip) {
    await click(addTip);
    await until(() => one(".section-editor-footer"), "the tip jar editor; the add buttons are: " + all(".element-add-row button").map((b) => b.textContent.trim()).join(" | "));
    const where = all("select").find((s) => all("option", s).some((o) => o.value === "other"));
    where.value = "other";
    where.dispatchEvent(new Event("change", { bubbles: true }));
    await settle();
    const address = await until(() => all("input[type=url]").find((i) => i.placeholder === "https://…" && box(i).h > 0), "the tip jar's address");
    out.tip = [];
    for (const value of ["https://ko-fi.com/acme", "https://tips.example/acme", "https://venmo.com/u/acme", "javascript:alert(1)", ""]) {
      await type(address, value);
      const said = linkFeedbackShown();
      out.tip.push(said.length ? { ...said[0], typed: value } : { typed: value, state: null });
    }
    await closeElement();
  }
  await openElement("ibbon");
  out.ribbon = linkFeedbackShown();
  out.words = all(".section-editor-footer").length ? document.body.textContent : "";
  out.oldNotes = ["only well-known", "just not clickable", "not clickable until"].filter((text) => out.words.includes(text));
  delete out.words;
  await closeElement();
  return out;
};

export const tools = {};
