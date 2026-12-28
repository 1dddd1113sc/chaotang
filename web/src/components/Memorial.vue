<template>
  <!-- 奏折卷轴：staged 拟动作（ReportUI 文书式，不是消息卡片） -->
  <div class="memorial" :class="{ open }">
    <div class="scroll-rod top"></div>
    <div class="paper">
      <div class="m-title">
        <span class="seal">奏</span>
        <span>{{ title || '拟办奏折' }}</span>
        <span class="agent">{{ agentName }}</span>
      </div>
      <div class="m-body">
        <div class="row"><span class="k">拟办</span><span>{{ actionName }}</span></div>
        <div class="row" v-if="intent.target_role != null">
          <span class="k">对象</span><span>{{ intent.target_name || `名册第 ${intent.target_role} 号` }}</span>
        </div>
        <div class="row" v-if="intent.delta != null">
          <span class="k">幅度</span><span>{{ intent.delta }}</span>
        </div>
        <div class="row" v-if="intent.rationale">
          <span class="k">缘由</span><span>{{ intent.rationale }}</span>
        </div>
        <div v-for="item in intentDetails" :key="item.key" class="row intent-detail"><span class="k">{{ item.label }}</span><span>{{ item.key === 'op' ? ceremonyNames[item.value] || item.value : item.value }}</span></div>
        <div v-if="intent['御批指引']" class="row"><span class="k">办理</span><span>{{intent['御批指引']}}</span></div>
        <div v-if="!settled" class="row approval-time" :class="{ crossing: timing?.cross_month }" role="status">
          <span class="k">时辰</span>
          <span v-if="timing">
            {{ timing.steps === 0 ? '不耗时' : timing.steps === 1 ? '耗一时辰' : '休息一整天' }}，
            <strong v-if="timing.cross_month">将跨月结算，预计到下月{{ timing.phase }}</strong>
            <template v-else>{{ timing.steps ? '预计到' : '仍为' }}{{ timing.phase }}</template>
          </span>
          <span v-else>时辰待核，请以当前存档为准</span>
        </div>
        <div class="row" v-if="rev != null">
          <span class="k">进度</span><span class="rev">第 {{ rev }} 次记录</span>
        </div>
        <div class="row zhubi">
          <span class="k">朱批</span>
          <input v-model="note" aria-label="朱批意见" :disabled="locked || busy || settled" placeholder="（可留空）卿另有主张……" />
        </div>
      </div>
      <div class="m-actions">
        <button class="btn approve" :disabled="locked || busy || settled || rev == null" @click="act('approve')">准</button>
        <button class="btn reject" :disabled="locked || busy || settled" @click="act('reject')">驳</button>
        <button class="btn hold" :disabled="locked || busy || settled" @click="$emit('hold')">留中</button>
      </div>
      <div v-if="result" class="m-result" :class="{ bad: bad }">
        {{ result }}
        <button v-if="bad" class="retry" @click="retry">重新落笔</button>
      </div>
    </div>
    <div class="scroll-rod bottom"></div>
  </div>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import { actOnMemorial, getJSON } from '../api'
import { useGameSession } from '../game-session'
import { useTaskStore } from '../stores.js'

const task = useTaskStore()
const TASK_OWNER = 'memorial'

