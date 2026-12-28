<template>
  <div class="scene-page harem" :style="{ '--bg': `url('${baseSceneBg}')` }">
    <Transition name="harem-bg">
      <div :key="activeSceneKey" class="harem-backdrop" :data-scene-key="activeSceneKey"
           :style="{ '--scene-bg': `url('${sceneBg}')` }" aria-hidden="true"></div>
    </Transition>
    <header class="topbar">
      <router-link to="/palace" class="back">‹ 回紫禁城</router-link>
      <span class="title">后宫 · 妃嫔</span>
      <EmperorStats />
      <MemorialDesk />
    </header>
    <div class="body">
      <p class="tip">在册妃嫔候旨。点人物召见；册封、中宫与居所依实际宫籍显示，未记居所者单列「未安置」。</p>
      <div class="favor-bar">
        <button class="fbtn" :disabled="!companionPool.length" @click="flipCard">翻牌侍寝</button>
        <button class="fbtn" @click="showRank = !showRank">晋封位分</button>
        <router-link to="/palace-notes" class="fbtn sub selection-link">内廷见闻</router-link>
        <span class="favor-tip" v-if="flipTip">{{ flipTip }}</span>
      </div>
      <nav v-if="roomOptions.length" class="residences" aria-label="后宫居所">
        <span class="residence-label">各宫居所</span>
        <button v-for="room in roomOptions" :key="room.id" class="fbtn sub room-btn"
                :data-room-id="room.id" :data-count="roomCount(room.id)"
                :class="{ active: selectedPalace?.id === room.id }"
                :aria-pressed="selectedPalace?.id === room.id" @click="selectPalace(room)">
          <img v-if="room.bg" class="room-thumb" :src="asset(room.bg)" alt="" decoding="async">
          {{ room.name }}<small>{{ roomCount(room.id) }}</small>
        </button>
        <button v-if="selectedPalace" class="fbtn sub room-btn" @click="selectedPalace = null">全宫</button>
      </nav>
      <p class="room-summary" v-if="selectedPalace">
        {{ selectedPalace.unassigned
          ? `未安置 · ${selectedResidents.length} 位旧档妃嫔待明确居所`
          : `${selectedPalace.name} · ${selectedResidents.length} 位在居` }}
      </p>
      <!-- 金龙殿与慈宁宫此处只传达司礼监口谕，不冒充对应场景跳转。 -->
      <div class="favor-bar subhalls">
        <span class="decree-hint">内廷口谕 · 召司礼监传令</span>
        <button class="fbtn sub" title="向司礼监传口谕，不切换至金龙殿场景"
                @click="decreeToAttendant('朕今晚临金龙殿，着绿头牌侍寝安排')">传谕备金龙殿侍寝</button>
        <button class="fbtn sub" title="向司礼监传口谕，询问慈宁宫近况"
                @click="decreeToAttendant('慈宁宫太后近日安好？可有要事需朕知晓')">传谕探问慈宁宫</button>
        <button class="fbtn sub" @click="$router.push('/garden?from=harem')">御花园</button>
        <router-link class="fbtn sub selection-link" to="/chuxiu">移驾储秀殿</router-link>
        <button class="fbtn sub" @click="lihouOpen=true">立后</button>
        <button class="fbtn sub" @click="feihouOpen=true">废后</button>
        <button v-if="sealHeld" class="fbtn sub" @click="summon(currentQueen)">召见持宝人 · {{ currentQueen.holder }}</button>
        <button v-if="currentQueen" class="fbtn sub" @click="openSeal(currentQueen)">
          {{ currentQueen.holds_queen_seal ? '收回册宝' : '奉还册宝' }}
        </button>
      </div>
      <!-- 皇嗣办理统一进入宗人府，避免把只读史官问答伪装成子女召对。 -->
      <div class="favor-bar subhalls">
        <button class="fbtn sub child" @click="$router.push('/zongren?from=harem')">皇嗣名册</button>
        <button class="fbtn sub child" @click="$router.push('/zongren?from=harem&panel=rites')">成长礼单</button>
        <button class="fbtn sub child" @click="$router.push('/zongren?from=harem&panel=zeshi')">择师教养</button>
        <button class="fbtn sub child" @click="$router.push('/zongren?from=harem&panel=lichu')">立储奏议</button>
      </div>
      <div v-if="showRank" class="rank-panel">
        <span class="rank-tip">先点下方妃嫔选定，再点位分——直达司礼监拟办晋封/降位折子，候陛下朱批真写档。</span>
        <div class="rank-list">
          <button v-for="r in ranks" :key="r.id" class="rank-chip"
                  :disabled="!rankCanSelect(r)" :title="rankReason(r)"
                  @click="rankGo(r)">{{ r.name }}<small>{{ formatFee(r.money) }}</small></button>
        </div>
        <span class="rank-picked" v-if="picked">已选：{{ picked.holder }}（{{ picked.名号 }}）</span>
        <span class="rank-picked dim" v-else>未选妃嫔</span>
      </div>
      <!-- 晋封二级界面（直办真写档）：选妃 + 选位分 → 校验宠爱/册封费 → 朱批落档 -->
      <DirectAction v-model="rankOpen" title="晋封 · 降位"
                    :build-intent="buildRankIntent" @settled="onRankSettled">
        <div class="da-row"><span class="da-k">妃嫔</span>
          <span>{{ picked ? picked.holder + '（' + picked.名号 + '）' : '未选' }}</span></div>
        <div class="da-row"><span class="da-k">拟为</span>
          <span>{{ rankTarget ? rankTarget.name : '—' }}</span></div>
        <div class="da-row"><span class="da-k">册封礼</span>
          <span>{{ rankTarget ? formatFee(rankTarget.money) : '—' }} · 现银 {{ formatFee(money) }}</span></div>
        <p v-if="picked?.rank_used_this_month" class="note">{{ picked.holder }}本游戏月已晋降过位分。</p>
      </DirectAction>

      <!-- 临幸二级界面（真结算）：选定妃嫔 → 朱批 → 快乐/宠爱/健康 落档 -->
      <DirectAction v-model="linxingOpen" title="临幸 · 侍寝"
                    :build-intent="buildLinxingIntent" @settled="onLinxingSettled">
        <div class="da-row"><span class="da-k">妃嫔</span>
          <span>{{ linxingTarget ? linxingTarget.holder + '（' + linxingTarget.名号 + '）' : '—' }}</span></div>
        <div class="da-row"><span class="da-k">结算</span>
          <span>快乐+8~13 · 宠爱+5 · 健康-0~2 · 体力+20</span></div>
        <div class="da-row"><span class="da-k">限频</span>
          <span>一妃一月一幸（读存档游戏月，不看现实日期）</span></div>
      </DirectAction>

      <!-- 立后二级界面（真写档）：选妃 → 校验宠爱>500 → 朱批落 weifen=12 -->
      <DirectAction v-model="lihouOpen" title="立后 · 中宫"
                    :build-intent="buildLihou" @settled="onHouSettled">
        <div class="da-row"><span class="da-k">选妃</span>
          <span class="picklist">
            <button v-for="c in eligibleQueens" :key="c.id" class="pick"
                    :class="{on: lihouTarget && lihouTarget.id===c.id}"
                    @click="lihouTarget=c">{{ c.holder }}</button>
          </span></div>
        <p v-if="lihouTarget" class="note">宠爱 {{ lihouTarget.profile?.attrs?.宠爱 ?? '—' }} · 册封礼 {{ formatFee(queenFee) }} · 御批后迁入中宫。旧后将降为贵嫔，宠爱减 100。</p>
        <p v-if="sealHeld" class="note">现任皇后 {{ currentQueen.holder }} 尚持册宝，须先收回诏册与宝印，方可改立新后。
          <button type="button" class="fbtn sub" @click="collectFirst">前往收回册宝</button>
          <button type="button" class="inline-link" @click="summon(currentQueen)">查看现任皇后</button>
        </p>
        <p v-else-if="!lihouTarget" class="note">须为成年在册妃嫔，宠爱达到 500，并备齐册封礼。御批后迁入中宫。</p>
      </DirectAction>

      <!-- 废后二级界面（真写档）：选后 → 朱批落 weifen=11 -->
      <DirectAction v-model="feihouOpen" title="废后 · 贬降"
                    :build-intent="buildFeihou" @settled="onHouSettled">
        <div class="da-row"><span class="da-k">选后</span>
          <span class="picklist">
            <button v-for="c in deposeQueens" :key="c.id" class="pick"
                    :class="{on: feihouTarget && feihouTarget.id===c.id}"
                    @click="feihouTarget=c">{{ c.holder }}</button>
          </span></div>
        <p class="note" v-if="!queens.length">中宫虚位，无可废之后。</p>
        <p class="note" v-else-if="!deposeQueens.length">{{ queens[0].feihou_reason || '现任皇后尚持册宝，请先收回。' }}</p>
        <p class="note" v-else>废后降为贵嫔并迁出中宫。册宝若仍在皇后手中，须先收回。</p>
      </DirectAction>

      <DirectAction v-model="sealOpen" title="中宫 · 册宝" :build-intent="buildSealIntent"
                    @settled="onHouSettled">
        <div class="da-row"><span class="da-k">皇后</span>
          <span>{{ sealTarget ? sealTarget.holder : '—' }}</span></div>
        <div class="da-row"><span class="da-k">拟办</span>
          <span>{{ sealTarget?.holds_queen_seal ? '收回诏册、宝印与掌理六宫之权' : '奉还诏册、宝印，恢复掌理六宫之权' }}</span></div>
        <p class="note">{{ sealTarget?.holds_queen_seal
          ? '收回后宠爱减 100、额外势力减 50，方可改立新后或废后。'
          : '奉还后宠爱加 50、额外势力加 25。' }}</p>
      </DirectAction>
      <p v-if="loadError" class="empty" role="alert">{{ loadError }} <button class="fbtn" @click="reloadCast">重新传取名册</button></p>
      <details v-if="identityReport.length" class="tip" open>
        <summary>改立前后 · 宗室身份</summary>
        <p v-for="row in identityReport" :key="row.编号">{{ row.姓名 }} · {{ row.编号 }}　{{ row.原身份 }} → {{ row.现身份 }} · {{ row.说明 }}</p>
      </details>
      <p v-if="returnMessage" class="tip" role="status">{{ returnMessage }}</p>
      <div class="cast">
        <TransitionGroup name="resident" tag="div" class="resident-grid">
        <article v-for="c in displayedCast" :key="c.id" class="seat" :class="{ picked: picked && picked.id === c.id }">
          <button :id="`harem-person-${c.id}`" class="summon-seat" :aria-label="`${showRank ? '选定' : '召见'}${c.holder}，${c.名号}`" @click="clickConsort(c)">
            <Portrait :candidates="candidatesOf(c)" :name="c.holder" />
            <span class="name">{{ c.holder }}</span>
            <span class="rank">{{ c.名号 }}</span>
            <span class="residence-tag">{{ residenceName(c.gongdian) }}</span>
            <span v-if="c.holds_queen_seal" class="seal-badge">掌皇后册宝</span>
          </button>
          <small v-if="c.profile?.state?.length" class="condition">{{ c.profile.state.join(' · ') }}</small>
          <small v-if="c.pregnancy > 0" class="condition">有孕 · 距临盆 {{ c.pregnancy }} 月</small>
          <button class="lxbtn" :disabled="!c.can_companion" :title="c.companion_reason || '拟办侍寝'" @click="linxingGo(c, $event)">{{ c.can_companion ? '临幸' : '暂不翻牌' }}</button>
        </article>
        </TransitionGroup>
        <p v-if="!cast.length && loaded && !loadError" class="empty">后宫暂无妃嫔在册。可移驾储秀殿，召见秀女并裁定册入。</p>
        <p v-else-if="!displayedCast.length && selectedPalace && loaded" class="empty">此处暂时清静。可选择另一宫查看在册嫔妃。</p>
        <p v-if="!loaded" class="empty">妃嫔载入中…</p>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, nextTick, onMounted, onBeforeUnmount, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import Portrait from '../components/Portrait.vue'
