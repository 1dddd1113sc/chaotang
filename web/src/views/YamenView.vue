<template>
  <div class="scene-page" :style="{ '--bg': `url('${sceneUrl('prison')}')` }">
    <header class="topbar">
      <router-link to="/palace" class="back">‹ 回紫禁城</router-link>
      <span class="title">衙门 · 司法</span>
      <EmperorStats />
      <MemorialDesk />
    </header>
    <div class="body">
      <p class="tip">衙门场合 —— 查案审狱、大牢人犯、御史台派遣出差。天牢处置经朱批准奏后落档并推进一个时辰；查案与派遣御史为御批指引。</p>
      <div v-if="notice" class="notice" :class="{ rejected: noticeKind === 'reject' }" role="status" aria-live="polite">
        <span>{{ notice }}</span>
        <button type="button" class="notice-x" aria-label="关闭提示" @click="notice=''">×</button>
      </div>
      <div v-if="loadError" class="err" role="alert">
        {{ loadError }}
        <button type="button" class="link-btn" @click="loadPrison">重新读取</button>
      </div>
      <div class="panel">
        <div class="panel-head">查案 · 审狱 <span class="status-chip guide">御批指引</span></div>
        <p class="row"><span>随从能力 ≥ 80 方可定罪；积案由御史督办。本折记查案御旨，不自动定罪或推进时辰。</span></p>
        <div class="btns"><button class="abtn" @click="chajanOpen=true">查案</button></div>
      </div>
      <div class="panel">
        <div class="panel-head">御史台 · 出差 <span class="status-chip guide">御批指引</span></div>
        <p class="row"><span>遣御史出差赈灾或监工，三回合后回报。当前御批仅立差遣指引，不自动记出差回合。</span></p>
        <div class="btns"><button class="abtn" @click="paiqianOpen=true">派遣御史</button></div>
      </div>
      <div class="panel">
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
              <span class="pris-tag" :class="{ auto: p.state === 0 }">{{ sourceLabel(p.state) }}</span>
            </span>
            <span class="pris-meta">{{ p.crime || '罪名未录' }}<template v-if="crimeOf(p)"> · {{ crimeOf(p).xingfa }}</template>
              · {{ sentenceLabel(p) }}<template v-if="p.zhiwu"> · 原任 {{ p.zhiwu }}</template></span>
          </span>
          <span class="pris-btns">
            <button class="abtn sm" @click="openFan('fanren_shifang', p, '开释')">开释</button>
            <button class="abtn sm" @click="openFan('fanren_zhemo', p, '用刑')">用刑</button>
            <button class="abtn sm danger" @click="openFan('fanren_chusi', p, '正法')">正法</button>
          </span>
        </div>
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

      <DirectAction v-model="chajanOpen" title="衙门 · 查案（御批指引）" :build-intent="buildChajan" @settled="onSettled">
        <div class="da-row"><span class="da-k">事由</span><span>御史台核阅积案、勘问人证</span></div>
        <p class="note">当前案卷尚待游戏内事件展开，本版不伪造案号。朱批后仅立“查案”御旨，不自动定罪、不推进时辰。</p>
      </DirectAction>
      <DirectAction v-model="paiqianOpen" title="御史台 · 派遣出差（御批指引）" :build-intent="buildPaiqian" @settled="onSettled">
        <div class="da-row"><span class="da-k">差事</span>
          <span class="picklist">
            <button v-for="o in ['赈灾','监工']" :key="o" class="pick" :class="{on:pqOp===o}"
                    type="button" @click="pqOp=o">{{o}}</button>
          </span></div>
        <div class="da-row"><span class="da-k">期限</span><span>三回合后回报差事结果</span></div>
        <p class="note">当前御批只生成派遣指引，不自动写入出差状态，也不推进时辰。</p>
      </DirectAction>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import DirectAction from '../components/DirectAction.vue'
import Portrait from '../components/Portrait.vue'
import { sceneUrl, getJSON, portraitCandidates } from '../api'
import { useGameSession } from '../game-session'

const game = useGameSession()
const chajanOpen = ref(false), paiqianOpen = ref(false)
const pqOp = ref('赈灾')
const buildChajan = () => ({ action:'chajan', agent:'yushi', rationale:'命御史台核阅积案' })
const buildPaiqian = () => ({ action:'paiqian_yushi', agent:'yushi', op:pqOp.value, rationale:'遣御史出差'+pqOp.value })

/* ── 天牢 ── */
const prison = ref({ prisoners: [], executed: [], crimes: [], candidates: [], max: 20, huihe: null })
const shouyaOpen = ref(false), syRole = ref(null), syCrime = ref(0)
const fanOpen = ref(false), fanAct = ref(''), fanTarget = ref(null), fanLabel = ref('')
const fanNote = ref('')
const candidateQuery = ref('')
const loading = ref(false), loadError = ref('')
const notice = ref(''), noticeKind = ref('approve')
let refreshSeq = 0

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
      prisoners: Array.isArray(j.prisoners) ? j.prisoners : [],
      executed: Array.isArray(j.executed) ? j.executed : [],
      crimes: Array.isArray(j.crimes) ? j.crimes : [],
      candidates: Array.isArray(j.candidates) ? j.candidates : [],
      max: Number.isFinite(j.max) ? j.max : 20,
      huihe: j.huihe ?? null,
    }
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
  if (!syRole.value || !prison.value.crimes.some(c => c.id === syCrime.value)) return null
  return { action: 'fanren_shouya', agent: 'taijian', target_role: syRole.value,
           crime_id: syCrime.value, rationale: '下狱问罪' }
}

function openFan(act, p, label) {
  fanAct.value = act; fanTarget.value = p; fanLabel.value = label
  fanNote.value = act === 'fanren_shifang' ? '下旨免去其罪，即日开释（原任官职者复职）。'
    : act === 'fanren_zhemo' ? '命狱监用刑：忠诚/野心各 -3，同一人一月一次。'
    : '狱监将其就地正法，不可再释。'
  fanOpen.value = true
}

const buildFan = () => fanTarget.value
  ? { action: fanAct.value, agent: 'yushi', target_role: fanTarget.value.id,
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
  else if (['chajan', 'paiqian_yushi'].includes(applied?.action)) parts.push('御批指引不自动推进时辰')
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

watch(() => [game.active, game.activeSave?.rev], loadPrison, { immediate: true })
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
