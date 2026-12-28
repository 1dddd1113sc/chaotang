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
      <p v-if="!meta.activity" class="hint">此处人物与见闻会随当前月份和场景记录变化。点下方人物或见闻，先看进场旁白，再决定是否继续。</p>
      <section v-if="meta.activity" class="activity-result" :class="{ pending: !activityMessage }" aria-live="polite">
        <span class="result-mark">{{ activityMessage ? '已' : '行' }}</span>
        <div><strong>{{ activityMessage ? '本次行程已结算' : '活动尚未结算' }}</strong>
          <p>{{ activityMessage || '请回到郊外，选择围猎或垂钓按钮开始活动。' }}</p>
        </div>
      </section>
      <!-- node77 按钮钩子：原版场合功能按钮（驿馆使臣/郊外围猎等）触发挂载卡 -->
      <SceneFold v-if="goLinks.length || pressBtns.length" :name="'out.' + sceneKey" label="本地行程" :count="goLinks.length + pressBtns.length">
      <div class="press-row">
        <router-link v-for="go in goLinks" :key="go.to" :to="go.to" class="press-btn route-link">
          {{ go.label }} ›
        </router-link>
        <button v-for="p in pressBtns" :key="p.btn" class="press-btn"
                :disabled="pressBusy" @click="pressGo(p)">{{ p.label }}</button>
      </div>
      </SceneFold>
      <p v-if="pressNote" class="press-note" role="status">{{ pressNote }}</p>
    </div>
  </div>
</template>

<script setup>
// 路人场景通用页（原版 palace 场合的最小骨架）：
// 背景 + 题名 + 一句提点；真正的个体与剧情全由 GameShell 的 EncounterBar 呈现
// （进本路由即触发 /api/scene/enter）。
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import SceneFold from '../components/SceneFold.vue'
import { sceneUrl, scenePress } from '../api'
import { useTaskStore } from '../stores.js'

const props = defineProps({
  sceneKey: { type: String, required: true },
})

// 场景元：name/desc/back 与背景图（无专图的借最近素材，SCENE_KEYS 白名单内）
// press：原版场合功能按钮（node77 卡事件层钩子，cd_palaceTable__palaces.btns）
const SCENES = {
  notes: { name:'内廷见闻', desc:'听宫人禀报，查阅宫中近事。', bg:'garden', back:'/harem', backLabel:'回后宫' },
  baique: { name:'无时之阙 · 白', desc:'白酱现身后可在此相会。', bg:'garden', back:'/garden', backLabel:'回御花园' },
  heique: { name:'无时之阙 · 黑', desc:'黑酱现身后可在此相会。', bg:'lantern', back:'/garden', backLabel:'回御花园' },
  garden:   { name: '御花园', desc: '亭台花木，妃嫔游赏之所。', bg: 'garden',      back: '/palace', backLabel: '回紫禁城', links:[{to:'/baique',label:'无时之阙 · 白'},{to:'/heique',label:'无时之阙 · 黑'}] },
  suburb:   { name: '郊外',   desc: '围猎演武、踏青访贤。',     bg: 'countryside', back: '/city',   backLabel: '回京城',
              press: [{ btn: 71, label: '围猎场' }, { btn: 61, label: '河畔钓鱼' }] },
  // palace 52 的原版按钮只有 199「离开」，此页不再重复呈现郊外的 event 按钮。
  hunting:  { name: '狩猎场', desc: '围猎行程与收获。', bg: 'hunting', back: '/suburb', backLabel: '回郊外', activity: true },
  fishing:  { name: '河畔钓鱼', desc: '垂钓行程与收获。', bg: 'ferry', back: '/suburb', backLabel: '回郊外', activity: true },
  dongshi:  { name: '东市',   desc: '商铺林立，百货贸易。',     bg: 'city',        back: '/city',   backLabel: '回京城' },
  xishi:    { name: '西市',   desc: '杂买务在此，奇货可居。',   bg: 'city',        back: '/city',   backLabel: '回京城' },
  yipinlou: { name: '一品楼', desc: '名士雅集、论诗品画。',     bg: 'lantern',     back: '/city',   backLabel: '回京城' },
  yunhudu:  { name: '云湖渡', desc: '渡口舟楫，四方来客。',     bg: 'ferry',       back: '/city',   backLabel: '回京城' },
  honglu:   { name: '鸿胪寺', desc: '藩使朝贡、邦交仪轨。',     bg: 'court',       back: '/palace', backLabel: '回紫禁城',
              links: [
                { to: '/xuanzheng', label: '入宣政殿外交' },
                { to: '/yiguan', label: '前往驿馆' },
              ],
              press: [{ btn: 617, label: '主簿记事' }] },
  yiguan:   { name: '驿馆',   desc: '传递军情、安顿行旅。',     bg: 'city_gate',   back: '/city',   backLabel: '回京城',
              press: [{ btn: 920, label: '来访使臣' }] },
  yuxiaoji: { name: '玉销记', desc: '脂粉珠翠、奇珍小店。',     bg: 'garden',      back: '/city',   backLabel: '回京城' },
}

