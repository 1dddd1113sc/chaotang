<template>
  <div class="scene-page" :style="{ '--bg': `url('${sceneUrl('city')}')` }">
    <header class="topbar">
      <router-link to="/city" class="back">‹ 回京城</router-link>
      <span class="title">江湖 · 风闻</span>
      <EmperorStats />
      <MemorialDesk />
    </header>
    <div class="body">
      <p class="tip">
        百晓生按月播报江湖消息。传闻尚待查证，点选有名册凭据的人物可查看近况。
      </p>
      <p v-if="loadError" class="load-error" role="alert">
        {{ loadError }}
        <button type="button" class="retry" @click="load">重新读取</button>
      </p>

      <div class="panel">
        <div class="panel-head">
          已在册的传闻
          <span class="ph-sub">{{ rumors.length }} 条</span>
        </div>
        <div class="rumors">
          <article v-for="(entry, i) in rumors" :key="entry.index" class="rumor">
            <span class="r-idx">{{ i + 1 }}</span>{{ entry.text }}
            <div v-if="!entry.people?.length" class="note">未记人物编号，无法核实身份。</div>
            <template v-for="p in entry.people" :key="p.id">
              <button v-if="verified(p)" type="button" class="person" :disabled="loading || !!loadError"
                      @click="inspect(p, i, $event)">查看{{ p.name }} · {{ p.id }}</button>
              <div v-else class="note">{{ p.name }} · {{ p.status || '身份待核' }}　最后近况：{{ p.last || entry.text }}</div>
            </template>
          </article>
        </div>
        <p v-if="loading" class="note" role="status">正在听取江湖风闻…</p>
        <p v-else-if="!loadError && !rumors.length" class="note">江湖上暂时风平浪静。</p>
      </div>

      <div class="panel">
        <div class="panel-head">
          拟一则
          <button class="abtn" :disabled="loading" @click="roll">另拟一则</button>
        </div>
        <p v-if="sample" class="rumor sample"><span class="r-idx">拟</span>{{ sample }}</p>
        <p v-else-if="!loading && !loadError" class="note">暂无可拟的传闻。</p>
        <p class="note">
          预览不入册。过月后，百晓生才会记下当月传闻。
        </p>
      </div>
    </div>
    <GameDialog :model-value="!!detail" title="江湖人物" @update:model-value="detail=null">
      <template v-if="detail">
        <strong>{{ detail.name }} · 名册第 {{ detail.id }} 号</strong>
        <p v-for="field in ['门派','职务','称号','武林等级','名望','入朝态度']" :key="field">
          {{ field }}　{{ detail.profile[field] ?? '未载' }}
        </p>
      </template>
      <template #footer><button class="ui-btn" @click="detail=null">返回第 {{ origin }} 条传闻</button></template>
    </GameDialog>
  </div>
</template>

<script setup>
import { ref, onBeforeUnmount, watch } from 'vue'
import GameDialog from '../components/GameDialog.vue'
import { useGameSession } from '../game-session'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import { getJSON, sceneUrl } from '../api'

const rumors = ref([])
const game = useGameSession()
const detail = ref(null), origin = ref(0)
function verified(p) {
  return !p.status && Number.isSafeInteger(p.id) && p.id > 0 && p.name && p.profile?.id === p.id && p.profile.姓名 === p.name
}
function inspect(p, index, event) {
  event.currentTarget.focus({ preventScroll:true })
  origin.value = index + 1
  detail.value = p
}
const sample = ref('')
const loading = ref(true)
const loadError = ref('')
let loadSequence = 0
let alive = true

function errorText(e) { return e?.message || String(e || '未知错误') }

async function load() {
  const sequence = ++loadSequence
  loading.value = true
  loadError.value = ''
  try {
    const j = await getJSON('/api/state/rumors')
    if (!alive || sequence !== loadSequence) return
    rumors.value = j.entries ?? (j.rumors || []).map((text,index) => ({text,index}))
    sample.value = j.sample || ''
  } catch (e) {
    if (alive && sequence === loadSequence) {
      loadError.value = '江湖风闻读取失败：' + errorText(e)
    }
  } finally {
    if (alive && sequence === loadSequence) loading.value = false
  }
}
async function roll() { if (!loading.value) await load() }
watch([() => game.active, () => game.activeSave?.rev], () => {
  detail.value = null
  rumors.value = []
  sample.value = ''
  load()
}, { immediate:true })
onBeforeUnmount(() => { alive = false; loadSequence++ })
</script>

<style scoped>
.scene-page { height: 100%; min-height: 0; display: flex; flex-direction: column;
  color: var(--ink); font-family: var(--font-song, "STSong", serif); }

.topbar { display: flex; align-items: center; gap: 1rem; padding: .5rem 1.2rem; }

.back { color: var(--ink-dim); text-decoration: none; } .back:hover { color: var(--jin); }
.title { font-size: 1.1rem; letter-spacing: .2em; color: var(--jin); }
.body { flex: 1; padding: 1rem 1.6rem; overflow-y: auto; }
.tip { color: var(--ink); font-size: .85rem; margin-bottom: 1rem; line-height: 1.7;
  padding: .5rem .75rem; background: rgba(24,20,16,.7);
  border: 1px solid rgba(201,164,92,.22); border-radius: 4px;
  backdrop-filter: blur(4px); }
.person { display:block; min-height:44px; margin:.4rem 0; padding:0 .75rem; color:var(--jin); font:inherit;
  background:#30271c; border:1px solid #80643a; border-radius:4px; cursor:pointer; }
.person:focus-visible { outline:2px solid var(--jin); outline-offset:2px; }
.load-error { color: #efb4a2; font-size: .82rem; line-height: 1.8; margin: -.4rem 0 1rem; }
.retry { margin-left: .5rem; background: rgba(201,164,92,.12); color: var(--jin);
  border: 1px solid rgba(201,164,92,.42); border-radius: 3px; padding: .15rem .6rem;
  font: inherit; cursor: pointer; }
.retry:hover { border-color: var(--jin); }

.panel { background: rgba(30,24,18,.55); backdrop-filter: blur(6px); border: 1px solid rgba(201,164,92,.28);
  border-radius: 4px; padding: .85rem 1.1rem; margin-bottom: 1rem; }
.panel-head { display: flex; align-items: center; gap: .9rem; color: var(--jin);
  letter-spacing: .15em; margin-bottom: .6rem; }
.ph-sub { color: var(--ink-dim); font-size: .76rem; }
.abtn { margin-left: auto; background: linear-gradient(180deg, #6e2a4a, #4a1a30);
  color: #f3e6c8; border: 1px solid rgba(201,164,92,.5); border-radius: 3px;
  padding: .26rem .9rem; font-family: inherit; letter-spacing: .12em;
  cursor: pointer; font-size: .8rem; }
.abtn:hover { border-color: var(--jin); }
.abtn:disabled { opacity: .45; cursor: default; }

.rumor { color: var(--ink); font-size: .9rem; line-height: 1.9;
  padding: .3rem 0; border-bottom: 1px dashed rgba(201,164,92,.12); }
.rumor.sample { color: var(--jin-dim); }
.r-idx { display: inline-block; min-width: 1.6em; color: var(--ink-dim);
  font-size: .74rem; }
.note { color: var(--ink-dim); font-size: .75rem; margin-top: .6rem; line-height: 1.7; }
</style>
