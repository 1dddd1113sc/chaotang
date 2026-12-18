<template>
  <main class="start-screen" :style="{ '--start-bg': `url('${sceneUrl('court_overlook')}')` }">
    <div class="start-art" aria-hidden="true"></div>
    <header class="start-top"><span class="edition">御览 · 王朝纪</span><span class="edition">皇帝养成</span></header>
    <section class="start-content">
      <p class="eyebrow">一朝山河 · 万世兴衰</p>
      <h1>皇帝<span>成长计划<span class="title-number">2</span></span></h1>
      <p class="start-intro">执掌山河，亲历一世帝王。</p>
      <nav class="start-actions" aria-label="开始游戏">
        <button class="start-continue" :disabled="loading || !activeSave || !!error" @click="resume">
          <span>{{ loading ? '正在读取存档…' : '继续御政' }}</span><GameIcon name="arrow" />
          <small v-if="activeSave && !loading">{{ activeSave.label || '未题名王朝' }} · 上次进度</small>
          <small v-else-if="!loading">{{ error ? '存档读取暂未完成' : '从开创新朝开始第一局' }}</small>
        </button>
        <router-link class="start-link" to="/newgame"><span>开创新朝</span><small>立国建号，开启新篇</small></router-link>
        <router-link class="start-link" to="/load"><span>载入存档</span><small>选择另一段王朝</small></router-link>
        <button class="start-link guide-link" @click="help=true"><span>御览指南</span><small>移驾 · 召对 · 朱批</small></button>
      </nav>
      <div v-if="error" class="entry-error" role="alert">{{ error }} <button class="text-button" @click="load">重新读取</button></div>
    </section>
    <aside class="start-verse" aria-hidden="true"><span>垂拱听政</span><i></i><span>天下归心</span></aside>
    <footer class="start-footer"><span>以御笔，书写你的王朝</span><button class="text-button" @click="toggleMotion">{{ reduced ? '开启动画' : '减少动态' }}</button></footer>
    <GameHelp v-model="help" />
  </main>
</template>
<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { sceneUrl } from '../api'
import { useGameSession } from '../game-session'
import GameIcon from '../components/GameIcon.vue'
import GameHelp from '../components/GameHelp.vue'
const game=useGameSession(), router=useRouter()
const loading=ref(true), error=ref(''), help=ref(false)
const reduced=ref(document.documentElement.dataset.motion==='reduced')
const activeSave=computed(()=>game.activeSave)
let disposed=false
async function load(){
  loading.value=true;error.value=''
  try{await game.loadSlots()}catch{if(!disposed) error.value='存档服务暂未连通。'}
  finally{if(!disposed)loading.value=false}
}
function resume(){if(activeSave.value)router.push({path:'/enter',query:{slot:activeSave.value.slot}})}
function toggleMotion(){reduced.value=!reduced.value;document.documentElement.dataset.motion=reduced.value?'reduced':'full';try{localStorage.setItem('yzg2_motion',reduced.value?'reduced':'full')}catch{}}
onMounted(load);onBeforeUnmount(()=>{disposed=true})
</script>
<style scoped>
.start-screen{height:100dvh;position:relative;isolation:isolate;overflow:auto;background:#15130f;color:var(--ink)}
.start-art{position:absolute;inset:0;z-index:-2;background:var(--start-bg) center/cover no-repeat;animation:start-reveal .6s ease both}
.start-screen:before{content:'';position:absolute;inset:0;z-index:-1;background:linear-gradient(90deg,#100e0bf2 0%,#17130dd9 25%,#17130d50 52%,transparent 75%),linear-gradient(0deg,#100c09b3,transparent 22%)}
.start-top{display:flex;justify-content:space-between;align-items:center;padding:30px 42px}.edition{font-size:12px;letter-spacing:.24em;color:#d1c1a4}
.start-content{width:min(420px,43vw);margin:clamp(16px,4vh,55px) 0 70px clamp(36px,7vw,110px)}
.eyebrow{font-size:13px;letter-spacing:.34em;color:var(--jin);margin:0 0 18px}h1{font-weight:500;font-size:clamp(48px,5vw,76px);line-height:1.26;letter-spacing:.12em;margin:0;color:#f0e2c4;text-shadow:0 4px 25px #0007}h1>span{display:block;font-size:.65em;letter-spacing:.15em}.title-number{font-size:1.13em;margin-left:8px;font-family:Georgia,serif;color:var(--jin)}
.start-intro{color:#b9aa90;font-size:14px;letter-spacing:.1em;margin:20px 0 34px}.start-actions{display:grid;gap:10px;max-width:330px}
.start-continue{display:grid;grid-template-columns:1fr auto;align-items:center;text-align:left;padding:17px 20px;color:#ffe9c1;background:linear-gradient(105deg,#a13c2e,#70251d);border:1px solid #c9a45c80;border-radius:3px;font:inherit;cursor:pointer;box-shadow:0 6px 22px #0003;transition:transform .18s,filter .18s}.start-continue>span{font-size:21px;letter-spacing:.15em}.start-continue small{grid-column:1/-1;font-size:12px;opacity:.8;margin-top:6px}.start-continue:hover:enabled{filter:brightness(1.15);transform:translateX(3px)}.start-continue:disabled{opacity:.5;cursor:default}
.start-link{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:15px 4px 15px 18px;border:0;border-bottom:1px solid #c9a45c30;text-decoration:none;font:inherit;color:#e0d0ad;background:transparent;text-align:left;cursor:pointer;transition:background .18s,color .18s}.start-link>span{font-size:18px;letter-spacing:.12em}.start-link small{font-size:12px;color:#ac9c81}.start-link:hover{background:#b9914620;color:#ffdfa0}.guide-link>span{font-size:15px}.guide-link{border-bottom:0}
.start-verse{position:absolute;right:5%;top:31%;display:flex;align-items:center;gap:20px;writing-mode:vertical-rl;color:#f3e3c4;text-shadow:0 2px 8px #000;font-size:17px;letter-spacing:.5em}.start-verse i{height:60px;width:1px;background:#c9a45c88}
.start-footer{position:absolute;bottom:20px;left:42px;right:42px;display:flex;align-items:center;justify-content:space-between;color:#b3a389;font-size:12px;letter-spacing:.15em}.entry-error{margin-top:16px;font-size:14px;color:#efb4a2}
@keyframes start-reveal{from{opacity:0;transform:scale(1.015)}to{opacity:1;transform:scale(1)}}
@media(max-height:750px) and (min-width:701px){.start-top{padding-top:22px}.start-content{margin-top:10px}.start-intro{margin:12px 0 18px}h1{font-size:54px}.start-link{padding-top:11px;padding-bottom:11px}.start-continue{padding:13px 18px}}
@media(max-width:700px){.start-top{padding:24px}.edition{font-size:10px}.start-content{width:auto;margin:6vh 28px 90px;max-width:380px}.start-screen:before{background:linear-gradient(90deg,#100e0be8,#17130da8 70%,#17130d66)}.start-art{background-position:62% center}.start-verse{display:none}h1{font-size:55px}.start-actions{max-width:none}.start-footer{left:28px;right:28px;font-size:10px;letter-spacing:0}.start-intro{margin-bottom:26px}}
</style>
