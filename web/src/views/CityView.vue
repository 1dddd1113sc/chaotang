<template>
  <div class="scene-page city" :style="{ '--bg': `url('${sceneBg}')` }">
    <header class="topbar">
      <router-link to="/palace" class="back">‹ 回紫禁城</router-link>
      <span class="title">京城 · 微服</span>
      <EmperorStats />
      <MemorialDesk />
    </header>
    <div class="body">
      <p class="tip">京城 · 烟火人间。访市井，问民情，听四方消息。{{ economyText }}</p>
      <div v-if="subPanel" class="sub-panel">
        <div class="sub-panel-head">
          <span>{{ subPanel.head }}</span>
          <button class="sub-close" @click="closeSub">‹ 回街市</button>
        </div>
        <p class="sub-panel-body">{{ subPanel.body }}</p>
        <!-- 西市：原版货品表直达采买拟办 -->
        <div v-if="subPanel.key === 'market'" class="goods">
          <button v-for="g in GOODS" :key="g.id" class="goods-btn"
                  @click="buyGo(g)">{{ g.name }} · {{ g.cost }}两 · 在库 {{ warehouse?.items?.[g.id] ?? 0 }}</button>
        </div>
        <!-- 东市：已接入货仓回购。价格与库存由后端市场快照提供，成交仍需御批。 -->
        <div v-if="subPanel.key === 'east'" class="goods market-trade">
          <p v-if="marketLoading" class="tip">正在查点东市货单…</p>
          <p v-else-if="marketError" class="tip" role="alert">{{ marketError }} <button class="goods-btn" @click="loadMarket">重新读取货单</button></p>
          <p v-else-if="!market.length" class="tip">内库暂无可售货品。可先去西市采买，再回东市出售。</p>
          <template v-else>
            <button v-for="g in market" :key="g.id" class="goods-btn"
                    :disabled="!g.stock" @click="sellGo(g)">
              {{ g.name }} · 回购 {{ Number(g.price ?? g.cost ?? 0).toLocaleString() }}两 · 在库 {{ g.stock }}
            </button>
          </template>
        </div>
        <div v-if="subPanel.key === 'inn'" class="goods">
          <button class="goods-btn" :disabled="!innReady" @click="intelGo(0)">{{ innReady ? '迎见外域士子' : '外域来客尚需 ' + innCooldown + ' 回合' }}</button>
          <button class="goods-btn" :disabled="!innReady" @click="intelGo(1)">{{ innReady ? '迎见外域女学者' : '驿馆暂未有新来客' }}</button>
        </div>
        <p v-if="subPanel.key === 'inn' && inn" class="tip">{{ innReady ? '已有新客候见' : '下次来客在第 ' + inn.next_at + ' 回合，尚余 ' + innCooldown + ' 回合。' }}</p>
        <div v-if="subPanel.key === 'inn' && visitors.length" class="visitor-list">
          <article v-for="visitor in visitors" :key="visitor.id">
            <router-link :id="'inn-guest-' + visitor.id" class="visitor-card"
              :to="{ path: '/chat/role:' + visitor.id, query: { from: 'city', panel: 'inn', scene: 'city_gate', person: visitor.id, slot: game.active } }">
              <Portrait :candidates="portraitCandidates(visitor.id, visitor.icon)" :name="visitor.name" state="selected" />
              <span class="visitor-info"><strong>{{ visitor.name }} · {{ visitor.id }}</strong><small>{{ visitor.sex === 1 ? '女学者' : '士子' }} · {{ visitor.intro || '驿馆来客' }}</small></span>
              <span class="visitor-action">召见 ›</span>
            </router-link>
            <div v-if="visitor.available" class="goods">
              <router-link class="goods-btn go" :to="innDutyRoute(visitor, game.active)">去查案</router-link>
              <router-link class="goods-btn go" :to="innDutyRoute(visitor, game.active, true)">派系差事</router-link>
            </div>
            <p v-else class="tip">{{ dutyText(visitor.duty) }}</p>
          </article>
        </div>
        <!-- 军营/太学/郊外：直达阁臣 -->
        <div v-if="subPanel.direct" class="goods">
          <button ref="directButton" class="goods-btn" @click="directGo(subPanel.direct)">前往问话</button>
        </div>
        <!-- 路人场合：亲赴（进路由即 sceneEnter，个体条浮于下方） -->
        <div v-if="subPanel.go" class="goods">
          <router-link class="goods-btn go" :to="subPanel.go">{{ subPanel.goLabel || '亲赴' }}</router-link>
        </div>
      </div>
      <SceneFold name="city" class="city-streets" label="京城各处" :count="subs.length">
      <div class="subs">
        <button v-for="s in subs" :key="s.key" class="sub" :class="{ off: !s.open }" @click="enter(s)">
          <span class="sub-name">{{ s.name }}</span>
          <span class="sub-desc">{{ s.desc }}</span>
          <span v-if="!s.open" class="soon">未开</span>
        </button>
      </div>
      </SceneFold>
      <!-- 江湖线：人物 / 武林榜 / 风闻。原版这三块都挂在京城的 jingCheng_RoleMap
           与 jiangHuChuanWen 上，故入口放在京城而非紫禁城。 -->
      <p v-if="loadError" class="panel-error" role="alert">{{ loadError }} <button class="goods-btn" @click="loadEconomy">重新读取</button></p>
      <SceneFold name="jianghu" label="江湖" :count="3">
      <div class="jianghu">
        <button class="jh" @click="$router.push('/city/people')">
          <span class="sub-name">市井人物</span>
          <span class="sub-desc">在城之人 · 攀谈</span>
        </button>
        <button class="jh" @click="$router.push('/wulin')">
          <span class="sub-name">武林榜</span>
          <span class="sub-desc">门派 · 等级 · 名望</span>
        </button>
        <button class="jh" @click="$router.push('/rumor')">
          <span class="sub-name">江湖风闻</span>
          <span class="sub-desc">百晓生 · 传闻</span>
        </button>
      </div>
      </SceneFold>
    </div>
    <DirectAction v-model="marketOpen" title="西市 · 采买"
                  :build-intent="buildPurchase" @settled="onEconomyActionSettled">
      <div v-if="selectedGoods" class="transaction">
        <p>{{ selectedGoods.name }} · 一件 · 基准价 {{ selectedGoods.cost }} 两</p>
        <p>现银 {{ Number(money ?? 0).toLocaleString() }} 两 · 货仓余量 {{ Math.max(0, (warehouse?.capacity || 0) - (warehouse?.used || 0)) }} 格</p>
        <p>朱批后扣银入库，实际货仓与银两由存档再次核验。</p>
      </div>
    </DirectAction>
    <DirectAction v-model="innOpen" :title="selectedSex ? '驿馆 · 女学者来客' : '驿馆 · 外域士子'"
                  :build-intent="buildInnVisitor" @settled="onEconomyActionSettled">
      <div class="transaction">
        <p>迎接一位外域{{ selectedSex ? '女学者' : '士子' }}，正式收入随从府。</p>
        <p>此举不耗银两，需御笔准奏。下位来客按游戏回合轮候。</p>
      </div>
    </DirectAction>
    <DirectAction :key="'sale:' + game.active" v-model="sellOpen" title="东市 · 出售货品"
                  :build-intent="buildSale" @settled="onEconomyActionSettled">
      <div v-if="selectedSale" class="transaction">
        <p>{{ selectedSale.name }} · 一件 · 预计回收 {{ Number(selectedSale.price ?? selectedSale.cost ?? 0).toLocaleString() }} 两</p>
        <p>当前库存 {{ selectedSale.stock }} 件 · 朱批后扣除内库货品，银两入国库。</p>
        <p>实际价格与库存由存档再次核验，若货单已变会要求重新拟办。</p>
      </div>
    </DirectAction>
  </div>
