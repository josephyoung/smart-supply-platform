// 单独运行，使用真实 Vite 开发代理与临时业务上游，无需数据库。
import { randomUUID } from 'node:crypto'
import { once } from 'node:events'
import { spawn } from 'node:child_process'
import { chromium, expect } from '@playwright/test'

const password = randomUUID()
const headers = { 'X-Requested-With': 'SupplyConsole' }
const python =
  process.env.SUPPLY_PYTHON ||
  (process.platform === 'win32'
    ? '../agent-backend/.venv/Scripts/python.exe'
    : '../agent-backend/.venv/bin/python')
const api = spawn(python, ['tests/gateway.py', '--browser'], {
  stdio: ['ignore', 'pipe', 'inherit'],
  env: { ...process.env, SUPPLY_MOCK_PASSWORD: password },
})
const [data] = await Promise.race([once(api.stdout, 'data'), once(api, 'exit')])
const port = Number(String(data).trim())
if (!port) throw new Error('测试上游启动失败')
const baseURL = 'http://127.0.0.1:18924'
const vite = spawn(process.execPath, ['node_modules/vite/bin/vite.js', '--port', '18924'], {
  cwd: 'admin',
  stdio: 'inherit',
  env: {
    ...process.env,
    SUPPLY_API: 'http://127.0.0.1:' + port,
    SUPPLY_MOCK_AUTH: 'false',
  },
})
let browser
try {
  browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome' })
  const page = await browser.newPage({ baseURL, viewport: { width: 1200, height: 740 } })
  let calls = 0
  page.on('request', (r) => {
    if (new URL(r.url()).pathname.startsWith('/admin/')) calls++
  })
  const req = page.request
  await expect
    .poll(async () => (await req.get('/session', { headers }).catch(() => null))?.status())
    .toBe(401)
  expect((await req.get('/admin/products', { headers })).status()).toBe(401)
  expect(
    (await req.get('/session', { headers: { ...headers, Origin: 'https://other.example' } })).status(),
  ).toBe(403)
  await page.goto('/console/#products')
  const login = page.getByRole('button', { name: '登录', exact: true })
  await expect(login).toBeVisible()
  await page.screenshot({ path: 'test-results/login.png' })
  await page.setViewportSize({ width: 375, height: 720 })
  await expect(login).toBeInViewport()
  expect(await page.evaluate(() => document.body.scrollWidth)).toBe(375)
  await page.screenshot({ path: 'test-results/login-mobile.png' })
  await login.click()
  await expect(page.getByRole('alert')).toHaveText('请输入账号')
  await page.fill('#username', 'test')
  await page.fill('#password', 'wrong')
  await login.click()
  await expect(page.getByRole('alert')).toHaveText('账号或密码错误')
  expect(calls).toBe(0)
  await page.setViewportSize({ width: 1200, height: 740 })
  async function signIn() {
    await page.fill('#username', 'test')
    await page.fill('#password', password)
    await page.press('#password', 'Enter')
    await expect(page.getByText('暂无匹配的型号')).toBeVisible({ timeout: 15000 })
    expect(page.url()).toBe(baseURL + '/console/#products')
  }
  await signIn()
  await expect(page.locator('.sidebar .accountName')).toHaveText('test')
  await expect(page.locator('.sidebar').getByRole('button', { name: '退出登录' })).toBeVisible()
  await page.reload()
  await expect(page.getByText('暂无匹配的型号')).toBeVisible()
  await page.context().clearCookies()
  await page.getByPlaceholder('搜索型号或系列').fill('test')
  await expect(page.getByRole('alert')).toHaveText('登录已过期，请重新登录')
  await signIn()
  const [cookie] = await page.context().cookies()
  expect(cookie.httpOnly).toBe(true)
  await page.getByRole('button', { name: '退出登录' }).click()
  await expect(login).toBeVisible()
  await page.context().addCookies([cookie])
  expect((await req.get('/admin/products', { headers })).status()).toBe(401)
  const invalid = { headers, data: { username: 'test', password: 'incorrect' } }
  for (let i = 0; i < 10; i++) await req.post('/session', invalid)
  expect((await req.post('/session', invalid)).status()).toBe(429)
  console.log('登录、刷新、失效、重新登录和退出通过')
} finally {
  vite.kill()
  api.kill()
  await browser?.close()
}
