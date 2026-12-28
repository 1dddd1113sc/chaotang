<template>
  <div class="selection-scene" :data-phase="motionPhase" :data-departure="departureKind"
       :style="{ '--selection-bg': `url('${sceneUrl('chuxiu')}')` }">
    <header class="selection-header">
      <router-link to="/harem">‹ 回后宫</router-link>
      <h1>储秀殿</h1>
      <span v-if="batch">第 {{ batch }} 届殿选</span>
      <button type="button" :disabled="motionBusy || loading" @click="openSelection = true">传旨开选秀</button>
    </header>

    <div v-if="error" class="scene-feedback" role="alert">
      {{ error }}<button type="button" @click="reload">重新传取名册</button>
    </div>
    <div v-else-if="loading" class="scene-feedback" role="status">内侍正在传取名册…</div>

    <div class="selection-body" :aria-busy="motionBusy || loading">
      <aside v-if="current && (motionPhase === 'presenting' || motionPhase === 'departing')" class="candidate-profile">
        <p class="profile-rank">{{ current.名号 }}</p>
        <h2>{{ current.holder }}</h2>
        <p class="profile-age">{{ current.profile?.age ?? '年龄待核' }} 岁<span v-if="current.profile?.xingge"> · {{ current.profile.xingge }}</span></p>
        <details class="candidate-record">
          <summary>家世与才艺</summary>
          <p v-if="current.profile?.family">{{ current.profile.family }}</p>
          <dl><div v-for="(value, label) in current.profile?.attrs" :key="label"><dt>{{ label }}</dt><dd>{{ value }}</dd></div></dl>
        </details>
        <p v-if="current.profile?.state?.length" class="condition">{{ current.profile.state.join(' · ') }}</p>
      </aside>

      <div class="candidate-stage" aria-label="御前候见" :data-phase="motionPhase" :data-departure="departureKind">
        <span class="palace-curtain left" aria-hidden="true"></span>
        <span class="palace-curtain right" aria-hidden="true"></span>
        <div v-if="motionPhase === 'calling'" class="summon-gate" role="status" aria-live="assertive">
          <span>储秀殿 · 宣</span>
          <strong>{{ announcedName }}</strong>
          <small>内侍启帘，请入殿觐见</small>
        </div>
        <Transition name="candidate" mode="out-in">
          <div v-if="stageCandidate" :key="stageCandidate.id" class="candidate-figure">
            <Portrait :candidates="portraitCandidates(stageCandidate.id, stageCandidate.portrait)"
                      :name="stageCandidate.holder" state="selected" />
          </div>
        </Transition>
        <span v-if="motionPhase === 'entering'" class="entry-caption">趋步入殿</span>
      </div>

      <aside class="candidate-roster" aria-label="储秀名册">
        <div class="roster-tabs" role="group" aria-label="名册范围">
          <button type="button" :disabled="motionBusy || loading" :aria-pressed="tab === 'pending'" @click="chooseTab('pending')">待殿选 {{ pending.length }}</button>
          <button type="button" :disabled="motionBusy || loading" :aria-pressed="tab === 'resident'" @click="chooseTab('resident')">留居 {{ resident.length }}</button>
        </div>
        <ol v-if="visibleCast.length">
          <li v-for="candidate in visibleCast" :key="candidate.id">
            <button type="button" :disabled="motionBusy" :class="{ active: stageCandidate?.id === candidate.id }"
                    :aria-current="stageCandidate?.id === candidate.id ? 'true' : undefined" @click="callCandidate(candidate)">
              <span>{{ candidate.holder }}</span><small>{{ current?.id === candidate.id ? '御前' : '候见' }}</small>
            </button>
          </li>
        </ol>
        <p v-else class="roster-empty">{{ tab === 'pending' ? '本届殿选已毕。可查看留居名册，或传旨开选秀。' : '储秀阁暂无留居美人。' }}</p>
      </aside>
    </div>

    <section class="selection-dialogue" aria-label="储秀殿奏报" aria-live="polite">
      <span class="speaker">{{ motionPhase === 'calling' ? '内侍' : stageCandidate?.impression?.text && !notice ? '殿前' : '司礼监' }}</span>
      <button v-if="current?.selection_story?.entries?.length && motionPhase === 'presenting'" class="records-open" @click="openStory">殿选记事</button>
      <p v-if="motionPhase === 'calling'">宣 {{ announcedName }} 入殿，内侍启帘引至御前。</p>
      <p v-else-if="notice">{{ notice }}</p>
      <p v-else-if="stageCandidate && motionPhase !== 'entering'">{{ introduction }}</p>
      <p v-else-if="stageCandidate && motionPhase === 'entering'">{{ stageCandidate.holder }}正由殿外趋步而来，众人屏息肃立。</p>
      <p v-else-if="visibleCast.length">{{ tab === 'pending' ? '秀女在殿外候旨，请陛下传见。' : '留居美人已呈上名册，请陛下点名传见。' }}</p>
      <p v-else>储秀殿候旨。传旨开选秀后，新进候选依名册入殿。</p>
      <div v-if="current && motionPhase === 'presenting'" class="selection-actions">
        <button ref="askButton" type="button" class="talk" @click="questionCandidate">召前问话</button>
        <button type="button" class="admit" @click="decide('admit')">册入后宫</button>
        <button v-if="current.selection_status === 'pending'" type="button" @click="decide('retain')">留居储秀阁</button>
        <button type="button" @click="decide('dismiss')">退选出宫</button>
      </div>
      <div v-else-if="!loading && !motionBusy" class="selection-actions">
        <button v-if="visibleCast.length" type="button" class="talk" @click="callCandidate(visibleCast[0])">{{ tab === 'pending' ? '传下一位' : '传见留居美人' }}</button>
        <button v-if="lastAdmitted" type="button" @click="router.push('/harem')">移驾后宫</button>
        <button v-if="tab === 'pending' && !pending.length && resident.length" type="button" @click="chooseTab('resident')">查看留居名册</button>
      </div>
    </section>

    <GameDialog v-model="reading" title="殿选记事">
      <template v-if="current?.selection_story">
        <p>{{ current.holder }} · 第 {{ index + 1 }} / {{ current.selection_story.entries.length }} 则</p>
        <p aria-live="polite" class="story-entry">{{ current.selection_story.entries[index]?.text }}</p>
        <p v-if="current.selection_story.reply">{{ current.selection_story.reply }} · {{ current.selection_story.reward }}（已记入宫籍）</p>
        <div class="story-buttons">
          <button v-if="index" class="ui-btn" @click="index--">上一则</button>
          <button v-if="index + 1 < current.selection_story.entries.length" class="ui-btn" @click="index++">下一则</button>
          <template v-else-if="!current.selection_story.reply">
            <button class="ui-btn" @click="comment('praise')">嘉勉 · 宠爱 +1</button>
            <button class="ui-btn" @click="comment('study')">勉学 · 经验 +1</button>
          </template>
        </div>
        <p v-if="!current.selection_story.reply">批语随留居或册入奏折一同生效，每人限一次。</p>
      </template>
    </GameDialog>
    <DirectAction v-model="openSelection" title="开选秀" :build-intent="buildSelection" @settled="onSelectionSettled">
      <p>传司礼监会同礼部，呈进十名新候选，录明姓名、家世、性情。御批后进入本殿名册，逐人问话裁定。</p>
    </DirectAction>
    <DirectAction v-model="decisionOpen" :title="decisionTitle" :build-intent="buildDecision" @settled="onDecisionSettled">
      <p>{{ decisionTarget?.holder }} · {{ decisionTitle }}</p>
      <p>{{ decisionDescription }}</p>
      <p v-if="decisionOp !== 'dismiss' && response">随旨记入 · {{ response === 'praise' ? '嘉勉，宠爱 +1' : '勉学，经验 +1' }}</p>
      <p class="decision-time">御批办结耗一时段。深夜办结后进入下月，宫中与朝政一并结算。</p>
    </DirectAction>
  </div>
