import { preview } from 'vite'

const server = await preview({
  configFile: false,
  root: process.cwd(),
  build: { outDir: 'dist' },
  preview: {
    host: '127.0.0.1',
    port: 15175,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:18084',
        changeOrigin: false
      },
      '/health': {
        target: 'http://127.0.0.1:18084',
        changeOrigin: false
      }
    }
  }
})

server.printUrls()
