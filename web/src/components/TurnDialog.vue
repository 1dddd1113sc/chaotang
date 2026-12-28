<template>
 <GameDialog :model-value="modelValue && !reviewing" title="月度结算" :busy="busy" @update:model-value="$emit('update:modelValue',$event)">
  <p class="muted">先阅下月收支与要事，确认后推进一月。预览中的随机事件以正式结算为准。</p>
  <p v-if="loading" role="status">正在核算国事…</p>
  <p v-if="settlementNote" class="turn-success" role="status">{{ settlementNote }}</p>
  <div v-if="switched" class="feedback-error" role="alert">存档已切换，请关闭月度结算后重新进入。</div>
  <div v-else-if="error" class="feedback-error" role="alert">{{ error }}<button class="text-button" :disabled="busy" @click="preview">重新读取</button></div>
  <div v-if="game.pending && !committed && !switched" class="pending-recovery">
   <span>御案尚有 {{ game.pending }} 份拟办，先批阅再推进。</span>
   <button class="ui-btn" :disabled="busy || loading || task.busy" @click="reviewing=true">前往批阅</button>
  </div>
  <div v-if="pendingAudiences.length && !committed" class="audience-recovery">
   <p>{{ pendingAudiences.map(item => item.name || item.role).join('、') }}的召对尚未办结。先办结并重新核算，再推进一月。</p>
   <button class="ui-btn" :disabled="busy || loading" @click="finishPendingAudiences">{{ busy ? '正在办结…' : '办结未完召对' }}</button>
  </div>
  <template v-if="result">
   <p class="turn-date">{{ result.report?.year }}年 · {{ Number(result.report?.month ?? 0) + 1 }}月 <small>{{ committed ? '已入新月' : '结算预览' }}</small></p>
   <dl class="turn-ledger"><div><dt>国库</dt><dd>{{ money(result.report?.money) }}</dd></div><div><dt>岁入</dt><dd>{{ money(result.report?.['岁入']) }}</dd></div><div><dt>岁出</dt><dd>{{ money(result.report?.['岁出']) }}</dd></div></dl>
   <TreasuryStatement :statement="result.report?.statement" :preview="!committed" />
   <section v-for="group in groups" :key="group.title" class="month-group">
    <h3>{{ group.title }}</h3>
    <p v-if="!group.rows.length" class="muted">暂无事项</p>
    <p v-for="(row,index) in group.rows" :key="index">
     <b v-if="row.random" class="trial">随机试算 · </b>{{ row.text }}
     <button v-if="row.city != null" class="text-button locate-city" :disabled="busy || task.busy" @click="locateCity(row.city)">查看城号 {{ row.city }}</button>
    </p>
   </section>
   <details class="turn-details"><summary>查看本月要事 · 完整明细</summary>
    <div v-for="step in result.steps" :key="step.步骤">
     <strong>{{ step.步骤 }}</strong><b v-if="!committed && step.random" class="trial"> · 随机试算</b>
     <p v-for="(line,index) in step.说明" :key="index">{{ line }}</p>
     <p v-for="(field,index) in step.变更" :key="'field'+index">{{ field.字段 }}　{{ field.前 }} → {{ field.后 }}</p>
    </div>
   </details>
  </template>
  <p v-if="committed" class="turn-success" role="status">月度事务已结算，进度已保存。</p>
  <template #footer>
   <button v-if="!committed" class="ui-btn" :disabled="busy" @click="$emit('update:modelValue',false)">暂不推进</button>
   <button v-if="!committed" class="ui-btn primary" :disabled="busy || loading || !result || !!error || !!game.pending || !!pendingAudiences.length" @click="advance">{{ busy ? '正在结算…' : '确认推进一月' }}</button>
   <button v-else class="ui-btn primary" @click="$emit('update:modelValue',false)">继续御政</button>
  </template>
 </GameDialog>
 <PendingDialog v-model="reviewing" origin="turn" @busy="busy=$event" />
