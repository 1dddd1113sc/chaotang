<template>
  <!-- 大地图：原版 MapUI 的离线可行切片（势力分布 + 军团 + 出征闸门）。
       ⚠ 不做伪地理坐标：存档无坐标、离线资源亦无本场景地图布局（见后端 mapview.py）。 -->
  <div class="scene-page mapview" :style="{ '--bg': `url('${sceneBg}')` }">
    <header class="topbar">
      <router-link to="/palace" class="back">‹ 回紫禁城</router-link>
      <span class="title">大地图 · 山河</span>
      <EmperorStats />
      <MemorialDesk />
    </header>

    <div class="body">
      <div v-if="notice" class="notice" :class="{ rejected: noticeKind === 'reject' }" role="status" aria-live="polite">
        <span>{{ notice }}</span>
        <button type="button" class="notice-x" aria-label="关闭提示" @click="notice=''">×</button>
      </div>
      <div v-if="loadErr" class="err" role="alert">
        {{ loadErr }}
        <button type="button" class="link-btn" @click="load">重新读取</button>
      </div>
      <div v-if="!st" class="tip">{{ loading ? '载入中…' : '大地图尚未载入，请重新读取。' }}</div>

      <template v-else>
        <p class="tip">按势力查看城池与兵力。<router-link :to="dispatchRoute">赴衙门派遣御史</router-link></p>
        <InspectionStatus :order="st.inspection" :outcome="st.inspectionResult" :legacy="st.inspectionReport"
                          :turn="st.回合" :sort="sort" :slot="game.active" />
        <p v-if="route.query.city != null && !selectedCity" role="alert">未找到原城或存档已切换，请重新选城。</p>
        <!-- 总览 -->
        <div class="panel">
          <div class="panel-head">天下大势</div>
          <div class="rows">
            <div class="row"><span>本国城池</span><b>{{ st.本国.城数 }} / {{ st.天下城数 }} 城</b></div>
            <div class="row"><span>本国驻军</span><b>{{ fmtWan(st.本国.总兵力) }}</b></div>
            <div class="row"><span>本国人口</span><b>{{ fmtWan(st.本国.总人口) }}</b></div>
            <div class="row"><span>军团</span>
              <b>{{ st.军团.length }} 支（可战 {{ st.可战军团 }}）</b></div>
            <div class="row"><span>出征上限</span>
              <b>{{ st.出征上限回合 }} 轮 · 士气须 &gt; {{ st.士气下限 }}</b></div>
          </div>
        </div>

        <!-- 军团 + 出征/攻城 -->
        <div class="panel">
          <div class="panel-head">军团 · 出征</div>
          <p class="note panel-note">出征野战最多 {{ st.出征上限回合 }} 轮，双方可能全灭，城池归属不变。攻城双方约损两至四成，胜利才取城。补兵由本国城池调拨。三项各耗一时辰。</p>
          <p v-if="!st.连续战报?.length && st.上次战报" class="note">上次战报 · {{st.上次战报.战报}} · 我军 {{st.上次战报.我军}} · 守军 {{st.上次战报.守军}}</p>
          <p v-if="!st.军团.length" class="row"><span>本国暂无军团在编</span></p>
          <div v-for="a in st.军团" :key="a.id" class="army">
            <div class="army-head">
              <span class="army-name">{{ a.名 }}</span>
              <CampaignMark v-if="a.可战" label="可战" />
              <CampaignMark v-if="a.兵力 < a.上限 || !a.兵力" label="缺兵" />
              <span v-if="!a.可战" class="army-tag">{{ a.不可战因.join('；') || '不可战' }}</span>
            </div>
            <div class="rows">
              <div class="row"><span>兵力</span><b>{{ a.兵力.toLocaleString() }} / {{ a.上限.toLocaleString() }}</b></div>
              <div class="row"><span>士气 / 军心 / 训练</span><b>{{ a.士气 }} / {{ a.军心 }} / {{ a.训练 }}</b></div>
              <div class="row"><span>攻 / 防 / 移动</span><b>{{ a.攻击 }} / {{ a.防御 }} / {{ a.移动 }}</b></div>
            </div>
            <div class="btns">
              <button class="abtn" :disabled="!a.可战 || !enemyCities.length"
                      :title="!a.可战 ? a.不可战因.join('；') : (!enemyCities.length ? '天下已无敌城可攻' : '')"
                      @click="openWar(a, 'chuzheng')">出征</button>
              <button class="abtn" :disabled="!a.可战 || !enemyCities.length"
                      :title="!a.可战 ? a.不可战因.join('；') : (!enemyCities.length ? '天下已无敌城可攻' : '')"
                      @click="openWar(a, 'gongcheng')">攻城</button>
              <button class="abtn" :disabled="a.兵力 >= a.上限 || !supplyCities.length" @click="openWar(a,'reinforce')">补兵</button>
            </div>
          </div>
          <CampaignLog v-if="st.连续战报?.length" :key="game.active" :rows="st.连续战报" />
        </div>

        <!-- 势力分布 -->
        <div class="panel">
          <div class="panel-head">势力分布（按归属国）</div>
          <div class="factions">
            <button type="button" v-for="g in st.势力" :key="g.归属" class="faction" :aria-pressed="curFaction?.归属 === g.归属"
                 :class="{ own: g.本国, picked: curFaction && curFaction.归属 === g.归属 }"
                 @click="pickFaction(g)">
              <div class="faction-head">
                <span class="faction-name">{{ g.势力 }}</span>
                <span class="faction-n">{{ g.城数 }} 城</span>
              </div>
              <div class="faction-sub">兵 {{ fmtWan(g.总兵力) }} · 民 {{ fmtWan(g.总人口) }}</div>
            </button>
          </div>
        </div>

        <!-- 选中势力的城池 -->
        <div class="panel" v-if="curFaction">
          <div class="panel-head">{{ curFaction.势力 }} · 城池（{{ curFaction.城数 }}）</div>
          <div class="city-tools">
            <label>排序 <select :value="sort" @change="changeSort($event.target.value)">
              <option value="兵力">兵力从高到低</option><option value="民心">民心从低到高</option><option value="治安">治安从低到高</option>
            </select></label>
            <template v-if="selectedCity">
              <span>已选 {{ selectedCity.名 }} · 城号 {{ selectedCity.id }}</span>
              <router-link v-if="curFaction.本国" class="abtn" :to="dispatchRoute">{{ st.inspection ? '查看差遣' : '赴衙门派差' }}</router-link>
              <span v-else>该城非本国属地，无法派差。</span>
            </template>
          </div>
          <div class="cities">
            <button type="button" v-for="c in orderedCities" :key="c.id" :id="'map-city-' + c.id" class="city" :class="{ own: curFaction.本国 }"
                    :aria-pressed="selectedCity?.id === c.id" @click="selectCity(c)">
              <div class="city-name">{{ c.名 }} · 城号 {{ c.id }}</div>
              <div v-if="battleMarks.get(c.id)" class="city-line">上战 <CampaignMark :label="battleMarks.get(c.id)" /></div>
              <div class="city-line">兵 {{ fmtWan(c.兵力) }}</div>
              <div class="city-line">民心 {{ c.民心 }} · 治安 {{ c.治安 }}</div>
              <div class="city-line">人口 {{ fmtWan(c.人口) }}</div>
            </button>
          </div>
        </div>
      </template>

      <DirectAction v-model="warOpen" :title="warNames[warAct]"
                    :build-intent="buildWar" @settled="onSettled">
        <div class="da-row"><span class="da-k">军团</span><span>{{ warArmy?.名 }} · 兵 {{ warArmy?.兵力.toLocaleString() }} · 耗一时辰</span></div>
        <div class="da-row"><span class="da-k">{{ warAct === 'reinforce' ? '供兵城' : '目标城' }}</span>
          <span class="picklist">
            <button v-for="c in warCities" :key="c.id" class="pick"
                    :class="{ on: cityId === c.id }" :aria-pressed="cityId === c.id" type="button" @click="cityId = c.id">
              {{ c.名 }} · 城号 {{ c.id }} · 兵 {{ c.兵力.toLocaleString() }}
            </button>
            <span v-if="!warCities.length" class="note">暂无可选城池。</span>
          </span></div>
        <p v-if="warCity && warArmy" class="war-plan" role="status">
          已选 {{ warCity.名 }}（城号 {{ warCity.id }}）
          <template v-if="warAct === 'reinforce'">，调拨 {{ transfer.toLocaleString() }} 人。军团 {{ warArmy.兵力 }} → {{ warArmy.兵力 + transfer }}，驻军 {{ warCity.兵力 }} → {{ warCity.兵力 - transfer }}。</template>
          <template v-else>，我军 {{ warArmy.兵力.toLocaleString() }} 对守军 {{ warCity.兵力.toLocaleString() }}。</template>
        </p>
        <p v-if="warAct==='reinforce'" class="note">按缺额调拨，最多调入城内现有驻军。拨尽后该城将无兵驻守。</p>
        <p v-else-if="warAct==='chuzheng'" class="note warn">野战合并主阵，最多 {{st?.出征上限回合}} 轮。双方均有全灭风险，城池归属不变。破敌后仍须另行攻城。</p>
        <p v-if="warAct === 'gongcheng'" class="note warn">
          攻城按守军兵力和守将能力判定，胜利才取城。以下为双方战后保留兵力，人数向上取整。
          惨败 → 双方 ×0.6、城不换手、守将获功勋 +10；
          普通 → 双方 ×0.7、城归我国、守将押送京都；
          简单 → 双方 ×0.8，同样攻克。
          守军越空、守将文武越低，越容易「简单」攻克。
        </p>
      </DirectAction>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { citySort, cityQuery, sortedCities, matchCity, focusCity } from '../inspection'
