<template>
  <div class="scene-page" :style="{ '--bg': `url('${sceneUrl('prison')}')` }">
    <header class="topbar">
      <router-link to="/palace?hall=dongdian" class="back">‹ 回东殿</router-link>
      <span class="title">衙门 · 司法</span>
      <EmperorStats />
      <MemorialDesk />
    </header>
    <div class="body">
      <p class="tip">刑部收监和宫中见闻的案件在此候审。查案与天牢处置各耗一时辰，派遣御史即时办理。</p>
      <div v-if="notice" class="notice" :class="{ rejected: noticeKind === 'reject' }" role="status" aria-live="polite">
        <span>{{ notice }}</span>
        <button type="button" class="notice-x" aria-label="关闭提示" @click="notice=''">×</button>
      </div>
      <div v-if="loadError" class="err" role="alert">
        {{ loadError }}
        <button type="button" class="link-btn" @click="loadPrison">重新读取</button>
      </div>
      <div class="panel">
        <div class="panel-head">查案 · 审狱 <span class="status-chip">待查 {{ cases.length }} 案</span></div>
        <p class="row"><span>能力 80 以上定罪，60 至 79 无果，低于 60 失败。每案每回合可查一次。</span></p>
        <p v-for="p in prison.inquiries" :key="p.id" class="row">
          <span>暗查 · {{ p.name }} · {{ p.crime }} · 定罪后收监</span>
          <span v-if="p.finding">{{ p.investigator }}查案 · {{ p.finding }}{{ p.reviewed === prison.huihe ? '，下回合可复查' : '' }}</span>
        </p>
        <p v-if="innGuest && !loading" role="status" class="note">{{ innGuest.reason || '已点选随从 ' + innGuest.person.name + ' · ' + innGuest.person.id }}{{ !cases.length ? ' 眼下没有待查案件。' : '' }}</p>
        <div class="btns"><button class="abtn" :disabled="!canInvestigate" @click="chajanOpen=true">查案</button>
          <router-link class="abtn" to="/city?panel=inn">赴驿馆招随从</router-link>
        </div>
        <p v-if="!prison.investigators.length && !loading" class="note">尚无可办案的御史或随从。</p>
      </div>
      <div ref="inspectionPanel" class="panel" tabindex="-1">
        <div class="panel-head">御史台 · 出差 <span class="status-chip">{{ prison.inspection ? '在途' : '候旨' }}</span></div>
        <InspectionStatus :order="prison.inspection" :outcome="prison.inspectionResult" :legacy="prison.report"
                          :turn="prison.huihe" :sort="route.query.sort" :slot="game.active" />
        <p v-if="!prison.inspection" class="row">赈灾增民心，监工兼顾治安。第三次月结回报。出差期间本人无法查案。</p>
        <p v-if="linkedCity && !loading && !originCity" role="alert">原城已非本国属地、城号无效或存档已切换，请回地图重新选城。</p>
        <p v-else-if="selectedCity" class="row">已选 {{ selectedCity.name }} · 城号 {{ selectedCity.id }} · 民心 {{ selectedCity.support }} · 治安 {{ selectedCity.security }}</p>
        <div class="btns"><button class="abtn" :disabled="!canDispatch" @click="paiqianOpen=true">派遣御史</button>
          <router-link class="abtn" :to="mapRoute">{{ linkedCity ? '返回地图' : '查阅城池' }}</router-link></div>
      </div>
      <div ref="prisonPanel" class="panel">
        <div class="panel-head">天牢 · 人犯
          <span class="status-chip">{{ prison.prisoners.length }} / {{ prison.max }} 人</span>
        </div>
        <p class="row"><span>自动收押者在刑满后销号；御旨下狱者须由陛下开释或正法。每次处置均耗一个时辰。</span>
          <button class="abtn sm" :disabled="loading" @click="loadPrison">{{ loading ? '读取中…' : '刷新' }}</button></p>
        <div v-if="loading && !prison.prisoners.length" class="empty">正在清点天牢名册…</div>
        <div v-else-if="!prison.prisoners.length" class="empty">天牢空无一人。</div>
        <div v-for="p in prison.prisoners" :key="p.id" class="pris">
          <span class="pris-avatar">
            <Portrait :candidates="portraitCandidates(p.id, p.icon)" :name="p.name" />
          </span>
          <span class="pris-info">
            <span class="pris-top">
              <b class="pris-name">{{ p.name }}</b>
              <span v-if="p.caseNo">第 {{ p.caseNo }} 案</span>
              <span class="pris-tag" :class="{ auto: p.state === 0 }">{{ sourceLabel(p.state) }}</span>
            </span>
            <span v-if="p.finding" class="pris-meta">{{p.investigator}}查案 · {{p.finding}}</span>
            <span class="pris-meta">{{ p.crime || '罪名未录' }}<template v-if="crimeOf(p)"> · {{ crimeOf(p).xingfa }}</template>
              · {{ sentenceLabel(p) }}<template v-if="p.zhiwu"> · 原任 {{ p.zhiwu }}</template></span>
          </span>
          <span class="pris-btns">
            <button class="abtn sm" @click="openFan('fanren_shifang', p, '开释')">开释</button>
            <button class="abtn sm" :disabled="p.punished" @click="openFan('fanren_zhemo', p, '用刑')">{{ p.punished ? '本月已用刑' : '用刑' }}</button>
            <button class="abtn sm danger" @click="openFan('fanren_chusi', p, '正法')">正法</button>
          </span>
        </div>
        <details v-if="prison.archive?.length" class="executed">
          <summary>案卷沿革（{{ prison.archive.length }} 案）</summary>
          <details v-for="entry in prison.archive" :key="entry.number" class="case-log">
            <summary>第 {{ entry.number }} 案 · {{ entry.name }}（名籍 {{ entry.person }}） · {{ entry.crime || '罪名未录' }} · {{ entry.closed ? '已结' : '在押' }}</summary>
            <ol><li v-for="(event, i) in entry.events" :key="i">第 {{ event.turn }} 回合 · {{ event.text }}</li></ol>
          </details>
        </details>
        <details v-if="prison.executed.length" class="executed">
          <summary>已正法名册（{{ prison.executed.length }}）</summary>
          <div v-for="p in prison.executed" :key="p.id" class="executed-row">
            <span>{{ p.name || '无名' }}</span>
            <span>{{ p.crime || '罪名未录' }} · 已结案</span>
          </div>
        </details>
        <div class="btns">
          <button class="abtn" :disabled="!canShouya" :title="shouyaReason" @click="shouyaOpen=true">
            {{ canShouya ? '下狱' : shouyaReason }}
          </button>
        </div>
      </div>

      <!-- 下狱：检索选人 + 罪名（cd_yamen__crime 13 条，定刑期） -->
      <DirectAction v-model="shouyaOpen" title="衙门 · 下狱" :build-intent="buildShouya" @settled="onSettled">
        <div class="da-row"><span class="da-k">检索</span>
          <input v-model.trim="candidateQuery" class="sel" placeholder="输入姓名、官职或编号筛选" aria-label="检索待下狱人物">
        </div>
        <div class="da-row top"><span class="da-k">人物</span>
          <div class="candidate-box">
            <div v-if="pickedCandidate" class="picked-line">已选：{{ pickedCandidate.name }}<template v-if="pickedCandidate.zhiwu">（{{ pickedCandidate.zhiwu }}）</template></div>
            <div v-if="candidateOptions.length" class="picklist">
              <button v-for="c in candidateOptions" :key="c.id" class="pick" :class="{ on: syRole === c.id }"
                      type="button" @click="syRole=c.id">
                {{ c.name }}<template v-if="c.zhiwu"> · {{ c.zhiwu }}</template>
              </button>
            </div>
            <span v-else class="note">{{ candidateQuery ? '未找到相符人物。' : '名册中暂无可下狱人物。' }}</span>
            <span v-if="candidateMatchCount > candidateOptions.length" class="note">
              共 {{ candidateMatchCount }} 人，仅列前 {{ candidateOptions.length }} 位；输入姓名或官职可精确查找。
            </span>
          </div>
        </div>
        <div class="da-row"><span class="da-k">罪名</span>
          <select v-model.number="syCrime" class="sel" :disabled="!prison.crimes.length">
            <option v-for="c in prison.crimes" :key="c.id" :value="c.id">
              {{ c.zuiming }}（{{ c.xingfa }}·{{ c.huihe[0] }}-{{ c.huihe[1] }}回合）
            </option>
          </select></div>
        <p class="note">朱批后目标改入天牢并推进时辰。原任官职随下狱清零；刑期按原版罪名表随机。</p>
      </DirectAction>

      <!-- 人犯处置二级界面 -->
      <DirectAction v-model="fanOpen" :title="'天牢 · ' + fanLabel" :build-intent="buildFan" @settled="onSettled">
        <div class="da-row"><span class="da-k">人犯</span><span>{{ fanTarget?.name }}</span></div>
        <div class="da-row"><span class="da-k">罪名</span><span>{{ fanTarget?.crime || '—' }}</span></div>
        <div class="da-row"><span class="da-k">来源</span><span>{{ sourceLabel(fanTarget?.state) }} · {{ fanTarget ? sentenceLabel(fanTarget) : '—' }}</span></div>
        <p class="note">{{ fanNote }}</p>
      </DirectAction>

      <DirectAction v-model="chajanOpen" title="衙门 · 查案" :build-intent="buildChajan" @settled="onSettled">
        <label class="da-row"><span class="da-k">案卷</span>
          <select class="sel" v-model="caseId"><option v-for="p in cases" :key="p.id" :value="p.id">{{p.name}} · {{p.crime}}{{ p.state == null ? ' · 暗查' : ' · 在押' }}</option></select>
        </label>
        <label class="da-row"><span class="da-k">经办</span>
          <select class="sel" v-model="investigator" :disabled="!!innGuest"><option v-for="a in prison.investigators" :key="a.id" :value="a.id">{{a.job}} · {{a.name}} · {{a.id}} · 能力 {{a.skill}}</option></select>
        </label>
        <p class="note">能力取智力加半数政治，有专门能力值则以该值为准。定罪后仍由陛下裁处。</p>
      </DirectAction>
      <DirectAction :key="game.active" v-model="paiqianOpen" title="御史台 · 派遣出差" :build-intent="buildPaiqian" @settled="onSettled">
        <label class="da-row"><span class="da-k">城池</span>
          <select class="sel" v-model="cityId"><option v-for="c in prison.cities" :key="c.id" :value="c.id">{{c.name}} · 城号 {{c.id}} · 民心 {{c.support}} · 治安 {{c.security}}</option></select>
        </label>
        <div class="da-row"><span class="da-k">差事</span>
          <span class="picklist">
            <button v-for="o in ['赈灾','监工']" :key="o" class="pick" :class="{on:pqOp===o}"
                    type="button" @click="pqOp=o">{{o}}</button>
          </span></div>
        <div class="da-row"><span class="da-k">期限</span><span>第三次月结回报差事结果</span></div>
        <p class="note">赈灾增加 8 民心，监工增加 3 民心和 5 治安，上限 100。办成功勋 +10，城池易主或御史离任则撤差。</p>
      </DirectAction>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { cityQuery, matchCity } from '../inspection'
