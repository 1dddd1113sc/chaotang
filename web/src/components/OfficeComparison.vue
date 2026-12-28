<template>
  <section class="office-comparison" aria-label="同职对照">
    <div class="compare-head"><b>同职对照 · {{ office?.name || '请先选空缺职' }}</b>
      <label>陪选
        <select v-model="otherId" aria-label="陪选人选">
          <option :value="null">选一人对照</option>
          <option v-for="r in others" :key="r.id" :value="r.id">{{ label(r) }} · {{ r.guanzhi_name }}{{ r.office_block ? '（受限）' : '' }}</option>
        </select>
      </label>
    </div>
    <div class="compare-grid" aria-live="polite">
      <article v-for="(r,i) in choices" :key="r.id">
        <small>{{ i ? '陪选' : '拟荐' }} · {{ r.guanzhi_name }}</small>
        <h3>{{ label(r) }}</h3>
        <p v-for="[k,title] in officeCriteria(office?.name)" :key="k">{{ title }} <strong>{{ r[k] ?? '未载' }}</strong></p>
        <div class="decision">{{ r.office_block || (r.guanzhi ? '改任后原职空出' : '可荐任') }}</div>
        <router-link v-for="child in r.pupils" :key="child.id" :to="{ path:'/zongren',query:{panel:'zeshi', child:child.id} }">为{{ child.name }}改聘 ›</router-link>
        <button v-if="i && !r.office_block" class="ui-btn" type="button" @click="swap(r)">改荐此人</button>
      </article>
    </div>
    <small>仅拟荐人选进入奏折。对照数值供选人参考。</small>
  </section>
</template>
<script setup>
import { computed, ref, watch } from 'vue'
import { officeCriteria } from '../court-rules.js'
const props = defineProps({ officials: Array, selected: Object, office: Object })
const emit = defineEmits(['pick'])
const otherId = ref(null)
const others = computed(() => props.officials.filter(r => r.id !== props.selected.id))
const choices = computed(() => [props.selected, others.value.find(r => r.id === otherId.value)].filter(Boolean))
const label = r => props.officials.some(a => a.id!==r.id && a.name===r.name) ? r.name+' · 名籍 '+r.id : r.name
watch(() => props.selected.id, id => { if (id === otherId.value) otherId.value = null })
function swap(r) { otherId.value = props.selected.id; emit('pick', r.id) }
</script>
<style scoped>
.office-comparison{border-top:1px solid #c9a45c55;padding:12px 0;color:#e3d2ad;font-size:14px}
.compare-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.compare-head label{min-width:0;max-width:100%}.compare-head select{font:inherit;color:#ebdcb0;background:#282116;border:1px solid #967742;max-width:80%;padding:8px}
.compare-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:8px 0}
article{border:1px solid #a8854d66;background:#0b070333;padding:10px;overflow-wrap:anywhere}h3,p{margin:0}h3,a,b{color:#f5d48f}p{display:flex;justify-content:space-between}small{color:#cfbf9e}.decision{margin:6px 0;color:#e1bda4;font-size:13px}a{display:block}
</style>
