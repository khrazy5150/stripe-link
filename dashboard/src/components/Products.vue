<template>
  <section class="page">
    <header class="page-header">
      <div>
        <h1>Products</h1>
        <p>Manage your Stripe products and pricing</p>
      </div>
    </header>

    <section class="dashboard-card product-management-card">
      <header class="dashboard-card-header">
        <h2>Product Management</h2>
        <div class="button-row">
          <button class="secondary-action" type="button" :disabled="store.loading" @click="loadAll(true)">
            {{ store.loading ? "Loading..." : "Load Products" }}
          </button>
          <button class="primary-action" type="button" @click="openCreateModal">+ Create New Product</button>
        </div>
      </header>

      <div class="product-filter-bar">
        <label>
          Search
          <input v-model.trim="store.filters.search" type="search" placeholder="Name, tag, category, keyword..." @focus="loadAll()" />
        </label>
        <label>
          Product Type
          <select v-model="store.filters.productType" @focus="loadAll()">
            <option value="">All Types</option>
            <option value="physical">Physical</option>
            <option value="digital">Digital</option>
            <option value="service">Service</option>
          </select>
        </label>
        <label>
          Status
          <select v-model="store.filters.status" @focus="loadAll()">
            <option value="active">Active</option>
            <option value="archived">Archived</option>
            <option value="all">All</option>
          </select>
        </label>
        <div class="product-filter-actions">
          <button type="button" class="secondary-action" @click="store.resetFilters">Reset</button>
        </div>
      </div>

      <div v-if="store.error" class="keys-status-banner error">{{ store.error }}</div>
      <div v-else class="keys-status-banner">{{ statusMessage }}</div>

      <div v-if="!store.filteredProducts.length" class="product-empty-state">
        {{ store.loading ? "Loading products..." : store.loaded ? "No products match the current filters." : "Click Load Products to see products." }}
      </div>

      <div v-else class="product-card-list">
        <ListCard
          v-for="product in store.filteredProducts"
          :key="product.product_id"
          :image="product.images?.[0] || ''"
          :icon-color-key="product.product_id"
          :title="product.name || 'Untitled Product'"
          :description="product.description"
          :status-label="product.__service ? 'Service' : (lifecycleStatus(product) === 'archived' ? 'Archived' : 'Active')"
          :status-tone="lifecycleStatus(product)"
          :archived="lifecycleStatus(product) === 'archived'"
        >
          <template #icon>
            <component v-if="product.lead_capture?.action" :is="leadIcon(product.lead_capture.action)" />
            <span v-else>{{ productInitial(product) }}</span>
          </template>
          <template #subtitle>
            <strong>{{ priceText(product) }}</strong>
            <span v-if="compareAtText(product)" class="product-card-compare">Regular {{ compareAtText(product) }}</span>
          </template>
          <template #actions>
            <!-- A service row is edited in the Services console, which is the tool built for it. Details and
                 Archive are product-shaped operations and are NOT offered here rather than offered and
                 silently ignored: a row that looks like the others and does nothing is worse than a row that
                 is plainly different. -->
            <button v-if="product.__service" type="button" class="secondary-action"
                    @click="editService(product)">Edit in Services →</button>
            <template v-else>
              <button type="button" class="secondary-action" @click="openEditModal(product)">Edit</button>
              <button v-if="canBuildWithAi(product)" type="button" class="secondary-action"
                      @click="aiForProduct = product">Build with AI</button>
              <button type="button" class="secondary-action" @click="selectedProduct = product">Details</button>
              <button type="button" class="secondary-action" :disabled="store.savingStatus" @click="confirmStatusChange(product)">
                {{ lifecycleStatus(product) === "archived" ? "Restore" : "Archive" }}
              </button>
            </template>
          </template>
          <template #footer>
            <div v-if="lifecycleStatus(product) === 'archived'" class="product-archived-label">Archived</div>
          </template>
        </ListCard>
      </div>
    </section>

    <div v-if="selectedProduct" class="modal-backdrop" @click.self="selectedProduct = null">
      <section class="modal-card product-details-modal" role="dialog" aria-modal="true" aria-labelledby="productDetailsTitle">
        <header class="modal-card-header">
          <h2 id="productDetailsTitle">Product Details</h2>
          <button type="button" class="modal-close" aria-label="Close product details" @click="selectedProduct = null">×</button>
        </header>
        <div class="product-details-body">
          <div class="product-details-summary">
            <div
              class="product-details-image"
              :class="{ placeholder: !selectedProduct.images?.[0], 'lead-icon-placeholder': !selectedProduct.images?.[0] && selectedProduct.lead_capture?.action }"
              :style="placeholderStyle(selectedProduct)"
            >
              <img v-if="selectedProduct.images?.[0]" :src="selectedProduct.images[0]" :alt="selectedProduct.name || 'Product image'" />
              <component v-else-if="selectedProduct.lead_capture?.action" :is="leadIcon(selectedProduct.lead_capture.action)" />
              <span v-else>{{ productInitial(selectedProduct) }}</span>
            </div>
            <div>
              <h3>{{ selectedProduct.name || "Untitled Product" }}</h3>
              <p>{{ selectedProduct.description || "No description provided." }}</p>
            </div>
          </div>
          <dl class="product-details-grid">
            <div><dt>Product ID</dt><dd>{{ selectedProduct.product_id }}</dd></div>
            <div><dt>Status</dt><dd>{{ lifecycleStatus(selectedProduct) === "archived" ? "Archived" : "Active" }}</dd></div>
            <div><dt>Type</dt><dd>{{ selectedProduct.product_type || "N/A" }}</dd></div>
            <div><dt>Category</dt><dd>{{ selectedProduct.product_category || "N/A" }}</dd></div>
            <div><dt>Default Price</dt><dd>{{ priceText(selectedProduct) }}</dd></div>
            <div><dt>Prices</dt><dd>{{ selectedProduct.prices?.length || 0 }}</dd></div>
          </dl>
          <div class="product-stripe-sync">
            <div class="product-stripe-sync-status">
              <span class="product-sync-label">Stripe</span>
              <span class="product-status" :class="syncBadgeClass(selectedProduct)">{{ syncBadgeText(selectedProduct) }}</span>
              <small v-if="selectedProduct.sync?.error" class="text-muted">{{ selectedProduct.sync.error }}</small>
              <small v-else-if="selectedProduct.stripe_product_id" class="text-muted font-mono">{{ selectedProduct.stripe_product_id }}</small>
            </div>
            <div class="button-row">
              <!-- Products auto-sync to Stripe on save (plans/SALES_FUNNELS.md P1.5). A manual sync button
                   appears whenever a payment product isn't successfully synced yet — pending (grandfathered,
                   created before auto-sync) or failed — so it never needs a dummy edit-and-save. -->
              <button
                v-if="selectedProduct.stripe_product_id" type="button" class="secondary-action"
                :disabled="syncing" @click="checkDrift(selectedProduct)"
              >Check drift</button>
              <button
                v-if="canSyncProduct(selectedProduct)" type="button" class="secondary-action"
                :disabled="syncing" @click="syncProduct(selectedProduct)"
              >{{ syncing ? "Syncing…" : (selectedProduct.sync?.status === 'failed' ? "Retry sync" : "Sync to Stripe") }}</button>
            </div>
          </div>
          <div v-if="selectedProduct.digital_asset" class="product-details-digital">
            <span class="product-sync-label">Download file</span>
            <span class="font-mono">{{ selectedProduct.digital_asset.filename }}</span>
          </div>
          <div class="product-details-tags">
            <span v-if="!selectedProduct.tags?.length" class="text-muted">No tags</span>
            <template v-else>
              <span v-for="tag in selectedProduct.tags" :key="tag" class="product-tag-pill">{{ tag }}</span>
            </template>
          </div>
          <details class="product-json-details">
            <summary>Raw JSON</summary>
            <pre>{{ JSON.stringify(selectedProduct, null, 2) }}</pre>
          </details>
        </div>
      </section>
    </div>

    <ConfirmDialog
      :open="!!pendingStatusProduct"
      :danger="pendingStatus === 'archived'"
      :title="pendingStatus === 'archived' ? 'Archive product?' : 'Restore product?'"
      :confirm-label="pendingStatus === 'archived' ? 'Archive' : 'Restore'"
      :busy="store.savingStatus"
      @cancel="pendingStatusProduct = null"
      @confirm="applyStatusChange"
    >
      {{ pendingStatus === "archived" ? "Archive" : "Restore" }} "{{ pendingStatusProduct?.name || "this product" }}"?
    </ConfirmDialog>

    <!-- Build with AI: the fork off this wizard, reached either when a product is first created or from
         its row later. It asks the two things nothing else can answer; everything about the product is read
         server-side (plans/AI_PAGE_BRIEF.md v2). -->
    <div v-if="aiForProduct" class="modal-backdrop" @click.self="closeAiPanel">
      <section class="modal-card product-create-modal" role="dialog" aria-modal="true"
               aria-labelledby="buildWithAiTitle">
        <header class="modal-card-header">
          <h2 id="buildWithAiTitle">Build a page with AI</h2>
          <button type="button" class="modal-close" aria-label="Close" @click="closeAiPanel">×</button>
        </header>
        <div class="modal-card-body">
          <BuildWithAi
            :product="aiForProduct"
            :mode="currentStripeMode"
            @open="openGeneratedPage"
            @done="closeAiPanel"
            @cancel="closeAiPanel"
          />
        </div>
      </section>
    </div>

    <div v-if="showCreateModal" class="modal-backdrop" @click.self="closeCreateModal">
      <section class="modal-card product-create-modal" role="dialog" aria-modal="true" aria-labelledby="createProductTitle">
        <header class="modal-card-header">
          <h2 id="createProductTitle">{{ editingProduct ? "Edit Product" : "Create New Product" }}</h2>
          <button type="button" class="modal-close" aria-label="Close create product modal" @click="closeCreateModal">×</button>
        </header>

        <!-- ONE product form, in its own component so another screen can open the same wizard
             (plans/WEBINAR_SALES.md §8.3). CREATE goes through its wizard; EDIT gets its full form: a
             wizard is the wrong shape for changing something that already exists. Mounted per opening,
             which is what gives every opening a fresh form. -->
        <ProductWizard :product="editingProduct" @created="onProductCreated" @saved="closeCreateModal"
                       @service-created="closeCreateModal" @cancel="closeCreateModal" />
      </section>
    </div>
  </section>
