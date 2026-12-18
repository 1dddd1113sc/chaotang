<template>
  <div class="scene-page study" :style="{ '--bg': `url('${bg}')` }">
    <header class="topbar">
      <router-link :to="backTo" class="back">‹ 回紫禁城</router-link>
      <span class="title">西殿 · 用功</span>
      <EmperorStats />
      <MemorialDesk />
    </header>
    <div class="body">
      <p class="tip">
        藏书阁增益文学、习武场增益武力、琴音楼增益才艺；每次用功耗体力，并占去本回合行事之时。
        原版结果从八条际遇中随机取一：突飞猛进 +8、触类旁通 +6、有所领悟 +4、毫无所得 +0。
      </p>

      <div class="tili">
        <span class="tl-k">体力</span>
        <div class="tl-bar"><i :style="{ width: pct + '%' }"></i></div>
        <span class="tl-v">{{ state.tili }} / {{ state.tiliCap }}</span>
      </div>

      <div v-if="err" class="err" role="alert">
        <span>{{ err }}</span>
        <button type="button" class="retry-btn" :disabled="loading" @click="load">
          {{ loading ? '读取中…' : '重新读取' }}
        </button>
      </div>

      <section class="cards">
        <div v-for="h in state.halls" :key="h.id" class="card">
          <div class="card-head">
            <span class="card-name">{{ h.hall }}</span>
            <span class="card-attr">{{ h.attrName }}</span>
          </div>
          <div class="card-val">
            <b>{{ h.value }}</b><span class="cap"> / {{ h.cap }}</span>
          </div>
          <div class="card-cost">每次约耗体力 {{ h.tiliBase }}～{{ h.tiliBase - 3 }}</div>
          <button class="sbtn" :disabled="!h.enough || busy || actionOpen" @click="openStudy(h)">
            {{ h.value >= h.cap ? '已至上限' : (state.tili <= 0 ? '体力已尽' : '用功') }}
          </button>
        </div>
      </section>

      <DirectAction v-model="actionOpen" :title="selectedHall ? '西殿 · ' + selectedHall.hall : '西殿 · 用功'"
                    :build-intent="buildStudyIntent" @settled="onSettled">
        <p v-if="selectedHall" class="study-confirm">
          朕拟在{{ selectedHall.hall }}修习{{ selectedHall.attrName }}。每次用功会消耗体力，并占去一个时辰。
        </p>
        <p class="study-confirm-note">先看拟办奏折，再由御笔朱批后施行。</p>
      </DirectAction>

      <!-- 结果 -->
      <div v-if="last" class="result">
        <div class="rs-head">在{{ last.hall }}{{ last.attrName }}精进</div>
        <p class="rs-line">{{ last.line }}</p>
        <p class="rs-num">
          {{ last.attrName }} <b>+{{ last.gain }}</b>　体力 <b>{{ last.cost }}</b>
          <span v-if="last.capped" class="rs-cap">（已至上限）</span>
        </p>
        <p class="rs-tili">
          现体力 {{ last.tili }}
          <template v-if="last.health != null"> · 健康 {{ last.health }}</template>
          <template v-if="last.lifespan != null"> · 寿元 {{ last.lifespan }}</template>
        </p>
        <p v-if="last.faint" class="rs-faint">晕倒 · {{ last.faint }}</p>
        <p v-for="line in last.faintLines" :key="line" class="rs-line">{{ line }}</p>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onBeforeUnmount, onMounted, watch } from 'vue'
import { useRoute } from 'vue-router'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import DirectAction from '../components/DirectAction.vue'
import { getJSON, sceneUrl } from '../api'

// 背景跟当前用功的宫殿走：藏书阁/琴音楼是室内的雅处，习武场是露天的场子，
// 三殿共用一张库房图会让人看不出在哪（原先前三殿一律 library + brightness .32）。
const SCENE_BY_HALL = { cangshuge: 'library', xiwu: 'drillyard', qinyin: 'garden' }
const route = useRoute()
const hallId = ref('')
const bg = computed(() => sceneUrl(SCENE_BY_HALL[hallId.value] || 'library'))
const backTo = { path: '/palace', query: { hall: 'xidian' } }
const state = ref({ tili: 0, tiliCap: 100, halls: [] })
const last = ref(null)
const err = ref('')
const busy = ref(false)
const loading = ref(false)
const actionOpen = ref(false)
const selectedHall = ref(null)
let disposed = false
let loadGeneration = 0
let loadController = null

const pct = computed(() =>
  state.value.tiliCap ? Math.round(100 * state.value.tili / state.value.tiliCap) : 0)

function syncHallFromRoute(value) {
  hallId.value = typeof value === 'string' && Object.hasOwn(SCENE_BY_HALL, value) ? value : ''
}
watch(() => route.query.hall, syncHallFromRoute, { immediate: true })

async function load() {
  const generation = ++loadGeneration
  loadController?.abort()
  loadController = new AbortController()
  const signal = loadController.signal
  loading.value = true
  err.value = ''
  try {
    const j = await getJSON('/api/state/halls', { signal })
    if (disposed || generation !== loadGeneration) return
    state.value = { tili: j.tili, tiliCap: j.tiliCap, halls: j.halls || [] }
  } catch (e) {
    if (disposed || generation !== loadGeneration || e.name === 'AbortError') return
    err.value = '读取失败：' + (e.message || e)
  } finally {
    if (!disposed && generation === loadGeneration) {
      loading.value = false
      loadController = null
    }
  }
}

function openStudy(h) {
  if (!h?.enough || busy.value) return
  selectedHall.value = h
  hallId.value = h.id
  err.value = ''
  actionOpen.value = true
}

