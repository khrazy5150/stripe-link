// WHAT A PRODUCT DOES IN AN OFFER, as the Offers screen's editor asks it.
//
// An offer says which products take part; what each one DOES is read from its prices
// (plans/OFFER_MODEL_REDESIGN.md §6, src/stripe_link/domain/funnels.py). The roles:
//
//   landing            a price in a display context (standard, sale, flash sale): a card on the page
//   order_bump         an order_bump price, on an offer that sells
//   upsell             an upsell price, on an offer that sells
//   downsell           a downsell price beside the SAME product's upsell, which it rides
//   after_registering  the one paid product of a registration offer (offerCompatibility.js
//                      `isRegistrationAddOn`): shown once somebody has registered and at no other time,
//                      so it is NOT a landing item even when it also has a standard price
//
// The warning under the selected items ("will not appear anywhere in this offer") is asked HERE, of the
// roles, and not of a list of price contexts of its own. It used to be: landing, bump or upsell, written
// before After registering existed, so a product whose only price was After registering was warned about
// on the very offer that placed it (author's acceptance, 2026-12-25, plans/WEBINAR_SALES.md §26.133).
//
// It lives here and not in Offers.vue for the reason offerCompatibility.js gives: nothing inside a
// component's <script setup> can be imported by a test.
//
// Pure: no store, no API call. `offer` is two facts the editor already holds:
//   registration  the selection holds a lead-generation product (Offers.vue `isRegistrationOffer`)
//   sells         the offer is saved as a transaction, the only kind a funnel is written for
//                 (Offers.vue `effectiveProductIntent`)

import { AFTER_REGISTERING, isRegistrationAddOn } from "./offerCompatibility.js";

// THIS LIST IS A DENYLIST in `landingPrices` (everything NOT in it is a landing price), so a context
// missing here becomes a buyable card on the landing page. That is how the post-registration add-on would
// have appeared as a landing price, the offer showing up before the registration it is meant to follow.
// Same shape as the server's pricing._LISTICLE_EXCLUDED_CONTEXTS, which had to be told about the same
// context.
export const FUNNEL_CONTEXTS = ["order_bump", "upsell", "downsell", AFTER_REGISTERING];

// Said above the selected items. The words are here, not in the template, so they can be tested.
export const SELECT_ITEMS_HELP = "Pick every product in this offer: landing items plus any order-bump, upsell or "
  + "downsell products. A free registration can also include one paid product with an After registering "
  + "price, which is offered once someone has registered. Each product's role is inferred from its pricing "
  + "context (set in Products), so there's nothing more to configure here.";

export const LANDING = "landing";
export const ORDER_BUMP = "order_bump";
export const UPSELL = "upsell";
export const DOWNSELL = "downsell";
export const AFTER_REGISTERING_ROLE = "after_registering";

export function productPrices(product) {
  return (Array.isArray(product?.prices) ? product.prices : []).filter((price) => price && price.price_id);
}

// Only the FIRST price in a context is used per product.
export function contextPrice(product, context) {
  return (product?.prices || []).find((price) => (price.context || "standard") === context) || null;
}

// Landing prices are the non-funnel (display) contexts: what a product can be sold for on the landing page.
export function landingPrices(product) {
  return productPrices(product).filter((price) => !FUNNEL_CONTEXTS.includes(price.context || "standard"));
}

// Every role `product` has in this offer, in the order a buyer would meet them. Empty when it has none.
export function rolesInOffer(product, { registration = false, sells = true } = {}) {
  const roles = [];
  if (registration && isRegistrationAddOn(product)) {
    roles.push(AFTER_REGISTERING_ROLE);
  } else if (landingPrices(product).length) {
    roles.push(LANDING);
  }
  if (sells) {
    if (contextPrice(product, "order_bump")) roles.push(ORDER_BUMP);
    if (contextPrice(product, "upsell")) {
      roles.push(UPSELL);
      if (contextPrice(product, "downsell")) roles.push(DOWNSELL);
    }
  }
  return roles;
}

// Why a selected product will appear nowhere in the saved offer, in the tenant's terms, or "" when it has
// a role. The sentence is completed by the template: "<name> will not appear anywhere in this offer — it …".
export function unplacedReason(product, offer = {}) {
  const { registration = false, sells = true } = offer;
  if (rolesInOffer(product, { registration, sells }).length) return "";
  if (!sells && (contextPrice(product, "order_bump") || contextPrice(product, "upsell"))) {
    return "is priced only as a bump or upsell, and this offer captures leads rather than selling";
  }
  if (!productPrices(product).length) return "has no prices yet";
  if (contextPrice(product, AFTER_REGISTERING) && !registration) {
    return "is priced only for after registering, and this offer has no free registration for it to follow";
  }
  if (contextPrice(product, "downsell")) {
    return "is priced only as a downsell, which is offered only when the same product's own upsell is declined";
  }
  return "has no landing, bump or upsell price";
}
