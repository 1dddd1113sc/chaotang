<script setup>
// 场景见闻：旁白与绑定人物分开呈现，整棵对白树共用任务锁。
import { ref, computed, nextTick, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { encounterOpen, encounterNarrate, encounterChoose, setSceneTask, portraitCandidates } from '../api.js'
import { useGameSession } from '../game-session.js'
import { useTaskStore } from '../stores.js'
import Portrait from './Portrait.vue'

const props = defineProps({
  scene: { type: String, required: true },
  encounters: { type: Array, default: () => [] },
})
const router = useRouter()
const route = useRoute()
const task = useTaskStore()
const game = useGameSession()
const TASK_OWNER = 'encounter'
const busy = ref(false)
const expanded = ref(null)
const notice = ref('')
const walk = ref(null)
const bar = ref(null)
const storyHeading = ref(null)
let originId = null
async function focusStory() {
  await nextTick()
  storyHeading.value?.focus({ preventScroll: true })
}
const walking = computed(() => !!walk.value && !walk.value.done)
// role 是本段绑定的在场人物，不是每句旁白的发言者。
const boundRole = computed(() => walk.value?.role || expanded.value?.role || null)
const hasRole = computed(() => boundRole.value?.id != null && Number(boundRole.value.id) >= 0)
const roleCandidates = computed(() => hasRole.value ? portraitCandidates(boundRole.value.id, boundRole.value.icon) : [])
const storyTitle = computed(() => walk.value?.name || expanded.value?.name || '见闻')
const storyText = computed(() => walk.value
  ? (walk.value.done ? walk.value.ending || '事已毕。' : walk.value.node.text || '（……）')
  : expanded.value?.narration || '')
function tag(e) { return e.kind === 'role' ? '召对' : '见闻' }
function encounterResult(response) {
  if (!response || response.ok === false || !response.result || typeof response.result !== 'object' || Array.isArray(response.result)) {
    throw new Error(response?.reason || response?.error || '见闻响应异常，请重试。')
  }
  return response.result
}

async function pick(e) {
  if (busy.value || walking.value) return
  if (!task.acquire(TASK_OWNER, `${tag(e)}·${e.name || '此人'}`)) {
    notice.value = task.hint
    return
  }
  originId = e.luren_id
  busy.value = true
  notice.value = ''
  try {
    const res = await encounterOpen(e.luren_id)
    const enc = encounterResult(res)
    await game.refresh()
    if (e.kind === 'role' && enc.role_ref) {
      setSceneTask({
        luren_id: e.luren_id,
        role_ref: enc.role_ref,
        scene: props.scene,
        title: enc.name || e.name,
        text: enc.task || e.task || '',
        narration: enc.narration || '',
      })
      expanded.value = null
      walk.value = null
      task.release(TASK_OWNER)
      const from = route.path.slice(1)
      const query = { from }
      if (from === 'garden' && route.query.from === 'harem') query.via = 'harem'
      await router.push({ path: '/chat/' + encodeURIComponent(enc.role_ref), query })
      return
    }
    const nres = await encounterNarrate(e.luren_id, null)
    const node = encounterResult(nres)
    await game.refresh()
    if (node.ended || (!node.text && !(node.btns || []).length)) {
      walk.value = null
      expanded.value = {
        luren_id: e.luren_id,
        name: enc.name || e.name,
        narration: node.text || enc.narration || enc.task || '此处有事发生。',
        role: node.role || null,
      }
      task.release(TASK_OWNER)
      await focusStory()
      return
    }
    expanded.value = null
    walk.value = {
      luren_id: e.luren_id,
      name: enc.name || e.name,
      node,
      role: node.role || null,
      step: 1,
      done: false,
    }
  } catch (err) {
    notice.value = '未能接近此人：' + (err?.message || err)
    task.release(TASK_OWNER)
  } finally {
    busy.value = false
    if (walk.value || expanded.value) await focusStory()
  }
}

async function choose(idx) {
  if (!walking.value || busy.value) return
  if (!task.acquire(TASK_OWNER, `见闻·${walk.value.name || '此人'}`)) {
    notice.value = task.hint
    return
  }
  busy.value = true
  notice.value = ''
  try {
    const w = walk.value
    const res = await encounterChoose(w.luren_id, w.node.id, idx)
    const out = encounterResult(res)
    await game.refresh()
    if (out.ended) {
      walk.value = { ...w, done: true, ending: out.text || '' }
      task.release(TASK_OWNER)
      return
    }
    walk.value = { ...w, node: out, role: out.role || null, step: w.step + 1, done: false }
  } catch (err) {
    notice.value = '此事未成：' + (err?.message || err)
  } finally {
    busy.value = false
    if (walk.value || expanded.value) await focusStory()
  }
}
async function closeWalk() {
  if (busy.value || walking.value) return
  walk.value = null
  expanded.value = null
  notice.value = ''
  task.release(TASK_OWNER)
  await nextTick()
  const buttons = [...(bar.value?.querySelectorAll('.enc-chip') || [])]
  const index = props.encounters.findIndex(e => e.luren_id === originId)
  buttons[Math.max(0, index)]?.focus({ preventScroll: true })
}
onBeforeUnmount(() => task.release(TASK_OWNER))
</script>

<template>
  <div v-if="encounters?.length" ref="bar" class="enc-bar" :class="{ 'in-story': walk || expanded, 'has-cast': hasRole }">
    <div v-if="!walk && !expanded" class="enc-row" aria-label="本场人物与见闻">
      <button v-for="e in encounters" :key="e.luren_id" class="enc-chip"
              :class="{ role: e.kind === 'role', event: e.kind === 'event' }"
              :disabled="busy || walking" @click="pick(e)">
        <span class="enc-tag">{{ tag(e) }}</span>
        <span class="enc-name">{{ e.name }}</span>
        <span class="enc-task">{{ e.task }}</span>
      </button>
    </div>
    <p v-if="notice && !walk && !expanded" class="enc-note" role="status">{{ notice }}</p>
    <Transition name="enc-cast" mode="out-in">
      <div v-if="hasRole" :key="boundRole.id" class="enc-cast" aria-label="在场人物">
        <Portrait :candidates="roleCandidates" :name="boundRole.name || '在场人物'" state="selected" />
        <span class="enc-role-name"><small>在场</small>{{ boundRole.name || '来人' }}</span>
      </div>
    </Transition>
    <Transition name="enc-panel">
      <section v-if="walk || expanded" class="enc-detail" aria-label="剧情见闻" :aria-busy="busy">
        <header ref="storyHeading" class="enc-heading" tabindex="-1">
          <span><small>见闻</small>{{ storyTitle }}</span>
          <span class="enc-progress" role="status">{{ busy ? '待回音' : walk?.done ? '已毕' : walk ? `第${walk.step}段` : '旁白' }}</span>
        </header>
        <div class="enc-reading" aria-live="polite" aria-atomic="true">
          <p :key="walk ? `${walk.node.id}-${walk.done}` : expanded.luren_id" class="enc-narr">{{ storyText }}</p>
        </div>
        <div class="enc-detail-foot">
          <span v-if="notice" class="enc-notice" role="status">{{ notice }}</span>
          <div v-if="walking" class="enc-btns" aria-label="剧情选择">
            <button v-for="(b, i) in (walk.node.btns || [])" :key="`${walk.node.id}-${i}`"
                    class="enc-opt" :disabled="busy" @click="choose(i)">{{ b[0] }}</button>
            <button v-if="!(walk.node.btns || []).length" class="enc-opt" :disabled="busy" @click="choose(-1)">
              {{ walk.node.nextId && walk.node.nextId.length !== 0 ? '继续' : '就此别过' }}
            </button>
          </div>
          <button v-else class="enc-close" @click="closeWalk">知道了</button>
        </div>
      </section>
    </Transition>
  </div>
</template>

<style scoped>
.enc-bar { position: absolute; top: auto; left: 20px; right: 20px; bottom: 12px; max-width: 1040px; margin-inline: auto; height: max-content; z-index: 30; pointer-events: none; }
.enc-row { display: flex; gap: 8px; overflow-x: auto; padding: 4px 0; pointer-events: auto; scrollbar-width: none; }
.enc-row::-webkit-scrollbar { display: none; }
.enc-chip { flex: 0 0 auto; display: inline-flex; align-items: center; gap: 8px; max-width: 46vw; min-height: 44px; padding: 8px 12px; border-radius: 3px; border: 1px solid #d4af3766; background: #16110de6; color: #e9dcc0; font: inherit; font-size: 13px; line-height: 1.4; cursor: pointer; text-align: left; }
.enc-chip.role { border-color: #d4af379e; }
.enc-chip:hover:enabled { background: #2e2214f5; border-color: #d9b45c; }
.enc-tag { flex: none; font-size: 12px; color: #d9b45c; border-right: 1px solid #d4af3759; padding-right: 8px; }
.enc-chip.role .enc-tag { color: #f0b9a4; }
.enc-name { flex: none; font-weight: 600; }
.enc-task { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #c8bba3; }
.enc-note { margin: 6px 0 0; padding: 8px 12px; background: #20190ff2; font-size: 13px; color: #f0c486; pointer-events: auto; }
.enc-cast { position: absolute; right: 6%; bottom: calc(100% + 8px); width: clamp(160px, 24vw, 280px); height: min(45dvh, 380px); display: flex; justify-content: center; pointer-events: none; }
.enc-cast :deep(.portrait) { width: 100%; max-width: 100%; }
.enc-role-name { position: absolute; bottom: 2px; left: 50%; transform: translateX(-50%); padding: 6px 20px; min-width: 120px; text-align: center; font-size: 17px; letter-spacing: .12em; white-space: nowrap; color: #ffe1ab; background: linear-gradient(90deg, transparent, #20180ee8 20%, #20180ee8 80%, transparent); border-top: 1px solid #c9a45c70; }
.enc-role-name small { color: #cbb48e; font-size: 12px; margin-right: 8px; letter-spacing: 0; }
.enc-detail { border: 1px solid #c9a45c80; border-radius: 3px; background: #18130ff2; pointer-events: auto; box-shadow: 0 8px 30px #0003; }
.enc-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 18px; border-bottom: 1px solid #c9a45c40; color: #ecd3a0; font-size: 15px; }
.enc-heading > span:first-child { display: flex; align-items: center; gap: 10px; min-width: 0; }
.enc-heading small { flex: none; font-size: 12px; color: #c9ae77; border-right: 1px solid #c9a45c66; padding-right: 10px; }
.enc-progress { flex: none; color: #cbb48e; font-size: 12px; }
.enc-reading { max-height: min(24dvh, 220px); overflow-y: auto; overscroll-behavior: contain; }
.enc-narr { margin: 0; padding: 14px 18px; font-size: 16px; line-height: 1.8; white-space: pre-wrap; overflow-wrap: anywhere; color: #f0e2c9; animation: narr-in .18s ease both; }
.enc-detail-foot { display: flex; justify-content: flex-end; align-items: center; flex-wrap: wrap; gap: 8px; padding: 0 18px 12px; }
.enc-notice { margin-right: auto; font-size: 13px; color: #f0c486; }
.enc-btns { display: flex; gap: 8px; flex-wrap: wrap; width: 100%; }
.enc-opt, .enc-close { min-height: 44px; padding: 8px 16px; border: 1px solid #c9a45c80; border-radius: 3px; background: #c9a45c14; color: #f0d9a8; font: inherit; font-size: 14px; line-height: 1.5; text-align: left; cursor: pointer; }
.enc-opt:hover:enabled, .enc-close:hover { background: #c9a45c2e; border-color: #e0bb73; }
button:disabled { opacity: .6; cursor: wait; }
button:focus-visible { outline: 2px solid #efd18b; outline-offset: 3px; }
.enc-heading:focus { outline: 1px solid #efd18b; outline-offset: -4px; }
.enc-cast-enter-active { transition: opacity .42s ease, transform .42s cubic-bezier(.2,.7,.2,1); }
.enc-cast-leave-active { transition: opacity .2s ease, transform .2s ease; }
.enc-cast-enter-from { opacity: 0; transform: translateY(10px); }
.enc-cast-leave-to { opacity: 0; transform: translateX(12px); }
.enc-panel-enter-active { transition: opacity .18s ease; }
.enc-panel-leave-active { transition: opacity .16s ease; }
.enc-panel-enter-from, .enc-panel-leave-to { opacity: 0; }
@keyframes narr-in { from { opacity: .3; } to { opacity: 1; } }
@media(max-width:780px) {
  .enc-bar { left: 12px; right: 12px; bottom: 8px; }
  .enc-chip { max-width: 84vw; }
  .enc-cast { right: 8px; width: 180px; height: min(34dvh, 280px); }
  .enc-heading { padding: 9px 12px; font-size: 14px; }
  .enc-narr { padding: 12px; font-size: 16px; }
  .enc-reading { max-height: 25dvh; }
  .enc-detail-foot { padding: 0 12px 12px; }
  .enc-opt { flex: 1 1 auto; }
}
@media(max-height:620px) {
  .enc-cast { height: 28dvh; }
  .enc-reading { max-height: 20dvh; }
}
@media(prefers-reduced-motion:reduce) {
  .enc-cast-enter-active, .enc-cast-leave-active, .enc-panel-enter-active, .enc-panel-leave-active { transition: none; }
  .enc-narr { animation: none; }
}
</style>
