<template>
  <div class="drawer-backdrop" @click.self="$emit('close')">
    <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="orderDrawerTitle">
      <header class="drawer-header">
        <h2 id="orderDrawerTitle">{{ shipment ? "Shipment detail" : "Order detail" }}</h2>
        <button type="button" class="modal-close" aria-label="Close" @click="$emit('close')">×</button>
      </header>

      <!-- The carrier banner, when there is a parcel. Tracking number first: it is what a tenant opens
           this panel to copy. -->
      <div v-if="shipment && !portions.length" class="drawer-banner">
        <div>
          <div class="drawer-carrier">{{ shipmentName(order, shipment) || "Shipment" }}</div>
          <a v-if="shipment.tracking_url && shipment.tracking_number" class="drawer-tracking font-mono"
             :href="shipment.tracking_url" target="_blank" rel="noopener">{{ shipment.tracking_number }}</a>
          <span v-else-if="shipment.tracking_number" class="drawer-tracking font-mono">{{ shipment.tracking_number }}</span>
          <span v-else class="orders-secondary">No tracking number</span>
        </div>
        <button v-if="shipment.tracking_number" type="button" class="secondary-action"
                @click="$emit('copy', shipment.tracking_number)">Copy</button>
      </div>

      <!-- Two parts, two shipments: neither one is "the" carrier, so the banner names the order's state
           and each part answers for itself below. -->
      <div v-else-if="portions.length" class="drawer-banner drawer-banner-muted">
        <div>
          <div class="drawer-carrier">{{ order.delivery?.label || "Shipments" }}</div>
          <p class="orders-secondary">This order ships in two parts. Each is listed below.</p>
        </div>
      </div>

      <!-- Not every order is a parcel, and saying so plainly beats an empty shipment panel. -->
      <div v-else class="drawer-banner drawer-banner-muted">
        <div>
          <div class="drawer-carrier">{{ noShipmentTitle }}</div>
          <p class="orders-secondary">{{ notShippableReason }}</p>
        </div>
      </div>

      <div class="drawer-body">
        <div v-if="portions.length" class="drawer-shipments">
          <h3 class="details-subheading">Shipments</h3>
          <div v-for="portion in portions" :key="portion.key" class="drawer-portion">
            <div class="drawer-portion-head">
              <strong>{{ portion.title }}</strong>
              <span class="product-status" :class="portion.badge">{{ portion.state }}</span>
            </div>
            <div v-if="portion.items" class="orders-secondary">{{ portion.items }}</div>
            <template v-if="portion.shipment">
              <div class="drawer-portion-how">
                <span>{{ portion.shipment.name || "Marked shipped" }}</span>
                <a v-if="portion.shipment.tracking_url && portion.shipment.tracking_number" class="font-mono"
                   :href="portion.shipment.tracking_url" target="_blank" rel="noopener">
                  {{ portion.shipment.tracking_number }}
                </a>
                <span v-else-if="portion.shipment.tracking_number" class="font-mono">
                  {{ portion.shipment.tracking_number }}
                </span>
                <span v-else class="orders-secondary">No tracking number</span>
                <button v-if="portion.shipment.tracking_number" type="button" class="link-action"
                        @click="$emit('copy', portion.shipment.tracking_number)">Copy</button>
              </div>
              <div v-if="portion.shipment.delivery?.note" class="orders-secondary">
                {{ portion.shipment.delivery.note }}
              </div>
              <div class="orders-secondary">
                <template v-if="portion.shipment.shipped_at">Shipped {{ formatDate(portion.shipment.shipped_at) }}</template>
                <template v-if="portion.shipment.cost?.amount">
                  · Label {{ formatMoney(portion.shipment.cost.amount, portion.shipment.cost.currency) }}
                </template>
              </div>
              <a v-if="portion.shipment.label_url" class="link-action" :href="portion.shipment.label_url"
                 target="_blank" rel="noopener">Download label</a>
            </template>
          </div>
          <p v-if="order.fulfilment?.status === 'partially_shipped'" class="orders-secondary">
            {{ (order.fulfilment?.reasons || []).join(" ") }}
          </p>
          <!-- Anything recorded that is not how a part went: an earlier attempt, a return. -->
          <template v-if="otherShipments.length">
            <h3 class="details-subheading">Other shipment records</h3>
            <ul class="orders-buy-list">
              <li v-for="row in otherShipments" :key="row.id">
                <strong>{{ row.covers }}</strong> — {{ row.how }}
                <a v-if="row.tracking_url && row.tracking_number" class="font-mono" :href="row.tracking_url"
                   target="_blank" rel="noopener">{{ row.tracking_number }}</a>
                <span v-else-if="row.tracking_number" class="font-mono">{{ row.tracking_number }}</span>
              </li>
            </ul>
          </template>
        </div>
        <div v-else-if="allShipments.length > 1 || order.fulfilment?.status === 'partially_shipped'"
             class="drawer-shipments">
          <h3 class="details-subheading">Shipments</h3>
          <ul class="orders-buy-list">
            <li v-for="row in allShipments" :key="row.id">
              <strong>{{ row.covers }}</strong> — {{ row.how }}
              <a v-if="row.tracking_url && row.tracking_number" class="font-mono" :href="row.tracking_url"
                 target="_blank" rel="noopener">{{ row.tracking_number }}</a>
              <span v-else-if="row.tracking_number" class="font-mono">{{ row.tracking_number }}</span>
              <span v-if="row.items" class="orders-secondary"> · {{ row.items }}</span>
            </li>
          </ul>
          <p v-if="order.fulfilment?.status === 'partially_shipped'" class="orders-secondary">
            {{ (order.fulfilment?.reasons || []).join(" ") }}
          </p>
        </div>
        <dl class="drawer-grid">
          <div><dt>Customer</dt><dd>
            {{ order.customer?.name || "—" }}
            <div v-if="order.customer?.email" class="orders-secondary">{{ order.customer.email }}</div>
          </dd></div>
          <div v-if="address"><dt>Ship to</dt><dd>
            <div v-if="address.street1">{{ address.street1 }}</div>
            <div v-if="address.street2">{{ address.street2 }}</div>
            <div>{{ [address.city, address.state].filter(Boolean).join(", ") }} {{ address.postal_code }}</div>
            <div>{{ address.country }}</div>
          </dd></div>
          <div v-if="shipment && !portions.length"><dt>Tracking status</dt><dd>{{ trackStatus }}</dd></div>
          <div><dt>Order</dt><dd>
            <!-- The reference, and only the reference. The 72-character Stripe id is internal: it is not
                 actionable for a tenant, and it is what ran through the column beside this one. It is
                 still what gets copied, because that is the value anything else would ask for. -->
            <button type="button" class="drawer-order-ref font-mono"
                    title="Click to copy the order reference"
                    @click="$emit('copy', order.short_ref || order.order_id)">
              {{ order.short_ref || shortOrderRef(order.order_id) }}
            </button>
            <div class="orders-secondary">{{ formatDate(order.created_at) }}</div>
          </dd></div>
          <div v-if="!portions.length && (shipment?.shipped_at || shipment?.purchased_at)">
            <dt>Ship date</dt><dd>{{ formatDate(shipment.shipped_at || shipment.purchased_at) }}</dd>
          </div>
          <div><dt>Status</dt><dd>
            <span class="product-status" :class="statusBadgeClass(orderStatus(order))">
              {{ statusLabel(orderStatus(order)) }}
            </span>
          </dd></div>
        </dl>

        <!-- WHAT THE BUYER PAID FOR POSTAGE against what the label actually cost
             (plans/LIVE_SHIPPING_RATES.md phase 5). Informative, never obstructive: hosted Checkout
             prefills a shipping address but gives us no way to lock it, so a buyer quoted for one
             postcode can type another. The order ships either way; this is the explanation. -->
        <template v-if="variance">
          <h3 class="details-subheading">Shipping cost variance</h3>
          <dl class="drawer-facts">
            <div><dt>Quoted destination</dt><dd>{{ variance.quoted_postal_code || "—" }}</dd></div>
            <div><dt>Actual destination</dt><dd>{{ variance.actual_postal_code || "—" }}</dd></div>
            <div><dt>Customer shipping charge</dt><dd>{{ formatMoney(variance.quoted_amount, order.currency) }}</dd></div>
            <div><dt>Actual label cost</dt><dd>{{ formatMoney(variance.actual_amount, order.currency) }}</dd></div>
            <div><dt>Cost variance</dt><dd>
              <strong>{{ variance.delta >= 0 ? "+" : "−" }}{{ formatMoney(Math.abs(variance.delta), order.currency) }}</strong>
            </dd></div>
          </dl>
          <p v-if="variance.flagged" class="keys-status-banner warning">
            Exceeds the {{ formatMoney(variance.threshold, order.currency) }} threshold. Order can still be fulfilled.
          </p>
          <!-- A label cheaper than the quote is a saving, not an alert. Saying so plainly stops the
               section reading like a problem whenever it appears. -->
          <p v-else-if="variance.direction === 'under'" class="field-hint">
            The label cost less than the buyer was charged — within tolerance, nothing to do.
          </p>
          <p v-else class="field-hint">Within the {{ formatMoney(variance.threshold, order.currency) }} tolerance.</p>
          <!-- A service the carrier could not carry is a DIFFERENT exception from a price that moved,
               and the buyer's delivery promise does not survive it. -->
          <p v-if="variance.service_substituted" class="keys-status-banner warning">
            Shipped by <strong>{{ variance.service_token }}</strong>, not the
            <strong>{{ variance.quoted_service_token }}</strong> the buyer chose. The delivery estimate
            they were shown no longer applies.
          </p>
        </template>

        <template v-if="order.address_validation">
          <h3 class="details-subheading">Address check</h3>
          <p>
            <span class="product-status" :class="addressBadge">{{ addressLabel }}</span>
            <span class="orders-place">checked {{ formatDate(order.address_validation.checked_at) }}</span>
          </p>
          <p v-for="note in order.address_validation.messages || []" :key="note" class="field-hint">
            {{ note }}
          </p>

          <!-- OFFERED, never applied. The buyer typed an address and is entitled to have it be the one
               used; a ZIP+4 is worth having, but not worth taking without being asked. -->
          <div v-if="order.address_suggestion" class="drawer-suggestion">
            <strong>The carrier would write it like this:</strong>
            <table class="drawer-lines">
              <tbody>
                <tr v-for="(change, field) in order.address_suggestion.changed" :key="field">
                  <td>{{ fieldLabel(field) }}</td>
                  <td><s class="orders-place">{{ change.was }}</s> → <strong>{{ change.suggested }}</strong></td>
                </tr>
              </tbody>
            </table>
            <p class="field-hint">
              We have not changed your order — this is what the carrier's own records say. A ZIP+4 can
              improve delivery, but the address on the label stays the one your customer entered.
            </p>
          </div>
        </template>

        <h3 class="details-subheading">Items</h3>
        <table class="drawer-lines">
          <tbody>
            <tr v-for="(line, index) in lines" :key="index">
              <td>{{ Number(line.quantity || 1) }} × {{ line.name || "Item" }}</td>
              <td class="orders-col-money">{{ formatMoney(line.amount_total, order.currency) }}</td>
            </tr>
            <tr class="drawer-total">
              <td>Order total</td>
              <td class="orders-col-money">{{ formatMoney(order.amount_total, order.currency) }}</td>
            </tr>
            <tr v-if="Number(order.amount_refunded) > 0">
              <td>Refunded</td>
              <td class="orders-col-money">−{{ formatMoney(order.amount_refunded, order.currency) }}</td>
            </tr>
          </tbody>
        </table>

        <template v-if="costShipment?.cost?.amount">
          <h3 class="details-subheading">Shipping</h3>
          <table class="drawer-lines">
            <tbody>
              <tr>
                <td>{{ costShipment.name || shipmentName(order, costShipment) }}</td>
                <td class="orders-col-money">{{ formatMoney(costShipment.cost.amount, costShipment.cost.currency) }}</td>
              </tr>
            </tbody>
          </table>
          <p class="field-hint">
            What the carrier quoted. A carrier that re-weighs or re-measures the parcel bills the
            difference back to you later.
          </p>
        </template>

        <template v-if="order.fees">
          <h3 class="details-subheading">Fees</h3>
          <dl class="drawer-grid">
            <div><dt>Gross</dt><dd>{{ formatMoney(order.fees.tenant_keyed_amount, order.currency) }}</dd></div>
            <div><dt>Stripe</dt><dd>{{ formatMoney(order.fees.stripe_fee, order.currency) }}</dd></div>
            <div><dt>Platform</dt><dd>{{ formatMoney(order.fees.platform_fee, order.currency) }}</dd></div>
            <div><dt>Net payout</dt><dd>{{ formatMoney(order.fees.net_payout, order.currency) }}</dd></div>
          </dl>
          <p v-if="order.fees.fees_source === 'estimate'" class="field-hint">
            Estimated. These update once Stripe settles the payment.
          </p>
        </template>

        <OrderReceipts :order-id="order.order_id" :currency="order.currency || 'usd'" />

        <details class="product-json-details">
          <summary>Raw JSON</summary>
          <pre>{{ JSON.stringify(order, null, 2) }}</pre>
        </details>
      </div>

      <footer v-if="labelUrl" class="drawer-footer">
        <a class="primary-action" :href="labelUrl" target="_blank" rel="noopener">Download label</a>
      </footer>
    </aside>
  </div>
