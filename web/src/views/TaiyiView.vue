<template>
  <div class="scene-page" :style="{ '--bg': `url('${sceneUrl('library')}')` }">
    <header class="topbar">
      <router-link to="/palace" class="back">‹ 回紫禁城</router-link>
      <span class="title">太医院 · 医药</span>
      <EmperorStats />
      <MemorialDesk />
    </header>
    <div class="body">
      <p class="tip">太医院场合 —— 出诊治病、征召御医、炼丹炉火。出诊经朱批准奏后写入本档；征召会真实增补一名御医。二者均推进一个时辰，炼丹仅立御批指引。</p>
      <div v-if="notice" class="notice" :class="{ rejected: noticeKind === 'reject' }" role="status" aria-live="polite">
        <span>{{ notice }}</span>
        <button type="button" class="notice-x" aria-label="关闭提示" @click="notice=''">×</button>
      </div>
      <div v-if="loadError" class="err" role="alert">
        {{ loadError }}
        <button type="button" class="link-btn" @click="refresh">重新读取</button>
      </div>
      <div class="panel">
        <div class="panel-head">出诊 · 治病
          <span class="status-chip">{{ patients.length ? patients.length + ' 人抱恙' : '目下平安' }}</span>
        </div>
        <p class="row"><span>治愈率按医术等级与病级查表（病级 4 最高 60%）；24 回合过期。臣工染恙、宫中疫病皆可遣医</span></p>
        <div class="btns">
          <button class="abtn" :disabled="!patients.length || !taiyis.length"
                  :title="!patients.length ? '目下无人在病中' : (!taiyis.length ? '太医院无人在值' : '')"
                  @click="chuzhenOpen=true">{{ patients.length && taiyis.length ? '遣医出诊' : '暂无可派' }}</button>
        </div>
      </div>
      <div class="panel">
        <div class="panel-head">征召御医 <span class="row inline-count">现有 {{ taiyiCount==null?'…':taiyiCount }}/10</span></div>
        <p class="row"><span v-if="taiyiCount!=null && taiyiCount>=10">太医院已满十人，须待缺员再行征召。</span>
          <span v-else>征民间良医入院备用，御批后生成一名太医入册。</span></p>
        <div class="btns">
          <button class="abtn" :disabled="taiyiCount==null || taiyiCount>=10"
                  @click="zhaomuOpen=true">{{ taiyiCount!=null && taiyiCount>=10 ? '已满员' : '征召御医' }}</button>
        </div>
      </div>
      <div class="panel">
        <div class="panel-head">炼丹 · 炉火 <span class="status-chip guide">御批指引</span></div>
        <p class="row"><span>青炉房炼制丹药；中毒(lv999)无解，慎服</span></p>
        <div class="btns"><button class="abtn" @click="lianyaoOpen=true">开炉炼丹</button></div>
      </div>

      <DirectAction v-model="chuzhenOpen" title="太医院 · 出诊" :build-intent="buildChuzhen"
                    @settled="onSettled">
        <div class="da-row"><span class="da-k">病人</span>
          <span class="picklist">
            <button v-for="p in patients" :key="p.id" class="pick"
                    :class="{on: patientId===p.id}" @click="patientId=p.id">
              {{ p.name }}<template v-if="p.blv"> · 病{{ p.blv }}级</template>
            </button>
            <span v-if="!patients.length" class="note">目下无人在病中</span>
          </span></div>
        <div class="da-row"><span class="da-k">御医</span>
          <span class="picklist">
            <button v-for="t in taiyis" :key="t.id" class="pick"
                    :class="{on: taiyiId===t.id}" @click="taiyiId=t.id">
              {{ t.name }} · 医术{{ t.lv }}级
            </button>
            <span v-if="!taiyis.length" class="note">太医院无人在值</span>
          </span></div>
        <p class="note">治愈率查原版表：医术等级 × 病级（病级4 最高 60%）；24 回合过期。</p>
      </DirectAction>
      <DirectAction v-model="zhaomuOpen" title="太医院 · 征召御医" :build-intent="buildZhaomu"
                    @settled="onSettled">
        <div class="da-row"><span class="da-k">现御医</span><span>{{ taiyiCount==null?'…':taiyiCount }}/10</span></div>
        <p class="note">征民间良医入院备用；朱批后真实生成一名太医入册，上限十人。</p>
      </DirectAction>
      <DirectAction v-model="lianyaoOpen" title="青炉房 · 炼丹" :build-intent="buildLianyao"
                    @settled="onSettled">
        <div class="da-row"><span class="da-k">品级</span>
          <span class="picklist">
            <button v-for="l in [1,2,3,4,5]" :key="l" class="pick" :class="{on:danLv===l}" @click="danLv=l">lv{{l}}</button>
          </span></div>
        <p class="note">丹药有风险；中毒(zhongdu>0)无清毒手段。当前朱批生成青炉房办理指引，不自动炼制或推进时辰。</p>
      </DirectAction>
    </div>
  </div>
