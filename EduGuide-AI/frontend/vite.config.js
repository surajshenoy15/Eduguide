import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The API that Docker Compose publishes. Override with API_URL to develop against another one.
const api = process.env.API_URL || 'http://localhost:8002'
export default defineConfig({
  plugins: [react()],
  server: { port: Number(process.env.PORT) || 5173, proxy: { '/api': api, '/health': api } },
})
