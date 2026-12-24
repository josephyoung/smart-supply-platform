import { test, expect } from '@playwright/test'

test('启动失败可排查存活状态，恢复前不请求业务接口，客户断网后能重试', async ({ page, context }) => {
  const admin: string[] = []
  page.on('request', (req) => {
    if (req.url().includes('/admin/')) admin.push(req.url())
  })
  await page.route(
    '**/health/ready',
    (r) => r.fulfill({ status: 503, json: { detail: 'migrate_first' } }),
    { times: 1 },
  )
  await page.goto('/console/')
  await expect(page.getByText(/已暂停写入/)).toBeVisible()
  await page.getByRole('button', { name: '检查进程' }).click()
  await expect(page.getByText(/进程正常/)).toBeVisible()
  expect(admin).toHaveLength(0)
  await page.getByRole('button', { name: '重新检查' }).click()
  await expect(page.locator('tbody tr').first()).toBeVisible()
  const client = await context.newPage()
  await client.route('**/v1/products?**', (r) => r.abort('internetdisconnected'), { times: 1 })
  await client.goto('/')
  await expect(client.getByText(/网络连接失败/)).toBeVisible()
  await client.getByRole('button', { name: '重试' }).click()
  await expect(client.locator('.model').first()).toBeVisible()
})

test('并发操作已完成时，确认上架不会变成下架', async ({ page }) => {
  const headers = { 'X-Requested-With': 'SupplyConsole' }
  const res = await page.request.post('/admin/news', {
    headers,
    data: {
      title: '并发上架测试',
      url: 'https://example.org/concurrent',
      source_name: '测试',
      source_id: 'local',
      markdown: '## 正文\n\n人工核验\n\n![仓储配图](/assets/warehouse.webp)',
      visible: false,
    },
  })
  const article = await res.json()
  await page.goto('/console/#news')
  const dialog = page.getByRole('dialog')
  const row = page.locator('tbody tr').filter({ hasText: '并发上架测试' })
  await row.getByRole('button', { name: '上架' }).click()
  const publish = dialog.getByRole('button', { name: '确认上架' })
  await expect(publish).toBeVisible()
  const url = '/admin/news/' + article.id
  const latest = await (await page.request.get(url, { headers })).json()
  const other = await page.request.put(url + '/visibility', {
    headers,
    data: { expected_version: latest.version, visible: true },
  })
  expect(other.ok()).toBe(true)
  await publish.click()
  await expect(dialog.getByText(/已由其他管理员上架/)).toBeVisible()
  await expect(publish).toBeDisabled()
  await expect(dialog.getByRole('button', { name: '确认下架' })).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(row).toContainText('展示中')
})

test('导入超大文件保留草稿，取消上传中的编辑不会污染新稿，上传图片可再用', async ({ page }) => {
  await page.addInitScript(() => {
    const send = window.fetch.bind(window)
    const hold = new Promise<void>((done) =>
      window.addEventListener('release-upload', () => done(), { once: true }),
    )
    window.fetch = async (url, options) => {
      const response = await send(url, options)
      if (options?.method === 'POST' && response.url.endsWith('/admin/media')) await hold
      return response
    }
  })
  await page.goto('/console/#company')
  const modal = page.getByRole('dialog').last()
  await page.getByRole('button', { name: '新增资质' }).click()
  const markdown = modal.getByLabel('Markdown 原文')
  await markdown.fill('保留原文')
  await modal
    .locator('input[accept*=".md"]')
    .setInputFiles({ name: '过大.md', mimeType: 'text/markdown', buffer: Buffer.alloc(2000001, 97) })
  await expect(modal.getByText(/Markdown 文件最多/)).toBeVisible()
  await expect(markdown).toHaveValue('保留原文')
  const received = page.waitForResponse((r) => r.url().endsWith('/admin/media'))
  await modal.locator('input[accept*="image"]').setInputFiles('../agent-backend/assets/inspection.webp')
  await modal.getByRole('button', { name: '取消' }).click()
  await page.getByRole('button', { name: '新增活动' }).click()
  await markdown.fill('另一份独立草稿')
  await page.evaluate(() => window.dispatchEvent(new Event('release-upload')))
  expect((await received).ok()).toBe(true)
  await modal.getByRole('button', { name: '图片库' }).click()
  await expect(modal.getByText('inspection.webp')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(markdown).toHaveValue('另一份独立草稿')
})
