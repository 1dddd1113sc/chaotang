<template>
  <!-- 朝堂群奏：朕坐御座，五位阁臣立于阶下（俯视群像，非消息列表） -->
  <div class="stage" :style="{ '--bg': `url('${bgUrl}')` }">
    <div class="scene-layer"></div>

    <header ref="topbarElement" class="court-toolbar">
      <div class="court-heading"><span>五阁臣候旨</span><small>{{ target ? `召对 · ${target.holder || target.名号}` : '点席位召臣问政' }}</small></div>
      <div class="court-tools">
        <button class="ui-btn" :aria-expanded="departmentsOpen" @click="departmentsOpen=!departmentsOpen">六部诸司 {{ departmentsOpen ? '−' : '+' }}</button>
        <button class="ui-btn" :disabled="status==='streaming'" @click="showInduction">首月指引</button>
        <button class="ui-btn" @click="openPending">待批奏折 <span v-if="pendCount" class="pending-count">{{ pendCount }}</span></button>
        <label class="scene-choice"><span class="sr-only">问政场景背景</span><select :disabled="status==='streaming'" :value="curScene" @change="switchScene($event.target.value)"><option v-for="s in scenes" :key="s.key" :value="s.key">{{ s.name }} · 背景</option></select></label>
        <button class="ui-btn primary" :disabled="status==='streaming' || game.clock['临朝中']" :title="game.clock['临朝中']?'已在朝堂':'临朝须朱批准奏'" @click="shangchaoOpen=true">{{ game.clock['临朝中'] ? '已临朝' : '临朝' }}</button>
        <button class="ui-btn subtle" :disabled="status==='streaming' || approvalBusy || checkingRetire" :title="retireBarred?'先批完待奏':!game.clock['临朝中']?'尚未临朝':'拟办退朝并朱批'" @click="retire">退朝</button>
      </div>
    </header>
    <Transition name="departments">
      <section v-if="departmentsOpen" class="department-panel" aria-label="六部诸司">
        <div class="department-heading"><span>朝政事务</span><button class="text-button" @click="departmentsOpen=false">收起 ×</button></div>
        <p class="dept-instructions">问政只预填口谕。办理时点「拟办上奏」才送入御案，准奏后生效。</p>
        <p v-if="baChaoCount" class="dept-instructions">本回合罢朝 {{ Math.min(6,baChaoCount) }} 部。停办顺序按本档逐回合轮换，朝局决定停办数量。</p>
        <div class="dept-dock">
          <button v-for="d in depts" :key="d.key" class="dept" :disabled="d.ban || status==='streaming'" :title="d.ban ? d.banReason : d.desc" @click="deptGo(d)"><span>{{ d.name }}</span><small>{{ d.ban ? d.banReason : deptCaption(d) }}</small></button>
          <button class="dept dept-foreign" :disabled="status==='streaming' || !!foreignBlockedReason"
                  :title="foreignBlockedReason || FOREIGN_DEPT.desc" @click="deptGo(FOREIGN_DEPT)">
            <span>{{ FOREIGN_DEPT.name }}</span><small>{{ foreignBlockedReason || '前往宣政殿' }}</small>
          </button>
        </div>
        <QuickPanel @prefill="t => {draft=t;departmentsOpen=false}" @open-turn="openTurn" />
      </section>
    </Transition>
    <button v-if="specialPolicy" class="special-policy" @click="draft='@丞相 朝局崩坏至此，朕欲行非常之策，卿有何献'">朝局告急 · 点此问策丞相</button>

    <div v-if="deptNotice && !loadError && !departmentsOpen" class="court-error dept-result" role="status">{{ deptNotice }}
      <button v-if="showGraduates" class="ui-btn" @click="showInduction">点名荐任</button>
      <button class="text-button" @click="deptNotice=''">关闭</button></div>
    <GameDialog v-model="induction" title="首月指引 · 取士授官">
      <ol class="induction-list">
        <li><b>礼部开科</b>　选「科举取士」，拟办上奏，再核对奏折并准奏。每月可开一次，录取三人。</li>
        <li><b>吏部荐任</b>　点选新科进士与空缺职。可以先比较两人，只有拟荐者会上奏。驳回后可另选。</li>
        <li><b>核对名册</b>　任命获准后查看现职。退朝前办清待批折，过月后重读可再核对。</li>
      </ol>
      <p v-if="pendCount">御案还有 {{ pendCount }} 折待批，留中可回御案续办。</p>
      <p v-if="loadingOfficials">正在核对吏部名册…</p>
      <p v-else-if="!affairs.officials">名册未送达。<button class="ui-btn" @click="loadOfficials">重新查阅</button></p>
      <div v-else-if="graduates.length" class="graduate-list">
        <div v-for="r in graduates" :key="r.id">
          <span>{{ officialLabel(r) }} · {{ r.guanzhi_name }}</span>
          <button v-if="!r.guanzhi && !r.office_block" class="ui-btn" :data-graduate="r.id" :disabled="libuBlocked" @click="recommend(r)">荐任</button>
          <small v-else>{{ r.guanzhi ? '已任职' : r.office_block }}</small>
        </div>
        <p v-if="libuBlocked">吏部本回合罢朝，请待复开。</p>
      </div>
      <template #footer>
        <button class="ui-btn" @click="induction=false">{{ appointed ? '知道了' : '跳过指引' }}</button>
        <button v-if="pendCount" class="ui-btn primary" @click="induction=false;openPending()">去批折</button>
        <button v-else-if="!graduates.length" class="ui-btn primary" :disabled="loadingOfficials || !affairs.officials || examBlocked" @click="induction=false;kejuOp='kejv';deptGo(depts.find(d=>d.key==='libu2'))">{{ examBlocked ? '礼部罢朝' : '去礼部开科' }}</button>
        <button v-else class="ui-btn" :disabled="libuBlocked" @click="recommend()">查吏部名册</button>
      </template>
    </GameDialog>
    <div v-if="loadError" class="court-error" role="alert">{{ loadError }} <button class="text-button" @click="loadCourt">重试</button></div>
    <PendingDialog v-model="pendingOpen" :origin="pendingOrigin" @settled="onSettled"
                   @busy="approvalBusy=$event" @resume="retire" />
    <TurnDialog v-model="turnOpen" />

    <!-- 户部调税二级界面（真写档）：选税档 → 校验一月一调 → 朱批落 shuilv -->
    <DirectAction v-model="taxOpen" title="户部 · 调国税"
                  :build-intent="buildTaxIntent" @settled="onTaxSettled">
      <TaxComparison v-model="taxPicked" />
      <p class="tax-note">一月一调。选定后拟办上奏，核对奏折再朱批施行。</p>
    </DirectAction>

    <!-- 礼部科举/选秀二级界面（真写档）：选科/选 → 朱批 → EventLockMap 计数进本朝记事 -->
    <DirectAction v-model="kejuOpen" title="礼部 · 科举选秀"
                  :build-intent="buildKeju" @settled="onKejuSettled">
      <div class="da-row"><span class="da-k">开</span>
        <span class="tax-grid">
          <button class="tax-tier" :class="{pick:kejuOp==='kejv'}" @click="kejuOp='kejv'">科举取士</button>
          <button class="tax-tier" :class="{pick:kejuOp==='xuanxiu'}" @click="kejuOp='xuanxiu'">选秀充后宫</button>
        </span></div>
      <p class="tax-note">科举每月一次，录取三名进士，可赴吏部荐任。选秀获准后请移驾储秀殿。</p>
    </DirectAction>

    <!-- 吏部二级界面（真写档）：任免/调俸。选人 + 选空缺官职/俸档 -->
    <DirectAction v-model="libuOpen" title="吏部 · 任免调俸"
                  :build-intent="buildLibu" @settled="onDeptSettled">
      <div class="da-row"><span class="da-k">事</span>
        <span class="tax-grid">
          <button v-for="t in [['appoint','荐任'],['dismiss','罢免'],['salary','调俸'],['faction','派系差事']]" :key="t[0]"
                  class="tax-tier" :class="{pick:libuTab===t[0]}" @click="libuTab=t[0];ofPicked=null">{{ t[1] }}</button>
        </span></div>
      <template v-if="libuTab==='faction'">
        <div class="da-row"><span class="da-k">差事</span><span class="picklist">
          <button v-for="op in Object.keys(missionNote)" class="pick" :key="op" :class="{on:op===mission}" @click="mission=op;ofPicked=null">{{op}}</button>
        </span></div>
        <div v-if="byParty" class="da-row"><span class="da-k">派系</span><span class="picklist">
          <button v-for="(name,i) in affairs.factions" class="pick" :key="name" :class="{on:i===party}" @click="party=i">{{name}}</button>
        </span></div>
        <div v-if="affairs.followers?.length" class="picklist follower-picks" role="group" aria-label="派系差事经办人">
          <button v-for="f in affairs.followers" :key="f.id" class="pick" :class="{on: selectedFollower?.id===f.id}"
                  :aria-pressed="selectedFollower?.id===f.id" @click="chosenFollower=f">
            {{ f.name }} · {{ f.id }} · 成功率 {{ f.skill }}%
          </button>
        </div>
        <p v-if="!loadingOfficials && !selectedFollower" class="tax-note" role="alert">{{ followerReason }}</p>
        <p class="tax-note">{{ selectedFollower ? '由' + selectedFollower.name + '经办，下月回报。' : '' }}{{missionNote[mission]}}</p>
        <p v-for="m in affairs.missions" :key="m.actor" class="tax-note">在办 · {{m.name}} {{m.op}} {{m.target_name || affairs.factions[m.party]+'派'}}</p>
        <div v-for="(line, i) in affairs.reports" :key="i" class="tax-note">
          回报 · {{ line }}
          <details v-if="affairs.factionDetail?.[i]">
            <summary>第 {{affairs.factionDetail[i].turn}} 回合 · 对照名册和亲密度</summary>
            <p v-for="[key, phase] in [['initial','派差时'],['before','办理前'],['after','办理后']]" :key="key">
              {{ phase }} · {{ factionRoster(affairs.factionDetail[i][key]) }}
            </p>
          </details>
        </div>
      </template>
      <div v-if="libuTab!=='faction' || !byParty" class="da-row"><span class="da-k">朝臣</span>
        <span class="picklist">
          <button v-for="o in eligibleOfficials" :key="o.id" class="pick" :class="{on:ofPicked===o.id}"
                  :data-official="o.id" @click="ofPicked=o.id">{{ officialLabel(o) }} · {{o.guanzhi_name}}{{o.graduate?' · 新科':''}}</button>
        </span></div>
      <div v-if="libuTab==='appoint'" class="da-row"><span class="da-k">空缺职</span>
        <span class="picklist">
          <button v-for="v in vacantOffices" :key="v.office" class="pick" :class="{on:officePicked===v.office}"
                  :data-office="v.office" @click="officePicked=v.office">{{ v.name }}</button>
          <span v-if="!vacantOffices.length && !loadingOfficials && affairs.officials">官职已满。请先在「罢免」中选定可免的在职官员，上奏获准后再荐任。</span>
        </span></div>
      <OfficeComparison v-if="libuTab==='appoint' && pickedOfficial" :officials="officials" :selected="pickedOfficial" :office="pickedOffice" @pick="ofPicked=$event" />
      <section v-if="libuTab==='salary'" aria-label="调俸试算">
        <p v-if="!salaryPlan">请先选择一名在职朝臣。</p>
        <template v-else>
          <p>{{ pickedOfficial.guanzhi_name }} · 同职 {{ salaryPlan.holders }} 人，现行 {{ salaryPlan.current }} 档，月俸合计 {{ salaryPlan.amounts[salaryPlan.current]?.toLocaleString('zh-CN') }} 两。</p>
          <div class="picklist">
            <button v-for="tier in salaryTiers" :key="tier.id" class="pick salary-tier"
                    :class="{on:salaryLevel===tier.id}" :aria-pressed="salaryLevel===tier.id"
                    :disabled="salaryPlan.used || tier.id===salaryPlan.current" @click="salaryLevel=tier.id">
              {{ tier.id }}档 · {{ tier.percent ? (tier.percent > 0 ? '+' : '') + tier.percent + '%' : '常俸' }}
            </button>
          </div>
          <p v-if="salaryLevel != null" role="status">调整后月俸合计 {{ salaryPlan.amounts[salaryLevel].toLocaleString('zh-CN') }} 两，月支出 {{ salaryDifference }} 两。计入下次月账，准奏时不扣现银。</p>
          <p class="tax-note">{{ salaryPlan.used ? '此职本月已调俸' : '本月准奏后' }}，{{ salaryPlan.next_year }}年{{ salaryPlan.next_month + 1 }}月可再调。</p>
        </template>
      </section>
      <p class="tax-note">任免即时生效，调俸每职每月一次。掌任免的丞相和在授业的师傅保留原职。</p>
    </DirectAction>

    <!-- 刑部二级界面（真写档）：弹劾五选一 + 罪名等级 -->
    <DirectAction v-model="xingbuOpen" title="刑部 · 弹劾"
                  :build-intent="buildXingbu" @settled="onDeptSettled">
      <div class="da-row"><span class="da-k">朝臣</span>
        <span class="picklist">
          <button v-for="o in officials.filter(o=>o.guanzhi)" :key="o.id" class="pick" :class="{on:ofPicked===o.id}"
                  @click="ofPicked=o.id">{{ o.name }}<template v-if="o.guanzhi_name!=='赋闲'">·{{ o.guanzhi_name }}</template></button>
        </span></div>
      <div class="da-row"><span class="da-k">处置</span>
        <span class="picklist">
          <button v-for="v in CHUFU_VERDICTS" :key="v" class="pick" :class="{on:chufaVerdict===v}"
                  @click="chufaVerdict=v">{{ v }}</button>
        </span></div>
      <div v-if="chufaVerdict==='从轻发落'||chufaVerdict==='严重处罚'" class="da-row"><span class="da-k">罪名等级</span>
        <span class="picklist">
          <button v-for="l in [1,2,3,4,5]" :key="l" class="pick" :class="{on:chufaLevel===l}"
                  @click="chufaLevel=l">{{ l }}级</button>
        </span></div>
      <p class="tax-note">每人每月一奏。收监调查会免职并移交衙门待审。</p>
    </DirectAction>

    <!-- 临朝二级界面（原版：一回合一朝，扣体力-15/健康-10/快乐-10） -->
    <DirectAction v-model="shangchaoOpen" title="临朝 · 升殿"
                  :build-intent="buildShangchao" @settled="onShangchaoSettled">
      <div class="da-row"><span class="da-k">消耗</span>
        <span>体力-15 · 健康-10 · 快乐-10</span></div>
      <div class="da-row"><span class="da-k">节律</span>
        <span>清晨方能升殿，体力须满 40。升殿时辰照旧。</span></div>
      <div class="da-row"><span class="da-k">插曲</span>
        <span>临朝方毕，或有迟到/议论/罢朝之事呈请圣裁</span></div>
      <p class="tax-note">议政裁决和退朝各耗一时辰。奏折批完后方可退朝。</p>
    </DirectAction>
    <DirectAction v-model="retireOpen" title="退朝 · 散朝归宫"
                  :build-intent="buildRetire" @settled="onRetireSettled">
      <div class="da-row"><span class="da-k">朝仪</span><span>朱批准奏后散朝，御驾回宫并推进一时辰。</span></div>
      <p class="tax-note retirement-note">奏折未批完不可散朝。退朝落档后，时间推进与归宫一并生效。</p>
    </DirectAction>

    <!-- 议政插曲二级界面（原版数值表逐字搬运：迟到/议论/罢朝 × 惩/宽，掷骰落三值） -->
    <DirectAction v-model="yizhengOpen" :title="yzEvent ? ('议政 · ' + yzEvent.name) : '议政插曲'"
                  :build-intent="buildYizheng" @settled="onYizhengSettled">
      <template v-if="yzEvent">
        <div class="yz-row"><span class="yz-k">涉事</span>
          <span>{{ yzEvent.target.name }}<template v-if="yzEvent.target.guanzhi_name">（{{ yzEvent.target.guanzhi_name }}）</template></span></div>
        <div class="yz-row"><span class="yz-k">事件</span>
          <span>{{ yzEvent.name }}——请陛下圣裁</span></div>
        <div class="yz-row"><span class="yz-k">处置</span>
          <span class="picklist">
            <button v-for="(b, i) in yzEvent.btn" :key="b" class="pick"
                    :class="{on: yzChoice===i}" @click="yzChoice=i">{{ b }}</button>
          </span></div>
        <p class="tax-note">裁决耗一时辰。德行、皇威与百官忠诚影响处置成败，结果记入朝局稳定、皇威和该官忠诚。</p>
      </template>
    </DirectAction>

    <div ref="castElement" class="cast-layer" :class="{solo:visibleCast.length===1}" @keydown.left.prevent="moveSeat(-1)" @keydown.right.prevent="moveSeat(1)">
      <TransitionGroup name="court-cast" appear>
        <button v-for="(c,idx) in visibleCast" :key="c.role" class="cast-slot" :style="{...seatStyle(c),'--arrival-delay':`${Math.min(idx,4)*40}ms`}" :class="{speaking:speaking===c.role && !!current,target:target?.role===c.role}" :aria-label="`召对 ${c.名号} ${c.holder || ''}`" :aria-pressed="target?.role===c.role" :disabled="status==='streaming'" @click="pick(c)">
          <span class="seat-figure"><Portrait :candidates="candidatesOf(c)" :name="c.holder || c.名号" :state="portraitState(c)" /></span>
          <span class="seat-label"><span class="seat-office">{{ c.名号 }}</span><span class="seat-name">{{ c.vacant ? '虚位待任' : c.holder || '候旨' }}</span><span v-if="target?.role===c.role" class="seat-cue">{{ speaking===c.role && current ? '正在回奏' : '御前召对' }}</span></span>
        </button>
      </TransitionGroup>
    </div>
    <div v-if="visibleCast.length>1" class="seat-controls" aria-label="选择阁臣"><button :disabled="status==='streaming'" @click="moveSeat(-1)">‹ 前一席</button><button :disabled="status==='streaming'" @click="moveSeat(1)">后一席 ›</button></div>
    <section class="dialog-area" aria-label="御前奏对">
      <div class="dialog-meta"><span class="agent-phase" :class="status"><i></i>{{ statusText }}</span><span v-if="status==='done' && chatModeLabel(llmMode)" class="degraded-tip">{{ chatModeLabel(llmMode) }}</span><button v-if="staged.length" class="text-button" @click="openPending">拟办已呈御案 · 前往朱批</button><button v-if="lines.length>1" class="text-button history-toggle" @click="historyOpen=!historyOpen">{{ historyOpen ? '收起记录' : '奏对记录' }}</button></div>
      <div v-if="historyOpen" class="prior"><p v-for="(t,i) in lines" :key="i"><b>{{ t.who }}</b> {{ t.text }}</p></div>
      <DialogueBox :label="boxLabel" :title="boxTitle" :text="displayText" :typing="status==='streaming'" :guard-note="guardNote" />
      <p v-if="mentionNotice" class="court-notice" role="status">{{ mentionNotice }}</p>
      <form class="input-bar" @submit.prevent="send()">
        <details class="chips" ref="chipsBox">
          <summary aria-label="常用口谕" title="常用口谕">谕</summary>
          <div class="chips-pop">
            <button v-for="c in chips" :key="c" type="button" :disabled="status==='streaming' || !target || target.vacant" @click="chooseChip(c)">{{ c }}</button>
            <button v-if="status==='error' && lastPrompt" type="button" class="retry-prompt" @click="chooseChip(lastPrompt)">恢复上次口谕</button>
          </div>
        </details>
        <label for="court-prompt" class="yukou">口谕</label>
        <input id="court-prompt" v-model="draft" :disabled="status==='streaming' || !seatsReady || !target || target.vacant" placeholder="问政，或 @名号 点名传旨…" autocomplete="off"/>
        <button v-if="status==='streaming'" type="button" class="ui-btn" @click="cancelReply()">中止</button>
        <button v-else type="submit" class="ui-btn primary" :disabled="!seatsReady || !draft.trim() || !target || target.vacant">传旨</button>
      </form>
    </section>
  </div>
