// WHAT MAY SHARE AN OFFER, as the Offers screen's item picker asks it.
//
//   - items of one kind, all transaction or all lead generation (a service is a transaction item); or
//   - the one allowed mixture: a registration plus paid products that carry an "After registering" price.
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

// A product written before products had a kind is a paid product, here as on the server.
export function productIntentFor(item) {
  return item?.product_intent || "transaction";
}

// THE ONE PAID THING ON A REGISTRATION OFFER (plans/WEBINAR_SALES.md P1): a paid product carrying an
// "After registering" price. It is shown once somebody has registered and at no other time, so it is not a
// landing item and does not decide what kind of offer this is.
export function isRegistrationAddOn(item) {
  return productIntentFor(item) === "transaction"
    && (Array.isArray(item?.prices) ? item.prices : []).some((price) => (price?.context || "standard") === AFTER_REGISTERING);
}

// One rule, asked when a card is drawn (may this one join?), when it is clicked, and again on Apply.
export function selectionIsCompatible(items) {
  if (new Set(items.map(productIntentFor)).size <= 1) return true;
  return items.every((item) => productIntentFor(item) === "lead_gen" || isRegistrationAddOn(item));
}
