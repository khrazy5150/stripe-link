// The product FORM's shape, shared by the create wizard and the full edit form
// (components/products/ProductWizard.vue), the Products list, and any caller that creates a product
// without showing the wizard. Pure: no store instance, no network. `store.createProduct(form)` takes
// exactly what `defaultProductForm()` returns.
import { normalizeTag, unitCostToInput } from "../stores/products";
import { defaultPriceForm, priceFormFromDocument } from "../utils/priceForm";
import { defaultColorVariant, defaultSizeVariant } from "../utils/productVariants";

export const leadActions = [
  { action: "capture_email", label: "Capture email", description: "Collect the visitor's email address.", tone: "blue" },
  { action: "capture_phone", label: "Capture phone", description: "Collect the visitor's phone number.", tone: "green" },
  { action: "capture_email_phone", label: "Capture email + phone", description: "Collect both primary contact channels.", tone: "purple" },
  { action: "call_number", label: "Call a number", description: "Prompt the visitor to call directly.", tone: "amber" },
  { action: "external_url", label: "Go to URL", description: "Send the visitor to an external page.", tone: "red" },
  { action: "social_redirect", label: "Social page", description: "Direct the visitor to a social profile.", tone: "pink" },
  { action: "register_event", label: "Register for an event", description: "Save the visitor a seat at a live session.", tone: "teal" },
  // Captures nothing, like "Go to URL" and "Social page" above it: this list is in practice "what does
  // this non-transacting page do" (plans/ROUNDUP_PAGES.md §2a).
  { action: "roundup", label: "Roundup", description: "List your own landing pages under a headline that counts itself.", tone: "indigo" },
];

// `event_id` is in the default shape so the field exists before anything is chosen — a v-model binding
// onto an absent key works, but every reader then has to cope with `undefined`.
export const defaultLeadAction = { ...leadActions[0], target: "", platform: "other", event_id: "" };

export function isRefundOverride(policy) {
  return (policy || {}).source === "product_override";
}

export function lifecycleStatus(product) {
  return product?.status === "archived" || product?.active === false ? "archived" : "active";
}

export function defaultProductForm() {
  return {
    product_id: "",
    stripe_product_id: null,
    stripe_mode: "",
    status: "active",
    created_at: null,
    name: "",
    description: "",
    selling_point: "",
    product_type: "physical",
    product_category: "",
    sku: "",
    unit_cost: "",
    condition: "new",
    brand: "",
    mpn: "",
    gtin: "",
    canonical: "false",
    product_intent: "transaction",
    tags: [],
    prices: [defaultPriceForm()],
    default_price_index: 0,
    // No policy literals here. These were "30_days"/"unused"/"30-day money-back" and the full sentence,
    // which is how a browser file came to be the author of every product's refund promise
    // (plans/REFUND_POLICY.md). Blank means "the tenant's default applies", resolved on the SERVER; the
    // override pickers seed themselves from that default when the tenant switches to one.
    refund_source: "tenant_default",
    refund_window: "",
    refund_condition: "",
    refund_return_method: "",
    refund_return_shipping: "",
    refund_restocking_fee: "",
    refund_original_shipping: "unstated",
    refund_processing_days: "",
    refund_resolution: "refund_only",
    refund_full_policy: "",
    images: "",
    uploaded_images: [],
    image_assets: {},
    image_crops: {},
    image_dims: {},
    digital_asset: null,
    size_enabled: false,
    color_enabled: false,
    sizes: [],
    colors: [],
    // NO DEFAULT, for the box either. 10x8x4 @ 1 lb has been pre-filled here since the legacy app, and
    // the reasoning below -- a guessed size picks a box for contents nobody measured -- applies to the
    // BOX just as much: the same four numbers were sitting on a paint set, a shaker bottle and whey
    // protein in real data, and until 2026-10-01 they were rated and charged for (P0a). A prefilled
    // number a tenant did not type reads as a measurement they made.
    length_in: null,
    width_in: null,
    height_in: null,
    weight_lb: null,
    // No default: 10x8x4 is a reasonable guess at a BOX and a meaningless guess at a product's own size,
    // and a guessed item size would pick a box for contents nobody measured.
    item_length_in: null,
    item_width_in: null,
    item_height_in: null,
    item_weight_lb: null,
    // Both default OFF. Rigid is the safe assumption — a jar mis-flagged as soft is refused at the
    // counter after the label is paid for — and a declared box that is not opted into must not swallow
    // the rest of the order.
    compressible: false,
    ships_alone: false,
    shipping_management: "platform",
    lead_capture: { ...defaultLeadAction },
  };
}