</template>

<script setup>
function factionRoster(rows) {
  if (!rows) return '旧档未载'
  return rows.map(r => `${r.name}（名籍 ${r.id}）亲密 ${r.affinity ?? '未载'}，野心 ${r.ambition ?? '未载'}${r.alive ? '' : '，已离场'}`).join(' / ') || '无人'
}
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useRouter, useRoute, onBeforeRouteLeave } from 'vue-router'

const router = useRouter()
const route = useRoute()
const topbarElement = ref(null)
let topbarObserver
onMounted(() => {
  const header = topbarElement.value
  if (!header) return
  const updateHeaderHeight = () => {
    header.parentElement?.style.setProperty('--court-header-height', `${header.getBoundingClientRect().height}px`)
  }
  topbarObserver = new ResizeObserver(updateHeaderHeight)
  topbarObserver.observe(header)
  updateHeaderHeight()
})
onUnmounted(() => topbarObserver?.disconnect())
import { getJSON, portraitCandidates, chatStream, chatModeLabel, asset, getActiveSave, sceneUrl } from '../api'
import Portrait from '../components/Portrait.vue'
import DialogueBox from '../components/DialogueBox.vue'
import PendingDialog from '../components/PendingDialog.vue'
import TurnDialog from '../components/TurnDialog.vue'
import { useGameSession } from '../game-session'
import { innChoice, dutyText } from '../inn'
import { COURT_DRAFT_PREFIX, useTaskStore } from '../stores.js'

