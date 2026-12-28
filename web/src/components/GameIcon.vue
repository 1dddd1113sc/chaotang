<template><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="paths[name] || paths.palace" /></svg></template>
<script setup>
defineProps({ name: String })
const paths = {
 up:'m5 15 7-7 7 7',
 down:'m5 9 7 7 7-7',
 places:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
 palace:'M3 10 12 3l9 7M2 11h20M5 11v9m14-9v9M3 21h18M9 21v-7h6v7',
 court:'M3 7h18M5 7V4h14v3M6 10v9m6-9v9m6-9v9M3 21h18',
 yangxin:'M3 5h18v14H3zM7 9h10M7 13h6M7 16h4',
 harem:'M12 21V10M12 14C1 14 3 3 12 10M12 14c11 0 9-11 0-4M12 10C5 4 12 1 12 1s7 3 0 9',
 city:'M2 21h20M4 21V9h6v12m4 0V4h6v17M6 12h2m-2 4h2m8-8h2m-2 4h2m-2 4h2',
 map:'m3 5 6-2 6 2 6-2v16l-6 2-6-2-6 2V5Zm6-2v16m6-14v16',
 scroll:'M7 3h12v15H7M7 3a3 3 0 0 0-3 3v12a3 3 0 0 0 3 3h12v-3H7a3 3 0 0 0 0 3M10 7h6m-6 4h6',
 menu:'M4 6h16M4 12h16M4 18h16',
 moon:'M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11Z',
 people:'M15 7a3 3 0 1 1-6 0 3 3 0 0 1 6 0ZM5 21v-3a7 7 0 0 1 14 0v3M3 10a2 2 0 0 1 2 2m14 0a2 2 0 0 1 2-2',
 arrow:'M5 12h14m-6-6 6 6-6 6',
}
</script>
<style scoped>svg{width:22px;height:22px;flex-shrink:0}</style>