const props = defineProps({
  card: { type: Object, required: true },
  title: { type: String, default: '' },
  locked: { type: Boolean, default: false },
  rev: { type: Number, default: null }      // 底档 rev（防覆盖新进度）
})
const emit = defineEmits(['hold', 'settled', 'busy'])
const intent = computed(() => ({ ...props.card, ...props.card.intent }))
const game = useGameSession()
// 直办、召对、留中共用同一份时钟。换档或重新落笔时不得沿用旧预览。
const clockSource = computed(() => {
  const slot = props.card.slot || intent.value._save_slot || game.active
  return slot && slot === game.active && props.rev != null ? `save_store:${slot}@rev${props.rev}` : ''
})
const refreshed = ref(null)
watch(clockSource, async (source, _, onCleanup) => {
  refreshed.value = null
  if (!source || game.clock.source === source) return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  try {
    const clock = await getJSON('/api/state/time', { signal: controller.signal })
    if (clock.source === source && !controller.signal.aborted) refreshed.value = clock
  } catch { /* 时钟缺失时保留待核提示，不推测耗时 */ }
}, { immediate: true })
const timing = computed(() => {
  const source = clockSource.value
  if (!source) return null
  const clock = game.clock.source === source ? game.clock : refreshed.value
  const rules = clock?.source === source ? clock.timing : null
  const kind = rules?.actions?.[intent.value.action]
  return kind ? rules[kind] : null
})
const agentName = computed(() => intent.value._proposer_name || props.card.proposer_name || ({ chancellor: '丞相', bingbu: '兵部尚书', shiguan: '起居注史官', yushi: '御史中丞', taijian: '司礼监掌印' }[intent.value.agent] || '御案'))
const actionName = computed(() => ({ adjust_tax: '调整国税', appoint: '任命官员', dismiss: '罢免官员', adjust_salary: '调整俸禄', chufa_case:'弹劾处置', chajan:'查案', paiqian_yushi:'派遣御史', faction_action:'派系差事', chuzheng:'出征', gongcheng:'攻城', reinforce:'补兵', lianyao:'开炉炼丹', chuzhen:'遣医出诊', zhaomu_taiyi:'征召御医', fanren_shouya:'下狱', fanren_shifang:'开释', fanren_zhemo:'用刑', fanren_chusi:'正法', zongren:'宗人府议事', palace_study:'用功', hg_quanli:'皇后册宝', waijiao:'交涉', lianmeng:'结盟', lianyin:'联姻', chenshu:'臣属', suoyao:'索贡', maoyi:'通商', adjust_loyalty:'调整忠诚', adjust_paixi:'调整派系亲密度', adjust_yeexin:'调整野心', shangchao: '临朝升殿', tuichao: '退朝归宫', yizheng: '议政裁决', chufa: '刑名处置', kejv: '科举取士', xuanxiu: '选秀', select_consort: '殿选裁定', royal_rite: '宗人府礼仪', zeshi: '延聘师傅', lichu: '册立太子', kejuxuanju: intent.value.op === 'xuanxiu' ? '开选秀' : '科举取士', xiuxi: '殿内休息', shuiyitian: '休息一日', youyuan: '移驾游园', anquan_check: '宫禁安检', linxing: '侍寝', adjust_rank: '晋降位分', lihou: '册立皇后', feihou: '废黜皇后', caipan_buy: '西市采买', caipan_sell: '东市出售', yiguan_intel: '驿馆迎客入随从府' }[props.card.action] || props.card.action))
const ceremonyNames = { kejv:'科举取士', xuanxiu: '呈进十人', admit: '册入后宫', retain: '留居储秀阁', dismiss: '退选出宫' }
const detailLabels = { title:'封号',wedding:'仪程', target_name:'人物', target_role:'人物编号', level:'档位', office:'官职', office_id:'官职', target_city:'城池', city_id:'城池', goods_id:'物品', count:'数量', amount:'数额', op:'事项', verdict:'处置', weifen:'位分', paixi_index:'派系', name:'名称', cost:'代价', choice:'选择', country_id:'国别', to_city:'目的地', from_city:'出发地', army_id:'军团', rationale:'缘由', teacher:'师傅', investigator:'查案人编号', office_name:'职名', crime_id:'罪名编号', taiyi:'御医编号' }
const intentDetails = computed(() => Object.entries(props.card.intent || {}).filter(([key,value]) => !(['entries','response'].includes(key) || (intent.value.action === 'royal_rite' && ['choice','op','wedding'].includes(key))) && value != null && !key.startsWith('_') && !['action','agent','target_role','delta','rationale','metadata','proposal','schema','status','id','approval_id','slot','结算','御批指引','target_name','target_office','teacher_name'].includes(key)).map(([key,value]) => ({key,label:detailLabels[key] || key,value:key==='teacher' && intent.value.teacher_name ? intent.value.teacher_name : typeof value==='object'?JSON.stringify(value):String(value)})))
const open = ref(true)
const note = ref('')
const result = ref('')
const bad = ref(false)
const busy = ref(false)
const settled = ref(false)

