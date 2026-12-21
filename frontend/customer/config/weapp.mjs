import { writeFile } from 'node:fs/promises'
import env from './env.cjs'

const project = {
  appid: env.appid,
  projectname: 'smart-supply-customer',
  description: '智能供应链平台',
  compileType: 'miniprogram',
  miniprogramRoot: './',
  setting: { urlCheck: !env.local, es6: true, minified: true, postcss: true, enhance: true },
}
await writeFile(
  new URL('../dist/weapp/project.config.json', import.meta.url),
  JSON.stringify(project, null, 2),
)
if (env.local)
  console.info('当前为开发者工具本机包，真机使用前请设置 WEAPP_API_ORIGIN 和 WEAPP_APP_ID 后重新构建。')
