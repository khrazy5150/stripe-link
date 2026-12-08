<template>
  <!-- Each receipt the buyer was sent for this order and every attempt to deliver it, so a receipt that never
       arrived is visible here rather than in a support email (plans/CUSTOMER_RECEIPTS.md §7). Resending
       sends the SAME receipt again; a corrected address does the same to the new address. -->
  <section class="order-receipts">
    <h3 class="details-subheading">Receipts</h3>
    <p v-if="loading" class="field-hint">Loading receipts…</p>
    <p v-else-if="loadError" class="keys-status-banner error">{{ loadError }}</p>
    <p v-else-if="!receipts.length" class="field-hint">
      No receipt is recorded for this order. Orders placed before receipts were tracked were emailed without one.
    </p>
    <template v-else>
      <div v-for="receipt in receipts" :key="receipt.revision" class="order-receipt">
        <p class="order-receipt-title">
          {{ receipt.revision === "CHECKOUT" ? "Receipt" : "Updated receipt" }}
          · {{ formatMoney(receipt.total, currency) }}
        </p>
        <ul class="order-receipt-deliveries">
          <li v-for="delivery in receipt.deliveries" :key="delivery.n">
            <span class="product-status" :class="badge(delivery.state)">{{ stateLabel(delivery) }}</span>
            {{ delivery.to }}
            <span class="field-hint">· {{ reasonLabel(delivery.reason) }} · {{ formatEpochDate(delivery.submitted_at || delivery.created_at) }}</span>
            <p v-if="delivery.state === 'failed' && delivery.last_error" class="field-hint">{{ delivery.last_error }}</p>
          </li>
        </ul>
      </div>
      <form class="order-receipt-resend" @submit.prevent="resend">
        <label class="field-hint" for="receiptResendEmail">Send to (leave blank for the buyer's address)</label>
        <input id="receiptResendEmail" v-model.trim="email" type="email" placeholder="corrected@example.com" />
        <button type="submit" class="secondary-action" :disabled="sending">
          {{ sending ? "Sending…" : "Resend receipt" }}
        </button>
      </form>
      <p v-if="outcome" class="keys-status-banner">{{ outcome }}</p>
      <p v-if="sendError" class="keys-status-banner error">{{ sendError }}</p>
    </template>
  </section>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { apiRequest } from "../../api/client";
import { formatMoney } from "../../stores/products";
import { formatEpochDate } from "../../utils/format";

const props = defineProps({
  orderId: { type: String, required: true },
  currency: { type: String, default: "usd" },
});

const receipts = ref([]);
const loading = ref(false);
const loadError = ref("");
const email = ref("");
const sending = ref(false);
const outcome = ref("");
const sendError = ref("");

const STATES = {
  submitted: ["Sent", "active"],
  pending: ["Queued", "warning"],
  sending: ["Sending", "warning"],
  failed: ["Not delivered", "archived"],
};
const stateLabel = (delivery) => (STATES[delivery.state] || [delivery.state])[0]
  + (delivery.state === "pending" && delivery.attempts ? ` (retry ${delivery.attempts})` : "");
const badge = (state) => (STATES[state] || ["", "inactive"])[1];
const REASONS = { initial: "first send", resend: "resent", corrected_address: "corrected address", retry: "retry" };
const reasonLabel = (reason) => REASONS[reason] || reason;

async function load() {
  loading.value = true;
  loadError.value = "";
  try {
    const result = await apiRequest(`/orders/${encodeURIComponent(props.orderId)}`);
    receipts.value = result?.receipts || [];
  } catch (error) {
    loadError.value = error.message || "Receipts could not be loaded.";
  } finally {
    loading.value = false;
  }
}

async function resend() {
  sending.value = true;
  sendError.value = "";
  outcome.value = "";
  try {
    const result = await apiRequest(`/orders/${encodeURIComponent(props.orderId)}/receipt/resend`, {
      method: "POST",
      body: email.value ? { email: email.value } : {},
    });
    receipts.value = result?.receipts || receipts.value;
    outcome.value = result?.resend?.status === "submitted"
      ? "Receipt sent."
      : "Receipt queued; it will be sent within a few minutes.";
    email.value = "";
  } catch (error) {
    sendError.value = error.message || "The receipt could not be resent.";
  } finally {
    sending.value = false;
  }
}

onMounted(load);
</script>
