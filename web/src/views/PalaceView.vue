<template>
 <main class="palace palace-hub" :style="{ '--bg': `url('${sceneUrl('court_overlook')}')` }">
  <div class="palace-heading"><p>宫城 · 御览</p><h1>{{ subTitle || '紫禁城' }}</h1><span>{{ subHall ? '选择殿阁，移驾理事。' : '百官候旨，诸事待裁。' }}</span></div>
  <aside v-if="!subHall" class="today-note"><span>今日御案</span><strong>{{ game.pending ? `${game.pending} 份奏折待批` : '御案暂无待批' }}</strong><p>{{ game.unread ? `${game.unread} 条奏报待阅` : '从朝堂召臣问政，或移驾各宫。' }}</p><button class="ui-btn" @click="router.push({path:'/court',query:game.pending?{panel:'pending'}:{}})">{{ game.pending ? '前往批阅' : '临朝问政' }} →</button></aside>
  <SceneFold class="palace-destinations" :name="subHall || 'palace'" :label="subTitle || '移驾各宫'"
             :count="subHall ? subHalls.length : halls.length" :reveal="route.query.slot === game.active && route.query.entry">
   <template #before><button v-if="subHall" class="text-button" @click="router.push('/palace')">‹ 返回宫城</button></template>
   <div class="halls" v-if="!subHall"><button v-for="(h,i) in halls" :key="h.key" class="hall" :disabled="!h.open" @click="enter(h)"><span class="hall-number">{{ String(i+1).padStart(2,'0') }}</span><span class="hall-copy"><span class="hall-name">{{ h.name }}</span><span class="hall-desc">{{ h.desc }}</span></span><span v-if="h.key==='court' && game.pending" class="hall-badge">{{ game.pending }}</span><span v-else class="hall-arrow">›</span></button></div>
   <div class="halls" v-else><button v-for="s in subHalls" :key="s.key" :id="'hall-' + s.key" class="hall" @click="enterSub(s)"><span class="hall-copy"><span class="hall-name">{{ s.name }}</span><span class="hall-desc">{{ s.desc }}</span></span><span class="hall-arrow">›</span></button></div>
  </SceneFold>
 </main>
</template>
<script setup>
import { ref,computed,watch,nextTick } from 'vue'
import { useRoute,useRouter } from 'vue-router'
import { sceneUrl } from '../api'
import { useGameSession } from '../game-session'
import SceneFold from '../components/SceneFold.vue'
const router=useRouter(),route=useRoute(),game=useGameSession()
// 宫殿场合（场合=人+事+进出）。open=false 的置灰标「未开」，分期点亮。
// ⚠ 拓扑按原版 `cd_palaceTable__palaces` 还原（考据见 docs/orig_deep/15）：
//   紫禁城[0] ─┬─ 前朝/朝政（btn156 xuanZhengDian → QianChaoUI）
//              ├─ 养心殿[1]（btn87）
//              ├─ 紫宸殿[2]（btn88）
//              ├─ 西殿[3]（btn89）→ 太庙/琴音楼/藏书阁/习武场/御膳房/青炉房/太医楼/珍宝阁/内书堂
//              ├─ 东殿[4]（btn90）→ 翰林院/物资所/内廷/东厂/天牢/宗人府/六尚局/太子东宫/台谏院
//              ├─ 后宫[5]（btn91）
//              └─ 京城[24]（btn72）
// 原版没有独立「宣政殿」地点，其外交对话原挂在朝政要事下；重建版把外交六事拆成
// 独立场合 /xuanzheng，因此宫城同时保留「朝政要事」和「宣政殿」两个入口。
const halls = ref([
  { key: 'court',   name: '朝政要事', desc: '临朝问政 · 朱批奏折', open: true, badge: 0, tier: 0 },
  { key: 'xuanzheng', name: '宣政殿', desc: '外交六事 · 藩使陈情', open: true, tier: 0 },
  { key: 'yangxin', name: '养心殿', desc: '召对 · 休息 · 奏折', open: true, badge: 0, tier: 0 },
  { key: 'zichen',  name: '紫宸殿', desc: '存档管理 · 内廷巡察', open: true, tier: 0 },
  { key: 'xidian',  name: '西殿',   desc: '太庙 · 太医 · 膳食 · 藏书', open: true, tier: 0 },
  // 与 subHall / enter 的二级路由键保持一致，否则点击东殿会落到无动作的默认分支。
  { key: 'dongdian', name: '东殿',  desc: '翰林 · 内廷 · 厂卫 · 宗人', open: true, tier: 0 },
  { key: 'harem',   name: '后宫',   desc: '妃嫔 · 临幸 · 晋封', open: true, badge: 0, tier: 0 },
  { key: 'city',    name: '京城',   desc: '市集 · 微服 · 驿馆', open: true, badge: 0, tier: 0 },
  { key: 'garden',  name: '御花园', desc: '游赏 · 妃嫔随行',  open: true, tier: 0 },
  { key: 'honglu',  name: '鸿胪寺', desc: '藩使 · 朝贡',    open: true, tier: 0 },
  { key: 'map',     name: '大地图', desc: '势力 · 军团 · 出征', open: true, tier: 0 },
])

