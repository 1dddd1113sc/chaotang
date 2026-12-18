<template>
  <main class="enter-screen" :style="{backgroundImage:`linear-gradient(90deg,#100d09d9, #100d0980),url('${sceneUrl('city_gate')}')`}">
    <button class="ui-btn subtle enter-back" :disabled="activating" @click="router.push(fromGame?'/palace':'/load')">{{ activating ? '正在载入存档…' : fromGame?'‹ 返回宫城':'‹ 返回选档' }}</button>
    <section class="enter-card" aria-live="polite">
      <p class="eyebrow">{{ isNew ? '新朝初立' : '再入宫阙' }}</p>
      <h1>{{ game.activeSave?.label || selectedLabel || '御驾入宫' }}</h1>
      <div class="gold-rule"></div>
      <p v-if="ready" class="enter-date">{{ game.dateLabel }} · {{ game.clock.时辰 || '百官候旨' }}</p>
      <template v-if="!error">
        <p v-if="!ready" class="enter-message">{{ phases[step] }}</p>
        <template v-else>
          <p class="prologue">{{ story[storyIndex] || '宫门徐开，百官候旨。山河与人心，皆待陛下裁决。' }}</p>
          <div v-if="story.length > 1" class="story-progress">{{ storyIndex + 1 }} / {{ story.length }}</div>
        </template>
        <ol class="load-progress" aria-label="入场载入进度"><li v-for="(label,i) in phases" :key="label" :class="{done:step>i || ready,current:step===i && !ready}"><span>{{ step>i || ready ? '✓' : i+1 }}</span>{{ label.replace('正在','').replace('…','') }}</li></ol>
        <button v-if="ready" class="ui-btn primary enter-go" @click="next">{{ storyIndex < story.length-1 ? '继续' : '入宫御政' }} →</button>
        <button v-if="ready && story.length>1" class="text-button" @click="enter">略过序章，直接入宫</button>
      </template>
      <div v-else role="alert" class="enter-error"><p>{{ error }}</p><button class="ui-btn primary" @click="prepare">重新载入</button></div>
    </section>
    <p class="enter-tip">点人物召对 · 拟办须朱批 · 已办事务自动保存</p>
  </main>
</template>
<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useRoute,useRouter,onBeforeRouteLeave,onBeforeRouteUpdate } from 'vue-router'
import { postJSON, sceneUrl } from '../api'
import { useGameSession } from '../game-session'
const route=useRoute(),router=useRouter(),game=useGameSession()
const step=ref(0),ready=ref(false),error=ref(''),selectedLabel=ref(''),story=ref([]),storyIndex=ref(0),activating=ref(false)
const isNew=computed(()=>route.query.new==='1')
const fromGame=computed(()=>route.query.from==='game')
const phases=['正在核对存档…','正在载入王朝…','正在迎驾入宫…']
let disposed=false,running=false
function prepareImage(url){return new Promise(resolve=>{const img=new Image();const timer=setTimeout(resolve,4000);img.onload=img.onerror=()=>{clearTimeout(timer);resolve()};img.src=url})}
async function prepare(){
 if(running)return
 running=true;error.value='';ready.value=false;step.value=0;story.value=[];storyIndex.value=0
 try{
  const j=await game.loadSlots();if(disposed)return
  const slot=String(route.query.slot || j.active || '')
  const selected=j.slots.find(s=>s.slot===slot)
  if(!selected)throw new Error('这份存档已不在册，请返回选择另一份。')
  selectedLabel.value=selected.label||'未题名王朝';step.value=1
  if(j.active!==slot){
   activating.value=true
   const a=await postJSON(`/api/save/${encodeURIComponent(slot)}/activate`,{})
   if(!a.ok)throw new Error(a.error||a.reason||'存档载入未完成')
  }
  if(disposed)return
  if(!(await game.refresh()))throw new Error('御案资料尚未就绪，请检查服务后重新载入。')
  if(disposed)return
  step.value=2
  await prepareImage(sceneUrl('city_gate'));if(disposed)return
  if(isNew.value){try{const p=JSON.parse(sessionStorage.getItem('yzg2_prologue')||'null');if(p?.slot===slot)story.value=(Array.isArray(p.story)?p.story:[p.story]).map(x=>typeof x==='string'?x:x?.text||x?.content||'').filter(Boolean)}catch{}}
  ready.value=true
 }catch(e){if(!disposed)error.value=e.message||'载入暂未完成，请重试。'}finally{running=false;activating.value=false}
}
function enter(){if(!ready.value)return;router.replace('/palace')}
function next(){if(storyIndex.value<story.value.length-1)storyIndex.value++;else enter()}
onBeforeRouteLeave(()=>activating.value ? false : undefined)
onBeforeRouteUpdate(()=>running ? false : undefined)
watch(()=>[route.query.slot,route.query.new],prepare)
onMounted(prepare);onBeforeUnmount(()=>{disposed=true})
</script>
<style scoped>
.enter-screen{height:100dvh;overflow:auto;background-size:cover;background-position:center;display:grid;place-items:center;position:relative;padding:80px 24px;color:var(--ink)}.enter-back{position:absolute;left:28px;top:24px;text-decoration:none}.enter-card{text-align:center;width:min(640px,100%);padding:38px;background:linear-gradient(180deg,#16110be8,#16110bba);border:1px solid #c9a45c40;border-radius:4px;box-shadow:0 20px 70px #0004}.eyebrow{font-size:13px;letter-spacing:.4em;color:var(--jin)}h1{font-size:42px;font-weight:400;letter-spacing:.2em;margin:16px 0}.gold-rule{width:70px;height:1px;background:var(--jin);margin:22px auto}.enter-date{color:var(--jin);font-size:14px}.prologue{line-height:2.1;font-size:18px;white-space:pre-line;max-height:32vh;overflow:auto}.enter-message{padding:24px 0}.story-progress{font-size:12px;color:var(--ink-dim)}.load-progress{display:flex;justify-content:center;gap:20px;list-style:none;padding:0;margin:30px 0;font-size:12px;color:#988c74}.load-progress li{display:flex;align-items:center;gap:6px}.load-progress span{border:1px solid currentColor;border-radius:50%;width:22px;height:22px;display:grid;place-items:center}.load-progress .done{color:#c9bd94}.load-progress .current{color:var(--jin)}.enter-go{min-width:180px;margin:4px auto 12px;display:block}.enter-error{color:#f1b39d}.enter-tip{position:absolute;bottom:22px;left:16px;right:16px;text-align:center;color:#bbae90;font-size:12px}.text-button{display:block;margin:0 auto}
@media(max-width:540px){.enter-screen{padding:80px 16px 60px}.enter-card{padding:24px 16px}h1{font-size:32px}.prologue{font-size:16px}.load-progress{gap:10px;font-size:11px}.load-progress li{flex-direction:column}.enter-back{left:16px;top:16px}}
</style>
