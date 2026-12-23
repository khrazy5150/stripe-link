// WHAT MAY SHARE AN OFFER, as the Offers screen's item picker asks it.
//
//   - a service must have a price to be sold. One with no price at all cannot be chosen. A service whose
//     price is zero HAS a price: free is a decision the tenant made, missing is a setup step not done.
//   - items of one kind, all transaction or all lead generation (a service is a transaction item); or
//   - the one allowed mixture: a registration plus ONE paid product that carries an "After registering"
//     price. One, because one is all that is ever shown (plans/WEBINAR_SALES.md P1): a second would be
//     chosen, saved by nobody and shown to nobody.
//
// The same rule is the server's (src/stripe_link/domain/offer_compatibility.py), which is the one that
// decides what is stored. Both are run against ONE list of cases, tests/fixtures/offer_compatibility_cases.json,
// so the picker cannot offer what the API refuses or refuse what it takes.
//
// It lives here and not in Offers.vue so that list can be run against it: nothing inside a component's
// <script setup> can be imported by a test. Offers.vue still owns everything about the picker: which items
// are listed, the draft, the search, Apply. This file knows nothing about any of that, and the picker
// dialog (shared/PickerDialog.vue) knows nothing about this.
//
// Pure: no store, no API call. `item` is a product, or a service shaped as one (Offers.vue
// `serviceSelectorCard`).

export const AFTER_REGISTERING = "post_registration";

// The reasons a selection is refused. The same strings the server's `selection_problem` returns.
export const UNPRICED_SERVICE = "unpriced_service";
export const MIXED_KINDS = "mixed_kinds";
export const SECOND_AFTER_REGISTERING = "second_after_registering";

// What the tenant is told, on the card that cannot be chosen and when Apply or Save refuses. The words are
// here, not in a template, so they can be tested.
export const SELECTION_MESSAGES = {
  [UNPRICED_SERVICE]: "This service has no price, so it cannot be sold. Add a price to it in Services first. "
    + "A free service needs a price of zero.",
  [MIXED_KINDS]: "An offer cannot mix transaction items with lead generation items. A registration offer can "
    + "include a paid product only when that product has an After registering price.",
  [SECOND_AFTER_REGISTERING]: "A registration offer can have only one After registering product. "
    + "Take one out before adding another.",
};

// The short form, for the card itself (its tooltip and what a screen reader is told).
export const CARD_REASONS = {
  [UNPRICED_SERVICE]: "No price set. Add a price to this service in Services first",
  [MIXED_KINDS]: "Cannot be combined with the items already selected",
  [SECOND_AFTER_REGISTERING]: "A registration offer can have only one After registering product",
};

// Said on Save, of a service that is on the offer and cannot be sold as it stands. Never left out in
// silence: the offer is not saved until the tenant has priced it or taken it off.
export function serviceWithoutPriceMessage(name, { hasPrices }) {
  const service = name || "A selected service";
  return hasPrices
    ? `Choose a price for ${service}, or remove it from the offer.`
    : `${service} has no price, so it cannot be sold. Add a price to it in Services, or remove it from the offer. `
      + "A free service needs a price of zero.";
}

// A product written before products had a kind is a paid product, here as on the server.
export function productIntentFor(item) {
  return item?.product_intent || "transaction";
}

function isService(item) {
  return Boolean(item?.__service || item?.service_id);
}

function pricesOf(item) {
  return (Array.isArray(item?.prices) ? item.prices : []).filter((price) => price && price.price_id);
}

// A service with nothing to charge by. NOT a free service: zero is an amount, and a price that carries it
// is a price.
export function isUnpricedService(item) {
  return isService(item) && pricesOf(item).length === 0;
}

// THE ONE PAID THING ON A REGISTRATION OFFER (plans/WEBINAR_SALES.md P1): a paid product carrying an
// "After registering" price. It is shown once somebody has registered and at no other time, so it is not a
// landing item and does not decide what kind of offer this is.
export function isRegistrationAddOn(item) {
  return productIntentFor(item) === "transaction" && !isService(item)
    && pricesOf(item).some((price) => (price.context || "standard") === AFTER_REGISTERING);
}

// Why these items may not share an offer, or "" when they may. Asked of the whole selection, on Apply and
// on Save.
export function selectionProblem(items) {
  if (items.some(isUnpricedService)) return UNPRICED_SERVICE;
  return combinationProblem(items);
}

function combinationProblem(items) {
  if (new Set(items.map(productIntentFor)).size <= 1) return "";
  if (!items.every((item) => productIntentFor(item) === "lead_gen" || isRegistrationAddOn(item))) return MIXED_KINDS;
  return items.filter(isRegistrationAddOn).length > 1 ? SECOND_AFTER_REGISTERING : "";
}

// Why THIS item may not join what is already chosen, or "". Asked when a card is drawn and when it is
// clicked. An unpriced service is refused for itself; anything else for what it would make of the
// selection. Whether something ALREADY chosen has a price is not asked here, so one unpriced service on
// the offer does not make every other card say so; Apply and Save ask that.
export function joinProblem(selected, candidate) {
  if (isUnpricedService(candidate)) return UNPRICED_SERVICE;
  return combinationProblem([...selected, candidate]);
}

export function selectionIsCompatible(items) {
  return selectionProblem(items) === "";
}
