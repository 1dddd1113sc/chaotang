<template>
  <div class="scene-page study" :style="{ '--bg': `url('${bg}')` }">
    <header class="topbar">
      <router-link :to="backTo" class="back">‹ 回紫禁城</router-link>
      <span class="title">西殿 · 用功</span>
      <EmperorStats />
      <MemorialDesk />
    </header>
    <div class="body">
      <p class="tip">修习与休憩 · {{ state.phase || '时辰待核' }} · 健康 {{ state.health ?? '未载' }} · 快乐 {{ state.joy ?? '未载' }}</p>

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

      <p v-if="state.halls.some(h => h.risk)" class="risk" role="status">体力不足时收益会缩水。若体力归零将晕倒，体力回到 {{ state.faint.tili }}，健康 {{ state.faint.health }}，寿元 {{ state.faint.life }}。可先赴养心殿恢复。</p>
      <p v-else-if="state.halls.length && state.tili <= 0" class="risk" role="status">体力已尽，暂不能修习。可在下方查看恢复方式。</p>
      <section class="cards" aria-label="修习与休憩代价对照">
        <div v-for="h in state.halls" :key="h.id" class="card">
          <div class="card-head">
            <span class="card-name">{{ h.hall }}</span>
            <span class="card-attr">{{ h.attrName }}</span>
          </div>
          <div class="card-val">
            <b>{{ h.value }}</b><span class="cap"> / {{ h.cap }}</span>
          </div>
          <div class="card-cost">{{ h.reason || studyEffect(h) }}</div>
          <div v-if="h.risk" class="risk">有晕倒风险</div>
          <div :class="{risk:h.time?.cross_month}">{{ arrival(h.time) }}</div>
          <button class="sbtn" :disabled="!h.enough || busy || actionOpen || loading || !!err" @click="openStudy(h)">
            {{ h.value >= h.cap ? '已至上限' : (state.tili <= 0 ? '体力已尽' : '用功') }}
          </button>
        </div>
        <div v-for="r in state.rests" :key="r.id" class="card rest">
          <span class="card-name">{{ restNames[r.id] }}</span>
          <span>{{ r.reason || Object.entries(r.changes).map(([k,v]) => k + (v > 0 ? ' +' : ' ') + v).join(' · ') || '无额外回补' }}</span>
          <span :class="{risk:r.time.cross_month}">{{ arrival(r.time) }}</span>
          <router-link v-if="!r.reason" class="sbtn" :to="{path:'/yangxin',query:{rest:r.id}}">赴养心殿</router-link>
        </div>
      </section>
      <p class="tip">以上为本次行动的预计变化，已计入上限。跨月另行结算朝务。</p>

      <DirectAction v-model="actionOpen" :title="selectedHall ? '西殿 · ' + selectedHall.hall : '西殿 · 用功'"
                    :build-intent="buildStudyIntent" @settled="onSettled">
        <p v-if="selectedHall" class="study-confirm">
          {{ selectedHall.hall }} · {{ studyEffect(selectedHall) }}。{{ arrival(selectedHall.time) }}。
          <strong v-if="selectedHall.risk">体力归零会晕倒，损失健康和寿元。</strong>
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
import { ref, computed, onBeforeUnmount, watch } from 'vue'
import { useRoute } from 'vue-router'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import DirectAction from '../components/DirectAction.vue'
import { getJSON, sceneUrl } from '../api'
import { useGameSession } from '../game-session'

// 背景跟当前用功的宫殿走：藏书阁/琴音楼是室内的雅处，习武场是露天的场子，
// 三殿共用一张库房图会让人看不出在哪（原先前三殿一律 library + brightness .32）。
const SCENE_BY_HALL = { cangshuge: 'library', xiwu: 'drillyard', qinyin: 'garden' }
const route = useRoute()
const game = useGameSession()
const restNames = { xiuxi:'殿内休息', youyuan:'圆明园游园', shuiyitian:'睡上一整天' }
const range = values => values[0] === values[1] ? values[0] : values.join('～')
const studyEffect = h => h.cost?.length ? '耗体力 ' + range(h.cost) + ' · ' + h.attrName + ' +' + range(h.gain) : '收益待核'
const arrival = t => t ? (t.steps === 1 ? '一时辰' : '一整天') + (t.cross_month ? ' · 跨月至下月' : ' · 至') + t.phase : '时辰待核'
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
    if (!j.ok) throw new Error(j.error || '进度待核')
    state.value = j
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
  // 有版本号的准奏由存档版本变化统一刷新。旧版回执仍需主动重读。
  if (ev.resp?.rev == null) await load()
}
watch([() => game.active, () => game.activeSave?.rev], ([slot], old) => {
  if (old && old[0] !== slot) {
    state.value = { tili:0, tiliCap:100, halls:[] }
    last.value = selectedHall.value = null
    actionOpen.value = false
  }
  // 先等存档列表，避免启动时无档和有档各读一次，覆盖第一次失败的重试入口。
  if (!slot) {
    ++loadGeneration
    loadController?.abort()
    loading.value = false
    err.value = ''
    return
  }
  load()
}, {immediate:true})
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
.cards { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:1rem; color:var(--ink); font-size:14px; line-height:1.55; }
.cards .card-cost { font-size:14px; color:inherit; }
.cards .sbtn { display:grid; place-items:center; margin-top:auto; min-height:44px; text-decoration:none; }
.risk { color:#ffc3a1; background:#321c12; padding:.25rem .45rem; line-height:1.6; }
.cards .rest { background:#1c281fe6; }
@media(max-width:740px) { .cards { grid-template-columns:1fr; gap:.5rem; } }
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
