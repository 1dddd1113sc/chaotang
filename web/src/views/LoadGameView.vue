<template>
  <main class="load-screen" :style="{ '--load-bg': `url('${sceneUrl('study_night')}')` }">
    <header class="entry-header"><router-link class="ui-btn subtle" :to="backTo">{{ fromGame ? '‹ 返回宫城' : '‹ 返回' }}</router-link><span>御览 · 王朝纪</span></header>
    <section class="load-content">
      <div class="load-heading"><p class="eyebrow">旧卷重启 · 山河如故</p><h1>载入存档</h1><p>选择一段王朝，续写未竟之事。</p></div>
      <div v-if="loading" class="load-feedback" role="status">正在取来王朝卷宗…</div>
      <div v-else-if="error" class="load-feedback" role="alert"><p>{{ error }}</p><button class="ui-btn" @click="load">重新读取</button></div>
      <div v-else-if="!slots.length" class="load-feedback"><h2>卷宗尚空</h2><p>立国建号，写下第一段王朝。</p><router-link class="ui-btn primary" :to="newGameTo">开创新朝 →</router-link></div>
      <div v-else class="save-layout">
        <div class="save-list" aria-label="可选存档">
          <button v-for="(s,i) in slots" :key="s.slot" class="save-card" :class="{ selected: selected===s.slot }" :aria-pressed="selected===s.slot" @click="selected=s.slot">
            <span class="save-number">{{ String(i+1).padStart(2,'0') }}</span><span class="save-copy"><strong>{{ s.label || '未题名王朝' }}</strong><small>{{ formatDate(s.saved_at) }} · 第 {{ s.rev ?? '—' }} 次记录</small></span><span class="save-tag">{{ s.slot===active?'上次御政':selected===s.slot?'已选择':'›' }}</span>
          </button>
        </div>
        <aside class="save-detail" v-if="picked">
          <div class="save-seal" aria-hidden="true">御</div><p class="eyebrow">待启卷宗</p><h2>{{ picked.label || '未题名王朝' }}</h2>
          <dl><div><dt>最后记档</dt><dd>{{ formatDate(picked.saved_at) }}</dd></div><div><dt>进度记录</dt><dd>第 {{ picked.rev ?? '—' }} 次</dd></div></dl>
          <p class="detail-note">入宫后继续这份存档的进度。其他王朝卷宗保留在册。</p>
          <button class="ui-btn primary enter-save" :disabled="entering" @click="enter">{{ entering?'正在启卷…':'载入此档' }} →</button>
        </aside>
      </div>
    </section>
  </main>
