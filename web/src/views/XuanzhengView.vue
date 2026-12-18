<template>
  <div class="scene-page" :style="{ '--bg': `url('${sceneUrl('court_overlook')}')` }">
    <header class="topbar">
      <router-link to="/palace" class="back">‹ 回紫禁城</router-link>
      <span class="title">宣政殿 · 外交</span>
      <EmperorStats />
      <MemorialDesk />
    </header>
    <div class="body">
      <p class="tip">宣政殿场合 —— 外藩使者、联姻和亲、联盟臣属、贸易索贡。选定一国后奏请办理，朱批后按结果写入外交账册。</p>
      <div v-if="notice" class="notice" :class="{ rejected: noticeKind === 'reject' }" role="status" aria-live="polite">
        <span>{{ notice }}</span>
        <button type="button" class="notice-x" aria-label="关闭提示" @click="notice=''">×</button>
      </div>
      <div v-if="loadError" class="err" role="alert">
        {{ loadError }}
        <button type="button" class="link-btn" @click="refresh">重新读取</button>
      </div>
      <div class="panel">
        <div class="panel-head">外藩列国 <span v-if="countries.length" class="status-chip">{{ countries.length }} 国</span></div>
        <p v-if="loading" class="row"><span>载入中…</span></p>
        <p v-else-if="!countries.length" class="empty">暂未接得外藩国书。</p>
        <div v-else class="picklist">
          <button v-for="c in countries" :key="c.id" class="pick" :class="{on:cid===c.id}"
                  @click="cid=c.id"
                  :title="countryTitle(c)">
            <span>{{ c.name }}</span>
            <span v-if="c.diyi!=null" class="pill-enemy" :class="{ war: c.diyi >= 800, friendly: c.diyi < 400 }">敌意 {{ c.diyi }}</span>
            <span v-if="c.waijiao === 1" class="pill-done">本月已交涉</span>
            <span v-if="c.suoyao === 1" class="pill-done">本月已索贡</span>
          </button>
        </div>
        <div v-if="pickedCountry" class="country-card">
          <div class="country-main">
            <b>{{ pickedCountry.name }}</b>
            <span>{{ relationLabel(pickedCountry) }}</span>
            <span v-if="pickedCountry.favor != null">好感 {{ pickedCountry.favor }}</span>
          </div>
          <div class="country-stats">
            <span>敌意 {{ pickedCountry.diyi ?? '—' }} <em>{{ enemyHint(pickedCountry) }}</em></span>
            <span>兵力 {{ fmtWan(pickedCountry.jundui) }}</span>
            <span>本月交涉：{{ pickedCountry.waijiao === 1 ? '已办' : '未办' }}</span>
            <span>本月索贡：{{ pickedCountry.suoyao === 1 ? '已办' : '未办' }}</span>
            <span v-if="pickedCountry.maoyi_count">商队 {{ pickedCountry.maoyi_count }} 支</span>
          </div>
        </div>
      </div>
      <div class="panel">
        <div class="panel-head">外交六事 <span class="status-chip guide">直接落账</span></div>
        <p class="row"><span>联姻六面骰五成 · 结盟须友善（敌意 &lt; 400）· 交涉、贸易、索贡各依本月度额办理</span></p>
        <div class="btns">
          <button v-for="(label,k) in DIP" :key="k" class="abtn"
                  :disabled="cid==null || !!actionBlockedReason(k)"
                  :title="actionBlockedReason(k) || actionHint(k)"
                  @click="go(k)">{{ label }}</button>
        </div>
        <p class="note">
          先点上方选定一国{{ pickedCountry ? '（已选：'+pickedCountry.name+'）' : '' }}。
          本版六项御批后按结果办理，均不额外推进行动时辰。
        </p>
      </div>
      <DirectAction v-model="dipOpen" :title="'宣政殿 · '+(dipAction?DIP[dipAction]:'')" :build-intent="buildDip" @settled="onSettled">
        <div class="da-row"><span class="da-k">对象国</span><span>{{ pickedCountry?pickedCountry.name:'未选' }}</span></div>
        <template v-if="pickedCountry">
          <div class="da-row"><span class="da-k">当前国势</span>
            <span>敌意 {{ pickedCountry.diyi ?? '—' }} · {{ relationLabel(pickedCountry) }} · 好感 {{ pickedCountry.favor ?? '—' }}</span></div>
          <div class="da-row"><span class="da-k">本月台账</span>
            <span>交涉{{ pickedCountry.waijiao === 1 ? '已办' : '未办' }} · 索贡{{ pickedCountry.suoyao === 1 ? '已办' : '未办' }}</span></div>
        </template>
        <p class="note">{{ dipAction ? actionHint(dipAction) : '' }}</p>
        <p class="note">朱批准奏后按原版判定并更新该国外交账；联盟可能受挫而关系不变。本页动作不自动触发使者剧情或推进时辰。</p>
      </DirectAction>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import DirectAction from '../components/DirectAction.vue'
