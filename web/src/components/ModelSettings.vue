<template>
 <GameDialog :model-value="modelValue" title="模型设置" :busy="loading || fetching || saving" @update:model-value="$emit('update:modelValue',$event)">
  <form class="model-settings" aria-busy="loading || fetching || saving" @submit.prevent="saveSettings">
   <p class="settings-intro">配置 OpenAI 兼容接口。设置保存在本机，保存后立即应用于所有角色，保留对话记忆。</p>
   <label class="field" for="llm-mode">连接方式</label>
   <select id="llm-mode" v-model="form.mode" :disabled="loading" @change="resetFeedback">
    <option value="auto">自动选择（优先直连）</option><option value="direct">OpenAI 兼容 API</option>
    <option v-if="form.mode==='gateway'" value="gateway">官方网关</option>
    <option value="rule">本地规则（离线）</option><option value="mock">演示应答</option>
   </select>
   <template v-if="showConnection">
    <label class="field" for="llm-base">API 地址</label>
    <input id="llm-base" v-model.trim="form.base_url" type="url" required :disabled="loading" placeholder="https://api.example.com/v1" autocomplete="url" spellcheck="false" @input="resetFeedback">
    <small class="help">填写到 <code>/v1</code>；自动拉取使用 <code>/models</code>。</small>
    <div class="field-label"><label class="field" for="llm-key">API Key</label><span v-if="hasKey" class="saved-key">已保存 {{ currentMask }}</span></div>
    <div class="key-row">
     <input id="llm-key" v-model="apiKey" :type="showKey?'text':'password'" :disabled="loading" :placeholder="hasKey&&!clearKey?'留空则保留现有 Key':'输入 API Key'" :autocomplete="showKey?'off':'new-password'" spellcheck="false" @input="clearKey=false;resetFeedback()">
     <button class="ui-btn subtle" type="button" :aria-label="showKey?'隐藏 API Key':'显示 API Key'" @click="showKey=!showKey">{{ showKey?'隐藏':'显示' }}</button>
    </div>
    <button v-if="hasKey" class="clear-key" type="button" @click="clearKey=true;apiKey='';hasKey=false;resetFeedback()">清除本机保存的 Key</button>
    <div class="models-heading"><div><label class="field" for="llm-model">模型</label><small class="help">可手动输入，也可自动获取后选择。</small></div><button class="ui-btn fetch-button" type="button" :disabled="!form.base_url||fetching||loading" @click="fetchModels"><span v-if="fetching" class="spinner" aria-hidden="true"></span>{{ fetching?'正在获取…':'自动获取模型' }}</button></div>
    <input id="llm-model" v-model.trim="form.model" :disabled="loading" required placeholder="例如 gpt-4.1-mini" autocomplete="off" list="llm-model-options" spellcheck="false" @input="resetFeedback">
    <datalist id="llm-model-options"><option v-for="item in models" :key="item.id" :value="item.id" /></datalist>
    <template v-if="models.length">
     <label class="field model-list-label" for="llm-model-list">已获取 {{ models.length }} 个模型</label>
     <select id="llm-model-list" v-model="form.model" @change="resetFeedback"><option v-for="item in models" :key="item.id" :value="item.id">{{ item.id }}<template v-if="item.owned_by"> · {{ item.owned_by }}</template></option></select>
    </template>
   </template>
   <p v-else class="offline-note">{{ form.mode==='mock'?'使用演示应答，不请求外部模型。':'使用内置规则应答，不请求外部模型。' }}</p>
   <div v-if="message" class="feedback success" role="status">{{ message }}</div>
   <div v-if="error" class="feedback error" role="alert">{{ error }}</div>
   <p v-if="loading" class="loading-note" role="status">正在读取本机设置…</p>
   <div class="settings-actions"><button class="ui-btn" type="button" :disabled="saving||fetching" @click="$emit('update:modelValue',false)">取消</button><button class="ui-btn primary" type="submit" :disabled="loading||saving||fetching">{{ saving?'正在保存…':'保存并应用' }}</button></div>
  </form>
 </GameDialog>