const meta = computed(() => SCENES[props.sceneKey] || SCENES.garden)
const bg = computed(() => sceneUrl(meta.value.bg))
const route = useRoute()
const router = useRouter()
const fromHarem = computed(() => props.sceneKey === 'garden' && route.query.from === 'harem')
const backTo = computed(() => {
  if (fromHarem.value) return '/harem'
  if (props.sceneKey === 'honglu' && route.query.from === 'yiguan') return '/yiguan'
  if (props.sceneKey === 'dongshi') return '/city?panel=east'
  if (props.sceneKey === 'xishi') return '/city?panel=market'
  if (props.sceneKey === 'yiguan') return '/city?panel=inn'
  return meta.value.back
})
const backLabel = computed(() => backTo.value === '/yiguan' ? '回驿馆' : fromHarem.value ? '回后宫' : meta.value.backLabel)

const pressBtns = computed(() => meta.value.press || [])
const goLinks = computed(() => meta.value.links || [])
const pressNote = ref('')
const pressBusy = ref(false)
const task = useTaskStore()
const activityMessage = computed(() => {
  const value = route.query.result
  return typeof value === 'string' ? value : ''
})
let pressSeq = 0
async function pressGo(p) {
  const my = ++pressSeq
  if (!task.acquire('press', p.label)) { pressNote.value = task.hint; return }
  pressBusy.value = true
  pressNote.value = ''
  let navigateTo = ''
  let resultMessage = ''
  try {
    const res = await scenePress(props.sceneKey, p.btn)
    // postJSON 将 HTTP 失败作为 { ok: false } 返回，不能把它当作
    // 没有事件处理，否则玩家会看到“无事发生”而不知道操作失败。
    if (res?.ok === false) {
      throw new Error(res.reason || res.result?.reason || res.error || '场合事务未成')
    }
    const fired = (res && res.result && res.result.fired) || []
    const result = res?.result || {}
    resultMessage = result.message || ''
    if (my === pressSeq) {
      if (result.message) pressNote.value = result.message
      else pressNote.value = fired.length
        ? `${p.label}之际，${fired.map((f) => f.name || f.comment).join('、')} 有所异动。`
        : `${p.label}：四下无声。`
    }
    navigateTo = result.navigate || ''
  } catch (error) {
    if (my === pressSeq) {
      const detail = error?.message || '引擎未就绪'
      pressNote.value = `此事未成：${detail}`
    }
  } finally {
    if (my === pressSeq) pressBusy.value = false
    task.release('press')
  }
  // 全局路由守卫会拦截任何仍持有事务锁的导航，故先完成结算并释放锁。
  // 将服务端实际结果随路由传递，目标页刷新后也仍能看到本次收获。
  if (navigateTo) {
    const query = navigateTo === '/honglu' ? { from: props.sceneKey } : resultMessage ? { result: resultMessage } : {}
    await router.push({ path: navigateTo, query })
  }
}
</script>

<style scoped>
.scene-page { height: 100%; min-height: 0; display: flex; flex-direction: column;
  color: var(--ink); font-family: var(--font-song, "STSong", serif); }
.topbar { display: flex; align-items: center; gap: 1rem; padding: .5rem 1.2rem; }
.back { color: var(--ink-dim); text-decoration: none; }
.back:hover { color: var(--jin); }
.title { font-size: 1.1rem; letter-spacing: .2em; color: var(--jin); }
.body { flex: 1; padding: 1rem 1.6rem; overflow-y: auto;
  display: flex; flex-direction: column; }
.activity-result { display:flex; align-items:flex-start; gap:16px; max-width:760px; margin:24px auto 0; padding:20px 24px; border:1px solid #c9a45c82; border-left:3px solid #c9a45c; border-radius:4px; background:linear-gradient(110deg,#211a13ed,#19150fd9); box-shadow:0 12px 32px #0005; }
.activity-result.pending { border-left-color:#8d744c; opacity:.9; }
.result-mark { display:grid; place-items:center; flex:0 0 36px; width:36px; height:36px; border:1px solid #b88d4e; color:#e8cd99; font-size:15px; }
.activity-result strong { display:block; color:#f0d9ae; font-size:16px; font-weight:400; letter-spacing:.08em; }
.activity-result p { margin:8px 0 0; color:#cdbb99; font-size:14px; line-height:1.8; }
.tip { color: var(--ink-dim); font-size: .88rem; margin-bottom: .4rem;
  text-shadow: 0 1px 6px rgba(0,0,0,.9); }
.hint { color: rgba(233,220,192,.55); font-size: .78rem;
  text-shadow: 0 1px 6px rgba(0,0,0,.9); }
.scene-fold { max-width:42rem; margin-top:.8rem; }
.press-row { display: flex; gap: .6rem; flex-wrap: wrap; }
.body .press-note { white-space: pre-line; line-height: 1.8; padding: 12px 16px; background: #21190fe8; max-width: 42rem; }
.press-btn {
  min-height:44px;
  background: rgba(40,44,48,.9); color: var(--jin-dim);
  border: 1px solid rgba(201,164,92,.4); border-radius: 3px;
  padding: .4rem 1rem; font-family: inherit; font-size: .85rem; cursor: pointer;
}
.route-link { display: inline-flex; align-items: center; text-decoration: none; }
.press-btn:hover:not(:disabled) { color: var(--jin); border-color: var(--jin); }
.press-btn:disabled { opacity: .5; cursor: wait; }
.press-note { margin: .5rem 0 0; font-size: .78rem; color: #e8a13c;
  text-shadow: 0 1px 6px rgba(0,0,0,.9); }
@media(max-width:700px){.activity-result{margin:18px 0 0;padding:16px;gap:12px}.activity-result p{font-size:13px;line-height:1.65}}
</style>
