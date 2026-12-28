<template>
 <div v-if="primary || !inShell" class="report-desk">
  <button class="ui-btn report-bell" :aria-expanded="open" @click="open=!open">奏报<span v-if="game.unread" class="report-badge">{{ game.unread > 9 ? '9+' : game.unread }}</span></button>
  <GameDialog v-model="open" title="御前奏报">
   <p class="report-note">军情、预警与御案回响在此留存。需裁定的拟办，请到朝堂批阅。</p>
   <div class="report-tools"><button class="text-button" :disabled="!game.unread" @click="game.markRead()">全部已阅</button><button class="ui-btn" @click="goPending">待批奏折 <span v-if="game.pending">{{ game.pending }}</span> →</button></div>
   <p v-if="!game.reports.length" class="report-empty">案上清净，暂无新奏。<small>新奏到来时会在此留存。</small></p>
   <article v-for="it in game.reports" :key="it.key" class="report-item" :class="{read:it.read}">
    <header><span class="level">{{ it.level }}</span><h3>{{ it.title }}</h3><small>{{ it.who }}</small></header>
    <p>{{ it.text }}</p>
    <footer><button v-if="it.role" class="ui-btn" @click="summon(it)">召臣追问</button><button class="text-button" :disabled="it.read" @click="game.markRead(it.key)">{{ it.read ? '已阅' : '标记已阅' }}</button></footer>
   </article>
  </GameDialog>
 </div>
</template>
<script setup>
import { ref,inject,onMounted,onBeforeUnmount } from 'vue'
import { useRouter,useRoute } from 'vue-router'
import { useGameSession } from '../game-session'
import GameDialog from './GameDialog.vue'
const props=defineProps({primary:Boolean}),inShell=inject('game-shell',false)
const game=useGameSession(),router=useRouter(),route=useRoute(),open=ref(false)
function openDesk(){open.value=true}
function goPending(){open.value=false;router.push({path:'/court',query:{panel:'pending'}})}
function summon(it){game.markRead(it.key);open.value=false;router.push({path:'/chat/'+encodeURIComponent(it.role),query:{from:route.path.slice(1),slot:game.active,say:'请详奏：'+it.title}})}
onMounted(()=>{if(props.primary||!inShell)window.addEventListener('yzg2:open-memorial-desk',openDesk)})
onBeforeUnmount(()=>window.removeEventListener('yzg2:open-memorial-desk',openDesk))
</script>
<style scoped>
.report-bell{position:relative;min-height:34px!important;font-size:13px!important;padding:5px 12px!important}.report-badge{background:#a13d2f;color:#ffe4c1;border:1px solid #d5a45c;border-radius:20px;min-width:18px;height:18px;padding:0 4px;display:grid;place-items:center;font-size:10px;position:absolute;right:-6px;top:-7px}.report-note{margin-top:0;color:var(--ink-dim);font-size:14px}.report-tools{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:20px}.report-item{border-top:1px solid #c9a45c35;padding:18px 0}.report-item header{display:flex;align-items:center;gap:10px}.report-item h3{font-size:16px;margin:0;font-weight:500;color:var(--jin)}.report-item small{margin-left:auto;color:var(--ink-dim);font-size:12px}.level{background:#8b392e;border:1px solid #bd9057;padding:0 5px;font-size:12px}.report-item p{font-size:14px;white-space:pre-line}.report-item footer{display:flex;gap:14px;align-items:center}.report-item.read{opacity:.7}.report-empty{text-align:center;padding:28px 0;font-size:18px;color:var(--jin)}.report-empty small{display:block;margin-top:12px;color:var(--ink-dim);font-size:13px}
</style>