</template>

<script setup>
import { computed, ref, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { innDutyRoute, dutyText } from '../inn'
import { useRoute, useRouter } from 'vue-router'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import DirectAction from '../components/DirectAction.vue'
import { getJSON, portraitCandidates, sceneUrl } from '../api'
import { useGameSession } from '../game-session'
import Portrait from '../components/Portrait.vue'
import SceneFold from '../components/SceneFold.vue'

const router = useRouter()
const route = useRoute()
const game = useGameSession()
const directButton = ref(null)
onMounted(() => {
  if (route.query.slot === game.active && route.query.entry === 'direct') directButton.value?.focus()
})

// 京城街景：原先借用 court.jpg（朝堂旧图）顶替，注释说"京城街景图待补"。
// 但 city.jpg 其实早就在素材里了，只是没接上——直接用真图。
const sceneBg = sceneUrl('city')
const money = ref(null)
const warehouse = ref(null)
const inn = ref(null)
const visitors = ref([])
const loadError = ref('')
const marketOpen = ref(false)
const sellOpen = ref(false)
const innOpen = ref(false)
const selectedGoods = ref(null)
const selectedSale = ref(null)
const selectedSex = ref(0)
const market = ref([])
const marketLoading = ref(false)
const marketError = ref('')
const economyText = computed(() => {
  if (money.value == null || !warehouse.value || !inn.value) return '正在查点国库与京城事务…'
  const stock = warehouse.value.used || 0
  const wait = inn.value.ready ? '已有新客候见' : '还需 ' + inn.value.cooldown + ' 回合'
  return '国库 ' + money.value.toLocaleString() + ' 两 · 西市货仓 ' + stock + '/' + warehouse.value.capacity + ' · 驿馆' + wait
})
const innReady = computed(() => Boolean(inn.value?.ready))
const innCooldown = computed(() => Number(inn.value?.cooldown || 0))

let economyRequest = 0
let marketRequest = 0
let returning = true
onBeforeUnmount(() => { economyRequest++; marketRequest++ })
async function loadMarket() {
  const generation = ++marketRequest, slot = game.active
  marketLoading.value = true
  marketError.value = ''
  try {
    const result = await getJSON('/api/city/market')
    if (generation !== marketRequest || slot !== game.active) return
    if (!result?.ok) throw new Error(result?.error || '东市货单读取失败')
    market.value = Array.isArray(result.goods) ? result.goods : []
  } catch (error) {
    if (generation === marketRequest && slot === game.active) {
      market.value = []
      marketError.value = error.message || '东市货单读取失败'
    }
  } finally {
    if (generation === marketRequest && slot === game.active) marketLoading.value = false
  }
}
async function loadEconomy() {
  const generation = ++economyRequest, slot = game.active
  loadError.value = ''
  try {
    const result = await getJSON('/api/city/economy')
    if (generation !== economyRequest || slot !== game.active) return
    if (!result.ok) throw new Error(result.error || '京城账册读取失败')
    money.value = result.money
    warehouse.value = result.warehouse
    inn.value = result.inn
    visitors.value = Array.isArray(result.visitors) ? result.visitors : []
    if (returning && route.query.slot === game.active && route.query.person && route.query.panel === 'inn') {
      await nextTick()
      if (generation === economyRequest) document.getElementById('inn-guest-' + route.query.person)?.focus()
    }
    returning = false
  } catch (error) {
    if (generation !== economyRequest || slot !== game.active) return
    loadError.value = error.message || '京城账册读取失败'
  }
}

const subs = ref([
  { key: 'market',  name: '西市',   desc: '采买 · 珍宝',   open: true },
  { key: 'east',    name: '东市',   desc: '商铺 · 贸易',   open: true },
  { key: 'inn',     name: '驿馆',   desc: '外域来客 · 随从', open: true },
  { key: 'camp',    name: '军营',   desc: '驻军 · 操训',   open: true },
  { key: 'taixue',  name: '太学',   desc: '文教 · 荐才',   open: true },
  { key: 'suburb',  name: '郊外',   desc: '围猎 · 历练',   open: true },
  { key: 'ferry',   name: '云湖渡', desc: '渡口 · 来客',   open: true },
  { key: 'yuxiaoji',name: '玉销记', desc: '珠翠 · 奇珍',   open: true },
  // 京城补缺（原版截图对照）：直达口谕版
  { key: 'lifo',    name: '礼佛寺', desc: '礼佛 · 祈福',   open: true },
  { key: 'lihua',   name: '梨花苑', desc: '曲艺 · 游赏',   open: true },
  { key: 'yipinlou',name: '一品楼', desc: '雅集 · 名士',   open: true },
])

// 京城子场合均使用项目已有场景图与实时账册，不再把驿馆假写成情报任务。
const subPanel = ref(null)

const SUB_DETAIL = {
  market: { head: '西市 · 采买', body: '选择货品后奏请采买。朱批后从国库扣款，货品写入内库，受现银与货仓空位限制。', go: '/xishi', goLabel: '亲赴西市（见闻）' },
  east:   { head: '东市 · 商铺', body: '选择已入库货品出售。买卖价格与库存以当前存档为准，成交须经御批。', go: '/dongshi', goLabel: '亲赴东市（见闻）' },
  inn:    { head: '驿馆 · 外域来客', body: '每十二个游戏回合可接纳一位外域学者。御批后正式收入随从府，并记下次来客时刻。驿馆不收费用。', go: '/yiguan', goLabel: '亲至驿馆（见闻）' },
  camp:   { head: '军营 · 操训', body: '查阅各城驻军，调兵补充军团，或召兵部尚书问话。', go:'/map', goLabel:'检阅军团与补兵', direct: { role: 'bingbu', say: '朕至军营阅操，京营兵马操练如何' } },
  taixue: { head: '太学 · 荐才', body: '荐任新科进士或其他朝臣，也可召丞相问话。', go:'/court?panel=libu', goLabel:'入吏部荐才', direct: { role: 'chancellor', say: '朕幸太学，可有可荐之才否' } },
  suburb: { head: '郊外 · 历练', body: '围猎演武、皇子历练。直达丞相询历练之议。', go: '/suburb', goLabel: '亲赴郊外（见闻）', direct: { role: 'chancellor', say: '朕欲幸郊外围猎，皇子历练可有章程' } },
  lifo:   { head: '礼佛寺 · 祈福', body: '上香礼佛、祈福禳灾。直达司礼监问佛事。', direct: { role: 'taijian', say: '朕欲幸礼佛寺上香祈福，可齐备否' } },
  lihua:  { head: '梨花苑 · 曲艺', body: '听曲赏艺、微服游赏。直达司礼监问曲艺。', direct: { role: 'taijian', say: '梨花苑近日曲艺如何？朕欲微服一观' } },
  yipinlou:{ head: '一品楼 · 雅集', body: '名士雅集、论诗品画。直达丞相问名士。', go: '/yipinlou', goLabel: '亲赴一品楼（见闻）', direct: { role: 'chancellor', say: '一品楼近日可有名士雅集' } },
  ferry:  { head: '云湖渡 · 津渡', body: '渡口舟楫、四方来客。', go: '/yunhudu', goLabel: '亲至云湖渡（见闻）' },
  yuxiaoji:{ head: '玉销记 · 奇珍', body: '脂粉珠翠、奇珍小店。', go: '/yuxiaoji', goLabel: '亲至玉销记（见闻）' },
}
// 原版 cd_caiMaiShiChang__goods 货品单价（两）
const GOODS = [
  { id: 1, name: '糕点', cost: 30 }, { id: 2, name: '茶叶', cost: 100 },
  { id: 3, name: '酒', cost: 220 }, { id: 4, name: '字画', cost: 460 },
  { id: 5, name: '瓷器', cost: 831 }, { id: 6, name: '工艺品', cost: 1212 },
]
subs.value.forEach(s => { if (SUB_DETAIL[s.key]) s.open = true })
watch(() => game.active, () => {
  visitors.value = []
  money.value = warehouse.value = inn.value = null
  market.value = []
  marketError.value = ''
  marketLoading.value = false
  marketRequest++
  innOpen.value = marketOpen.value = sellOpen.value = false
  selectedSale.value = null
  returning = false
  if (route.query.panel === 'east') loadMarket()
})
watch(() => [game.active, game.activeSave?.rev], loadEconomy, { immediate: true })

function enter(s) {
  if (!s.open) return
  subPanel.value = { key: s.key, ...SUB_DETAIL[s.key] }
  const query = { panel: s.key }
  if (String(route.query.panel || '') !== s.key) {
    router.replace({ path: '/city', query })
  }
}
function closeSub() {
  subPanel.value = null
  if (route.query.panel) router.replace({ path: '/city', query: {} })
}

// 城市子场合作为 URL 状态保存，外出见闻和召对返回时恢复原面板。
watch(() => route.query.panel, panel => {
  const key = typeof panel === 'string' ? panel : ''
  if (key && SUB_DETAIL[key]) subPanel.value = { key, ...SUB_DETAIL[key] }
  else if (!key) subPanel.value = null
  if (key === 'east') loadMarket()
  else {
    marketRequest++
    marketLoading.value = false
  }
}, { immediate: true })

// 京城交易与驿馆事务由明确意图进入御批，保留所选货品编号与人物性别。
function buyGo(g) {
  selectedGoods.value = g
  marketOpen.value = true
}
function intelGo(sex) {
  selectedSex.value = sex
  innOpen.value = true
}
function sellGo(g) {
  selectedSale.value = g
  sellOpen.value = true
}
const buildPurchase = () => selectedGoods.value
  ? { action: 'caipan_buy', agent: 'taijian', goods_id: selectedGoods.value.id, count: 1,
      rationale: '西市采买' + selectedGoods.value.name + '一件' }
  : null
const buildInnVisitor = () => ({ action: 'yiguan_intel', agent: 'taijian', sex: selectedSex.value,
  rationale: '迎接驿馆外域来客入随从府' })
const buildSale = () => selectedSale.value
  ? { action: 'caipan_sell', agent: 'taijian', goods_id: selectedSale.value.id, count: 1,
      rationale: '东市出售' + selectedSale.value.name + '一件' }
  : null
async function onEconomyActionSettled(event) {
  if (event?.op === 'approve') {
    await Promise.all([loadEconomy(), loadMarket()])
  }
}
function directGo(d) {
  const query = { from: 'city', say: d.say, entry: 'direct', slot: game.active }
  const panel = subPanel.value?.key || route.query.panel
  if (typeof panel === 'string' && panel) query.panel = panel
  router.push({ path: '/chat/' + d.role, query })
}
</script>

<style scoped>
.scene-page { height: 100%; min-height: 0; display: flex; flex-direction: column;
  color: var(--ink); font-family: var(--font-song, "STSong", serif); }

.topbar { display: flex; align-items: center; gap: 1rem; padding: .5rem 1.2rem; }

.back { color: var(--ink-dim); text-decoration: none; } .back:hover { color: var(--jin); }
.title { font-size: 1.1rem; letter-spacing: .2em; color: var(--jin); }
.body { flex: 1; padding: 1rem 1.6rem; overflow-y: auto;
  display: flex; flex-direction: column; }
.tip { color: var(--ink-dim); font-size: .82rem; margin-bottom: .8rem;
  text-shadow: 0 1px 6px rgba(0,0,0,.9); }
/* 京城诸处：底部半透明浮窗，露出背后的京城画面
   （旧版 90% 不透明 + 大内边距，九宫格铺满上半屏把图盖死了） */
.subs { margin-top: auto; display: grid; grid-template-columns: repeat(3, 1fr);
  gap: .7rem; padding-bottom: .6rem; max-width: 1080px; width: 100%;
  align-self: center; }
.sub { position: relative; display: flex; flex-direction: column; align-items: center;
  justify-content: center; gap: .16rem; padding: .62rem .8rem; cursor: pointer;
  font-family: inherit; text-align: center;
  background: linear-gradient(180deg, rgba(40,44,48,.52), rgba(16,19,22,.66));
  backdrop-filter: blur(2px);
  border: 1px solid rgba(201,164,92,.32); border-radius: 4px;
  transition: border-color .18s ease, background .18s ease, transform .18s ease; }
.sub:hover:not(.off) {
  transform: translateY(-2px);
  background: linear-gradient(180deg, rgba(58,62,68,.72), rgba(24,28,32,.80));
}
.sub:hover:not(.off) { border-color: var(--jin); }
.sub.off { opacity: .42; cursor: default; }
.sub-name { font-size: 1.02rem; letter-spacing: .18em; color: var(--jin);
  text-shadow: 0 1px 6px rgba(0,0,0,.9); }
.sub.off .sub-name { color: var(--ink-dim); }
.sub-desc { font-size: .78rem; color: var(--ink-dim); }
.soon { position: absolute; bottom: .5rem; font-size: .7rem; color: var(--ink-dim);
  border: 1px solid rgba(232,221,200,.2); padding: .05rem .5rem; border-radius: 2px; }
.sub-panel { margin-bottom: 1.2rem; padding: .9rem 1.1rem;
  background: rgba(30,34,40,.85); border: 1px solid rgba(201,164,92,.4); border-radius: 4px; }
.sub-panel-head { display: flex; justify-content: space-between; align-items: center;
  color: var(--jin); letter-spacing: .2em; margin-bottom: .5rem; }
.sub-close { background: none; border: none; color: var(--ink-dim); cursor: pointer; font-family: inherit; }
.sub-close:hover { color: var(--jin); }
.sub-panel-body { color: var(--ink-dim); font-size: .88rem; line-height: 1.7; }
.goods { display: flex; gap: .6rem; flex-wrap: wrap; margin-top: .6rem; }
.visitor-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: .7rem; margin-top: .9rem; }
.visitor-card { min-width: 0; min-height: 138px; display: grid; grid-template-columns: 76px minmax(0, 1fr) auto; align-items: center; gap: .8rem; padding: .55rem .8rem; color: var(--ink); text-decoration: none; background: rgba(19,22,24,.76); border: 1px solid rgba(201,164,92,.32); border-radius: 4px; }
.visitor-card:hover { border-color: var(--jin); background: rgba(28,31,34,.92); }
.visitor-card :deep(.portrait) { height: 118px; width: 76px; }
.visitor-info { min-width: 0; display: flex; flex-direction: column; gap: .4rem; }
.visitor-info strong { color: var(--jin); font-size: 1rem; }
.visitor-info small { color: var(--ink-dim); line-height: 1.55; }
.visitor-action { color: var(--jin-dim); white-space: nowrap; }
.goods-btn {
  background: rgba(40,44,48,.9); color: var(--jin-dim);
  border: 1px solid rgba(201,164,92,.4); border-radius: 3px;
  padding: .4rem 1rem; font-family: inherit; font-size: .85rem; cursor: pointer;
}
.goods-btn:hover { color: var(--jin); border-color: var(--jin); }
.goods-btn.go { text-decoration: none; color: var(--jin); }