export function productFormFromDocument(product) {
  const base = defaultProductForm();
  const productType = product.product_type || "physical";
  const prices = Array.isArray(product.prices) && product.prices.length
    ? product.prices.map((price) => priceFormFromDocument(price))
    : [defaultPriceForm()];
  const defaultPriceIndex = Math.max(0, prices.findIndex((price) => price.price_id === product.default_price_id));
  const refundPolicy = product.refund_policy || {};
  const fulfillment = product.fulfillment || {};
  const dimensions = fulfillment.dimensions || {};
  const itemDimensions = fulfillment.item_dimensions || {};
  const images = Array.isArray(product.images) ? product.images : [];
  const variants = product.variants || {};
  const leadCapture = leadActionFromDocument(product.lead_capture);
  return {
    ...base,
    product_id: product.product_id || "",
    stripe_product_id: product.stripe_product_id || null,
    stripe_mode: product.stripe_mode || "",
    status: lifecycleStatus(product),
    created_at: product.created_at || null,
    name: product.name || "",
    description: product.description || "",
    selling_point: product.selling_point || "",
    product_type: productType,
    product_category: product.product_category || "",
    sku: product.sku || "",
    // Dollars as a STRING, so a product with no recorded cost loads as blank rather than
    // as "0" -- which would silently promote "unknown" to "free" on the next save.
    unit_cost: unitCostToInput(product.unit_cost),
    condition: product.condition || "new",
    brand: product.brand || "",
    mpn: product.mpn || "",
    gtin: product.gtin || "",
    canonical: product.canonical ? "true" : "false",
    product_intent: product.lead_capture ? "lead_gen" : product.product_intent || "transaction",
    tags: customTagsFromProduct(product),
    prices,
    default_price_index: defaultPriceIndex >= 0 ? defaultPriceIndex : 0,
    // Only a DELIBERATE override counts as one. 29 live products carry a policy stamped
    // `user_preference_default` by the old literal, and showing those as overrides would freeze it: the
    // product would keep promising 30 days whatever the tenant later set (plans/REFUND_POLICY.md).
    refund_source: refundPolicy.source === "product_override" ? "product_override" : "tenant_default",
    refund_window: isRefundOverride(refundPolicy) ? refundPolicy.refund_window || "" : "",
    refund_condition: isRefundOverride(refundPolicy) ? refundPolicy.condition || "" : "",
    refund_return_method: isRefundOverride(refundPolicy) ? refundPolicy.return_method || "" : "",
    refund_return_shipping: isRefundOverride(refundPolicy) ? refundPolicy.return_shipping || "" : "",
    // Absent unless the tenant set them, so they hydrate as blank rather than from the default -- a
    // restocking fee nobody chose must not appear in the box of a product being edited for some other
    // reason, which is how the old literal spread in the first place.
    refund_restocking_fee: isRefundOverride(refundPolicy) && refundPolicy.restocking_fee_percent
      ? String(refundPolicy.restocking_fee_percent) : "",
    refund_original_shipping: (isRefundOverride(refundPolicy) && refundPolicy.original_shipping) || "unstated",
    refund_resolution: (isRefundOverride(refundPolicy) && refundPolicy.resolution) || "refund_only",
    refund_processing_days: isRefundOverride(refundPolicy) && refundPolicy.refund_processing_days
      ? String(refundPolicy.refund_processing_days) : "",
    refund_full_policy: isRefundOverride(refundPolicy) ? refundPolicy.full_policy || "" : "",
    uploaded_images: images,
    images: "",
    image_dims: { ...(product.image_dims || {}) },
    digital_asset: product.digital_asset || null,
    size_enabled: Boolean(variants.size_enabled || variants.sizes?.length),
    color_enabled: Boolean(variants.color_enabled || variants.colors?.length),
    sizes: variantSizesFromDocument(variants.sizes),
    colors: variantColorsFromDocument(variants.colors),
    length_in: dimensions.length_in ?? base.length_in,
    width_in: dimensions.width_in ?? base.width_in,
    height_in: dimensions.height_in ?? base.height_in,
    weight_lb: fulfillment.weight_lb ?? base.weight_lb,
    // Left blank when the product has none, NOT defaulted: an empty field reads as "not measured", and
    // a number there would claim a size nobody entered.
    item_length_in: itemDimensions.length_in ?? null,
    item_width_in: itemDimensions.width_in ?? null,
    item_height_in: itemDimensions.height_in ?? null,
    item_weight_lb: itemDimensions.weight_lb ?? null,
    compressible: Boolean(fulfillment.compressible),
    ships_alone: Boolean(fulfillment.ships_alone),
    // Absent on every product saved before the choice existed, and absent means Junior Bay ships it.
    shipping_management: fulfillment.shipping_management === "external" ? "external" : "platform",
    lead_capture: leadCapture,
  };
}

