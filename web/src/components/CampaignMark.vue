<template>
  <span class="campaign-mark" :data-mark="label">
    <svg aria-hidden="true" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8"
         stroke-linecap="round" stroke-linejoin="round"><path :d="paths[label]" /></svg>{{ label }}
  </span>
</template>

<script setup>
defineProps({ label: { type: String, required: true } })
const paths = {
  可战: 'M10 2 17 5v5q0 4-7 8-7-4-7-8V5Z M6 9l3 3 5-5',
  缺兵: 'M10 2 18 17H2Z M10 7v4 M10 14v.2',
  相持: 'M2 6h15l-4-4 M18 14H3l4 4',
  易主: 'M4 18V2 M4 3h12l-3 4 3 4H4',
}
</script>

<style scoped>
.campaign-mark { display:inline-flex; align-items:center; gap:.25em; white-space:nowrap;
  padding:.15em .45em; border:1px solid currentColor; background:#211914; border-radius:3px;
  font-size:14px; line-height:1.4; color:#f2d598; vertical-align:middle; }
.campaign-mark svg { width:1.2em; height:1.2em; }
[data-mark="可战"] { color:#c3e5b9; }
[data-mark="缺兵"] { color:#f6b69e; }
[data-mark="相持"] { color:#d1dcf4; }
</style>