import InspectionStatus from '../components/InspectionStatus.vue'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import DirectAction from '../components/DirectAction.vue'
import CampaignMark from '../components/CampaignMark.vue'
import CampaignLog from '../components/CampaignLog.vue'
import { latestBattles, transferCount } from '../campaign'
import { getJSON, sceneUrl } from '../api'
import { useGameSession } from '../game-session'

// 视觉推后：大地图先用战场旧图顶背景
const sceneBg = sceneUrl('battlefield')

const game = useGameSession()
const st = ref(null)
const loadErr = ref(''), loading = ref(false)
const curFaction = ref(null)
const route = useRoute(), router = useRouter()
const sort = computed(() => citySort(route.query.sort))
const orderedCities = computed(() => sortedCities(curFaction.value?.城 || [], sort.value))
const selectedCity = computed(() => matchCity(orderedCities.value, route.query, game.active))
const dispatchRoute = computed(() => ({ path: '/yamen', query: selectedCity.value && curFaction.value?.本国
  ? { panel: 'inspection', ...cityQuery(selectedCity.value.id, sort.value, game.active) } : { panel: 'inspection' } }))
function changeSort(value) { router.replace({ query: { ...route.query, sort: citySort(value) } }) }
function selectCity(city) { router.replace({ query: { ...route.query, ...cityQuery(city.id, sort.value, game.active) } }) }
function locateCity() {
  const group = st.value?.势力.find(g => matchCity(g.城, route.query, game.active))
  if (group) curFaction.value = group
}
watch(() => route.query.city, locateCity)
watch(() => selectedCity.value?.id, async id => {
  if (id == null) return
  await nextTick()
  if (route.path === '/map' && selectedCity.value?.id === id) focusCity(id)
})
const notice = ref(''), noticeKind = ref('approve')
let refreshSeq = 0

