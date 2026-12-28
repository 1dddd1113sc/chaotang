<template>
  <div class="scene-page" :style="{ '--bg': `url('${sceneUrl('arena')}')` }">
    <header class="topbar">
      <router-link to="/city" class="back">‹ 回京城</router-link>
      <span class="title">江湖 · 武林榜</span>
      <EmperorStats />
      <MemorialDesk />
    </header>
    <div class="body">
      <p class="tip">
        原版武林人物（职类 60）以 <code>wuLinLv</code> 分等，等级 ≥3 才有称号；
        名望 = 武+智+德+100×等级。入朝态度取自 <code>cd_bangPai.qianLi</code>。
      </p>
      <p v-if="loadError" class="load-error" role="alert">
        {{ loadError }}
        <button type="button" class="retry" @click="load">重新读取</button>
      </p>

      <div class="stats">
        <span class="stat">在册 <b>{{ dist.总数 ?? '…' }}</b> 人</span>
        <span v-for="(n, lv) in dist.等级分布 || {}" :key="lv" class="stat">
          {{ lv }} 等 <b>{{ n }}</b>
        </span>
      </div>

      <div class="panel">
        <div class="panel-head">
          人物
          <input v-model="kw" class="search" placeholder="按姓名 / 门派 / 职务筛" />
        </div>
        <table class="tbl">
          <thead>
            <tr>
              <th @click="sortBy('姓名')">姓名</th>
              <th @click="sortBy('武林等级')">等级</th>
              <th>称号</th>
              <th>门派</th>
              <th>职务</th>
              <th @click="sortBy('名望')">名望</th>
              <th>入朝态度</th>
              <th>遭遇</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="p in shown" :key="p.id">
              <td class="c-name">{{ p.姓名 }}</td>
              <td class="c-lv">{{ p.武林等级 ?? '—' }}</td>
              <td :class="{ dim: p.称号 === '—' }">{{ p.称号 }}</td>
              <td>{{ p.门派 }}</td>
              <td class="dim">{{ p.职务 }}</td>
              <td class="c-num">{{ p.名望 }}</td>
              <td>
                <span class="att" :class="'att-' + ((p.入朝态度 && p.入朝态度.等级) ?? -1)">
                  {{ p.入朝态度 ? p.入朝态度.态度 : '—' }}
                </span>
              </td>
              <td class="dim">{{ p.遭遇 }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="loading" class="note" role="status">正在读取武林名册…</p>
        <p v-else-if="!loadError && !people.length" class="note">武林榜上暂无在册人物。</p>
        <p v-else-if="!loadError && !shown.length" class="note">没有符合筛选条件的人物。</p>
        <p class="note">
          名望口径：{{ (people[0] || {}).名望口径 || '—' }}
        </p>
        <p v-if="noTitleCount" class="note">
          另有 <b>{{ noTitleCount }}</b> 人无称号。原因在数据本身：
          <code>cd_bangPai.json</code> 只收录 <code>chengHaoId</code> 0–63 共 64 条，
          而这些人的 <code>chengHaoId</code> 落在 64–110，原版表中并无对应定义，
          故如实留空、不猜。
        </p>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onBeforeUnmount, onMounted } from 'vue'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import { getJSON, sceneUrl } from '../api'

const people = ref([])
const dist = ref({})
const kw = ref('')
const sortKey = ref('名望')
const sortDesc = ref(true)
const loading = ref(true)
const loadError = ref('')
let loadSequence = 0
let alive = true

function errorText(e) { return e?.message || String(e || '未知错误') }

/** 无称号人数：chengHaoId 超出 cd_bangPai.json 收录范围（0–63）者。
 *  这是原版数据缺口，不是查询失败，故单列说明、不混进表格噪音。 */
const noTitleCount = computed(
  () => people.value.filter(p => p.称号 === '—').length)

