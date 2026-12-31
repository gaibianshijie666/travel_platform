import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
export default defineConfig({
  plugins: [vue()],
  server: {
    host: '127.0.0.1',
    port: 5873,
    fs: { strict: true },
    proxy: {
      '/h5': { target: process.env.TRAVEL_API || 'http://127.0.0.1:8835', changeOrigin: true },
      '/api': { target: process.env.TRAVEL_API || 'http://127.0.0.1:8835', changeOrigin: true },
    },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('/node_modules/zrender/')) return 'chart-renderer'
          if (id.includes('/node_modules/echarts/')) return 'charts'
          if (id.includes('/node_modules/@vue/') || id.includes('/node_modules/vue-router/')) return 'vue'
          if (id.includes('/node_modules/@element-plus/icons-vue/')) return 'icons'
        },
      },
    },
  },
})