import { asset, getJSON, portraitCandidates, sceneUrl } from '../api'
import DirectAction from '../components/DirectAction.vue'
import { useGameSession } from '../game-session'

const router = useRouter()
const route = useRoute()
const game = useGameSession()
const cast = ref([])
const palaces = ref([])
const money = ref(null)
const selectedPalace = ref(null)
const loaded = ref(false)
const loadError = ref('')
let castRequest = 0
let disposed = false
const UNASSIGNED_ROOM = 'unassigned'
const companionPool = computed(() => cast.value.filter(c => c.id && c.can_companion))
const assignedPalaceIds = computed(() => new Set(palaces.value.map(room => room.id)))
const unassignedResidents = computed(() => cast.value.filter(c => !assignedPalaceIds.value.has(c.gongdian)))
const selectedResidents = computed(() => {
  if (!selectedPalace.value) return []
  if (selectedPalace.value.unassigned) return unassignedResidents.value
  return cast.value.filter(c => c.gongdian === selectedPalace.value.id)
})
const roomOptions = computed(() => [
  ...palaces.value.map(room => ({ ...room, unassigned: false })),
  ...(unassignedResidents.value.length
    ? [{ id: UNASSIGNED_ROOM, name: '未安置', bg: '', unassigned: true }]
    : [])
])
const displayedCast = computed(() => selectedPalace.value ? selectedResidents.value : cast.value)
const eligibleQueens = computed(() => cast.value.filter(c => c.id && (c.queen_eligible || c.queen_needs_seal)))
const queenFee = computed(() => Number(cast.value.find(c => c.queen_fee != null)?.queen_fee ?? 0))
// 翻牌（绿头牌随机召幸）+ 晋封/降位（直办真写档：二级界面选位分→校验→朱批落档）
const showRank = ref(false)
const flipTip = ref('')
const picked = ref(null)
// 晋封二级界面开关（rankTarget 非空即开）
const rankOpen = computed({
  get: () => rankTarget.value != null,
  set: v => { if (!v) rankTarget.value = null }
})
const ranks = ref([])

