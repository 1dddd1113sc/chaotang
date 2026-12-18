import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import { loadModManifest } from './api'
import './ui-skin.css'   // UI 皮肤（css 重绘 / 原版贴图）全局规则

import './game-ui.css'
try { document.documentElement.dataset.motion = localStorage.getItem('yzg2_motion') || 'full' } catch {}
// 模组请求延迟时，先展示可交互入口，避免整页等待网络。
Promise.race([loadModManifest(), new Promise(resolve => setTimeout(resolve, 1500))]).finally(() => {
  createApp(App).use(createPinia()).use(router).mount('#app')
})
