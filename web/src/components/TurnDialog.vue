<template>
 <GameDialog :model-value="modelValue" title="月度结算" :busy="busy" @update:model-value="$emit('update:modelValue',$event)">
  <p class="muted">先阅下月收支与要事，确认后推进一月。预览中的随机事件以正式结算为准。</p>
  <p v-if="loading" role="status">正在核算国事…</p>
  <p v-if="settlementNote" class="turn-success" role="status">{{ settlementNote }}</p>
  <div v-if="error" class="feedback-error" role="alert">{{ error }}<button class="text-button" :disabled="busy" @click="preview">重新读取</button></div>
  <div v-if="pendingAudiences.length && !committed" class="audience-recovery">
   <p>{{ pendingAudiences.map(item => item.name || item.role).join('、') }}的召对尚未办结。先办结并重新核算，再推进一月。</p>
   <button class="ui-btn" :disabled="busy || loading" @click="finishPendingAudiences">{{ busy ? '正在办结…' : '办结未完召对' }}</button>
  </div>
  <template v-if="result">
   <p class="turn-date">{{ result.report?.year }}年 · {{ Number(result.report?.month ?? 0) + 1 }}月 <small>{{ committed ? '已入新月' : '结算预览' }}</small></p>
   <dl class="turn-ledger"><div><dt>国库</dt><dd>{{ money(result.report?.money) }}</dd></div><div><dt>岁入</dt><dd>{{ money(result.report?.['岁入']) }}</dd></div><div><dt>岁出</dt><dd>{{ money(result.report?.['岁出']) }}</dd></div></dl>
   <details class="turn-details"><summary>查看本月要事</summary><div v-for="s in (result.steps || []).filter(s=>s.说明?.length)" :key="s.步骤"><strong>{{ s.步骤 }}</strong><p v-for="t in s.说明" :key="t">{{ t }}</p></div></details>
  </template>
  <p v-if="game.pending && !committed" class="feedback-error">御案尚有 {{ game.pending }} 份拟办，先批阅再推进。</p>
  <p v-if="committed" class="turn-success" role="status">月度事务已结算，进度已保存。</p>
  <template #footer>
   <button v-if="!committed" class="ui-btn" :disabled="busy" @click="$emit('update:modelValue',false)">暂不推进</button>
   <button v-if="!committed" class="ui-btn primary" :disabled="busy || loading || !result || !!error || !!game.pending || !!pendingAudiences.length" @click="advance">{{ busy ? '正在结算…' : '确认推进一月' }}</button>
   <button v-else class="ui-btn primary" @click="$emit('update:modelValue',false)">继续御政</button>
  </template>
 </GameDialog>