// 立后/废后二级界面（真写档 weifen=12 / 降11）
// 立后门户槛以服务端为准（actions._validate_lihou + weiFen 表 chongai），此处不再写死
const lihouTarget = ref(null)
const lihouOpen = computed({ get:()=>lihouTarget.value !== undefined && lihouTarget.value !== null || _lihouFlag.value,
  set:v=>{ _lihouFlag.value=v; if(!v) lihouTarget.value=null } })
const _lihouFlag = ref(false)
const feihouTarget = ref(null)
const queens = computed(() => cast.value.filter(c => c.id && c.is_queen))
const deposeQueens = computed(() => queens.value.filter(c => c.feihou_eligible))
const currentQueen = computed(() => queens.value.find(c => c.holds_queen_seal) || queens.value[0] || null)
const sealHeld = computed(() => queens.value.some(c => c.holds_queen_seal))
const sealTarget = ref(null)
const sealOpen = computed({
  get: () => sealTarget.value != null,
  set: value => { if (!value) sealTarget.value = null }
})
const feihouOpen = computed({ get:()=>_feihouFlag.value, set:v=>{ _feihouFlag.value=v; if(!v) feihouTarget.value=null } })
const _feihouFlag = ref(false)
const buildLihou = () => {
  if (sealHeld.value) throw Error('请先收回现任皇后的册宝。')
  const c = lihouTarget.value
  return c?.queen_eligible ? { action:'lihou', agent:'taijian', target_role:c.id, target_name:c.holder, rationale:'册立 ' + c.holder + ' 为皇后' } : null
}
const buildFeihou = () => feihouTarget.value ? { action:'feihou', agent:'taijian', target_role:feihouTarget.value.id, target_name:feihouTarget.value.holder, rationale:'废 ' + feihouTarget.value.holder + ' 皇后之位' } : null
function openSeal(queen) {
  sealTarget.value = queen
}
const buildSealIntent = () => sealTarget.value ? {
  action: 'hg_quanli', agent: 'taijian', target_role: sealTarget.value.id,
  target_name: sealTarget.value.holder,
  op: sealTarget.value.holds_queen_seal ? 'collect' : 'restore',
  rationale: (sealTarget.value.holds_queen_seal ? '收回 ' : '奉还 ') + sealTarget.value.holder + ' 的皇后册宝'
} : null
const identityReport = ref([]), returnMessage = ref('')
let resume = null
let restoringRoom = true
async function collectFirst() {
  const candidate = lihouTarget.value, queen = currentQueen.value, slot = game.active
  resume = candidate ? { slot, id: candidate.id, name: candidate.holder, queen: queen.id } : null
  lihouOpen.value = false
  await nextTick()
  if (!disposed && slot === game.active && currentQueen.value?.id === queen.id && sealHeld.value) openSeal(queen)
}
function onHouSettled(ev) {
  if (ev?.op !== 'approve') return
  const record = ev.resp?.applied?.[0]?.结算
  if (record?.宗室身份) identityReport.value = record.宗室身份
  if (resume && record?.册宝 === '收回' && record.皇后 === currentQueen.value?.holder) resume.approved = true
  reloadCast()
}
watch(sealOpen, async open => {
  if (open || !resume) return
  const saved = resume
  resume = null
  if (!saved.approved || saved.slot !== game.active) return
  await reloadCast()
  if (disposed || saved.slot !== game.active) return
  const candidate = cast.value.find(c => c.id === saved.id && c.holder === saved.name)
  if (loadError.value || !candidate?.queen_eligible || currentQueen.value?.id !== saved.queen || sealHeld.value) {
    returnMessage.value = candidate?.queen_reason || '名册有变，请重新核对立后人选。'
    return
  }
  returnMessage.value = ''
  lihouTarget.value = candidate
})
// 临幸按原版数值结算，同一人物的月闸由后端校验。
const linxingTarget = ref(null)
const linxingOpen = computed({
  get: () => linxingTarget.value != null,
  set: v => { if (!v) linxingTarget.value = null }
})
function flipCard() {
  const pool = companionPool.value
  if (!pool.length) return
  const pick = pool[Math.floor(Math.random() * pool.length)]
  flipTip.value = `绿头牌翻至 —— ${pick.holder}（${pick.名号}）`
  linxingTarget.value = pick   // 开临幸二级界面
}
function buildLinxingIntent() {
  const c = linxingTarget.value
  if (!c || !c.id) return null
  return { action: 'linxing', agent: 'taijian', target_role: c.id,
           rationale: `临幸 ${c.holder}（${c.名号}）` }
}
function onLinxingSettled(ev) {
  if (ev && ev.op === 'approve') {
    const s = ev.resp && ev.resp.applied && ev.resp.applied[0] && ev.resp.applied[0].结算
    flipTip.value = s
      ? `临幸已毕 —— 快乐+${s.快乐} 宠爱+${s.宠爱}${s.健康损 ? ' 健康-' + s.健康损 : ''}`
      : '临幸已毕。'
    reloadCast()
  }
}
// 晋封面板开着时点妃=选定对象；点「临幸」列另开临幸界面；否则照旧进召对
function clickConsort(c) {
  if (showRank.value) { picked.value = c; return }
  summon(c)
}
function linxingGo(c, ev) {
  ev.stopPropagation()
  if (!c.id || !c.can_companion) return
  linxingTarget.value = c
}
// 晋封/降位：真二级界面 + 真写档（adjust_rank 直办，不走口谕）
// 原版因果链：点晋封 → 开位分界面 → 选定 → 校验宠爱门槛+扣册封费 → 朱批 → 落档
const rankTarget = ref(null)   // 目标位分 {id, name}
function rankGo(r) {
  const c = picked.value
  if (!c || !c.id || !rankCanSelect(r)) return
  rankTarget.value = r
}
function rankCanSelect(r) {
  const c = picked.value
  if (!c || c.type !== 2 || c.rank_used_this_month || r.id === c.weifen) return false
  return r.id < c.weifen || (Number(c.profile?.attrs?.宠爱 ?? 0) >= r.chongai && Number(money.value ?? 0) >= r.money)
}
function rankReason(r) {
  const c = picked.value
  if (!c) return '先选一位妃嫔'
  if (c.type !== 2) return '须选择在册妃嫔'
  if (c.rank_used_this_month) return '本游戏月已晋降过位分'
  if (r.id === c.weifen) return '已是该位分'
  if (r.id > c.weifen && Number(c.profile?.attrs?.宠爱 ?? 0) < r.chongai) return '晋封需宠爱 ' + r.chongai
  if (r.id > c.weifen && Number(money.value ?? 0) < r.money) return '备册封礼需 ' + formatFee(r.money)
  return '拟办：' + c.holder + ' → ' + r.name + '，册封礼 ' + formatFee(r.money)
}
function formatFee(value) {
  const amount = Number(value)
  if (!Number.isFinite(amount)) return '—'
  return amount >= 10000 ? (amount / 10000) + '万两' : amount + '两'
}
function selectPalace(room) {
  selectedPalace.value = selectedPalace.value?.id === room.id ? null : room
}
function buildRankIntent() {
  const c = picked.value, r = rankTarget.value
  if (!c || !c.id || !r) return null
  return {
    action: 'adjust_rank', agent: 'taijian',
    target_role: c.id, weifen: r.id,
    rationale: `晋降 ${c.holder} 之位分为${r.name}`
  }
}
function onRankSettled(ev) {
  if (ev && ev.op === 'approve') {
    // 落档后刷新后宫名册（位分已真写）
    reloadCast()
  }
}
// 164×226 的 xin_gongdian 图只作按钮缩略图；全屏层使用横版宫室场景。
const PALACE_SCENE_KEYS = { 0: 'changlegong', 1: 'zhaohuizhu', 2: 'liuchunju' }
const PALACE_SCENE_BY_NAME = {
  '长乐宫': 'changlegong', '朝晖筑': 'zhaohuizhu', '留春居': 'liuchunju',
}
const baseSceneBg = computed(() => sceneUrl('garden'))
const activeSceneKey = computed(() => {
  const room = selectedPalace.value
  if (!room || room.unassigned) return 'garden'
  return PALACE_SCENE_KEYS[Number(room.id)] || PALACE_SCENE_BY_NAME[room.name] || 'garden'
})
const sceneBg = computed(() => sceneUrl(activeSceneKey.value))
function roomCount(id) {
  return id === UNASSIGNED_ROOM
    ? unassignedResidents.value.length
    : cast.value.filter(c => c.gongdian === id).length
}
function residenceName(id) {
  if (id === UNASSIGNED_ROOM) return '未安置'
  return palaces.value.find(room => room.id === id)?.name || '未安置'
}