function variantSizesFromDocument(values = []) {
  return values.map((value) => {
    if (typeof value === "string") return { ...defaultSizeVariant(), label: value, description: "" };
    return {
      ...defaultSizeVariant(),
      label: value?.label || "",
      description: value?.description || "",
    };
  });
}

function variantColorsFromDocument(values = []) {
  return values.map((value) => {
    if (typeof value === "string") return { ...defaultColorVariant(), label: value, hex_color: "#000000", description: "" };
    return {
      ...defaultColorVariant(),
      label: value?.label || "",
      hex_color: value?.hex_color || "#000000",
      description: value?.description || "",
    };
  });
}

function leadActionFromDocument(leadCapture) {
  if (!leadCapture) return { ...defaultLeadAction };
  const definition = leadActions.find((action) => action.action === leadCapture.action) || leadActions[0];
  const target = leadCapture.target || {};
  return {
    ...definition,
    title: leadCapture.title || definition.label,
    description: leadCapture.description || definition.description,
    target: target.value || target.form_id || "",
    platform: target.platform || "other",
  };
}

function customTagsFromProduct(product) {
  const autoTags = new Set([
    normalizeTag(product.name),
    ...normalizeTag(product.name).split(" ").filter((part) => part.length > 2),
    product.product_category === "other" ? "" : normalizeTag(product.product_category),
  ].filter(Boolean));
  return (product.tags || []).map(normalizeTag).filter((tag) => tag && !autoTags.has(tag));
}

// Which actions need ONE destination typed here. A Social Page is deliberately absent: its links live on the
// page as cards, so asking for a profile URL here would be asking which of them is the real one
// (plans/LEAD_GEN_PAGES.md §8). Also the form's required-field check, so removing it from this map is what
// lets a Social Page save with nothing typed.
export function leadTargetLabelFor(action) {
  if (action === "call_number") return "Phone number";
  if (action === "external_url") return "Destination URL";
  return "";
}

// By ACTION rather than off the draft, because the full edit form asks for the same destination without a
// draft in play. The phone case is absent: PhoneInput supplies its own per-country placeholder.
export function leadTargetPlaceholderFor(action) {
  if (action === "external_url") return "https://example.com";
  if (action === "social_redirect") return "https://instagram.com/example";
  return "";
}