const warOpen = ref(false)
const warAct = ref('chuzheng')
const warArmy = ref(null)
const cityId = ref(null)

const warNames = { chuzheng: '出征', gongcheng: '攻城', reinforce: '补兵' }
const supplyCities = computed(() => (st.value?.势力.find(g => g.本国)?.城 || []).filter(c => c.兵力 > 0))
const warCities = computed(() => warAct.value === 'reinforce' ? supplyCities.value : enemyCities.value)
const warCity = computed(() => warCities.value.find(c => c.id === cityId.value))
const transfer = computed(() => transferCount(warArmy.value, warCity.value))
const battleMarks = computed(() => latestBattles(st.value?.连续战报 || []))
const enemyCities = computed(() => {
  if (!st.value) return []
  const own = st.value.势力.find(g => g.本国)
  const ownIds = new Set((own ? own.城 : []).map(c => c.id))
  const out = []
  for (const g of st.value.势力) {
    if (g.本国) continue
    for (const c of g.城) if (!ownIds.has(c.id)) out.push(c)
  }
  return out.sort((a, b) => a.兵力 - b.兵力)
})

function fmtWan(v) {
  if (v == null) return '—'
  return v >= 10000 ? (v / 10000).toFixed(1) + ' 万' : String(v)
}
function pickFaction(g) {
  curFaction.value = g
  if (!selectedCity.value && route.query.city != null) router.replace({ query: { ...route.query, city: undefined, slot: undefined } })
}
function openWar(a, act) {
  if (act !== 'reinforce' && (!a?.可战 || !enemyCities.value.length)) return
  warArmy.value = a
  warAct.value = act
  cityId.value = null
  warOpen.value = true
}
function buildWar() {
  if (!warArmy.value || !warCity.value) return null
  return {
    action: warAct.value, agent: 'bingbu',
    army_id: warArmy.value.id, city_id: cityId.value,
    rationale: `${warNames[warAct.value]} ${warArmy.value.名} → 城${cityId.value}`,
  }
}

