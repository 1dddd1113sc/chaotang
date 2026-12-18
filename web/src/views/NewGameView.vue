<template>
  <!-- 开国建号：照原版建号流程（ModeUI→立绘→年号→难度→确认）走一遍，
       每一步都可回退；最后一步才真落档（save_store）。 -->
  <div class="newgame" :style="{ '--bg': `url('${sceneUrl('throne_room')}')` }">
    <div class="veil"></div>

    <header class="head">
      <div class="entry-title"><small>山河将启 · 新的王朝</small><h1 class="title">开 国 · 建 号</h1></div>
      <span class="step-tip">{{ stepTip }}</span>
    </header>

    <nav class="steps" aria-label="建号步骤">
      <button v-for="(s, i) in STEPS" :key="s" type="button" class="step" :disabled="i > step || busy" :aria-current="i === step ? 'step' : undefined" @click="step = i"
           :class="{ on: i === step, done: i < step }">
        <span class="dot">{{ i + 1 }}</span><span class="label">{{ s }}</span>
      </button>
    </nav>

    <div v-if="err" class="entry-error" role="alert">{{ err }} <button class="text-button" :disabled="busy || booting" @click="reloadData">重新读取资料</button></div>
    <main class="card" :inert="busy">
      <!-- ⓪ 模式（原版 ModeUI：九档，本版支持五档） -->
      <section v-if="stepKey === 'mode'" class="pane wide">
        <p class="note">
          择一条帝王之路。不同模式拥有不同的开局与结局目标。
        </p>
        <div v-if="loadingModes" class="loading">载入模式…</div>
        <div v-else class="modes">
          <button v-for="m in modes" :key="m.id" class="mode"
                  :class="{ on: form.mode === m.id, locked: !m.supported }"
                  :disabled="!m.supported"
                  @click="pickMode(m)">
            <span class="mname">{{ m.name }}</span>
            <span class="mcontent">{{ m.supported ? m.content : '尚未开放' }}</span>
            <span v-if="m.jiejuName" class="mtag">结局 · {{ m.jiejuName }}</span>
          </button>
        </div>
        <p v-if="curMode" class="picked">
          已选：<b>{{ curMode.name }}</b> —— {{ curMode.content }}
        </p>
      </section>

      <!-- ➀ 择帝（历史模式专属，原版历史模式由帝卡决定地图/皇后/剧情） -->
      <section v-else-if="stepKey === 'emperor'" class="pane wide">
        <p class="note">
          历史模式按帝卡开局：立绘、气数、开局人物与属性加成均取帝卡；
          国号年号默认取该帝的历史开局（可改）。
        </p>
        <div v-if="loadingEmp" class="loading">载入帝卡…</div>
        <template v-else>
          <div class="lvbar">
            <button v-for="lv in levels" :key="String(lv.level)" class="lvchip"
                    :class="{ on: lvFilter === lv.level }" @click="lvFilter = lv.level">
              {{ lv.name }}<i>{{ lv.count }}</i>
            </button>
            <button class="lvchip" :class="{ on: lvFilter === 'all' }" @click="lvFilter = 'all'">
              全部<i>{{ emperors.length }}</i>
            </button>
          </div>
          <div class="emps">
            <button v-for="e in shownEmperors" :key="e.id" class="dcard"
                    :class="{ on: form.emperor === e.id, dark: !cardFace(e) }"
                    :disabled="!e.hasCard" @click="pickEmperor(e)"
                    :title="e.name">
              <!-- 卡面：有真立绘显示大图，缺图按原版未解锁样式剪影置灰 -->
              <img v-if="cardFace(e)" class="dface" :src="cardFace(e)" :alt="e.name"
                   loading="lazy" @error="brokenIcons.add(e.id)" />
              <div v-else class="dface dark-face">
                <span class="silhouette">帝</span>
                <span class="dark-q">？</span>
              </div>
              <!-- 品质卡框（原版 chouka_yi0-3：绿/蓝/紫/金） -->
              <img class="dframe" :src="e.cardFrame" alt="" />
              <!-- 朝代名条（原版 chouka_name_*.png），无图不显示 -->
              <img v-if="e.guishuUrl && !brokenGuishu.has(e.id)" class="dguishu"
                   :src="e.guishuUrl" alt="" @error="brokenGuishu.add(e.id)" />
              <span class="dname">{{ e.name }}</span>
              <span v-if="e.map && !e.map.open" class="dshut">地图未开放</span>
            </button>
          </div>
          <p v-if="curEmperor" class="picked">
            已选：<b>{{ curEmperor.name }}</b>
            <template v-if="curEmperor.guohao || curEmperor.nianhao">
              —— 原是 {{ curEmperor.guohao }} · {{ curEmperor.nianhao }} 年
            </template>
            <template v-if="curEmperor.chaodai && curEmperor.chaodai.length">
              （{{ curEmperor.chaodai.join('/') }}）
            </template>
            <template v-if="curEmperor.tiaojian.length">
              —— 解锁条件：{{ curEmperor.tiaojian.map(t => t.desc).join('；') }}
            </template>
          </p>
          <div v-if="curEmperor && curEmperor.map" class="mapinfo"
               :class="{ shut: !curEmperor.map.open }">
            <div class="mi-head">
              历史地图 · <b>{{ curEmperor.map.map }}</b>
              <span v-if="!curEmperor.map.open" class="shut-tip">（该地图暂未开放）</span>
            </div>
            <div class="mi-desc">{{ curEmperor.map.desc }}</div>
            <div class="mi-row">
              <span>城池表 {{ curEmperor.map.cityType }}（{{ curEmperor.map.cityTable }} 座）</span>
              <span>我方城池 {{ curEmperor.map.cities }}</span>
              <span>诸侯 {{ curEmperor.map.nations }} 国</span>
            </div>
            <div class="mi-row" v-if="curEmperor.map.cityNames.length">
              前八城：{{ curEmperor.map.cityNames.join('、') }}
            </div>
          </div>
          <!-- 选中帝卡的完整效果（原版点卡看详情） -->
          <div v-if="curEmperor && curEmperor.effect" class="empeffect">
            <div class="ef-head">
              {{ curEmperor.name }}
              <span class="ef-meta">L{{ curEmperor.level }} · 气数 {{ curEmperor.qishu ?? '—' }} · 开局人物 {{ curEmperor.roles.length }} 名</span>
            </div>
            <div class="ef-body">{{ curEmperor.effect }}</div>
          </div>
        </template>
      </section>

      <!-- ① 国号 / 年号 -->
      <section v-else-if="stepKey === 'era'" class="pane">
        <p class="note">为新王朝定下国号与年号，各写二字。</p>
        <div class="field">
          <label for="newgame-guohao">国号</label>
          <input id="newgame-guohao" v-model="form.guohao" autocomplete="off" maxlength="2" placeholder="如 大燕" />
          <span class="hint">{{ form.guohao.length }}/2</span>
        </div>
        <div class="field">
          <label for="newgame-_nianhao">年号</label>
          <input id="newgame-_nianhao" v-model="form._nianhao" autocomplete="off" maxlength="2" placeholder="如 永昌" />
          <span class="hint">{{ form._nianhao.length }}/2</span>
        </div>
      </section>

      <!-- ② 姓氏 / 字辈 / 性别 -->
      <section v-else-if="stepKey === 'name'" class="pane">
        <p class="note">立皇室姓氏与皇子字辈，各写一字。</p>
        <div class="field">
          <label for="newgame-xing">姓氏</label>
          <input id="newgame-xing" v-model="form.xing" autocomplete="off" maxlength="1" placeholder="如 燕" />
          <span class="hint">{{ form.xing.length }}/1</span>
        </div>
        <div class="field">
          <label for="newgame-zibei">皇子字辈</label>
          <input id="newgame-zibei" v-model="form.zibei" autocomplete="off" maxlength="1" placeholder="如 承" />
          <span class="hint">{{ form.zibei.length }}/1</span>
        </div>
        <div class="field">
          <label>身份</label>
          <div class="seg">
            <button :class="{ on: form.sex === 0 }" @click="form.sex = 0">男帝</button>
            <button :class="{ on: form.sex === 1 }" @click="form.sex = 1">女帝</button>
          </div>
        </div>
      </section>

      <!-- ③ 难度（原版 GameDifficultyUI 六档，数值来自 cd_juqing__difficulty） -->
      <section v-else-if="stepKey === 'diff'" class="pane wide">
        <div v-if="nanduForced" class="forced">
          「{{ curMode?.name }}」的难度固定为<strong>{{ curDiff?.name || '新手' }}</strong>，此步供陛下核对。
        </div>
        <p class="note">
          难度影响敌国强度、边患年份与名臣际遇，建号后固定。
        </p>
        <div v-if="loadingDiff" class="loading">载入难度表…</div>
        <div v-else class="diffs">
          <button v-for="d in diffs" :key="d.id" class="diff"
                  :class="{ on: form.nandu === d.id, locked: !d.unlocked && !(nanduForced && d.id === 0) }"
                  :disabled="nanduForced || !d.unlocked"
                  @click="form.nandu = d.id">
            <span class="difficulty-name">{{ d.name }}</span>
            <span class="dbrief">{{ d.unlocked || (nanduForced && d.id === 0) ? d.brief : '未解锁' }}</span>
            <span class="drow">
              <span>敌方属性 ×{{ d.bingzhongadd }}</span>
              <span>突厥第 {{ d.atktime[0] }} 年起</span>
            </span>
          </button>
        </div>
        <p v-if="curDiff" class="picked">
          已选：<b>{{ curDiff.name }}</b> —— {{ curDiff.brief }}
        </p>
      </section>

      <!-- ④ 确认 -->
      <section v-else class="pane">
        <p class="note">核对以下开局设定。确认后另立新档，原有王朝仍保留。</p>
        <div class="review">
          <div class="rrow"><span>模式</span><b>{{ curMode ? curMode.name : '—' }}</b></div>
          <div class="rrow" v-if="form.mode === 4"><span>皇帝</span><b>{{ curEmperor ? curEmperor.name : '—' }}</b></div>
          <div class="rrow" v-if="form.mode === 4 && curEmperor"><span>帝卡</span><b>L{{ curEmperor.level }} · 气数 {{ curEmperor.qishu ?? '—' }} · 开局人物 {{ curEmperor.roles.length }} 名</b></div>
          <div class="rrow" v-if="form.mode === 4 && curEmperor && curEmperor.map"><span>历史地图</span><b>{{ curEmperor.map.map }}{{ curEmperor.map.open ? '' : '（未开放）' }} · 我城 {{ curEmperor.map.cities }} · 诸侯 {{ curEmperor.map.nations }} 国</b></div>
          <div class="rrow"><span>国号</span><b>{{ form.guohao || '—' }}</b></div>
          <div class="rrow"><span>年号</span><b>{{ form._nianhao || '—' }}</b></div>
          <div class="rrow"><span>姓氏 / 字辈</span><b>{{ form.xing || '—' }} / {{ form.zibei || '—' }}</b></div>
          <div class="rrow"><span>身份</span><b>{{ form.sex === 1 ? '女帝' : '男帝' }}</b></div>
          <div class="rrow"><span>难度</span><b>{{ curDiff ? curDiff.name : '—' }}</b></div>
          <div class="rrow" v-if="curDiff"><span>突厥犯边</span><b>第 {{ curDiff.atktime[0] }}–{{ curDiff.atktime[0] + curDiff.atktime[1] }} 年</b></div>
          <div class="rrow" v-if="curDiff"><span>国库额外</span><b>+{{ Math.round(curDiff.money / 10000) }} 万两</b></div>

        </div>
      </section>
    </main>

    <footer class="foot">
      <button class="ghost cancel" :disabled="busy" @click="cancel">返回{{ route.query.from === 'game' ? '宫城' : '主菜单' }}</button>
      <span class="draft-note">设定草稿自动保留</span>
      <button class="ghost" @click="back" :disabled="step === 0 || busy">上一步</button>
      <button v-if="step < STEPS.length - 1" class="primary" @click="next" :disabled="!canNext || busy">下一步 →</button>
      <button v-else class="primary" @click="create" :disabled="!canNext || busy || !!done">{{ busy ? '正在建立王朝…' : '确认 · 开国立号' }}</button>
    </footer>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import { useRouter, useRoute, onBeforeRouteLeave } from 'vue-router'
