<template>
  <!-- 快捷操作（对标原版上朝大厅右侧栏）：收支表 / 地图情报 / 税率调整 -->
  <div class="quick-panel">
    <button class="qbtn" @click="open('balance')">收支表</button>
    <button class="qbtn" @click="open('map')">地图情报</button>
    <button class="qbtn" @click="open('tax')">税率调整</button>
    <button class="qbtn" @click="open('mem')">奏折库</button>
    <button class="qbtn turn" @click="$emit('open-turn')">推进一月</button>

    <div v-if="mode" class="qmodal" @click.self="close">
      <div class="qcard">
        <div class="qhead">
          <span>{{ title }}</span>
          <button class="qclose" @click="close">×</button>
        </div>

        <div v-if="loading" class="qbody">载入中…</div>
        <div v-else-if="err" class="qbody err">{{ err }}</div>

        <!-- 收支表：描述性聚合（国库 / 税率档 / 经济底盘），月度收支结算走游戏内原版流程 -->
        <div v-else-if="mode === 'balance' && eco" class="qbody">
          <div class="qrow"><span>国库余额</span><b>{{ fmtMoney(eco.money) }}</b></div>
          <div class="qrow" v-if="eco.tax">
            <span>当前税率</span><b>{{ eco.tax.name }} · {{ eco.tax.value }}%</b>
          </div>
          <div class="qrow"><span>治下城池</span><b>{{ agg.city_count }} 座</b></div>
          <div class="qrow"><span>人口合计</span><b>{{ fmtWan(agg.renkou) }}</b></div>
          <div class="qrow"><span>壮丁合计</span><b>{{ fmtWan(agg.zhuangding) }}</b></div>
          <div class="qrow"><span>农业 / 商业 / 矿业等级</span>
            <b>{{ agg.nongye }} / {{ agg.shangye }} / {{ agg.kuangye }}</b>
          </div>
          <p class="qnote">收支月度结算以游戏内原版流程为准；此处为存档读数概览。</p>
        </div>

        <!-- 地图情报：我方城池聚合 + 民心告警 -->
        <div v-else-if="mode === 'map' && eco" class="qbody">
          <div class="qrow"><span>治下城池</span><b>{{ agg.city_count }} 座</b></div>
          <div class="qrow"><span>总兵力</span><b>{{ fmtWan(agg.jundui) }}</b></div>
          <div class="qrow"><span>平均民心</span><b>{{ agg.minxin_avg }}</b></div>
          <div class="qrow"><span>平均治安</span><b>{{ agg.zhian_avg }}</b></div>
          <div v-if="eco.unrest && eco.unrest.length" class="unrest">
            <span class="unrest-head">民心告警（&lt;60）</span>
            <div v-for="u in eco.unrest" :key="u.name" class="qrow warn">
              <span>{{ u.name }}</span><b>{{ u.minxin }}</b>
            </div>
          </div>
          <p v-else class="qnote">各城民心均在 60 以上，无告警。</p>
        </div>

        <!-- 奏折库：原版 SaveDataType.ZOU_ZHE=44 的折子实体（与「御案待批」不同） -->
        <div v-else-if="mode === 'mem'" class="qbody">
          <p class="qnote">
            原版折子库（存档 <code>storageData.saveData["44"]</code>）。此处为<strong>已入库的折子</strong>，
            与朝堂「御案待批」是两条通道：御案批完落档，折子库是群臣递上来的呈报。
          </p>
          <div v-if="mems.length" class="mem-list">
            <div v-for="m in mems" :key="m.uid" class="mem-item">
              <div class="mem-head">
                <span class="mem-lv">L{{ m.level ?? '-' }}</span>
                <span class="mem-name">{{ m.name }}</span>
                <span class="mem-desc">{{ m.desc }}</span>
                <span class="mem-flag">{{ m.已批 ? '已批' : (m.已阅 ? '已阅' : '新') }}</span>
              </div>
              <p class="mem-body">{{ m.content }}</p>
            </div>
          </div>
          <p v-else class="qnote">折子库空。</p>
        </div>

        <!-- 税率调整：五档，直达丞相拟办（adjust_tax，level 0-4） -->
        <div v-else-if="mode === 'tax'" class="qbody">
          <div class="qrow" v-if="eco && eco.tax">
            <span>当前税率</span><b>{{ eco.tax.name }} · {{ eco.tax.value }}%</b>
          </div>
          <p class="qnote">点选税档 → 预填口谕至丞相，走拟办→朱批闭环，一月一调。</p>
          <div class="tax-tiers">
            <button v-for="t in TAX_TIERS" :key="t.level" class="tier"
                    :class="{ cur: eco && eco.tax && eco.tax.level === t.level }"
                    @click="pickTax(t)">
              {{ t.name }} {{ t.value }}%
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { getJSON } from '../api'

const emit = defineEmits(['prefill', 'open-turn'])

// 原版 cd_country__shuilv 五档（免税5/减征10/普通15/多征20/强征25）
const TAX_TIERS = [
  { level: 0, name: '免税', value: 5 },
  { level: 1, name: '减征', value: 10 },
  { level: 2, name: '普通', value: 15 },
  { level: 3, name: '多征', value: 20 },
  { level: 4, name: '强征', value: 25 },
]

const mode = ref(null)   // null | 'balance' | 'map' | 'tax' | 'mem'
const eco = ref(null)
const loading = ref(false)
const err = ref('')
let requestVersion = 0

// ── 奏折库（原版 ZOU_ZHE=44）──
const mems = ref([])

// /api/state/economy 的真实形状：聚合值在 cities[0]（cities 是单元素数组），
// 不是顶层的 aggregate 字段。这里做一次归一，两种形状都吃，避免点开就崩。
const agg = computed(() => {
  const e = eco.value
  if (!e) return {}
  if (e.aggregate) return e.aggregate
  const c = Array.isArray(e.cities) ? (e.cities[0] || {}) : (e.cities || {})
  return c
})