async function load() {
  const seq = ++refreshSeq
  const keepArmyId = warArmy.value?.id ?? null
  const keepCityId = cityId.value
  const keepFaction = curFaction.value?.归属 ?? null
  loading.value = true
  loadErr.value = ''
  try {
    const j = await getJSON('/api/state/map')
    if (seq !== refreshSeq) return
    if (j && j.ok) {
      st.value = j
      curFaction.value = (keepFaction != null && j.势力.find(g => g.归属 === keepFaction))
        || j.势力.find(g => g.本国) || j.势力[0] || null
      locateCity()
      if (keepArmyId != null) {
        const nextArmy = (j.军团 || []).find(a => a.id === keepArmyId) || null
        warArmy.value = nextArmy
        cityId.value = nextArmy && warCities.value.some(c => c.id === keepCityId) ? keepCityId : null
      } else {
        cityId.value = null
      }
    } else {
      loadErr.value = (j && j.error) || '大地图读取失败'
    }
  } catch (e) {
    if (seq === refreshSeq) loadErr.value = '大地图读取失败：' + (e?.message || '请稍后重试')
  } finally {
    if (seq === refreshSeq) loading.value = false
  }
}

function describeSettlement(applied) {
  const settlement = applied?.['结算']
  const hiddenKeys = new Set(['时辰', '跨天', '月结', '晕倒台词'])
  const details = settlement && typeof settlement === 'object'
    ? Object.entries(settlement)
      .filter(([key, value]) => !hiddenKeys.has(key) && value != null && value !== '')
      .map(([key, value]) => typeof value === 'object' ? JSON.stringify(value) : `${key}：${value}`)
    : []
  const main = details.length ? details.join(' · ') : (applied?.['御批指引'] || '御批已准')
  const parts = [main]
  if (settlement?.['时辰']) parts.push(`时辰：${settlement['时辰']}`)
  if (settlement?.['跨天']) parts.push(settlement['跨天'])
  return parts.join(' · ')
}

async function onSettled(ev) {
  if (!ev || ev.op === 'retry') return
  noticeKind.value = ev.op
  if (ev.op === 'approve') {
    const applied = ev.resp?.applied?.[0] || {}
    notice.value = describeSettlement(applied)
  } else {
    notice.value = '御批已驳，军团与城池账册未作改动。'
  }
  await load()
}

watch(() => [game.active, game.activeSave?.rev], load, { immediate: true })
</script>

<style scoped>
.scene-page { height: 100%; min-height: 0; display: flex; flex-direction: column;
  color: var(--ink); font-family: var(--font-song, "STSong", serif); }

.topbar { display: flex; align-items: center; gap: 1rem; padding: .5rem 1.2rem; }