import { innChoice } from '../inn'
import InspectionStatus from '../components/InspectionStatus.vue'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import DirectAction from '../components/DirectAction.vue'
import Portrait from '../components/Portrait.vue'
import { sceneUrl, getJSON, portraitCandidates } from '../api'
import { useGameSession } from '../game-session'

const game = useGameSession()
const route = useRoute()
const prisonPanel = ref(null)
const inspectionPanel = ref(null)
onMounted(() => {
  if (route.query.panel === 'prison') prisonPanel.value?.scrollIntoView({block:'start'})
  if (route.query.panel === 'inspection') inspectionPanel.value?.focus()
})
const chajanOpen = ref(false), paiqianOpen = ref(false)
const pqOp = ref('赈灾')
const cityId = ref(null), caseId = ref(null), investigator = ref(null)
const innGuest = computed(() => innChoice(route.query, game.active, prison.value.investigators, prison.value.away))
const canInvestigate = computed(() => !loading.value && !loadError.value && cases.value.some(a => a.id === caseId.value)
  && prison.value.investigators.some(a => a.id === investigator.value)
  && (!innGuest.value || innGuest.value.person?.id === investigator.value))
const buildChajan = () => canInvestigate.value ? { action:'chajan', target_role:caseId.value,
  case_no:cases.value.find(p => p.id === caseId.value)?.caseNo ?? null,
  investigator:investigator.value, agent:'yushi', rationale:'命御史台核阅积案' } : null