function candidatesOf(c) {
  return portraitCandidates(c.id, c.portrait)
}
function summon(c) {
  if (c.id) router.push({ path: '/chat/role:' + c.id, query: {
    from: 'harem', room: selectedPalace.value?.id, person: c.id, slot: game.active,
  } })
}
// 金龙殿与慈宁宫入口只召司礼监传口谕，明确区别于实际场景移驾。
function decreeToAttendant(say) {
  router.push({ path: '/chat/taijian', query: { from: 'harem', slot: game.active, say } })
}

async function reloadCast() {
  const request = ++castRequest
  loadError.value = ''
  try {
    const d = await getJSON('/api/scene/cast?scene=harem')
    if (disposed || request !== castRequest) return
    cast.value = (d && d.cast) || []
    palaces.value = d.palaces || []
    money.value = d.money ?? null
    ranks.value = d.ranks || []
    if (selectedPalace.value) selectedPalace.value = roomOptions.value.find(room => room.id === selectedPalace.value.id) || null
    if (picked.value) picked.value = cast.value.find(c => c.id === picked.value.id) || null
    if (lihouTarget.value) lihouTarget.value = cast.value.find(c => c.id === lihouTarget.value.id && c.holder === lihouTarget.value.holder) || null
    if (feihouTarget.value) feihouTarget.value = cast.value.find(c => c.id === feihouTarget.value.id) || null
    if (restoringRoom && route.query.slot === game.active && route.query.person) {
      const person = cast.value.find(c => String(c.id) === route.query.person)
      if (person && route.query.room != null) {
        selectedPalace.value = roomOptions.value.find(r => r.unassigned ? !assignedPalaceIds.value.has(person.gongdian) : r.id === person.gongdian) || null
      }
      await nextTick()
      if (person && request === castRequest) document.getElementById('harem-person-' + person.id)?.focus()
    }
    restoringRoom = false
  } catch (e) {
    if (!disposed && request === castRequest) loadError.value = '宫籍暂未送达：' + e.message
  }
  if (!disposed && request === castRequest) loaded.value = true
}
watch(() => [game.active, game.activeSave?.rev], ([slot], [previousSlot]) => {
  if (slot !== previousSlot) {
    restoringRoom = false
    resume = null
    returnMessage.value = ''
    identityReport.value = []
    sealOpen.value = lihouOpen.value = feihouOpen.value = false
    cast.value = []; picked.value = null; selectedPalace.value = null; loaded.value = false
  }
  reloadCast()
})
onMounted(reloadCast)
onBeforeUnmount(() => { disposed = true; castRequest++ })
</script>

