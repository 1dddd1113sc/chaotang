<template>
  <section class="campaign-log" aria-label="连续战报">
    <div class="log-header">
      <strong>连续战报 · {{ records.length }} 则</strong>
      <select v-model="filter" aria-label="按军团或城池查看战报">
        <option value="">全部军务</option>
        <option v-for="[id, name] in armies" :key="'a'+id" :value="'a'+id">{{ name }} · 军团号 {{ id }}</option>
        <option v-for="[id, name] in cities" :key="'c'+id" :value="'c'+id">{{ name }} · 城号 {{ id }}</option>
      </select>
    </div>
    <p>最新在前，兵数按行动前 → 行动后列示。按军团查看可追溯异地补兵。</p>
    <ol tabindex="0" aria-label="战报明细">
      <li v-for="r in records" :key="r.index">
        <div class="log-header">
          <strong>第 {{ r.index }} 则 · {{ r.军团 }} · {{ names[r.行动] }} · {{ r.城池 }}（城号 {{ r.城号 }}）</strong>
          <span>第 {{ r.回合 }} 回合 {{ r.时辰 }}</span>
        </div>
        <div class="facts">
          <span>{{ r.结果 }} {{ r.交锋 || '' }}</span>
          <CampaignMark v-if="cityResult(r)" :label="cityResult(r)" />
          <span>归属 {{ owner(r.归属[0]) }} → {{ owner(r.归属[1]) }}</span>
          <span v-if="r.备注">{{ r.备注 }}</span>
        </div>
        <div class="facts">
          <span>我军 {{ numbers(r.我军) }}</span>
          <span>{{ r.行动 === 'reinforce' ? '供兵城' : '守军' }} {{ numbers(r.驻军) }}</span>
          <CampaignMark v-if="r.可战" label="可战" />
          <CampaignMark v-if="r.我军[1] < r.上限 || r.我军[1] === 0" label="缺兵" />
        </div>
      </li>
    </ol>
  </section>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import CampaignMark from './CampaignMark.vue'
import { cityResult } from '../campaign'
const props = defineProps({ rows: { type: Array, required: true } })
const filter = ref('')
const names = { reinforce: '补兵', chuzheng: '野战', gongcheng: '攻城' }
const armies = computed(() => new Map(props.rows.map(r => [r.军团号, r.军团])))
const cities = computed(() => new Map(props.rows.map(r => [r.城号, r.城池])))
const records = computed(() => props.rows.map((r, i) => ({ ...r, index: i + 1 })).reverse()
  .filter(r => !filter.value || 'a' + r.军团号 === filter.value || 'c' + r.城号 === filter.value))
watch(() => props.rows, () => { if (!records.value.length) filter.value = '' })
function owner(id) { return id === 1 ? '本国' : '势力 ' + id }
function numbers(pair) { return pair.map(n => n.toLocaleString('zh-CN')).join(' → ') }
</script>

<style scoped>
.campaign-log { margin:1rem 0 .3rem; font-size:14px; color:#f3e6c8; line-height:1.7; overflow-wrap:anywhere; }
.log-header,.facts { display:flex; align-items:center; gap:.35rem .8rem; flex-wrap:wrap; }
.log-header { justify-content:space-between; color:#f2d598; }
.facts { margin-top:.3rem; font-variant-numeric:tabular-nums; }
select { max-width:100%; min-height:44px; font:inherit; color:inherit; padding:.4rem; border:1px solid var(--jin-dim); background:#241a13; }
ol { max-height:22rem; overflow:auto; list-style:none; padding:0; margin:.4rem 0 0; }
li { padding:.8rem; background:#211914; border-left:3px solid var(--jin-dim); margin-bottom:.5rem; }
select:focus-visible,ol:focus-visible { outline:2px solid var(--jin); outline-offset:2px; }
</style>
