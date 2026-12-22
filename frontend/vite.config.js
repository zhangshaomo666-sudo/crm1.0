import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const proxy = {
    '/api': { target: env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000', changeOrigin: true },
    '/health': { target: env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000', changeOrigin: true },
  }
  return {
    plugins: [vue()],
    build: {
      rollupOptions: {
        output: {
          manualChunks(id) {
            if (id.includes('/node_modules/zrender/')) return 'chart-renderer'
            if (id.includes('/node_modules/echarts/')) return 'chart-engine'
          },
        },
      },
    },
    server: { host: env.VITE_DEV_HOST || '127.0.0.1', port: Number(env.VITE_DEV_PORT || 5173), strictPort: true, proxy },
    preview: { host: env.VITE_DEV_HOST || '127.0.0.1', port: Number(env.VITE_PREVIEW_PORT || 4173), proxy },
  }
})