// 西殿 / 东殿 内的各司（原版 palace 3 / 4 的 btns，逐条对应）
const WEST_HALLS = [
  { key: 'taimiao',  name: '太庙',   desc: '祭祖 · 告庙',   pal: 193 },
  { key: 'taiyi',    name: '太医楼', desc: '出诊 · 御医',   pal: 12, view: '/taiyi' },
  { key: 'yushan',   name: '御膳房', desc: '膳馐 · 传膳',   pal: 31 },
  { key: 'cangshuge', name: '藏书阁', desc: '典籍 · 修文学', pal: 8, view: '/study' },
  { key: 'qinyin',   name: '琴音楼', desc: '乐舞 · 习才艺', pal: 7, view: '/study' },
  { key: 'xiwu',     name: '习武场', desc: '操练 · 练武力', pal: 9, view: '/study' },
  { key: 'qinglu',   name: '青炉房', desc: '丹药 · 炉火',   pal: 11, view: '/taiyi?panel=alchemy' },
  { key: 'zhenbao',  name: '珍宝阁', desc: '赏玩 · 藏珍',   pal: 243 },
]
const EAST_HALLS = [
  { key: 'hanlin',   name: '翰林院', desc: '文翰 · 修撰',   pal: 30 },
  { key: 'neiting',  name: '内廷',   desc: '宫务 · 内侍',   pal: 195 },
  { key: 'dongchang', name: '东厂',  desc: '缉事 · 厂卫',   pal: 114 },
  { key: 'tianlao',  name: '天牢',   desc: '系狱 · 刑审',   pal: 45, view: '/yamen?panel=prison' },
  { key: 'zongren',  name: '宗人府', desc: '皇嗣 · 立储',   pal: 113, view: '/zongren' },
  { key: 'liushang', name: '六尚局', desc: '六宫 · 女官',   pal: 53 },
  { key: 'donggong', name: '太子东宫', desc: '储君 · 教养', pal: 116, view: '/zongren?panel=heir' },
  { key: 'yamen',    name: '衙门',   desc: '查案 · 御史',   pal: 45, view: '/yamen' },
  { key: 'wuzi',     name: '物资所', desc: '货仓 · 采买',   uid: 'MaterialUI', view: '/city?panel=market' },
]

// 当前所在殿（null=紫禁城主界面）
const subHall = computed(() => ['xidian','dongdian'].includes(route.query.hall) ? route.query.hall : null)