async function act(op) {
  if (props.locked || busy.value || settled.value) return
  if (op === 'approve' && props.rev == null) {
    bad.value = true
    result.value = '尚未取得存档底档，请重新读取后再批。'
    return
  }
  // 全局互斥：朱批落档期间，其他写档任务与移驾一律让行。
  if (!task.acquire(TASK_OWNER, op === 'approve' ? '朱批准奏' : '朱批驳回')) {
    bad.value = true
    result.value = task.hint
    return
  }
  busy.value = true
  emit('busy', true)
  bad.value = false
  try {
    // 完整 intent 连同票据与所属存档原样回传，批阅只针对眼前这一份。
    const r = await actOnMemorial(op, props.card, { note: note.value, rev: props.rev })
    if (r.ok) {
      settled.value = true
      result.value = op === 'approve'
        ? '已准，着即施行。'
        : (r.memory_recorded ? '已驳回，朱批已记入君臣旧账。' : '已驳回。')
      if (r.warning) result.value += ` ${r.warning}`
      bad.value = false
      emit('settled', { op, resp: r, actionName: actionName.value })
    } else if (r.conflict) {
      bad.value = true
      result.value = '御案底档已过期：' + (r.reason || '存档已被改写')
    } else {
      bad.value = true
      result.value = '未能落笔：' + (r.reason || '未知')
    }
  } catch (e) {
    bad.value = true
    result.value = '网络异常：' + e.message
  } finally {
    busy.value = false
    emit('busy', false)
    task.release(TASK_OWNER)
  }
}

function retry() {
  if (props.locked || busy.value || settled.value) return
  // 重下笔：清掉冲突提示，让上层刷新 rev 后重批
  bad.value = false
  result.value = ''
  emit('settled', { op: 'retry', resp: null })
}
</script>

<style scoped>
.memorial {
  width: 330px; max-width: 100%; min-width: 0; flex: none;
  box-sizing: border-box; overflow-wrap: anywhere;
  transform-origin: top center;
  animation: unroll .45s ease;
}
@keyframes unroll { from { transform: scaleY(.02); opacity: 0 } to { transform: scaleY(1); opacity: 1 } }
.scroll-rod {
  height: 14px; border-radius: 7px;
  background: linear-gradient(180deg, #6e5222, #3d2c10);
  border: 1px solid var(--jin-dim);
  margin: 0 -8px; position: relative; z-index: 2;
}
.paper {
  background:
    linear-gradient(90deg, rgba(0,0,0,.16), transparent 8%, transparent 92%, rgba(0,0,0,.16)),
    linear-gradient(180deg, #e9dcc0, #d9c8a4);
  color: #332614;
  border-left: 1px solid #a98f5f; border-right: 1px solid #a98f5f;
  padding: .9rem 1.1rem;
  box-shadow: 0 16px 44px rgba(0,0,0,.55);
}
.m-title {
  display: flex; align-items: center; gap: .5rem;
  border-bottom: 1px solid #b49b6d; padding-bottom: .4rem; margin-bottom: .5rem;
  font-weight: 700;
}
.seal {
  background: var(--zhu); color: #f3e6c8; border-radius: 2px;
  padding: .05rem .35rem; font-size: .9rem;
}
.agent { margin-left: auto; font-size: .78rem; color: #6d5a38; }
.row { display: flex; gap: .6rem; margin: .35rem 0; font-size: .92rem; }
.k { flex: none; width: 2.6em; color: #594420; font-weight: 700; }
.approval-time { line-height: 1.5; }
.approval-time.crossing { padding: .35rem 0; border-block: 1px solid #9e2b2540; color: #84241c; }
.rev { color: #6d5a38; font-family: ui-monospace, monospace; font-size: .85rem; }
.zhubi input {
  flex: 1; min-width: 0; background: rgba(255,255,255,.35);
  border: none; border-bottom: 1px dashed #9e2b25;
  color: #8c1d18; font-family: inherit; font-size: .95rem; padding: .1rem .2rem;
}
.m-actions { display: flex; gap: .5rem; margin-top: .7rem; }
.btn {
  flex: 1; min-height: 44px; padding: .35rem 0; cursor: pointer; font-family: inherit;
  font-size: .95rem; border: 1px solid #8a744a; background: #efe3c8; color: #332614;
}
.btn.approve { background: var(--zhu); border-color: #6e1b16; color: #f3e6c8; }
.btn.reject { background: #4a3d1c; border-color: #33290f; color: #e7d3a7; }
.btn:disabled { opacity: .5; cursor: default; }
.btn:hover:not(:disabled) { filter: brightness(1.1); }
.m-result { margin-top: .5rem; font-size: .85rem; color: #6d1f1a; line-height: 1.6; }
.m-result.bad { color: #8c1d18; font-weight: 700; }
.retry {
  margin-left: .5rem; font-family: inherit; font-size: .8rem; cursor: pointer;
  border: 1px solid #8c1d18; background: transparent; color: #8c1d18;
  border-radius: 2px; padding: 0 .4rem;
}
.btn:focus-visible, .retry:focus-visible, .zhubi input:focus-visible {
  outline: 2px solid #8c1d18; outline-offset: 3px;
}
@media (prefers-reduced-motion: reduce) {
  .memorial { animation: none; }
}
</style>