</template>

<script setup>
import { computed, inject, onMounted, ref, watch } from "vue";
import { getStripeMode } from "../api/client";
import { defaultProductPrice, formatMoney, priceSummary, useProductsStore } from "../stores/products";
import { useServicesStore } from "../stores/services";
// The lead-action glyph is shared with the Offers selector, so the same product looks the same on both.
import { leadActionIcon as leadIcon } from "../utils/leadActionIcon";
import { lifecycleStatus } from "../composables/productForm";
import BuildWithAi from "./BuildWithAi.vue";
import { idColorStyle } from "../utils/iconColor";
import ConfirmDialog from "./shared/ConfirmDialog.vue";
import ProductWizard from "./products/ProductWizard.vue";
import ListCard from "./shared/ListCard.vue";

const store = useProductsStore();
const selectedProduct = ref(null);
const pendingStatusProduct = ref(null);
const pendingStatus = ref("archived");
// The FULL document of the product being edited, or null while creating.
const editingProduct = ref(null);
const showCreateModal = ref(false);

// Provided by the shell (App.vue). Absent in a test harness or a stray mount, hence the fallback.
const navigateTo = inject("navigateTo", null);
// Arriving from "+ Add package info" on the Orders screen: open that product's editor rather than a list
// to search through. Read once and cleared, so returning later does not reopen it.
const takeViewIntent = inject("takeViewIntent", null);

