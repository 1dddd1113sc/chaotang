<template>
  <GameDialog :model-value="modelValue" title="御览指南" @update:model-value="$emit('update:modelValue',$event)">
    <ol class="help-steps">
      <li><b>第一次任命</b><p>进入朝堂点「首月指引」，从开科到授官逐步办理。可随时跳过或重看。</p></li>
      <li><b>移驾宫殿</b><p>底栏点「移驾」可展开养心殿、后宫、京城、山河和名册。手机上点空白处或按 Esc 收起。</p></li>
      <li><b>收起按钮</b><p>点各组标题或见闻条的「收起」，再点一次即可展开。收起后仍会显示待阅信件数。本机记住各组的显示方式。</p></li>
      <li><b>召臣问政</b><p>在朝堂点选阁臣，或在养心殿单独召见。点「谕」展开常用问句，核对姓名和内容后点「传旨」。阁臣换任时，前任的口谕会另存。</p></li>
      <li><b>按名册召见</b><p>同名时按身份和编号选人。展开「人物小传」查看近况。可在宗人府问皇嗣功课，在京城驿馆问来客所长，或从见闻中带着事由召见。</p></li>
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
