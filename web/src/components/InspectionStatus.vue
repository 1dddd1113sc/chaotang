<template>
  <div class="inspection-status" role="status">
    <p v-if="order">在途 · {{ inspectionProgress(order, turn) }}
      <router-link :to="location(order)" @click="focusCity(order.city_id)">查看{{ order.city }}</router-link>
    </p>
    <p v-if="outcome || legacy">上次回报 · {{ outcome?.text || legacy }}
      <router-link v-if="outcome" :to="location(outcome)" @click="focusCity(outcome.city_id)">城号 {{ outcome.city_id }} · 查城情</router-link>
    </p>
  </div>
</template>
<script setup>
import { cityQuery, inspectionProgress, focusCity } from '../inspection'
const props = defineProps({ order: Object, outcome: Object, legacy: String, turn: Number, sort: String, slot: String })
const location = item => ({ path: '/map', query: cityQuery(item.city_id, props.sort, props.slot) })
</script>
<style scoped>
.inspection-status p{margin:.4rem 0;color:var(--ink);line-height:1.7;font-size:.9rem}
.inspection-status a{display:inline-flex;align-items:center;min-height:44px;padding:0 .5rem;color:var(--jin)}
</style>