import { getJSON, postJSON, sceneUrl } from '../api'
import { useChatStore } from '../stores'
const router=useRouter(),route=useRoute(),chat=useChatStore()
const DRAFT_KEY='yzg2_newgame_draft_v2'
const form=ref({mode:0,emperor:null,guohao:'',_nianhao:'',xing:'',zibei:'',sex:0,nandu:2})
const step=ref(0),modes=ref([]),diffs=ref([]),emperors=ref([]),levels=ref([]),lvFilter=ref('all')
const loadingModes=ref(true),loadingDiff=ref(true),loadingEmp=ref(false),booting=ref(false)
const brokenIcons=ref(new Set()),brokenGuishu=ref(new Set()),template=ref('')
const busy=ref(false),err=ref(''),done=ref(null)
const nanduForced=computed(()=>form.value.mode===1)
const STEP_KEYS=computed(()=>['mode',...(form.value.mode===4?['emperor']:[]),'era','name','diff','done'])
const STEP_LABELS={mode:'模式',emperor:'择帝',era:'国号年号',name:'姓氏身份',diff:'难度',done:'确认'}
const STEPS=computed(()=>STEP_KEYS.value.map(k=>STEP_LABELS[k]))
const stepKey=computed(()=>STEP_KEYS.value[step.value]||'mode')
const stepTip=computed(()=>`第 ${step.value+1} 步 / 共 ${STEPS.value.length} 步`)
const curMode=computed(()=>modes.value.find(m=>m.id===form.value.mode))
const curDiff=computed(()=>diffs.value.find(d=>d.id===form.value.nandu))
const curEmperor=computed(()=>emperors.value.find(e=>e.id===form.value.emperor))
const shownEmperors=computed(()=>lvFilter.value==='all'?emperors.value:emperors.value.filter(e=>e.quality===lvFilter.value))
const modeValid=computed(()=>!!curMode.value?.supported)
const emperorValid=computed(()=>form.value.mode!==4||!!curEmperor.value?.hasCard)
const eraValid=computed(()=>form.value.guohao.trim().length===2&&form.value._nianhao.trim().length===2)
const nameValid=computed(()=>form.value.xing.trim().length===1&&form.value.zibei.trim().length===1)
const diffValid=computed(()=>!!curDiff.value&&(nanduForced.value?form.value.nandu===0:!!curDiff.value.unlocked))
const allValid=computed(()=>modeValid.value&&emperorValid.value&&eraValid.value&&nameValid.value&&diffValid.value)
const canNext=computed(()=>!booting.value&&!loadingModes.value&&!loadingDiff.value&&!loadingEmp.value&&({mode:modeValid.value,emperor:emperorValid.value,era:eraValid.value,name:nameValid.value,diff:diffValid.value,done:allValid.value}[stepKey.value]))
let disposed=false,restored=false,initial=true
const controller=new AbortController()
function cardFace(e){return e.hasCard&&e.iconUrl&&!brokenIcons.value.has(e.id)?e.iconUrl:''}
function persist(){if(initial||done.value)return;try{sessionStorage.setItem(DRAFT_KEY,JSON.stringify({form:form.value,step:stepKey.value,lvFilter:lvFilter.value}))}catch{}}
let savedStep='mode'
try{
 const d=JSON.parse(sessionStorage.getItem(DRAFT_KEY)||'null')
 if(d?.form){
  for(const key of Object.keys(form.value)){if(d.form[key]!=null&&typeof d.form[key]===typeof form.value[key])form.value[key]=d.form[key]}
  if(Number.isInteger(d.form.emperor))form.value.emperor=d.form.emperor
  for(const k of ['guohao','_nianhao','xing','zibei'])form.value[k]=form.value[k].slice(0,k==='guohao'||k==='_nianhao'?2:1)
  savedStep=d.step||'mode';lvFilter.value=d.lvFilter??'all';restored=true
 }
}catch{}
watch(form,persist,{deep:true});watch([step,lvFilter],persist)
watch(step,async()=>{await nextTick();document.querySelector('.newgame .card')?.scrollTo({top:0,behavior:'instant'})})
function next(){if(canNext.value&&!busy.value)step.value=Math.min(step.value+1,STEPS.value.length-1)}
function back(){if(!busy.value)step.value=Math.max(0,step.value-1)}
function cancel(){if(!busy.value)router.push(route.query.from==='game'?'/palace':'/')}
function pickEmperor(e){if(e.hasCard&&!busy.value)form.value.emperor=e.id}
function pickMode(m){
 if(!m.supported||busy.value)return
 form.value.mode=m.id
 if(m.id===1)form.value.nandu=0
 else if(!diffs.value.some(d=>d.id===form.value.nandu&&d.unlocked))form.value.nandu=diffs.value.find(d=>d.unlocked)?.id??2
 if(m.id===4&&!emperors.value.length)loadEmperors()
}
function appendError(text){if(!disposed)err.value=[err.value,text].filter(Boolean).join('；')}
async function loadEmperors(){
 if(loadingEmp.value||disposed)return
 loadingEmp.value=true
 try{
  const j=await getJSON('/api/newgame/emperors',{signal:controller.signal});if(disposed)return
  if(!Array.isArray(j.list))throw new Error(j.error||'帝卡尚未就绪')
  emperors.value=j.list;levels.value=j.levels||[]
  if(!emperors.value.some(e=>e.id===form.value.emperor&&e.hasCard))form.value.emperor=emperors.value.find(e=>e.hasCard)?.id??null
 }catch(e){if(e.name!=='AbortError')appendError('帝卡读取失败：'+e.message)}finally{loadingEmp.value=false}
}
async function reloadData(){
 if(booting.value)return
 booting.value=true;loadingModes.value=true;loadingDiff.value=true;err.value=''
 const paths=['modes','difficulties','setup']
 const r=await Promise.allSettled(paths.map(p=>getJSON('/api/newgame/'+p,{signal:controller.signal})))
 if(disposed)return
 r.forEach((v,i)=>{if(v.status==='rejected')appendError(['模式','难度','开局资料'][i]+'读取失败：'+v.reason.message)})
 if(r[0].status==='fulfilled'){const j=r[0].value;modes.value=j.list||[];if(!modes.value.length)appendError('模式尚未就绪')}
 if(r[1].status==='fulfilled'){const j=r[1].value;diffs.value=j.list||[];if(!diffs.value.length)appendError('难度尚未就绪')}
 if(r[2].status==='fulfilled'){
  const j=r[2].value;template.value=j.template||''
  if(initial&&!restored){const c=j.current||{};for(const k of ['guohao','_nianhao','xing','zibei'])if(c[k])form.value[k]=String(c[k]).slice(0,k==='guohao'||k==='_nianhao'?2:1);if(c.nandu!=null)form.value.nandu=c.nandu}
 }
 if(form.value.mode===1)form.value.nandu=0
 else if(!diffs.value.some(d=>d.id===form.value.nandu&&d.unlocked))form.value.nandu=diffs.value.find(d=>d.unlocked)?.id??2
 loadingModes.value=false;loadingDiff.value=false
 if(form.value.mode===4)await loadEmperors()
 if(initial){step.value=Math.max(0,STEP_KEYS.value.indexOf(savedStep));initial=false}
 booting.value=false;persist()
}
async function create(){
 if(busy.value||done.value||!allValid.value)return
 busy.value=true;err.value=''
 try{
  const setup={...form.value}
  for(const k of ['guohao','_nianhao','xing','zibei'])setup[k]=setup[k].trim()
  const j=await postJSON('/api/newgame/create',{setup,template:template.value||undefined})
  if(!j?.ok)throw new Error(j?.error||j?.reason||'王朝尚未建立，请重试。')
  done.value=j
  chat.clearDraftsForSlot(j.slot)
  try{sessionStorage.removeItem(DRAFT_KEY);sessionStorage.setItem('yzg2_prologue',JSON.stringify({slot:j.slot,story:j.story||[]}))}catch{}
  busy.value=false
  router.replace({path:'/enter',query:{slot:j.slot,new:'1',...(route.query.from==='game'?{from:'game'}:{})}})
 }catch(e){err.value=e.message||'建号尚未完成，请重试。'}finally{busy.value=false}
}
onBeforeRouteLeave(()=>!busy.value)
onMounted(reloadData)
onBeforeUnmount(()=>{persist();disposed=true;controller.abort()})
</script>

