<template>
  <!-- 皇帝六维：顶栏里的一枚「圣览」按钮（与奏报同款），点击展开/收起，不占画面 -->
  <div v-if="visible" ref="root" class="estats" @keydown.esc="open = false">
    <button class="bell" :class="{ open }" :aria-expanded="open" @click="open = !open" title="皇帝状态">
      <span class="bell-label">圣览</span>
      <span class="bell-arrow">{{ open ? '▴' : '▾' }}</span>
    </button>

    <Transition name="es-panel">
      <div v-if="open && s" class="panel">
        <div class="row">
          <span class="cell">文学 {{ s.wenxue ?? '—' }}</span>
          <span class="cell">武术 {{ s.wuli ?? '—' }}</span>
          <span class="cell">才艺 {{ s.caiyi ?? '—' }}</span>
        </div>
        <div class="row">
          <span class="cell">道德 {{ s.daode ?? '—' }}</span>
          <span class="cell">体能 {{ s.tineng ?? '—' }}</span>
          <span class="cell">年龄 {{ s.age ?? '—' }}</span>
        </div>
        <div class="row">
          <span class="cell">体力 {{ s.tili ?? '—' }}<template v-if="s.tiliMax">/{{ s.tiliMax }}</template></span>
          <span class="cell" :class="{ warn: (s.jiankang ?? 100) < 40 }">健康 {{ s.jiankang ?? '—' }}</span>
          <span class="cell" :class="{ warn: (s.kuaile ?? 100) < 40 }">快乐 {{ s.kuaile ?? '—' }}</span>
        </div>
        <!-- 时辰：原版 timeData.time[userInfo.time] = 清晨/晌午/晚上/深夜，4 步一天 -->
        <div class="row clock" v-if="clock">
          <span class="cell" :class="{ warn: clock.昼夜 === '夜' }">时辰 {{ clock.时辰 }}</span>
          <span class="cell">今日余 {{ clock.今日剩余 }}/{{ clock.每回合步数 }} 步</span>
          <span class="cell">每步约耗一时辰</span>
        </div>
        <div class="row money">
          <span class="cell">国库 {{ money }}</span>
          <span class="cell">皇威 {{ s.huangwei ?? '—' }}</span>
        </div>
        <div class="row realm">
          <span class="cell">兵力 {{ bingli }}</span>
          <span class="cell" :class="{ warn: minxinN != null && minxinN < 60 }">民心 {{ minxin }}</span>
          <span class="cell" :class="{ warn: chaojuN != null && chaojuN < 800 }">朝局 {{ chaoju }}</span>
        </div>
        <!-- 国事细目：取自 /api/state/economy 的城池聚合（只列已实现的量，不虚构） -->
        <div class="row realm" v-if="realm.renkou != null">
          <span class="cell">人口 {{ fmtWan(realm.renkou) }}</span>
          <span class="cell">壮丁 {{ fmtWan(realm.zhuangding) }}</span>
          <span class="cell" :class="{ warn: zhianN != null && zhianN < 60 }">治安 {{ realm.zhian_avg ?? '—' }}</span>
        </div>
        <div class="row realm" v-if="realm.city_count != null">
          <span class="cell">城池 {{ realm.city_count }}</span>
          <span class="cell">税率 {{ taxLabel }}</span>
          <span class="cell" :class="{ warn: monthlyN < 0 }">月收 {{ monthlyLabel }}</span>
        </div>
        <div class="row realm" v-if="realm.nongye != null">
          <span class="cell">农 {{ realm.nongye }}</span>
          <span class="cell">商 {{ realm.shangye }}</span>
          <span class="cell">矿 {{ realm.kuangye }}</span>
        </div>
      </div>
    </Transition>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch, inject } from 'vue'
import { getJSON } from '../api'
import { useGameSession } from '../game-session'
const props = defineProps({ primary: Boolean })
const visible = props.primary || !inject('game-shell', false)
const game = useGameSession()

const s = ref(null)
const realm = ref({})
const clock = ref(null)
const open = ref(false)
const root = ref(null)
function dismiss(event) {
  if (!root.value?.contains(event.target)) open.value = false
}

const money = computed(() => {
  const m = s.value && s.value.money
  if (m == null) return '—'
  return m >= 10000 ? Math.round(m / 10000) + '万两' : m + '两'
})
const bingli = computed(() => {
  const v = realm.value.bingli
  if (v == null) return '—'
  return v >= 10000 ? (v / 10000).toFixed(1) + '万' : String(v)
})
const minxin = computed(() => realm.value.minxin ?? '—')
const chaoju = computed(() => realm.value.chaoju ?? '—')
const minxinN = computed(() => realm.value.minxin)
const chaojuN = computed(() => realm.value.chaoju)
const zhianN = computed(() => realm.value.zhian_avg)

/* 万为单位：原版城池面板同样是「万贯/万口」口径，个位不进面板 */
function fmtWan(v) {
  if (v == null) return '—'
  const n = Number(v)
  if (!Number.isFinite(n)) return '—'
  if (Math.abs(n) >= 10000) return (n / 10000).toFixed(1) + '万'
  return String(n)
}
/* 税率：cd_country__shuilv 的档位名（后端算好，前端只做展示） */
const taxLabel = computed(() => {
  const t = realm.value.tax
  if (!t) return '—'
  const pct = realm.value.monthly?.taxPct ?? t.value
  return t.name ? `${t.name}（${pct}%）` : '—'
})
/* 月收：月度结余（后端 economy.monthly_node.shengYu），缺失时不猜 */
const monthlyN = computed(() => {
  const n = Number(realm.value.monthly?.shengYu)
  return Number.isFinite(n) ? n : 0
})
const monthlyLabel = computed(() => {
  const m = realm.value.monthly
  if (!m || typeof m !== 'object') return '—'
  const n = Number(m.shengYu)
  if (!Number.isFinite(n)) return '—'
  return (n >= 0 ? '+' : '−') + fmtWan(Math.abs(n))
})