import QuickPanel from '../components/QuickPanel.vue'
import TaxComparison from '../components/TaxComparison.vue'
import DirectAction from '../components/DirectAction.vue'
import GameDialog from '../components/GameDialog.vue'
import OfficeComparison from '../components/OfficeComparison.vue'
import { suspendedDepartments } from '../court-rules.js'

const game = useGameSession()
const task = useTaskStore()
const TASK_OWNER = 'court-chat'
const departmentsOpen = ref(false), pendingOpen = ref(false), turnOpen = ref(false), historyOpen = ref(false)
const pendingOrigin = ref(''), checkingRetire = ref(false)
const loadError = ref(''), lastPrompt = ref(''), phase = ref('')
let streamController = null, streamVersion = 0, disposed = false
const cast = ref([])
const replyRole = ref('')
const target = ref(null), castElement = ref(null), approvalBusy = ref(false)
let listedSlot = '', listedRev = null, courtRequest = 0, courtRefreshPending = false
const seatsReady = ref(false)
const mentionNotice = ref('')
function revealSeat(focus=false){
 if(!castElement.value)return
 const button=castElement.value.querySelector('.cast-slot.target')
 if(focus)button?.focus({preventScroll:true})
 if(window.matchMedia('(max-width:600px)').matches && button){
    const strip=castElement.value
    strip.scrollTo({left:button.offsetLeft-(strip.clientWidth-button.clientWidth)/2,behavior:'instant'})
  }
}
function moveSeat(delta){
 if(status.value==='streaming')return
 const list=visibleCast.value,index=list.findIndex(c=>c.role===target.value?.role)
 const chosen=list[(Math.max(0,index)+delta+list.length)%list.length]
  if(chosen){
    const identityChanged = chosen.role === target.value?.role && seatIdentity(chosen) !== seatIdentity(target.value)
    pick(chosen)
    if (identityChanged) syncSeat(chosen.role)
    nextTick(()=>revealSeat(true))
  }
}
watch(()=>target.value?.role,()=>nextTick(()=>revealSeat()))
const speaking = ref('')
const status = ref('idle')          // idle | streaming | done | refused | error
const current = ref('')
const boxOwner = ref('')            // 当前框内台词归属
const lines = ref([])               // [{who, text}]
const toolNote = ref('')
const guardNote = ref('')
const staged = ref([])
const stagedBatch = ref(0)
const draft = ref('')
const saveRev = ref(null)
const saveLabel = ref('')
const justBumped = ref(false)
const llmMode = ref('')
function seatIdentity(seat) {
  return seat && !seat.fixed && seat.id != null && Number.isInteger(Number(seat.id)) && !seat.vacant ? Number(seat.id) : null
}
function seatDraftKey(slot = game.active, seat = target.value) {
  return COURT_DRAFT_PREFIX + JSON.stringify([String(slot || ''), seat?.role || '', seatIdentity(seat)])
}
function readStoredDraft(key) {
  try { return sessionStorage.getItem(key) || '' } catch { return '' }
}
function storeDraft(key, value) {
  try { sessionStorage.setItem(key, String(value || '')) } catch { /* 内存草稿继续可用 */ }
}
function resetConversation(seat) {
  if (status.value === 'streaming') return false
  streamVersion++
  replyRole.value = ''
  current.value = ''
  lines.value = []
  staged.value = []
  toolNote.value = ''
  guardNote.value = ''
  lastPrompt.value = ''
  llmMode.value = ''
  speaking.value = ''
  boxOwner.value = seat ? seat.名号 : ''
  status.value = 'idle'
  target.value = seat || null
  draft.value = seat ? readStoredDraft(seatDraftKey(game.active, seat)) : ''
  return true
}
function adoptCourt(j, seatRole = target.value?.role) {
  const rows = Array.isArray(j?.court) ? j.court : []
  const candidate = rows.find(c => c.role === seatRole) ||
    rows.find(c => c.role === 'chancellor' && !c.vacant) || rows.find(c => !c.vacant) || null
  return candidate
}

/** 御笔批完 → 刷新权威档 rev 与朝堂（面板与 agent 同源，看到的就是新档） */
async function onSettled(ev) {
  if (ev && ev.op === 'approve') {
    justBumped.value = true
    setTimeout(() => { justBumped.value = false }, 1600)
  }
  // 批复结果先呈现，后续读取失败不能掩盖已经完成的操作。
  if (ev && ev.op !== 'retry') {
    lines.value.push({ who: '内侍', text: ev.op === 'approve'
      ? '朱批已准，着即施行。进度已保存。'
      : (ev.resp?.memory_recorded ? '朱批已驳，朱批已记入君臣旧账。' : '朱批已驳。') })
    if (ev.resp?.warning) lines.value.push({ who: '内侍', text: ev.resp.warning })
  }
  const refreshes = await Promise.allSettled([refreshSave(), loadOfficials(), loadCourt()])
  if (refreshes.some(r => r.status === 'rejected' || r.value === false)) {
    lines.value.push({ who: '内侍', text: '御案资料暂未刷新，请稍后重试。已完成的朱批无需重复提交。' })
  }
}

async function refreshSave() {
  try {
    const s = await getActiveSave()
    if (s.slot == null || s.rev == null) throw new Error('无法读取当前存档底档')
    saveRev.value = s.rev
    saveLabel.value = s.label || ''
    return true
  } catch {
    saveRev.value = null
    return false
  }
}

// 选择问政场景的背景气氛，实际移驾由宫城场景路由处理。
// 图片落点 web/public/assets/scene/{key}.jpg；缺图时 onerror 不回退，保持纯色底
const scenes = [
  // 常朝三景（默认，保留原有）
  { key: 'court', name: '朝堂' },
  { key: 'study', name: '养心殿' },
  { key: 'garden', name: '圆明园' },
  // 宫禁
  { key: 'court_overlook', name: '朝堂·俯视' },
  { key: 'throne_room', name: '金銮殿' },
  { key: 'study_night', name: '养心殿·夜' },
  { key: 'library', name: '藏书阁' },
  { key: 'temple', name: '太庙' },
  { key: 'prison', name: '天牢' },
  // 京畿
  { key: 'city', name: '京城' },
  { key: 'city_gate', name: '城门' },
  { key: 'lantern', name: '京城灯会' },
  { key: 'countryside', name: '郊外' },
  { key: 'ferry', name: '云湖渡' },
  { key: 'pagoda', name: '大雁塔' },
  // 苑囿
  { key: 'garden_snow', name: '圆明园·雪' },
  { key: 'summerpalace', name: '颐和园' },
  { key: 'hunting', name: '狩猎场' },
  { key: 'drillyard', name: '习武场' },
  // 事典
  { key: 'examhall', name: '科举考场' },
  { key: 'arena', name: '比武擂台' },
  { key: 'battlefield', name: '战场' }
]
const curScene = ref('court')
// 分组（下拉用）
const sceneGroups = [
  { label: '宫禁', items: scenes.slice(3, 9) },
  { label: '京畿', items: scenes.slice(9, 15) },
  { label: '苑囿', items: scenes.slice(15, 19) },
  { label: '事典', items: scenes.slice(19) }
]
const bgUrl = computed(() => sceneUrl(curScene.value))
const sceneName = key => (scenes.find(s => s.key === key) || {}).name || key
function switchScene(key) {
  if (curScene.value === key) return
  // 奏对中不许转场：正与阁臣对话时切场景会让双方对不上，得先等话说完
  if (status.value === 'streaming') {
    lines.value.push({ who: '内侍', text: '陛下正与' + (target.value ? target.value.名号 : '阁臣') + '奏对，且待言毕再移驾。' })
    return
  }
  curScene.value = key
  // 仅改变背景，不应改写随驾人物或制造并未发生的移驾记录。
  current.value = ''
  boxOwner.value = '内侍'
  replyRole.value = target.value?.role || ''
  lines.value.push({ who: '内侍', text: '问政场景背景已换为「' + sceneName(key) + '」。' })
}
const chips = computed(() => {
  const own = target.value?.prompts
  if (Array.isArray(own) && own.length) return own
  return ['报上姓名与职分。', '有何所长？', '今年几岁了？']
})
const chipsBox = ref(null)
function chooseChip(text) {
  if (status.value === 'streaming' || !target.value || target.value.vacant) return
  draft.value = String(text || '')
  chipsBox.value.open = false
  document.getElementById('court-prompt')?.focus()
}