/* 江湖线三入口：与上方京城诸处同排布，但用青灰底区分「城外事」 */
.jianghu { display: grid; grid-template-columns: repeat(3, 1fr); gap: .7rem;
  max-width: 1080px; width: 100%; align-self: center; margin: .55rem 0 .4rem; }
.jh { display: flex; flex-direction: column; align-items: center; gap: .16rem;
  padding: .5rem .8rem; cursor: pointer; font-family: inherit; text-align: center;
  background: linear-gradient(180deg, rgba(28,38,46,.52), rgba(12,18,24,.68));
  backdrop-filter: blur(2px);
  border: 1px solid rgba(120,168,201,.3); border-radius: 4px;
  transition: border-color .18s ease, background .18s ease, transform .18s ease; }
.jh:hover { transform: translateY(-2px); border-color: rgba(150,196,225,.75);
  background: linear-gradient(180deg, rgba(40,54,64,.72), rgba(18,26,34,.82)); }
.jh .sub-name { font-size: .98rem; letter-spacing: .18em; color: #a8c6dc;
  text-shadow: 0 1px 6px rgba(0,0,0,.9); }
.jh .sub-desc { font-size: .76rem; color: var(--ink-dim); }
.city .scene-fold { max-width:1080px; align-self:center; }
.city-streets { margin-top:auto; margin-bottom:10px; }
.city .subs,.city .jianghu { margin:0; grid-template-columns:repeat(3,minmax(0,1fr)); padding-bottom:0; }
.city .sub,.city .jh,.city .goods-btn,.city .sub-close { min-height:44px; }
@media(max-width:600px) {
  .city .subs { grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; }
  .city .jianghu { gap:8px; }
  .city .jh { padding:10px 4px; }
  .city .jh .sub-name { font-size:14px; letter-spacing:.04em; }
  .city .jh .sub-desc { display:none; }
}
</style>
