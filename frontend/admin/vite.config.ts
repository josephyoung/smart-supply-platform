import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, fileURLToPath(new URL('..', import.meta.url)), 'SUPPLY_')
  const target = env.SUPPLY_API || 'http://127.0.0.1:8010'
  const token = env.SUPPLY_ADMIN_TOKEN
  return {
    base: '/console/',
    build: { assetsDir: 'static' },
    plugins: [
      react(),
      {
        name: 'same-origin-admin',
        configureServer(server) {
          server.middlewares.use((req, res, next) => {
            if (!req.url?.startsWith('/admin/')) return next()
            const sameOrigin =
              !req.headers.origin || req.headers.origin === 'http://' + req.headers.host
            if (
              !sameOrigin ||
              req.headers['x-requested-with'] !== 'SupplyConsole' ||
              req.headers['sec-fetch-site'] === 'cross-site'
            ) {
              res.writeHead(403).end()
              return
            }
            next()
          })
        },
      },
    ],
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      cors: false,
      proxy: {
        '/admin/': {
          target,
          configure(proxy) {
            proxy.on('proxyReq', (request) => {
              request.removeHeader('Authorization')
              if (token) request.setHeader('Authorization', 'Bearer ' + token)
            })
          },
        },
        '/v1/': target,
        '/health/': target,
        '/assets/': target,
        '/media/': target,
      },
    },
  }
})
