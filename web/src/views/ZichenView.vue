<template>
  <div class="scene-page zichen" :style="{ '--bg': `url('${sceneBg}')` }">
    <header class="topbar">
      <router-link v-if="!finished" to="/palace" class="back">‹ 回紫禁城</router-link>
      <router-link v-else to="/newgame" class="back">另开新局</router-link>
      <span class="title">紫宸殿 · 存档</span>
      <EmperorStats />
      <MemorialDesk v-if="!finished" />
    </header>
    <!-- 存档面板：靠右浮动、可收缩。
         原先 .body 是整页滚动容器（max-height:100vh-4rem），四块卡片纵向铺满，
         把紫宸殿背景整片挡掉 —— 用户反馈"读档界面太差，别挡背景"。
         现在收成右侧窄栏，收起后只剩一个标签，背景完整露出。 -->
    <button class="panel-toggle" :class="{ folded }" @click="folded = !folded"
            :title="folded ? '展开存档面板' : '收起存档面板'">
      {{ folded ? '存档 ▸' : '▾ 收起' }}
    </button>
    <div class="body" :class="{ folded }">
      <p class="tip">紫宸殿存档管理 —— 开国立号、读档（回退到某次朱批前）、档详情、操作日志；兼领宫禁安检与突发案。</p>

      <!-- 开国建号（原版建号流程：国号年号 → 姓氏身份 → 难度 → 确认 → 落档） -->
      <div v-if="!finished" class="slot newgame-slot">
        <div class="slot-head"><span class="slot-name">开国 · 建号</span></div>
        <p class="slot-desc">另起一档：定国号年号、择难度（原版六档）、立姓氏字辈。新档以当前档为开局底盘。</p>
        <div class="btns">
          <button class="sbtn primary" @click="$router.push('/newgame')">开国立号</button>
        </div>
      </div>

      <!-- 宫禁安检 / 突发案 -->
      <div v-if="!finished" class="slot security">
        <div class="slot-head"><span class="slot-name">宫禁安检 · 突发案</span></div>
        <p class="slot-desc" role="status">{{ security?.notice || '安检状态待读取。' }}</p>
        <p class="slot-desc">安检期间，百官警觉概率从 3% 升至 13%，免判低忠刺杀。最后一回合仍有效。预警不会直接处置朝臣。</p>
        <p v-if="game.summary.宫禁回报" class="slot-desc">第 {{ game.summary.宫禁回报.turn }} 回合 · 治安档 {{ game.summary.宫禁回报.grade }} · {{ game.summary.宫禁回报.reasons?.join('。') || '无新增预警' }}</p>
        <div class="btns">
          <button class="sbtn" :disabled="security?.remaining !== 0" @click="anquanOpen=true">行安检（6回合）</button>
          <button class="sbtn" @click="go('yushi','近日宫中可有异动？刺杀突发案之侦缉，御史台速查')">查突发案</button>
          <button class="sbtn" @click="go('taijian','皇城戒备如何？禁军巡防可严')">问戒备</button>
        </div>
      </div>

      <!-- 安检二级界面（真限频：6回合一检） -->
      <DirectAction v-if="!finished" v-model="anquanOpen" title="紫宸殿 · 宫禁安检"
                    :build-intent="buildAnquan" @settled="onAnquanSettled">
        <p class="note">{{ security?.rule }}</p>
      </DirectAction>

      <!-- 结局 · 史评（原版 newEndScore / endScore / getNewEmper） -->
      <div class="slot endgame">
        <div class="slot-head">
          <span class="slot-name">结局 · 史评</span>
          <button class="sbtn" :disabled="loading" @click="loadEnd">{{ finished ? '回看史评' : '重算' }}</button>
        </div>
        <div v-if="end" class="eg">
          <p class="eg-title" role="status">{{ readBack ? '回读旧档 · ' : '' }}{{ active }} · rev{{ meta?.rev }} · {{ finished ? '正式终局' : '史评试算' }}</p>
          <p v-if="finished" class="slot-desc">{{ end.终局.旧档 ? '旧档记载' : '终局主因' }} · {{ end.终局.主因 }}。本局已结束，可回看史评、读取其他存档或另开新局。</p>
          <p v-else class="slot-desc">试算不写档，可以返回继续本局。<template v-if="end.终局.试算主因">若按当前条件月结，将触发{{ end.终局.试算主因 }}。</template></p>
          <p v-if="!end.终局.寿元已载" class="slot-desc">本档寿元未载，不据此判定驾崩。</p>
          <div class="btns">
            <button v-if="finished" class="sbtn primary" @click="$router.push('/newgame')">另开新局</button>
            <button v-else class="sbtn" @click="$router.push('/palace')">返回继续本局</button>
            <button class="sbtn" @click="saveList?.scrollIntoView()">查看旧档与回退点</button>
          </div>
          <div class="eg-top">
            <span class="eg-score">{{ end.分数 }}</span>
            <span class="eg-lv">评级 {{ end.评级 }} / 5</span>
            <span class="eg-diff">{{ end.难度.名 }} ×{{ end.难度.系数 }}</span>
          </div>
          <p class="eg-title" v-if="end.结局称号">
            {{ finished ? '史评称号' : '试算称号' }} · <b>{{ end.结局称号.name }}</b>
            <span class="eg-same" v-if="end.同档可选.length > 1">（同档：{{ end.同档可选.join('、') }}）</span>
          </p>
          <p class="slot-desc">三项合计 {{ fmtScore(end.分项.难度.原始合计) }} × {{ end.难度.系数 }}，取整得 {{ end.分数 }} 分。旧版另计 {{ end.旧版分数 }} 分。</p>
          <details v-for="k in ['文化','经济','军事']" :key="k" class="eg-breakdown">
            <summary>{{ k }}贡献 · {{ end.分项[k].小计 }} 分</summary>
            <div v-for="item in end.分项[k].贡献" :key="item.项目" class="eg-r">
              <span>{{ item.项目 }}</span>
              <span v-if="item.数值 == null">未载，未计分</span>
              <span v-else>{{ fmtScore(item.数值) }}<template v-if="item.除数 !== 1"> ÷ {{ item.除数 }}</template> × {{ item.权重 }} = {{ fmtScore(item.得分) }}</span>
            </div>
          </details>
          <details class="eg-breakdown">
            <summary>称号依据与未达条件</summary>
            <p class="slot-desc">同评级按表中顺序取首个合格称号。资料不足时不计达成。</p>
            <div v-for="u in end.称号依据" :key="u.id" class="eg-u">
              <strong>{{ u.name }}</strong>{{ u.条件.length ? '' : ' · 本档评级即可' }}
              <div v-for="c in u.条件" :key="c.条件">
                {{ c.条件 }} · {{ !c.可判定 ? '无法判定' : c.达成 ? '已达成' : '未达成' }}<template v-if="c.可判定">（当前 {{ c.当前 }}）</template>
              </div>
            </div>
          </details>
        </div>
        <p v-else class="empty">点「重算」读取当前局结局评分。</p>
      </div>

      <div v-if="err" class="err">
        {{ err }}
        <button v-if="reloadNeeded" type="button" class="sbtn" :disabled="loading" @click="reload">重新读取存档</button>
      </div>

      <!-- 档槽 -->
      <div class="slot" v-if="meta">
        <div class="slot-head">
          <span class="slot-name">档 {{ meta.slot }} · {{ meta.label }}</span>
          <span class="slot-rev">rev{{ meta.rev }}</span>
          <button class="sbtn" :disabled="loading" @click="reload">刷新</button>
        </div>
        <div class="slot-meta">存于 {{ fmtT(meta.saved_at) }} · {{ fmtSize(meta.size) }}</div>
      </div>

      <!-- 诸档（读档 = 切活动档；原版紫宸殿「读档」语义） -->
      <div ref="saveList" class="snap-head" v-if="slots.length">诸档（读此档即换当前局）</div>
      <div class="snap-list" v-if="slots.length">
        <div v-for="s in slots" :key="s.slot" class="snap" :class="{ cur: s.slot === active }">
          <span class="snap-name">{{ s.slot }} · {{ s.label || '—' }}</span>
          <span class="snap-meta">rev{{ s.rev }} · {{ fmtT(s.saved_at) }}</span>
          <span v-if="s.slot === active" class="cur-badge">当前档</span>
          <button v-else class="sbtn" :disabled="loading" @click="doActivate(s)">读此档</button>
          <!-- 删档：不可逆，需在弹窗里手打档名确认 -->
          <button class="sbtn danger" :disabled="loading" @click="doDelete(s)">删档</button>
        </div>
      </div>

      <!-- 快照（回退点） -->
      <div class="snap-head">回退点（朱批留痕，可回到某次拟办前）</div>
      <div class="snap-list" v-if="snaps.length">
        <div v-for="s in snaps" :key="s.name" class="snap">
          <span class="snap-name">{{ s.name }}</span>
          <span class="snap-meta">rev{{ s.rev }} · {{ fmtT(s.t) }} · {{ s.op }}</span>
          <button class="sbtn danger" :disabled="loading"
                  @click="doRollback(s)">回退到此</button>
        </div>
      </div>
      <p v-else class="empty">暂无回退点。</p>

      <!-- 操作日志 -->
      <div class="snap-head" v-if="oplog.length">近事操作日志</div>
      <div class="oplog" v-if="oplog.length">
        <div v-for="(o, i) in oplog" :key="i" class="opline">
          <span class="op-t">{{ fmtT(o.t) }}</span>
          <span class="op-op">{{ o.op }}</span>
          <span class="op-n">{{ (o.applied != null ? '落 ' + o.applied : (o.note || '')) }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import DirectAction from '../components/DirectAction.vue'
import { getJSON, postJSON, sceneUrl } from '../api'
import { useGameSession } from '../game-session'

const router = useRouter()
const game = useGameSession()
// 安检二级界面
const security = computed(() => game.summary.宫禁安检)
const anquanOpen = ref(false)
const buildAnquan = () => ({ action:'anquan_check', agent:'taijian', rationale:'紫禁城安检' })
function onAnquanSettled(){ reload() }
const sceneBg = sceneUrl('study')
const meta = ref(null)
const snaps = ref([])
const oplog = ref([])
const slots = ref([])
const active = ref('')
const end = ref(null)
const finished = computed(() => !!end.value?.终局?.正式)
const saveList = ref(null)
const readBack = ref(false)
const fmtScore = value => Number.isFinite(value) ? +value.toFixed(6) : '—'
const err = ref('')
const reloadNeeded = ref(false)
// 面板收起状态：收起来只为看背景，不丢数据（DOM 保留、只是移出视野）
const folded = ref(false)

function errorText(e) { return e?.message || String(e || '未知错误') }

async function fetchEnd() {
  if (!active.value) {
    end.value = null
    return
  }
  const source = 'save_store:' + active.value + '@rev' + meta.value?.rev
  const result = await getJSON('/api/state/endgame')
  if (source !== 'save_store:' + active.value + '@rev' + meta.value?.rev) return
  if (result?.source && result.source !== source) {
    end.value = null
    reloadNeeded.value = true
    throw new Error('当前存档已变化，请重新读取存档。')
  }
  if (result?.error) throw new Error(result.error)
  end.value = result
}

async function loadEnd() {
  try {
    await fetchEnd()
    return ''
  } catch (e) {
    const message = '结局评分读取失败：' + errorText(e)
    err.value = message
    return message
  }
}
const loading = ref(false)

function go(role, say) {
  router.push({ path: '/chat/' + role, query: { from: 'zichen', slot: active.value || game.active, say } })
}

function fmtT(t) { return t ? new Date(t * 1000).toLocaleString('zh-CN') : '—' }
function fmtSize(n) { return n ? (n / 1024).toFixed(0) + ' KB' : '' }

async function fetchSaveState() {
  const s = await getJSON('/api/save/slots')
  if (!Array.isArray(s.slots)) throw new Error(s.error || '存档列表格式异常')
  const slot = typeof s.active === 'string' ? s.active.trim() : ''
  active.value = slot
  slots.value = s.slots.filter(x => !x.error)
    .slice().sort((a, b) => (b.saved_at || 0) - (a.saved_at || 0))
  meta.value = null
  snaps.value = []
  oplog.value = []
  if (!slot) {
    end.value = null
    return
  }
  const j = await getJSON('/api/save/' + encodeURIComponent(slot))
  if (j?.error || !j?.meta) throw new Error(j?.error || '存档详情缺失')
  meta.value = { ...j.meta, slot }
  snaps.value = (j.snapshots || []).slice().reverse()
  oplog.value = (j.op_log || []).slice().reverse()
}

/**
 * 写操作成功后重新读取本地面板与全局会话。
 * 写操作已经由服务端提交，因此这里只汇总刷新警告，不把它们误报成操作失败。
 */
async function syncAfterMutation() {
  const warnings = []
  let saveStateReady = false
  reloadNeeded.value = false
  meta.value = null
  snaps.value = []
  oplog.value = []
  end.value = null
  try {
    await fetchSaveState()
    saveStateReady = true
  } catch (e) {
    reloadNeeded.value = true
    warnings.push('存档资料未刷新（' + errorText(e) + '）')
  }
  if (saveStateReady) {
    try {
      await fetchEnd()
    } catch (e) {
      warnings.push('结局评分未刷新（' + errorText(e) + '）')
    }
  }
  let globalOk = false
  try {
    globalOk = await game.refresh({ force: true })
  } catch (e) {
    warnings.push('顶栏状态未同步（' + errorText(e) + '）')
  }
  if (!globalOk && !warnings.length) warnings.push('顶栏状态暂未同步，可稍后点刷新')
  return warnings.join('；')
}

async function reload() {
  err.value = ''
  reloadNeeded.value = false
  end.value = null
  try {
    await fetchSaveState()
  } catch (e) {
    reloadNeeded.value = true
    err.value = '读档失败：' + errorText(e)
    return
  }
  try {
    await fetchEnd()
  } catch (e) { err.value = '结局评分读取失败：' + errorText(e) }
}

async function doActivate(s) {
  if (!confirm(`读档「${s.slot} · ${s.label || ''}」？当前局将切换到此档。`)) return
  loading.value = true
  err.value = ''
  try {
    const j = await postJSON(`/api/save/${s.slot}/activate`, {})
    if (j.ok) {
      readBack.value = true
      const warning = await syncAfterMutation()
      err.value = warning ? `已读档「${s.slot}」，但${warning}` : ''
    } else err.value = '读档未成：' + (j.error || '未知')
  } catch (e) { err.value = '读档失败：' + errorText(e) }
  finally { loading.value = false }
}

async function doDelete(s) {
  // 删档不可逆：要求手打档名，与后端 confirm==slot 校验对齐
  const typed = prompt(
    `删档不可逆。\n\n将永久删除「${s.slot} · ${s.label || '—'}」（rev${s.rev}）及其全部回退点。\n` +
    `若这是当前档，删后会自动切到其它最新的档。\n\n` +
    `确认请手打档名：${s.slot}`)
  if (typed === null) return
  if (typed.trim() !== s.slot) { err.value = '删档未成：档名不符，已取消'; return }
  loading.value = true
  err.value = ''
  try {
    const j = await postJSON(`/api/save/${s.slot}/delete`, { confirm: s.slot })
    if (j.ok) {
      if (s.slot === active.value) readBack.value = false
      const warning = await syncAfterMutation()
      let currentState = ''
      if (j.新活动档) currentState = `，当前档改为 ${j.新活动档}`
      else if (!j.剩余槽数) currentState = '，当前已无活动档'
      else if (j.原活动档) currentState = `，当前档仍为 ${j.原活动档}`
      const done = `已删「${s.slot}」${currentState}`
      err.value = warning ? `${done}；但${warning}` : done
    } else err.value = '删档未成：' + (j.error || '未知')
  } catch (e) { err.value = '删档失败：' + errorText(e) }
  finally { loading.value = false }
}

async function doRollback(s) {
  if (!confirm(`恢复 rev${s.rev} 的快照（${s.name}）？当前进度将被覆盖，原有待批奏折将失效，须驳回后重新拟办。`)) return
  loading.value = true
  err.value = ''
  try {
    const j = await postJSON(`/api/save/${meta.value.slot}/rollback`, { name: s.name, expect_rev: meta.value.rev })
    if (j.ok) {
      readBack.value = true
      const warning = await syncAfterMutation()
      const done = `已恢复 rev${s.rev} 的快照，当前版本为 rev${j.rev}`
      err.value = warning ? `${done}，但${warning}` : ''
      alert(done)
    } else err.value = '回退未成：' + (j.error || j.reason || '未知')
  } catch (e) { err.value = '回退失败：' + errorText(e) }
  finally { loading.value = false }
}

onMounted(reload)
</script>

<style scoped>
.zichen { position: relative; width: 100%; height: 100vh; overflow: hidden;
  background: #1a1512 url() center/cover; }
.zichen::before { content: ''; position: absolute; inset: 0;
  background: var(--bg) center/cover; }
.topbar { position: relative; z-index: 30; display: flex; align-items: center;
  gap: 1rem; padding: .7rem 1.2rem;
  background: linear-gradient(180deg, rgba(20,16,12,.85), transparent); }
.back, .title { color: var(--jin-dim); text-decoration: none; }
.title { color: var(--jin); }
/* 右侧浮动窄栏：留出背景，不再整页铺满 */
.body { position: absolute; top: 3.4rem; right: 1rem; bottom: 1rem; z-index: 10;
  width: min(34rem, 42vw); padding: 1rem 1.1rem; overflow-y: auto;
  background: linear-gradient(180deg, rgba(24,19,14,.72), rgba(18,14,10,.78));
  backdrop-filter: blur(4px);
  border: 1px solid rgba(201,164,92,.28); border-radius: 5px;
  transition: transform .28s ease, opacity .28s ease; }
.body.folded { transform: translateX(calc(100% + 1.5rem)); opacity: 0;
  pointer-events: none; }
.panel-toggle { position: absolute; top: 3.4rem; right: 1rem; z-index: 20;
  transform: translateY(-110%);
  background: rgba(30,24,18,.85); color: var(--jin);
  border: 1px solid rgba(201,164,92,.4); border-radius: 3px;
  padding: .18rem .8rem; font-family: inherit; font-size: .82rem; cursor: pointer; }
.panel-toggle:hover { border-color: var(--jin); }
/* 窄屏：面板占满，避免在手机上只剩一条缝 */
@media (max-width: 900px) {
  .body { width: auto; left: 1rem; }
}
.tip { color: var(--ink-dim); font-size: .85rem; margin-bottom: 1rem; }
.err { color: #e8735c; margin-bottom: 1rem; display: flex; align-items: center;
  gap: .6rem; flex-wrap: wrap; }
/* 卡片半透明：让紫宸殿背景纹理透出来（旧版 .9 近乎不透明，整页看着像糊住了） */
.slot { background: rgba(30,24,18,.5); backdrop-filter: blur(3px);
  border: 1px solid rgba(201,164,92,.32);
  border-radius: 4px; padding: .9rem 1.1rem; margin-bottom: 1.1rem; }
.slot-head { display: flex; align-items: center; gap: 1rem; }
.slot-name { color: var(--jin); font-size: 1.05rem; }
.slot-rev { color: var(--ink-dim); }
.slot-meta { color: var(--ink-dim); font-size: .82rem; margin-top: .3rem; }
.sbtn { background: rgba(201,164,92,.15); color: var(--jin);
  border: 1px solid rgba(201,164,92,.4); border-radius: 3px;
  padding: .2rem .9rem; font-family: inherit; font-size: .8rem; cursor: pointer; }
.sbtn:disabled { opacity: .4; cursor: default; }
.sbtn.danger { color: #e8735c; border-color: rgba(232,115,92,.5); }
/* 开国建号入口：主操作做实，与读档等次操作区分 */
.sbtn.primary { background: linear-gradient(180deg, #b03a30, #7e2019); color: #f3e6c8;
  border-color: var(--jin); letter-spacing: .15em; }
.sbtn.primary:hover { filter: brightness(1.08); }
.slot-desc { color: var(--ink-dim); font-size: .84rem; line-height: 1.7; margin: .4rem 0 .1rem; }
.snap-head { color: var(--jin-dim); font-size: .9rem; margin: 1rem 0 .5rem; }
.snap { display: flex; align-items: center; gap: 1rem;
  background: rgba(30,24,18,.8); border: 1px solid rgba(201,164,92,.25);
  border-radius: 3px; padding: .5rem .9rem; margin-bottom: .4rem; }
.snap-name { color: #f3e6c8; font-size: .82rem; flex: 1; min-width: 0;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.snap-meta { color: var(--ink-dim); font-size: .78rem; white-space: nowrap; }
.snap.cur { border-color: var(--jin); }
.cur-badge { color: var(--jin); font-size: .78rem; border: 1px solid rgba(201,164,92,.5);
  border-radius: 3px; padding: .1rem .5rem; }
.empty { color: var(--ink-dim); }
.opline { display: flex; gap: .8rem; color: var(--ink-dim); font-size: .78rem;
  padding: .15rem 0; border-left: 2px solid rgba(201,164,92,.25); padding-left: .6rem; }
.op-t { min-width: 8.5rem; }
.op-op { color: var(--jin-dim); min-width: 5rem; }
.security { border-color: rgba(232,115,92,.4); }
.btns { display: flex; gap: .6rem; flex-wrap: wrap; margin-top: .6rem; }
.eg-top { display: flex; align-items: baseline; gap: 1rem; margin: .3rem 0 .5rem; }
.eg-score { font-size: 2rem; color: var(--jin); font-family: 'STKaiti', serif; }
.eg-lv { color: var(--ink); font-size: .9rem; }
.eg-diff { color: var(--ink-dim); font-size: .8rem; }
.eg-title { color: #f3e6c8; font-size: .95rem; margin: .2rem 0 .7rem; }
.eg-title b { color: var(--jin); }
.eg-same { color: var(--ink-dim); font-size: .78rem; }
.eg-breakdown { padding: .5rem 0; border-top: 1px solid rgba(201,164,92,.25); }
.eg-breakdown summary { color: var(--jin); cursor: pointer; font-size: .88rem; }
.eg-breakdown .eg-r { gap: .6rem; flex-wrap: wrap; line-height: 1.6; }
.eg-breakdown .eg-u { font-size: .82rem; line-height: 1.65; margin-top: .45rem; }
.eg-h { color: var(--jin-dim); font-size: .82rem; border-bottom: 1px solid rgba(201,164,92,.2);
  padding-bottom: .2rem; margin-bottom: .3rem; }
.eg-r { display: flex; justify-content: space-between; color: var(--ink-dim); font-size: .78rem;
  padding: .1rem 0; }
.eg-r span:last-child { color: var(--ink); }
.eg-unmet { margin-top: .7rem; }
.eg-u { color: var(--ink-dim); font-size: .76rem; padding: .1rem 0; }
.eg-u em { color: #b08a3c; font-style: normal; }
@media(max-width:600px){.body{left:12px;right:12px;padding:14px}.snap{flex-wrap:wrap;gap:8px;padding:12px}.snap-name{flex-basis:100%;white-space:normal;overflow-wrap:anywhere}.snap-meta{flex:1 1 100%;white-space:normal}.snap .sbtn{min-height:40px;white-space:nowrap}.slot-head,.eg-top{flex-wrap:wrap;gap:8px}.eg-grid{grid-template-columns:1fr 1fr}.opline{flex-wrap:wrap;overflow-wrap:anywhere}.slot{padding:14px}.sbtn{min-height:36px}}
</style>