const linkedCity = computed(() => route.query.panel === 'inspection' && route.query.city != null)
const originCity = computed(() => matchCity(prison.value.cities, route.query, game.active))
const selectedCity = computed(() => prison.value.cities.find(c => c.id === cityId.value))
const canDispatch = computed(() => !loading.value && !loadError.value && !prison.value.inspection && !!selectedCity.value
  && (!linkedCity.value || !!originCity.value))
const mapRoute = computed(() => ({ path: '/map', query: linkedCity.value
  ? cityQuery(route.query.city, route.query.sort, route.query.slot) : {} }))
function buildPaiqian() {
  if (!canDispatch.value) throw new Error('请重新核对目标城和御史差遣。')
  return { action:'paiqian_yushi', city_id:cityId.value, agent:'yushi', op:pqOp.value,
    rationale:'遣御史赴' + selectedCity.value.name + '（城号 ' + cityId.value + '）' + pqOp.value }
}

/* ── 天牢 ── */
const prison = ref({ cities: [], investigators: [], inquiries: [], prisoners: [], executed: [], crimes: [], candidates: [], max: 20, huihe: null })
const shouyaOpen = ref(false), syRole = ref(null), syCrime = ref(0)
const fanOpen = ref(false), fanAct = ref(''), fanTarget = ref(null), fanLabel = ref('')
const fanNote = ref('')
const candidateQuery = ref('')
const loading = ref(false), loadError = ref('')
const notice = ref(''), noticeKind = ref('approve')
let refreshSeq = 0

