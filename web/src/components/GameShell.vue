<template>
 <div class="game-shell">
  <header class="game-topbar">
   <router-link to="/palace" class="game-brand" aria-label="返回宫城"><span class="brand-seal">御</span><span>山河御览</span></router-link>
   <span class="current-place">{{ route.meta.title || '召对' }}</span>
   <details class="game-clock">
    <summary><span>{{ game.dateLabel }}</span><small>{{ game.clock.时辰 || '—' }} · 余 {{ game.clock.今日剩余 ?? '—' }} 时段</small></summary>
    <div class="clock-detail"><p>每轮清晨、晌午、晚上、深夜四个时段。耗时行动或一场有效召对各用一时段。跨过深夜，进入下月并结算国事。</p><ol><li v-for="(phase,index) in (game.clock.时段表 || ['清晨','晌午','晚上','深夜'])" :key="phase" :class="{current:index === game.clock.时辰序号,passed:index < game.clock.时辰序号}">{{ phase }}</li></ol><p>阅读名册与移驾可继续安排事务。「推进一月」直接结束本轮。</p></div>
   </details>
   <div class="game-resource"><span>国库</span><b>{{ game.moneyLabel }}</b></div>
   <div class="game-energy"><span>体力</span><b>{{ game.clock.体力 ?? '—' }}<small> / {{ game.clock.体力上限 ?? '—' }}</small></b></div>
   <div class="top-actions"><EmperorStats primary /><MemorialDesk primary /></div>
  </header>
  <div class="game-viewport">
   <slot />
   <p v-if="sceneStatus" class="scene-status" :class="{error:sceneError}" :role="sceneError?'alert':'status'">
    <span>{{ sceneStatus }}</span>
    <button v-if="sceneError" type="button" @click="retryScene">重试</button>
   </p>
   <EncounterBar :key="game.active + route.path + listVersion" v-if="encScene" :scene="encScene" :encounters="encounters" />
  </div>
  <nav class="game-nav" aria-label="宫廷导航">
   <div class="nav-places">
    <router-link v-for="item in nav.slice(0,2)" :key="item.to" :to="item.to" :class="{ 'task-locked': task.busy }" :aria-disabled="task.busy || undefined">
     <GameIcon :name="item.icon"/><span>{{ item.name }}</span>
    </router-link>
    <div ref="travel" class="travel" @focusout="leaveTravel">
     <button ref="travelButton" type="button" class="travel-trigger" aria-controls="travel-links"
             :aria-expanded="travelOpen" :class="{ current: nav.slice(2).some(item=>item.to===route.path) }"
             @click="toggleTravel">
      <GameIcon name="places"/><span>移驾</span>
      <GameIcon class="travel-arrow" :name="travelOpen ? 'down' : 'up'"/>
     </button>
     <div v-show="travelOpen" class="travel-links" id="travel-links">
      <router-link v-for="item in nav.slice(2)" :key="item.to" :to="item.to" :class="{ 'task-locked': task.busy }"
                   :aria-disabled="task.busy || undefined" @click="dismissTravel">
       <GameIcon :name="item.icon"/><span>{{ item.name }}</span>
      </router-link>
     </div>
    </div>
   </div>
   <div class="nav-utilities"><button class="month-button" :disabled="task.busy" :title="task.busy ? task.hint : '阅览下月收支并结算'" @click="turn=true"><GameIcon name="moon"/><span class="month-full">推进一月</span><span class="month-short">结算</span></button><button class="menu-button" @click="menu=true"><GameIcon name="menu"/><span>菜单</span></button></div>
  </nav>
  <div v-if="lockTip" class="task-lock-tip" role="status">{{ lockTip }}</div>
  <!-- 顶部同一位置只显示一项可操作的提示。见闻重试结束后再恢复其余提示。 -->
  <template v-if="!sceneError">
   <button v-if="game.error" type="button" class="connection-notice" @click="game.refresh()">{{ game.error }} 点击重试</button>
   <Transition v-else-if="game.toast" name="notice" appear><button class="event-notice" @click="openReports"><span class="notice-mark">奏</span><span><b>{{ game.toast.title }}</b><small>{{ game.toast.who }} · 点击阅报</small></span><span>›</span></button></Transition>
   <div v-else-if="monthNotice && !sceneStatus" class="month-notice" role="status">
    <span>{{ monthNotice }}</span>
    <button type="button" aria-label="收起新月奏报" @click="monthNotice=''">×</button>
   </div>
  </template>
  <GameDialog v-model="menu" title="御览菜单">
   <p class="menu-save">{{ game.activeSave?.label || '当前王朝' }}<small v-if="game.activeSave">进度已保存 · 第 {{ game.activeSave.rev }} 次记录</small></p>
   <div class="menu-grid">
    <button class="ui-btn primary" @click="menu=false">继续御政</button>
    <button class="ui-btn" @click="go('/zichen')">存档管理</button>
    <button class="ui-btn" @click="go('/load?from=game')">载入存档</button>
    <button class="ui-btn" @click="go('/newgame?from=game')">开创新朝</button>
    <button class="ui-btn" @click="menu=false;help=true">御览指南</button>
    <button class="ui-btn" @click="menu=false;settings=true">模型设置</button>
     <button class="ui-btn" @click="toggleMotion">{{ reduced ? '开启动画' : '减少动态' }}</button>
   </div>
   <p class="menu-note">{{ game.health?.llm?.degraded ? '当前使用本地规则奏对。' : game.health?.mock ? '当前为演示奏对。' : '阁臣在收到口谕后查证奏对。' }}拟办经朱批后生效。</p>
   <template #footer><button class="ui-btn subtle" @click="go('/')">返回主菜单</button></template>
  </GameDialog>
  <GameHelp v-model="help"/><TurnDialog v-model="turn"/><ModelSettings v-model="settings"/>
 </div>
