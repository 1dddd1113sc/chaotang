<template>
  <GameDialog :model-value="modelValue" title="御览指南" @update:model-value="$emit('update:modelValue',$event)">
    <ol class="help-steps">
      <li><b>移驾宫殿</b><p>从宫城或底栏进入朝堂、养心殿、后宫与京城。每处保留自己的事务和人物。</p></li>
      <li><b>召臣问政</b><p>点人物选择召对对象，写下口谕后点「传旨」。快捷问句先填入口谕；发出后，阁臣依次查证、奏对。</p></li>
      <li><b>御笔朱批</b><p>阁臣拟办会呈入「待批奏折」。核对事项再准奏或驳回，批准后才写入存档。</p></li>
      <li><b>储秀殿选</b><p>从后宫移驾储秀殿，传旨开选秀。逐人召前问话，再裁定册入后宫、留居或退选，裁定须经御批。</p></li>
      <li><b>时段与新月</b><p>每轮分清晨、晌午、晚上、深夜。行动与一场召对办结耗时，跨过深夜即进入下月，人物和国事一并结算。「推进一月」可先预览，再结束本轮。</p></li>
    </ol>
    <p class="muted">已完成的事务自动保存。返回主菜单后，可从「继续御政」回到当前王朝。</p>
    <template #footer><button class="ui-btn primary" @click="$emit('update:modelValue',false)">朕知道了</button></template>
  </GameDialog>
</template>
<script setup>
import GameDialog from './GameDialog.vue'
defineProps({ modelValue: Boolean }); defineEmits(['update:modelValue'])
</script>
<style scoped>.help-steps{margin:0;padding-left:22px}.help-steps li{padding-left:6px;margin-bottom:18px}.help-steps b{color:var(--jin);font-size:16px}.help-steps p{margin:4px 0;font-size:14px}.muted{font-size:13px;color:var(--ink-dim)}</style>