<style scoped>
.scene-page { position: relative; isolation: isolate; height: 100vh; display: flex; flex-direction: column;
  color: var(--ink); font-family: var(--font-song, "STSong", serif); }
.harem-backdrop { position: absolute; inset: 0; z-index: -1; pointer-events: none;
  background:
    linear-gradient(180deg, rgba(14,10,6,.74) 0%, rgba(14,10,6,.22) 12%, transparent 24%,
      transparent 72%, rgba(10,7,4,.56) 88%, rgba(10,7,4,.80) 100%),
    var(--scene-bg) center/cover no-repeat; }
.harem-bg-enter-active, .harem-bg-leave-active { transition: opacity .48s ease; }
.harem-bg-enter-from, .harem-bg-leave-to { opacity: 0; }

.topbar { display: flex; align-items: center; gap: 1rem; padding: .5rem 1.2rem; }

.back { color: var(--ink-dim); text-decoration: none; } .back:hover { color: var(--jin); }
.title { font-size: 1.1rem; letter-spacing: .2em; color: var(--jin); }
.body { flex: 1; padding: 1.4rem 1.6rem; overflow-y: auto; }
.tip { width: fit-content; max-width: min(100%, 780px); margin: 0 0 1rem; padding: .52rem .8rem;
  color: #f6e7cb; background: rgba(24,18,13,.84); border: 1px solid rgba(201,164,92,.36);
  border-left: 3px solid var(--jin); border-radius: 2px; font-size: .85rem; line-height: 1.65;
  text-shadow: 0 1px 4px #000; box-shadow: 0 6px 18px rgba(0,0,0,.24); backdrop-filter: blur(3px); }
.cast { display: block; }
.resident-grid { display: flex; gap: 1.2rem; flex-wrap: wrap; }
.residences { display: flex; gap: .45rem; flex-wrap: wrap; align-items: center; margin: .75rem 0; }
.residence-label { color: #dcc389; font-size: .8rem; margin-right: .25rem; }
.room-btn { display: inline-flex; align-items: center; gap: .4rem; padding-left: .34rem; }
.room-thumb { width: 28px; height: 40px; flex: none; object-fit: cover; border-radius: 2px;
  border: 1px solid rgba(239,209,139,.55); background: #1b1610; box-shadow: 0 2px 8px rgba(0,0,0,.35); }
.room-btn small { color: #dcc389; }
.room-btn.active { outline: 1px solid var(--jin); color: #fff2cf; }
.room-summary { margin: -.3rem 0 .7rem; color: #dcc389; font-size: .8rem; }
.inline-link { min-height:44px; margin-left:.4rem; padding:.25rem .6rem; color:var(--jin); background:transparent; border:1px solid #c9a45c66; }
 .decree-hint { color: #ead6ae; font-size: .76rem; letter-spacing: .06em;
  text-shadow: 0 1px 4px #000; padding: .2rem .15rem; }
.resident-enter-active, .resident-leave-active, .resident-move { transition: opacity .25s ease, transform .3s ease; }
.resident-enter-from { opacity: 0; transform: translateY(10px); }
.resident-leave-to { opacity: 0; transform: translateY(-8px); }
.resident-leave-active { position: absolute; }
.seat { width: 150px; cursor: pointer; display: flex; flex-direction: column; align-items: center; gap: .4rem;
  /* 旧版写死 height:210px，而 Portrait 组件是 height:100% —— 立绘把整格吃满，
     姓名 / 位分 /「临幸」按钮被挤出格下，压到下一行的人身上（截图实见）。
     改为不限高、由内容撑开；立绘单独给固定高度，文字与按钮恒在格内。 */
}
.seat :deep(.portrait) { height: 168px; }
.seat:hover .name { color: var(--jin); }
/* 姓名/位分原先用 --ink-dim / --jin-dim，在浅色湖面上几乎看不见（截图实见）。
   加暗底 + 描边阴影，无论压在什么背景上都清晰，且不改变排版位置。 */
.name { font-size: .85rem; color: #f2e6cf;
  text-shadow: 0 1px 3px rgba(0,0,0,.95), 0 0 10px rgba(0,0,0,.85);
  letter-spacing: .04em; }
.rank { font-size: .72rem; color: #dcc389;
  text-shadow: 0 1px 3px rgba(0,0,0,.95), 0 0 10px rgba(0,0,0,.85); }
.residence-tag { font-size: .68rem; color: #ead2a1; padding: 1px 7px; border-radius: 999px;
  background: rgba(37,28,20,.78); border: 1px solid rgba(201,164,92,.34); }
.seal-badge { font-size: .68rem; color: #ffe7a8; padding: 1px 7px;
  border: 1px solid rgba(239, 209, 139, .75); border-radius: 999px;
  background: rgba(89, 37, 47, .86); }
.empty { color: var(--ink-dim); }
/* 后宫按钮：保留紫红调（区分场景），但压薄、缩小，别在画面上打架 */
.favor-bar { display: flex; gap: .55rem; align-items: center; margin-bottom: .6rem;
  flex-wrap: wrap; }
.fbtn {
  background: linear-gradient(180deg, rgba(90,34,60,.72), rgba(56,20,38,.80));
  color: #f3e6c8;
  border: 1px solid rgba(201,164,92,.42); border-radius: 3px;
  padding: .3rem .9rem; font-family: inherit; font-size: .84rem;
  letter-spacing: .12em; cursor: pointer;
  backdrop-filter: blur(2px);
  transition: border-color .18s ease, background .18s ease;
}
.fbtn:hover:not(:disabled) {
  border-color: var(--jin);
  background: linear-gradient(180deg, rgba(112,44,74,.85), rgba(72,26,48,.88));
}
.fbtn:disabled { opacity: .4; cursor: default; }
.fbtn.sub { padding: .22rem .65rem; font-size: .76rem; letter-spacing: .06em; }
.fbtn.sub.child {
  background: linear-gradient(180deg, rgba(36,70,106,.72), rgba(20,44,70,.80));
}
.subhalls { flex-wrap: wrap; }
.favor-tip { color: var(--jin); font-size: .85rem; }
.rank-panel { margin-bottom: 1.2rem; padding: .7rem 1rem;
  background: rgba(53,42,30,.7); border: 1px solid rgba(201,164,92,.3); border-radius: 3px; }
.rank-tip { font-size: .82rem; color: var(--ink-dim); display: block; margin-bottom: .6rem; }
.rank-list { display: flex; gap: .5rem; flex-wrap: wrap; }
.rank-chip { font-size: .8rem; color: var(--jin-dim); border: 1px solid rgba(201,164,92,.35);
  border-radius: 10px; padding: .1rem .7rem; background: transparent;
  font-family: inherit; cursor: pointer; }
.rank-chip:hover:not(:disabled) { color: var(--jin); border-color: var(--jin); }
.rank-chip:disabled { opacity: .4; cursor: default; }
.rank-chip small { display: block; opacity: .7; font-size: .65rem; }
.rank-picked { display: block; margin-top: .5rem; font-size: .8rem; color: var(--jin); }
.rank-picked.dim { color: var(--ink-dim); }
.seat.picked .name { color: var(--jin); text-shadow: 0 0 8px rgba(201,164,92,.8); }
.seat.picked :deep(.portrait) { outline: 2px solid var(--jin); outline-offset: 2px; }
.da-row { display: flex; gap: .6rem; margin: .35rem 0; font-size: .92rem; color: var(--ink); }
.da-k { flex: none; width: 3.4em; color: var(--ink-dim); }
/* 不再用 position:relative + z-index 抬层：那只是为了盖住溢出的立绘，
   格高问题修好后它就变成纯粹的重叠隐患。留在正常文档流里。 */
.lxbtn { margin-top: .3rem; font-size: .72rem; padding: .1rem .7rem; cursor: pointer;
  font-family: inherit; color: var(--jin-dim); background: rgba(110,42,74,.85);
  border: 1px solid rgba(201,164,92,.4); border-radius: 10px; letter-spacing: .1em; }
.lxbtn:hover { color: var(--jin); border-color: var(--jin); }
/* 立绘图片不吃点击——按钮在座位上层，避免被 img 拦截（实测 bug） */
.seat :deep(.portrait img) { pointer-events: none; }
.summon-seat { display:flex; flex-direction:column; align-items:center; gap:6px; width:100%; padding:0 0 4px; background:transparent; border:0; font:inherit; cursor:pointer; }
.summon-seat:focus-visible,.fbtn:focus-visible,.lxbtn:focus-visible { outline:2px solid #efd18b; outline-offset:4px; }
.lxbtn:disabled { opacity:.55; cursor:default; }
.condition { color:#e3c69c; background:#261f19c9; padding:2px 8px; font-size:11px; }
.selection-link { display:inline-flex; align-items:center; min-height:36px; box-sizing:border-box; text-decoration:none; }
/* 后宫页已有自己的完整人物名册，通用见闻条会压住底排人物与临幸按钮。 */
:global(.game-viewport:has(> .scene-page.harem) > .enc-bar) { display: none !important; }
@media (prefers-reduced-motion: reduce) {
  .harem-bg-enter-active, .harem-bg-leave-active { transition: none; }
}
</style>
