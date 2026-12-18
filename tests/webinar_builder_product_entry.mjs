// Bundled by tests/test_webinar_builder_registration_product.py: the products store as it ships, with the
// builder's logic beside it, so the registration product is built by the code the dashboard runs.
export { buildProductDocument } from "../dashboard/src/stores/products.js";
export { defaultProductForm, leadActions, productFormFromDocument } from "../dashboard/src/composables/productForm.js";
export * as builder from "../dashboard/src/composables/webinarBuilder.js";