import { getJSON, sceneUrl } from '../api'
import { useGameSession } from '../game-session'

const game = useGameSession()
const countries = ref([]), loading = ref(true), loadError = ref('')
const notice = ref(''), noticeKind = ref('approve')
const cid = ref(null), dipAction = ref(null)
let refreshSeq = 0
const dipOpen = computed({ get:()=>dipAction.value!=null, set:v=>{ if(!v) dipAction.value=null } })
const pickedCountry = computed(()=>countries.value.find(c=>c.id===cid.value))
const DIP = { waijiao:'交涉', lianyin:'联姻和亲', lianmeng:'结盟', chenshu:'收为臣属', maoyi:'通商贸易', suoyao:'索要进贡' }
const ACTION_DESC = {
  waijiao: '遣使交涉，并记本月外交已办。',
  lianyin: '六面骰五成概率和亲：成功时交战敌意（≥800）降为 500，其余敌意降 100；失败增敌意 100。',
  lianmeng: '须敌意低于 400；尊敬成功率 30%，友善成功率 10%。成约写双边好感 36，失败不改关系，不消耗皇威。',
  chenshu: '我方总战力须至少为对方十倍，且对方非死战、主君非坚毅或霸道；成功只改臣属关系、好感记 36，不改敌意。',
  maoyi: '遣使通商，记一支 12 回合商队，并记本月外交已办。',
  suoyao: '索要进贡，记本月索贡已办；有索贡点数时耗 1 点，敌意上升 10–15，国力增 50。',
}
const buildDip = () => {
  if (!dipAction.value || cid.value==null) return null
  return { action:dipAction.value, agent:'chancellor', country:cid.value, rationale:DIP[dipAction.value] }
}
function go(a){ if(cid.value==null) return; dipAction.value=a }

