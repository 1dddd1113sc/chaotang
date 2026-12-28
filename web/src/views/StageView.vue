<template>
  <section class="stage" aria-label="召对" :data-scene-phase="scenePhase"
           :data-scene-direction="sceneDirection || undefined">
    <Transition name="scene-fade">
      <div :key="displayedScene" class="scene-layer" :style="{ '--bg': `url('${bgUrl}')` }" aria-hidden="true"></div>
    </Transition>

    <header class="stage-tools">
      <div class="stage-heading">
        <span class="stage-eyebrow">{{ backLabel }} · 召对</span>
        <span class="status" :class="chat.phase" role="status" aria-live="polite">{{ loading ? '准备召见' : refreshing ? '核对名册' : chat.statusLabel }}</span>
        <span v-if="chat.audience" class="degraded-tip">离场耗一时段{{ game.clock.时辰序号 === 3 ? ' · 将入新月' : '' }}</span>
        <span v-if="chat.status === 'done' && chatModeLabel(chat.mode)" class="degraded-tip source">{{ chatModeLabel(chat.mode) }}</span>
      </div>
      <label class="scene-select">
        <span class="sr-only">移驾场景</span>
        <select :value="displayedScene" :disabled="chat.isBusy || approvalBusy || task.busy || loading || !!loadError || sceneMoving" @change="switchScene($event.target.value)">
          <option v-for="scene in scenes" :key="scene.key" :value="scene.key">{{ scene.name }}</option>
        </select>
      </label>
    </header>

    <div class="stage-content" :class="{ 'with-memorials': chat.staged.length }">
      <main class="audience">
        <div class="cast-space">
          <Transition name="cast-in" mode="out-in" appear>
            <div v-if="!loading && !loadError" :key="roleRef + ':' + chat.personId" class="cast-layer">
              <Portrait :candidates="stageCandidates" :name="chat.name || roleName" :state="chat.phase === 'replying' ? 'speaking' : 'selected'" />
            </div>
          </Transition>
          <div v-if="!loading && !loadError" class="role-caption">
            <span>{{ chat.title || '御前召见' }}</span>
            <strong>{{ chat.name || roleName || roleRef }}</strong>
            <ul v-if="profileTags.length" class="profile-tags">
              <li v-for="tag in profileTags" :key="tag">{{ tag }}</li>
            </ul>
            <details v-if="profile" :key="chat.personId" class="profile-dossier" @keydown.esc.stop.prevent="closeDetails" @focusout="leaveDetails">
              <summary>人物小传</summary>
              <div class="profile-sheet" tabindex="0" role="region" aria-label="人物近况">
                <strong>{{ chat.name || roleName }}</strong>
                <p v-if="chat.personId != null">名册编号 · {{ chat.personId }}</p>
                <p v-if="profile.office">身份 · {{ profile.office }}</p>
                <p v-if="profile.teacher">师承 · {{ profile.teacher }}</p>
                <p v-if="profile.training != null">培养 · {{ profile.training }}</p>
                <p v-if="profile.intro">{{ profile.intro }}</p>
                <p v-if="profile.duty">差事 · {{ profile.duty }}</p>
                <p v-if="profile.family">出身 · {{ profile.family }}</p>
                <p v-if="profile.state?.length">近况 · {{ profile.state.join('、') }}</p>
                <p v-if="impression?.text">殿选印象 · {{ impression.text }}</p>
                <dl><template v-for="(v, k) in profile.attrs || {}" :key="k"><dt>{{ k }}</dt><dd>{{ v }}</dd></template></dl>
              </div>
            </details>
          </div>
          <Transition name="scene-fade">
            <span v-if="sceneTag" class="scene-tag">{{ sceneTag }}</span>
          </Transition>
        </div>

        <div class="dialog-area">
          <div v-if="profile?.relations" class="relation-strip" aria-label="与陛下的关系">
            <span v-for="(v, k) in profile.relations" :key="k" class="rel-chip">{{ k }} {{ v }}</span>
          </div>
          <DialogueBox :label="showEntrance ? '殿前' : chat.name || roleName || roleRef" :title="showEntrance ? '' : chat.title"
                       :text="displayText" :typing="chat.isBusy" :guard-note="chat.guardNote" />
          <p v-if="chat.toolNote" class="tool-status" role="status">查证 · {{ chat.toolNote }}</p>
          <div v-if="loadError || chat.errorText || chat.statusNote || chat.refusedText" class="feedback" :class="{ error: loadError || chat.errorText }" role="status">
            <p>{{ loadError || chat.errorText || chat.refusedText || chat.statusNote }}</p>
            <button v-if="loadError" type="button" :disabled="loading || refreshing" @click="hasCard ? refreshProfile() : loadRole(roleRef)">重读人物</button>
            <button v-if="ambiguous" type="button" @click="router.push({path:'/roster',query:{q:roleRef.slice(5),slot:chat.slot}})">去名册选人</button>
            <button v-else-if="chat.lastPrompt && !chat.isBusy && (chat.errorText || chat.status === 'stopped')" type="button" :disabled="refreshing || !!loadError" @click="send(chat.lastPrompt)">重试口谕</button>
          </div>
          <div v-if="chat.settlementBusy || chat.settlementError || settlementNotice" class="feedback" :class="{ error: chat.settlementError }" :role="chat.settlementError ? 'alert' : 'status'">
            <p>{{ chat.settlementBusy ? '正在结算本场召对…' : chat.settlementError || settlementNotice }}</p>
            <template v-if="chat.audience && !chat.settlementBusy">
              <button type="button" :disabled="chat.isBusy || approvalBusy || task.busy" @click="settleAudienceForView">重试结算</button>
              <button v-if="chat.settlementError" type="button" :disabled="chat.isBusy || approvalBusy || task.busy" @click="deferSettlement">稍后结算并离场</button>
            </template>
          </div>
          <details v-if="chat.history.length" class="history">
            <summary>本场记录 · {{ chat.history.length }} 段</summary>
            <ol>
              <li v-for="(line, index) in chat.history" :key="index"><strong>{{ line.who }}</strong><p>{{ line.text }}</p></li>
            </ol>
          </details>
        </div>

        <div class="composer">
          <form class="input-bar" @submit.prevent="send">
            <details class="quick-prompts" ref="chipsBox" @keydown.esc.stop.prevent="closeDetails" @focusout="leaveDetails">
              <summary aria-label="常用口谕" title="常用口谕">谕</summary>
              <div class="chips-pop">
                <button v-for="text in chips" :key="text" type="button" :disabled="loading || !!loadError || chat.isBusy" @click="chooseChip(text)">{{ text }}</button>
              </div>
            </details>
            <label for="stage-decree" class="sr-only">口谕</label>
            <textarea id="stage-decree" v-model="draft" rows="1" :disabled="loading"
                      :placeholder="isCandidate ? '问家世、才艺，或听她的心愿…' : isHaremRole ? '问问近况，或谈起旧事…' : isRoyal ? '问近况、师承或功课…' : isInnVisitor ? '问来历、所长或差事…' : '问话或传旨…'" title="Ctrl+Enter 发送" @keydown.ctrl.enter.prevent="send" @keydown.meta.enter.prevent="send"></textarea>
            <button v-if="chat.isBusy" class="stop" type="button" @click="chat.cancel()">停止</button>
            <button v-else class="send" type="submit" :disabled="approvalBusy || chat.settlementBusy || !draft.trim() || loading || refreshing || !!loadError">传旨</button>
            <router-link :to="backTo" class="return-link" :aria-disabled="chat.isBusy || chat.settlementBusy || approvalBusy" :aria-label="'返回' + backLabel" :title="'返回' + backLabel">返</router-link>
          </form>
        </div>
      </main>

      <aside v-if="chat.staged.length" class="memorial-tray" aria-label="待御批奏折">
        <header><h2>待御批</h2><span>{{ chat.staged.length }} 份拟办</span></header>
        <p class="approval-note">臣工仅拟办，阅后以御笔准驳。</p>
        <div v-if="saveRev == null" class="feedback"><p>正在等候存档底档。</p><button type="button" @click="refreshSaveRev">重新读取</button></div>
        <div class="memorial-list">
          <Memorial v-for="(card, index) in chat.staged" :key="approvalId(card) || card.id || index"
                    :card="card" :title="chat.name" :rev="saveRev" :locked="approvalBusy" @busy="approvalBusy=$event" @settled="onSettled($event, card)" @hold="router.push(backTo)" />
        </div>
      </aside>
    </div>
  </section>