</template>
<script setup>
import { ref, watch, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { getJSON, postJSON, stageSettle } from '../api'
import { useGameSession } from '../game-session'
import { useChatStore, useTaskStore } from '../stores.js'
import GameDialog from './GameDialog.vue'
const props = defineProps({ modelValue: Boolean })
defineEmits(['update:modelValue'])
const game = useGameSession(), task = useTaskStore(), chat = useChatStore()
const result = ref(null), loading = ref(false), busy = ref(false)
const error = ref(''), committed = ref(false), settlementNote = ref(''), pendingAudiences = ref([])
const removeGuard = useRouter().beforeEach(() => busy.value ? false : undefined)
onBeforeUnmount(() => { removeGuard(); version++ })
let version = 0, previewSlot = '', previewRev = null
const money = n => n == null ? '—' : Number(n).toLocaleString('zh-CN') + ' 两'

async function preview() {
 const current = ++version
 loading.value = true
 error.value = ''
 result.value = null
 previewRev = null
 try {
  if (!(await game.refresh())) throw new Error('御案资料尚未更新，请稍后重试。')
  if (current !== version) return
  const slot = game.active
  let snapshot = await getJSON('/api/turn/preview')
  if (current !== version) return
  if (!snapshot.ok) throw new Error(snapshot.error || snapshot.reason || '结算预览未就绪')
  previewSlot = snapshot.slot ?? slot
  if (previewSlot !== slot) throw new Error('存档已切换，请重新读取结算预览。')
  pendingAudiences.value = snapshot.audiences || []
  if (chat.audience?.slot === slot && pendingAudiences.value.some(item => item.ticket === chat.audience.ticket)) {
   busy.value = true
   const settled = await task.withTask('turn', '召对结算', () => chat.settleAudience(slot))
   if (!settled.ok) throw new Error(settled.reason || '召对尚未办结，回执已保留，请重试。')
   settlementNote.value = settled.result?.['月结']
    ? '本场召对已办结，御历已入新月。下方为再推进一月的预览。'
    : '本场召对已办结，已用一时段。下方预览按更新后的御历核算。'
   if (!(await game.refresh())) throw new Error('召对已办结，御案资料待刷新，请重新读取。')
   if (game.active !== slot) throw new Error('存档已切换，请重新读取结算预览。')
   snapshot = await getJSON('/api/turn/preview')
   if (current !== version) return
   if (!snapshot.ok) throw new Error(snapshot.error || snapshot.reason || '结算预览未就绪')
   if (snapshot.slot !== slot) throw new Error('存档已切换，请重新读取结算预览。')
  }
  previewSlot = snapshot.slot ?? slot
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
 if (busy.value || loading.value) return
 busy.value = true
 error.value = ''
 try {
  await task.withTask('turn', '办结未完召对', async () => {
   const saves = await getJSON('/api/save/slots')
   if (saves.active !== previewSlot) throw new Error('存档已切换，回执已保留，请重新读取。')
   for (const receipt of [...pendingAudiences.value]) {
    const settled = receipt.ticket === chat.audience?.ticket
     ? await chat.settleAudience(previewSlot)
     : await stageSettle(receipt)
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
 if (busy.value || committed.value || game.pending || pendingAudiences.value.length
     || !result.value || error.value || previewRev == null) return
 busy.value = true
 error.value = ''
 try {
  const [pending, saves] = await Promise.all([getJSON('/api/actions/pending'), getJSON('/api/save/slots')])
  if (pending.pending || pending.queue) throw new Error('御案新收到拟办，请先批阅。')
  const current = saves.slots?.find(item => item.slot === saves.active)
  if (saves.active !== previewSlot || current?.rev !== previewRev) throw new Error('王朝进度已更新，请重新读取结算预览。')
  const committedMonth = await task.withTask('turn', '月度结算', () => postJSON('/api/turn/advance', {
   expect_slot: previewSlot, expect_rev: previewRev,
  }))
  if (!committedMonth.ok) {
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
 if (open) { committed.value = false; settlementNote.value = ''; preview() }
 else { version++; loading.value = false }
})
</script>
<style scoped>
.muted{color:var(--ink-dim);font-size:14px;margin-top:0}.turn-date{font-size:24px;color:var(--jin)}.turn-date small{font-size:12px;margin-left:12px;color:var(--ink-dim)}.turn-ledger{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;padding:20px 0;border-block:1px solid #c9a45c35}.turn-ledger dt{font-size:12px;color:var(--ink-dim)}.turn-ledger dd{margin:5px 0 0;font-size:16px}.turn-details{font-size:14px}.turn-details summary{cursor:pointer;padding:8px 0;color:var(--jin)}.turn-details>div{border-bottom:1px solid #c9a45c20;padding:10px 0}.turn-details p{margin:4px 0;color:#baad95}.turn-success{color:#c4cf9d}.feedback-error{color:#efb4a2;font-size:14px}@media(max-width:540px){.turn-ledger{grid-template-columns:1fr}.turn-ledger div{display:flex;justify-content:space-between;align-items:center}.turn-ledger dd{margin:0}}
</style>
