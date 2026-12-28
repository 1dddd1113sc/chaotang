<template>
  <div class="scene-page yangxin" :style="{ '--bg': `url('${sceneBg}')` }">
    <header class="topbar">
      <router-link to="/palace" class="back">‹ 回紫禁城</router-link>
      <span class="title">养心殿 · 召对</span>
      <MemorialDesk />
    </header>
    <div class="body">
      <p class="tip">养心殿 · 静议国事。择一臣召见，或在殿内休憩。新信抵达后，可在下方阅信回书。</p>
      <div class="quick">
        <div class="quick-title">可召之臣</div>
        <div class="quick-list">
          <button v-if="castError" class="qbtn" @click="castRetry++">名册读取失败，重试</button>
          <button v-for="r in ministers" :key="r.role" class="qbtn" :disabled="r.vacant || !game.active"
                  @click="summon(r)">
            {{ r.名号 }}<template v-if="r.holder"> · {{ r.holder }}</template>
            <template v-if="r.vacant">（空悬）</template>
          </button>
        </div>
      </div>
      <p v-if="suggestedRest" class="tip">从西殿选定{{ REST_TITLE[suggestedRest] }}，{{ restEffect(suggestedRest) }}。<strong v-if="suggestedRest === 'shuiyitian'">睡整天将跨月。</strong></p>
      <div class="rest">
        <div class="quick-title">殿内</div>
        <button class="qbtn" :disabled="pressBusy" @click="openRest('xiuxi', 35, '殿内休息')">殿内休息</button>
        <button class="qbtn" :disabled="pressBusy" @click="openRest('shuiyitian', 36, '睡上一整天')">睡上一整天</button>
        <button class="qbtn" :disabled="pressBusy" @click="showDesk">查看奏折</button>
        <button class="qbtn youyuan" :disabled="pressBusy" @click="openRest('youyuan', 8, '移驾圆明园')">移驾圆明园游园</button>
        <router-link class="qbtn" to="/study">比较修习与休憩</router-link>
      </div>
      <!-- node77 按钮钩子（原版卡事件层）：点击功能按钮触发挂载卡，与上方直办并行为原版口径 -->
      <p v-if="pressNote" class="press-note">{{ pressNote }}</p>

      <!-- 休憩二级界面（真写档）：回体力/快乐，受上朝回合闸限制 -->
      <DirectAction v-model="restOpen" :title="REST_TITLE[restAct] || '休憩'"
                    :build-intent="buildRest" @settled="onRestSettled">
        <div class="da-row"><span class="da-k">此间</span>
          <span>{{ restAct === 'youyuan' ? '圆明园' : '养心殿' }}</span></div>
        <div class="da-row"><span class="da-k">预计回补</span> {{ restEffect(restAct) }}</div>
        <p class="note">{{ restAct === 'shuiyitian' ? '睡一整天' : '耗一时辰' }}<strong v-if="restPreview?.time.cross_month">，将跨月至下月清晨</strong>。回补量受当前上限限制。</p>
      </DirectAction>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import MemorialDesk from '../components/MemorialDesk.vue'
import DirectAction from '../components/DirectAction.vue'
import { sceneUrl, getJSON, scenePress } from '../api'
import { useTaskStore } from '../stores.js'
import { useGameSession } from '../game-session'

// node77 钩子：殿内三事点击同时触发原版挂卡层（/api/scene/press，btn 35/36/37）。
const task = useTaskStore()
const pressNote = ref('')
const pressBusy = ref(false)
let pressSeq = 0
async function pressGo(btnId, what) {
  const my = ++pressSeq
  if (!task.acquire('press', what)) { pressNote.value = task.hint; return false }
  pressBusy.value = true
  pressNote.value = ''
  try {
    const res = await scenePress('yangxin', btnId)
    // postJSON 对 HTTP 错误返回 { ok: false }，必须把后端原因传给玩家。
    if (res?.ok === false) {
      throw new Error(res.reason || res.error || '场合事务未成')
    }
    const fired = (res && res.result && res.result.fired) || []
    if (my !== pressSeq) return
    pressNote.value = fired.length
      ? `${what}之际，${fired.map((f) => f.name || f.comment).join('、')} 有所异动。`
      : `${what}已毕，四下无声。`
    return true
  } catch (error) {
    if (my === pressSeq) {
      const detail = error?.message || '引擎未就绪'
      pressNote.value = `此事未成：${detail}`
    }
    return false
  } finally {
    pressBusy.value = false
    task.release('press')
  }
}
async function openRest(action, button, title) {
  if (await pressGo(button, title)) restOpen.value = action
}
async function showDesk() {
  if (await pressGo(37, '查看奏折')) openDesk()
}