function fmtWan(v) {
  if (v == null) return '—'
  return v >= 10000 ? (v / 10000).toFixed(1) + ' 万' : String(v)
}
function relationLabel(c) {
  if (c?.relation === 1) return '已结盟'
  if (c?.relation === 2) return '已臣属'
  return '普通关系'
}
function enemyHint(c) {
  const d = Number(c?.diyi ?? 0)
  if (d >= 950) return '死战'
  if (d >= 800) return '交战'
  if (d >= 400) return '戒备'
  if (d >= 100) return '友善'
  return '亲善'
}
function countryTitle(c) {
  const parts = []
  if (c.diyi != null) parts.push(`敌意 ${c.diyi}（${enemyHint(c)}）`)
  if (c.waijiao === 1) parts.push('本月已交涉')
  if (c.suoyao === 1) parts.push('本月已索贡')
  return parts.join(' · ')
}
function actionHint(a) { return ACTION_DESC[a] || '' }
function actionBlockedReason(a) {
  const c = pickedCountry.value
  if (!c) return '请先选定一国'
  if (a === 'waijiao' && c.waijiao === 1) return '本月已遣使交涉，下月再议'
  if (a === 'maoyi' && (c.waijiao === 1 || c.maoyi_count > 0)) {
    return c.maoyi_count > 0 ? '该国已有商队往来' : '本月已遣使交涉，下月再议贸易'
  }
  if (a === 'suoyao' && c.suoyao === 1) return '本月已向该国索贡'
  if (a === 'lianmeng') {
    if (c.relation === 1) return '两国已缔盟约'
    if (c.relation === 2) return '该国已为臣属'
    if (Number(c.diyi ?? 0) >= 400) return '须先修好至友善（敌意低于 400）'
  }
  if (a === 'chenshu') {
    if (c.relation === 1) return '两国已缔盟约，须先解除联盟再议臣属'
    if (c.relation === 2) return '该国已是臣属'
    if (Number(c.diyi ?? 0) >= 950) return '两国已是死战关系，须先化解死战'
  }
  return ''
}
function describeSettlement(applied) {
  const settlement = applied?.['结算']
  const hiddenKeys = new Set(['时辰', '跨天', '月结', '晕倒台词'])
  const details = settlement && typeof settlement === 'object'
    ? Object.entries(settlement)
      .filter(([key, value]) => !hiddenKeys.has(key) && value != null)
      .map(([key, value]) => typeof value === 'object' ? JSON.stringify(value) : `${key}：${value}`)
    : []
  const main = details.length ? details.join(' · ') : (applied?.['御批指引'] || '御批已准')
  const parts = [main]
  if (settlement?.['时辰']) parts.push(`时辰：${settlement['时辰']}`)
  if (settlement?.['跨天']) parts.push(settlement['跨天'])
  else if (applied?.action in DIP) {
    const unchanged = settlement?.['关系'] === '未变'
    parts.push(unchanged
      ? '本项已审结，外交账未变，不额外推进时辰'
      : '外交账已更新，本项不额外推进时辰')
  }
  return parts.join(' · ')
}

async function refresh() {
  const seq = ++refreshSeq
  loading.value = true
  loadError.value = ''
  try {
    const j = await getJSON('/api/state/diplomacy')
    if (seq !== refreshSeq) return
    if (!j || j.ok === false || j.error) throw new Error(j?.reason || j?.error || '外交名册读取失败')
    countries.value = (j.countries || []).filter(c => c.name && c.name !== '叛军')
    if (!countries.value.some(c => c.id === cid.value)) cid.value = countries.value[0]?.id ?? null
  } catch (e) {
    if (seq !== refreshSeq) return
    loadError.value = '外藩名录暂未送达：' + (e?.message || '读取失败')
  } finally {
    if (seq === refreshSeq) loading.value = false
  }
}

async function onSettled(ev) {
  if (!ev || ev.op === 'retry') return
  noticeKind.value = ev.op
  if (ev.op === 'approve') {
    const applied = ev.resp?.applied?.[0] || {}
    notice.value = describeSettlement(applied)
  } else {
    notice.value = '御批已驳，外藩账册未作改动。'
  }
  await refresh()
}

watch(() => [game.active, game.activeSave?.rev], refresh, { immediate: true })
</script>

<style scoped>
.scene-page { height: 100vh; display: flex; flex-direction: column;
  color: var(--ink); font-family: var(--font-song, "STSong", serif); }

.topbar { display: flex; align-items: center; gap: 1rem; padding: .5rem 1.2rem; }

.back { color: var(--ink-dim); text-decoration: none; } .back:hover { color: var(--jin); }
.title { font-size: 1.1rem; letter-spacing: .2em; color: var(--jin); }
.body { flex: 1; padding: 1.4rem 1.6rem; overflow-y: auto; }
.tip { color: var(--ink-dim); font-size: .85rem; margin-bottom: 1.2rem; }
.panel { background: rgba(30,24,18,.58); backdrop-filter: blur(6px); border: 1px solid rgba(201,164,92,.3);
  border-radius: 4px; padding: .9rem 1.1rem; margin-bottom: 1rem; }
.panel-head { color: var(--jin); letter-spacing: .15em; margin-bottom: .6rem; font-size: 1rem; }
.panel-head { display: flex; align-items: center; justify-content: space-between; gap: .8rem; }
.row { display: flex; justify-content: space-between; padding: .3rem 0;
  color: var(--ink-dim); font-size: .88rem; border-bottom: 1px dashed rgba(201,164,92,.15); }