</template>

<script setup>
import { computed } from "vue";
import { formatMoney } from "../../stores/products";
import { formatEpochDate, statusLabel } from "../../utils/format";
import {
  labelShipment, orderPortions, orderStatus, shipmentName, shortOrderRef, statusBadgeClass,
} from "./orderDisplay";
import OrderReceipts from "./OrderReceipts.vue";

const props = defineProps({ order: { type: Object, required: true } });
defineEmits(["close", "copy"]);

const formatDate = formatEpochDate;

const shipment = computed(() => props.order?.fulfilment?.shipment || null);
const address = computed(() => props.order?.shipping_address || null);
const variance = computed(() => props.order?.shipping_variance || null);
// Empty unless the order has both a parcel of ours and items shipped outside Junior Bay.
const portions = computed(() => orderPortions(props.order));
const costShipment = computed(() => labelShipment(props.order));
// The bought label wherever it sits: on a two-part order the newest shipment can be the part recorded
// by hand, and the footer then offered no label at all.
const labelUrl = computed(() =>
  props.order?.fulfilment?.parts?.platform?.shipment?.label_url
  || (props.order?.fulfilment?.shipments || []).find((row) => row.label_url)?.label_url
  || shipment.value?.label_url || "");

const lines = computed(() => {
  const items = props.order?.line_items;
  if (Array.isArray(items) && items.length) return items;
  const product = props.order?.product;
  return product?.name ? [{ name: product.name, quantity: 1, amount_total: props.order.amount_total }] : [];
});

