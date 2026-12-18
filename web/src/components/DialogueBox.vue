<template>
  <section class="dlg-wrap" :class="{ 'is-speaking': typing, 'is-idle': !text && !typing }" :aria-label="`${label || '御前'}奏对`" :aria-busy="typing">
    <div class="name-flag" :class="{ emperor }">
      <span class="flag-name">{{ label || '御前' }}</span>
      <span v-if="title && !emperor" class="flag-title">{{ title }}</span>
      <span v-if="!text && !typing" class="flag-state">候旨</span>
      <span v-if="guardNote" class="flag-seal" :title="guardNote" :aria-label="guardNote">核</span>
      <button class="skin-flip" type="button" :class="{ on: skin === 'orig' }"
              :aria-pressed="skin === 'orig'" :aria-label="skin === 'orig' ? '切换为重绘对话框' : '切换为原版对话框'"
              @click="flip">{{ skin === 'orig' ? '原版' : '重绘' }}</button>
    </div>
    <div v-if="text || typing" ref="scrollBox" class="duihuakuang" tabindex="0" :aria-label="`${label || '御前'}的回复`" @scroll="trackScroll">
      <p class="text">{{ text }}<span v-if="typing" class="cursor" aria-hidden="true">▌</span><span v-if="!text" class="hint">正在备奏，请稍候……</span></p>
    </div>
    <button v-if="!atBottom && text" class="latest" type="button" @click="scrollLatest">查看最新回复 ↓</button>
  </section>
</template>

<script setup>
import { ref, onMounted, nextTick, watch } from 'vue'
import { uiSkin, toggleUiSkin } from '../api'

const props = defineProps({
  label: { type: String, default: '' },
  title: { type: String, default: '' },
  text: { type: String, default: '' },
  typing: { type: Boolean, default: false },
  guardNote: { type: String, default: '' },
  emperor: { type: Boolean, default: false },
})
const skin = ref(uiSkin())
const scrollBox = ref(null)
const atBottom = ref(true)
function flip() { skin.value = toggleUiSkin() }
function trackScroll() {
  const box = scrollBox.value
  if (box) atBottom.value = box.scrollHeight - box.clientHeight - box.scrollTop < 28
}
function scrollLatest() {
  const box = scrollBox.value
  if (box) box.scrollTop = box.scrollHeight
  atBottom.value = true
}
watch(() => props.text, async (text, previous) => {
  const follow = atBottom.value || !previous
  await nextTick()
  if (follow) scrollLatest()
})
onMounted(() => { skin.value = uiSkin(); scrollLatest() })
</script>

<style scoped>
.dlg-wrap { position: relative; min-width: 0; }
.name-flag { position: relative; display: flex; align-items: center; flex-wrap: wrap; gap: 6px 12px; padding: 0 12px; min-height: 40px; background: linear-gradient(90deg, rgba(112,39,31,.94), rgba(44,29,20,.88) 65%); border: 1px solid rgba(201,164,92,.55); border-bottom: 0; border-radius: 3px 3px 0 0; color: #fff0d3; }
.name-flag::before { content: ''; width: 4px; height: 16px; background: #cfab66; flex: none; opacity: .65; transition: opacity .2s; }
.is-speaking .name-flag::before { opacity: 1; box-shadow: 0 0 8px #dcb87c66; }
.name-flag.emperor { background: linear-gradient(90deg, #6b5a2b, #4a3d1c); }
.flag-name { font-size: 16px; font-weight: 700; letter-spacing: .08em; overflow-wrap: anywhere; }
.flag-title { font-size: 14px; color: #f0dcb5; }
.flag-state { font-size: 13px; color: #d8c9ad; margin-left: auto; }
.is-idle .name-flag { border-bottom: 1px solid rgba(201,164,92,.55); border-radius: 3px; background: rgba(27,22,16,.88); }
.is-idle .skin-flip { margin-left: 0; }
.flag-seal { font-size: 14px; color: #ffe0b1; border: 1px solid #e2b16e; border-radius: 2px; padding: 0 4px; line-height: 1.4; }
.duihuakuang { min-height: 68px; max-height: min(23dvh, 240px); overflow-y: auto; overscroll-behavior: contain; padding: 12px 18px; background: linear-gradient(180deg, rgba(28,23,17,.94), rgba(24,19,14,.96)); border: 1px solid rgba(201,164,92,.55); border-radius: 0 0 3px 3px; scrollbar-gutter: stable; }
.skin-flip { flex: none; margin-left: auto; min-width: 44px; min-height: 44px; padding: 6px 8px; font: inherit; font-size: 14px; color: #f0dcb5; border: 0; border-left: 1px solid rgba(233,200,136,.3); background: transparent; cursor: pointer; transition: background .18s ease; }
.skin-flip:hover, .skin-flip.on { background: rgba(201,164,92,.18); color: #fff0d3; }
.skin-flip:focus-visible, .duihuakuang:focus-visible, .latest:focus-visible { outline: 2px solid #efd18b; outline-offset: 3px; }
.text { font-size: 16px; line-height: 1.7; letter-spacing: .02em; color: var(--ink, #eee2cd); white-space: pre-wrap; overflow-wrap: anywhere; margin: 0; }
.cursor { color: var(--jin, #c9a45c); animation: blink .8s steps(1) infinite; }
@keyframes blink { 50% { opacity: 0; } }
.hint { color: #cebd9e; }
.latest { min-height: 44px; display: block; margin: 4px 0 0 auto; font: inherit; font-size: 14px; color: #efcf8b; border: 1px solid rgba(201,164,92,.5); background: #241c14; padding: 6px 12px; cursor: pointer; }
@media (max-width: 600px) {
  .name-flag { padding: 0 8px; gap: 6px 8px; }
  .duihuakuang { padding: 12px; max-height: 25dvh; }
  .flag-title { flex: 1; }
}
@media (prefers-reduced-motion: reduce) {
  .cursor { animation: none; }
  .skin-flip { transition: none; }
}
</style>