</template>

<script setup>
import { computed, ref, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { getJSON, portraitCandidates, sceneUrl } from '../api'
import { useGameSession } from '../game-session'
import Portrait from '../components/Portrait.vue'
import GameDialog from '../components/GameDialog.vue'
import DirectAction from '../components/DirectAction.vue'

const router = useRouter()
const askButton = ref(null)
const game = useGameSession()
const cast = ref([])
const batch = ref(0)
const tab = ref('pending')
const selectedId = ref(null)
const departing = ref(null)
const motionPhase = ref('idle')
const departureKind = ref('')
const announcedName = ref('')
const loading = ref(true)
const error = ref('')
const notice = ref('')
const lastAdmitted = ref(false)
const openSelection = ref(false)
const decisionOpen = ref(false)
const decisionOp = ref('admit')
const decisionTarget = ref(null)
let request = 0
let motionRequest = 0
let motionTimer = null
let disposed = false
const pending = computed(() => cast.value.filter(candidate => candidate.selection_status === 'pending'))
const resident = computed(() => cast.value.filter(candidate => candidate.selection_status !== 'pending'))
const visibleCast = computed(() => tab.value === 'pending' ? pending.value : resident.value)
const current = computed(() => visibleCast.value.find(candidate => candidate.id === selectedId.value) || null)
const stageCandidate = computed(() => departing.value || current.value)
const reading = ref(false), response = ref(''), index = ref(0)
function openStory() { index.value = 0; reading.value = true }
function comment(value) {
  reading.value = false
  response.value = value
  notice.value = value === 'praise' ? '已拟嘉勉，待留居或册入时随旨记入。' : '已拟勉学，待留居或册入时随旨记入。'
}
watch(() => [game.active, current.value?.id, current.value?.selection_status, current.value?.selection_story?.reply].join('|'), () => {
  reading.value = false
  response.value = ''
})
const motionBusy = computed(() => !['idle', 'presenting'].includes(motionPhase.value))
const introduction = computed(() => {
  const candidate = stageCandidate.value
  if (!candidate) return ''
  const facts = []
  if (candidate.profile?.age != null) facts.push(`年 ${candidate.profile.age} 岁`)
  if (candidate.profile?.family) facts.push(`出身${candidate.profile.family}`)
  const last = candidate.last_visit
  const meeting = Array.isArray(last) && last.length === 3
    ? `上次于${last[0]}年${Number(last[1]) + 1}月${['清晨', '晌午', '晚上', '深夜'][last[2]] || ''}面圣。`
    : ''
  const entrance = candidate.visits > 0
    ? `${candidate.holder}再入殿中候旨。${meeting}`
    : candidate.impression?.text || `${candidate.holder}已由内侍引入殿中。`
  return `${entrance}${facts.length ? facts.join('，') + '。' : ''}${candidate.selection_status === 'pending' ? '请陛下问话，裁定去留。' : '现留居储秀阁，候陛下召见。'}`
})
const decisionTitle = computed(() => ({ admit: '册入后宫', retain: '留居储秀阁', dismiss: '退选出宫' })[decisionOp.value])
const decisionDescription = computed(() => ({
  admit: '以选侍身份入后宫，原有姓名、家世和人物档案随身迁入。此后可在后宫召见与册封。',
  retain: '留在储秀阁继续候旨，可随时回来问话并裁定册入。',
  dismiss: '遣出宫归家，退出本次候选名册。',
})[decisionOp.value])
const storageKey = () => `yzg2_chuxiu:${game.active || 'none'}`
function remember() {
  try { sessionStorage.setItem(storageKey(), JSON.stringify({ id: selectedId.value, tab: tab.value, notice: notice.value, lastAdmitted: lastAdmitted.value })) } catch { /* 本场位置继续保留 */ }
}
function reducedMotion() {
  return document.documentElement.dataset.motion === 'reduced' ||
    window.matchMedia?.('(prefers-reduced-motion: reduce)').matches === true
}
function pause(ms, generation) {
  return new Promise(resolve => {
    if (generation !== motionRequest) { resolve(false); return }
    if (reducedMotion()) { queueMicrotask(() => resolve(generation === motionRequest)); return }
    motionTimer = setTimeout(() => resolve(generation === motionRequest), ms)
  })
}
function stopMotion() {
  motionRequest++
  clearTimeout(motionTimer)
  motionTimer = null
}
function restore() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(storageKey()) || '{}')
    tab.value = saved.tab === 'resident' ? 'resident' : 'pending'
    selectedId.value = saved.id ?? null
    notice.value = selectedId.value == null ? String(saved.notice || '') : ''
    lastAdmitted.value = saved.lastAdmitted === true
  } catch { selectedId.value = null }
}
function chooseTab(value) {
  if (motionBusy.value || loading.value) return
  stopMotion()
  tab.value = value
  selectedId.value = null
  departing.value = null
  motionPhase.value = 'idle'
  departureKind.value = ''
  announcedName.value = ''
  notice.value = ''
  lastAdmitted.value = false
  remember()
}
async function callCandidate(candidate) {
  if (!candidate || loading.value || motionBusy.value) return
  stopMotion()
  const generation = motionRequest
  notice.value = ''
  lastAdmitted.value = false
  departing.value = null
  departureKind.value = ''
  announcedName.value = candidate.holder
  selectedId.value = null
  motionPhase.value = 'calling'
  if (!await pause(420, generation) || disposed) return
  selectedId.value = candidate.id
  motionPhase.value = 'entering'
  if (!await pause(680, generation) || disposed) return
  announcedName.value = ''
  motionPhase.value = 'presenting'
  remember()
  await nextTick()
  if (!disposed && generation === motionRequest) askButton.value?.focus()
}
function questionCandidate() {
  if (!current.value || motionPhase.value !== 'presenting') return
  remember()
  router.push({ path: `/chat/role:${current.value.id}`, query: {
    from: 'chuxiu', slot: game.active,
  } })
}
function decide(op) {
  if (!current.value || motionPhase.value !== 'presenting') return
  decisionTarget.value = { ...current.value }
  decisionOp.value = op
  decisionOpen.value = true
}
function buildSelection() {
  return { action: 'kejuxuanju', agent: 'taijian', op: 'xuanxiu', rationale: '开选秀，呈候选名册于储秀殿' }
}
function buildDecision() {
  return decisionTarget.value ? { action: 'select_consort', agent: 'taijian', op: decisionOp.value,
    ...(response.value && decisionOp.value !== 'dismiss' ? {response:response.value, entries:decisionTarget.value.selection_story.entries.map(e => e.id)} : {}),
    target_role: decisionTarget.value.id, target_name: decisionTarget.value.holder,
    rationale: `${decisionTitle.value}：${decisionTarget.value.holder}` } : null
}
async function onSelectionSettled(event) {
  if (event?.op !== 'approve') return
  stopMotion()
  tab.value = 'pending'
  selectedId.value = null
  departing.value = null
  motionPhase.value = 'idle'
  departureKind.value = ''
  announcedName.value = ''
  notice.value = '选秀诏旨已下，新进候选在殿外候旨。请陛下传见第一位。'
  lastAdmitted.value = false
  remember()
  await reload()
}
async function onDecisionSettled(event) {
  if (event?.op !== 'approve') return
  const op = decisionOp.value
  const target = decisionTarget.value
  const destination = { admit: '随内侍移往后宫，候选名籍已迁入宫册', retain: '辞出殿门，回储秀阁候旨', dismiss: '辞出殿门，由内侍安排出宫归家' }[decisionOp.value]
  stopMotion()
  const generation = motionRequest
  departing.value = target ? { ...target } : current.value ? { ...current.value } : null
  departureKind.value = op
  motionPhase.value = 'departing'
  notice.value = `${target?.holder || '候选'}领旨，${destination}。`
  lastAdmitted.value = op === 'admit'
  selectedId.value = null
  if (!await pause(620, generation) || disposed) return
  departing.value = null
  departureKind.value = ''
  motionPhase.value = 'idle'
  remember()
  await reload()
}
async function reload() {
  const generation = ++request
  const slot = game.active
  loading.value = true
  error.value = ''
  try {
    const result = await getJSON('/api/scene/cast?scene=chuxiu')
    if (disposed || generation !== request || slot !== game.active) return
    cast.value = result.cast || []
    batch.value = result.batch || 0
    const restored = selectedId.value != null &&
      visibleCast.value.some(candidate => candidate.id === selectedId.value)
    if (!restored) {
      selectedId.value = null
      if (motionPhase.value === 'presenting') motionPhase.value = 'idle'
    } else if (motionPhase.value === 'idle') {
      // 刷新或切档时名册会晚于 sessionStorage 恢复；人物已完整复原后
      // 必须同步进入御前呈见阶段，避免只显示立绘而丢掉档案与裁定按钮。
      announcedName.value = ''
      motionPhase.value = 'presenting'
      nextTick(() => { if (!disposed && generation === request) askButton.value?.focus() })
    }
    remember()
  } catch (failure) {
    if (!disposed && generation === request) error.value = `名册暂未送达，${failure.message}`
  } finally { if (!disposed && generation === request) loading.value = false }
}
watch(() => game.active, () => {
  stopMotion()
  cast.value = []
  departing.value = null
  motionPhase.value = 'idle'
  notice.value = ''
  decisionOpen.value = false
  openSelection.value = false
  restore()
  reload()
})
watch(() => game.activeSave?.rev, (rev, previous) => {
  if (rev === previous || motionBusy.value) return
  reload()
})
onMounted(() => { restore(); reload() })
onBeforeUnmount(() => { disposed = true; request++; stopMotion() })
</script>

