<template>
  <GameDialog :model-value="modelValue" title="御案 · 待批奏折" :busy="saving" @update:model-value="close">
    <div ref="reviewBody" tabindex="-1">
      <p v-if="switched" role="alert">{{ saving ? '存档已切换，正在等待原档批阅回执。' : '存档已切换，请关闭御案后重新进入。' }}</p>
      <p v-if="notice && !switched" class="pending-notice" role="status">{{ notice }}</p>
      <p v-if="loading && !switched" role="status">正在取来奏折…</p>
      <p v-else-if="error && !switched" role="alert">
        {{ error }} <button class="text-button" @click="load">重新读取</button>
      </p>
      <!-- 切档时隐藏旧卡，正在提交的卡片须等到发出 busy=false 后再卸载。 -->
      <div v-else-if="batch?.cards.length && (!switched || saving)" v-show="!switched">
        <p class="pending-intro">
          <strong v-if="origin === 'retire'">奏折未批完，暂不能退朝。</strong>
          <strong v-if="origin === 'turn'">奏折未批完，暂不能推进一月。</strong>
          准奏或驳回后办结。留中可稍后从「待批奏折」继续批阅。
        </p>
        <p v-if="batch.queue">另有 {{ batch.queue }} 份待批，办完本折后依次呈上。</p>
        <div class="pending-cards">
          <Memorial v-for="(card,index) in batch.cards" :key="card._approval_id || index"
            :card="card" :title="card.rationale || '阁臣拟办'" :rev="batch.rev" :locked="saving || task.busy"
            @busy="saving=$event" @settled="settled(card, $event)" @hold="close" />
        </div>
      </div>
      <p v-else-if="game.pending && !switched" role="status">御案新收到拟办。<button class="text-button" @click="load">读取新折</button></p>
      <p v-else-if="batch && !switched" class="pending-empty" role="status">御案暂无待批奏折。</p>
    </div>
    <template v-if="origin && cleared" #footer>
      <button ref="resumeButton" class="ui-btn primary" :disabled="task.busy" @click="resume">
        {{ origin === 'turn' ? '返回月度结算' : game.clock['临朝中'] ? '继续退朝' : '返回宫城' }}
      </button>
    </template>
  </GameDialog>
</template>

<script setup>
import { ref, computed, watch, onBeforeUnmount } from 'vue'
import { useGameSession } from '../game-session'
import { useTaskStore } from '../stores.js'
import GameDialog from './GameDialog.vue'
import Memorial from './Memorial.vue'

const props = defineProps({ modelValue: Boolean, origin: String })
const emit = defineEmits(['update:modelValue', 'settled', 'busy', 'resume'])
const game = useGameSession(), task = useTaskStore()
const batch = ref(null), loading = ref(false), saving = ref(false), error = ref(''), notice = ref('')
const reviewBody = ref(null), resumeButton = ref(null), switched = ref(false)
const cleared = computed(() => !!batch.value && !switched.value && !batch.value.cards.length
  && !game.pending && !error.value && !saving.value && !loading.value)
let generation = 0, slot

async function load() {
  const request = ++generation
  loading.value = true
  error.value = ''
  batch.value = null
  try {
    const fresh = await game.readPending(slot)
    if (request !== generation) return
    slot = fresh.slot
    batch.value = fresh
  } catch (failure) {
    if (request === generation) error.value = failure.message
  } finally {
    if (request === generation) loading.value = false
  }
}
function settled(card, event) {
  if (switched.value) return
  if (event.op !== 'retry') {
    game.reviewedId = card._approval_id || ''
    const subject = event.actionName ? '上一折「' + event.actionName + '」' : '上一折'
    notice.value = subject + (event.op === 'approve' ? '已准奏，进度已保存。' : '已驳回。') + (event.resp?.warning || '')
    emit('settled', event)
  }
  load()
}
function close() {
  if (!saving.value) emit('update:modelValue', false)
}
function resume() {
  if (!cleared.value || task.busy) return
  close()
  emit('resume')
}
watch(saving, value => {
  emit('busy', value)
  // 准驳按钮即将禁用并卸载，焦点留在面板内，避免 Tab 或 Esc 落到背景。
  if (value) reviewBody.value?.focus({ preventScroll: true })
}, { flush: 'sync' })
watch([loading, switched, saving], ([reading, changed, submitting]) => {
  if (!props.modelValue) return
  const button = resumeButton.value
  if (!reading && !changed && cleared.value && button && !button.disabled) button.focus()
  else if (!submitting) {
    const body = reviewBody.value
    // 仅余「关闭」时由对话框本身承接 Tab 和 Shift+Tab 循环。
    const target = (reading || changed || cleared.value) && body?.closest?.('[role="dialog"]')
    if (target) target.focus()
    else body?.focus()
  }
}, { flush: 'post' })
watch(() => game.active, active => {
  if (props.modelValue && slot && active !== slot) switched.value = true
}, { flush: 'sync' })
watch(() => props.modelValue, open => {
  if (!open) { generation++; return }
  slot = game.active
  switched.value = false
  notice.value = ''
  load()
}, { immediate: true })
onBeforeUnmount(() => { generation++ })
</script>

<style scoped>
.pending-intro{margin-top:0;color:var(--ink-dim);font-size:14px}
.pending-intro strong,.pending-empty{color:var(--jin)}
.pending-notice{color:#c4cf9d}
.pending-cards{display:flex;flex-direction:column;align-items:center;gap:24px;padding:10px}
.pending-cards :deep(.memorial){width:100%}
.pending-empty{padding:28px 0;text-align:center}
</style>
