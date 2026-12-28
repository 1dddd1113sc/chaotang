<template>
  <div class="portrait" :class="[state, { 'is-ready': ready }]" :aria-busy="!ready">
    <div class="portrait-figure" :class="{ ready }">
      <img v-if="cur" :key="cur" :src="cur" :alt="name" decoding="async" draggable="false" @load="onImageLoad" @error="onImageError" />
      <div v-else class="ink-fallback" role="img" :aria-label="(name || '此人') + '的肖像暂缺'">
        <span class="ink-char" aria-hidden="true">{{ (name || '？')[0] }}</span>
      </div>
      <div v-if="!cur || !isCut" class="vignette"></div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onBeforeUnmount } from 'vue'

const props = defineProps({
  // 候选链：依次尝试，全失败则走水墨兜底（见 api.js portraitCandidates）
  candidates: { type: Array, default: () => [] },
  src: { type: String, default: '' },        // 兼容旧用法：单一路径
  name: { type: String, default: '' },
  state: { type: String, default: 'listening' } // speaking | selected | listening | exit
})

const cur = ref('')
const idx = ref(0)
const ready = ref(false)
let loadGeneration = 0
let disposed = false
const candidateList = computed(() => props.candidates?.length ? props.candidates : [props.src, ''])
function showCandidate(index) {
  idx.value = index
  const source = candidateList.value[index] || ''
  if (source === cur.value) {
    if (!source) ready.value = true
    return
  }
  loadGeneration++
  ready.value = !source
  cur.value = source
}
function next() { showCandidate(idx.value + 1) }
function onImageError(event) {
  const image = event.currentTarget
  if (disposed || !image?.isConnected || image.getAttribute('src') !== cur.value) return
  next()
}
function paintedFrame() {
  if (typeof requestAnimationFrame !== 'function') return Promise.resolve()
  return new Promise(resolve => {
    requestAnimationFrame(() => requestAnimationFrame(resolve))
  })
}
async function onImageLoad(event) {
  const image = event.currentTarget
  if (disposed || !image?.isConnected || image.getAttribute('src') !== cur.value) return
  const source = cur.value
  const generation = ++loadGeneration
  try {
    if (typeof image?.decode === 'function') await image.decode()
  } catch {
    if (!disposed && generation === loadGeneration && source === cur.value && image?.isConnected) next()
    return
  }
  await paintedFrame()
  if (disposed || generation !== loadGeneration || source !== cur.value || !image?.isConnected) return
  ready.value = true
}
// 候选数组常由父组件渲染时新建；同一组 URL 不重播入场。
watch(() => JSON.stringify(candidateList.value), () => showCandidate(0), { immediate: true })
onBeforeUnmount(() => {
  disposed = true
  loadGeneration++
})

// gen_cut / role_cut 目录明确表示已抠底，模组可沿用这一目录约定。
// 真 alpha 素材直接叠在场景上，省去矩形压暗层。
const isCut = computed(() => /\/(gen_cut|role_cut)\//.test(cur.value || ''))
</script>

<style scoped>
.portrait {
  position: relative;
  height: 100%;
  aspect-ratio: 27 / 38;               /* 原生 540×760 口径 */
  max-width: 100%;
  filter: drop-shadow(0 12px 24px rgba(0, 0, 0, .5));
  transition: filter .24s ease, opacity .2s ease;
  /* 立绘现在优先用 assets/gen_cut/*.png（rembg + alpha matting 产出的**真 alpha**，
     见 tools/cut_portraits.py），背景本身已透明，不再需要 CSS 羽化。
     旧版椭圆 mask 会把人物裁掉一圈，已撤。
     回退到原 jpg（该张尚未抠）时才带灰底——可接受的降级。 */
}
.portrait-figure { position: relative; width: 100%; height: 100%; opacity: 0; transform: translateY(10px); transition: opacity .42s ease, transform .42s cubic-bezier(.2,.7,.2,1); transition-delay: var(--arrival-delay, 0ms); }
.portrait-figure.ready { opacity: 1; transform: translateY(0); }
.portrait img { height: 100%; width: 100%; object-fit: contain; object-position: center bottom; display: block; }
.portrait.listening { filter: brightness(.92) drop-shadow(0 12px 24px rgba(0,0,0,.5)); }
.portrait.selected { filter: drop-shadow(0 0 8px rgba(201,164,92,.16)) drop-shadow(0 12px 24px rgba(0,0,0,.5)); }
.portrait.speaking { filter: drop-shadow(0 0 12px rgba(201,164,92,.34)) drop-shadow(0 12px 24px rgba(0,0,0,.5)); }
.portrait.exit { opacity: 0; }
.ink-fallback {
  height: 100%; width: 100%;
  display: flex; align-items: center; justify-content: center;
  background:
    radial-gradient(ellipse 60% 40% at 50% 30%, rgba(232,221,200,.10), transparent 70%),
    linear-gradient(180deg, #241d16 0%, #17120d 100%);
  border: 1px solid rgba(201,164,92,.25);
}
/* 立绘缺席时的占位：不用 9rem 巨字砸在席位里（会跟相邻立绘抢眼、被误认成正文），
   改成一枚内凹的空白位——淡金描边 + 居中的小字姓名首字，远看是「虚位在此」。 */
.ink-char {
  font-size: clamp(24px, 4vw, 40px); color: #d2b477; font-weight: 400;
  letter-spacing: .1em;
}
/* 立绘图片不吃点击：座位/立绘上的按钮要在上层可点（实测后宫临幸按钮被 img 拦截） */
.portrait img { pointer-events: none; }
.vignette {
  position: absolute; inset: 0;
  background: linear-gradient(180deg, transparent 55%, rgba(20,16,12,.85) 100%);
  pointer-events: none;
}
@media (prefers-reduced-motion: reduce) {
  .portrait, .portrait-figure { transition: none; }
}
</style>