<style scoped>
.newgame { position: relative; min-height: 100vh; display: flex; flex-direction: column;
  color: var(--ink); font-family: var(--font-song, "STSong", serif); }
.veil { position: absolute; inset: 0; z-index: 0;
  background: linear-gradient(180deg, rgba(18,14,10,.94), rgba(14,10,6,.97)),
    var(--bg) center / cover no-repeat, #171208; }
.head { position: relative; z-index: 1; display: flex; align-items: baseline; gap: 1rem;
  padding: 1.1rem 2rem .4rem; }
.title { color: var(--jin); font-size: 1.35rem; letter-spacing: .35em; }
.step-tip { color: var(--ink-dim); font-size: .82rem; }

.steps { position: relative; z-index: 1; display: flex; gap: .5rem; padding: .4rem 2rem 0; }
.step { display: flex; align-items: center; gap: .4rem; color: var(--ink-dim); font-size: .84rem; }
.step .dot { width: 1.35rem; height: 1.35rem; line-height: 1.3rem; text-align: center;
  border: 1px solid rgba(201,164,92,.35); border-radius: 50%; font-size: .72rem; }
.step.on { color: var(--jin); }
.step.on .dot { border-color: var(--jin); background: rgba(201,164,92,.16); color: var(--jin); }
.step.done { color: var(--jin-dim); }
.step.done .dot { border-color: var(--jin-dim); }
.step:not(:last-child)::after { content: '›'; margin-left: .35rem; color: rgba(201,164,92,.3); }

.card { position: relative; z-index: 1; flex: 1; margin: 1rem 2rem; padding: 1.2rem 1.4rem;
  background: rgba(28,22,16,.92); border: 1px solid rgba(201,164,92,.32); border-radius: 3px;
  overflow-y: auto; }
.pane.wide { max-width: none; }
.note { color: var(--ink-dim); font-size: .85rem; line-height: 1.7; margin-bottom: 1rem; }

.field { display: flex; align-items: center; gap: .8rem; margin-bottom: .85rem; }
.field label { flex: none; width: 5em; color: var(--jin-dim); font-size: .9rem; }
.field input { width: 9rem; background: rgba(12,9,6,.7); color: var(--ink);
  border: 1px solid rgba(201,164,92,.4); border-radius: 2px;
  padding: .45rem .7rem; font-family: inherit; font-size: 1rem; letter-spacing: .2em; }
.field input:focus { outline: none; border-color: var(--jin); }
.hint { color: rgba(168,154,128,.7); font-size: .75rem; }
.seg { display: flex; gap: .5rem; }
.seg button { background: transparent; color: var(--ink-dim); font-family: inherit;
  border: 1px solid rgba(201,164,92,.35); border-radius: 2px;
  padding: .3rem 1rem; cursor: pointer; font-size: .9rem; }
.seg button.on { color: var(--jin); border-color: var(--jin); background: rgba(201,164,92,.12); }

.diffs { display: grid; grid-template-columns: repeat(auto-fill, minmax(15rem, 1fr)); gap: .7rem; }
/* 模式卡：与难度卡同族语汇，但更宽（文案长） */
.modes { display: grid; grid-template-columns: repeat(auto-fill, minmax(18rem, 1fr)); gap: .7rem; }
.mode { display: flex; flex-direction: column; gap: .35rem; text-align: left;
  background: linear-gradient(180deg, rgba(40,32,22,.9), rgba(24,19,14,.9));
  border: 1px solid rgba(201,164,92,.28); border-radius: 2px;
  padding: .7rem .9rem; cursor: pointer; font-family: inherit; color: var(--ink);
  transition: border-color .18s, background .18s; }
.mode:hover:not(.locked) { border-color: var(--jin); }
.mode.on { border-color: var(--jin); background: rgba(201,164,92,.14); }
.mode.locked { opacity: .4; cursor: not-allowed; }
.mname { color: var(--jin); font-size: 1.02rem; letter-spacing: .1em; }
.mcontent { color: var(--ink-dim); font-size: .78rem; line-height: 1.65; }
.mtag { color: rgba(201,164,92,.75); font-size: .72rem; letter-spacing: .08em; }
.forced { margin-bottom: .9rem; padding: .5rem .8rem; font-size: .84rem; line-height: 1.7;
  color: #f3d9a0; background: rgba(120,20,16,.35);
  border: 1px solid rgba(201,164,92,.45); border-radius: 2px; }
.forced strong { color: var(--jin); }

/* 择帝：五档分组 + 帝卡网格 */
.lvbar { display: flex; flex-wrap: wrap; gap: .45rem; margin-bottom: .8rem; }
.lvchip { display: inline-flex; align-items: baseline; gap: .35rem;
  background: transparent; border: 1px solid rgba(201,164,92,.28); border-radius: 2px;
  color: var(--ink-dim); font-family: inherit; font-size: .82rem;
  padding: .3rem .7rem; cursor: pointer; transition: all .16s; }
.lvchip:hover { border-color: var(--jin); color: var(--ink); }
.lvchip.on { background: rgba(201,164,92,.16); border-color: var(--jin); color: var(--jin); }
.lvchip i { font-style: normal; font-size: .72rem; opacity: .7; }
/* ===== 帝卡阁：原版抽卡式卡面 =====
   结构：卡面图(整图成品 540×760 裁切) + 品质框(chouka_yi0-3) + 朝代名条(chouka_name_*)。
   缺立绘的卡按原版未解锁样式：剪影+「？」置灰。 */
.emps { display: grid; grid-template-columns: repeat(auto-fill, minmax(7.5rem, 1fr));
  gap: .9rem; max-height: 46vh; overflow-y: auto; padding: .4rem .3rem .3rem; }
.dcard { position: relative; aspect-ratio: 150 / 188; padding: 0;
  background: #171310; border: 1px solid rgba(201,164,92,.22); border-radius: 3px;
  cursor: pointer; overflow: hidden; font-family: inherit;
  transition: transform .18s ease, box-shadow .18s ease, border-color .18s ease; }
.dcard:hover:not(:disabled) { transform: translateY(-3px); border-color: var(--jin);
  box-shadow: 0 6px 18px rgba(0,0,0,.5); }
.dcard.on { border-color: var(--jin);
  box-shadow: 0 0 0 2px rgba(201,164,92,.55), 0 6px 18px rgba(0,0,0,.55); }
.dcard:disabled { cursor: not-allowed; }
/* 卡面图 */
.dface { position: absolute; inset: 6% 7% 18%; width: 86%; height: 76%;
  object-fit: cover; object-position: top center; border-radius: 2px; }
.dark-face { display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: .15rem; background: radial-gradient(ellipse at 50% 35%, #2a2118 0%, #100c08 78%);
  filter: saturate(.4); }
.dark-face .silhouette { font-size: 2.2rem; color: rgba(201,164,92,.16); line-height: 1;
  font-family: inherit; }
.dark-face .dark-q { font-size: 1.05rem; color: rgba(201,164,92,.35); }
.dcard.dark .dname { color: rgba(201,164,92,.42); }
.dcard.dark .dguishu { filter: grayscale(1) brightness(.55); }
.dcard.dark .dframe { filter: grayscale(.85) brightness(.72); }
/* 品质框盖在最上层 */
.dframe { position: absolute; inset: 0; width: 100%; height: 100%;
  object-fit: fill; pointer-events: none; }
/* 朝代名条贴在卡面下缘 */
.dguishu { position: absolute; left: 50%; bottom: 3.5%; transform: translateX(-50%);
  height: 9%; object-fit: contain; pointer-events: none; }
/* 帝名：盖在名条位下方 */
.dname { position: absolute; left: 0; right: 0; bottom: 12.5%; text-align: center;
  color: #f3e4c2; font-size: .8rem; letter-spacing: .18em; pointer-events: none;
  text-shadow: 0 1px 3px rgba(0,0,0,.9), 0 0 6px rgba(0,0,0,.7); }
.dshut { position: absolute; top: 6%; right: 6%; font-size: .62rem; padding: .1rem .3rem;
  color: #e8b6a5; background: rgba(120,20,16,.82); border-radius: 1px; pointer-events: none; }
/* 选中帝卡的完整效果 */
.empeffect { margin-top: .8rem; padding: .7rem .9rem; border-radius: 2px;
  background: rgba(12,9,6,.55); border: 1px solid rgba(201,164,92,.28); }
.ef-head { color: var(--jin); font-size: .95rem; letter-spacing: .1em;
  display: flex; align-items: baseline; gap: .8rem; margin-bottom: .4rem; }
.ef-meta { color: rgba(201,164,92,.65); font-size: .74rem; letter-spacing: .04em; }
.ef-body { color: var(--ink-dim); font-size: .82rem; line-height: 1.8; white-space: pre-line;
  max-height: 14rem; overflow-y: auto; }

/* 选帝后的地图摘要 */
.mapinfo { margin-top: .8rem; padding: .6rem .8rem; border-radius: 2px;
  background: rgba(12,9,6,.55); border: 1px solid rgba(201,164,92,.28); }
.mapinfo.shut { border-color: rgba(200,90,70,.5); }
.mi-head { color: var(--jin); font-size: .86rem; letter-spacing: .06em; margin-bottom: .35rem; }
.mi-head .shut-tip { color: #d98a76; letter-spacing: 0; }
.mi-desc { color: var(--ink-dim); font-size: .78rem; line-height: 1.7; white-space: pre-line; }
.mi-row { display: flex; flex-wrap: wrap; gap: .9rem; margin-top: .3rem;
  color: rgba(201,164,92,.72); font-size: .74rem; }

/* 开场剧情：建号成功后的过场，逐句点过 */
.prologue { margin-top: 1.1rem; padding: .9rem 1rem;
  background: rgba(12,9,6,.6); border: 1px solid rgba(201,164,92,.28); border-radius: 2px; }
.pl-head { display: flex; justify-content: space-between; align-items: baseline;
  color: var(--jin); font-size: .82rem; letter-spacing: .2em; margin-bottom: .7rem; }
.pl-count { color: var(--ink-dim); letter-spacing: .05em; font-size: .76rem; }
.pl-text { color: var(--ink); font-size: 1.02rem; line-height: 1.95;
  letter-spacing: .04em; min-height: 4.2em; }
.pl-acts { display: flex; gap: .6rem; justify-content: flex-end; margin-top: .5rem; }
.primary.sm, .ghost.sm { padding: .32rem 1rem; font-size: .85rem; }
.diff { display: flex; flex-direction: column; gap: .3rem; text-align: left;
  background: linear-gradient(180deg, rgba(40,32,22,.9), rgba(24,19,14,.9));
  border: 1px solid rgba(201,164,92,.28); border-radius: 2px;
  padding: .6rem .8rem; cursor: pointer; font-family: inherit; color: var(--ink);
  transition: border-color .18s, background .18s; }
.diff:hover:not(.locked) { border-color: var(--jin); }
.diff.on { border-color: var(--jin); background: rgba(201,164,92,.14); }
.diff.locked { opacity: .42; cursor: not-allowed; }
.difficulty-name { color: var(--jin); font-size: 18px; letter-spacing: .1em; }
.dbrief { color: var(--ink-dim); font-size: .76rem; line-height: 1.5; }
.drow { display: flex; gap: .8rem; color: rgba(168,154,128,.85); font-size: .72rem; }
.picked { margin-top: .9rem; color: var(--ink-dim); font-size: .85rem; }
.picked b { color: var(--jin); }
.loading { color: var(--ink-dim); font-size: .9rem; }

.review { display: flex; flex-direction: column; gap: .1rem; }
.rrow { display: flex; justify-content: space-between; padding: .45rem 0;
  border-bottom: 1px dashed rgba(201,164,92,.15); font-size: .9rem; color: var(--ink-dim); }
.rrow b { color: #f3e6c8; font-weight: 400; letter-spacing: .05em; }
.err { margin-top: .9rem; color: #e8735c; font-size: .86rem; }
.done { margin-top: .9rem; color: var(--jin); font-size: .9rem; }

.foot { position: relative; z-index: 1; display: flex; gap: .7rem; justify-content: flex-end;
  padding: .9rem 2rem 1.3rem; }
.primary { background: linear-gradient(180deg, #b03a30, #7e2019); color: #f3e6c8;
  border: 1px solid var(--jin); border-radius: 2px; padding: .5rem 1.6rem;
  font-family: inherit; font-size: .95rem; letter-spacing: .2em; cursor: pointer; }
.primary:disabled { opacity: .4; cursor: not-allowed; }
.ghost { background: transparent; color: var(--ink-dim); border: 1px solid rgba(201,164,92,.3);
  border-radius: 2px; padding: .5rem 1.2rem; font-family: inherit; font-size: .9rem;
  letter-spacing: .15em; cursor: pointer; }
.ghost:hover:not(:disabled) { color: var(--jin); border-color: var(--jin); }
.ghost:disabled { opacity: .35; cursor: not-allowed; }
/* Entry layout: landscape remains visible around the focused form. */
.newgame{height:100dvh;min-height:0;overflow:hidden;padding:28px clamp(16px,4vw,64px) 0;isolation:isolate}
.veil{z-index:-1;background:linear-gradient(90deg,#100c09d9,#100c09a8),var(--bg) center/cover no-repeat}
.head{padding:0 0 20px;justify-content:space-between;align-items:center}.entry-title small{font-size:12px;letter-spacing:.24em;color:#b3a084}.title{font-size:32px;font-weight:400;margin:10px 0 0;line-height:1.25}.step-tip{font-size:13px}
.steps{padding:14px 0;gap:18px;flex-shrink:0;border-block:1px solid #c9a45c30;overflow-x:auto}.step{background:none;border:0;font:inherit;font-size:14px;padding:5px 0;white-space:nowrap;cursor:pointer}.step:disabled{cursor:default}.step .dot{width:26px;height:26px;line-height:24px;font-size:12px}.step:not(:last-child)::after{margin-left:12px}
.card{width:min(1080px,100%);min-height:0;margin:22px 0 0;padding:28px;background:linear-gradient(120deg,#241c13ed,#17130dd9);border:1px solid #c9a45c42;box-shadow:0 18px 50px #0003}.pane{max-width:750px}.note{font-size:15px;margin:0 0 22px;line-height:1.8;color:#c4b698}.modes{grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}.mode{padding:18px;gap:8px}.mname{font-size:19px}.mcontent{font-size:13px;line-height:1.8}.mode.locked{opacity:.45}.mtag{font-size:12px}.diffs{grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}.diff{padding:18px}.diff:disabled.on{opacity:1;border-color:#c9a45c}.dbrief{font-size:13px;line-height:1.8}.drow{font-size:12px;flex-wrap:wrap}.picked{font-size:14px;line-height:1.8}.field{margin-bottom:22px;gap:16px}.field label{font-size:16px;width:5em}.field input{height:48px;font-size:22px;width:min(240px,60vw)}.hint{font-size:12px}.seg button{min-height:44px}.rrow{font-size:15px;gap:24px;padding:12px 0}.rrow b{text-align:right;overflow-wrap:anywhere}.entry-error{position:relative;z-index:2;color:#f1b7a4;background:#582d24c9;padding:12px 16px;font-size:14px;flex-shrink:0;margin-top:12px;max-width:1080px}.entry-error .text-button{color:#f5d3a2}.foot{width:min(1080px,100%);padding:20px 0;align-items:center;flex-shrink:0;gap:12px}.primary,.ghost{min-height:44px}.foot .cancel{margin-right:auto}.draft-note{font-size:12px;color:#ad9d80;margin-right:auto}.emps{max-height:36vh}.ef-head{flex-wrap:wrap}.mi-row{line-height:1.8}.empeffect,.mapinfo{font-size:14px}
@media(max-width:900px){.modes,.diffs{grid-template-columns:repeat(2,minmax(0,1fr))}.steps{gap:10px}.step:not(:last-child)::after{margin-left:4px}.card{padding:20px}.draft-note{display:none}}
@media(max-width:540px){.newgame{padding:20px 16px 0}.head{padding-bottom:16px;align-items:flex-start;gap:12px;flex-wrap:wrap}.title{font-size:25px;letter-spacing:.12em;white-space:nowrap}.step-tip{font-size:12px;line-height:1.7;width:100%;white-space:normal}.entry-title small{font-size:11px}.steps{gap:12px;padding-block:10px}.step{font-size:12px}.step .dot{width:22px;height:22px;line-height:20px}.step:not(:last-child)::after{display:none}.card{margin-top:14px;padding:18px 14px}.modes,.diffs{grid-template-columns:1fr}.mode{padding:16px}.note{font-size:14px}.field{gap:10px;flex-wrap:wrap}.field label{width:100%;color:#d5bb86}.field input{width:calc(100% - 42px)}.rrow{font-size:14px}.rrow>span{flex-shrink:0}.foot{gap:8px;padding:14px 0}.foot .primary,.foot .ghost{font-size:13px;padding:10px 12px;letter-spacing:0}.foot .cancel{padding-inline:8px}.entry-error{font-size:12px}.emps{grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}.ef-meta{line-height:1.7}.drow{gap:10px}}
</style>
