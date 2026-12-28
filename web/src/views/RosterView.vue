<template>
  <div class="roster">
    <header class="head">
      <h1>花名册</h1>
      <router-link to="/palace" class="to-court">‹ 回紫禁城</router-link>
      <span class="total">共 {{ total }} 人</span>
      <input v-model="q" @input="onSearch" placeholder="检索姓名…" class="search" />
    </header>

    <div class="grid">
      <router-link v-for="r in rows" :key="`${game.active}:${r.id}:${r.icon}`" class="card"
           :id="'roster-' + r.id" :to="{ path: '/chat/' + encodeURIComponent('role:' + r.id), query: { from: 'roster', slot: game.active, q, page, person: r.id } }" :aria-label="'召见' + r.name + ' · ' + (r.title || '名册') + ' · ' + r.id">
        <div class="icon-wrap">
          <Portrait :candidates="portraitCandidates(r.id, r.icon)" :name="r.name" />
        </div>
        <div class="meta">
          <div class="name">{{ r.name }}</div>
          <div class="office">{{ r.title || r.zhiwu || '在册人物' }} · {{ r.id }}</div>
          <div v-if="r.zhongcheng != null || r.yexin != null" class="bars">
            <span class="b">忠 {{ r.zhongcheng ?? '?' }}</span>
            <span class="b">野 {{ r.yexin ?? '?' }}</span>
          </div>
        </div>
      </router-link>
    </div>

    <div class="pager">
      <button :disabled="loading || page <= 1" @click="go(page - 1)">‹ 前</button>
      <span>第 {{ page }} 页</span>
      <button :disabled="loading || page * size >= total" @click="go(page + 1)">后 ›</button>
    </div>
    <p v-if="error" role="alert">{{ error }} <button type="button" @click="load">重读名册</button></p>
  </div>
</template>

<script setup>
import { ref, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useRoute } from 'vue-router'
import { getJSON, portraitCandidates } from '../api'
import { useGameSession } from '../game-session'
import Portrait from '../components/Portrait.vue'

const game = useGameSession()
const route = useRoute()
let restorePerson = null
const rows = ref([])
const total = ref(0)
const page = ref(1)
const size = 24
const q = ref('')
const loading = ref(false)
const error = ref('')
let timer = null
let request = 0
let disposed = false

async function load() {
  const generation = ++request
  const slot = game.active
  loading.value = true
  error.value = ''
  const url = `/api/roles?page=${page.value}&size=${size}` +
    (q.value ? `&q=${encodeURIComponent(q.value)}` : '')
  try {
    const result = await getJSON(url)
    if (disposed || generation !== request || slot !== game.active) return
    if (result.save_slot && result.save_slot !== slot) {
      rows.value = []
      total.value = 0
      throw new Error('存档已切换，请重读名册。')
    }
    rows.value = result.rows || []
    total.value = result.total || 0
    if (restorePerson != null) {
      await nextTick()
      if (disposed || generation !== request) return
      document.getElementById('roster-' + restorePerson)?.focus()
      restorePerson = null
    }
  } catch (failure) {
    if (!disposed && generation === request) error.value = '名册暂未送达，' + failure.message
  } finally { if (!disposed && generation === request) loading.value = false }
}
function onSearch() {
  clearTimeout(timer)
  timer = setTimeout(() => { page.value = 1; load() }, 250)
}
function go(p) { page.value = p; load() }
watch(() => [game.active, game.activeSave?.rev], ([slot], [previousSlot]) => {
  clearTimeout(timer)
  if (slot !== previousSlot) { rows.value = []; page.value = 1; q.value = ''; restorePerson = null; restoreQuery() }
  load()
})
function restoreQuery() {
  const query = route.query
  if (!game.active || query.slot !== game.active) return
  q.value = typeof query.q === 'string' ? query.q : ''
  if (query.person && Number.isSafeInteger(Number(query.page)) && Number(query.page) > 0) {
    page.value = Number(query.page)
    restorePerson = query.person
  }
}
onMounted(() => {
  restoreQuery()
  load()
})
onBeforeUnmount(() => { disposed = true; request++; clearTimeout(timer) })
</script>

<style scoped>
.roster { height: 100%; min-height: 0; overflow-y: auto; padding: 1.2rem 1.6rem; }
.head { display: flex; align-items: baseline; gap: 1rem; margin-bottom: 1rem; }
h1 { font-size: 1.4rem; color: var(--jin); letter-spacing: .3em; }
.total { color: var(--ink-dim); }
.to-court {
  font-size: .9rem; border: 1px solid rgba(201,164,92,.4);
  border-radius: 3px; padding: .15rem .7rem;
}
.to-court:hover { border-color: var(--jin); }
.search {
  margin-left: auto; background: var(--xuan2); color: var(--ink);
  border: 1px solid rgba(201,164,92,.4); border-radius: 3px;
  padding: .4rem .8rem; font-family: inherit; width: 12rem;
}
.grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: .8rem;
}
.card {
  display: block; text-decoration: none;
  background: var(--xuan2); border: 1px solid rgba(201,164,92,.22);
  border-radius: 4px; padding: .7rem; cursor: pointer;
  transition: border-color .2s, transform .2s;
  text-align: center;
}
.card:hover { border-color: var(--jin); transform: translateY(-2px); }
.icon-wrap {
  height: 110px; display: flex; align-items: center; justify-content: center;
  background: #100c08; border-radius: 3px; overflow: hidden; margin-bottom: .5rem;
}
.icon-wrap :deep(.portrait) { height:100%; }
.name { font-size: 1rem; color: var(--ink); }
.office { font-size: .8rem; color: var(--jin-dim); margin: .15rem 0; }
.bars { display: flex; justify-content: center; gap: .6rem; }
.b { font-size: .72rem; color: var(--ink-dim); }
.pager { display: flex; justify-content: center; gap: 1rem; margin: 1.2rem 0; align-items: center; }
.pager button {
  background: var(--xuan2); color: var(--ink); border: 1px solid rgba(201,164,92,.4);
  padding: .3rem 1rem; cursor: pointer; font-family: inherit; border-radius: 3px;
}
.pager button:disabled { opacity: .35; cursor: default; }
@media(max-width:650px) { .roster { padding:12px; }.head { align-items:center; flex-wrap:wrap; gap:8px; }.head h1 { margin:0; }.search { width:100%; margin:0; min-height:44px; }.grid { grid-template-columns:repeat(2,minmax(0,1fr)); }.pager button { min-height:44px; } }
</style>
