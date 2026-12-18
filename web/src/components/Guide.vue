<template>
  <!-- 首入引导：一次性 overlay（localStorage 记住，只弹一次） -->
  <div v-if="show" class="guide-mask" @click="dismiss">
    <div class="guide-card" @click.stop>
      <div class="guide-title">御览须知</div>
      <ol class="guide-list">
        <li><b>点宫殿</b> —— 移驾各场合：朝堂问政、养心殿召对、后宫临幸、京城微服。</li>
        <li><b>点立绘</b> —— 单独召对；输入框里 <b>@名号</b> 可当众传旨换人。</li>
        <li><b>奏折（要批）</b> —— 阁臣/二级界面所拟动作皆上折子，朱批「准」才真落存档；待批不批完，退朝会拦一道。</li>
        <li><b>奏报（只看）</b> —— 顶栏朱匣收军情民变与预警，<b>只报不批</b>；看完可「召某臣对奏」追问，或「去批折」转入朝堂办事。</li>
      </ol>
      <button class="guide-ok" @click="dismiss">朕知道了</button>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'

const KEY = 'yzg2_guide_seen'
const show = ref(false)

onMounted(() => {
  try { show.value = !localStorage.getItem(KEY) } catch (e) { /* 无存储则不弹 */ }
})
function dismiss() {
  show.value = false
  try { localStorage.setItem(KEY, '1') } catch (e) {}
}
</script>

<style scoped>
.guide-mask {
  position: fixed; inset: 0; z-index: 200;
  background: rgba(10, 8, 5, .72);
  display: flex; align-items: center; justify-content: center;
}
.guide-card {
  width: 460px; max-width: 90vw;
  background:
    linear-gradient(90deg, rgba(0,0,0,.06), transparent 6%, transparent 94%, rgba(0,0,0,.06)),
    linear-gradient(180deg, #efe3c6, #ddcba6);
  border: 1px solid #a98f5f; border-radius: 5px;
  box-shadow: 0 24px 70px rgba(0,0,0,.8);
  padding: 1.4rem 1.6rem; color: #332614;
}
.guide-title { font-size: 1.25rem; font-weight: 700; letter-spacing: .4em;
  color: #7a2e22; text-align: center; margin-bottom: 1rem; padding-left: .4em; }
.guide-list { margin: 0 0 1.2rem; padding-left: 1.4rem; line-height: 2.1; font-size: .92rem; }
.guide-list b { color: #7a2e22; }
.guide-ok {
  display: block; margin: 0 auto; cursor: pointer; font-family: inherit;
  background: linear-gradient(180deg, #b03a30, #7e2019); color: #f3e6c8;
  border: 1px solid var(--jin, #c9a45c); border-radius: 3px;
  padding: .5rem 2.2rem; font-size: 1rem; letter-spacing: .3em;
}
</style>
