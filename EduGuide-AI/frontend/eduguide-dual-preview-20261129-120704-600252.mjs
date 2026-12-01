import { preview } from 'vite'

const target = 'http://127.0.0.1:18082'

const server = await preview({
  configFile: false,
  root: process.cwd(),
  build: {
    outDir: 'dist'
  },
  preview: {
    host: '127.0.0.1',
    port: 15173,
    strictPort: true,
    proxy: {
      '/api': {target, changeOrigin: false},
      '/health': {target, changeOrigin: false}
    }
  }
})

server.printUrls()
console.log('DUAL_INTELLIGENCE_PREVIEW_READY')