// Why there is no parcel, in the order's own words where we have them. The gate already computed this;
// repeating the logic here would let the panel and the row disagree.
const notShippableReason = computed(() => {
  const reasons = props.order?.fulfilment?.reasons || [];
  if (reasons.length) return reasons.join(" ");
  if (WAITING.includes(props.order?.fulfilment?.status)) return "Nothing has been shipped for this order yet.";
  return "This order has nothing to post — a download, a subscription or a service.";
});

// An order with no shipment YET is not an order with nothing to ship. This banner said "Not a shippable
// product" for both, so a physical order waiting for its label read as a download. The row's own status
// is the answer, and it comes from the server (plans/SHIPPING_MANAGEMENT.md §5.2).
const WAITING = ["ready", "needs_info", "awaiting_shipment", "partially_shipped"];
const noShipmentTitle = computed(() =>
  WAITING.includes(props.order?.fulfilment?.status)
    ? (props.order?.delivery?.label || "Awaiting shipment")
    : "Not a shippable product");

// Every shipment of a two-part order, with what each one covered.
const COVERS = { platform: "Parcel", external: "External shipping", all: "Whole order" };
const allShipments = computed(() =>
  (props.order?.fulfilment?.shipments || []).map((row) => ({
    id: row.shipment_id,
    covers: COVERS[row.covers] || COVERS.all,
    how: row.service || row.carrier || (row.label_url ? "Label" : "Marked shipped"),
    tracking_number: row.tracking_number || "",
    tracking_url: row.tracking_url || "",
    items: (row.items || []).map((item) => item.name).filter(Boolean).join(", "),
  })));

const otherShipments = computed(() => {
  const shown = new Set(portions.value.map((portion) => portion.shipment?.shipment_id).filter(Boolean));
  return allShipments.value.filter((row) => !shown.has(row.id));
});

const ADDRESS_LABELS = {
  deliverable: ["Deliverable", "active"],
  undeliverable: ["Carrier will not deliver here", "archived"],
  unknown: ["Could not be confirmed", "warning"],
};

const addressLabel = computed(() =>
  (ADDRESS_LABELS[props.order?.address_validation?.status] || ["Not checked", "inactive"])[0]);
const addressBadge = computed(() =>
  (ADDRESS_LABELS[props.order?.address_validation?.status] || ["Not checked", "inactive"])[1]);

const FIELD_LABELS = {
  street1: "Street", street2: "Street 2", city: "City",
  state: "State", postal_code: "Postal code", country: "Country",
};
const fieldLabel = (field) => FIELD_LABELS[field] || field;

const trackStatus = computed(() => {
  const status = shipment.value?.status;
  if (status === "purchased") return "Label bought — not yet scanned";
  if (status === "shipped") return "Marked shipped by you";
  return statusLabel(status || "unknown");
});
</script>