// ── S3：十部门直达 + 朝局置灰 + 退朝闸（纯前端，数据走现成接口） ──
const pendCount = computed(() => game.pending)
// 朝局稳定 = countryMap[1].wending（原版真身，见 docs/orig_deep/11 §4）。
// 此前用 anchor.court_stability() 的近似公式，那不是原版函数。
const chaoju = computed(() => {
  const s = game.summary
  const w = s && s.朝局 && (s.朝局.wending ?? s.朝局.值)
  return typeof w === 'number' ? w : null
})
// 原版口径：<800 只是「内阁献策池」的刷出条件，**不是部门置灰线**；
// <500 且 nandu>=2 时 setBachaoBumen 从 [1..6] 里**随机抽 N 个**部门瘫掉；
// <200 且 nandu>=4 触发特殊国策。整条还被 card_1845 包着——离线档无卡牌层，
// 这里按「卡已生效」处理。十部门本身不会因朝局置灰（原版无此逻辑）。
const vacantCount = computed(() => {
  const v = game.summary.空缺官职
  return v ? Object.keys(v).length : 0
})
const uim = computed(() => game.emperor)
const notes = computed(() => game.summary.本朝记事 || {})

// 十部门：奏/吏/户/礼/兵/刑/工/军/文/策（原版 id 0-9；8「文」在 UI 层被剔除不上按钮）。
// 注意：9 号是「策」不是「内阁」——内阁是策部下面的子按钮 1214（event=onlyNeiGeEnter）。
// role=直达召对的阁臣；prefill=无对应阁臣时给当前召对对象预填的口谕
const DEPT_DEFS = [
  { key: 'zou',     name: '奏折',  desc: '批阅奏折', desk: true },
  { key: 'libu',    name: '吏部',  desc: '任免官员', role: 'chancellor',
    prefill: '@丞相 官职空缺几何？可有可任之人' },
  { key: 'hubu',    name: '户部',  desc: '国库钱粮', role: 'chancellor',
    prefill: '@丞相 国库收支如何' },
  { key: 'libu2',   name: '礼部',  desc: '科举选秀', role: 'chancellor',
    prefill: '@丞相 朕欲开科举/选秀，卿以为如何' },
  { key: 'bingbu',  name: '兵部',  desc: '军务边情', role: 'bingbu',
    prefill: '@兵部尚书 军务近况' },
  { key: 'xingbu',  name: '刑部',  desc: '刑名查案', role: 'yushi',
    prefill: '@御史中丞 近日刑名大案如何' },
  { key: 'gongbu',  name: '工部',  desc: '御史监工 · 赈灾', role: 'chancellor',
    prefill: '@丞相 工事营造可有可办者' },
  { key: 'junji',   name: '军务',  desc: '调兵遣将', role: 'bingbu',
    prefill: '@兵部尚书 可调之兵几何' },
  { key: 'wenxuan', name: '文渊',  desc: '修书文教', role: 'shiguan',
    prefill: '@起居注史官 本朝修史进度如何' },
  // 9 号「策」：原版此处开内阁献策（子按钮 1214 onlyNeiGeEnter）
  { key: 'neige',   name: '策',    desc: '内阁献策', role: 'chancellor',
    prefill: '@丞相 朕欲问策，卿有何献' },
]
// 原版十部门之外的重建版直达口；不并入 DEPT_DEFS，避免改动原版部门计数与罢朝抽签池。
const FOREIGN_DEPT = { key: 'waishi', name: '外事', desc: '外交 · 联姻 · 盟属' }
// 朝局闸（原版口径，见 docs/orig_deep/11 §4）：
//   <500 且 nandu>=2 → setBachaoBumen 从 [1..6] 随机抽 floor((500-w)/100) 个部门瘫
//   <200 且 nandu>=4 → 特殊国策
// 注意：<800 不是置灰线，只是内阁献策池的刷出条件（刷出池在别处，不在此处实现）。
const nandu = computed(() => {
  const e = uim.value || {}
  return typeof e.nandu === 'number' ? e.nandu : 0
})
const baChaoCount = computed(() =>
  (chaoju.value != null && chaoju.value < 500 && nandu.value >= 2)
    ? Math.floor((500 - chaoju.value) / 100) : 0)
const specialPolicy = computed(() =>
  chaoju.value != null && chaoju.value < 200 && nandu.value >= 4)

function deptCaption(d) {
  return {hubu:'办理 · 调税', libu:'办理 · 任免调俸', libu2:'办理 · 科举选秀', xingbu:'办理 · 弹劾',
    junji:'前往军务地图', gongbu:'前往衙门', zou:d.stat}[d.key] || '问政 · 预填口谕'
}
const depts = computed(() => {
  const baChaoKeys = suspendedDepartments(game.active, game.clock.回合, baChaoCount.value)
  return DEPT_DEFS.map(d => {
    let stat = ''
    if (d.key === 'zou') stat = pendCount.value ? `待批 ${pendCount.value}` : '无折'
    else if (d.key === 'libu') stat = vacantCount.value ? `空缺 ${vacantCount.value}` : '无缺'
    else if (d.key === 'hubu') stat = uim.value.money != null
      ? `库 ${Math.round(uim.value.money / 10000)}万` : ''
    else if (d.key === 'libu2') stat = notes.value.科举 != null ? `科举 ${notes.value.科举} 次` : ''
    const blocked = ['junji','gongbu'].includes(d.key) && foreignBlockedReason.value
    const ban = baChaoKeys.has(d.key)
    const banReason = ban ? '罢朝 · 下回合轮换' : ''
    if (blocked && !ban) return {...d,ban:true,stat:'先批完待奏并退朝',banReason:'须先批完待奏并退朝'}
    return { ...d, ban, stat, banReason }
  })
})

async function refreshSummary() {
  return game.refresh()
}

// 户部调税二级界面（真写档 adjust_tax：五档直落 shuilv，一月一调）
const taxOpen = ref(false)
const taxPicked = ref(null)
function buildTaxIntent() {
  if (taxPicked.value == null) return null
  return { action: 'adjust_tax', agent: 'chancellor', level: taxPicked.value.level,
           rationale: `调国税为${taxPicked.value.name}（${taxPicked.value.value}%）` }
}
function onTaxSettled(ev) {
  if (ev && ev.op === 'approve') { refreshSummary(); refreshSave() }
}

// 礼部科举/选秀二级界面（真写档：EventLockMap 计数，科举/选秀次数进本朝记事）
const kejuOpen = ref(false)
const kejuOp = ref('kejv')
const buildKeju = () => ({ action: 'kejuxuanju', agent: 'chancellor', op: kejuOp.value,
  rationale: kejuOp.value === 'kejv' ? '开科举取士' : '开选秀充后宫' })
function onKejuSettled(ev) {
  if (ev?.op !== 'approve') return
  const names = ev.resp?.applied?.[0]?.结算?.新科进士
  showGraduates.value = !!names
  if (names) deptNotice.value = '新科进士 ' + names + ' 已入吏部名册。'
  refreshSummary(); refreshSave(); loadOfficials()
}

// ── 吏部任免/调俸 + 刑部弹劾 二级界面（共用朝臣名册/空缺官职数据）──
const affairs = ref({}), mission = ref('打压'), party = ref(0)
const chosenFollower = ref(null)
const innFollower = computed(() => innChoice(route.query, game.active, affairs.value.followers, affairs.value.away))
const selectedFollower = computed(() => chosenFollower.value
  ? affairs.value.followers?.find(f => f.id === chosenFollower.value.id && f.name === chosenFollower.value.name)
  : innFollower.value ? innFollower.value.person : affairs.value.followers?.[0])
const followerReason = computed(() => chosenFollower.value ? dutyText(affairs.value.away?.[chosenFollower.value.id])
  : innFollower.value?.reason || '无空闲随从，可赴京城驿馆招募。')