</template>
<script setup>
import { ref,computed,provide,onMounted,onBeforeUnmount,watch } from 'vue'
import { useFold } from '../use-fold.js'
import { useRouter,useRoute } from 'vue-router'
import { useGameSession } from '../game-session'
import { useTaskStore } from '../stores.js'
import GameIcon from './GameIcon.vue'
import GameDialog from './GameDialog.vue'
import GameHelp from './GameHelp.vue'
import TurnDialog from './TurnDialog.vue'
import EmperorStats from './EmperorStats.vue'
import MemorialDesk from './MemorialDesk.vue'
import EncounterBar from './EncounterBar.vue'
import ModelSettings from './ModelSettings.vue'
import { getJSON, sceneEnter } from '../api.js'
const router=useRouter(),route=useRoute(),game=useGameSession(),task=useTaskStore()
const menu=ref(false),help=ref(false),turn=ref(false),settings=ref(false),reduced=ref(document.documentElement.dataset.motion==='reduced'),lockTip=ref(''),monthNotice=ref('')
let lockTipTimer=null
let stageEndNotice=false
provide('game-shell',true)
// 进场景 → plotevent 引擎：剧情节点(73→72→专有) + 场景个体 encounter。
// 储秀殿的见闻与殿选名册共用场景锁。
const SCENE_ROUTE={'/palace':'palace','/chuxiu':'chuxiu','/yangxin':'yangxin','/harem':'harem','/city':'city','/study':'study',
  '/palace-notes':'harem','/baique':'baique','/heique':'heique','/garden':'garden','/suburb':'suburb','/dongshi':'dongshi','/xishi':'xishi',
  '/yipinlou':'yipinlou','/yunhudu':'yunhudu','/honglu':'honglu','/yiguan':'yiguan','/yuxiaoji':'yuxiaoji','/hunting':'hunting'}