<style scoped>
.records-open { position:absolute; right:12px; top:2px; color:var(--jin); padding:.45rem .8rem; margin-left:.8rem; min-height:44px; font:inherit; border:1px solid #c9a45c80; background:#38291a; cursor:pointer }
.story-buttons { display:flex; flex-wrap:wrap; gap:.6rem }
.story-buttons button { min-height:44px }
.story-entry { line-height:1.9; padding:1rem; border-left:2px solid var(--jin); background:#c9a45c11 }
.records-open:focus-visible, .story-buttons button:focus-visible { outline:2px solid var(--jin); outline-offset:2px }
.selection-scene { height:100%; min-height:0; display:flex; flex-direction:column; position:relative; isolation:isolate; color:#eee2c9; background:#241e16 var(--selection-bg) center center/cover no-repeat; font-family:var(--font-song,"STSong",serif); }
.selection-scene::before { content:''; position:absolute; inset:0; z-index:-1; background:linear-gradient(90deg,#151610bc,transparent 42%,#141b1999),linear-gradient(0deg,#14130de0,transparent 42%,#15130c70); }
:global(.game-viewport > .selection-scene:has(~ .enc-bar)) { box-sizing:border-box; padding-bottom:76px; }
.selection-header { display:flex; align-items:center; gap:22px; padding:18px 28px; min-height:64px; box-sizing:border-box; }
.selection-header a { color:#e0cfab; text-decoration:none; padding:10px 0; }
.selection-header h1 { font-size:24px; font-weight:400; margin:0; letter-spacing:.22em; color:#f2d8a0; }
.selection-header>span { font-size:13px; color:#d1c5ac; }
.selection-header>button { margin-left:auto; }
button { font:inherit; min-height:44px; padding:10px 17px; border:1px solid #c5a36a75; border-radius:3px; background:#231e17d9; color:#e9d7b1; cursor:pointer; }
button:hover { background:#4b3b24ed; border-color:#e6c283; }
button:focus-visible,a:focus-visible { outline:2px solid #f5d695; outline-offset:3px; }
.selection-body { display:grid; grid-template-columns:minmax(190px,250px) minmax(0,1fr) 230px; gap:22px; min-height:0; flex:1; padding:8px 28px 0; }
.candidate-profile { grid-column:1; grid-row:1; align-self:start; margin-top:24px; padding:24px; background:linear-gradient(135deg,#23251fe8,#1d2018bd); border:1px solid #cab48150; border-top:2px solid #b9a079; box-shadow:0 12px 32px #0003; }
.profile-rank { color:#bca87e; letter-spacing:.16em; margin:0; font-size:13px; }
.candidate-profile h2 { font-weight:400; font-size:30px; color:#f1dfb3; margin:14px 0 12px; letter-spacing:.12em; }
.candidate-profile p { line-height:1.8; font-size:13px; color:#d1c5ac; }
.candidate-record summary { min-height:44px; display:flex; align-items:center; color:#e5cea0; cursor:pointer; font-size:13px; }.candidate-record[open] { max-height:210px; overflow:auto; }
.candidate-record dl { display:grid; grid-template-columns:1fr 1fr; gap:12px 18px; margin:20px 0 0; padding-top:18px; border-top:1px solid #a48a5e50; }
.candidate-profile dl div { display:flex; justify-content:space-between; gap:10px; font-size:13px; }.candidate-profile dt { color:#c0b697; }.candidate-profile dd { margin:0; color:#eee1bc; }
.candidate-stage { grid-column:2; grid-row:1; display:flex; align-items:flex-end; justify-content:center; min-height:0; position:relative; }
.candidate-figure { position:absolute; z-index:2; bottom:0; left:0; right:0; height:100%; max-height:560px; display:flex; align-items:flex-end; justify-content:center; filter:drop-shadow(0 20px 20px #15150b88); transition:opacity .46s ease,transform .58s cubic-bezier(.16,.76,.24,1),filter .46s ease; }
.palace-curtain { position:absolute; z-index:4; top:5%; bottom:0; width:52%; pointer-events:none; opacity:0; background:repeating-linear-gradient(90deg,#13313be8 0,#1e4a55ed 16%,#112c35e8 33%,#275b64e8 50%,#112c35ed 68%,#1d4852e8 86%,#10262ee8 100%); border-top:5px solid #c29a55; box-shadow:inset 0 0 44px #071317e8,0 0 32px #07131799; transition:transform .52s cubic-bezier(.22,.72,.18,1),opacity .2s ease; }
.palace-curtain::after { content:''; position:absolute; inset:0; background:linear-gradient(90deg,#0007,transparent 25%,#ffffff12 50%,transparent 72%,#0007),repeating-linear-gradient(0deg,transparent 0 34px,#d3ae6d22 35px 36px); }
.palace-curtain.left { left:0; transform:translateX(-104%); border-right:4px solid #d6b36c; }
.palace-curtain.right { right:0; transform:translateX(104%); border-left:4px solid #d6b36c; }
.candidate-stage[data-phase=calling] .palace-curtain { opacity:1; transform:translateX(0); }
.candidate-stage[data-phase=entering] .palace-curtain { opacity:.22; transform:translateX(-96%); }
.candidate-stage[data-phase=entering] .palace-curtain.right { transform:translateX(96%); }
.candidate-stage[data-phase=presenting] .palace-curtain,.candidate-stage[data-phase=departing] .palace-curtain { opacity:0; transform:translateX(-100%); }
.candidate-stage[data-phase=presenting] .palace-curtain.right,.candidate-stage[data-phase=departing] .palace-curtain.right { transform:translateX(100%); }
.summon-gate { position:absolute; z-index:6; top:50%; left:50%; transform:translate(-50%,-50%); min-width:230px; padding:20px 34px; text-align:center; color:#f2dba6; background:linear-gradient(180deg,#221c15ed,#14130ff2); border:1px solid #d7b372a6; box-shadow:0 18px 46px #0009,inset 0 0 0 4px #d7b37218; animation:summon-pulse .42s ease both; }
.summon-gate span,.summon-gate small { display:block; color:#c8b48b; letter-spacing:.22em; font-size:12px; }.summon-gate strong { display:block; margin:8px 0; font-size:27px; font-weight:400; letter-spacing:.18em; color:#ffe3a8; }.summon-gate small { letter-spacing:.08em; }
.entry-caption { position:absolute; z-index:5; bottom:8px; left:50%; transform:translateX(-50%); color:#f0d59e; background:#1b1710c9; border:1px solid #c8a96b66; padding:5px 14px; letter-spacing:.18em; font-size:12px; }
.candidate-stage[data-phase=departing] .candidate-figure { opacity:0; filter:drop-shadow(0 20px 20px #15150b88) blur(2px); }
.candidate-stage[data-phase=departing][data-departure=admit] .candidate-figure { transform:translateX(-42vw) rotate(-1.5deg); }
.candidate-stage[data-phase=departing][data-departure=retain] .candidate-figure { transform:translateX(38vw); }
.candidate-stage[data-phase=departing][data-departure=dismiss] .candidate-figure { transform:translateX(44vw) translateY(10px); }
.candidate-stage[data-phase=calling] .candidate-figure { opacity:0; }
.candidate-stage[data-phase=entering] .candidate-figure { animation:graceful-step 1.8s ease-in-out infinite alternate; }
@keyframes summon-pulse { from { opacity:0; transform:translate(-50%,-46%) scale(.97); } to { opacity:1; transform:translate(-50%,-50%) scale(1); } }
@keyframes graceful-step { from { filter:drop-shadow(0 20px 20px #15150b88) brightness(.96); } to { filter:drop-shadow(0 20px 28px #15150b99) brightness(1.04); } }
.candidate-roster { grid-column:3; grid-row:1; display:flex; flex-direction:column; min-height:0; max-height:420px; background:#19221edb; border:1px solid #b6a47b65; }
.roster-tabs { display:flex; flex-shrink:0; border-bottom:1px solid #c5a36a55; }.roster-tabs button { flex:1; padding:12px 6px; border:0; border-radius:0; background:transparent; font-size:14px; color:#a9b0a2; }.roster-tabs button[aria-pressed=true] { color:#f2d9a1; box-shadow:inset 0 -2px #d6b478; background:#a9915a18; }
.candidate-roster ol { list-style:none; padding:8px; margin:0; overflow-y:auto; scrollbar-width:thin; }.candidate-roster li+li { margin-top:2px; }.candidate-roster li button { display:flex; justify-content:space-between; align-items:center; width:100%; background:transparent; border:1px solid transparent; text-align:left; }.candidate-roster li button.active { border-color:#d5b87870; background:#a9905726; }.candidate-roster li small { color:#bdbda4; font-size:11px; }.roster-empty { padding:10px 18px; font-size:14px; line-height:1.8; color:#c9c4af; }
.selection-dialogue { flex-shrink:0; margin:0 28px 20px; padding:16px 24px 18px; position:relative; background:linear-gradient(90deg,#20251df5,#20231ded); border:1px solid #c4ac7780; box-shadow:0 -8px 32px #11160e35; min-height:115px; box-sizing:border-box; }
.speaker { display:inline-block; color:#eed39b; letter-spacing:.16em; font-size:15px; }.selection-dialogue>p { margin:16px 0 16px; font-size:15px; line-height:1.8; color:#e2dcc9; }.selection-actions { display:flex; gap:10px; flex-wrap:wrap; }.selection-actions .talk { background:#405249cc; border-color:#92a18e80; }.selection-actions .admit { background:#7e3828c9; border-color:#c39367; }.scene-feedback { position:absolute; z-index:2; top:80px; left:50%; transform:translateX(-50%); background:#29271bf2; padding:12px 18px; border:1px solid #b9945b; max-width:90%; }.scene-feedback button { margin-left:12px; }.decision-time { color:#cab994; font-size:13px; }
.candidate-enter-active { transition:opacity .42s ease,transform .62s cubic-bezier(.16,.76,.24,1),filter .42s ease; }.candidate-leave-active { transition:opacity .18s ease,transform .18s ease; }.candidate-enter-from { opacity:0; transform:translateX(34vw) scale(.96); filter:blur(3px); }.candidate-leave-to { opacity:0; transform:translateX(-20vw) scale(.97); }
@media(max-width:950px) { .selection-header { padding:12px 18px; gap:14px; }.selection-header>span { display:none; }.selection-body { grid-template-columns:180px minmax(0,1fr) 172px; gap:10px; padding:0 18px; }.candidate-profile { padding:16px; }.candidate-profile h2 { font-size:24px; }.candidate-record dl { grid-template-columns:1fr; gap:7px; }.selection-dialogue { margin:0 18px 14px; padding:14px 18px; } }
@media(max-width:650px) { .selection-header { min-height:60px; gap:12px; padding:8px 12px; }.selection-header h1 { font-size:19px; }.selection-header>button { font-size:12px; padding:6px 10px; }.selection-header a { font-size:13px; }.selection-body { grid-template-columns:minmax(0,1fr) 108px; grid-template-rows:minmax(0,1fr) auto; padding:0 10px; gap:4px 6px; }.candidate-stage { grid-column:1; grid-row:1; }.candidate-profile { grid-column:1; grid-row:2; margin:4px 0 0; padding:7px 10px; max-height:104px; overflow:auto; }.candidate-profile h2 { font-size:17px; margin:2px 0; }.candidate-profile .profile-rank,.candidate-profile .profile-age { display:inline; font-size:11px; margin-right:8px; }.candidate-record summary { min-height:34px; }.candidate-record[open] { max-height:160px; }.candidate-record dl { grid-template-columns:1fr 1fr; gap:5px 8px; margin:8px 0 0; padding-top:8px; }.candidate-record>p { margin:4px 0; }.candidate-roster { grid-column:2; grid-row:1 / span 2; max-height:none; }.candidate-roster li button { padding:8px 5px; font-size:12px; gap:2px; }.candidate-roster li small { display:none; }.roster-tabs button { font-size:11px; }.selection-dialogue { margin:0 10px 10px; padding:11px 12px; max-height:34%; overflow:auto; }.selection-dialogue>p { font-size:13px; margin:7px 0 9px; }.selection-actions { display:grid; grid-template-columns:1fr 1fr; gap:6px; }.selection-actions button { font-size:12px; padding:6px 5px; }.speaker { font-size:12px; }.roster-empty { padding:8px; font-size:12px; } }
@media(prefers-reduced-motion:reduce) { .candidate-enter-active,.candidate-leave-active,.candidate-figure,.palace-curtain { transition:none; animation:none !important; } .summon-gate { animation:none; } }
:global([data-motion=reduced]) .candidate-enter-active,:global([data-motion=reduced]) .candidate-leave-active,:global([data-motion=reduced]) .candidate-figure,:global([data-motion=reduced]) .palace-curtain { transition:none; animation:none !important; }
</style>
