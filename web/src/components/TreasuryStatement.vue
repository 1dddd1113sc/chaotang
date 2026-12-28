<template>
  <section v-if="statement" class="statement" aria-label="季度对账单">
    <h3>{{ preview ? '季度对账预览' : statement.settled ? '已结季度账' : '本季对账单' }} · 第 {{ statement.turn }} 回合</h3>
    <dl>
      <div><dt>期初现银</dt><dd>{{ fmt(statement.opening) }}</dd></div>
      <div><dt>即时扣款</dt><dd>{{ fmt(-statement.spent || 0) }}</dd></div>
      <div v-if="statement.other"><dt>其他收支净额</dt><dd>{{ fmt(statement.other) }}</dd></div>
      <div><dt>季度入账{{ statement.settled ? '' : '（未到期）' }}</dt><dd>{{ fmt(statement.amount) }}</dd></div>
      <div class="balance"><dt>{{ preview ? '预计结余' : '期末结余' }}</dt><dd>{{ fmt(statement.closing) }}</dd></div>
    </dl>
    <details v-if="statement.rows.length">
      <summary>核对 {{ statement.rows.length }} 笔月账</summary>
      <div v-for="([income, expense], i) in statement.rows" :key="i" class="bill">
        <span>岁入 {{ fmt(income) }}</span><span>岁出 {{ fmt(expense) }}</span><span>盈余 {{ fmt(income - expense) }}</span>
      </div>
      <p>满三笔按平均盈余向下取整，不足三笔取末笔盈余。</p>
    </details>
    <p v-if="!statement.settled">月账盈余在季结时计入国库。</p>
  </section>
</template>
<script setup>
defineProps({ statement: Object, preview: Boolean })
const fmt = n => n.toLocaleString('zh-CN') + ' 两'
</script>
<style scoped>
.statement { font-variant-numeric:tabular-nums; font-size:14px; line-height:1.7; margin:14px 0; color:var(--ink) }
h3 { font-size:15px; color:var(--jin); font-weight:500; margin:0 0 6px }
dl, dd { margin:0 }
dl div, .bill { display:flex; align-items:baseline; justify-content:space-between; flex-wrap:wrap; gap:2px 12px; padding:3px 0 }
dd { margin-left:auto; overflow-wrap:anywhere }
.balance { border-top:1px solid #c9a45c55; padding-top:6px; color:var(--jin) }
summary { cursor:pointer; padding:10px 0; color:var(--jin) }
p,.bill { margin:3px 0; font-size:13px; color:var(--ink-dim) }
.bill { border-bottom:1px solid #c9a45c35 }
</style>