</template>

<script setup>
import { ref, watch } from 'vue'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import DirectAction from '../components/DirectAction.vue'
import { getJSON, sceneUrl } from '../api'
import { useGameSession } from '../game-session'

const game = useGameSession()
const chuzhenOpen = ref(false), zhaomuOpen = ref(false), lianyaoOpen = ref(false)
const patientId = ref(null), taiyiId = ref(null), danLv = ref(1), taiyiCount = ref(null)
const notice = ref(''), noticeKind = ref('approve'), loadError = ref('')
// 病人表 / 太医表：原版 showChuZhenUI 直接列 getIllList() 让人点选，从不需要手填 id。
const patients = ref([])
const taiyis = ref([])
let refreshSeq = 0
const buildChuzhen = () => (patientId.value && taiyiId.value)
  ? { action:'chuzhen', agent:'taijian', target_role:patientId.value, taiyi:taiyiId.value,
      rationale:'遣御医出诊' }
  : null
const buildZhaomu = () => ({ action:'zhaomu_taiyi', agent:'taijian', rationale:'征召民间良医入太医院' })
const buildLianyao = () => ({ action:'lianyao', agent:'taijian', level:danLv.value, rationale:'青炉房开炉炼丹' })

async function refresh(){
  const seq = ++refreshSeq
  loadError.value = ''
  try {
    const j = await getJSON('/api/state/ill')
    if (seq !== refreshSeq) return
    if (j?.ok === false || j?.error) throw new Error(j.reason || j.error || '太医院名册读取失败')
    const rows = (j && j.roles) || []
    // 病人：`shengbing` 是 int（>0 即患病），病级在 `bingLv`
    patients.value = rows
      .filter(r => typeof r.shengbing === 'number' && r.shengbing > 0)
      .map(r => ({ id: r.id, name: r.name, blv: r.bingLv || 0 }))
    // 御医：ROLE_TYPE.TAI_YI = **5**（不是 9，9 是内廷）；等级由 exp 反查（后端已算 yishuLv）
    taiyis.value = rows
      .filter(r => r.type === 5)
      .map(r => ({ id: r.id, name: r.name, lv: r.yishuLv ?? 0 }))
    if (!patients.value.find(p => p.id === patientId.value)) patientId.value = patients.value[0]?.id ?? null
    if (!taiyis.value.find(t => t.id === taiyiId.value)) taiyiId.value = taiyis.value[0]?.id ?? null
    taiyiCount.value = taiyis.value.length
  } catch (e) {
    if (seq !== refreshSeq) return
    loadError.value = '太医院名册暂未送达：' + (e?.message || '读取失败')
  }
}

function describeSettlement(applied) {
  const settlement = applied?.['结算']
  const hiddenKeys = new Set(['时辰', '跨天', '月结', '晕倒台词'])
  const details = settlement && typeof settlement === 'object'
    ? Object.entries(settlement)
      .filter(([key, value]) => !hiddenKeys.has(key) && value != null)
      .map(([key, value]) => typeof value === 'object' ? JSON.stringify(value) : `${key}：${value}`)
    : []
  const main = details.length ? details.join(' · ') : (applied?.['御批指引'] || '御批已准')
  const parts = [main]
  if (settlement?.['晕倒台词']) parts.push(`晕倒：${settlement['晕倒台词']}`)
  if (settlement?.['时辰']) parts.push(`时辰：${settlement['时辰']}`)
  if (settlement?.['跨天']) parts.push(settlement['跨天'])
  else if (applied?.action === 'lianyao') parts.push('御批指引不自动推进时辰')
  return parts.join(' · ')
}

