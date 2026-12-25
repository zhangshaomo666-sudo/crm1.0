import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// Browser smoke tests use an isolated API; normal `npm run dev` uses .env.
export default defineConfig({
  envDir: false,
  plugins: [vue()],
  server: {
    host: '127.0.0.1', port: 15173, strictPort: true,
    proxy: { '/api': { target: 'http://127.0.0.1:18001', changeOrigin: true } },
  },
})
