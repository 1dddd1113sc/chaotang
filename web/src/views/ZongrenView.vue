<template>
  <div class="scene-page" :style="{ '--bg': `url('${sceneUrl('study')}')` }">
    <header class="topbar">
      <router-link to="/palace" class="back">‹ 回紫禁城</router-link>
      <span class="title">宗人府 · 皇嗣</span>
      <EmperorStats />
      <MemorialDesk />
    </header>
    <div class="body">
      <p v-if="error" class="load-error" role="alert">{{ error }} <button class="abtn" @click="refresh">重取名册</button></p>
      <p v-if="notice" class="notice" role="status">{{ notice }}</p>
      <div class="register">
        <section class="panel roster" aria-labelledby="children-heading">
          <h1 id="children-heading">皇嗣名册</h1>
          <p v-if="loading && !princes.length" class="note" role="status">宗人府正在呈送名册…</p>
          <p v-else-if="!princes.length && !error" class="note">暂无在世子女与孙辈在册。</p>
          <div class="picklist">
            <button v-for="child in princes" :key="`${game.active}:${child.id}:${child.icon}`" class="pick"
                    :class="{ on: pid === child.id }" :aria-pressed="pid === child.id" @click="pick(child)">
              <span class="small-portrait"><Portrait :candidates="portraitCandidates(child.id, child.icon)" :name="child.name" /></span>
              <span class="pick-meta"><strong>{{ child.name }}</strong><span>{{ child.shenfen_name }} · {{ ageLabel(child.age) }}</span></span>
            </button>
          </div>
        </section>
        <section class="panel detail" aria-label="皇嗣详情">
          <template v-if="pickedPrince">
            <div class="child-profile">
              <div class="child-portrait"><Portrait :candidates="portraitCandidates(pickedPrince.id, pickedPrince.icon)" :name="pickedPrince.name" state="selected" /></div>
              <div class="profile-text">
                <p class="identity">{{ pickedPrince.shenfen_name }} · {{ ageLabel(pickedPrince.age) }}</p>
                <h2>{{ pickedPrince.name }}</h2>
                <dl class="facts">
                  <div><dt>文学</dt><dd>{{ pickedPrince.wenxue ?? '未载' }}</dd></div>
                  <div><dt>智力</dt><dd>{{ pickedPrince.zhili ?? '未载' }}</dd></div>
                  <div><dt>培养</dt><dd>{{ pickedPrince.peiyang ?? '未载' }}</dd></div>
                  <div class="teacher-fact"><dt>现任师傅</dt><dd>{{ currentTeacher }}</dd></div>
                </dl>
              </div>
            </div>
            <div class="affair">
              <h3>延师教养</h3>
              <p>{{ teachingReason || '可从赋闲朝臣中延请师傅，御批准后入册。' }}</p>
              <button class="abtn" :disabled="loading || !!teachingReason" @click="openZeshi">{{ pickedPrince.teacher ? '改聘师傅' : '延请师傅' }}</button>
            </div>
            <div class="affair">
              <h3>东宫国本</h3>
              <p>{{ pickedPrince.lichu_reason || '此人在可立储名册中，册立须经御批。' }}</p>
              <button class="abtn" :disabled="loading || !pickedPrince.can_lichu" @click="lichuOpen = true">{{ pickedPrince.shenfen === 8 ? '已立太子' : '拟奏立储' }}</button>
            </div>
          </template>
          <p v-else class="empty">从名册中选一位，查阅教养与东宫资格。</p>
        </section>
      </div>
      <DirectAction :key="`zeshi:${game.active}`" v-model="zeshiOpen" title="宗人府 · 延师" :build-intent="buildZeshi" @settled="onSettled">
        <div class="da-row"><span class="da-k">学生</span><span>{{ pickedPrince?.name }} · {{ ageLabel(pickedPrince?.age) }}</span></div>
        <div class="da-row"><span class="da-k">现任师傅</span><span>{{ currentTeacher }}</span></div>
        <label class="teacher-label" for="teacher-choice">拟聘师傅</label>
        <select id="teacher-choice" v-model="tid" class="teacher-choice">
          <option value="" disabled>请选择一位赋闲朝臣</option>
          <option v-for="teacher in teachers" :key="teacher.id" :value="teacher.id">{{ teacher.name }}</option>
        </select>
        <div v-if="pickedTeacher" class="teacher-profile">
          <div class="teacher-portrait"><Portrait :candidates="portraitCandidates(pickedTeacher.id, pickedTeacher.icon)" :name="pickedTeacher.name" /></div>
          <p>{{ pickedTeacher.name }}<br>文学 {{ pickedTeacher.wenxue ?? '未载' }} · 智力 {{ pickedTeacher.zhili ?? '未载' }}<br>道德 {{ pickedTeacher.daode ?? '未载' }}</p>
        </div>
        <p class="note">御批准后聘任师傅。改聘时，宗人府一并办理原师的离任。</p>
      </DirectAction>
      <DirectAction :key="`lichu:${game.active}`" v-model="lichuOpen" title="宗人府 · 立储" :build-intent="buildLichu" @settled="onSettled">
        <div class="da-row"><span class="da-k">拟立太子</span><span>{{ pickedPrince?.name }}</span></div>
        <p class="note">御批准后册立太子，关闭摄政。</p>
      </DirectAction>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import DirectAction from '../components/DirectAction.vue'
