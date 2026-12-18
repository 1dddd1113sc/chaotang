import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const apiTarget = process.env.YZG2_API_TARGET || 'http://127.0.0.1:8641'

export default defineConfig({
  // 相对基址：桌面壳用 file:// 载入 dist 时资源才找得到
  base: './',
  plugins: [vue()],
  server: {
    port: 5173,
    watch: {
      // DSH 原子写会产生 .<name>.<pid>.<uuid>.tmpdir 临时目录，chokidar 在 Windows 上 watch 它会 EBUSY 崩掉
      ignored: ['**/node_modules/**', '**/.*.tmpdir/**', '**/*.tmp/**']
    },
    proxy: {
      // api.py (8641)：对话/名册/状态/拟动作
      '/api': { target: apiTarget, changeOrigin: true },
      // 原生立绘与透明小像（mirror 资产经 api.py 静态服务）
      '/assets/role': { target: apiTarget, changeOrigin: true },
      '/assets/icon': { target: apiTarget, changeOrigin: true },
      // 原版帝卡素材（卡框/名条/卡面大图，来自 mirror/game/resource/assets/card）
      '/assets/card': { target: apiTarget, changeOrigin: true }
    }
  }
})