let timer = null
let unsubscribe = null
let refreshVersion = 0
let disposed = false
async function refresh() {
  if (disposed) return
  const version = ++refreshVersion
  const [j, j2, j3, economy] = await Promise.all(
    ['/api/state/summary', '/api/state/emperor', '/api/state/time', '/api/state/economy']
      .map(path => getJSON(path).catch(() => null))
  )
    if (disposed || version !== refreshVersion) return
    const sum = j && j.summary
    const emp = sum && sum.皇帝
    if (emp) {
      s.value = { ...s.value, money: emp.money, huangwei: emp.huangwei }
      realm.value = {
        ...realm.value, chaoju: (sum.朝局 || {}).值,
      }
    }
    if (j2 && j2.stats) {
      s.value = { ...s.value, ...j2.stats }
      realm.value = { ...realm.value, minxin: j2.stats.minxin }
    }
    if (economy?.ok) {
      realm.value = {
        ...realm.value,
        bingli: economy.cities?.jundui,
        renkou: economy.cities?.renkou,
        zhuangding: economy.cities?.zhuangding,
        zhian_avg: economy.cities?.zhian_avg,
        nongye: economy.cities?.nongye,
        shangye: economy.cities?.shangye,
        kuangye: economy.cities?.kuangye,
        city_count: economy.cities?.city_count,
        tax: economy.tax,
        monthly: economy.monthly,
      }
    }
    if (j3 && j3.ok) clock.value = j3
}

onMounted(() => {
  if (!visible) return
  refresh()
  // 游戏壳持有唯一事件订阅；概要版本变化时再读取详细属性。
  unsubscribe = watch(() => game.activeSave?.rev, refresh)
  timer = setInterval(refresh, 30000)
  document.addEventListener('pointerdown', dismiss)
})
onBeforeUnmount(() => {
  disposed = true
  refreshVersion++
  unsubscribe?.()
  clearInterval(timer)
  document.removeEventListener('pointerdown', dismiss)
})
</script>

<style scoped>
.estats { position: relative; z-index: 40; }

/* 顶栏按钮：墨底金边（旧版宣纸亮底在深色画面上像一块白膏药，太抢眼） */
.bell {
  position: relative; cursor: pointer; font-family: inherit;
  display: inline-flex; align-items: center; gap: .3rem;
  background: linear-gradient(180deg, rgba(48,37,24,.92), rgba(24,18,11,.94));
  border: 1px solid rgba(201,164,92,.55); border-radius: 3px;
  color: var(--jin); font-size: .82rem; font-weight: 700; letter-spacing: .16em;
  padding: .2rem .68rem .2rem .78rem;
  box-shadow: 0 2px 10px rgba(0,0,0,.55), inset 0 0 0 1px rgba(201,164,92,.12);
  transition: border-color .2s ease, background .2s ease;
  opacity: .9; white-space: nowrap;
}
.bell:hover {
  opacity: 1; border-color: var(--jin);
  background: linear-gradient(180deg, rgba(66,51,32,.95), rgba(34,26,16,.96));
}
.bell-label { padding-left: .16em; }
.bell-arrow { font-size: .6rem; color: rgba(201,164,92,.75); }
.bell.open { opacity: 1; border-color: var(--jin); }

/* 展开面板：从顶栏按钮下挂出，墨底宣纸字 */
.panel {
  box-sizing: border-box;
  width: 28rem;
  max-width: calc(100vw - 1.5rem);
  max-height: calc(100dvh - 8rem);
  overflow-y: auto;
  position: absolute; top: calc(100% + .45rem); left: 0;
  display: flex; flex-direction: column; gap: .25rem;
  padding: .55rem .9rem; white-space: nowrap;
  background: linear-gradient(180deg, rgba(22,17,12,.88), rgba(15,11,8,.9));
  border: 1px solid rgba(201,164,92,.35); border-radius: 3px;
  box-shadow: 0 14px 36px rgba(0,0,0,.6);
  z-index: 50;
}
.row { display: flex; flex-wrap: wrap; gap: .6rem 1.1rem; }
.cell { color: #e8ddc8; font-size: .85rem; letter-spacing: .06em; white-space: nowrap; }
.cell.warn { color: #e8735c; }
.money .cell { color: var(--jin); }
.realm .cell { color: #cfc4ab; }
.clock .cell { color: #b9cf9c; }

.es-panel-enter-active { transition: opacity .22s ease, transform .22s ease; }
.es-panel-leave-active { transition: opacity .15s ease; }
.es-panel-enter-from, .es-panel-leave-to { opacity: 0; transform: translateY(-5px); }
.bell:focus-visible { outline: 2px solid var(--jin); outline-offset: 3px; }
@media (max-width: 540px) {
  .panel { position: fixed; top: 110px; left: .75rem; right: .75rem; width: auto; max-height: calc(100dvh - 130px); overflow-y: auto; white-space: normal; box-sizing: border-box; }
}
@media (prefers-reduced-motion: reduce) {
  .es-panel-enter-active, .es-panel-leave-active { transition: none; }
}
</style>
