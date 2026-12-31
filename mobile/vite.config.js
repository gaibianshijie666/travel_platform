import { defineConfig } from 'vite'
import uni from '@dcloudio/vite-plugin-uni'

export default defineConfig({
  plugins: [(uni.default || uni)()],
  server: {
    host: '127.0.0.1',
    port: 18850,
    strictPort: true,
    proxy: { '/api': { target: process.env.TRAVEL_API || 'http://127.0.0.1:8835', changeOrigin: false } },
  },
})