</template>

<script setup>
import { ref, computed, onBeforeUnmount, watch } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { useChatStore, useTaskStore } from '../stores'
import { useGameSession } from '../game-session'
import { getJSON, portraitCandidates, getActiveSave, sceneUrl, getSceneTask, clearSceneTask, chatModeLabel } from '../api'
import Portrait from '../components/Portrait.vue'
import DialogueBox from '../components/DialogueBox.vue'
import Memorial from '../components/Memorial.vue'

const route = useRoute()
const router = useRouter()
const chat = useChatStore()
const task = useTaskStore()
const TASK_OWNER = 'stage-chat'
const game = useGameSession()
// Vue Router 已解码参数；再次 decodeURIComponent 会破坏包含 % 的名字。
const roleRef = computed(() => String(route.params.roleRef || ''))
const draft = computed({ get: () => chat.draft, set: value => chat.setDraft(value) })
const stageCandidates = ref([])
const roleName = ref('')
const roleType = ref(null)
const profile = ref(null)
const impression = ref(null)
const visits = ref(0)
const chipsBox = ref(null)
const saveRev = ref(null)
const approvalBusy = ref(false)
const loading = ref(false)
const refreshing = ref(false)
const hasCard = ref(false)
let profileGeneration = 0
let profileRev = null
let refreshPending = false
const loadError = ref('')
const settlementNotice = ref('')
const displayedScene = ref(chat.scene || 'court')
const scenePhase = ref('idle')
const sceneDirection = ref('')
let deferredAudience = ''
let pendingDestination = ''
let roleController = null
let roleGeneration = 0
let sceneGeneration = 0
let sceneMotionTimer = null
let internalSceneUpdate = false
let disposed = false

