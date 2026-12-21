<template>
  <!-- A webinar's figures, for the event or for one session (plans/WEBINAR_SALES.md §9.3). Presentation
       only: every number, label and rate is the server's (domain/webinar_performance.py), chosen and
       worded by composables/webinarManage.js. -->
  <div class="webinar-figures" :class="{ 'is-compact': compact }">
    <div v-if="!compact" class="webinar-stats">
      <div v-for="card in cards" :key="card.key" class="webinar-stat">
        <span>{{ card.label }}</span>
        <strong>{{ card.value }}</strong>
        <small v-if="card.detail">{{ card.detail }}</small>
      </div>
    </div>

    <!-- THE FUNNEL (§15.3-4): each stage beside the share it was approved to be measured as. -->
    <div class="webinar-funnel">
      <div v-for="group in groups" :key="group.key" class="webinar-funnel-group">
        <p class="webinar-funnel-title">{{ group.label }}</p>
        <p v-if="group.note" class="field-note">{{ group.note }}</p>
        <ul>
          <li v-for="stage in group.stages" :key="stage.key">
            <span>{{ stage.label }}</span>
            <strong>{{ stage.count }}</strong>
            <small>{{ stage.detail }}</small>
          </li>
        </ul>
      </div>
    </div>

    <!-- SALES: purchases and buyers side by side, never added together. -->
    <table v-if="sales.length" class="webinar-sales">
      <thead>
        <tr>
          <th>Sales</th>
          <th>Purchases</th>
          <th><span class="webinar-help" tabindex="0" :title="help.buyers" :aria-label="`Buyers. ${help.buyers}`">Buyers</span></th>
          <th><span class="webinar-help" tabindex="0" :title="help.paid" :aria-label="`Total paid. ${help.paid}`">Total paid</span></th>
          <th><span class="webinar-help" tabindex="0" :title="help.net" :aria-label="`Net collected. ${help.net}`">Net collected</span></th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in sales" :key="row.key">
          <td>{{ row.label }}<small v-for="price in row.prices" :key="price">{{ price }}</small></td>
          <td>{{ row.purchases }}<small v-if="row.refunded">{{ row.refunded }}</small></td>
          <td>{{ row.buyers }}</td>
          <td>{{ row.paid }}</td>
          <td>{{ row.net }}</td>
        </tr>
      </tbody>
      <!-- THE TOTAL: the server's totals. Buyers is people counted once, not the rows added up. -->
      <tfoot v-if="totals">
        <tr>
          <th scope="row">Total</th>
          <td>{{ totals.purchases }}<small v-if="totals.refunded">{{ totals.refunded }}</small></td>
          <td>{{ totals.buyers }}</td>
          <td>{{ totals.paid }}</td>
          <td>{{ totals.net }}</td>
        </tr>
      </tfoot>
    </table>
    <p v-else-if="!compact" class="field-note">No sales yet.</p>
    <!-- What the two money columns are, and are not (author, 2026-12-18): charged to customers, tax
         included; refunds taken off. Neither is what the tenant earned: no fee is deducted here. -->
    <p v-if="sales.length" class="field-note webinar-money-note">
      Total paid is what customers were charged, including any tax. Net collected is total paid less refunds.
      Neither is your earnings: processing fees and platform fees are not deducted here.
    </p>
  </div>
</template>

<script setup>
import { computed } from "vue";
import { COLUMN_HELP as help, funnelGroups, salesRows, salesTotals, summaryCards } from "../../composables/webinarManage";

const props = defineProps({
  performance: { type: Object, required: true },
  fallbackCurrency: { type: String, default: "" },
  compact: { type: Boolean, default: false },
});
const cards = computed(() => summaryCards(props.performance, props.fallbackCurrency));
const groups = computed(() => funnelGroups(props.performance));
const sales = computed(() => salesRows(props.performance, props.fallbackCurrency));
const totals = computed(() => salesTotals(props.performance, props.fallbackCurrency));
</script>

<style scoped>
.webinar-figures { display: grid; gap: 1.6rem; }
.webinar-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(15rem, 1fr)); gap: 1.2rem; }
.webinar-stat { display: grid; gap: .2rem; padding: 1.2rem 1.6rem; border: 1px solid var(--line); border-radius: .8rem; }
/* SECONDARY TEXT is `--muted` (#6b7280, 4.8:1 on white), not `--text-muted` (#9ca3af, 2.5:1): these are
   figures' labels and rates, read as much as the figures (author, 2026-12-20). */
.webinar-stat span, .webinar-stat small { color: var(--muted); font-size: var(--text-hint); }
.webinar-stat strong { font-size: 2.4rem; line-height: 1.2; }
.webinar-funnel { display: grid; grid-template-columns: repeat(auto-fit, minmax(24rem, 1fr)); gap: 1.6rem; }
.webinar-funnel-title { margin: 0 0 .4rem; font-weight: 700; }
.webinar-funnel ul { display: grid; margin: 0; padding: 0; list-style: none; }
.webinar-funnel li { display: grid; grid-template-columns: 1fr auto; column-gap: 1.2rem; padding: .6rem 0;
  border-bottom: 1px solid var(--line); }
.webinar-funnel li:last-child { border-bottom: 0; }
.webinar-funnel li small { grid-column: 1 / -1; color: var(--muted); font-size: var(--text-hint); }
.webinar-sales { width: 100%; border-collapse: collapse; }
.webinar-sales th, .webinar-sales td { padding: .6rem .8rem .6rem 0; text-align: left; border-bottom: 1px solid var(--line);
  vertical-align: top; }
.webinar-sales th { color: var(--muted); font-size: var(--text-hint); font-weight: 700; }
.webinar-sales td small { display: block; color: var(--muted); font-size: var(--text-hint); }
.webinar-sales tfoot th, .webinar-sales tfoot td { border-top: 2px solid var(--line-strong); border-bottom: 0;
  color: var(--text); font-size: inherit; font-weight: 700; }
.webinar-help { border-bottom: 1px dotted currentColor; cursor: help; }
.webinar-help:focus-visible { outline: 2px solid var(--line-strong); outline-offset: 2px; }
.webinar-money-note { color: var(--muted); }
.webinar-money-note { margin: 1.2rem 0 0; }
</style>
