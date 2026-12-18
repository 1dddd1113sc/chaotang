<template>
  <div class="scene-page" :style="{ '--bg': `url('${sceneUrl('city')}')` }">
    <header class="topbar">
      <router-link to="/city" class="back">‹ 回京城</router-link>
      <span class="title">京城 · 市井人物</span>
      <EmperorStats />
      <MemorialDesk />
    </header>
    <div class="body">
      <p class="tip">
        原版 <code>EventLockMap.jingCheng_RoleMap</code> 口径：按场景分格，每人带时段与「是否已见」。
        存档现有 <b>{{ sum.总数 ?? '…' }}</b> 人，已见 <b>{{ sum.已触发 ?? '…' }}</b>，
        分布 <b>{{ sum.场景数 ?? '…' }}</b> 处。
      </p>
      <p v-if="loadError" class="load-error" role="alert">
        {{ loadError }}
        <button type="button" class="retry" @click="load">重新读取</button>
      </p>

      <!-- 场景格：左列选场合，右列列出该处人物 -->
      <div class="layout">
        <div class="scenes">
          <button v-for="g in sum.分组 || []" :key="g.场景" class="scene-item"
                  :class="{ on: cur === g.场景 }" @click="pick(g.场景)">
            <span class="si-name">{{ g.场景名 || ('场景' + g.场景) }}</span>
            <span class="si-num">{{ g.人数 }}</span>
          </button>
          <p v-if="loading" class="note" role="status">正在读取人物与场景…</p>
          <p v-else-if="!loadError && !(sum.分组 || []).length" class="note">此处无人。</p>
        </div>

        <div class="people">
          <div class="panel-head">
            {{ curName }}
            <span class="ph-sub">{{ curList.length }} 人</span>
          </div>
          <div class="grid">
            <button v-for="(p, i) in curList" :key="i" class="person"
                    :class="{ seen: p.已触发 }" @click="talk(p)">
              <span class="p-name">{{ p.名称 || ('未知(' + p.id + ')') }}</span>
              <span class="p-meta">
                {{ p.时段 ? '夜' : '昼' }}<template v-if="p.事由"> · {{ p.事由 }}</template>
              </span>
              <span v-if="p.已触发" class="p-seen">已见</span>
            </button>
          </div>
          <p v-if="!loading && !loadError && !curList.length" class="note">此处空无一人。</p>
        </div>
      </div>

      <!-- 对话：走 /api/state/npc/<id>，对话树按 nextID 取一条可达路径 -->
      <div v-if="dlg" class="dlg">
        <div class="panel-head">
          <span class="dlg-name">{{ dlg.NPC || '路人' }}</span>
          <span v-if="dlg.说明 && dlg.说明 !== dlg.NPC" class="ph-sub">{{ dlg.说明 }}</span>
          <button class="dlg-close" @click="dlg = null">×</button>
        </div>
        <p v-if="dlg.条件 && dlg.条件.length" class="note warn">
          此对话带运行时条件（{{ dlg.条件.length }} 项），离线无法求值，仅作参考。
        </p>
        <div class="lines">
          <p v-for="l in dlg.台词 || []" :key="l.序号" class="line"
             :class="{ aside: l.说话人 === '旁白' }">
            {{ l.内容 }}
            <span v-if="l.选项 && l.选项.length" class="opts">〔选：{{ l.选项.join(' / ') }}〕</span>
          </p>
        </div>
        <!-- 取对话失败与“原版无台词”分开显示，错误文本不经 v-html 渲染 -->
        <p v-if="dlg.取对话失败" class="note warn" role="alert">{{ dlg.取对话失败 }}</p>
        <p v-else-if="!(dlg.台词 || []).length" class="note" v-html="emptyWhy(dlg)"></p>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onBeforeUnmount, onMounted } from 'vue'
import MemorialDesk from '../components/MemorialDesk.vue'
import EmperorStats from '../components/EmperorStats.vue'
import { getJSON, sceneUrl } from '../api'