const byParty = computed(() => ['打压','挑拨'].includes(mission.value))
const missionNote = {打压:'全派野心 -3。',挑拨:'全派亲密度 -5。',离间:'此人对本派亲密度 -15。',谋害:'成功将使目标身亡，无法撤回。'}
const eligibleOfficials = computed(() => officials.value.filter(o => {
  if (libuTab.value==='salary') return o.guanzhi
  if (o.office_block) return false
  if (libuTab.value==='faction') return [0,1,2].includes(o.paixi)
  return libuTab.value==='appoint' || o.guanzhi
}))
const officials = ref([]), vacantOffices = ref([]), salaryTiers = ref({})
const libuOpen = ref(false)   // 吏部（任免/调俸一体）
const xingbuOpen = ref(false) // 刑部（弹劾）
const libuTab = ref('appoint')   // appoint | dismiss | salary
const ofPicked = ref(null)       // 选中朝臣 id
const officePicked = ref(null)   // 选中空缺官职 id
const salaryLevel = ref(null)
const salaryPlan = computed(() => affairs.value.salary_plans?.[pickedOfficial.value?.guanzhi])
const salaryDifference = computed(() => {
  const plan = salaryPlan.value
  const delta = plan.amounts[salaryLevel.value] - plan.amounts[plan.current]
  return (delta > 0 ? '+' : '') + delta.toLocaleString('zh-CN')
})
watch(ofPicked, () => { salaryLevel.value = null })
const chufaVerdict = ref(null)   // 弹劾五选一
const chufaLevel = ref(1)
const CHUFU_VERDICTS = ['压下', '收监调查', '从轻发落', '依法办理', '严重处罚']
const pickedOfficial = computed(() => officials.value.find(o => o.id === ofPicked.value))
const pickedOffice = computed(() => vacantOffices.value.find(o => o.office === officePicked.value))
const induction = ref(false), showGraduates = ref(false), loadingOfficials = ref(false)
const graduates = computed(() => officials.value.filter(r=>r.graduate))
const appointed = computed(() => graduates.value.some(r=>r.guanzhi))
const libuBlocked = computed(() => depts.value.find(d=>d.key==='libu').ban)
const examBlocked = computed(() => depts.value.find(d=>d.key==='libu2').ban)
const officialLabel = r => officials.value.some(o=>o.id!==r.id && o.name===r.name) ? r.name+' · 名籍 '+r.id : r.name
function showInduction() {
  departmentsOpen.value=false
  deptNotice.value=''
  induction.value=true
  loadOfficials()
}
function recommend(r) {
  if(libuBlocked.value || loadingOfficials.value || status.value==='streaming') return
  induction.value=false
  libuTab.value='appoint'
  ofPicked.value=r?.id ?? null
  officePicked.value=null
  libuOpen.value=true
}
let listRequest = 0

async function loadOfficials() {
  const generation = ++listRequest, slot=game.active
  loadingOfficials.value=true
  try {
    const j = await getJSON('/api/state/officials')
    if (disposed || slot!==game.active || generation!==listRequest) return
    if (!j.ok) throw Error(j.error || '名册未送达')
    affairs.value = j
    officials.value = j.officials || []
    vacantOffices.value = j.vacant_offices || []
    salaryTiers.value = j.salary_tiers || {}
  } catch (e) {
    if (disposed || generation!==listRequest || slot!==game.active) return
    affairs.value = {}; officials.value = []; vacantOffices.value = []
    loadError.value = '吏部名册读取失败，请重新打开部门。'
  } finally {
    if (generation===listRequest) loadingOfficials.value=false
  }
}
const buildLibu = () => {
  if (libuTab.value === 'faction') {
    if (loadingOfficials.value || libuBlocked.value) return null
    if (!selectedFollower.value) throw Error(followerReason.value)
    if (!byParty.value && ofPicked.value == null) return null
    const follower = selectedFollower.value
    return {action:'faction_action', agent:'taijian', op:mission.value, follower: follower.id,
      ...(byParty.value ? {paixi_index:party.value} : {target_role:ofPicked.value})}
  }
  if (libuTab.value === 'appoint')
    return (!loadingOfficials.value && pickedOfficial.value && !pickedOfficial.value.office_block && pickedOffice.value && !libuBlocked.value) ? { action: 'appoint', agent: 'chancellor',
      target_role: ofPicked.value, office: officePicked.value,
      rationale: `荐任 ${pickedOfficial.value?.name} 为 ${pickedOffice.value?.name}` } : null
  if (libuTab.value === 'dismiss')
    return ofPicked.value != null ? { action: 'dismiss', agent: 'chancellor',
      target_role: ofPicked.value, rationale: `罢免 ${pickedOfficial.value?.name}` } : null
  if (salaryPlan.value?.used) throw Error('此职本月已调俸，请下月再办。')
  return (salaryPlan.value && salaryLevel.value != null) ? { action: 'adjust_salary', agent: 'chancellor',
    target_role: ofPicked.value, level: salaryLevel.value,
    rationale: `调 ${pickedOfficial.value.guanzhi_name} 至 ${salaryLevel.value} 档，月支出 ${salaryDifference.value} 两` } : null
}
const buildXingbu = () => (ofPicked.value != null && chufaVerdict.value) ? { action: 'chufa_case', agent: 'yushi',
  target_role: ofPicked.value, verdict: chufaVerdict.value,
  ...(['严重处罚','从轻发落'].includes(chufaVerdict.value) ? {level:chufaLevel.value} : {}),
  rationale: `弹劾 ${pickedOfficial.value?.name}` } : null
const deptNotice = ref('')
function onDeptSettled(ev) {
  if (ev?.op !== 'approve') return
  showGraduates.value = false
  const applied = ev.resp?.applied?.[0]
  const result = applied?.结算
  deptNotice.value = result?.移交 ? applied.target_name + '已免职，移交衙门待审。'
    : result?.现职 ? result.姓名 + ' · ' + result.原职 + ' → ' + result.现职
    : result?.差事 || result?.处置 || applied?.御批指引 || '御批已办结。'
  ofPicked.value=null; officePicked.value=null; loadOfficials(); loadCourt()
}

// ── 临朝仪式 + 议政插曲（原版：一回合一朝、体力-15/健康-10/快乐-10、随机迟到/议论/罢朝）──
const shangchaoOpen = ref(false)
const retireOpen = ref(false)
const buildShangchao = () => ({ action: 'shangchao', agent: 'taijian', rationale: '临朝升殿' })
const buildRetire = () => ({ action: 'tuichao', agent: 'taijian', rationale: '散朝归宫' })
async function onRetireSettled(ev) {
  if (ev?.op !== 'approve') return
  await Promise.allSettled([game.refresh(), refreshSave()])
  while (approvalBusy.value || task.busy) await new Promise(resolve => setTimeout(resolve, 16))
  if (!game.clock['临朝中'] && pendCount.value === 0) router.push('/palace')
  else lines.value.push({ who: '内侍', text: '已散朝，但御案尚有 ' + pendCount.value + ' 份待批，阅毕后方可移驾。' })
}
function onShangchaoSettled(ev) {
  if (ev && ev.op === 'approve') {
    refreshSummary(); refreshSave()
    // 原版口径: 临朝触发议政插曲(迟到/议论/罢朝随机)——朱批准临朝后,随机抽一事呈御
    rollYizheng()
  }
}
// 议政插曲：随机抽一事+一涉事官员，玩家选惩/宽，掷骰落三值
const yizhengOpen = ref(false)
const yzEvent = ref(null)     // {yztype, name, btn:[惩,宽], target:{id,name,guanzhi_name}}
const yzChoice = ref(null)    // 0 惩 | 1 宽
const YZ_NAMES = ['迟到', '议论', '罢朝']
const YZ_BTNS = [['惩戒', '宽恕'], ['追究', '无视'], ['追责', '忽视']]
async function rollYizheng() {
  try {
    if (!officials.value.length) await loadOfficials()
    const onDuty = officials.value.filter(o => o.guanzhi)   // 在职朝臣才可涉事
    if (!onDuty.length) return
    const yztype = Math.floor(Math.random() * 3)
    const t = onDuty[Math.floor(Math.random() * onDuty.length)]
    yzEvent.value = { yztype, name: YZ_NAMES[yztype], btn: YZ_BTNS[yztype], target: t }
    yzChoice.value = null
    yizhengOpen.value = true
    lines.value.push({ who: '内侍', text: `临朝方毕，${t.guanzhi_name || '朝臣'} ${t.name} 有「${YZ_NAMES[yztype]}」之事，呈请圣裁。` })
  } catch (e) { /* 插曲不阻塞朝堂 */ }
}
const buildYizheng = () => (yzEvent.value && yzChoice.value != null) ? {
  action: 'yizheng', agent: 'taijian',
  yztype: yzEvent.value.yztype, choice: yzChoice.value,
  target_role: yzEvent.value.target.id,
  rationale: `${yzEvent.value.name}插曲:${yzEvent.value.target.name}——行「${yzEvent.value.btn[yzChoice.value]}」`
} : null
function onYizhengSettled(ev) {
  if (ev && ev.op === 'approve') {
    const s = ev.resp?.applied?.[0]?.结算 || ev.resp?.结算 || ev.resp?.intent?.结算
    if (s) lines.value.push({ who: '内侍', text: `${s.事件}·${s.处置}：掷骰${s.掷骰}，${s.成败}。${s.断语}（稳定${s.稳定>0?'+':''}${s.稳定} 皇威${s.皇威>0?'+':''}${s.皇威} 该官忠诚${s.该官忠诚>0?'+':''}${s.该官忠诚}）` })
    refreshSummary(); refreshSave(); loadOfficials()
  }
}