</template>
<script setup>
import { computed, reactive, ref, watch } from 'vue'
import GameDialog from './GameDialog.vue'
import { getJSON, postJSON } from '../api.js'
import { useGameSession } from '../game-session'
const props=defineProps({modelValue:Boolean})
const emit=defineEmits(['update:modelValue','applied'])
const game=useGameSession()
const form=reactive({mode:'auto',base_url:'',model:''})
const apiKey=ref(''),currentMask=ref(''),hasKey=ref(false),clearKey=ref(false),showKey=ref(false)
const models=ref([]),loading=ref(false),fetching=ref(false),saving=ref(false),message=ref(''),error=ref('')
const showConnection=computed(()=>['auto','direct'].includes(form.mode))
function resetFeedback(){message.value='';error.value=''}
async function loadSettings(){
 loading.value=true;error.value='';message.value=''
 try{
  const res=await getJSON('/api/settings');const s=res.settings||res
  form.mode=s.mode||'auto';form.base_url=s.base_url||'';form.model=s.model||''
  currentMask.value=s.api_key_mask||'';hasKey.value=!!s.has_api_key
  apiKey.value='';clearKey.value=false
 }catch(e){error.value=e.message||'读取设置失败'}finally{loading.value=false}
}
async function fetchModels(){
 if(fetching.value)return
 fetching.value=true;error.value='';message.value=''
 try{
  const res=await postJSON('/api/settings/models',{base_url:form.base_url,api_key:apiKey.value,model:form.model},{timeoutMs:35000})
  if(!res.ok)throw new Error(res.error||res.reason||'获取模型失败')
  models.value=res.models||[];form.model=res.selected||models.value[0]?.id||form.model
  message.value=`连接成功，已获取 ${res.count} 个模型。请确认模型后保存。`
 }catch(e){error.value=e.message||'获取模型失败'}finally{fetching.value=false}
}
async function saveSettings(){
 saving.value=true;message.value='';error.value=''
 try{
  const res=await postJSON('/api/settings',{...form,api_key:apiKey.value,clear_key:clearKey.value})
  if(!res.ok)throw new Error(res.error||res.reason||'保存设置失败')
  const s=res.settings||{};currentMask.value=s.api_key_mask||'';hasKey.value=!!s.has_api_key;clearKey.value=false;apiKey.value=''
  message.value=`已保存并应用到 ${res.updated_agents||0} 个现有会话。`
  emit('applied',s);game.refresh()
 }catch(e){error.value=e.message||'保存设置失败'}finally{saving.value=false}
}
watch(()=>props.modelValue,open=>{if(open){models.value=[];loadSettings()}})
</script>
<style scoped>
.model-settings{display:grid;gap:10px;line-height:1.5}.settings-intro{margin:0 0 8px;color:var(--ink-dim);font-size:13px;line-height:1.8}.field{font-size:13px;color:var(--jin);margin-top:4px}.model-settings input,.model-settings select{width:100%;box-sizing:border-box;min-height:44px;padding:9px 12px;border:1px solid #80643a;border-radius:4px;background:#100e0bea;color:var(--ink);font:inherit;font-size:14px;outline-offset:3px}.model-settings input:focus,.model-settings select:focus{border-color:#e1bd7c;outline:2px solid #c9a45c40}.model-settings input:disabled,.model-settings select:disabled{opacity:.6}.help{display:block;color:var(--ink-dim);font-size:12px}.help code{color:#c9b88f}.field-label,.models-heading{display:flex;align-items:end;justify-content:space-between;gap:12px;margin-top:6px}.saved-key{font-size:12px;color:#bba983;overflow-wrap:anywhere}.key-row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px}.key-row .ui-btn{min-width:66px;min-height:44px}.clear-key{justify-self:start;min-height:32px;border:0;background:none;color:#bd9b77;text-decoration:underline;text-underline-offset:3px;cursor:pointer;font:inherit;font-size:12px}.models-heading{align-items:center;margin-top:8px}.fetch-button{flex-shrink:0;min-height:44px;display:flex;align-items:center;justify-content:center;gap:8px}.model-list-label{margin-top:4px}.spinner{width:14px;height:14px;border:1px solid #d8bb7950;border-top-color:#e9cc94;border-radius:50%;animation:spin .8s linear infinite}.feedback{padding:10px 12px;border:1px solid;border-radius:4px;font-size:13px;line-height:1.7;overflow-wrap:anywhere}.feedback.success{color:#c9ddb4;background:#33432845;border-color:#75885c}.feedback.error{color:#efc2ad;background:#54271f50;border-color:#a5634d}.settings-actions{display:flex;justify-content:flex-end;gap:12px;margin-top:10px;padding-top:16px;border-top:1px solid #c9a45c30}.settings-actions .ui-btn{min-height:44px}.loading-note,.offline-note{font-size:13px;color:var(--ink-dim)}button:disabled{opacity:.55;cursor:default}@keyframes spin{to{transform:rotate(360deg)}}@media(prefers-reduced-motion:reduce){.spinner{animation:none}}@media(max-width:540px){.models-heading{align-items:stretch;flex-direction:column}.fetch-button{width:100%}.field-label{align-items:start;flex-direction:column;gap:2px}.settings-actions>*{flex:1}}
</style>