// 内廷诸司直达口谕（场合=事）：key=宫殿 → 直达阁臣 + 预填口谕
const HALL_SAY = {
  taiyi:   { role: 'taijian', say: '太医院近日疫气如何？拟征召民间医士入太医院备用' },
  zongren: { role: 'shiguan', say: '皇嗣学业如何？宗人府可有为皇子择师之议' },
  xiwu:    { role: 'bingbu',  say: '朕欲亲临习武场演武，可调禁军陪练否' },
  yamen:   { role: 'yushi',   say: '近日衙门口可有积案未结？大牢人犯几何' },
  taimiao: { role: 'taijian', say: '朕欲亲诣太庙祭祖告庙，可齐备仪仗否' },
  cangshuge: { role: 'shiguan', say: '藏书阁典籍编修近日可有进益' },
  yushan:  { role: 'taijian', say: '御膳房近日膳馐如何？拟传膳试新味' },
  zhenbao: { role: 'taijian', say: '珍宝阁藏玩几何？朕欲取玩一观' },
  qinglu:  { role: 'taijian', say: '青炉房丹药炼制如何？可有新丹' },
  qinyin:  { role: 'taijian', say: '教坊司乐舞排练如何？朕欲临琴音楼一观' },
  hanlin:  { role: 'chancellor', say: '翰林院文翰修撰可有新进之士' },
  wuzi:    { role: 'chancellor', say: '物资所仓储调度如何？可有亏空' },
  neiting: { role: 'taijian', say: '内廷宫务近日可有要事回禀' },
  dongchang:{ role: 'taijian', say: '东厂缉事近日可有异动' },
  tianlao: { role: 'yushi',   say: '天牢系狱人犯几何？刑审可有冤滞' },
  liushang:{ role: 'taijian', say: '六尚局女官宫务如何？可有要事' },
  donggong:{ role: 'chancellor', say: '太子东宫近日如何？可有监国历练之议' },
}

function enter(h) {
  if (!h.open) return
  // 东殿条目的资源键由受控占位块注入，旧档可能仍保留占位文本。
  // 统一按展示名称归一化，避免点击后落入无动作的默认分支。
  const hallKey = h.name === '东殿' ? 'dongdian' : h.key
  const map = {
    court: '/court',
    yangxin: '/yangxin',
    harem: '/harem',
    city: '/city',
    zichen: '/zichen',
    taiyi: '/taiyi',
    zongren: '/zongren',
    yamen: '/yamen',
    xuanzheng: '/xuanzheng',  // 重建版独立外交场合
    garden: '/garden',        // 御花园（路人场合）
    honglu: '/honglu',        // 鸿胪寺（路人场合：藩使朝贡）
    map: '/map',              // 大地图（势力分布/军团/出征）
  }
  // 西殿 / 东殿：进入二级地点，不跳路由
  if (hallKey === 'xidian' || hallKey === 'dongdian') {
    router.push({ path: '/palace', query: { hall: hallKey } })
    return
  }
  if (map[hallKey]) { router.push(map[hallKey]); return }
  enterSub(h)
}

// 二级地点里的各司：有 view 的直接跳，没 view 的递口谕
function enterSub(s) {
  if (s.view === '/study') {
    router.push({ path: s.view, query: { hall: s.key } })
    return
  }
  if (s.view) { router.push(s.view); return }
  const direct = HALL_SAY[s.key]
  if (direct) {
    router.push({
      path: '/chat/' + direct.role,
      query: { from: 'palace', hall: subHall.value, say: direct.say, entry: s.key, slot: game.active },
    })
  }
}

const subHalls = computed(() =>
  subHall.value === 'xidian' ? WEST_HALLS
    : subHall.value === 'dongdian' ? EAST_HALLS
      : [])
const subTitle = computed(() =>
  subHall.value === 'xidian' ? '西殿' : subHall.value === 'dongdian' ? '东殿' : '')