const title = computed(() =>
  mode.value === 'balance' ? '收支表'
    : mode.value === 'map' ? '地图情报'
      : mode.value === 'mem' ? '奏折库'
        : '税率调整')

function fmtMoney(m) {
  if (m == null) return '—'
  return m >= 10000 ? Math.round(m / 10000) + ' 万两' : m + ' 两'
}
function fmtWan(v) {
  if (v == null) return '—'
  return v >= 10000 ? (v / 10000).toFixed(1) + ' 万' : String(v)
}

async function open(m) {
  const current = ++requestVersion
  mode.value = m
  loading.value = true
  err.value = ''
  try {
    if (m === 'mem') {
      const j = await getJSON('/api/state/memorials')
      if (current === requestVersion) mems.value = (j && j.rows) || []
      return
    }
    const j = await getJSON('/api/state/economy')
    if (current !== requestVersion) return
    if (j && j.ok) eco.value = j
    else err.value = (j && j.error) || '读取失败'
  } catch (e) {
    if (current === requestVersion) err.value = '读取失败：' + e.message
  } finally {
    if (current === requestVersion) loading.value = false
  }
}
function close() {
  requestVersion++
  loading.value = false
  err.value = ''
  mode.value = null
}

function pickTax(t) {
  if (eco.value && eco.value.tax && eco.value.tax.level === t.level) return
  emit('prefill', `拟请将国税调整为${t.name}（${t.value}%，level=${t.level}）`)
  close()
}
</script>

<style scoped>
.quick-panel { position: absolute; top: 7.2rem; right: 1.2rem; z-index: 26;
  display: flex; flex-direction: column; gap: .4rem; }
/* 与部门匾额同一套控件语法：描边 + 金色字，悬停才转实。
   原先实心朱红比中央部门条还重，把视线从「今日政务」抢到右侧去了。 */
.qbtn { min-width: 6.6rem; padding: .5rem .8rem; font-family: inherit; font-size: .9rem;
  letter-spacing: .12em; cursor: pointer; color: var(--jin-dim);
  background: linear-gradient(180deg, rgba(40,32,22,.9), rgba(24,19,14,.9));
  border: 1px solid rgba(201,164,92,.3); border-radius: 2px;
  transition: border-color .18s, color .18s, background .18s; }
.qbtn:hover {
  color: var(--jin); border-color: var(--jin);
  background: linear-gradient(180deg, rgba(56,44,30,.94), rgba(32,25,18,.94));
}
.qmodal { position: fixed; inset: 0; z-index: 60; background: rgba(0,0,0,.55);
  display: flex; align-items: center; justify-content: center; }
.qcard { width: 24rem; max-width: 90vw; max-height: 80vh; overflow-y: auto;
  background: rgba(26,20,14,.97); border: 1px solid rgba(201,164,92,.5);
  border-radius: 4px; box-shadow: 0 8px 32px rgba(0,0,0,.6); }
.qhead { display: flex; justify-content: space-between; align-items: center;
  padding: .7rem 1rem; border-bottom: 1px solid rgba(201,164,92,.3);
  color: var(--jin); letter-spacing: .15em; }
.qclose { background: none; border: none; color: var(--ink-dim); font-size: 1.1rem; cursor: pointer; }
.qclose:hover { color: var(--jin); }
.qbody { padding: .8rem 1rem 1rem; }
.qbody.err { color: #e8735c; }
.qrow { display: flex; justify-content: space-between; padding: .3rem 0;
  color: var(--ink-dim); font-size: .88rem; border-bottom: 1px dashed rgba(201,164,92,.15); }
.qrow b { color: #f3e6c8; font-weight: normal; }
.qrow.warn b { color: #e8735c; }
.qnote { color: var(--ink-dim); font-size: .75rem; margin-top: .7rem; }
.unrest { margin-top: .5rem; }
.unrest-head { color: #e8735c; font-size: .8rem; letter-spacing: .1em; }
.tax-tiers { display: flex; flex-wrap: wrap; gap: .5rem; margin-top: .6rem; }
.tier { padding: .35rem .8rem; font-family: inherit; font-size: .85rem; cursor: pointer;
  color: var(--jin-dim); background: transparent;
  border: 1px solid rgba(201,164,92,.35); border-radius: 10px; }
.tier:hover { color: var(--jin); border-color: var(--jin); }
.tier.cur { color: var(--jin); border-color: var(--jin); background: rgba(201,164,92,.12); cursor: default; }
/* 推进一月 */
.qbtn.turn { border-color: rgba(139,37,26,.55); color: #d98b7e; }
.qbtn.turn:hover { color: var(--jin); }
/* 奏折库 */
.mem-list { margin-top: .5rem; display: flex; flex-direction: column; gap: .5rem;
  max-height: 50vh; overflow-y: auto; }
.mem-item { padding: .45rem .6rem; background: rgba(255,250,238,.06);
  border-left: 2px solid rgba(201,164,92,.5); border-radius: 2px; }
.mem-head { display: flex; gap: .45rem; align-items: baseline; font-size: .82rem; }
.mem-lv { color: #14100c; background: var(--jin); border-radius: 2px; padding: 0 .3rem;
  font-size: .7rem; }
.mem-name { color: var(--jin); }
.mem-desc { color: var(--ink-dim); font-size: .76rem; }
.mem-flag { margin-left: auto; color: var(--ink-dim); font-size: .72rem; }
.mem-body { margin: .3rem 0 0; font-size: .82rem; color: #e8ddc8; line-height: 1.65;
  white-space: pre-wrap; }
</style>