const cases = computed(() => [...prison.value.inquiries, ...prison.value.prisoners].filter(p => p.finding !== '定罪' && p.reviewed !== prison.value.huihe))
const pickedCandidate = computed(() => prison.value.candidates.find(c => c.id === syRole.value) || null)
const candidateMatchCount = computed(() => filteredCandidates().length)
const candidateOptions = computed(() => filteredCandidates().slice(0, 60))
const canShouya = computed(() => !loading.value && prison.value.prisoners.length < prison.value.max
  && prison.value.candidates.length > 0 && prison.value.crimes.length > 0)
const shouyaReason = computed(() => {
  if (loading.value) return '读取中…'
  if (prison.value.prisoners.length >= prison.value.max) return '天牢已满'
  if (!prison.value.candidates.length) return '无待审人物'
  if (!prison.value.crimes.length) return '罪名表未载入'
  return ''
})

function filteredCandidates() {
  const q = candidateQuery.value.trim().toLowerCase()
  const rows = q
    ? prison.value.candidates.filter(c =>
        String(c.name || '').toLowerCase().includes(q)
        || String(c.zhiwu || '').toLowerCase().includes(q)
        || String(c.id).includes(q))
    : prison.value.candidates
  return [...rows].sort((a, b) => {
    if (a.id === syRole.value) return -1
    if (b.id === syRole.value) return 1
    const az = a.zhiwu ? 0 : 1, bz = b.zhiwu ? 0 : 1
    return az - bz || String(a.name || '').localeCompare(String(b.name || ''), 'zh-CN')
  })
}

function crimeOf(p) {
  return prison.value.crimes.find(c => c.id === p?.crime_id) || null
}