watch([() => route.fullPath, () => game.active], async () => {
  if (!route.query.entry || route.query.slot !== game.active) return
  await nextTick()
  document.getElementById('hall-' + route.query.entry)?.focus()
}, { immediate:true })
</script>
<style scoped>
.palace-hub{position:relative;isolation:isolate;height:var(--game-height,100dvh);display:flex;flex-direction:column;overflow:auto;color:var(--ink);padding:clamp(22px,4vw,54px);background:linear-gradient(180deg,#100d0860,transparent 40%,#100d08e8 82%),var(--bg) center/cover no-repeat}
.palace-heading{position:relative;max-width:400px;text-shadow:0 2px 12px #0009}.palace-heading>p{color:var(--jin);font-size:12px;letter-spacing:.35em;margin:0 0 14px}.palace-heading h1{font-weight:400;font-size:40px;letter-spacing:.25em;margin:0 0 12px}.palace-heading>span{font-size:14px;color:#d6c8ad}.today-note{position:absolute;right:clamp(22px,4vw,54px);top:40px;width:260px;padding:20px 22px;border-left:1px solid #c9a45c80;background:linear-gradient(90deg,#1c170ed9,#1c170e55);border-radius:0 4px 4px 0}.today-note>span{font-size:11px;letter-spacing:.2em;color:var(--jin)}.today-note strong{display:block;font-weight:400;font-size:20px;margin-top:10px}.today-note p{color:#c3b394;font-size:12px;margin:10px 0 16px}.today-note button{font-size:13px}
.palace-destinations{margin-top:auto;padding-top:70px}.destination-heading{display:flex;align-items:center;gap:18px;margin-bottom:16px}.destination-heading h2{font-size:16px;font-weight:400;color:var(--jin);letter-spacing:.14em;margin:0}.destination-heading>span{font-size:12px;color:#b4a182}.halls{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}.hall{display:flex;align-items:center;gap:14px;min-height:86px;padding:18px;text-align:left;background:linear-gradient(110deg,#30261aed,#19150fe8);border:1px solid #b7914f55;border-radius:4px;font:inherit;color:var(--ink);cursor:pointer;transition:background .18s,transform .18s,border-color .18s}.hall:hover{transform:translateY(-3px);border-color:#c9a45cbb;background:#433422eb}.hall-number{font:16px Georgia,serif;color:#8d744c}.hall-copy{display:flex;flex-direction:column;gap:8px;min-width:0}.hall-name{font-size:18px;letter-spacing:.12em;color:#ebd6ac}.hall-desc{font-size:12px;color:#ac9b7e;line-height:1.5}.hall-arrow{margin-left:auto;color:#a78950;font-size:24px}.hall-badge{margin-left:auto;background:#963c2c;padding:2px 6px;font-size:12px;border:1px solid #c49854;border-radius:3px}
@media(max-width:1050px){.halls{grid-template-columns:repeat(2,minmax(0,1fr))}.hall{min-height:70px;padding:12px 16px}.palace-destinations{padding-top:40px}.palace-heading h1{font-size:32px}}
@media(max-width:600px){.palace-hub{padding:24px 16px;background-position:55% center}.palace-heading h1{font-size:32px}.today-note{position:relative;top:auto;right:auto;width:auto;margin:24px 0 0;padding:12px 16px;display:grid;grid-template-columns:1fr auto;gap:4px 12px}.today-note strong{font-size:16px;margin:2px 0}.today-note p{grid-column:1;margin:0;line-height:1.5}.today-note button{grid-column:2;grid-row:1/4;padding:8px 10px;align-self:center}.palace-destinations{padding-top:30px}.halls{gap:8px}.hall{min-height:76px;padding:12px 10px;gap:8px}.hall-number{display:none}.hall-name{font-size:16px}.hall-desc{font-size:11px}.destination-heading{gap:12px}}
.palace-destinations .text-button { min-height:44px; }
.palace-heading { text-shadow:0 1px 3px #140f08,0 1px 12px #140f08; }
.palace-heading > p,.palace-heading > span { color:#fbe5bd; }
.palace-hub { background-image:linear-gradient(140deg,#171007a6,transparent 42%),linear-gradient(180deg,#100d0845,transparent 40%,#100d08e8 82%),var(--bg); background-size:cover; }
@media(min-width:601px) { .palace-destinations { padding-top:120px; } }
</style>
