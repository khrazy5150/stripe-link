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

export const tools = {};
