
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const target = 'http://127.0.0.1:18085'

const proxy = {
  '/api': { target, changeOrigin: false },
  '/health': { target, changeOrigin: false }
}

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    proxy,
    strictPort: true
  },
  preview: {
    host: '127.0.0.1',
    proxy,
    strictPort: true
  }
})