function sourceLabel(state) {
  if (state === 0) return '收押待审'
  if (state === 10) return '御旨下狱'
  return '在押'
}

function sentenceLabel(p) {
  if (!p) return '—'
  if (p.returnToPalace) return '宫中案卷，开释后回宫'
  if (p.left == null) return '刑期未记'
  if (p.state === 10) {
    return p.left <= 0
      ? '已届刑期，须御批处置'
      : `余 ${p.left} 回合，须御批处置`
  }
  return p.left <= 0 ? '刑期已满，待月结销号' : `余 ${p.left} 回合，刑满自动销号`
}

async function loadPrison() {
  const seq = ++refreshSeq
  loading.value = true
  loadError.value = ''
  try {
    const j = await getJSON('/api/state/prisoners')
    if (seq !== refreshSeq) return
    if (!j || j.ok === false || j.error) throw new Error(j?.reason || j?.error || '天牢名册读取失败')
    prison.value = {
      cities: j.cities || [], investigators: j.investigators || [], inspection: j.inspection, report: j.report, inspectionResult: j.inspectionResult,
      away: j.away,
      prisoners: Array.isArray(j.prisoners) ? j.prisoners : [],
      archive: Array.isArray(j.archive) ? j.archive : [],
      inquiries: Array.isArray(j.inquiries) ? j.inquiries : [],
      executed: Array.isArray(j.executed) ? j.executed : [],
      crimes: Array.isArray(j.crimes) ? j.crimes : [],
      candidates: Array.isArray(j.candidates) ? j.candidates : [],
      max: Number.isFinite(j.max) ? j.max : 20,
      huihe: j.huihe ?? null,
    }
    if (cityId.value == null && !paiqianOpen.value) {
      cityId.value = (linkedCity.value ? originCity.value : prison.value.cities[0])?.id ?? null
    } else if (!selectedCity.value) cityId.value = null
    if (!cases.value.some(row => row.id === caseId.value)) caseId.value = cases.value[0]?.id ?? null
    if (innGuest.value) investigator.value = innGuest.value.person?.id ?? null
    else if (!prison.value.investigators.some(a => a.id === investigator.value)) investigator.value = prison.value.investigators[0]?.id ?? null
    if (!prison.value.candidates.some(c => c.id === syRole.value)) syRole.value = null
    if (!prison.value.crimes.some(c => c.id === syCrime.value)) syCrime.value = prison.value.crimes[0]?.id ?? 0
  } catch (e) {
    if (seq !== refreshSeq) return
    loadError.value = '天牢名册暂未送达：' + (e?.message || '读取失败')
  } finally {
    if (seq === refreshSeq) loading.value = false
  }
}

function buildShouya() {
  if (syRole.value == null || !prison.value.crimes.some(c => c.id === syCrime.value)) return null
  return { action: 'fanren_shouya', agent: 'taijian', target_role: syRole.value,
           crime_id: syCrime.value, rationale: '下狱问罪' }
}

function openFan(act, p, label) {
  fanAct.value = act; fanTarget.value = p; fanLabel.value = label
  fanNote.value = act === 'fanren_shifang' ? (p.returnToPalace ? '即日开释，恢复原妃位并回宫。' : '下旨免去其罪，即日开释（恢复朝臣身份，原职须赴吏部另行任命）。')
    : act === 'fanren_zhemo' ? '命狱监用刑：忠诚/野心各 -3，同一人一月一次。'
    : '狱监将其就地正法，不可再释。'
  fanOpen.value = true
}

const buildFan = () => fanTarget.value
  ? { action: fanAct.value, agent: 'yushi', target_role: fanTarget.value.id,
      case_no: fanTarget.value.caseNo ?? null,
      rationale: `天牢${fanLabel.value}：${fanTarget.value.name}` }
  : null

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
  return parts.join(' · ')
}

async function onSettled(ev) {
  if (!ev || ev.op === 'retry') return
  noticeKind.value = ev.op
  if (ev.op === 'approve') {
    const applied = ev.resp?.applied?.[0] || {}
    notice.value = describeSettlement(applied)
  } else {
    notice.value = '御批已驳，天牢与御史台账册未作改动。'
  }
  await loadPrison()
}