function buildStudyIntent() {
  const h = selectedHall.value
  if (!h) throw new Error('请先选择一处西殿')
  return { action: 'palace_study', agent: 'taijian', hall: h.id, rationale: '在' + h.hall + '用功' }
}

async function onSettled(ev) {
  if (ev?.op !== 'approve') {
    if (ev?.op === 'reject') await load()
    return
  }
  const applied = (ev.resp?.applied || [])[0] || {}
  const c = applied['结算'] || {}
  const h = selectedHall.value || {}
  if (c['宫殿']) {
    const metaKeys = new Set([
      '宫殿', '体力', '当前体力', '际遇', 'capped', '健康', '寿元',
      '晕倒', '晕倒台词', '晕倒失败', '时辰', '跨天', '月结',
    ])
    const gk = Object.keys(c).find(k => !metaKeys.has(k))
    const faintLines = Array.isArray(c['晕倒台词'])
      ? c['晕倒台词']
      : (c['晕倒台词'] ? [String(c['晕倒台词'])] : [])
    last.value = { hall: c['宫殿'], attrName: gk || h.attrName,
      gain: gk ? String(c[gk]).replace(/^\+?/, '') : '?',
      cost: c['体力'], tili: c['当前体力'], line: c['际遇'],
      capped: Boolean(c.capped),
      health: c['健康'] ?? null,
      lifespan: c['寿元'] ?? null,
      faint: c['晕倒'] || '',
      faintLines }
  }
  await load()
}
onMounted(load)
onBeforeUnmount(() => {
  disposed = true
  loadGeneration++
  loadController?.abort()
})
</script>

<style scoped>
.study { position: relative; width: 100%; min-height: 100vh; background: #1a1512; }
.study::before { content: ''; position: absolute; inset: 0;
  background: var(--bg) center/cover; z-index: 0; }
.topbar, .body { position: relative; z-index: 1; }
.topbar { display: flex; align-items: center; gap: 1rem; padding: .7rem 1.2rem;
  border-bottom: 1px solid rgba(201,164,92,.25); backdrop-filter: blur(2px); }
.back { color: var(--jin-dim); text-decoration: none; font-size: .85rem; }
.title { color: var(--jin); font-family: 'STKaiti', serif; letter-spacing: .12em; }
.body { max-width: 62rem; margin: 0 auto; padding: 1.2rem 1.2rem 3rem; }
/* 牌位压住画面中段：给标题与说明加投影，就不用再靠调暗整幅图来凑可读性 */
.tip, .study :deep(.card-head), .study :deep(.card-val) { text-shadow: 0 1px 6px rgba(0,0,0,.9); }
.tip { color: var(--ink-dim); font-size: .82rem; line-height: 1.8; margin-bottom: 1rem; }
.tili { display: flex; align-items: center; gap: .7rem; margin-bottom: 1.2rem; }
.tl-k { color: var(--jin-dim); font-size: .82rem; }
.tl-bar { flex: 1; height: .55rem; background: rgba(0,0,0,.45); border-radius: 3px;
  border: 1px solid rgba(201,164,92,.3); overflow: hidden; }
.tl-bar i { display: block; height: 100%;
  background: linear-gradient(90deg, #8a6a24, #d8b45c); transition: width .3s; }
.tl-v { color: var(--ink); font-size: .8rem; min-width: 5em; text-align: right; }
.cards { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1rem; }
.card { background: rgba(20,16,12,.72); border: 1px solid rgba(201,164,92,.28);
  border-radius: 4px; padding: .9rem 1rem; display: flex; flex-direction: column; gap: .5rem; }
.card-head { display: flex; justify-content: space-between; align-items: baseline; }
.card-name { color: #f3e6c8; font-size: 1.05rem; font-family: 'STKaiti', serif; }
.card-attr { color: var(--jin-dim); font-size: .74rem; }
.card-val { color: var(--ink); }
.card-val b { font-size: 1.5rem; color: var(--jin); font-family: 'STKaiti', serif; }
.cap { color: var(--ink-dim); font-size: .78rem; }
.card-cost { color: var(--ink-dim); font-size: .74rem; }
.sbtn { padding: .35rem 1rem; background: linear-gradient(180deg,#5c4620,#3b2d14);
  color: #f0e2c2; border: 1px solid rgba(201,164,92,.45); border-radius: 3px;
  font-family: inherit; letter-spacing: .1em; cursor: pointer; }
.sbtn:disabled { opacity: .45; cursor: not-allowed; }
.result { margin-top: 1.2rem; padding: .9rem 1.1rem; background: rgba(20,16,12,.78);
  border: 1px solid rgba(201,164,92,.35); border-radius: 4px; }
.rs-head { color: var(--jin); font-family: 'STKaiti', serif; letter-spacing: .1em; }
.rs-line { color: #f3e6c8; margin: .5rem 0; }
.rs-num { color: var(--ink-dim); font-size: .86rem; }
.rs-num b { color: var(--jin); }
.rs-cap { color: #b08a3c; }
.rs-tili { color: var(--ink-dim); font-size: .76rem; margin-top: .3rem; }
.rs-faint { color: #d89b72; font-size: .82rem; margin: .35rem 0 0; }
.err { display: flex; align-items: center; justify-content: space-between; gap: .8rem; color: #d8887a; font-size: .82rem; margin: .6rem 0; }
.retry-btn { flex: none; padding: .35rem .8rem; color: #f0e2c2; background: rgba(35,28,20,.86);
  border: 1px solid rgba(201,164,92,.45); border-radius: 3px; font: inherit; cursor: pointer; }
.retry-btn:disabled { opacity: .55; cursor: default; }
.study-confirm { margin: 0; color: #f3e6c8; }
.study-confirm-note { color: var(--ink-dim); font-size: .82rem; margin-bottom: 0; }
</style>