async function onSettled(ev) {
  if (!ev || ev.op === 'retry') return
  noticeKind.value = ev.op
  if (ev.op === 'approve') {
    const applied = ev.resp?.applied?.[0] || {}
    notice.value = describeSettlement(applied)
  } else {
    notice.value = '御批已驳，太医院账册未作改动。'
  }
  await refresh()
}

watch(() => [game.active, game.activeSave?.rev], refresh, { immediate: true })
</script>

<style scoped>
.scene-page { height: 100vh; display: flex; flex-direction: column;
  color: var(--ink); font-family: var(--font-song, "STSong", serif); }

.topbar { display: flex; align-items: center; gap: 1rem; padding: .5rem 1.2rem; }

.back { color: var(--ink-dim); text-decoration: none; } .back:hover { color: var(--jin); }
.title { font-size: 1.1rem; letter-spacing: .2em; color: var(--jin); }
.body { flex: 1; padding: 1.4rem 1.6rem; overflow-y: auto; }
.tip { color: var(--ink-dim); font-size: .85rem; margin-bottom: 1.2rem; }
.panel { background: rgba(30,24,18,.58); backdrop-filter: blur(6px); border: 1px solid rgba(201,164,92,.3);
  border-radius: 4px; padding: .9rem 1.1rem; margin-bottom: 1rem; }
.panel-head { color: var(--jin); letter-spacing: .15em; margin-bottom: .6rem; font-size: 1rem; }
.panel-head { display: flex; align-items: center; justify-content: space-between; gap: .8rem; }
.row { display: flex; justify-content: space-between; padding: .3rem 0;
  color: var(--ink-dim); font-size: .88rem; border-bottom: 1px dashed rgba(201,164,92,.15); }
.row.inline-count { width: auto; margin: 0; padding: 0; border: 0; font-size: .78rem; }
.btns { display: flex; gap: .6rem; flex-wrap: wrap; margin-top: .7rem; }
.abtn { background: linear-gradient(180deg, #6e2a4a, #4a1a30); color: #f3e6c8;
  border: 1px solid rgba(201,164,92,.5); border-radius: 3px;
  padding: .4rem 1rem; font-family: inherit; letter-spacing: .15em; cursor: pointer; font-size: .85rem; }
.abtn:hover:not(:disabled) { border-color: var(--jin); }
.abtn:disabled { opacity: .42; cursor: not-allowed; }
.notice { display: flex; align-items: flex-start; justify-content: space-between; gap: 1rem;
  margin-bottom: 1rem; padding: .65rem .85rem; border: 1px solid rgba(131,177,121,.55);
  border-radius: 4px; background: rgba(67,103,62,.22); color: #dcebd3; font-size: .86rem; line-height: 1.65; }
.notice.rejected { border-color: rgba(201,164,92,.48); background: rgba(112,91,48,.2); color: #eadbb6; }
.notice-x, .link-btn { color: inherit; font-family: inherit; cursor: pointer; }
.notice-x { border: 0; background: transparent; font-size: 1.05rem; line-height: 1; padding: 0 .1rem; }
.link-btn { margin-left: .6rem; border: 0; border-bottom: 1px solid currentColor; background: transparent; padding: 0; }
.err { margin-bottom: 1rem; padding: .55rem .8rem; border: 1px solid rgba(232,115,92,.5);
  border-radius: 4px; background: rgba(120,48,35,.22); color: #f0b2a1; font-size: .85rem; }
.status-chip { flex: none; padding: .05rem .5rem; border: 1px solid rgba(131,177,121,.5);
  border-radius: 10px; color: #c5dfbd; font-size: .72rem; letter-spacing: .05em; }
.status-chip.guide { border-color: rgba(201,164,92,.5); color: #e2ca91; }
.da-row { display: flex; gap: .6rem; margin: .35rem 0; font-size: .92rem; color: var(--ink); align-items:center; }
.da-k { flex: none; width: 3.4em; color: var(--ink-dim); }
.picklist { display: inline-flex; flex-wrap: wrap; gap: .5rem; }
.pick { padding: .3rem .8rem; font-size: .82rem; cursor: pointer; font-family: inherit;
  color: var(--jin-dim); background: transparent; border: 1px solid rgba(201,164,92,.35); border-radius: 10px; }
.pick:hover { color: var(--jin); border-color: var(--jin); }
.pick.on { color: #14100c; background: var(--jin); border-color: var(--jin); }
.note { color: var(--ink-dim); font-size: .75rem; margin-top: .6rem; }
</style>
