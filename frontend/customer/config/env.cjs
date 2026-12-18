const { existsSync } = require('node:fs')
const { resolve } = require('node:path')
const file = resolve(__dirname, '../../.env.local')
if (existsSync(file)) process.loadEnvFile(file)
const origin = (process.env.WEAPP_API_ORIGIN || '').replace(/\/+$/, '')
if (origin && !/^https:\/\/[a-z0-9.-]+(?::\d+)?$/i.test(origin)) {
  throw new Error('WEAPP_API_ORIGIN 请填写 HTTPS 服务源，不含路径')
}
module.exports = {
  origin: origin || 'http://127.0.0.1:8010',
  local: !origin,
  appid: process.env.WEAPP_APP_ID || 'touristappid',
}