const isHaremRole = computed(() => [2, 4].includes(Number(roleType.value)))
const isRoyal = computed(() => [3,7,50,51,52,53,90,150].includes(Number(roleType.value)))
const ambiguous = ref(false)
const suggested = ref([])
const isCandidate = computed(() => Number(roleType.value) === 10)
const isInnVisitor = computed(() => Number(roleType.value) === 8 && roleOrigin.value === 42)
const roleOrigin = ref(null)
const originScenes = {
  palace: 'study', court: 'court', yangxin: 'study', harem: 'summerpalace', chuxiu: 'chuxiu',
  garden: 'garden', suburb: 'countryside', dongshi: 'city', xishi: 'city', yipinlou: 'lantern',
  hunting: 'hunting', fishing: 'fishing', 'palace-notes': 'study', baique: 'garden', heique: 'garden',
  yunhudu: 'ferry', honglu: 'court', yiguan: 'city_gate', yuxiaoji: 'garden', city: 'city',
  'city/people': 'city', zichen: 'study', study: 'library', taiyi: 'study', zongren: 'study',
  yamen: 'prison', xuanzheng: 'court', map: 'city_gate', wulin: 'arena', rumor: 'city',
}
function originScene() {
  const explicit = typeof route.query.scene === 'string' ? route.query.scene.trim() : ''
  if (explicit && explicit !== 'chuxiu' && sceneNames[explicit]) return explicit
  const from = typeof route.query.from === 'string' ? route.query.from.replace(/^\//, '') : ''
  if (from === 'city' && route.query.panel === 'inn') return 'city_gate'
  return originScenes[from] || 'study'
}
const scenes = computed(() => isCandidate.value
  ? [{ key: 'chuxiu', name: '储秀殿' }]
  : isHaremRole.value ? [{ key: 'summerpalace', name: '后宫' }, { key: 'garden', name: '御花园' }]
  : isRoyal.value ? [{ key: 'study', name: '养心殿' }, { key: 'garden', name: '御花园' }]
  : isInnVisitor.value ? [{ key: 'city_gate', name: '驿馆' }, { key: 'city', name: '京城' }]
  : [...new Set([originScene(), 'court', 'study', 'garden'])].filter(key => key !== 'chuxiu')
    .map(key => ({ key, name: sceneNames[key] || '御前' })))
const sceneNames = {
  fishing: '河畔钓鱼',
  court: '朝堂', study: '养心殿', garden: '御花园', chuxiu: '储秀殿', court_overlook: '朝堂·俯视',
  throne_room: '金銮殿', study_night: '养心殿·夜', library: '藏书阁', temple: '太庙',
  prison: '天牢', city: '京城', city_gate: '城门', lantern: '京城灯会', countryside: '郊外',
  ferry: '云湖渡', pagoda: '大雁塔', garden_snow: '圆明园·雪', summerpalace: '颐和园',
  hunting: '狩猎场', drillyard: '习武场', examhall: '科举考场', arena: '比武擂台', battlefield: '战场',
}
const sceneMoving = computed(() => scenePhase.value !== 'idle')
function sceneNameOf(key) {
  return scenes.value.find(scene => scene.key === key)?.name || sceneNames[key] || '御前'
}
const returnNames = {
  '/hunting': '狩猎场', '/fishing': '河畔钓鱼', '/palace-notes': '内廷见闻',
  '/baique': '无时之阙 · 白', '/heique': '无时之阙 · 黑',
  '/palace': '紫禁城', '/court': '朝堂', '/yangxin': '养心殿', '/harem': '后宫', '/chuxiu': '储秀殿',
  '/garden': '御花园', '/suburb': '郊外', '/dongshi': '东市', '/xishi': '西市', '/yipinlou': '一品楼',
  '/yunhudu': '云湖渡', '/honglu': '鸿胪寺', '/yiguan': '驿馆', '/yuxiaoji': '玉销记',
  '/roster': '名册', '/city': '京城', '/zichen': '紫宸殿', '/taiyi': '太医院',
  '/zongren': '宗人府', '/yamen': '衙门', '/xuanzheng': '宣政殿', '/map': '大地图',
  '/newgame': '开国建号', '/study': '西殿', '/city/people': '市井人物', '/wulin': '武林榜', '/rumor': '江湖风闻',
}
const backTo = computed(() => {
  const from = typeof route.query.from === 'string' ? route.query.from : ''
  const path = from.startsWith('/') ? from : '/' + from
  // 只接受本应用已注册的场景，兼容 city/people 等多段路径。
  if (path === '/zongren' && route.query.child && (!route.query.slot || route.query.slot === game.active) &&
      (roleRef.value === 'role:' + route.query.child || roleRef.value === 'shiguan')) {
    const query = new URLSearchParams({ child: route.query.child })
    if (['heir','zeshi','lichu','rites'].includes(route.query.panel)) query.set('panel', route.query.panel)
    if (route.query.via === 'harem') query.set('from', 'harem')
    return '/zongren?' + query.toString()
  }
  if (path === '/garden' && route.query.via === 'harem') return '/garden?from=harem'
  if (path === '/roster' && route.query.slot === game.active && roleRef.value === 'role:' + route.query.person) {
    const { person, page, q, slot } = route.query
    return '/roster?' + new URLSearchParams({ person, page, q: q || '', slot })
  }
  if (path === '/harem' && route.query.slot === game.active && roleRef.value === 'role:' + route.query.person) {
    const query = new URLSearchParams({ from: 'harem', person: route.query.person, slot: game.active })
    if (route.query.room != null) query.set('room', route.query.room)
    return '/harem?' + query.toString()
  }
  const hall = typeof route.query.hall === 'string' ? route.query.hall.trim() : ''
  if (path === '/palace' && ['xidian', 'dongdian'].includes(hall)) {
    if (route.query.slot === game.active && typeof route.query.entry === 'string') {
      return '/palace?' + new URLSearchParams({ hall, entry: route.query.entry, slot: game.active })
    }
    return '/palace?hall=' + encodeURIComponent(hall)
  }
  const panel = typeof route.query.panel === 'string' ? route.query.panel.trim() : ''
  if (path === '/city' && panel) {
    if (route.query.slot === game.active && route.query.entry === 'direct') {
      return '/city?' + new URLSearchParams({ panel, entry: 'direct', slot: game.active })
    }
    if (panel === 'inn' && route.query.slot === game.active && roleRef.value === 'role:' + route.query.person) {
      return '/city?' + new URLSearchParams({ panel, person: route.query.person, slot: game.active })
    }
    return '/city?panel=' + encodeURIComponent(panel)
  }
  if (returnNames[path] && router.resolve(path).matched.length) return path
  return isCandidate.value ? '/chuxiu' : isHaremRole.value ? '/harem' : isRoyal.value ? '/zongren' : '/yangxin'
})
const backLabel = computed(() => returnNames[backTo.value.split('?')[0]] || '紫禁城')
const bgUrl = computed(() => sceneUrl(displayedScene.value || 'court'))
const showEntrance = computed(() => isCandidate.value && !chat.isBusy && !chat.current && !chat.lines.length && !!impression.value?.text)
const entranceText = computed(() => visits.value > 0
  ? `${roleName.value}再入殿中候旨。忆起本届初见，${impression.value?.text || ''}`
  : impression.value?.text || '')
const displayText = computed(() => chat.isBusy ? chat.current : chat.current || chat.lines.at(-1) || (showEntrance.value ? entranceText.value : ''))
const chips = computed(() => suggested.value.length ? suggested.value : isCandidate.value
  ? ['平身，报上姓名与家世', '方才进殿时在想什么？', '平日读过何书，有何所长', '入宫之后有何心愿', '可记得上次何时相见？']
  : isRoyal.value ? ['近来功课如何？','如今师从何人？','今年几岁了？']
  : isInnVisitor.value ? ['请说说你的来历。','有何所长？','眼下有何差事？']
  : isHaremRole.value
  ? ['近日可好', '入宫之后有何心愿', '可记得上次何时相见？']
  : roleRef.value === 'shiguan' ? ['宗人府礼单有哪些？','可立储人选有哪些？','可聘师傅有哪些？']
  : ['报上姓名与职分。','有何所长？','今年几岁了？'])
function closeDetails(event) {
  const details = event.currentTarget
  details.open = false
  details.querySelector('summary')?.focus()
}
function leaveDetails(event) {
  if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false
}
function chooseChip(text) {
  draft.value = text
  chipsBox.value.open = false
  document.getElementById('stage-decree')?.focus()
}
const profileTags = computed(() => {
  const p = profile.value
  if (!p) return []
  const tags = []
  if (p.age != null) tags.push(`${p.age} 岁`)
  if (p.xingge) tags.push(p.xingge)
  if (Array.isArray(p.state)) tags.push(...p.state)
  return tags
})
const sceneTag = ref('')
let sceneTagTimer = null
function reducedMotion() {
  return document.documentElement.dataset.motion === 'reduced' ||
    window.matchMedia?.('(prefers-reduced-motion: reduce)').matches === true
}
function showSceneTag(key) {
  if (!key || loading.value) return
  sceneTag.value = sceneNameOf(key)
  clearTimeout(sceneTagTimer)
  sceneTagTimer = setTimeout(() => { sceneTag.value = '' }, 1450)
}
function cancelSceneMotion() {
  sceneGeneration++
  clearTimeout(sceneMotionTimer)
  sceneMotionTimer = null
  scenePhase.value = 'idle'
  sceneDirection.value = ''
}
function sceneDelay(ms, generation) {
  return new Promise(resolve => {
    if (generation !== sceneGeneration) { resolve(false); return }
    if (reducedMotion()) { queueMicrotask(() => resolve(generation === sceneGeneration)); return }
    sceneMotionTimer = setTimeout(() => resolve(generation === sceneGeneration), ms)
  })
}
async function switchScene(key) {
  if (!key || key === displayedScene.value || chat.isBusy || approvalBusy.value || task.busy ||
      loading.value || loadError.value || sceneMoving.value) return
  const keys = scenes.value.map(scene => scene.key)
  const fromIndex = Math.max(0, keys.indexOf(displayedScene.value))
  const toIndex = Math.max(0, keys.indexOf(key))
  cancelSceneMotion()
  const generation = ++sceneGeneration
  sceneDirection.value = toIndex >= fromIndex ? 'forward' : 'back'
  displayedScene.value = key
  scenePhase.value = 'leaving'
  sceneTag.value = ''
  if (!await sceneDelay(280, generation) || disposed) return
  internalSceneUpdate = true
  chat.scene = key
  internalSceneUpdate = false
  scenePhase.value = 'arriving'
  showSceneTag(key)
  if (!await sceneDelay(580, generation) || disposed) return
  scenePhase.value = 'idle'
  sceneDirection.value = ''
}
watch(() => chat.scene, key => {
  if (!key || internalSceneUpdate || key === displayedScene.value) return
  displayedScene.value = key
  showSceneTag(key)
}, { flush: 'sync' })

async function send(prompt) {
  const text = typeof prompt === 'string' ? prompt : draft.value
  if (approvalBusy.value || loading.value || refreshing.value || loadError.value || chat.isBusy || chat.settlementBusy || !text.trim()) return
  if (task.busy) { chat.lines.push(`（内侍）${task.hint}`); return }
  const generation = roleGeneration
  const result = await chat.speak(text, profileRev)
  if (!disposed && generation === roleGeneration && ['person_changed','ambiguous','unknown','deceased'].includes(result.reason)) {
    await refreshProfile()
  }
}
async function refreshSaveRev() {
  const generation = roleGeneration
  try {
    const save = await getActiveSave({ signal: roleController?.signal })
    if (!disposed && generation === roleGeneration) saveRev.value = save.slot === chat.slot ? save.rev : null
  } catch (error) {
    if (error.name !== 'AbortError' && !disposed && generation === roleGeneration) saveRev.value = null
  }
}
function applyRoleCard(card, value = roleRef.value) {
  ambiguous.value = !!card?.ambiguous
  if (!card || card.error || card.ok === false) throw new Error(card?.error?.message || card?.error || card?.reason || '查无此人')
  if (card.vacant || card.alive === false) throw new Error(card.vacant ? '此职现空缺，请先任命。' : '此人已离场，请返回名册。')
  if (card.save_slot && card.save_slot !== chat.slot) throw new Error('存档已切换，请返回当前名册重新选人。')
  const id = card.id ?? numericRoleId(value)
  if (!hasCard.value || String(chat.personId) !== String(id)) {
    const changed = hasCard.value
    const retained = !!chat.audience
    chat.resetForRole(value, chat.slot, id)
    chat.scene = originScene()
    if (changed) {
      cancelSceneMotion()
      if (chipsBox.value) chipsBox.value.open = false
      chat.statusNote = '召见人选已变，原口谕已另存。请核对姓名后再传旨。'
      settlementNotice.value = retained ? '原场回执已保留，可在推进一月前办结。' : ''
    }
  }
  hasCard.value = true
  loadError.value = ''
  suggested.value = Array.isArray(card.prompts) ? card.prompts : []
  roleName.value = card.role_name || value
  roleType.value = card.type ?? null
  roleOrigin.value = card.origin ?? null
  profile.value = card.profile || null
  impression.value = card.impression || null
  visits.value = Number(card.visits) || 0
  chat.name = roleName.value
  chat.title = card.title || card.official_title || card.office || ''
  stageCandidates.value = portraitCandidates(card.id ?? numericRoleId(value), card.portrait)
  if (isCandidate.value) chat.scene = 'chuxiu'
  else if (isHaremRole.value) chat.scene = ['garden', 'garden_snow', 'summerpalace'].includes(chat.scene) ? chat.scene : 'summerpalace'
  else if (isRoyal.value && !['study', 'garden'].includes(chat.scene)) chat.scene = 'study'
  else if (isInnVisitor.value && !['city', 'city_gate'].includes(chat.scene)) chat.scene = card.scene || 'city_gate'
  else if (chat.scene === 'chuxiu') chat.scene = 'study'
}
async function refreshProfile(rev = game.activeSave?.rev) {
  if (disposed || loading.value || !hasCard.value) return
  if (chat.isBusy || approvalBusy.value || chat.settlementBusy) { refreshPending = true; return }
  refreshPending = false
  const generation = ++profileGeneration
  const role = roleRef.value
  const slot = chat.slot
  const current = () => !disposed && generation === profileGeneration && roleRef.value === role && chat.slot === slot
  refreshing.value = true
  try {
    const card = await getJSON('/api/roles/' + encodeURIComponent(role), { signal: roleController?.signal })
    if (!current()) return
    if (card.save_rev != null && rev != null && card.save_rev < rev) throw new Error('名册尚未同步，请重读。')
    if (approvalBusy.value || chat.settlementBusy) { refreshPending = true; return }
    applyRoleCard(card, role)
    profileRev = card.save_rev ?? rev
    return true
  } catch (error) {
    if (error.name !== 'AbortError' && current()) {
      loadError.value = '人物近况读取失败：' + error.message
      profile.value = null
      suggested.value = []
      return false
    }
  } finally {
    if (current()) refreshing.value = false
  }
}
function approvalId(card) {
  return card.approval_id || card.intent?._approval_id || card._approval_id
}
function removeCard(card) {
  chat.staged = chat.staged.filter(item => item !== card)
  if (!chat.staged.length && chat.phase === 'approval') chat.phase = 'done'
}
watch(() => game.reviewedId, id => {
  const card = id && chat.staged.find(item => approvalId(item) === id)
  if (!card) return
  removeCard(card)
  refreshSaveRev()
  refreshProfile()
})
async function onSettled(event, card) {
  const generation = roleGeneration
  if (event?.op === 'approve' || event?.op === 'reject') {
    removeCard(card)
    const result = event.op === 'approve' ? '已准奏' : '已驳回'
    chat.lines.push('（' + event.actionName + result + '。' + (event.resp?.warning || '') + '）')
  }
  // 阅批落档后重读真实人物与关系值，候旨期间仍显示原值。
  await Promise.all([refreshSaveRev(), refreshProfile(), game.refresh()])
  if (disposed || generation !== roleGeneration) return
}
function prefillSay() {
  if (!hasCard.value || loadError.value || (route.query.slot && route.query.slot !== chat.slot)) return
  const say = route.query.say
  if (typeof say !== 'string' || !say.trim()) return
  chat.setDraft(say.trim())
  // 入口事由只预填一次，刷新页面时恢复该人物自己的草稿。
  const query = { ...route.query }
  delete query.say
  router.replace({ path: route.path, query, hash: route.hash })
}
function numericRoleId(value) {
  const match = /^(?:role:)?(\d+)$/.exec(value)
  return match ? match[1] : null
}
async function loadRole(value, allowPrefill = true) {
  if (!value || disposed) return
  const generation = ++roleGeneration
  profileGeneration++
  hasCard.value = false
  refreshing.value = false
  refreshPending = false
  profileRev = null
  const previousScene = displayedScene.value
  roleController?.abort()
  roleController = new AbortController()
  const signal = roleController.signal
  loading.value = true
  suggested.value = []
  ambiguous.value = false
  if (chipsBox.value) chipsBox.value.open = false
  cancelSceneMotion()
  displayedScene.value = originScene()
  clearTimeout(sceneTagTimer)
  sceneTag.value = ''
  chat.resetForRole(value, game.active || '')
  chat.scene = originScene()
  deferredAudience = ''
  pendingDestination = ''
  settlementNotice.value = ''
  loadError.value = ''
  saveRev.value = null
  roleType.value = null
  roleOrigin.value = null
  profile.value = null
  impression.value = null
  visits.value = 0
  roleName.value = value
  stageCandidates.value = portraitCandidates(numericRoleId(value), '')
  try {
    const [roleResult, saveResult] = await Promise.allSettled([
      getJSON('/api/roles/' + encodeURIComponent(value), { signal }),
      getActiveSave({ signal }),
    ])
    if (disposed || signal.aborted || generation !== roleGeneration) return
    const save = saveResult.status === 'fulfilled' ? saveResult.value : null
    if (!save?.slot) throw new Error('存档信息暂未送达，请重读人物。')
    if (game.active && save.slot !== game.active) throw new Error('存档已切换，请返回当前名册重新选人。')
    chat.setSlot(save.slot)
    saveRev.value = save.rev
    if (route.query.slot && route.query.slot !== chat.slot) throw new Error('存档已切换，请返回当前名册重新选人。')
    if (roleResult.status === 'rejected') throw roleResult.reason
    const card = roleResult.value
    if (route.query.holder && String(card.id) !== route.query.holder) throw new Error('此职在任者已变，请返回重新选人。')
    applyRoleCard(card, value)
    profileRev = card.save_rev ?? save.rev
    if (allowPrefill) prefillSay()
    if (chat.audience) settlementNotice.value = '已恢复原存档的召对回执；可继续奏对，离场时结算。'
    // 场景个体（encounter）召对：事由注入——旁白入记录、口谕预填、
    // 首条带上【今日事由】（persona 层渲染）。一次性，用后清除。
    const task = getSceneTask()
    if (task) clearSceneTask()
    if (task && task.slot && task.slot === chat.slot && task.from === route.query.from &&
        String(task.luren_id) === route.query.encounter && task.role_ref === value &&
        task.role_ref === 'role:' + card.id && (!task.title || task.title === roleName.value)) {
      if (task.narration) chat.lines.push(`（旁白）${task.narration}`)
      if (!chat.draft) {
        const reason = String(task.text || '').replace(/^(求见|此处有动静)[；;，,]?/, '')
        chat.setDraft(`${roleName.value}，${reason.slice(0, 30)}——上前来回话。`)
      }
      chat.setTask(task.text || '')
    }
    // 只预载当前召对可切换的图，避免每次换人同时请求二十余张场景图。
    for (const scene of scenes.value) { const image = new Image(); image.src = sceneUrl(scene.key) }
  } catch (error) {
    if (disposed || signal.aborted || generation !== roleGeneration) return
    chat.name = value
    profile.value = null
    impression.value = null
    loadError.value = '人物资料读取失败：' + error.message
  } finally {
    if (!disposed && generation === roleGeneration) {
      loading.value = false
      const latest = game.active === chat.slot ? game.activeSave?.rev : saveRev.value
      if (hasCard.value && latest != null && (profileRev == null || profileRev < latest)) refreshProfile(latest)
      if (!loadError.value && displayedScene.value !== previousScene) {
        showSceneTag(displayedScene.value)
      }
    }
  }
}
// 全局互斥：召对进行中持锁（朱批由 Memorial 自己持锁），路由闸挡移驾。
watch(() => chat.isBusy, (busy) => {
  if (busy) task.acquire(TASK_OWNER, `与${roleName.value || '来人'}奏对`)
  else task.release(TASK_OWNER)
}, { flush: 'sync' })
watch(roleRef, value => { if (value) loadRole(value) }, { immediate: true })
watch(() => route.query.say, () => { if (!loading.value) prefillSay() })
watch(() => game.activeSave?.rev, rev => {
  if (game.active === chat.slot && rev != null && rev !== profileRev) refreshProfile(rev)
})
watch(() => chat.isBusy || chat.settlementBusy || approvalBusy.value, busy => {
  if (!busy && refreshPending) refreshProfile()
})
watch(() => game.active, async slot => {
  if (slot === chat.slot || !roleRef.value || (loading.value && !chat.slot && slot)) return
  const retained = !!chat.audience
  // 切档不结算旧票；resetForRole 会把回执留在原人物/原存档。
  await loadRole(roleRef.value, false)
  if (retained && !disposed && slot === chat.slot) settlementNotice.value = '已切换存档。原场回执保留在原档，回到原档后可结算。'
})
function stopRequests() {
  roleController?.abort()
  cancelSceneMotion()
  clearTimeout(sceneTagTimer)
  chat.cancel()
  chat.setDraft(chat.draft)
}
// 仅服务端确认的成功召对有回执；旁白、失败和中止不触发数值结算。
function blockBusyNavigation() {
  if (!approvalBusy.value && !chat.isBusy && !chat.settlementBusy && !task.busy) return false
  window.dispatchEvent(new CustomEvent('yzg2:task-blocked', { detail: task.hint || '本场奏对尚未结束，请待回奏或停止后移驾。' }))
  return true
}
async function settleAudienceForView() {
  if (!chat.audience) return { ok: true, skipped: true }
  if (!task.acquire(TASK_OWNER, '召对结算')) return { ok: false, reason: task.hint }
  try {
    // 先读取当前指针；不把旧回执交给新存档。
    const save = await getActiveSave()
    if (!save.slot) {
      chat.settlementError = '存档信息读取失败，本场回执已保留，请重试。'
      return { ok: false, reason: chat.settlementError }
    }
    const result = await chat.settleAudience(save.slot)
    if (result.expired === true) {
      settlementNotice.value = result.reason || '本场召对已结束，未额外耗时。'
      pendingDestination = ''
    } else if (result.ok && !result.skipped) {
      settlementNotice.value = '本场召对已结算。'
      pendingDestination = ''
      const refreshed = await Promise.allSettled([refreshSaveRev(), refreshProfile(), game.refresh()])
      if (refreshed.some(item => item.status === 'rejected' || item.value === false)) settlementNotice.value += '资料待更新，可重读人物近况。'
      else settlementNotice.value += '人物近况与御历已更新。'
    }
    return result
  } catch (error) {
    chat.settlementError = error.message || '本场回执已保留，请重试结算。'
    return { ok: false, reason: chat.settlementError }
  } finally { task.release(TASK_OWNER) }
}
function deferSettlement() {
  deferredAudience = chat.audienceId
  chat.persistAudience()
  router.push(pendingDestination || backTo.value)
}
async function finishAudienceBeforeNavigation(to) {
  if (blockBusyNavigation()) return false
  if (chat.audience && deferredAudience !== chat.audienceId) {
    const result = await settleAudienceForView()
    if (result.expired === true) {
      window.dispatchEvent(new CustomEvent('yzg2:stage-ended', { detail: settlementNotice.value }))
    } else if (!result.ok) { pendingDestination = to.fullPath; return false }
  } else if (!chat.audience) chat.startAudience()
  stopRequests()
}
onBeforeRouteLeave(finishAudienceBeforeNavigation)
onBeforeRouteUpdate(async (to, from) => {
  if (to.params.roleRef !== from.params.roleRef) return finishAudienceBeforeNavigation(to)
  if (approvalBusy.value || (to.path !== from.path && blockBusyNavigation())) return false
})
onBeforeUnmount(() => {
  disposed = true
  roleGeneration++
  stopRequests()
  task.release(TASK_OWNER)
})
</script>

<style scoped>
.stage { position: relative; isolation: isolate; height: var(--game-height, 100dvh); min-height: 0; overflow: hidden; display: flex; flex-direction: column; background: var(--xuan, #14100c); color: var(--ink, #eee2cd); font-size: 16px; }
.scene-layer { position: absolute; inset: 0; z-index: -2; background: var(--bg) center bottom / cover no-repeat; }
.scene-layer::after { content: ''; position: absolute; inset: 0; background: linear-gradient(180deg, rgba(20,16,12,.35), transparent 25%, transparent 68%, rgba(20,16,12,.7)); }
.stage-tools { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 6px 20px; background: rgba(20,16,12,.84); border-bottom: 1px solid rgba(201,164,92,.28); }
.stage-heading { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.stage-eyebrow { color: var(--jin, #c9a45c); letter-spacing: .1em; }
.status { font-size: 14px; color: #dfd0b6; }
.status.preparing, .status.checking, .status.replying, .status.approval { color: #f1cf84; }
.status.error { color: #ffc1ad; }
.degraded-tip { font-size: 14px; border-left: 1px solid var(--jin-dim, #8f7445); padding-left: 12px; color: #dec393; }
.scene-select select { min-height: 36px; border: 1px solid rgba(201,164,92,.45); background: rgba(35,28,20,.86); color: #e8dcc5; border-radius: 3px; padding: 0 8px; font: inherit; font-size: 14px; }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
button, textarea, summary, .return-link { font: inherit; }
button, summary, .return-link { min-height: 44px; }
button { border: 1px solid rgba(201,164,92,.45); color: #e8dcc5; background: rgba(35,28,20,.86); padding: 8px 14px; cursor: pointer; border-radius: 3px; transition: background .18s, border-color .18s, transform .12s; }
button:hover:not(:disabled) { border-color: var(--jin, #c9a45c); background: #443521; }
button:active:not(:disabled) { transform: translateY(1px); }
button:disabled { opacity: .55; cursor: default; }
button:focus-visible, summary:focus-visible, .return-link:focus-visible, textarea:focus-visible { outline: 2px solid #efd18b; outline-offset: 3px; }
.scene-select select:hover { border-color: var(--jin, #c9a45c); }
.stage-content { display: grid; grid-template-columns: minmax(0, 1fr); flex: 1; min-height: 0; overflow: auto; }
.stage-content.with-memorials { grid-template-columns: minmax(0, 1fr) minmax(300px, 360px); }
.audience { min-height: 0; min-width: 0; display: grid; grid-template-rows: minmax(100px, 1fr) auto auto; }
.cast-space { position: relative; min-height: 100px; overflow: hidden; }
.cast-layer { position: absolute; inset: 24px 0 10px; display: flex; justify-content: center; align-items: flex-end; }
.stage[data-scene-phase=leaving] .cast-layer { opacity:0; transform:translateX(-28vw) scale(.97); transition:opacity .25s ease,transform .32s cubic-bezier(.4,0,.8,.5); }
.stage[data-scene-phase=leaving][data-scene-direction=back] .cast-layer { transform:translateX(28vw) scale(.97); }
.stage[data-scene-phase=arriving] .cast-layer { animation:cast-move-in .56s cubic-bezier(.16,.76,.24,1) both; }
.stage[data-scene-phase=arriving][data-scene-direction=back] .cast-layer { animation-name:cast-move-in-back; }
@keyframes cast-move-in { from { opacity:0; transform:translateX(30vw) scale(.97); } to { opacity:1; transform:translateX(0) scale(1); } }
@keyframes cast-move-in-back { from { opacity:0; transform:translateX(-30vw) scale(.97); } to { opacity:1; transform:translateX(0) scale(1); } }
.cast-layer :deep(.portrait) { height: 100%; width: auto; max-height: 540px; max-width: 100%; }
/* 名牌收到左下角一列，字号收敛，不再横压立绘中段 */
.role-caption { position: absolute; bottom: 14px; left: 20px; display: grid; gap: 3px; width: 180px; max-width: 46%; padding: 8px 10px; background: linear-gradient(90deg, #18130feF 75%, #18130f00); text-shadow: 0 1px 4px #000; pointer-events: auto; }
.role-caption span { font-size: 13px; color: #e1cfac; line-height: 1.5; letter-spacing: .08em; }
.role-caption strong { font-size: clamp(18px, 1.5vw, 22px); font-weight: 600; letter-spacing: .12em; color: #ffe1ab; }
.profile-tags { display: flex; flex-wrap: wrap; gap: 2px 6px; margin: 2px 0 0; padding: 0; list-style: none; }
.profile-tags li { font-size: 13px; line-height: 1.5; color: #e2d2b5; padding: 1px 0; }
.profile-tags li + li::before { content: '·'; margin-right: 6px; color: #b99a60; }
.profile-dossier { position: relative; font-size: 13px; }
.profile-dossier > summary { min-height: 44px; color: #e1c58f; text-decoration: underline; text-underline-offset: 4px; }
.profile-sheet { position: absolute; bottom: 100%; left: 0; width: min(320px, calc(100vw - 48px)); padding: 14px; background: #20190ff5; border: 1px solid #c9a45c65; border-radius: 3px; box-shadow: 0 8px 28px #0006; text-shadow: none; }
.profile-sheet { max-height: min(42dvh, 320px); overflow-y:auto; overscroll-behavior:contain; overflow-wrap:anywhere; }
.profile-sheet:focus-visible { outline: 2px solid #efd18b; outline-offset: 2px; }
.profile-sheet > strong { font-size: 16px; }.profile-sheet p { margin: 8px 0; font-size: 13px; line-height: 1.7; }
.profile-sheet dl { display: grid; grid-template-columns: auto 1fr auto 1fr; gap: 8px; margin: 12px 0 0; }.profile-sheet dt { color: #cbb48e; }.profile-sheet dd { margin: 0; font-variant-numeric: tabular-nums; }
.scene-tag { position: absolute; top: 12px; left: 50%; transform: translateX(-50%); color: #e8cf9a; font-size: 13px; letter-spacing: .18em; background: rgba(20,16,12,.62); padding: 5px 12px; border-radius: 999px; pointer-events: none; }
.dialog-area { min-height: 0; max-height: 34dvh; overflow-y: auto; width: min(100% - 40px, 960px); justify-self: center; padding: 6px 0; scrollbar-gutter: stable; }
.relation-strip { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 6px; font-size: 12px; }
.rel-chip { color: #ffd9a0; border: 1px solid rgba(201,164,92,.42); border-radius: 999px; padding: 1px 8px; background: rgba(20,16,12,.55); }
.attr-chip { color: #d3c3a6; border: 1px solid rgba(201,164,92,.2); border-radius: 999px; padding: 1px 8px; letter-spacing: .04em; }
.tool-status { margin: 10px 0 0; font-size: 14px; color: #f1d89e; }
.feedback { display: flex; align-items: center; justify-content: space-between; gap: 12px; font-size: 14px; line-height: 1.6; margin-top: 10px; padding: 10px 12px; border: 1px solid rgba(201,164,92,.4); background: rgba(25,20,15,.96); }
.feedback p { margin: 0; overflow-wrap: anywhere; }
.feedback.error { color: #ffd0bf; border-color: #ad6757; }
.feedback button { flex: none; font-size: 14px; }
.history { margin-top: 8px; font-size: 14px; color: #dac9aa; }
summary { cursor: pointer; display: flex; align-items: center; gap: 8px; width: fit-content; }
summary::before { content: '+'; color: var(--jin, #c9a45c); }
details[open] > summary::before { content: '−'; }
.history ol { margin: 4px 0; padding-left: 22px; }
.history li { padding: 8px 0; }
.history p { margin: 4px 0 0; white-space: pre-wrap; line-height: 1.7; }
/* 输入区压成一行：谕（常用口谕弹出）+ 输入框 + 传旨 + 返，整体只占底部一条 */
.composer { padding: 6px max(20px, calc((100% - 960px) / 2)) 8px; background: rgba(16,13,10,.65); border-top: 1px solid rgba(201,164,92,.16); }
.input-bar { display: grid; grid-template-columns: auto minmax(0, 1fr) auto auto; align-items: end; gap: 8px; }
.input-bar textarea { min-width: 0; width: 100%; resize: none; min-height: 44px; max-height: 96px; border: 1px solid rgba(201,164,92,.45); border-radius: 3px; color: var(--ink, #eee2cd); background: rgba(35,28,20,.9); padding: 9px 11px; line-height: 1.5; font-size: 15px; }
.input-bar textarea::placeholder { color: #a99a80; }
.input-bar .send { background: #922e25; border-color: #d0ad67; color: #fff0d1; min-width: 68px; min-height: 44px; }
.input-bar .stop { min-height: 44px; }
.quick-prompts { position: relative; }
.quick-prompts > summary { list-style: none; width: 40px; height: 40px; justify-content: center; border: 1px solid rgba(201,164,92,.45); border-radius: 3px; color: #e7c785; background: rgba(35,28,20,.9); font-size: 15px; }
.quick-prompts > summary::before { content: none; }
.quick-prompts[open] > summary { border-color: var(--jin, #c9a45c); color: #fff0ce; }
.chips-pop { position: absolute; bottom: calc(100% + 6px); left: 0; z-index: 5; display: flex; flex-direction: column; gap: 4px; min-width: 168px; padding: 6px; background: rgba(24,19,14,.98); border: 1px solid rgba(201,164,92,.4); border-radius: 3px; box-shadow: 0 10px 26px rgba(0,0,0,.5); }
.chips-pop button { text-align: left; font-size: 14px; border-color: transparent; background: transparent; padding: 6px 8px; }
.chips-pop button:hover { background: rgba(201,164,92,.14); border-color: transparent; }
.chips-pop { width:max-content; max-width:calc(100vw - 54px); max-height:min(48dvh,320px); overflow:auto; gap:8px; }
.chips-pop button { min-height:44px; white-space:normal; }
.return-link { display: flex; align-items: center; justify-content: center; width: 40px; height: 40px; color: #dbc398; white-space: nowrap; text-decoration: none; border: 1px solid rgba(201,164,92,.3); border-radius: 3px; font-size: 15px; }
.return-link[aria-disabled=true] { opacity: .5; pointer-events: none; }
.return-link:hover { border-color: var(--jin, #c9a45c); color: #fff0ce; }
.memorial-tray { min-width: 0; min-height: 0; overflow-y: auto; background: rgba(23,18,13,.96); border-left: 1px solid rgba(201,164,92,.4); padding: 20px; }
.memorial-tray > header { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.memorial-tray h2 { font-size: 20px; color: #ead29e; margin: 0; }
.memorial-tray header span, .approval-note { font-size: 14px; color: #d6c3a2; }
.approval-note { margin: 12px 0 20px; line-height: 1.6; }
.memorial-list { display: flex; flex-direction: column; align-items: center; gap: 24px; padding: 0 8px 16px; }
.memorial-list :deep(.memorial) { width: 100%; }
.scene-fade-enter-active { transition: opacity .46s ease,transform .62s ease; }
.scene-fade-leave-active { transition: opacity .34s ease,transform .46s ease; }
.scene-fade-enter-from { opacity: 0; transform: scale(1.025); }
.scene-fade-leave-to { opacity: 0; transform: scale(.985); }
.cast-in-enter-active { transition: opacity .4s ease, transform .4s ease; }
.cast-in-leave-active { transition: opacity .2s ease; }
.cast-in-enter-from { opacity: 0; transform: translateY(10px); }
.cast-in-leave-to { opacity: 0; }
@media (max-width: 780px) {
  .stage-tools { align-items: center; padding: 2px 12px; flex-wrap: nowrap; gap: 8px; min-height: 48px; }
  .stage-heading { min-width: 0; flex-wrap: nowrap; gap: 8px; }
  .stage-eyebrow { flex: none; font-size: 14px; }
  .stage-heading .status { min-width: 0; font-size: 13px; }
  .stage-heading .degraded-tip:not(.source) { display: none; }
  .stage-heading .source { flex: none; font-size: 13px; padding-left: 8px; }
  .scene-select { flex: 0 0 88px; }
  .scene-select select { width: 100%; min-height: 44px; }
  .stage-content.with-memorials { grid-template-columns: minmax(0, 1fr); }
  .stage-content.with-memorials .audience { min-height: max(460px, calc(var(--game-height, 100dvh) - 100px)); }
  .dialog-area { width: calc(100% - 24px); padding: 6px 0; max-height: 29dvh; }
  .cast-layer { inset: 18px 0 6px; justify-content: flex-end; padding-right: 20px; }
  .cast-layer :deep(.portrait) { max-width: 74%; }
  .role-caption { z-index: 2; max-width: 52%; }
  .profile-sheet { max-height: 210px; overflow-y: auto; }
  .composer { padding: 6px 10px 8px; }
  .quick-prompts > summary, .return-link { width: 44px; height: 44px; }
  .input-bar .send { min-width: 60px; }
  .input-bar textarea::placeholder { font-size: 13px; letter-spacing: 0; }
  .relation-strip { gap: 4px; }
  .rel-chip, .attr-chip { font-size: 11px; padding: 0 6px; }
  .role-caption { left: 12px; bottom: 10px; max-width: 60%; }
  .role-caption strong { font-size: 18px; }
  .profile-tags li { font-size: 13px; }
  .memorial-tray { overflow: visible; border-left: 0; border-top: 1px solid rgba(201,164,92,.4); padding: 20px; }
  .memorial-list :deep(.memorial) { max-width: 480px; }
  .feedback { flex-wrap: wrap; }
}
@media (max-height: 620px) {
  .stage-content { overflow-y: auto; }
  .audience { min-height: 0; }
  .cast-space { min-height: 84px; }
  .dialog-area { max-height: 180px; }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation: none !important; transition: none !important; }
}
:global([data-motion=reduced]) .stage * { animation: none !important; transition: none !important; }
</style>
