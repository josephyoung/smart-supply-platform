import { defineConfig } from '@playwright/test'

const port = Number(process.env.SUPPLY_E2E_PORT || 18920)
const webkit = process.env.PW_BROWSER === 'webkit'
const baseURL = 'http://127.0.0.1:' + port
export default defineConfig({
  testDir: './tests/e2e',
  globalSetup: './tests/server.ts',
  outputDir: webkit ? 'test-results/webkit' : 'test-results/chromium',
  workers: 1,
  timeout: 60000,
  expect: { timeout: 8000 },
  reporter: 'list',
  use: {
    baseURL,
    locale: 'zh-CN',
    viewport: { width: 1440, height: 950 },
    trace: 'retain-on-failure',
    actionTimeout: 8000,
    screenshot: 'only-on-failure',
    browserName: webkit ? 'webkit' : 'chromium',
    channel: webkit ? undefined : process.env.PW_CHANNEL || 'chrome',
  },
})