function deptGo(d) {
  if (d.ban || status.value === 'streaming') return
  departmentsOpen.value = false
  if (d.desk) { openPending(); return }
  if (['waishi','junji','gongbu'].includes(d.key)) {
    if (foreignBlockedReason.value) {
      if (retireBarred.value) openPending()
      else lines.value.push({ who: '内侍', text: foreignBlockedReason.value + '。' })
      return
    }
    router.push({waishi:'/xuanzheng',junji:'/map',gongbu:'/yamen'}[d.key])
    return
  }
  // 户部：开调税二级界面（真写档），不再只是递口谕
  if (d.key === 'hubu') { taxOpen.value = true; return }
  // 礼部：开科举/选秀二级界面（真写档 EventLockMap 计数）
  if (d.key === 'libu2') { kejuOpen.value = true; return }
  // 吏部：任免/调俸二级界面；刑部：弹劾二级界面（真写档）
  if (d.key === 'libu') { ofPicked.value=null; officePicked.value=null; salaryLevel.value=null; loadOfficials(); libuOpen.value = true; return }
  if (d.key === 'xingbu') { ofPicked.value=null; chufaVerdict.value=null; chufaLevel.value=1; loadOfficials(); xingbuOpen.value = true; return }
  if (d.role) {
    const hit = cast.value.find(c => c.role === d.role && !c.vacant)
    if (!hit || !seatsReady.value) { mentionNotice.value = '此席暂不可召，请核对在任者。'; return }
    pick(hit)
  }
  if (d.prefill) draft.value = d.prefill
}

// 退朝闸（原版硬闸）：`QianChaoUI.btnGroupOnTap` 点「退朝」时
//   cardToOtherAttrUpdate(zouZhePiComplete) 为真 → showToast("奏折没有批阅完无法退朝") 后 return
// 即**永不放行**。此前重建版做成「再点一次可强退」，与原版不符，已改硬闸。
const retireBarred = computed(() => pendCount.value > 0)
const foreignBlockedReason = computed(() => {
  if (game.clock['临朝中']) {
    return retireBarred.value
      ? '御案尚有未批奏折，请先批阅退朝再赴宣政殿'
      : '朝会尚未退朝，请先退朝再赴宣政殿'
  }
  if (retireBarred.value) return '御案尚有未批奏折，请先批阅再赴宣政殿'
  return ''
})
async function retire() {
  if (checkingRetire.value || task.busy || disposed) return
  checkingRetire.value = true
  const slot = game.active
  const ready = await game.refresh({ force: true })
  checkingRetire.value = false
  if (disposed || task.busy) return
  if (!ready || (slot && game.active !== slot)) {
    loadError.value = '御案状态暂未确认，请重读后再办退朝。'
    return
  }
  if (retireBarred.value) {
    openPending('retire')
    return
  }
  if (!game.clock['临朝中']) {
    router.push('/palace')
    return
  }
  retireOpen.value = true
}

// 场合=人（原版场合边界）：金銮殿/朝堂列百官；移驾离宫场合（养心殿/圆明园等）
// 只留被召对的那一位——其余阁臣各归本位，不随驾
const visibleCast = computed(() => [...cast.value].sort((a,b)=>(a.slot ?? 0)-(b.slot ?? 0)))

const candidatesOf = c => portraitCandidates(c.id, c.portrait)
// 席次稳定，以人物本身的缩放构成浅弧；点名时只向前半步，不交换位置。
const seatStyle = c => ({ '--seat-scale': 1 - Math.abs((c.slot ?? 2) - 2) * .065 })
const portraitState = c => {
  if (speaking.value === c.role && current.value) return 'speaking'
  return target.value?.role === c.role ? 'selected' : 'listening'
}

const speakerName = computed(() => boxOwner.value || '')
const boxLabel = computed(() => boxOwner.value || (target.value ? target.value.名号 : '阁臣'))
const boxTitle = computed(() => {
  if (boxOwner.value === '内侍') return ''
  const c = target.value
  return c ? (c.holder || (c.vacant ? '虚位待任' : '御前记注')) : ''
})
const displayText = computed(() => {
  if (target.value?.role !== replyRole.value) return ''
  if (status.value === 'streaming' || current.value) return current.value
  const last = lines.value.at(-1)
  return last?.who === '朕' ? '' : last?.text || ''
})
const priorLines = computed(() => {
  const L = lines.value
  return current.value ? L.slice(-3) : L.slice(0, -1).slice(-3)
})
const lastWho = computed(() => {
  const L = lines.value
  return L.length ? L[L.length - 1].who : ''
})
const statusText = computed(() => ({
  idle: '候旨', streaming: toolNote.value || phase.value || '准备奏对…', done: staged.value.length ? '拟办待御批' : '已奏毕',
  stopped: '已中止 · 口谕已保留', refused: '未能应召', error: '奏对中断 · 口谕已保留'
}[status.value]))

function pick(c) {
  if (!seatsReady.value || status.value === 'streaming') return
  mentionNotice.value = ''
  if (target.value?.role === c.role && seatIdentity(target.value) === seatIdentity(c)) return
  resetConversation(c)
}