</template>
<script setup>
import { computed, nextTick, ref, watch, onBeforeUnmount } from 'vue'
import { cityQuery, monthGroups, focusCity } from '../inspection'
import { useRouter } from 'vue-router'
import { getJSON, postJSON, stageSettle } from '../api'
import { useGameSession } from '../game-session'
import { useChatStore, useTaskStore } from '../stores.js'
import GameDialog from './GameDialog.vue'
import PendingDialog from './PendingDialog.vue'
import TreasuryStatement from './TreasuryStatement.vue'
const props = defineProps({ modelValue: Boolean })
const emit = defineEmits(['update:modelValue'])
const game = useGameSession(), task = useTaskStore(), chat = useChatStore()
const result = ref(null), loading = ref(false), busy = ref(false), reviewing = ref(false)
const switched = ref(false)
const error = ref(''), committed = ref(false), settlementNote = ref(''), pendingAudiences = ref([])
const groups = computed(() => result.value ? monthGroups(result.value, !committed.value) : [])
const router = useRouter()
const removeGuard = router.beforeEach(() => busy.value ? false : undefined)
function locateCity(id) {
 if (busy.value || task.busy || switched.value || !result.value) return
 const route = router.currentRoute?.value
 emit('update:modelValue', false)
 if (route?.path === '/map' && route.query.city === String(id) && route.query.slot === game.active) {
  nextTick(() => focusCity(id))
  return
 }
 router.push({ path: '/map', query: cityQuery(id, route?.query.sort, game.active) })
}
onBeforeUnmount(() => { removeGuard(); version++ })
let version = 0, previewSlot = '', previewRev = null
const money = n => n == null ? '—' : Number(n).toLocaleString('zh-CN') + ' 两'

// 从打开月度结算到批阅返回，始终沿用入口存档。即使切回原档也须重新打开。
function sameSlot(slot) {
 if (switched.value) return false
 if (!previewSlot || slot === previewSlot) return true
 switched.value = true
 previewRev = null
 result.value = null
 committed.value = false
 pendingAudiences.value = []
 settlementNote.value = ''
 return false
}
watch(() => game.active, slot => {
 if (props.modelValue) sameSlot(slot)
}, { flush: 'sync' })

async function preview() {
 if (switched.value) return
 const current = ++version
 loading.value = true
 error.value = ''
 result.value = null
 previewRev = null
 try {
  if (!(await game.refresh())) throw new Error('御案资料尚未更新，请稍后重试。')
  if (current !== version || !sameSlot(game.active)) return
  const slot = game.active
  previewSlot = slot
  let snapshot = await getJSON('/api/turn/preview')
  if (current !== version || !sameSlot(snapshot.slot ?? slot)) return
  if (!snapshot.ok) throw new Error(snapshot.error || snapshot.reason || '结算预览未就绪')
  pendingAudiences.value = snapshot.audiences || []
  if (chat.audience?.slot === slot && pendingAudiences.value.some(item => item.ticket === chat.audience.ticket)) {
   busy.value = true
   const settled = await task.withTask('turn', '召对结算', () => chat.settleAudience(slot))
   if (current !== version || switched.value) return
   if (!settled.ok) throw new Error(settled.reason || '召对尚未办结，回执已保留，请重试。')
   settlementNote.value = settled.result?.['月结']
    ? '本场召对已办结，御历已入新月。下方为再推进一月的预览。'
    : '本场召对已办结，已用一时段。下方预览按更新后的御历核算。'
   if (!(await game.refresh())) throw new Error('召对已办结，御案资料待刷新，请重新读取。')
   if (current !== version || !sameSlot(game.active)) return
   snapshot = await getJSON('/api/turn/preview')
   if (current !== version || !sameSlot(snapshot.slot ?? slot)) return
   if (!snapshot.ok) throw new Error(snapshot.error || snapshot.reason || '结算预览未就绪')
   if (snapshot.slot !== slot) throw new Error('存档已切换，请重新读取结算预览。')
  }
  previewRev = snapshot.rev ?? game.activeSave?.rev
  pendingAudiences.value = snapshot.audiences || []
  result.value = snapshot
 } catch (failure) {
  if (current === version) error.value = failure.message
 } finally {
  if (current === version) { loading.value = false; busy.value = false }
 }
}