.btns { display: flex; gap: .6rem; flex-wrap: wrap; margin-top: .7rem; }
.abtn { background: linear-gradient(180deg, #6e2a4a, #4a1a30); color: #f3e6c8;
  border: 1px solid rgba(201,164,92,.5); border-radius: 3px;
  padding: .4rem 1rem; font-family: inherit; letter-spacing: .15em; cursor: pointer; font-size: .85rem; }
.abtn:hover:not(:disabled) { border-color: var(--jin); }
.abtn:disabled { opacity: .4; cursor: default; }
.notice { display: flex; align-items: flex-start; justify-content: space-between; gap: 1rem;
  margin-bottom: 1rem; padding: .65rem .85rem; border: 1px solid rgba(131,177,121,.55);
  border-radius: 4px; background: rgba(67,103,62,.22); color: #dcebd3; font-size: .86rem; line-height: 1.65; }
.notice.rejected { border-color: rgba(201,164,92,.48); background: rgba(112,91,48,.2); color: #eadbb6; }
.notice-x, .link-btn { color: inherit; font-family: inherit; cursor: pointer; }
.notice-x { border: 0; background: transparent; font-size: 1.05rem; line-height: 1; padding: 0 .1rem; }
.link-btn { margin-left: .6rem; border: 0; border-bottom: 1px solid currentColor; background: transparent; padding: 0; }
.err { margin-bottom: 1rem; padding: .55rem .8rem; border: 1px solid rgba(232,115,92,.5);
  border-radius: 4px; background: rgba(120,48,35,.22); color: #f0b2a1; font-size: .85rem; }
.status-chip { flex: none; padding: .05rem .5rem; border: 1px solid rgba(131,177,121,.5);
  border-radius: 10px; color: #c5dfbd; font-size: .72rem; letter-spacing: .05em; }
.status-chip.guide { border-color: rgba(201,164,92,.5); color: #e2ca91; }
.da-row { display: flex; gap: .6rem; margin: .35rem 0; font-size: .92rem; color: var(--ink); }
.da-k { flex: none; width: 3.4em; color: var(--ink-dim); }
.picklist { display: flex; flex-wrap: wrap; gap: .5rem; max-height: 14rem; overflow-y: auto; }
.pick { display: inline-flex; align-items: center; gap: .38rem; padding: .3rem .8rem; font-size: .82rem; cursor: pointer; font-family: inherit;
  color: var(--jin-dim); background: transparent; border: 1px solid rgba(201,164,92,.35); border-radius: 10px; }
.pick:hover { color: var(--jin); border-color: var(--jin); }
.pick.on { color: #14100c; background: var(--jin); border-color: var(--jin); }
.pill-enemy, .pill-done { font-size: .68rem; padding: .02rem .32rem; border-radius: 7px; border: 1px solid currentColor; }
.pill-enemy { color: #d98c7d; }
.pill-enemy.friendly { color: #9cc99a; }
.pill-enemy.war { color: #ef7469; }
.pill-done { color: #bdaf8c; }
.pick.on .pill-enemy, .pick.on .pill-done { color: #342817; }
.country-card { margin-top: .8rem; padding-top: .7rem; border-top: 1px dashed rgba(201,164,92,.24); }
.country-main { display: flex; align-items: baseline; gap: .8rem; color: var(--ink); }
.country-main b { color: var(--jin); font-weight: normal; letter-spacing: .12em; }
.country-main span { color: var(--ink-dim); font-size: .78rem; }
.country-stats { display: flex; flex-wrap: wrap; gap: .35rem 1rem; margin-top: .35rem;
  color: var(--ink-dim); font-size: .78rem; }
.country-stats em { font-style: normal; color: #d7bb7c; }
.note { color: var(--ink-dim); font-size: .75rem; margin-top: .6rem; }
.empty { color: var(--ink-dim); font-size: .84rem; padding: .4rem 0; }
</style>