const sum = ref({})
const events = ref([])
const cur = ref(null)
const dlg = ref(null)
const loading = ref(true)
const loadError = ref('')
let loadSequence = 0
let talkSequence = 0
let alive = true

function errorText(e) { return e?.message || String(e || '未知错误') }

const curList = computed(() => events.value.filter(e => e.场景 === cur.value))
const curName = computed(() => {
  const g = (sum.value.分组 || []).find(x => x.场景 === cur.value)
  return g ? (g.场景名 || ('场景' + g.场景)) : '—'
})

function pick(s) { cur.value = s; dlg.value = null }

/** 点人 → 取其对话。NPC id 是「NPC 类型 id」，原版据此查 cd_npcRoleDialogue。 */
async function talk(p) {
  const sequence = ++talkSequence
  try {
    const result = await getJSON('/api/state/npc/' + encodeURIComponent(p.id))
    if (alive && sequence === talkSequence) dlg.value = result
  } catch (e) {
    if (alive && sequence === talkSequence) {
      dlg.value = { NPC: p.名称, 台词: [], 取对话失败: '取对话失败：' + errorText(e) }
    }
  }
}

/** 无台词时给出具体原因，不糊一句「无话可说」。
 *  实测数据：存档引用的 243 条对话里，124 条有子表、119 条 cfg.name 为空
 *  （多为剧情类对话，原版靠剧情触发，离线没有节点树可走）。 */
function emptyWhy(d) {
  if (!d) return ''
  // 后端三种情形：有备注（子表问题）/ 说明含「无可用对话配置」/ 其他
  if (d.备注) {
    if (d.子表 === '') {
      return '此人的对话配置在 <code>cd_npcRoleDialogue.cfg</code> 里 <code>name</code> 为空'
        + '（原版靠剧情触发，没有独立节点树），故无台词可播。'
        + '这是原版表本身的缺口，不是取数失败。'
    }
    return '对话子表 <code>cd_npcRoleDialogue__' + d.子表 + '.json</code> 缺失或为空。'
  }
  if (String(d.说明 || '').includes('无可用对话配置')) {
    return '此人在 <code>cd_npcRole.npc</code> 里没有配 <code>duihuaIds</code>'
      + '（多为野兽、无名路人一类，原版本就不与之交谈）。'
  }
  return '此人无话可说。'
}

async function load() {
  const sequence = ++loadSequence
  loading.value = true
  loadError.value = ''
  try {
    const j = await getJSON('/api/state/city')
    if (!alive || sequence !== loadSequence) return
    sum.value = j.summary || {}
    events.value = j.events || []
    const first = (sum.value.分组 || [])[0]
    if (!(sum.value.分组 || []).some(group => group.场景 === cur.value)) {
      cur.value = first ? first.场景 : null
      dlg.value = null
    }
  } catch (e) {
    if (alive && sequence === loadSequence) {
      loadError.value = '市井人物读取失败：' + errorText(e)
    }
  } finally {
    if (alive && sequence === loadSequence) loading.value = false
  }
}

onMounted(load)
onBeforeUnmount(() => { alive = false; loadSequence++; talkSequence++ })
</script>

<style scoped>
.scene-page { height: 100vh; display: flex; flex-direction: column;
  color: var(--ink); font-family: var(--font-song, "STSong", serif); }

.topbar { display: flex; align-items: center; gap: 1rem; padding: .5rem 1.2rem; }

.back { color: var(--ink-dim); text-decoration: none; } .back:hover { color: var(--jin); }
.title { font-size: 1.1rem; letter-spacing: .2em; color: var(--jin); }
.body { flex: 1; padding: 1rem 1.6rem; overflow-y: auto; }
.tip { color: var(--ink); font-size: .85rem; margin-bottom: 1rem; line-height: 1.7;
  padding: .5rem .75rem; background: rgba(24,20,16,.7);
  border: 1px solid rgba(201,164,92,.22); border-radius: 4px;
  backdrop-filter: blur(4px); }
