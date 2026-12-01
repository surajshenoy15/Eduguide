import { preview } from 'vite'

const target = 'http://127.0.0.1:18083'

const server = await preview({
    configFile: false,
    root: process.cwd(),
    build: {
        outDir: 'dist'
    },
    preview: {
        host: '127.0.0.1',
        port: 15174,
        strictPort: true,
        proxy: {
            '/api': {target, changeOrigin: false},
            '/health': {target, changeOrigin: false}
        }
    }
})

server.printUrls()
console.log('PROFESSIONAL_UI_READY')