</template>
<script setup>
import { ref,computed,onMounted,onBeforeUnmount } from 'vue'
import { useRouter,useRoute } from 'vue-router'
import { getJSON,sceneUrl } from '../api'
const router=useRouter(),route=useRoute()
const slots=ref([]),active=ref(''),selected=ref(''),loading=ref(true),error=ref(''),entering=ref(false)
const picked=computed(()=>slots.value.find(s=>s.slot===selected.value))
const fromGame=computed(()=>route.query.from==='game')
const backTo=computed(()=>fromGame.value?'/palace':'/')
const newGameTo=computed(()=>fromGame.value?'/newgame?from=game':'/newgame')
let controller=null,version=0
function formatDate(value){const d=new Date(Number(value)*1000);return Number.isFinite(d.getTime())?d.toLocaleString('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}):'日期待补'}
async function load(){
 const v=++version;controller?.abort();controller=new AbortController();loading.value=true;error.value=''
 try{const j=await getJSON('/api/save/slots',{signal:controller.signal});if(v!==version)return;if(!Array.isArray(j.slots))throw new Error(j.error||'卷宗列表暂未就绪');slots.value=j.slots;active.value=j.active||'';if(!slots.value.some(s=>s.slot===selected.value))selected.value=slots.value.find(s=>s.slot===active.value)?.slot||slots.value[0]?.slot||''}
 catch(e){if(v===version&&e.name!=='AbortError')error.value='卷宗读取未完成：'+e.message}
 finally{if(v===version)loading.value=false}
}
async function enter(){if(entering.value||!picked.value)return;entering.value=true;try{await router.push({path:'/enter',query:{slot:picked.value.slot,...(fromGame.value?{from:'game'}:{})}})}finally{entering.value=false}}
onMounted(load);onBeforeUnmount(()=>{version++;controller?.abort()})
</script>
<style scoped>
.load-screen{height:100dvh;overflow:auto;position:relative;background:linear-gradient(90deg,#15110ef5,#15110ec9 62%,#15110e80),var(--load-bg) center/cover no-repeat;color:var(--ink);padding:24px clamp(20px,5vw,72px) 56px}.entry-header{display:flex;align-items:center;justify-content:space-between;gap:24px}.entry-header>span{font-size:12px;letter-spacing:.2em;color:#b6a687}.load-content{width:min(1120px,100%);margin:40px auto 0}.eyebrow{font-size:12px;letter-spacing:.25em;color:var(--jin);margin:0 0 14px}.load-heading h1{font-size:38px;font-weight:400;letter-spacing:.2em;margin:0}.load-heading>p:last-child{font-size:14px;color:#beae90;margin:16px 0 30px}.save-layout{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(280px,1fr);gap:32px;align-items:start}.save-list{display:grid;gap:10px}.save-card{width:100%;display:flex;align-items:center;gap:18px;min-height:86px;background:linear-gradient(110deg,#30271bdd,#19150fdd);border:1px solid #a180474f;border-radius:4px;padding:16px 20px;color:var(--ink);font:inherit;text-align:left;cursor:pointer;transition:background .18s,border-color .18s,transform .18s}.save-card:hover{border-color:#c9a45caa;transform:translateX(3px)}.save-card.selected{border-color:#d5b170;background:linear-gradient(110deg,#57382b,#302319)}.save-number{font:20px Georgia,serif;color:#aa8750}.save-copy{min-width:0;display:grid;gap:8px}.save-copy strong{font-weight:400;font-size:19px;color:#efdbb5}.save-copy small{font-size:12px;color:#b9a789;line-height:1.5}.save-tag{margin-left:auto;white-space:nowrap;font-size:12px;color:#ceb17b}.save-detail{position:sticky;top:24px;padding:32px;border:1px solid #b28e4e70;background:linear-gradient(145deg,#32271cee,#18130ee8);border-radius:5px}.save-seal{width:42px;height:45px;display:grid;place-items:center;background:#833728;border:1px solid #c39358;font-size:27px;color:#f2d6a7;margin-bottom:28px}.save-detail h2{font-size:30px;font-weight:400;letter-spacing:.12em;margin:10px 0 24px;color:#ead3a6}.save-detail dl{font-size:13px;line-height:1.8;border-block:1px solid #b38c4938;padding:16px 0;margin-bottom:22px}.save-detail dl>div{display:flex;justify-content:space-between;gap:12px;margin:4px 0}.save-detail dt{color:#ad9b7c;flex-shrink:0}.save-detail dd{margin:0;text-align:right;color:#d9c7a5}.detail-note{font-size:13px;line-height:1.8;color:#bda98b;margin:0 0 24px}.enter-save{width:100%}.load-feedback{margin:40px 0;padding:36px;background:#21190fbb;border:1px solid #b38c4944;border-radius:4px;line-height:1.9}.load-feedback h2{font-size:24px;font-weight:400;color:var(--jin)}
@media(max-width:760px){.load-screen{padding:20px 16px 36px}.load-content{margin-top:32px}.load-heading h1{font-size:30px}.save-layout{grid-template-columns:1fr;gap:20px}.save-card{padding:14px;gap:12px}.save-copy strong{font-size:18px}.save-tag{font-size:11px}.save-detail{position:static;padding:22px}.save-seal{display:none}.save-detail h2{font-size:25px}.entry-header>span{font-size:10px}}
</style>
