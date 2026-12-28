<script setup>
import { useId } from 'vue'
import { useFold } from '../use-fold.js'
import GameIcon from './GameIcon.vue'

const props = defineProps({
  name: { type: String, required: true },
  label: { type: String, required: true },
  count: Number,
  reveal: [String, Boolean],
})
const id = useId()
const { expanded, toggle } = useFold(() => props.name, () => props.reveal)
</script>

<template>
  <section class="scene-fold" :data-fold="name">
    <div class="fold-head">
      <slot name="before" />
      <h2>
        <button class="fold-trigger" type="button" :aria-controls="id" :aria-expanded="expanded" @click="toggle">
          <span>{{ label }}</span>
          <span v-if="count != null" class="fold-count">{{ count }}</span>
          <span class="fold-rule"></span>
          <span class="fold-action">{{ expanded ? '收起' : '展开' }}</span>
          <GameIcon :name="expanded ? 'up' : 'down'" />
        </button>
      </h2>
    </div>
    <div v-show="expanded" :id="id" class="fold-body"><slot /></div>
  </section>
</template>

<style scoped>
.scene-fold { width:100%; min-width:0; flex:none; }
.fold-head { display:flex; align-items:center; gap:12px; }
.fold-head h2 { margin:0; flex:1; min-width:0; font:inherit; }
.fold-trigger { display:flex; align-items:center; gap:8px; width:100%; min-height:46px; padding:6px 12px;
  text-align:left; color:#f0d7a6; font:inherit; font-size:16px; letter-spacing:.08em; cursor:pointer;
  border:1px solid #c6a26a59; border-radius:4px; background:linear-gradient(100deg,#261c12e8,#19150ecc); }
.fold-trigger:hover { border-color:#d4ae74; background-color:#4c3828; }
.fold-trigger:focus-visible { outline:2px solid #f6d08d; outline-offset:2px; }
.fold-rule { flex:1; height:1px; margin-inline:4px; background:linear-gradient(90deg,#bf995655,#bf995615); }
.fold-count { font:15px Georgia,serif; color:#cbb082; letter-spacing:0; }
.fold-action { font-size:13px; letter-spacing:.04em; color:#e1c291; }
.fold-trigger svg { width:16px; height:16px; }
.fold-body { padding-top:10px; }
@media(max-width:480px) {
  .fold-head { gap:8px; }
  .fold-trigger { gap:6px; padding-inline:10px; font-size:15px; }
}
</style>
