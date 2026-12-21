import { defineConfig } from '@tarojs/cli'
import { dirname } from 'node:path'

const env = require('./env.cjs')
const mini = process.env.TARO_ENV === 'weapp'
const watch = process.argv.includes('--watch')
const target = process.env.SUPPLY_API || 'http://127.0.0.1:8010'

export default defineConfig<'vite'>({
  projectName: 'smart-supply-customer',
  date: '2026-12-17',
  designWidth: 375,
  deviceRatio: { 375: 2, 750: 1 },
  sourceRoot: 'src',
  outputRoot: watch ? '.temp/h5' : mini ? 'dist/weapp' : 'dist/h5',
  // npm 工作区可能把 H5 插件与 React 运行时提升至不同目录。
  alias: {
    '@tarojs/plugin-framework-react': dirname(
      require.resolve('@tarojs/plugin-framework-react/package.json'),
    ),
    '@tarojs/react': dirname(require.resolve('@tarojs/react/package.json')),
  },
  plugins: ['@tarojs/plugin-platform-h5', '@tarojs/plugin-platform-weapp'],
  defineConstants: { __PUBLIC_ORIGIN__: JSON.stringify(mini ? env.origin : '') },
  framework: 'react',
  compiler: {
    type: 'vite',
    // @tarojs/plugin-framework-react 会自动注册 React 和 Fast Refresh。
    vitePlugins: [
      {
        name: 'supply-h5',
        config() {
          if (!mini)
            return {
              build: {
                assetsDir: 'static',
                rollupOptions: {
                  output: {
                    entryFileNames: 'static/[name].[hash].js',
                    chunkFileNames: 'static/[name].[hash].js',
                    assetFileNames: 'static/[name].[hash][extname]',
                  },
                },
              },
              server: {
                host: '127.0.0.1',
                port: 10086,
                open: false,
                strictPort: true,
                cors: false,
                proxy: { '/v1/': target, '/health/': target, '/assets/': target, '/media/': target },
              },
            }
        },
      },
    ],
  },
  mini: { postcss: { pxtransform: { enable: false } } },
  h5: {
    devServer: { host: '127.0.0.1', port: 10086, open: false },
    publicPath: '/',
    staticDirectory: 'static',
    router: { mode: 'hash' },
    postcss: { pxtransform: { enable: false } },
  },
})
