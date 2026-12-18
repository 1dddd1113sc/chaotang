<template>
  <div class="scene-page outscene" :style="{ '--bg': `url('${bg}')` }">
    <header class="topbar">
      <router-link :to="backTo" class="back">‹ {{ backLabel }}</router-link>
      <span class="title">{{ meta.name }}</span>
      <EmperorStats />
      <MemorialDesk />
    </header>
    <div class="body">
      <p class="tip">{{ meta.desc }}</p>
      <p class="hint">此处人物与见闻会随当前月份和场景记录变化。点下方人物或见闻，先看进场旁白，再决定是否继续。</p>
      <!-- node77 按钮钩子：原版场合功能按钮（驿馆使臣/郊外围猎等）触发挂载卡 -->
      <div v-if="goLinks.length || pressBtns.length" class="press-row">
        <router-link v-for="go in goLinks" :key="go.to" :to="go.to" class="press-btn route-link">
          {{ go.label }} ›
        </router-link>
        <button v-for="p in pressBtns" :key="p.btn" class="press-btn"
                :disabled="pressBusy" @click="pressGo(p)">{{ p.label }}</button>
      </div>
      <p v-if="pressNote" class="press-note">{{ pressNote }}</p>
    </div>
  </div>
</template>

<script setup>
// 路人场景通用页（原版 palace 场合的最小骨架）：
// 背景 + 题名 + 一句提点；真正的个体与剧情全由 GameShell 的 EncounterBar 呈现
// （进本路由即触发 /api/scene/enter）。
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import { sceneUrl, scenePress } from '../api'
import { useTaskStore } from '../stores.js'

const props = defineProps({
  sceneKey: { type: String, required: true },
})

// 场景元：name/desc/back 与背景图（无专图的借最近素材，SCENE_KEYS 白名单内）
// press：原版场合功能按钮（node77 卡事件层钩子，cd_palaceTable__palaces.btns）
const SCENES = {
  garden:   { name: '御花园', desc: '亭台花木，妃嫔游赏之所。', bg: 'garden',      back: '/palace', backLabel: '回紫禁城' },
  suburb:   { name: '郊外',   desc: '围猎演武、踏青访贤。',     bg: 'countryside', back: '/city',   backLabel: '回京城',
              press: [{ btn: 71, label: '围猎场' }, { btn: 61, label: '河畔钓鱼' }, { btn: 196, label: '狩猎' }] },
  dongshi:  { name: '东市',   desc: '商铺林立，百货贸易。',     bg: 'city',        back: '/city',   backLabel: '回京城' },
  xishi:    { name: '西市',   desc: '杂买务在此，奇货可居。',   bg: 'city',        back: '/city',   backLabel: '回京城' },
  yipinlou: { name: '一品楼', desc: '名士雅集、论诗品画。',     bg: 'lantern',     back: '/city',   backLabel: '回京城' },
  yunhudu:  { name: '云湖渡', desc: '渡口舟楫，四方来客。',     bg: 'ferry',       back: '/city',   backLabel: '回京城' },
  honglu:   { name: '鸿胪寺', desc: '藩使朝贡、邦交仪轨。',     bg: 'court',       back: '/palace', backLabel: '回紫禁城',
              links: [{ to: '/xuanzheng', label: '入宣政殿外交' }],
              press: [{ btn: 524, label: '四方馆' }, { btn: 617, label: '主簿记事' }] },
  yiguan:   { name: '驿馆',   desc: '传递军情、安顿行旅。',     bg: 'city_gate',   back: '/city',   backLabel: '回京城',
              press: [{ btn: 920, label: '来访使臣' }] },
  yuxiaoji: { name: '玉销记', desc: '脂粉珠翠、奇珍小店。',     bg: 'garden',      back: '/city',   backLabel: '回京城' },
}

const meta = computed(() => SCENES[props.sceneKey] || SCENES.garden)
const bg = computed(() => sceneUrl(meta.value.bg))
const route = useRoute()
const fromHarem = computed(() => props.sceneKey === 'garden' && route.query.from === 'harem')
const backTo = computed(() => {
  if (fromHarem.value) return '/harem'
  if (props.sceneKey === 'xishi') return '/city?panel=market'
  if (props.sceneKey === 'yiguan') return '/city?panel=inn'
  return meta.value.back
})
const backLabel = computed(() => fromHarem.value ? '回后宫' : meta.value.backLabel)

const pressBtns = computed(() => meta.value.press || [])
const goLinks = computed(() => meta.value.links || [])
const pressNote = ref('')
const pressBusy = ref(false)
const task = useTaskStore()
let pressSeq = 0
async function pressGo(p) {
  const my = ++pressSeq
  if (!task.acquire('press', p.label)) { pressNote.value = task.hint; return }
  pressBusy.value = true
  pressNote.value = ''
  try {
    const res = await scenePress(props.sceneKey, p.btn)
    // postJSON 将 HTTP 失败作为 { ok: false } 返回，不能把它当作
    // 没有事件处理，否则玩家会看到“无事发生”而不知道操作失败。
    if (res?.ok === false) {
      throw new Error(res.reason || res.error || '场合事务未成')
    }
    const fired = (res && res.result && res.result.fired) || []
    if (my === pressSeq) {
      pressNote.value = fired.length
        ? `${p.label}之际，${fired.map((f) => f.name || f.comment).join('、')} 有所异动。`
        : `${p.label}：四下无声。`
    }
  } catch (error) {
    if (my === pressSeq) {
      const detail = error?.message || '引擎未就绪'
      pressNote.value = `此事未成：${detail}`
    }
  } finally {
    if (my === pressSeq) pressBusy.value = false
    task.release('press')
  }
}
</script>

<style scoped>
.scene-page { height: 100vh; display: flex; flex-direction: column;
  color: var(--ink); font-family: var(--font-song, "STSong", serif); }
.topbar { display: flex; align-items: center; gap: 1rem; padding: .5rem 1.2rem; }
.back { color: var(--ink-dim); text-decoration: none; }
.back:hover { color: var(--jin); }
.title { font-size: 1.1rem; letter-spacing: .2em; color: var(--jin); }
.body { flex: 1; padding: 1rem 1.6rem; overflow-y: auto;
  display: flex; flex-direction: column; }
.tip { color: var(--ink-dim); font-size: .88rem; margin-bottom: .4rem;
  text-shadow: 0 1px 6px rgba(0,0,0,.9); }
.hint { color: rgba(233,220,192,.55); font-size: .78rem;
  text-shadow: 0 1px 6px rgba(0,0,0,.9); }
.press-row { display: flex; gap: .6rem; flex-wrap: wrap; margin-top: .8rem; }
.press-btn {
  background: rgba(40,44,48,.9); color: var(--jin-dim);
  border: 1px solid rgba(201,164,92,.4); border-radius: 3px;
  padding: .4rem 1rem; font-family: inherit; font-size: .85rem; cursor: pointer;
}
.route-link { display: inline-flex; align-items: center; text-decoration: none; }
.press-btn:hover:not(:disabled) { color: var(--jin); border-color: var(--jin); }
.press-btn:disabled { opacity: .5; cursor: wait; }
.press-note { margin: .5rem 0 0; font-size: .78rem; color: #e8a13c;
  text-shadow: 0 1px 6px rgba(0,0,0,.9); }
</style>