const shown = computed(() => {
  const k = kw.value.trim()
  let out = people.value
  if (k) {
    out = out.filter(p =>
      String(p.姓名 || '').includes(k) ||
      String(p.门派 || '').includes(k) ||
      String(p.职务 || '').includes(k) ||
      String(p.称号 || '').includes(k))
  }
  const key = sortKey.value
  return [...out].sort((a, b) => {
    const va = a[key], vb = b[key]
    const na = typeof va === 'number', nb = typeof vb === 'number'
    if (na && nb) return sortDesc.value ? vb - va : va - vb
    return sortDesc.value
      ? String(vb || '').localeCompare(String(va || ''), 'zh')
      : String(va || '').localeCompare(String(vb || ''), 'zh')
  })
})

function sortBy(k) {
  if (sortKey.value === k) sortDesc.value = !sortDesc.value
  else { sortKey.value = k; sortDesc.value = true }
}

async function load() {
  const sequence = ++loadSequence
  loading.value = true
  loadError.value = ''
  try {
    const j = await getJSON('/api/state/wulin')
    if (!alive || sequence !== loadSequence) return
    people.value = j.people || []
    dist.value = j.dist || {}
  } catch (e) {
    if (alive && sequence === loadSequence) {
      loadError.value = '武林名册读取失败：' + errorText(e)
    }
  } finally {
    if (alive && sequence === loadSequence) loading.value = false
  }
}

onMounted(load)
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
.tip code { color: var(--jin-dim); font-size: .78rem; }
.load-error { color: #efb4a2; font-size: .82rem; line-height: 1.8; margin: -.4rem 0 1rem; }
.retry { margin-left: .5rem; background: rgba(201,164,92,.12); color: var(--jin);
  border: 1px solid rgba(201,164,92,.42); border-radius: 3px; padding: .15rem .6rem;
  font: inherit; cursor: pointer; }
.retry:hover { border-color: var(--jin); }

.stats { display: flex; gap: 1.1rem; flex-wrap: wrap; margin-bottom: .9rem;
  color: var(--ink-dim); font-size: .84rem; }
.stat b { color: var(--jin-dim); font-weight: normal; }

.panel { background: rgba(30,24,18,.55); backdrop-filter: blur(6px); border: 1px solid rgba(201,164,92,.28);
  border-radius: 4px; padding: .8rem 1rem; }
.panel-head { display: flex; align-items: center; gap: 1rem; color: var(--jin);
  letter-spacing: .15em; margin-bottom: .6rem; }
.search { margin-left: auto; background: rgba(12,16,20,.8); color: var(--ink);
  border: 1px solid rgba(201,164,92,.3); border-radius: 3px;
  padding: .28rem .6rem; font-family: inherit; font-size: .82rem; width: 15rem; }
.search:focus { outline: none; border-color: var(--jin); }

.tbl { width: 100%; border-collapse: collapse; font-size: .84rem; }
.tbl th { color: var(--jin-dim); font-weight: normal; text-align: left;
  padding: .4rem .5rem; border-bottom: 1px solid rgba(201,164,92,.25);
  cursor: pointer; letter-spacing: .08em; white-space: nowrap; }
.tbl th:hover { color: var(--jin); }
.tbl td { padding: .34rem .5rem; border-bottom: 1px dashed rgba(201,164,92,.1);
  color: var(--ink); }
.tbl tbody tr:hover { background: rgba(201,164,92,.06); }
.c-name { color: var(--jin-dim); }
.c-lv, .c-num { text-align: center; }
.dim { color: var(--ink-dim); }
.att { font-size: .76rem; padding: .05rem .4rem; border-radius: 2px;
  border: 1px solid rgba(232,221,200,.22); }
.att-0 { color: #7fd18a; border-color: rgba(127,209,138,.5); }
.att-1 { color: #a8d18a; }
.att-2 { color: var(--ink-dim); }
.att-3 { color: #d9a441; }
.att-4 { color: #d1746b; border-color: rgba(209,116,107,.5); }
.note { color: var(--ink-dim); font-size: .75rem; margin-top: .6rem; }
</style>
