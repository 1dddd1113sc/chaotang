<template>
  <section class="rites" aria-label="宗人府礼单">
    <h3>玉牒 · 成长礼单</h3>
    <p>宠爱 {{ royal.favor ?? '未载' }} <span v-if="royal.spouse"> · 配偶 {{ royal.spouse }}</span><span v-if="royal.title"> · {{ royal.title }}</span></p>
    <p v-if="royal.skills?.length">本月授业 · {{ royal.skills.join(' · ') }}</p>
    <div v-if="royal.events.length" class="actions">
      <button type="button" v-for="item in royal.events" :key="item.op" :data-rite="item.op" class="ui-btn" :disabled="loading" @click="begin(item)">{{ item.title }}</button>
    </div>
    <p v-else>暂无待办礼仪。</p>
    <p v-if="royal.history.length" class="latest" role="status">{{ royal.history.at(-1).text }}</p>
    <details v-if="royal.history.length > 1"><summary>查阅成长记录</summary>
      <p v-for="(entry, index) in royal.history.slice().reverse()" :key="index">{{ entry.year }} 年 {{ entry.month + 1 }} 月 · {{ entry.text }}</p>
    </details>
    <DirectAction :key="session" v-model="open" :title="child.name + ' · ' + (item?.title || '礼单')" :build-intent="build" @settled="$emit('settled', $event)">
      <template v-if="item">
        <div class="verse"><p v-for="line in item.lines" :key="line">{{ line }}</p></div>
        <div class="options">
          <label v-for="(label, code) in item.choices" :key="code" :class="{picked: choice === code}">
            <input v-model="choice" type="radio" name="royal-rite" :value="code" :disabled="code === 'manual' && !teachers.length"> {{ label }}
            <small v-if="code === 'manual' && !teachers.length">暂无赋闲朝臣</small>
          </label>
        </div>
        <label v-if="choice === 'manual'">拟聘师傅
          <select v-model="teacher"><option disabled value="">请选一位师傅</option><option v-for="t in teachers" :value="t.id" :key="t.id">{{ t.name }} · 智 {{ t.zhili ?? '未载' }} · 德 {{ t.daode ?? '未载' }}</option></select>
        </label>
        <label v-if="item.op === 'title'">封号 · 一至四个汉字，无需加王字<input v-model.trim="title" maxlength="4" type="text" placeholder="如 宁"></label>
        <label v-if="['marry', 'remarry'].includes(item.op)">大婚仪程<select v-model="wedding"><option value="court">礼部筹备</option><option value="personal">亲自操办 · 宠爱 +5</option></select></label>
        <p>准奏后记入玉牒，不耗时段。</p>
      </template>
    </DirectAction>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'
import DirectAction from './DirectAction.vue'
const props = defineProps({child: Object, teachers: Array, loading: Boolean})
defineEmits(['settled'])
const royal = computed(() => props.child.royal)
const item = ref(null), open = ref(false), session = ref(0)
const choice = ref(''), teacher = ref(''), title = ref(''), wedding = ref('court')
function begin(event) {
  if (item.value?.op !== event.op) session.value++
  item.value = event
  teacher.value = title.value = ''
  choice.value = Object.keys(event.choices)[0]
  wedding.value = 'court'
  open.value = true
}
function build() {
  const op = item.value.op
  const fresh = royal.value.events.find(e => e.op === op)
  if (!fresh || fresh.choices[choice.value] !== item.value.choices[choice.value]) throw new Error('礼单有变，请重新选择')
  const intent = {action:'royal_rite', agent:'shiguan', target_role:props.child.id, target_name:props.child.name, op, choice:choice.value}
  if (choice.value === 'manual') {
    const picked = props.teachers.find(t => t.id === teacher.value)
    if (!picked) throw new Error('请先选定师傅')
    Object.assign(intent, {teacher:picked.id, teacher_name:picked.name})
  }
  if (op === 'title') intent.title = title.value
  if (['marry','remarry'].includes(op)) intent.wedding = wedding.value
  return intent
}
</script>

<style scoped>
.rites { border-top: 1px solid #c9a45c44; margin-top: 1rem; padding-top: 1rem; line-height: 1.7; overflow-wrap: anywhere }
h3, summary, .latest { color: var(--jin) }
h3 { font: inherit; letter-spacing:.1em; margin:0 }
p { margin: .45rem 0 }
summary { cursor:pointer; min-height:44px }
.actions { display: flex; gap: .6rem; flex-wrap:wrap }
.actions button, .options label, select, input[type=text] { min-height:44px }
.verse { border-left:2px solid var(--jin); padding-left:1rem }
.options { display:grid; gap:.55rem; margin:1rem 0 }
.options label { display:flex; align-items:center; gap:.45rem; cursor:pointer; padding:0 .65rem; border:1px solid #c9a45c55 }
.picked { color:var(--jin); background:#c9a45c17 }
select,input[type=text] { display:block; box-sizing:border-box; width:100%; background:#211a12; font:inherit; color:var(--ink); padding:.4rem; border:1px solid #c9a45c99 }
:focus-visible { outline:2px solid var(--jin); outline-offset:2px }
</style>