onMounted(async () => {
  const intent = takeViewIntent?.();
  if (!intent?.edit) return;
  if (!store.loaded) await store.load();
  const row = (store.products || []).find((product) => product.product_id === intent.edit);
  if (row) await openEditModal(row);
});

// Services appear in this list (stores/products.js filteredProducts adapts them), so this screen fetches
// them. Held on the products store rather than reached for inside the getter, which stays pure over state.
const servicesStore = useServicesStore();

watch(() => servicesStore.services, (rows) => store.setServices(rows), { immediate: true });
// Editing a service from the product list: the Services console opens with that service already up. The
// shell's navigateTo carries the payload, so the destination does not have to guess why it was opened.
// One call for both documents, since one list now shows both.
function loadAll(force = false) {
  if (force) store.load(); else store.ensureLoaded();
  if (force || (!servicesStore.loaded && !servicesStore.loading)) servicesStore.load();
}

function editService(row) {
  if (navigateTo) navigateTo("services", { edit: row.service_id });
}

const syncing = ref(false);

const statusMessage = computed(() => {
  if (!store.loaded) return store.message;
  return `${store.shownCount} of ${store.products.length} product${store.products.length === 1 ? "" : "s"} shown.`;
});

function priceText(product) {
  // priceSummary, not formatMoney: a tip jar has no unit_amount and would otherwise read "No price".
  return priceSummary(defaultProductPrice(product));
}