const sceneBg = sceneUrl('study')

const router = useRouter()
const route = useRoute()
const suggestedRest = computed(() => Object.hasOwn(REST_TITLE, route.query.rest) ? route.query.rest : '')
// 可召之臣：从场合在场者接口读（/api/scene/cast?scene=court → 五阁臣）
const ministers = ref([])

// ── 殿内三事（原版养心殿：殿内休息 / 睡上一整天 / 查看奏折）──
// 前两个原先只是 qbtn off 的死占位；现接直办真写档（后端受上朝回合闸 noStudyHuiHe 限制）。
const restOpen = ref(false)
const REST_TITLE = { xiuxi: '养心殿 · 殿内休息', shuiyitian: '养心殿 · 睡上一整天', youyuan: '圆明园 · 游园' }
const game = useGameSession()
const rests = ref([])
watch(() => [game.active, game.activeSave?.rev, restOpen.value], async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  rests.value = []
  try {
    const data = await getJSON('/api/state/halls', {signal:controller.signal})
    if (!controller.signal.aborted) rests.value = data.rests || []
  } catch { /* 无法核对进度时保留待核提示 */ }
}, {immediate:true})
function restEffect(action) {
  const entry = rests.value.find(r => r.id === action)
  if (!entry) return '回补待核'
  return entry.reason || Object.entries(entry.changes).map(([k,v]) => k + ' +' + v).join(' · ') || '无额外回补'
}
const restAct = computed(() => (typeof restOpen.value === 'string' ? restOpen.value : 'xiuxi'))
const restPreview = computed(() => rests.value.find(r => r.id === restAct.value))
function buildRest() {
  if (restPreview.value?.reason) throw new Error(restPreview.value.reason)
  const a = restAct.value
  if (!a) return null
  return { action: a, agent: 'taijian', rationale: REST_TITLE[a] || a }
}
function onRestSettled(ev) {
  if (ev && ev.op === 'approve') ministers.value = [...ministers.value]  // 触发一次重绘
}
function openDesk() {
  router.push({ path: '/court', query: { panel: 'pending' } })
}

const castError = ref(false), castRetry = ref(0)
watch([() => game.active, () => game.activeSave?.rev, castRetry], async ([slot], _, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  ministers.value = []
  castError.value = false
  if (!slot) return
  try {
    const d = await getJSON('/api/scene/cast?scene=court', { signal: controller.signal })
    if (controller.signal.aborted) return
    ministers.value = d.cast || []
    castError.value = !ministers.value.length
  } catch { if (!controller.signal.aborted) castError.value = true }
}, { immediate: true })

function summon(r) {
  if (r.vacant || !r.role) return
  router.push({ path: '/chat/' + r.role, query: { from: 'yangxin', slot: game.active, holder: r.id ?? undefined } })
}
</script>

<style scoped>
.scene-page { height: 100%; min-height: 0; display: flex; flex-direction: column;
  color: var(--ink); font-family: var(--font-song, "STSong", serif); }

.topbar { display: flex; align-items: center; gap: 1rem; padding: .5rem 1.2rem; }

.back { color: var(--ink-dim); text-decoration: none; } .back:hover { color: var(--jin); }
.title { font-size: 1.1rem; letter-spacing: .2em; color: var(--jin); }
.body { flex: 1; padding: 1.4rem 1.6rem; overflow-y: auto; }
.tip { color: var(--ink-dim); font-size: .85rem; margin-bottom: 1.4rem; }
.press-note { margin: .5rem 0 0; font-size: .76rem; color: #e8a13c;
  text-shadow: 0 1px 6px rgba(0,0,0,.9); }
.quick, .rest { margin-bottom: 1.6rem; }
.quick-title { font-size: .9rem; color: var(--jin); letter-spacing: .2em; margin-bottom: .7rem; }
.quick-list { display: flex; gap: .8rem; flex-wrap: wrap; }
.qbtn {
  background: rgba(53,42,30,.85); color: var(--ink); border: 1px solid rgba(201,164,92,.4);
  padding: .6rem 1.2rem; font-family: inherit; font-size: .95rem; cursor: pointer; border-radius: 3px;
  letter-spacing: .1em; transition: border-color .18s, color .18s;
}
.qbtn:hover:not(:disabled) { border-color: var(--jin); color: var(--jin); }
.qbtn:disabled { opacity: .4; cursor: default; }
.qbtn.off { opacity: .4; cursor: default; }
.qbtn.youyuan { border-color: rgba(120,160,120,.4); }
.rest { display: flex; gap: .8rem; align-items: center; flex-wrap: wrap; }
.rest .quick-title { margin-bottom: 0; margin-right: .6rem; }
</style>
