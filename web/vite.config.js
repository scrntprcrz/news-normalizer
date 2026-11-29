import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/osint': 'http://127.0.0.1:8000',
      '/articles': 'http://127.0.0.1:8000',
      '/article': 'http://127.0.0.1:8000',
      '/queue': 'http://127.0.0.1:8000',
      '/jobs': 'http://127.0.0.1:8000',
      '/ws': { target: 'ws://127.0.0.1:8000', ws: true }
    }
  }
})
