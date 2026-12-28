<template>
  <section class="tax-preview" aria-label="国税试算">
    <p v-if="error" role="alert">{{ error }} <button class="ui-btn" @click="load">重试</button></p>
    <p v-else-if="!data" role="status">正在核算各档收支…</p>
    <p v-else-if="!plan" role="alert">暂未取得税账，请重新载入存档。</p>
    <template v-else>
      <p>现行{{ plan.current.name }} {{ plan.current.value }}% · 试算{{ plan.year }}年{{ plan.month + 1 }}月</p>
      <div class="tiers" role="group" aria-label="选择备选税档">
        <button v-for="tier in plan.tiers" :key="tier.level" class="tax-tier"
                :disabled="plan.current.level === tier.level" :aria-pressed="picked?.level === tier.level"
                @click="picked = tier">
          {{ tier.name }} {{ tier.value }}%{{ tier.level === plan.current.level ? '（现行）' : '' }}
        </button>
      </div>
      <p class="basis">同一税基 · {{ data.cities.city_count }} 城，人口 {{ fmt(data.cities.renkou) }}，壮丁 {{ fmt(data.cities.zhuangding) }}。试算不扣银。</p>
      <div aria-live="polite">
        <table>
          <thead><tr><th scope="col">单位 · 两</th><th scope="col">现行 {{ plan.current.value }}%</th><th scope="col">{{ picked ? '备选 ' + picked.value + '%' : '待选档' }}</th></tr></thead>
          <tbody><tr v-for="[key, label] in rows" :key="key">
            <th scope="row">{{ label }}</th><td>{{ fmt(plan.current[key]) }}</td><td>{{ fmt(picked?.[key]) }}</td>
          </tr></tbody>
        </table>
        <p v-if="picked" class="difference">月盈余变化 {{ signed(picked.net - plan.current.net) }} 两，预计国库变化 {{ signed(picked.closing - plan.current.closing) }} 两。</p>
        <p v-else>选一档查看收支变化。</p>
      </div>
      <p class="basis">{{ plan.current.settled ? '下月季结，往月收支沿用原账。' : '下月只记收支，尚未到季结入库的回合。' }}</p>
    </template>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { getJSON } from '../api.js'
import { useGameSession } from '../game-session.js'

const props = defineProps({ snapshot: Object })
const picked = defineModel()
const game = useGameSession()
const loaded = ref(null), error = ref('')
const data = computed(() => props.snapshot || loaded.value)
const plan = computed(() => data.value?.tax_comparison)
const rows = [['income', '岁入'], ['expense', '岁出'], ['net', '月盈余'], ['amount', '季度入账'], ['closing', '预计结余']]
const fmt = value => value == null ? '—' : value.toLocaleString('zh-CN')
const signed = value => (value > 0 ? '+' : '') + fmt(value)
let request = 0
async function load() {
  if (props.snapshot) return
  const current = ++request
  picked.value = null
  loaded.value = null
  error.value = ''
  try {
    const response = await getJSON('/api/state/economy')
    if (request !== current) return
    if (!response.ok) throw new Error(response.error || '读取失败')
    loaded.value = response
  } catch (e) {
    if (request === current) error.value = '税账读取失败，' + e.message
  }
}
watch([() => game.active, () => game.activeSave?.rev], load, { immediate: true })
onBeforeUnmount(() => { request++ })
</script>

<style scoped>
.tax-preview { font-size:14px; line-height:1.65; color:var(--ink); font-variant-numeric:tabular-nums }
p { margin:8px 0 }
.tiers { display:flex; flex-wrap:wrap; gap:8px }
.tax-tier { padding:6px 10px; min-height:44px; border:1px solid #9c804d99; border-radius:3px; cursor:pointer; background:transparent; color:var(--ink); font:inherit }
.tax-tier:hover:enabled, .tax-tier:focus-visible { border-color:var(--jin) }
.tax-tier[aria-pressed=true] { background:var(--jin); color:#23190b }
.tax-tier:disabled { color:var(--ink-dim); cursor:default; border-style:dashed }
.basis { color:var(--ink-dim); font-size:13px }
.difference { color:var(--jin) }
table { width:100%; table-layout:fixed; border-collapse:collapse }
th,td { padding:5px 2px; overflow-wrap:anywhere; text-align:right; border-bottom:1px solid #c9a45c35 }
th:first-child { width:28%; text-align:left }
th { font-weight:400; color:var(--ink-dim) }
td:last-child { color:var(--jin) }
</style>
