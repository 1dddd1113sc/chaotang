<template>
  <GameDialog :model-value="!!modelValue" :title="title" :busy="busy || approvalBusy" @update:model-value="close">
    <div class="da-body" :inert="!!staged || busy"><slot /></div>
    <p v-if="err" class="da-err" role="alert">{{ err }}</p>
    <p v-if="staged && !stagedSettled" class="da-keep">此奏已入御案。暂时关闭不会撤销，可随时回到本窗口继续批阅。</p>
    <div v-if="staged" class="da-stage"><Memorial :locked="busy || task.busy" :card="staged" :title="title" :rev="rev" @settled="onSettled" @busy="approvalBusy=$event" @hold="close" /></div>
    <template v-if="!staged" #footer>
      <span v-if="task.busy && !busy" class="da-wait" role="status">{{ task.holder?.owner === 'scene-enter' ? '正在载入场景，请稍候…' : task.hint }}</span>
      <button class="ui-btn primary" :disabled="busy || task.busy" @click="stage">{{ busy ? '拟办中…' : '拟办上奏' }}</button>
    </template>
  </GameDialog>
</template>
<script setup>
import { ref, watch, onBeforeUnmount } from 'vue'
import { useGameSession } from '../game-session'
import { onBeforeRouteLeave } from 'vue-router'
import { postJSON, getActiveSave } from '../api'
import { useTaskStore } from '../stores.js'
import Memorial from './Memorial.vue'
import GameDialog from './GameDialog.vue'
const props=defineProps({modelValue:[Boolean,String],title:{type:String,default:'拟办'},buildIntent:{type:Function,required:true}})
const emit=defineEmits(['update:modelValue','settled'])
const game=useGameSession(),task=useTaskStore(),staged=ref(null),stagedSettled=ref(false),err=ref(''),busy=ref(false),approvalBusy=ref(false),rev=ref(null)
let closeTimer=null,disposed=false,keepStagedOnClose=false
function resetStage(){staged.value=null;stagedSettled.value=false;rev.value=null;keepStagedOnClose=false}
// 留中后可在退朝或月度结算中办结，原窗口不再呈上已经用过的票据。
watch(()=>game.reviewedId,id=>{
 if(id && id===staged.value?.intent?._approval_id)resetStage()
})
function close(){
 if(busy.value||approvalBusy.value)return
 clearTimeout(closeTimer)
 if(staged.value&&!stagedSettled.value)keepStagedOnClose=true
 emit('update:modelValue',false)
}
watch(()=>props.modelValue,(v,old)=>{
 clearTimeout(closeTimer)
 if(v&&v!==old){
  const preserve=!old&&keepStagedOnClose
  if(!preserve)resetStage()
  keepStagedOnClose=false
  err.value=''
 }else if(!v&&old){
  err.value=''
  if(!staged.value||stagedSettled.value)resetStage()
 }
})
async function stage(){
 if(busy.value||task.busy||staged.value)return
 err.value='';let intent
 try{intent=props.buildIntent()}catch(e){err.value=e.message||'请补全参数';return}
 if(!intent){err.value='请先选定参数';return}
 busy.value=true
 try{
  await task.withTask('direct-stage',`拟办·${props.title}`,async()=>{
   const s=await getActiveSave();if(disposed)return
   if(s.rev==null)throw new Error('当前进度尚未载入，请重新读取。')
   rev.value=s.rev
   const r=await postJSON('/api/actions/stage',{intent,agent:intent.agent,slot:s.slot,expect_rev:s.rev});if(disposed)return
   if(r.ok){staged.value={...r.card,intent:r.intents?.[0]||r.card?.intent||intent};await game.refresh()}
   else err.value=r.reason||r.error||'拟办未成'
  })
 }catch(e){if(!disposed)err.value=(e&&e.code==='TASK_BUSY')?e.message:'拟办暂未完成：'+e.message}
 finally{if(!disposed)busy.value=false}
}
async function onSettled(ev){
 emit('settled',ev)
 await game.refresh();if(disposed)return
 if(ev?.op==='retry'){stagedSettled.value=false;const save=await getActiveSave();if(!disposed)rev.value=save.rev}
 else if(ev){stagedSettled.value=true;closeTimer=setTimeout(close,700)}
}
onBeforeRouteLeave(()=>{if(busy.value||approvalBusy.value)return false})
onBeforeUnmount(()=>{disposed=true;clearTimeout(closeTimer)})
</script>
<style scoped>
.da-wait{align-self:center;flex:1 1 180px;color:var(--jin);font-size:14px;line-height:1.6}
.da-body{font-size:14px;line-height:1.85}.da-body[inert]{opacity:.6}.da-keep{margin:16px 0 0;padding:10px 12px;color:var(--jin);background:#c9a45c12;border-left:2px solid #c9a45c99;font-size:13px}.da-stage{display:flex;justify-content:center;padding:20px 8px 8px}.da-stage :deep(.memorial){width:100%}.da-err{color:#efb4a2;font-size:14px}
</style>