function compareAtText(product) {
  const price = defaultProductPrice(product);
  return price?.compare_at_unit_amount ? formatMoney(price.compare_at_unit_amount, price.currency) : "";
}

function productInitial(product) {
  return (product?.name || "P").slice(0, 1).toUpperCase();
}

function placeholderStyle(product) {
  return product?.lead_capture?.action ? idColorStyle(product.product_id || product.name || "") : {};
}

function openCreateModal() {
  editingProduct.value = null;
  showCreateModal.value = true;
}

async function openEditModal(row) {
  // The list holds index ROWS; the editor needs the whole document (refund policy, variants, identifiers,
  // per-price fee data the projection drops). One fetch, for the one product being opened.
  editingProduct.value = await store.fetchFull(row);
  showCreateModal.value = true;
}

function closeCreateModal() {
  showCreateModal.value = false;
  editingProduct.value = null;
}

function onProductCreated(saved) {
  closeCreateModal();
  // The fork: the product exists, so the only thing left to ask is what the AI may say about it. Offered
  // rather than forced, and only for something that is actually SOLD — a lead magnet or a tip jar has no
  // landing page of this shape (plans/AI_PAGE_BRIEF.md v2 §4).
  if (canBuildWithAi(saved)) aiForProduct.value = saved;
}

const aiForProduct = ref(null);
// The tenant's active Stripe mode, so a page generated in sandbox lands in the sandbox partition rather
// than beside live data.
const currentStripeMode = computed(() => getStripeMode());

function closeAiPanel() {
  aiForProduct.value = null;
}

function openGeneratedPage(page) {
  // The generated page is a DRAFT, so the useful next stop is the builder rather than a preview. Reload
  // first: the product now carries the ai_context the step just saved, and a stale row would prefill the
  // panel with the old answers next time.
  aiForProduct.value = null;
  loadAll(true);
  if (page?.page_id && navigateTo) navigateTo("landingPages", { pageId: page.page_id });
}

// A page is generated around a price and a thing being sold. Services are their own document with their own
// wizard and a booking CTA, so v1 of the fork is products only.
function canBuildWithAi(product) {
  if (!product || product.__service) return false;
  if (product.product_type === "service") return false;
  return product.product_intent !== "lead_gen" && product.product_intent !== "tip_jar";
}

function canSyncProduct(product) {
  // Payment products push to Stripe; lead-gen (non-canonical) products never sync. Offer a manual sync whenever
  // the product isn't successfully synced yet — this covers grandfathered products stuck in "pending" (created
  // before auto-sync existed) as well as "failed" retries, so neither needs a dummy edit-and-save.
  if (product?.product_intent === "lead_gen" || product?.canonical === false) return false;
  return product?.sync?.status !== "success";
}

async function syncProduct(product) {
  syncing.value = true;
  try {
    const body = await store.syncToStripe(product);
    if (body?.product) selectedProduct.value = body.product;
  } catch {
    /* store surfaces the error banner */
  } finally {
    syncing.value = false;
  }
}

async function checkDrift(product) {
  syncing.value = true;
  try {
    const body = await store.checkDrift(product);
    if (body?.product) selectedProduct.value = body.product;
  } catch {
    /* store surfaces the error banner */
  } finally {
    syncing.value = false;
  }
}

function syncBadgeText(product) {
  if (product?.sync?.status === "drift") return "Drift";
  if (product?.sync?.status === "failed") return "Sync failed";
  if (product?.sync?.status === "success" || product?.stripe_product_id) return "Synced";
  return "Not synced";
}

function syncBadgeClass(product) {
  if (product?.sync?.status === "drift") return "warning";
  if (product?.sync?.status === "failed") return "archived";
  if (product?.sync?.status === "success" || product?.stripe_product_id) return "active";
  return "inactive";
}

function confirmStatusChange(product) {
  pendingStatusProduct.value = product;
  pendingStatus.value = lifecycleStatus(product) === "archived" ? "active" : "archived";
}

async function applyStatusChange() {
  if (!pendingStatusProduct.value) return;
  await store.setStatus(pendingStatusProduct.value, pendingStatus.value);
  pendingStatusProduct.value = null;
}
</script>
