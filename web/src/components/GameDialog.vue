<template>
  <Teleport to="body">
    <Transition name="panel-reveal">
      <div v-if="modelValue" class="game-modal" @click.self="close">
        <section ref="dialog" class="game-dialog" role="dialog" aria-modal="true" :aria-label="title" tabindex="-1" @keydown="keys">
          <header><h2>{{ title }}</h2><button class="ui-btn subtle" :disabled="busy" aria-label="关闭面板" @click="close">关闭 ×</button></header>
          <div class="game-dialog-body"><slot /></div>
          <footer v-if="$slots.footer"><slot name="footer" /></footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>
<script setup>
import { ref, watch, nextTick, onBeforeUnmount } from 'vue'
const props = defineProps({ modelValue: Boolean, title: String, busy: Boolean })
const emit = defineEmits(['update:modelValue'])
const dialog = ref(null)
let previous
function close() { if (!props.busy) emit('update:modelValue', false) }
function keys(e) {
  if (e.key === 'Escape') { e.stopPropagation(); close() }
  if (e.key !== 'Tab') return
  const all = [...dialog.value.querySelectorAll('button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), summary, [tabindex="0"]')].filter(el => el.getClientRects().length)
  const first = all[0], last = all.at(-1)
  if (!first) { e.preventDefault(); dialog.value.focus(); return }
  if (e.shiftKey && [first, dialog.value].includes(document.activeElement)) { e.preventDefault(); last.focus() }
  if (!e.shiftKey && [last, dialog.value].includes(document.activeElement)) { e.preventDefault(); first.focus() }
}
watch(() => props.modelValue, async open => {
  if (open) { previous = document.activeElement; await nextTick(); dialog.value?.focus() }
  else if (previous?.isConnected) previous.focus()
}, { immediate: true })
onBeforeUnmount(() => { if (props.modelValue && previous?.isConnected) previous.focus() })
</script>
<style>
.game-modal { position: fixed; inset: 0; z-index: 300; padding: 20px; background: #080603b8; backdrop-filter: blur(6px); display: grid; place-items: center; }
.game-dialog { width: min(620px,100%); max-height: calc(100dvh - 40px); display: flex; flex-direction: column; color: var(--ink); background: linear-gradient(135deg,#30271c,#17140f); border: 1px solid #80643a; box-shadow: 0 28px 100px #0009; border-radius: 8px; outline: none; }
.game-dialog>header { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 16px 22px; border-bottom: 1px solid #c9a45c30; }
.game-dialog h2 { margin:0; color:var(--jin); font-size: 20px; font-weight: 500; letter-spacing: .12em; }
.game-dialog-body { padding: 24px; overflow-y: auto; line-height: 1.85; }
.game-dialog>footer { padding: 16px 24px; border-top: 1px solid #c9a45c30; display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 12px; }
.panel-reveal-enter-active,.panel-reveal-leave-active { transition: opacity .24s ease; }
.panel-reveal-enter-active .game-dialog { transition: transform .28s ease; }
.panel-reveal-enter-from,.panel-reveal-leave-to { opacity: 0; }
.panel-reveal-enter-from .game-dialog { transform: translateY(12px); }
@media(max-width:540px){ .game-modal{padding:12px}.game-dialog{max-height:calc(100dvh - 24px)}.game-dialog-body{padding:18px}.game-dialog>header{padding:12px 16px} }
</style>