import Portrait from '../components/Portrait.vue'
import { getJSON, sceneUrl, portraitCandidates } from '../api'
import { useGameSession } from '../game-session'

const game = useGameSession()
const princes = ref([]), teachers = ref([]), loading = ref(false), error = ref(''), notice = ref('')
const zeshiOpen = ref(false), lichuOpen = ref(false), pid = ref(null), tid = ref('')
const pickedPrince = computed(() => princes.value.find(child => child.id === pid.value))
const pickedTeacher = computed(() => teachers.value.find(teacher => teacher.id === tid.value))
const currentTeacher = computed(() => {
  const child = pickedPrince.value
  if (child?.teacher) return child.teacher.name || '师傅名籍待核'
  return child?.teacher_id != null && child.teacher_id !== -1 ? '师傅名籍待核' : '尚未延师'
})
const teachingReason = computed(() => pickedPrince.value?.zeshi_reason || (teachers.value.length ? '' : '暂无可聘的赋闲朝臣。'))
let request = 0, disposed = false

function ageLabel(age) { return age == null ? '年龄未载' : `${age}岁` }
function pick(child) { pid.value = child.id; tid.value = ''; notice.value = '' }
function openZeshi() { tid.value = ''; zeshiOpen.value = true }
function buildZeshi() {
  if (!pickedPrince.value || teachingReason.value) throw new Error(teachingReason.value || '请先选定学生')
  if (!pickedTeacher.value) throw new Error('请先选定一位师傅')
  return { action: 'zeshi', agent: 'shiguan', target_role: pid.value, teacher: tid.value,
    rationale: `延请${pickedTeacher.value.name}教导${pickedPrince.value.name}` }
}
function buildLichu() {
  if (!pickedPrince.value?.can_lichu) throw new Error(pickedPrince.value?.lichu_reason || '请先选定可立储人选')
  return { action: 'lichu', agent: 'shiguan', target_role: pid.value, rationale: `拟立${pickedPrince.value.name}为太子` }
}
async function onSettled(event) {
  if (event?.op === 'approve') { notice.value = '御批已办结，宗人府名册已更新。'; await refresh() }
}
async function refresh() {
  const generation = ++request, slot = game.active
  loading.value = true
  error.value = ''
  try {
    const result = await getJSON('/api/state/princes')
    if (disposed || generation !== request || slot !== game.active) return
    if (!result.ok) throw new Error(result.error || '名册尚未送达')
    princes.value = result.princes || []
    teachers.value = result.teachers || []
    if (!princes.value.some(child => child.id === pid.value)) pid.value = null
    if (!teachers.value.some(teacher => teacher.id === tid.value)) tid.value = ''
  } catch (failure) {
    if (!disposed && generation === request) {
      princes.value = []; teachers.value = []; pid.value = null; tid.value = ''
      error.value = '宗人府名册暂未送达，' + failure.message
    }
  } finally { if (!disposed && generation === request) loading.value = false }
}
watch(() => [game.active, game.activeSave?.rev], ([slot], [previousSlot]) => {
  if (slot !== previousSlot) {
    princes.value = []; teachers.value = []; pid.value = null; tid.value = ''; notice.value = ''
    zeshiOpen.value = false; lichuOpen.value = false
  }
  refresh()
})
onMounted(refresh)
onBeforeUnmount(() => { disposed = true; request++ })
</script>

