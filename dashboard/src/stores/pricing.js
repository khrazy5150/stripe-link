// Shared price-document builders for the authoring modals (products AND services).
// Both catalog entities own a canonical prices[] on the shared Price primitive, so the
// serialization + fee math lives here once. Services route to the "digital" fee class
// (matching the backend's fee_class_for), so pass productType "service".

import { apiRequest } from "../api/client";
import { usePlatformBillingStore } from "./platformBilling";
import { TIP_RULES } from "../config/tips";

export function priceLocalId(prefix = "price") {
  const alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
  const cryptoApi = globalThis.crypto;
  const bytes = cryptoApi?.getRandomValues ? cryptoApi.getRandomValues(new Uint8Array(11)) : null;
  const suffix = Array.from({ length: 11 }, (_, index) => alphabet[(bytes ? bytes[index] : Math.floor(Math.random() * 62)) % alphabet.length]).join("");
  return `${prefix}_${suffix}`;
}

export function cents(value) {
  return Math.max(0, Math.round(Number(value || 0) * 100));
}

// Fee rates per tier (2026-08-26 pricing pivot — mirror of backend DEFAULT_GLOBAL_BILLING_CONFIG):
// free (basic): physical 5% / service 6% / digital 7% / tip_jar 5%; premium (pro): 2% flat, tips 0%.
// Preview-only — the authoritative calc is server-side (PriceCalculationFunction reads the tenant's live
// tier_id itself). The tenant's tier comes from the billing summary via the platformBilling store.
const TIER_RATES = {
  basic: { physical: 0.05, service: 0.06, digital: 0.07, tip_jar: 0.05 },
  pro: { physical: 0.02, service: 0.02, digital: 0.02, tip_jar: 0 },
};

function tenantTier() {
  try {
    const tier = usePlatformBillingStore().current.tier_id;
    return TIER_RATES[tier] ? tier : "basic";
  } catch {
    return "basic"; // store not ready (e.g. unit context) — free-tier rates are the safe default
  }
}

export function platformFeeRate(productType, pricingModel) {
  const rates = TIER_RATES[tenantTier()];
  if (pricingModel === "customer_chooses") return rates.tip_jar;
  return rates[productType] ?? rates.digital;
}

// fee_handling -> the merchant's share of the fees (mirror of backend MERCHANT_FEE_SHARES).
export const MERCHANT_FEE_SHARES = { standard: 1, split: 0.5, net_guaranteed: 0 };

// Buyer-facing amount for any fee_handling: gross up by the buyer's share of the fees
// (standard = no gross-up, split = half, net_guaranteed = all). Preview/offline fallback only —
// the authoritative calc is the server's /prices/calculate.
export function grossedCustomerAmount(netAmount, platformRate, feeHandling) {
  const merchantShare = MERCHANT_FEE_SHARES[feeHandling] ?? 1;
  if (!netAmount || merchantShare >= 1) return netAmount || 0;
  const buyerShare = 1 - merchantShare;
  const variableRate = (0.029 + platformRate) * buyerShare;
  return Math.ceil((netAmount + buyerShare * 30) / (1 - variableRate));
}

export function netGuaranteedCustomerAmount(netAmount, platformRate) {
  return grossedCustomerAmount(netAmount, platformRate, "net_guaranteed");
}

export function feeBreakdown({ tenantKeyedAmount, unitAmount, platformRate, feeHandling }) {
  const stripeFee = Math.ceil(unitAmount * 0.029 + 30);
  if (feeHandling !== "net_guaranteed") {
    const platformFee = Math.ceil(unitAmount * platformRate);
    return {
      tenant_keyed_amount: tenantKeyedAmount,
      stripe_fee: stripeFee,
      platform_fee: platformFee,
      net_payout: Math.max(0, unitAmount - stripeFee - platformFee),
    };
  }
  const platformFee = Math.max(0, unitAmount - tenantKeyedAmount - stripeFee);
  return {
    tenant_keyed_amount: tenantKeyedAmount,
    stripe_fee: stripeFee,
    platform_fee: platformFee,
    net_payout: tenantKeyedAmount,
  };
}

function priceTenantKeyedAmount(priceForm, quantity) {
  if ((priceForm.pricing_model || "one_time") === "customer_chooses") {
    return (cents(priceForm.suggested_amount) || cents(priceForm.sales_price)) * quantity;
  }
  return cents(priceForm.sales_price) * quantity;
}

async function calculatePriceWithFallback({ tenantKeyedAmount, currency, productType, pricingModel, feeHandling, platformRate }) {
  try {
    const result = await apiRequest("/prices/calculate", {
      method: "POST",
      body: {
        tenant_keyed_amount: tenantKeyedAmount,
        currency: String(currency || "usd").toLowerCase(),
        product_type: productType,
        pricing_model: pricingModel,
        fee_handling: feeHandling,
        tenant_plan: tenantTier(),  // hint only — the server reads the tenant's live tier_id itself
        stripe_fee_type: "domestic_card",
      },
    });
    if (Number.isFinite(Number(result.unit_amount)) && result.breakdown) {
      return { unit_amount: Number(result.unit_amount), breakdown: result.breakdown };
    }
  } catch {
    // Keep the authoring modal usable offline; persisted saves still pass server validation.
  }
  const unitAmount = grossedCustomerAmount(tenantKeyedAmount, platformRate, feeHandling);
  return { unit_amount: unitAmount, breakdown: feeBreakdown({ tenantKeyedAmount, unitAmount, platformRate, feeHandling }) };
}