const encScene=ref(''),encounters=ref([])
const sceneStatus=ref(''),sceneError=ref(false)
let encSeq=0,sceneNoticeTimer=null
const listVersion=ref(0)
let needsList=false, listError=false
function retryScene(){
  if(listError) refreshEncounters()
  else runScene(route.path)
}
// 留在同一页过月或换时辰时，仅查询名单，不能重放入场事件。
async function refreshEncounters(){
  const path=route.path, key=SCENE_ROUTE[path], slot=game.active
  if(!key || !slot) return
  if(task.busy){needsList=true;return}
  needsList=false
  const my=++encSeq
  clearTimeout(sceneNoticeTimer)
  listError=false
  sceneError.value=false
  sceneStatus.value='正在更新见闻…'
  encScene.value=''
  try{
    const res=await getJSON('/api/scene/encounters?scene='+encodeURIComponent(key))
    if(my!==encSeq || path!==route.path || slot!==game.active)return
    if(!res?.ok || !Array.isArray(res.result?.encounters))throw new Error(res?.reason||'未取得人物名单。')
    sceneStatus.value=''
    encounters.value=res.result.encounters
    listVersion.value++
    encScene.value=encounters.value.length?key:''
  }catch(error){
    if(my!==encSeq || path!==route.path || slot!==game.active)return
    listError=true
    sceneError.value=true
    sceneStatus.value='见闻未更新，'+(error?.message||'连接异常')
  }
}
async function runScene(path){
  needsList=false
  listError=false
  const my=++encSeq
  clearTimeout(sceneNoticeTimer)
  const key=SCENE_ROUTE[path]||''
  encScene.value='';encounters.value=[]
  sceneStatus.value='';sceneError.value=false
  // 河畔钓鱼是郊外 61 号活动的结算页，没有独立宫殿或进场事件。
  if(!key)return
  sceneStatus.value='御驾入场…'
  try{
    // 进场景本身也可能落卡事件/计次，纳入同一互斥域。
    const res=await task.withTask('scene-enter', '入场景理务', ()=>sceneEnter(key))
    if(my!==encSeq)return
    if(!res||!res.ok)throw new Error(res?.reason||res?.error||'场景记录未能落档。')
    encounters.value=Array.isArray(res.result&&res.result.encounters)?res.result.encounters:[]
    encScene.value=encounters.value.length?key:''
    await game.refresh()
    if(my!==encSeq)return
    sceneStatus.value=encounters.value.length?'':'已驾临'+(route.meta.title||'此处')+'，眼下无人来访。'
    if(key==='honglu' && route.query.from==='yiguan' && !encounters.value.some(e=>e.luren_id>=1 && e.luren_id<=5))
      sceneStatus.value='鸿胪寺回报，本月暂无外使候见。'
    if(sceneStatus.value)sceneNoticeTimer=setTimeout(()=>{if(my===encSeq&&!sceneError.value)sceneStatus.value=''},3600)
  }catch(error){if(my===encSeq){sceneError.value=true;sceneStatus.value='入场未完成：'+(error?.message||'连接异常')}}
  finally{if(my===encSeq&&!sceneError.value&&sceneStatus.value==='御驾入场…')sceneStatus.value=''}
}
const nav=[{to:'/palace',name:'宫城',icon:'palace'},{to:'/court',name:'朝堂',icon:'court'},{to:'/yangxin',name:'养心殿',icon:'yangxin'},{to:'/harem',name:'后宫',icon:'harem'},{to:'/city',name:'京城',icon:'city'},{to:'/map',name:'山河',icon:'map'},{to:'/roster',name:'名册',icon:'people'}]
function go(to){menu.value=false;router.push(to)}
function openReports(){game.toast=null;window.dispatchEvent(new CustomEvent('yzg2:open-memorial-desk'))}
function toggleMotion(){reduced.value=!reduced.value;document.documentElement.dataset.motion=reduced.value?'reduced':'full';try{localStorage.setItem('yzg2_motion',reduced.value?'reduced':'full')}catch{}}
// 宽屏保留个人的折叠偏好，小屏只临时打开移驾面板。
const smallScreen = window.matchMedia('(max-width: 960px)')
const compact = ref(smallScreen.matches), sheetOpen = ref(false)
const travel = ref(null), travelButton = ref(null)
const { expanded: inlineOpen, toggle: toggleInline } = useFold('navigation')
const travelOpen = computed(() => compact.value ? sheetOpen.value : inlineOpen.value)
function toggleTravel(){
 if(compact.value) sheetOpen.value = !sheetOpen.value
 else toggleInline()
}
function dismissTravel(){ sheetOpen.value = false }
function resizeTravel(){
 const hadFocus = travel.value?.contains(document.activeElement)
 dismissTravel()
 compact.value = smallScreen.matches
 if(hadFocus && !travelOpen.value) travelButton.value?.focus()
}
function outsideTravel(e){ if(!travel.value?.contains(e.target)) dismissTravel() }
function leaveTravel(e){ if(e.relatedTarget && !travel.value?.contains(e.relatedTarget)) dismissTravel() }
watch(()=>route.fullPath, dismissTravel)
onMounted(()=>{
 smallScreen.addEventListener('change',resizeTravel)
 document.addEventListener('pointerdown',outsideTravel,true)
})
onBeforeUnmount(()=>{
 smallScreen.removeEventListener('change',resizeTravel)
 document.removeEventListener('pointerdown',outsideTravel,true)
})
function onKey(e){
 if(e.key!=='Escape'||e.defaultPrevented||document.querySelector('[role="dialog"]'))return
 if(sheetOpen.value){
   dismissTravel()
   travelButton.value?.focus()
   e.preventDefault()
 }else menu.value=!menu.value
}
function clearLockTip(){clearTimeout(lockTipTimer);lockTipTimer=null;lockTip.value='';stageEndNotice=false}
function onTaskBlocked(e){stageEndNotice=false;lockTip.value=e?.detail||task.hint||'已有事务进行中，请稍候。';clearTimeout(lockTipTimer);lockTipTimer=setTimeout(()=>{clearLockTip()},2800)}
function onStageEnded(e){onTaskBlocked(e);stageEndNotice=true}
watch(()=>task.busy,(busy)=>{
 if(!busy&&!stageEndNotice)clearLockTip()
 if(!busy&&needsList)refreshEncounters()
})
watch([()=>game.active,()=>game.clock.回合,()=>game.clock.时辰序号],([slot,round,phase],[oldSlot,oldRound,oldPhase])=>{
 if(slot!==oldSlot){
   if(oldSlot){++encSeq;encScene.value='';encounters.value=[];needsList=false;sceneStatus.value='';sceneError.value=false;refreshEncounters()}
   return
 }
 if((Number.isFinite(oldRound)&&Number.isFinite(round)&&round!==oldRound) ||
    (Number.isFinite(oldPhase)&&Number.isFinite(phase)&&phase!==oldPhase))refreshEncounters()
})
watch(()=>[game.active,game.clock.回合],([slot,round],[previousSlot,previousRound])=>{
 if(slot===previousSlot&&Number.isFinite(round)&&Number.isFinite(previousRound)&&round>previousRound){
  monthNotice.value=`已入${game.dateLabel} · 世界事务已结算，时段回到清晨。`
 }
 if(slot!==previousSlot)monthNotice.value=''
}, { flush: 'sync' })
watch(()=>route.path,(p)=>{menu.value=false;game.refresh();runScene(p)})
onMounted(()=>{game.startEvents();window.addEventListener('keydown',onKey);window.addEventListener('yzg2:task-blocked',onTaskBlocked);window.addEventListener('yzg2:stage-ended',onStageEnded);runScene(route.path)})
onBeforeUnmount(()=>{game.stopEvents();window.removeEventListener('keydown',onKey);window.removeEventListener('yzg2:task-blocked',onTaskBlocked);window.removeEventListener('yzg2:stage-ended',onStageEnded);clearTimeout(lockTipTimer);clearTimeout(sceneNoticeTimer)})
</script>
<style scoped>
.game-shell{--game-height:calc(100dvh - 104px);height:100dvh;display:grid;grid-template-rows:48px minmax(0,1fr) 56px;overflow:hidden;color:var(--ink);background:#15120e}
.scene-status{position:absolute;left:50%;top:16px;z-index:35;transform:translateX(-50%);width:max-content;max-width:min(720px,calc(100% - 32px));box-sizing:border-box;margin:0;padding:10px 14px;border:1px solid #c9a45c65;border-radius:3px;background:#21190fde;color:#ebd5ac;font-size:13px;text-align:center;box-shadow:0 8px 20px #0004}.scene-status.error{border-color:#b86c55;color:#f0c5b5}.scene-status button{margin-left:12px;border:0;border-bottom:1px solid currentColor;background:transparent;color:inherit;font:inherit;cursor:pointer}
.game-topbar{display:flex;align-items:center;gap:24px;position:relative;z-index:80;padding:0 24px;background:linear-gradient(90deg,#211a12,#191611);border-bottom:1px solid #c9a45c42;min-width:0}
.game-brand{display:flex;align-items:center;gap:10px;text-decoration:none;color:var(--jin);font-size:15px;letter-spacing:.1em;white-space:nowrap}.brand-seal{font-size:21px;color:#efdfbc;border:1px solid #a34e39;background:#712b21;padding:0 5px;line-height:30px}.current-place{font-size:13px;color:#b8a98c;border-left:1px solid #c9a45c40;padding-left:20px;white-space:nowrap}.game-clock{display:flex;align-items:baseline;gap:10px;margin-left:auto;white-space:nowrap;font-size:14px}.game-clock small{color:var(--jin);font-size:12px}.game-resource,.game-energy{display:flex;flex-direction:column;gap:1px}.game-resource>span,.game-energy>span{font-size:10px;color:var(--ink-dim)}.game-resource b,.game-energy b{font-weight:400;font-variant-numeric:tabular-nums;font-size:13px;white-space:nowrap}.game-energy small{font-size:10px;color:var(--ink-dim)}.top-actions{display:flex;gap:10px;align-items:center}
.game-viewport{position:relative;min-width:0;min-height:0;overflow:hidden}.game-nav{display:flex;justify-content:space-between;align-items:stretch;background:linear-gradient(0deg,#19140f,#241d15);border-top:1px solid #c9a45c50;z-index:75;min-width:0;padding:0 18px;gap:12px}.nav-places{display:flex;min-width:0;overflow-x:auto;scrollbar-width:none}.nav-places a,.nav-utilities button{display:flex;align-items:center;justify-content:center;gap:8px;text-decoration:none;color:#bdac8b;min-width:80px;padding:0 15px;white-space:nowrap;font:inherit;font-size:14px;border:0;border-top:2px solid transparent;background:transparent;cursor:pointer;transition:background .18s,color .18s}.nav-places a.router-link-exact-active{color:#f5deb0;border-top-color:var(--jin);background:linear-gradient(0deg,#c9a45c0a,#c9a45c18)}.nav-places a:hover,.nav-utilities button:hover{color:#f5deb0;background:#c9a45c15}.nav-utilities{display:flex;flex-shrink:0}.nav-utilities .month-button{color:#e8cd99;border-left:1px solid #c9a45c30}.nav-utilities .menu-button{min-width:66px;padding-inline:12px}.event-notice{position:fixed;right:24px;top:76px;z-index:90;display:flex;align-items:center;gap:14px;width:min(330px,calc(100vw - 32px));padding:16px;background:#292016ef;color:var(--ink);border:1px solid #b88d4e;border-radius:4px;box-shadow:0 12px 32px #0006;text-align:left;cursor:pointer;font:inherit}.notice-mark{display:grid;place-items:center;background:#92392b;border:1px solid #cf9d65;width:32px;height:36px;color:#f2d8ac}.event-notice b{display:block;font-size:15px;font-weight:400}.event-notice small{display:block;margin-top:5px;color:var(--ink-dim);font-size:12px}.event-notice>span:last-child{margin-left:auto}.connection-notice{position:fixed;top:62px;left:50%;transform:translateX(-50%);z-index:90;background:#572b20;color:#f4d7bd;font:inherit;font-size:12px;border:1px solid #b88751;padding:8px 14px;border-radius:3px;cursor:pointer;max-width:92vw}.notice-enter-active,.notice-leave-active{transition:transform .25s,opacity .25s}.notice-enter-from,.notice-leave-to{opacity:0;transform:translateX(16px)}.menu-save{margin-top:0;font-size:24px;color:var(--jin)}.menu-save small{font-size:12px;color:var(--ink-dim);display:block;margin-top:6px}.menu-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.menu-note{color:var(--ink-dim);font-size:13px;margin-bottom:0}
.month-short{display:none}@media(max-width:760px){.month-full{display:none}.month-short{display:inline}}
.nav-places a.task-locked{opacity:.45}.nav-utilities button:disabled{opacity:.45;cursor:default}.task-lock-tip{position:fixed;left:50%;bottom:66px;transform:translateX(-50%);z-index:95;padding:8px 16px;background:#292016f2;border:1px solid #b88d4e;border-radius:3px;color:#f0d9ae;font-size:13px;box-shadow:0 8px 22px #0007;white-space:normal;max-width:calc(100vw - 24px);box-sizing:border-box;pointer-events:none}
.game-clock { position:relative; display:block; }.game-clock>summary { display:flex; align-items:baseline; gap:10px; list-style:none; cursor:pointer; min-height:36px; padding:8px 0; box-sizing:border-box; }.game-clock>summary::-webkit-details-marker { display:none; }.clock-detail { position:absolute; right:0; top:42px; width:320px; max-width:85vw; padding:16px 20px; background:#242117f5; border:1px solid #b2975c; border-radius:3px; white-space:normal; box-shadow:0 12px 30px #0008; font-size:13px; line-height:1.8; }.clock-detail p { margin:0; }.clock-detail p+p { margin-top:12px; }.clock-detail ol { display:flex; list-style:none; padding:0; margin:15px 0; gap:6px; }.clock-detail li { flex:1; text-align:center; padding:6px; border:1px solid #c9a45c40; color:#b6ab94; }.clock-detail li.current { color:#f2d393; border-color:#d1b174; background:#c9a45c20; }.clock-detail li.passed { opacity:.55; }.month-notice { position:fixed; left:50%; top:64px; transform:translateX(-50%); max-width:calc(100vw - 32px); z-index:90; background:#28332aee; border:1px solid #bbac7e; color:#eee0ba; padding:12px 16px; box-shadow:0 8px 28px #0005; font-size:13px; }.month-notice button { background:transparent; border:0; color:#e0cb9a; font-size:20px; cursor:pointer; margin-left:16px; }
@media(max-width:1100px){.game-topbar{gap:14px;padding-inline:16px}.game-brand>span:last-child{display:none}.nav-places a{min-width:60px;padding-inline:12px}.current-place{padding-left:12px}}
@media(max-width:760px){.game-resource{display:none}.game-topbar{gap:10px;padding:0 12px}.current-place{border:0;padding:0}.game-clock{font-size:12px;flex-direction:column;gap:0}.game-clock small{font-size:10px}.game-energy{display:none}.top-actions{gap:6px}.game-nav{padding:0 4px;gap:2px}.nav-places a,.nav-utilities button{flex-direction:column;gap:3px;font-size:11px;min-width:56px;padding:6px 9px}.nav-utilities .month-button{min-width:65px}.nav-utilities .menu-button{min-width:46px;padding-inline:6px}.nav-places svg,.nav-utilities svg{width:20px;height:20px}.event-notice{right:16px}.menu-grid{gap:10px}}
@media(max-width:420px){.game-topbar{gap:8px;padding-inline:8px}.game-brand{gap:0}.brand-seal{font-size:18px;line-height:27px}.current-place{font-size:12px}.game-clock{font-size:11px}.game-clock small{font-size:9px}.top-actions{gap:4px}.game-topbar .estats .bell,.game-topbar .report-bell{min-height:32px;font-size:11px;padding:4px 7px}}
@media(max-width:760px){.game-clock>summary { flex-direction:column; gap:0; }.clock-detail { right:-80px; }}
.scene-status:not(.error) { pointer-events:none; }
.scene-status.error,.month-notice {
 display:flex; align-items:center; gap:8px; padding:4px 6px 4px 14px;
 width:max-content; box-sizing:border-box; overflow-wrap:anywhere; line-height:1.5; text-align:left;
}
.scene-status.error button,.month-notice button {
 flex:none; min-width:44px; min-height:44px; margin:0; border:0; border-radius:3px;
}
.scene-status.error button { text-decoration:underline; text-underline-offset:4px; }
.scene-status.error button:hover,.month-notice button:hover { background:#ebd5ac1a; }
.connection-notice { width:max-content; min-height:44px; box-sizing:border-box; }
.game-nav { position:relative; }
.nav-places { overflow:visible; }
.travel,.travel-links { display:flex; }
.travel-trigger {
 position:relative; display:flex; align-items:center; justify-content:center; gap:6px;
 background:none; color:#e6ca93; font:inherit; font-size:14px; border:0;
 border-top:2px solid transparent; padding:0 12px; min-height:44px; cursor:pointer;
}
.travel-trigger:hover,.travel-trigger[aria-expanded="true"]:focus-visible { background:#c9a45c14; }
.travel-trigger.current[aria-expanded="false"] { border-color:var(--jin); background:#c9a45c14; }
.travel-trigger .travel-arrow { width:14px; height:14px; }
.game-nav :is(button,a):focus-visible { outline:2px solid #e8c27c; outline-offset:-4px; }
@media(max-width:960px){
 .game-nav { display:grid; grid-template-columns:3fr 2fr; padding:0; gap:0; }
 .nav-places,.nav-utilities { display:grid; grid-auto-flow:column; grid-auto-columns:minmax(0,1fr); }
 .nav-places>a,.nav-utilities button,.nav-utilities .month-button,.nav-utilities .menu-button,.travel-trigger {
   width:100%; min-width:0; min-height:44px; padding:3px 0; font-size:12px; gap:2px; flex-direction:column;
 }
 .travel-trigger[aria-expanded="true"] { border-top-color:var(--jin); background:#c9a45c1a; }
 .travel-trigger .travel-arrow { position:absolute; top:9px; left:calc(50% + 12px); width:12px; height:12px; }
 .travel-links { position:absolute; bottom:calc(100% + 6px); left:50%; transform:translateX(-50%);
   width:min(460px,calc(100vw - 20px)); display:grid; grid-template-columns:repeat(5,minmax(0,1fr));
   background:linear-gradient(#332719,#1e170f); padding:6px; box-sizing:border-box;
   border:1px solid #ba935d; border-radius:7px; box-shadow:0 6px 28px #0009; }
 .travel-links a { min-width:0; flex-direction:column; padding:10px 0; gap:5px; font-size:13px; min-height:52px; }
 .travel-links a.router-link-exact-active { background:#b38b4626; }
}
</style>