<style scoped>
.scene-page { height: 100dvh; display: flex; flex-direction: column; color: var(--ink); font-family: var(--font-song, "STSong", serif); }
.topbar { display: flex; align-items: center; flex-wrap: wrap; gap: .8rem; padding: .6rem 1.2rem; }
.back { color: var(--ink-dim); text-decoration: none; padding: .5rem 0; }
.back:hover { color: var(--jin); }
.title { font-size: 1.1rem; letter-spacing: .15em; color: var(--jin); }
.body { flex: 1; min-height: 0; padding: 1rem 1.6rem 2rem; overflow-y: auto; }
.register { display: grid; grid-template-columns: minmax(260px, .8fr) minmax(0, 1.6fr); gap: 1rem; max-width: 1120px; margin: 0 auto; }
.panel { background: rgba(30,24,18,.84); border: 1px solid rgba(201,164,92,.3); border-radius: 4px; padding: 1rem; min-width: 0; }
h1, h3 { color: var(--jin); font-weight: 400; margin: 0 0 .8rem; font-size: 1rem; letter-spacing: .12em; }
h2 { font-size: 1.8rem; color: var(--ink); margin: .4rem 0 1rem; font-weight: 400; letter-spacing: .16em; }
.picklist { display: grid; gap: .5rem; }
.pick { display: flex; align-items: center; gap: .8rem; text-align: left; padding: .4rem .7rem; cursor: pointer; font-family: inherit; color: var(--ink); background: rgba(0,0,0,.18); border: 1px solid rgba(201,164,92,.24); border-radius: 3px; min-height: 76px; }
.pick:hover, .pick.on { border-color: var(--jin); background: rgba(201,164,92,.12); }
.pick:focus-visible, .abtn:focus-visible, .teacher-choice:focus-visible { outline: 2px solid var(--jin); outline-offset: 3px; }
.small-portrait { width: 48px; height: 68px; display: flex; justify-content: center; flex: none; overflow: hidden; }
.pick-meta { display: grid; gap: .35rem; overflow-wrap: anywhere; }
.pick-meta strong { font-size: 1rem; font-weight: 400; }
.pick-meta > span { color: var(--ink-dim); font-size: .8rem; }
.child-profile { display: flex; align-items: center; gap: 1.5rem; }
.child-portrait { height: 290px; width: 42%; display: flex; justify-content: center; flex: none; }
.profile-text { flex: 1; min-width: 0; }
.identity { color: var(--jin-dim); font-size: .88rem; margin: 0; }
.facts { display: flex; flex-wrap: wrap; gap: .9rem 1.3rem; font-size: .9rem; margin: 0; }
.facts > div { display: grid; gap: .35rem; }
.facts dt { color: var(--ink-dim); font-size: .8rem; }
.facts dd { margin: 0; overflow-wrap: anywhere; }
.facts .teacher-fact { width: 100%; }
.affair { border-top: 1px solid rgba(201,164,92,.25); padding-top: 1rem; margin-top: 1rem; }
.affair p, .note, .empty { color: var(--ink-dim); font-size: .88rem; line-height: 1.8; }
.scene-page .abtn { min-height: 44px; background: linear-gradient(180deg, #6e2a4a, #4a1a30); color: #f3e6c8; border: 1px solid rgba(201,164,92,.5); border-radius: 3px; padding: .45rem 1rem; font: inherit; cursor: pointer; }
.abtn:hover:not(:disabled) { border-color: var(--jin); }
.abtn:disabled { opacity: .5; cursor: default; }
.empty { padding: 3rem 1rem; text-align: center; }
.notice { color: var(--jin); line-height: 1.7; }
.load-error { color: #efb4a2; line-height: 1.8; }
.da-row { display: flex; gap: .7rem; margin: .45rem 0; }
.da-k { color: var(--ink-dim); min-width: 4em; }
.teacher-label { display: block; color: var(--jin); margin: 1rem 0 .4rem; }
.teacher-choice { width: 100%; min-height: 44px; padding: .4rem .6rem; color: var(--ink); background: #211a12; border: 1px solid rgba(201,164,92,.5); font: inherit; border-radius: 3px; }
.teacher-profile { display: flex; align-items: center; gap: 1rem; margin-top: 1rem; }
.teacher-profile p { margin: 0; font-size: .9rem; }
.teacher-portrait { height: 130px; width: 92px; display: flex; justify-content: center; flex: none; }
@media (max-width: 720px) {
  .topbar { padding: .4rem .8rem; gap: .5rem .8rem; }
  .body { padding: .6rem .7rem 1.5rem; }
  .register { grid-template-columns: minmax(0, 1fr); }
  .panel { padding: .8rem; }
  .picklist { grid-template-columns: repeat(2, minmax(0, 1fr)); max-height: 245px; overflow-y: auto; padding: 3px; }
  .pick { gap: .4rem; padding: .3rem; min-width: 0; }
  .small-portrait { width: 38px; height: 58px; }
  .pick-meta strong { font-size: .9rem; }
  .pick-meta > span { font-size: .72rem; }
  .child-profile { gap: .8rem; }
  .child-portrait { height: 200px; width: 40%; }
  h2 { font-size: 1.45rem; }
  .facts { gap: .7rem; }
}
</style>
