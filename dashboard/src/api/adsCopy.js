// Suggested Search ad copy comes from stripe-link's own AI tier (POST /ai/generate, operation "ads_copy"),
// not from the Attention service, so it lives outside the Attention adapter. Like every /ai/generate caller
// it names the Stripe mode in the body, which is where that handler reads it.
import { apiRequest, getStripeMode } from "./client";

// Headlines, descriptions and keywords, written by stripe-link's AI tier (it holds the provider
// and the allowance) from the offer itself. Attention validates whatever the tenant edits and saves.
export function suggestAdsCopy({ offerId, pageId, view, place, objective, seller }) {
  return apiRequest("/ai/generate", {
    method: "POST",
    body: { operation: "ads_copy", offer_id: offerId, page_id: pageId, view, place, objective, seller, mode: getStripeMode() },
  });
}