.tip b { color: var(--jin-dim); font-weight: normal; }
.tip code { color: var(--jin-dim); font-size: .78rem; }
.load-error { color: #efb4a2; font-size: .82rem; line-height: 1.8; margin: -.4rem 0 1rem; }
.retry { margin-left: .5rem; background: rgba(201,164,92,.12); color: var(--jin);
  border: 1px solid rgba(201,164,92,.42); border-radius: 3px; padding: .15rem .6rem;
  font: inherit; cursor: pointer; }
.retry:hover { border-color: var(--jin); }

.layout { display: grid; grid-template-columns: 200px 1fr; gap: 1rem;
  align-items: start; }
/* 场景多、人物少时各自滚，不互相拉长 */
.layout > * { max-height: calc(100vh - 12rem); overflow-y: auto; }

.scenes { display: flex; flex-direction: column; gap: .3rem;
  background: rgba(30,24,18,.55); backdrop-filter: blur(6px); border: 1px solid rgba(201,164,92,.28);
  border-radius: 4px; padding: .5rem; }
.scene-item { display: flex; justify-content: space-between; align-items: center;
  background: transparent; border: 1px solid transparent; border-radius: 3px;
  color: var(--ink-dim); font-family: inherit; font-size: .85rem;
  padding: .3rem .6rem; cursor: pointer; text-align: left; flex: none; }
.scene-item:hover { color: var(--jin); border-color: rgba(201,164,92,.35); }
.scene-item.on { color: #14100c; background: var(--jin); border-color: var(--jin); }
.si-num { font-size: .76rem; opacity: .8; }

.people { background: rgba(30,24,18,.55); backdrop-filter: blur(6px); border: 1px solid rgba(201,164,92,.28);
  border-radius: 4px; padding: .8rem 1rem; }
.panel-head { display: flex; align-items: baseline; gap: .8rem; color: var(--jin);
  letter-spacing: .15em; margin-bottom: .7rem; font-size: 1rem; }
.ph-sub { color: var(--ink-dim); font-size: .76rem; letter-spacing: .05em; }
.dlg-name { flex: none; }

.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); gap: .5rem; }
.person { position: relative; display: flex; flex-direction: column; gap: .16rem;
  background: linear-gradient(180deg, rgba(40,44,48,.5), rgba(16,19,22,.66));
  border: 1px solid rgba(201,164,92,.3); border-radius: 3px;
  padding: .5rem .6rem; cursor: pointer; font-family: inherit; text-align: left; }
.person:hover { border-color: var(--jin); transform: translateY(-1px); }
.person.seen { opacity: .58; }
.p-name { color: var(--jin-dim); font-size: .92rem; letter-spacing: .08em; }
.p-meta { color: var(--ink-dim); font-size: .72rem; }
.p-seen { position: absolute; top: .3rem; right: .35rem; font-size: .66rem;
  color: var(--ink-dim); border: 1px solid rgba(232,221,200,.2);
  padding: 0 .3rem; border-radius: 2px; }

.dlg { margin-top: 1rem; background: rgba(18,22,26,.92);
  border: 1px solid rgba(201,164,92,.42); border-radius: 4px; padding: .85rem 1.1rem; }
.dlg-close { margin-left: auto; background: none; border: none;
  color: var(--ink-dim); cursor: pointer; font-size: 1.1rem; font-family: inherit; }
.dlg-close:hover { color: var(--jin); }
.lines { max-height: 34vh; overflow-y: auto; }
.line { color: var(--ink); font-size: .9rem; line-height: 1.8;
  padding: .2rem 0; border-bottom: 1px dashed rgba(201,164,92,.1); }
.line.aside { color: var(--ink-dim); font-size: .82rem; font-style: italic; }
.opts { color: var(--jin-dim); font-size: .78rem; margin-left: .4rem; }
.note { color: var(--ink-dim); font-size: .75rem; margin-top: .5rem; }
.note.warn { color: #d9a441; }
</style>