.back { color: var(--ink-dim); text-decoration: none; } .back:hover { color: var(--jin); }
.title { font-size: 1.1rem; letter-spacing: .2em; color: var(--jin); }
.body { flex: 1; padding: 1.2rem 1.6rem; overflow-y: auto; }
.tip { color: var(--ink-dim); font-size: .82rem; margin-bottom: 1rem; line-height: 1.7; }
.err { margin-bottom: 1rem; padding: .55rem .8rem; border: 1px solid rgba(232,115,92,.5);
  border-radius: 4px; background: rgba(120,48,35,.22); color: #f0b2a1; font-size: .85rem; }
.link-btn, .notice-x { color: inherit; font-family: inherit; cursor: pointer; }
.link-btn { margin-left: .6rem; border: 0; border-bottom: 1px solid currentColor; background: transparent; padding: 0; }
.notice { display: flex; align-items: flex-start; justify-content: space-between; gap: 1rem;
  margin-bottom: 1rem; padding: .65rem .85rem; border: 1px solid rgba(131,177,121,.55);
  border-radius: 4px; background: rgba(67,103,62,.22); color: #dcebd3; font-size: .86rem; line-height: 1.65; }
.notice.rejected { border-color: rgba(201,164,92,.48); background: rgba(112,91,48,.2); color: #eadbb6; }
.notice-x { border: 0; background: transparent; font-size: 1.05rem; line-height: 1; padding: 0 .1rem; }
.panel { background: rgba(30,24,18,.58); backdrop-filter: blur(6px); border: 1px solid rgba(201,164,92,.3);
  border-radius: 4px; padding: .9rem 1.1rem; margin-bottom: 1rem; }
.panel-head { color: var(--jin); letter-spacing: .15em; margin-bottom: .6rem; font-size: 1rem; }
.panel-note { margin: -.25rem 0 .65rem; }
.rows { display: flex; flex-direction: column; }
.row { display: flex; justify-content: space-between; padding: .28rem 0;
  color: var(--ink-dim); font-size: .88rem; border-bottom: 1px dashed rgba(201,164,92,.15); }
.row b { color: #f3e6c8; font-weight: normal; }
.army { border: 1px solid rgba(201,164,92,.22); border-radius: 3px;
  padding: .6rem .8rem; margin-bottom: .7rem; }
.army-head { display:flex; flex-wrap:wrap; align-items:center; gap:.6rem; margin-bottom:.3rem; overflow-wrap:anywhere; }
.army-name { color: var(--jin); letter-spacing: .1em; }
.army-tag { font-size: .74rem; color: #d98b7e; border: 1px solid rgba(139,37,26,.5);
  border-radius: 2px; padding: 0 .4rem; }
.btns { display: flex; flex-wrap:wrap; gap: .6rem; margin-top: .6rem; }
.army .abtn,.picklist .pick { min-height:44px; }
.army .abtn:focus-visible,.pick:focus-visible { outline:2px solid var(--jin); outline-offset:2px; }
.war-plan { padding:.55rem; border-left:3px solid var(--jin); background:#211914; color:#f3e6c8; overflow-wrap:anywhere; }
.da-row .note,.war-plan ~ .note,.note.panel-note { font-size:14px; }
.abtn { background: linear-gradient(180deg, #6e2a4a, #4a1a30); color: #f3e6c8;
  border: 1px solid rgba(201,164,92,.5); border-radius: 3px;
  padding: .35rem 1.1rem; font-family: inherit; letter-spacing: .15em; cursor: pointer; font-size: .85rem; }
.abtn:hover:not(:disabled) { border-color: var(--jin); }
.abtn:disabled { opacity: .4; cursor: default; }
.factions { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: .6rem; }
.faction { border: 1px solid rgba(201,164,92,.25); border-radius: 3px;
  padding: .5rem .7rem; cursor: pointer; }
.faction:hover { border-color: var(--jin); }
.faction.own { border-color: rgba(120,160,120,.55); background: rgba(120,160,120,.08); }
.faction.picked { box-shadow: inset 0 0 0 1px rgba(201,164,92,.72); }
.faction-head { display: flex; justify-content: space-between; align-items: baseline; }
.faction-name { color: var(--jin); font-size: .95rem; }
.faction-n { color: var(--ink-dim); font-size: .78rem; }
.faction-sub { color: var(--ink-dim); font-size: .76rem; margin-top: .2rem; }
.cities { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: .5rem; }
.city { border: 1px solid rgba(201,164,92,.2); border-radius: 3px; padding: .45rem .6rem; }
.city.own { border-color: rgba(120,160,120,.45); }
.city,.faction { background:transparent; font:inherit; text-align:left; cursor:pointer; }
.city-tools { display:flex; flex-wrap:wrap; align-items:center; gap:.6rem; margin-bottom:.8rem; font-size:.9rem; position:sticky; top:0; background:#241c14; padding:.5rem; z-index:1; }
.city { scroll-margin-top:9rem; }
.city-tools select,.city-tools a { min-height:44px; color:var(--ink); background:#291e15; border:1px solid var(--jin-dim); padding:.4rem; font:inherit; }
.city-tools a { display:inline-flex; align-items:center; }
.city[aria-pressed=true] { border-color:var(--jin); background:#c9a45c1c; }
.city:focus-visible,.faction:focus-visible { outline:2px solid var(--jin); outline-offset:2px; }
.city-name { color: var(--jin-dim); font-size: .92rem; margin-bottom: .15rem; }
.city-line { color: var(--ink-dim); font-size: .74rem; }
.da-row { display: flex; gap: .6rem; margin: .35rem 0; font-size: .92rem; color: var(--ink); }
.da-k { flex: none; width: 3.4em; color: var(--ink-dim); }
.picklist { display: inline-flex; flex-wrap: wrap; gap: .4rem; max-height: 12rem; overflow-y: auto; }
.pick { padding: .25rem .7rem; font-size: .8rem; cursor: pointer; font-family: inherit;
  color: var(--jin-dim); background: transparent; border: 1px solid rgba(201,164,92,.35); border-radius: 10px; }
.pick:hover { color: var(--jin); border-color: var(--jin); }
.pick.on { color: #14100c; background: var(--jin); border-color: var(--jin); }
.note { color: var(--ink-dim); font-size: .75rem; margin-top: .6rem; line-height: 1.7; }
.note.warn { color: #d8b45c; }
</style>
