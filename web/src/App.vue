<template>
 <GameShell v-if="!route.meta.entry">
  <router-view v-slot="{Component}"><Transition name="page-fade" mode="out-in"><component :is="Component" :key="route.path" /></Transition></router-view>
 </GameShell>
 <router-view v-else v-slot="{Component}"><Transition name="page-fade" mode="out-in"><component :is="Component" :key="route.path" /></Transition></router-view>
</template>
<script setup>
import { useRoute } from 'vue-router'
import GameShell from './components/GameShell.vue'
const route=useRoute()
</script>
<style>
.page-fade-enter-active{transition:opacity .22s ease,transform .22s ease}.page-fade-leave-active{transition:opacity .14s ease}.page-fade-enter-from{opacity:0;transform:translateY(4px)}.page-fade-leave-to{opacity:0}
</style>