export async function buildPriceDocument(priceForm, productType, now) {
  const pricingModel = priceForm.pricing_model || "one_time";
  const feeHandling = priceForm.fee_handling || "standard";
  const quantity = Math.max(1, Math.round(Number(priceForm.quantity || 1)));
  const tenantKeyedAmount = priceTenantKeyedAmount(priceForm, quantity);
  const platformRate = platformFeeRate(productType, pricingModel);
  const calculation = await calculatePriceWithFallback({
    tenantKeyedAmount, currency: priceForm.currency, productType, pricingModel, feeHandling, platformRate,
  });
  const price = {
    price_id: priceForm.price_id || priceLocalId(),
    stripe_price_id: priceForm.stripe_price_id || null,
    currency: String(priceForm.currency || "usd").toLowerCase(),
    quantity,
    pricing_model: pricingModel,
    fee_handling: feeHandling,
    context: priceForm.context || "standard",
    tenant_keyed_amount: tenantKeyedAmount,
    fee_breakdown: calculation.breakdown,
    unit_amount: calculation.unit_amount,
    compare_at_unit_amount: cents(priceForm.regular_price) * quantity,
    created_at: priceForm.created_at || now,
    updated_at: now,
  };
  // POSTAGE, kept OUT of the fee calculation above on purpose. An order bump is ticked on Stripe's hosted
  // page after the session's shipping options are already fixed, so its parcel cost can only travel inside
  // its own price -- but it is still postage, and the platform takes no cut of postage
  // (domain/fees.FEE_APPLIES_TO_SHIPPING). Keyed separately so `tenant_keyed_amount` stays merchandise and
  // the sync adds the two at the last moment (domain/stripe_products.charged_unit_amount).
  //
  // Written only on an order_bump price, which is also what the document validator enforces: any other
  // price can be bought as an ordinary cart line, and an ordinary cart line is already inside the live
  // shipping quote, so folding postage in would charge it twice.
  const bumpPostage = cents(priceForm.shipping_surcharge);
  if (price.context === "order_bump" && bumpPostage > 0) price.shipping_surcharge = bumpPostage;
  // ONE PER ORDER, when the tenant unticks "Allow multiple quantities". Only `false` is written: absent means
  // a buyer may take several, so every existing bump keeps validating and the default needs no migration.
  if (price.context === "order_bump" && priceForm.allow_multiple === false) price.allow_multiple = false;
  if (pricingModel === "recurring" && priceForm.billing_interval) {
    // The NESTED shape Stripe takes and `build_price_params` reads. Writing it is the whole fix: a price
    // saved as "recurring" with nothing here synced to Stripe as a one-time price and charged once.
    price.recurring = {
      interval: priceForm.billing_interval,
      interval_count: Math.max(1, Math.round(Number(priceForm.interval_count || 1))),
    };
    if (priceForm.trial_enabled && Number(priceForm.trial_days) > 0) {
      // Written on the PRICE document but never sent to the Stripe Price: Stripe applies trials at the
      // subscription level, so checkout reads these again when it builds the session.
      price.trial_period_days = Math.round(Number(priceForm.trial_days));
      const trialPrice = cents(priceForm.trial_price);
      if (trialPrice > 0) price.trial_price = trialPrice;
    }
  }
  if (pricingModel === "customer_chooses") {
    // A TIP JAR. unit_amount is meaningless here -- the buyer picks -- so the document says how they pick
    // and nothing pretends there is a fixed price. Writing one is what made the half-imported version sell
    // at whatever sat in the Sales price field (plans/PAY_WHAT_YOU_WANT.md §1).
    delete price.unit_amount;
    delete price.compare_at_unit_amount;
    const presets = (priceForm.presets || [])
      .map((amount) => cents(amount))
      .filter((amount) => amount > 0);
    price.presets = [...new Set(presets)].sort((a, b) => a - b);
    // What the BUYER pays for each preset, priced by the same server calculation as every other amount and
    // stored beside them: the page renderer has no billing config to gross up with, and a tip jar's buttons
    // must say the number the card statement will say. presets[] stay the tenant's keyed amounts.
    price.preset_charges = await Promise.all(price.presets.map(async (keyed) => {
      const preset = await calculatePriceWithFallback({
        tenantKeyedAmount: keyed, currency: price.currency, productType, pricingModel, feeHandling, platformRate,
      });
      return preset.unit_amount;
    }));
    // The range is the PLATFORM's, so it is not read from the form -- there is no field for it, and the
    // server overwrites whatever arrives anyway (domain/tips.py). Written here so the document the builder
    // holds says the same thing the stored one will.
    price.min_amount = TIP_RULES.min_amount;
    price.max_amount = TIP_RULES.max_amount;
    price.allow_custom = priceForm.allow_custom !== false;
    if (priceForm.allow_recurring) {
      price.allow_recurring = true;
      // Only meaningful alongside a repeating tip: false makes the jar a membership. Written only when the
      // tenant turned it off, so an ordinary jar's document stays as small as it was.
      if (priceForm.allow_one_time === false) price.allow_one_time = false;
      price.recurring_interval = TIP_RULES.intervals.includes(priceForm.recurring_interval)
        ? priceForm.recurring_interval
        : "month";
    }
  }
  return price;
}

export function freeLeadPrice(priceId, now) {
  return {
    price_id: priceId, stripe_price_id: null, currency: "usd", quantity: 1,
    pricing_model: "one_time", fee_handling: "standard", context: "standard",
    tenant_keyed_amount: 0,
    fee_breakdown: { tenant_keyed_amount: 0, stripe_fee: 0, platform_fee: 0, net_payout: 0 },
    unit_amount: 0, compare_at_unit_amount: 0, created_at: now, updated_at: now,
  };
}