function openPending(origin) {
  pendingOrigin.value = origin === 'retire' ? origin : ''
  pendingOpen.value = true
}
function openTurn() {
  if (status.value === 'streaming' || approvalBusy.value || task.busy) {
    lines.value.push({ who: '内侍', text: task.hint || '当前事务尚未结束，请稍候再推进。' })
    return
  }
  departmentsOpen.value = false
  pendingOpen.value = false
  turnOpen.value = true
}
function cancelReply(quiet=false) {
  streamVersion++; streamController?.abort(); streamController=null
  if (status.value==='streaming') {
    draft.value=lastPrompt.value
    if (!quiet) current.value=current.value || '奏对已中止，口谕已保留。'
    status.value='stopped'; speaking.value=''; toolNote.value=''
  }
}
async function send(text) {
  if (typeof text !== 'string') text = undefined
  let t=(text || draft.value).trim()
  if (!t || status.value==='streaming' || !seatsReady.value || approvalBusy.value) return
  if (task.busy) { lines.value.push({ who: '内侍', text: task.hint }); return }
  const m=t.match(/^@\s*([^\s，,]+)\s*[，,]?\s*(.*)$/)
  if (m) {
    const name = m[1]
    const byName = new Set(cast.value.filter(c => !c.vacant && (c.名号 === name || c.holder === name)))
    if (byName.size !== 1) {
      const matches = [...byName]
      mentionNotice.value = matches.length > 1
        ? `“${name}”在朝堂重名，请点选对应席位后再传旨。`
        : `朝堂五席中未能认定“${name}”，请核对席位名或姓名后再传旨。`
      lines.value.push({ who: '内侍', text: mentionNotice.value })
      return
    }
    const hit = [...byName][0]
    t = m[2].trim()
    if (hit.role !== target.value?.role) {
      draft.value = ''
      pick(hit)
    }
    if (!t) {
      mentionNotice.value = '已选中' + (hit.holder || hit.名号) + '，请补全口谕后再传旨。'
      return
    }
  } else if (t.startsWith('@')) {
    mentionNotice.value = '请在 @ 后写姓名或官职，再输入口谕。'
    return
  }
  mentionNotice.value = ''
  const who=target.value
  if (!who || who.vacant) return
  lines.value.push({who:'朕',text:t})
  replyRole.value=who.role
  lastPrompt.value=t; draft.value=''
  llmMode.value=''
  status.value='streaming';phase.value='准备奏对…';toolNote.value='';guardNote.value='';staged.value=[];current.value=''
  speaking.value=who.role;boxOwner.value=who.名号+(who.holder?' · '+who.holder:'')
  const version=++streamVersion
  streamController=new AbortController()
  let completed=false
  try {
    const expected = seatIdentity(who)
    for await (const ev of chatStream({role:who.role,text:t,session_id:'court',slot:listedSlot || game.active,scene:curScene.value,
      expected_person_id:expected ?? undefined, expected_rev:listedRev,
      save_slot:listedSlot || undefined},{signal:streamController.signal})) {
      if(disposed || version!==streamVersion)return
      if(ev.type==='start'){if(ev.mode)llmMode.value=ev.mode;phase.value='阁臣正在奏对…'}
      else if(ev.type==='tool')toolNote.value=ev.label || '正在查证…'
      else if(ev.type==='delta'){toolNote.value='';phase.value='正在奏对…';current.value+=ev.text || ''}
      else if(ev.type==='reset')current.value=''
      else if(ev.type==='guard')guardNote.value=ev.note || '已按典章校正'
      else if(ev.type==='actions'){stagedBatch.value++;staged.value=ev.staged || [];refreshSummary();for(const r of ev.rejected || [])lines.value.push({who:'御案',text:'拟办未成 — '+r})}
      else if(ev.type==='refused'){
        const refusal = ev.reason || ''
        current.value=ev.text || '此人暂未应召。'
        draft.value=lastPrompt.value
        status.value='refused'
        if (refusal === 'person_changed') {
          current.value = ''
          replyRole.value = ''
          mentionNotice.value = '人物资料已变，正在核对名册。'
          if (await syncSeat(who.role) && version === streamVersion) {
            mentionNotice.value = '名册已更新，请核对后再传旨。'
          }
        }
        return
      }
      else if(ev.type==='error')throw new Error(ev.error || '奏对服务暂未应答')
      else if(ev.type==='done'){
        if(ev.ok===false || ev.meta?.ok===false || ev.meta?.error || ev.meta?.refused) throw new Error('奏对未完成，请重新传旨。')
        if(ev.meta?.mode)llmMode.value=ev.meta.mode
        completed=true
        break
      }
    }
    if(version!==streamVersion || disposed)return
    if(!completed)throw new Error('回复连接提前结束，请重新传旨。')
    if(current.value){lines.value.push({who:boxOwner.value,text:current.value});current.value=''}
    status.value='done'
  } catch(e) {
    if(version!==streamVersion || disposed)return
    draft.value=lastPrompt.value
    current.value=(current.value ? current.value+'\n' : '')+'奏对暂未完成：'+e.message
    status.value='error'
  } finally {
    if(version===streamVersion){speaking.value='';toolNote.value='';streamController=null;if(status.value==='streaming')status.value='done'}
  }
}
async function syncSeat(targetRole = target.value?.role || 'chancellor') {
  if (disposed || !game.active) return false
  if (status.value === 'streaming' || approvalBusy.value) {
    courtRefreshPending = true
    return
  }
  courtRefreshPending = false
  const generation = ++courtRequest
  const slot = game.active
  seatsReady.value = false
  try {
    const j = await getJSON('/api/court')
    if (disposed || generation !== courtRequest || slot !== game.active) return
    if ((j.slot && j.slot !== slot) || (j.save_rev != null && j.save_rev < game.activeSave?.rev)) {
      throw new Error('名册版本已变')
    }
    const candidate = adoptCourt(j, targetRole)
    if (!candidate) throw new Error('朝堂暂未就绪')
    listedSlot = slot
    listedRev = j.save_rev ?? game.activeSave?.rev ?? null
    if (listedRev != null) saveRev.value = listedRev
    const old = target.value
    cast.value = j.court
    const next = cast.value.find(c => c.role === candidate.role)
    if (!old || old.role !== next.role || seatIdentity(old) !== seatIdentity(next)) {
      resetConversation(next)
      mentionNotice.value = old?.role === next.role ? '此席在任者已变，原口谕分人保存。请核对姓名后再传旨。' : ''
    } else {
      target.value = next
    }
    seatsReady.value = true
    loadError.value = ''
    return true
  } catch {
    if (!disposed && generation === courtRequest) loadError.value = '百官名册暂未载入，请重试。'
    return false
  }
}
async function loadCourt() {
  loadError.value = ''
  await refreshSummary()
  if (!disposed && game.active) await syncSeat()
}
// 全局互斥：奏对出结果前持锁——路由闸挡移驾，其他写档入口 acquire 失败即拒。
watch(status, (s) => {
  if (s === 'streaming') task.acquire(TASK_OWNER, `与${target.value ? target.value.名号 : '阁臣'}奏对`)
  else task.release(TASK_OWNER)
}, { flush: 'sync' })
function openLinkedPending() {
  openPending()
  // 入口参数只消费一次，留中后再从奏报进入时仍能触发同一条路由。
  const query = { ...route.query }
  if (query.panel === 'pending') delete query.panel
  if (query.from === 'zoubao') delete query.from
  router.replace({ path: route.path, query, hash: route.hash })
}
watch(()=>route.query.panel,v=>{if(v==='pending')openLinkedPending()})
watch(turnOpen, (open, wasOpen) => {
  if (wasOpen && !open) {
    loadCourt()
    loadOfficials()
  }
})
watch(pendCount, count => { if (!count) staged.value = [] })
function resetCourtSlot(previous) {
  if (previous && target.value) {
    storeDraft(seatDraftKey(previous, target.value), status.value === 'streaming' ? lastPrompt.value : draft.value)
  }
  courtRequest++
  courtRefreshPending = false
  seatsReady.value = false
  cancelReply(true)
  resetConversation(null)
  cast.value = []
  listedSlot = ''
  listedRev = null
  mentionNotice.value = ''
  saveRev.value = null
  listRequest++; loadingOfficials.value=false
  chosenFollower.value=null
  officials.value=[]; vacantOffices.value=[]; affairs.value={}
  ofPicked.value=null; officePicked.value=null; deptNotice.value=''
  induction.value=false; showGraduates.value=false; libuOpen.value=false; kejuOpen.value=false
}
watch(draft, value => {
  if (!target.value || !listedSlot || listedSlot !== game.active) return
  storeDraft(seatDraftKey(listedSlot, target.value), value)
}, {flush:'sync'})
watch([() => game.active, () => game.activeSave?.rev], ([slot], [previous]) => {
  // 切档时先停旧流，再读新席位。分开的监听可能在请求发出后才清空名册。
  if (slot !== previous) resetCourtSlot(previous)
  if (slot) syncSeat()
})
watch(() => status.value === 'streaming' || approvalBusy.value, busy => {
  if (!busy && courtRefreshPending) syncSeat()
})
onMounted(()=>{
  loadCourt()
  if(route.query.panel==='pending' || route.query.from==='zoubao')openLinkedPending()
  else if (route.query.panel === 'libu') {
    const slot = game.active
    refreshSummary().then(ok => {
      if (disposed || game.active !== slot) return
      const dept = depts.value.find(item => item.key === 'libu')
      if (!ok || dept.ban) deptNotice.value = dept.banReason || '朝局读取失败，请重新进入吏部。'
      else {
        if (route.query.tab === 'faction') libuTab.value = 'faction'
        deptGo(dept)
      }
    })
  }
})
onBeforeRouteLeave(async(to)=>{
  // 在异步读御案前固定本次点击的忙碌状态，避免回奏恰好结束后迟到的移驾被放行。
  if(status.value==='streaming' || approvalBusy.value || task.busy){
    window.dispatchEvent(new CustomEvent('yzg2:task-blocked',{detail:task.hint || '本场事务尚未结束，请稍候移驾。'}))
    return false
  }
  // Preserve the existing court-retirement gate across the new shared navigation.
  if(to.meta.entry || to.path.startsWith('/chat/'))return true
  if(game.clock['临朝中'] && to.path !== '/court') {
    window.dispatchEvent(new CustomEvent('yzg2:task-blocked',{detail:'朝会尚未退朝，请先批完待奏，再办退朝。'}))
    return false
  }
  const ok=await refreshSummary()
  if(!ok){loadError.value='御案状态暂未更新，请重试后移驾。';return false}
  if(retireBarred.value){openPending();return false}
  return true
})
onUnmounted(()=>{disposed=true;cancelReply(true);task.release(TASK_OWNER)})

</script>

