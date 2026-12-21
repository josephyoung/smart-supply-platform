import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, fileURLToPath(new URL('..', import.meta.url)), 'SUPPLY_')
  const target = env.SUPPLY_API || 'http://127.0.0.1:8010'
  const admin = env.SUPPLY_MOCK_AUTH === 'true' ? 'http://127.0.0.1:8012' : target
  return {
    base: '/console/',
    build: { assetsDir: 'static' },
    plugins: [react()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      cors: false,
      proxy: {
        '^/session$|^/admin/': {
          target: admin,
          configure(proxy) {
            proxy.on('proxyReq', (req) => req.removeHeader('Authorization'))
          },
        },
        '^/(v1|health|assets|media)/': {
          target: admin,
          configure(proxy) {
            proxy.on('proxyReq', (req) => {
              req.removeHeader('Authorization')
              req.removeHeader('Cookie')
            })
          },
        },
      },
    },
  }
})