async function finishPendingAudiences() {
 if (busy.value || loading.value || switched.value) return
 busy.value = true
 error.value = ''
 try {
  await task.withTask('turn', '办结未完召对', async () => {
   const saves = await getJSON('/api/save/slots')
   if (!sameSlot(saves.active)) return
   for (const receipt of [...pendingAudiences.value]) {
    const settled = receipt.ticket === chat.audience?.ticket
     ? await chat.settleAudience(previewSlot)
     : await stageSettle(receipt)
    if (switched.value) return
    if (!settled.ok || !settled.result?.settled) {
     throw new Error(settled.reason || '召对尚未办结，回执已保留，请重试。')
    }
    pendingAudiences.value = pendingAudiences.value.filter(item => item.ticket !== receipt.ticket)
    settlementNote.value = '召对已依次办结，耗时与人物近况已保存。请按新的御历核对结算预览。'
   }
  })
 } catch (failure) {
  error.value = failure.message
  return
 } finally { busy.value = false }
 await preview()
}

async function advance() {
 if (busy.value || switched.value || reviewing.value || committed.value || game.pending || pendingAudiences.value.length
     || !result.value || error.value || previewRev == null) return
 busy.value = true
 error.value = ''
 try {
  const [pending, saves] = await Promise.all([getJSON('/api/actions/pending'), getJSON('/api/save/slots')])
  if (!sameSlot(saves.active)) return
  if (pending.pending || pending.queue) {
   await game.refresh({ force: true })
   throw new Error('御案新收到拟办，请先批阅。')
  }
  const current = saves.slots?.find(item => item.slot === saves.active)
  if (current?.rev !== previewRev) throw new Error('王朝进度已更新，请重新读取结算预览。')
  const committedMonth = await task.withTask('turn', '月度结算', () => postJSON('/api/turn/advance', {
   expect_slot: previewSlot, expect_rev: previewRev,
  }))
  if (switched.value) return
  if (!committedMonth.ok) {
   if (committedMonth.status === 409) await game.refresh({ force: true })
   if (switched.value) return
   if (committedMonth.audiences) pendingAudiences.value = committedMonth.audiences
   throw new Error(committedMonth.reason || committedMonth.error || '结算未完成')
  }
  result.value = committedMonth
  committed.value = true
  await game.refresh()
 } catch (failure) { error.value = failure.message }
 finally { busy.value = false }
}
watch(() => props.modelValue, open => {
 if (open) {
  previewSlot = game.active
  switched.value = false
  pendingAudiences.value = []
  committed.value = false
  settlementNote.value = ''
  preview()
 }
 else { version++; loading.value = false; reviewing.value = false }
})
watch(reviewing, open => {
 // 留中、关闭和批完返回都要重读预览。朱批可能已使旧预览失效，甚至跨月。
 if (open) { result.value = null; previewRev = null }
 else if (props.modelValue) preview()
})
</script>
<style scoped>
.month-group{border-bottom:1px solid #c9a45c35;font-size:14px;padding:.6rem 0}
.month-group h3{color:var(--jin);font-size:1rem;font-weight:500;margin:0}
.month-group p{margin:.2rem 0;overflow-wrap:anywhere}
.trial{color:#e8bc77;font-weight:500}.locate-city{min-height:44px;padding-inline:.7rem}
.pending-recovery{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px;margin:12px 0;padding:12px;color:var(--jin);border-left:2px solid #c9a45c99;background:#c9a45c12}
.muted{color:var(--ink-dim);font-size:14px;margin-top:0}.turn-date{font-size:24px;color:var(--jin)}.turn-date small{font-size:12px;margin-left:12px;color:var(--ink-dim)}.turn-ledger{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;padding:20px 0;border-block:1px solid #c9a45c35}.turn-ledger dt{font-size:12px;color:var(--ink-dim)}.turn-ledger dd{margin:5px 0 0;font-size:16px}.turn-details{font-size:14px}.turn-details summary{cursor:pointer;padding:8px 0;color:var(--jin)}.turn-details>div{border-bottom:1px solid #c9a45c20;padding:10px 0}.turn-details p{margin:4px 0;color:#baad95}.turn-success{color:#c4cf9d}.feedback-error{color:#efb4a2;font-size:14px}@media(max-width:540px){.turn-ledger{grid-template-columns:1fr}.turn-ledger div{display:flex;justify-content:space-between;align-items:center}.turn-ledger dd{margin:0}}
</style>