<style scoped>
.dept-instructions{color:#decdaa;font-size:14px;margin:0 0 10px;line-height:1.6}
.induction-list{padding-left:1.5em;margin:0 0 16px}.induction-list b{color:var(--jin)}.induction-list li+li{margin-top:10px}
.graduate-list>div{display:flex;align-items:center;gap:8px;justify-content:space-between;border-top:1px solid #c9a45c40;padding:8px 0}.graduate-list small{color:#ddc08b}
.dept-result .ui-btn{margin:4px 8px}
.tax-note.retirement-note { color: #bda884; }
.pick.salary-tier { min-height:44px }
.pick.salary-tier:disabled { cursor:default; color:var(--ink-dim); border-style:dashed }
.stage{position:relative;height:var(--game-height,100dvh);overflow:hidden;background:var(--xuan);display:flex;flex-direction:column;isolation:isolate;color:var(--ink)}
.scene-layer{position:absolute;inset:0;z-index:-2;background-image:var(--bg);background-position:center;background-size:cover}.scene-layer:after{content:'';position:absolute;inset:0;background:linear-gradient(180deg,#0e0c0959,transparent 28%,transparent 60%,#0e0c09c9)}
.court-toolbar{display:flex;align-items:center;gap:18px;padding:14px 24px;background:linear-gradient(#17120ce8,#17120c66);position:relative;z-index:35;flex-shrink:0}.court-heading{display:flex;flex-direction:column;gap:4px;margin-right:auto;min-width:0}.court-heading>span{color:var(--jin);letter-spacing:.14em;font-size:17px}.court-heading small{font-size:12px;color:#bdad90}.court-tools{display:flex;gap:8px;align-items:center}.court-tools .ui-btn{min-height:38px;font-size:13px;padding:7px 12px}.pending-count{padding:1px 5px;background:#933a2e;color:#f6dba7;border-radius:3px;font-size:11px}.scene-choice select{max-width:125px;height:38px;border:1px solid #b08d4d55;background:#211b12;color:#cfb78f;padding:0 8px;font-size:12px}.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.department-panel{position:absolute;top:calc(var(--court-header-height,76px) + 4px);left:24px;right:24px;z-index:40;padding:18px;background:#211a12f5;border:1px solid #b28b4e80;border-radius:4px;box-shadow:0 16px 40px #0008;max-height:70%;overflow:auto}.department-heading{display:flex;justify-content:space-between;color:var(--jin);align-items:center;margin-bottom:10px}.dept-dock{display:grid;grid-template-columns:repeat(5,1fr);gap:10px}.dept{display:flex;flex-direction:column;align-items:start;gap:7px;padding:12px 14px;background:#3a2d1d;border:1px solid #a1844f55;border-radius:3px;font:inherit;color:var(--jin);text-align:left;cursor:pointer;min-height:62px}.dept:hover:enabled{border-color:var(--jin);background:#493824}.dept:disabled{opacity:.4}.dept span{font-size:16px}.dept small{font-size:12px;color:#c1ae8c}.department-panel :deep(.quick-panel){position:static;display:flex;flex-direction:row;flex-wrap:wrap;margin-top:14px;padding-top:12px;border-top:1px solid #c9a45c33}.department-panel :deep(.qmodal){z-index:250}.departments-enter-active,.departments-leave-active{transition:opacity .2s,transform .2s}.departments-enter-from,.departments-leave-to{opacity:0;transform:translateY(-8px)}
.dept-foreign{border-color:#c9a45c88;background:linear-gradient(110deg,#493522,#2a2117)}
.cast-layer{position:relative;display:flex;justify-content:center;align-items:flex-end;gap:8px;padding:28px 24px 8px;flex:1;min-height:140px;width:100%;max-width:1180px;align-self:center;z-index:2;overflow:hidden}
.cast-slot{height:100%;max-height:500px;min-width:0;flex:1 1 210px;position:relative;background:transparent;border:0;padding:0;cursor:pointer;color:var(--ink);font:inherit}
.seat-figure{position:absolute;inset:0 0 62px;display:flex;justify-content:center;align-items:flex-end;transform:scale(var(--seat-scale,1));transform-origin:center bottom;transition:transform .28s cubic-bezier(.2,.7,.2,1)}
.cast-slot :deep(.portrait){height:100%;width:auto;max-width:100%;min-height:0;aspect-ratio:507/760}
.cast-slot :deep(.portrait.listening){filter:brightness(.86) drop-shadow(0 10px 18px #0006)}
.cast-slot.target .seat-figure{transform:translateY(-6px) scale(calc(var(--seat-scale,1) + .035))}
.cast-slot:hover:enabled .seat-figure{filter:brightness(1.06)}
.seat-label{position:absolute;bottom:0;left:50%;transform:translateX(-50%);padding:6px 8px;text-align:center;width:calc(100% - 8px);max-width:210px;min-height:52px;background:linear-gradient(90deg,transparent,#17120ed9 18%,#17120ed9 82%,transparent);border-top:1px solid #b08d4d60}
.seat-office{display:block;font-size:13px;color:#c8b18a;line-height:1.5}.seat-name{display:block;font-size:15px;color:#e4d4b8;letter-spacing:.06em;line-height:1.5}
.cast-slot.target .seat-label{border-color:#ecc685;background:linear-gradient(90deg,transparent,#633b2cdb 18%,#633b2cdb 82%,transparent)}.cast-slot.target .seat-name{color:#ffe1ab}
.seat-cue{position:absolute;bottom:calc(100% + 3px);left:50%;transform:translateX(-50%);font-size:12px;white-space:nowrap;letter-spacing:.08em;color:#eed29b;text-shadow:0 1px 8px #000;background:#1c160ddb;padding:2px 8px;border-radius:2px}
.cast-slot.speaking .seat-cue{border-left:2px solid #e7bf75}.cast-layer.solo .cast-slot{flex:0 1 360px}
.court-cast-enter-active{transition:opacity .42s ease}.court-cast-enter-from,.court-cast-leave-to{opacity:0}.court-cast-leave-active{transition:opacity .2s ease;position:absolute;width:19%;bottom:8px}.court-cast-move{transition:transform .32s ease}
.dialog-area{position:relative;z-index:25;flex-shrink:0;width:min(100% - 40px,960px);align-self:center;padding:8px 0 12px;background:transparent}.dialog-meta{display:flex;align-items:center;gap:16px;margin-bottom:6px;min-height:22px;font-size:12px}.agent-phase{color:#b5a585;display:flex;align-items:center;gap:7px}.agent-phase i{width:5px;height:5px;background:#a5a47e;border-radius:50%}.agent-phase.streaming{color:var(--jin)}.agent-phase.streaming i{background:#e9be6e;animation:phase 1s infinite alternate}.agent-phase.error{color:#eab09b}.history-toggle{margin-left:auto;padding:2px}.degraded-tip{color:#dfb674}.dialog-area :deep(.duihuakuang){max-height:120px;min-height:75px;overflow-y:auto;padding:12px 18px}.input-bar{display:flex;gap:10px;align-items:center;margin-top:8px;position:relative}.yukou{color:var(--jin);font-size:14px;flex-shrink:0}.input-bar input{flex:1;min-width:0;min-height:44px;background:#0e0c0990;border:1px solid #a68a5359;border-radius:3px;color:var(--ink);font:inherit;font-size:15px;padding:10px 14px}.chips{flex:none;position:relative}.chips>summary{list-style:none;display:flex;align-items:center;justify-content:center;width:44px;height:44px;border:1px solid #a68a5359;border-radius:3px;color:var(--jin);font-size:14px;cursor:pointer}.chips>summary::-webkit-details-marker{display:none}.chips[open]>summary{border-color:var(--jin);background:#c9a45c1f}.chips-pop{position:absolute;bottom:calc(100% + 8px);left:0;z-index:40;display:flex;flex-direction:column;min-width:160px;padding:6px;background:#1a150ff7;border:1px solid #c9a45c65;border-radius:3px;box-shadow:0 10px 26px #00000080}.chips-pop button{font:inherit;font-size:13px;color:#c9b894;border:0;background:transparent;padding:8px;text-align:left;cursor:pointer}.chips-pop button:hover:enabled{color:var(--jin);background:#c9a45c14}.chips-pop button:disabled{opacity:.4}.prior{position:absolute;bottom:100%;left:4vw;right:4vw;max-height:35vh;overflow:auto;background:#1a150ff5;border:1px solid #c9a45c65;padding:14px 20px;font-size:14px;line-height:1.8}.prior b{color:var(--jin);font-weight:400;margin-right:12px}.prior p{margin:6px 0}.special-policy,.court-error{position:absolute;top:calc(var(--court-header-height,76px) + 4px);left:50%;transform:translateX(-50%);z-index:36;background:#632b22;border:1px solid #c59359;padding:10px 16px;color:#f0d3a2;font:inherit;font-size:13px;max-width:90%}.dept-result{background:#242116f5;border-color:#ae935b}
.tax-cur,.tax-note{font-size:13px;line-height:1.8;color:var(--ink-dim)}.tax-grid,.picklist{display:flex;flex-wrap:wrap;gap:8px}.tax-tier,.pick{font:inherit;font-size:14px;background:#312718;border:1px solid #9c804d77;color:#d5bd90;min-height:40px;padding:7px 12px;border-radius:3px;cursor:pointer}.tax-tier.pick,.pick.on{color:#23190b;background:var(--jin)}.tax-tier.cur{border-color:var(--jin)}.da-row,.yz-row{display:flex;align-items:baseline;gap:14px;line-height:1.8;margin:12px 0}.da-k,.yz-k{min-width:3em;color:var(--ink-dim)}@keyframes phase{to{opacity:.3}}
.court-notice{margin:6px 0 0;padding:6px 10px;color:#ecd7ab;background:#242116f5;border:1px solid #c9a45c80;font-size:13px;overflow-wrap:anywhere}
.seat-controls{display:none}
@media(max-width:1000px){
  .court-toolbar{padding:10px 16px;flex-wrap:wrap;gap:10px}
  .court-heading{flex-direction:row;gap:14px;align-items:center;width:100%}
  .court-tools{flex-wrap:wrap}.dept-dock{grid-template-columns:repeat(3,1fr)}
  .cast-layer{gap:0;padding-inline:16px}.seat-office{font-size:12px}.seat-name{font-size:14px}.seat-label{padding-inline:4px}
}
@media(max-width:600px){
  .court-toolbar{padding:8px 12px;gap:6px}.court-heading>span{font-size:14px}.court-heading small{font-size:12px}
  .court-tools{gap:6px}.court-tools .ui-btn{min-height:44px;padding:6px 8px;font-size:13px}
  .scene-choice select{max-width:90px;height:44px}.court-tools .subtle{display:none}
  .cast-layer{gap:12px;padding:18px calc(50% - 100px) 4px;min-height:180px;justify-content:flex-start;overflow-x:auto;overflow-y:hidden;scroll-snap-type:x mandatory;scrollbar-width:none}
  .cast-layer::-webkit-scrollbar{display:none}
  .cast-slot{height:100%;flex:0 0 200px;max-width:200px;max-height:440px;scroll-snap-align:center}
  .seat-figure{inset:0 0 66px}.cast-slot .seat-label{width:100%;padding:5px 2px}
  .seat-office{font-size:13px;line-height:1.45}.seat-name{font-size:16px}
  .seat-controls{display:flex;align-items:center;justify-content:space-between;gap:4px;flex:none;padding:0 12px;background:#17120f85;font-size:12px;color:#c9b797}
  .seat-controls button{border:0;background:transparent;color:#dec79c;font:inherit;font-size:13px;min-height:44px;min-width:64px;cursor:pointer}
  .seat-controls button:disabled{opacity:.4}
  .dialog-area{width:calc(100% - 24px);padding:6px 0 8px}.dialog-meta{gap:8px;font-size:12px}
  .dialog-area :deep(.duihuakuang){max-height:105px;min-height:68px;padding:10px 12px}
  .input-bar{gap:8px}.input-bar input{font-size:16px;padding:10px}.input-bar .ui-btn{padding:10px 12px}.yukou{display:none}
  .department-panel{left:12px;right:12px;padding:14px}.dept-dock{grid-template-columns:repeat(2,1fr)}.department-panel :deep(.qbtn){font-size:13px;min-width:0}
  .cast-layer.solo{justify-content:center;padding-inline:12px}.cast-layer.solo .cast-slot{max-width:260px;flex-basis:260px}
  .court-cast-leave-active{width:200px}
}
@media(max-width:600px) and (max-height:740px){
  .stage{overflow-y:auto}.cast-layer{flex:none;height:230px;min-height:230px}.dialog-area :deep(.duihuakuang){max-height:85px;min-height:60px}
}
@media(max-height:700px) and (min-width:601px){
  .court-toolbar{padding-block:8px}.court-heading{width:auto}.seat-figure{bottom:52px}.seat-label{padding-block:3px}
  .dialog-area{padding-top:6px;padding-bottom:8px}.dialog-area :deep(.duihuakuang){max-height:80px;min-height:60px}.dialog-meta{margin-bottom:2px}
}
@media(prefers-reduced-motion:reduce){.seat-figure,.court-cast-enter-active,.court-cast-leave-active,.court-cast-move{transition:none}.agent-phase i{animation:none}}
</style>