watch(() => [game.active, route.query.city, route.query.panel, route.query.follower, route.query.name, route.query.slot], () => {
  chajanOpen.value = false
  fanOpen.value = shouyaOpen.value = false
  fanTarget.value = null
  investigator.value = caseId.value = null
  paiqianOpen.value = false
  cityId.value = null
  loadPrison()
}, { immediate: true })
watch(() => game.activeSave?.rev, loadPrison)
</script>

<style scoped>
.case-log { padding: .45rem .6rem; overflow-wrap: anywhere; line-height: 1.7; }
.case-log summary { cursor: pointer; }
.scene-page { height: 100%; min-height: 0; display: flex; flex-direction: column;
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
.abtn:disabled { opacity: .42; cursor: not-allowed; }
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
.da-row { display: flex; gap: .6rem; margin: .35rem 0; font-size: .92rem; color: var(--ink); align-items:center; }
.da-row.top { align-items: flex-start; }
.da-k { flex: none; width: 3.4em; color: var(--ink-dim); }
.picklist { display: inline-flex; flex-wrap: wrap; gap: .5rem; }
.pick { padding: .3rem .8rem; font-size: .82rem; cursor: pointer; font-family: inherit;
  color: var(--jin-dim); background: transparent; border: 1px solid rgba(201,164,92,.35); border-radius: 10px; }
.pick:hover { color: var(--jin); border-color: var(--jin); }
.pick.on { color: #14100c; background: var(--jin); border-color: var(--jin); }
.note { color: var(--ink-dim); font-size: .75rem; margin-top: .6rem; }
.pris { display: flex; align-items: center; gap: .8rem; padding: .65rem 0;
  border-bottom: 1px dashed rgba(201,164,92,.15); font-size: .86rem; }
.pris-avatar { width: 32px; height: 45px; flex: none; overflow: hidden; border: 1px solid rgba(201,164,92,.25);
  background: rgba(20,16,12,.55); }
.pris-avatar :deep(.portrait) { width: 100%; height: 100%; filter: none; }
.pris-info { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: .18rem; }
.pris-top { display: flex; align-items: center; gap: .45rem; }
.pris-name { color: #f3e6c8; font-weight: normal; }
.pris-tag { padding: 0 .35rem; border: 1px solid rgba(201,164,92,.35); border-radius: 2px;
  color: #dec488; font-size: .68rem; }
.pris-tag.auto { border-color: rgba(131,177,121,.45); color: #bdd9b4; }
.pris-meta { color: var(--ink-dim); }
.pris-btns { display: flex; gap: .4rem; flex: none; }
.abtn.sm { padding: .2rem .7rem; font-size: .78rem; letter-spacing: .05em; }
.abtn.danger { background: linear-gradient(180deg,#7e2019,#5a150f); }
.sel { background: rgba(0,0,0,.35); color: var(--ink); font-family: inherit;
  border: 1px solid rgba(201,164,92,.4); border-radius: 3px; padding: .3rem .5rem; max-width: 22rem; }
.candidate-box { flex: 1; min-width: 0; }
.candidate-box .picklist { max-height: 11rem; overflow-y: auto; padding: .15rem; }
.picked-line { color: #e9d8ae; font-size: .78rem; margin-bottom: .35rem; }
.executed { margin-top: .75rem; color: #c9b992; font-size: .8rem; }
.executed summary { cursor: pointer; }
.executed-row { display: flex; justify-content: space-between; gap: 1rem; padding: .28rem 0;
  border-bottom: 1px dotted rgba(201,164,92,.16); color: var(--ink-dim); }
.empty { color: var(--ink-dim); font-size: .84rem; padding: .4rem 0; }
@media (max-width: 720px) {
  .pris { align-items: flex-start; flex-wrap: wrap; }
  .pris-btns { width: 100%; padding-left: 40px; }
}
</style>
