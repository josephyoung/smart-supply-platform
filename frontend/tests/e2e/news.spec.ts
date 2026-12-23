import { test, expect } from '@playwright/test'

test('正式抓取、正文校验、标签保存、下架重抓与分类迁移', async ({ page, context }) => {
  const client = await context.newPage()
  await page.goto('/console/#news')
  const dialog = page.getByRole('dialog').last()
  await page.getByRole('link', { name: '采集中心' }).click()
  await page.getByRole('button', { name: '立即采集 · 行业公开动态' }).click()
  await dialog.getByRole('button', { name: '确认正式采集' }).click()
  await expect(page.getByText(/采集进度 1 \/ 1/)).toBeVisible({ timeout: 15000 })
  await page.getByRole('link', { name: '资讯管理' }).click()
  const row = page.locator('tbody tr').filter({ hasText: '独立测试库算力资讯' })
  await expect(row).toBeVisible({ timeout: 16000 })
  await row.getByRole('button', { name: '编辑' }).click()
  await dialog.getByLabel('标题', { exact: true }).fill('人工改稿')
  const source = dialog.getByRole('textbox', { name: 'Markdown 原文' })
  const original = await source.inputValue()
  await source.fill('## 正文\n只有一段文字')
  await dialog.getByRole('button', { name: '保存' }).click()
  await expect(dialog.getByText(/正文至少需要一张/)).toBeVisible()
  const patch = page.waitForRequest((r) => r.method() === 'PATCH' && r.url().includes('/admin/news/'))
  await source.fill(original + '\n\n补充内容')
  await dialog.getByPlaceholder('输入标签后按回车').fill('GPU、芯片')
  await dialog.getByRole('button', { name: '保存' }).click()
  const edited = page.locator('tbody tr').filter({ hasText: '人工改稿' })
  const payload = (await patch).postDataJSON()
  expect(payload).not.toHaveProperty('published_on')
  expect(payload).not.toHaveProperty('published_at')
  expect(payload.markdown).toContain(original)
  await expect(edited).toContainText('芯片')
  await client.goto('/#/pages/news/index')
  await client.getByText('人工改稿').click()
  await expect(client.getByText('补充内容')).toBeVisible()
  await expect(client.getByText(/发布时间.*2026-12-17 04:10/).last()).toBeVisible()
  await edited.getByRole('button', { name: '下架' }).click()
  await dialog.getByRole('button', { name: '确认下架' }).click()
  await expect(edited).toContainText('已下架')
  await client.reload()
  await expect(client.getByText(/资讯已下架/)).toBeVisible()
  await page.getByRole('link', { name: '采集中心' }).click()
  await page.getByRole('button', { name: '立即采集 · 行业公开动态' }).click()
  await dialog.getByRole('button', { name: '确认正式采集' }).click()
  await expect(page.getByText(/采集进度 1 \/ 1/)).toBeVisible({ timeout: 15000 })
  await expect(page.locator('tbody tr').first()).toContainText('无新增')
  await page.getByRole('link', { name: '资讯管理' }).click()
  await expect(edited).toHaveCount(1)
  await expect(edited).toContainText('已下架')
  await page.getByRole('tab', { name: '资讯分类' }).click()
  const category = page.locator('tbody tr').filter({ hasText: '算力趋势' })
  await category.getByRole('button', { name: '删除' }).click()
  await expect(dialog.getByText(/迁移 1 篇/)).toBeVisible()
  await dialog.getByRole('combobox').click()
  await page.locator('.ant-select-item-option').filter({ hasText: '英伟达动态' }).click()
  await dialog.getByRole('button', { name: '确认删除' }).click()
  await expect(page.getByText('已迁移 1 篇资讯')).toBeVisible()
  await page
    .locator('tbody tr')
    .filter({ hasText: '英伟达动态' })
    .getByRole('button', { name: '1', exact: true })
    .click()
  await expect(edited).toContainText('已下架')
  await expect(edited).toContainText('英伟达动态')
})

test('手动新增原创资讯，无需外链或采集配置，保留草稿、独立上架并在客户侧阅读', async ({
  page,
  context,
}, info) => {
  const title = '本周现货到仓'
  const client = await context.newPage()
  const dialog = page.getByRole('dialog')
  const save = () => dialog.getByRole('button', { name: '保存', exact: true }).click()
  const row = page.getByRole('row').filter({ hasText: title })
  await page.route('**/admin/news-sources', (route) => route.fulfill({ json: { items: [] } }))
  await page.goto('/console/#news')
  await expect(page.getByRole('button', { name: '抓取资讯' })).toHaveCount(0)
  await page.getByRole('button', { name: '新增资讯' }).click()
  await dialog.getByLabel('标题', { exact: true }).fill(title)
  await expect(dialog.getByLabel('来源名称')).toHaveValue('本站')
  await dialog.getByLabel('发布时间（北京）').fill('2026-12-18T14:25')
  await dialog.getByRole('combobox', { name: '主分类' }).click()
  await page.locator('.ant-select-item-option').filter({ hasText: '英伟达动态' }).click()
  await dialog.getByPlaceholder('输入标签后按回车').fill('仓库，GPU')
  const body = dialog.getByRole('textbox', { name: 'Markdown 原文' })
  await body.fill('## 正文\n\n仓库现货一览')
  await save()
  await expect(dialog.getByText(/正文至少需要一张/)).toBeVisible()
  await expect(dialog.getByLabel('标题', { exact: true })).toHaveValue(title)
  await body.fill(
    '## 摘要\n\n国内备货更新\n\n## 正文\n\n仓库现货一览\n\n![仓库](/assets/warehouse.webp)',
  )
  await expect(dialog.locator('.preview img')).toBeVisible()
  const result = page.waitForResponse(
    (r) => r.url().endsWith('/admin/news') && r.request().method() === 'POST',
  )
  await save()
  const saved = await (await result).json()
  expect(saved).toMatchObject({
    title,
    source_name: '本站',
    source_id: 'manual',
    url: null,
    tags: ['仓库', 'GPU'],
    visible: false,
    added: true,
    category_name: '英伟达动态',
  })
  await expect(row).toContainText('已下架')
  await expect(row.getByRole('button', { name: '删除' })).toHaveCount(0)
  await page.reload()
  await row.getByRole('button', { name: '查看' }).click()
  await expect(dialog.getByText('本站')).toBeVisible()
  await expect(dialog.getByRole('link', { name: '本站' })).toHaveCount(0)
  await page.keyboard.press('Escape')
  const path = '/v1/news/' + saved.id
  expect((await client.request.get(path)).status()).toBe(404)
  await row.getByRole('button', { name: '上架' }).click()
  await dialog.getByRole('button', { name: '确认上架' }).click()
  await expect(row).toContainText('展示中')
  await client.setViewportSize({ width: 390, height: 844 })
  await client.goto('/#/pages/news/index')
  await client.getByText(title).click()
  await expect(client.getByText('仓库现货一览')).toBeVisible()
  await expect(client.getByText(/发布时间.*2026-12-18 14:25/).last()).toBeVisible()
  await expect(client.locator('.article .h1')).toBeInViewport()
  await client
    .locator('.article .richPhoto img')
    .first()
    .evaluate((img) => (img as HTMLImageElement).decode())
  await client.getByRole('button', { name: '放大仓库' }).click({ trial: true })
  await client.screenshot({ path: info.outputPath('manual-article-h5.png'), animations: 'disabled' })
  await row.getByRole('button', { name: '下架' }).click()
  await dialog.getByRole('button', { name: '确认下架' }).click()
  await expect(row).toContainText('已下架')
  expect((await client.request.get(path)).status()).toBe(404)
})

test('转载资讯链接查重，保存响应丢失可安全重试', async ({ page }, info) => {
  const ids: string[] = []
  await page.route('**/admin/news', async (route) => {
    const request = route.request()
    if (request.method() !== 'POST') return route.continue()
    ids.push(request.postDataJSON().external_id)
    if (ids.length === 1) {
      const response = await route.fetch()
      expect(response.ok()).toBe(true)
      return route.abort('failed')
    }
    await route.continue()
  })
  await page.goto('/console/#news')
  const dialog = page.getByRole('dialog')
  const title = '仓储市场周报'
  const link = 'https://example.org/market/weekly'
  const row = page.getByRole('row').filter({ hasText: title })
  const save = () => dialog.getByRole('button', { name: '保存', exact: true }).click()
  async function write(name: string, url: string) {
    await page.getByRole('button', { name: '新增资讯' }).click()
    await dialog.getByLabel('标题', { exact: true }).fill(name)
    await dialog.getByLabel('来源名称').fill('产业周刊')
    await dialog.getByLabel('原文链接').fill(url)
    await dialog
      .getByRole('textbox', { name: 'Markdown 原文' })
      .fill(
        '## 摘要\n\n仓库到货情况\n\n## 正文\n\n本周已完成新一批货物入库。\n\n![库存](/assets/rack.webp)',
      )
  }
  await write(title, link)
  await dialog.locator('.preview img').evaluate((img) => (img as HTMLImageElement).decode())
  await dialog.locator('.ant-modal-body').evaluate((el) => {
    el.scrollTop = 0
  })
  await page.screenshot({ path: info.outputPath('news-new.png'), animations: 'disabled' })
  await save()
  await expect(dialog.getByText(/网络连接失败/)).toBeVisible()
  await expect(dialog.getByRole('button', { name: '保存' })).toBeEnabled()
  await expect(dialog.getByRole('button', { name: '保存' })).toHaveAttribute('aria-busy', 'false')
  await expect(dialog.getByLabel('标题', { exact: true })).toHaveValue(title)
  await dialog.getByLabel('标题', { exact: true }).fill('尚未确认的新标题')
  await save()
  await expect(dialog.getByText(/未覆盖「仓储市场周报」/)).toBeVisible()
  await expect(dialog.getByLabel('标题', { exact: true })).toHaveValue('尚未确认的新标题')
  await dialog.getByLabel('标题', { exact: true }).fill(title)
  await save()
  await expect(dialog).not.toBeVisible()
  expect(ids[0]).toBeTruthy()
  expect(ids).toEqual([ids[0], ids[0], ids[0]])
  await expect(row).toHaveCount(1)
  await expect(row).toContainText('已下架')
  await write('同一链接的新稿件', link + '#section')
  await save()
  await expect(dialog.getByText(/未覆盖「仓储市场周报」/)).toBeVisible()
  await expect(dialog.getByLabel('标题', { exact: true })).toHaveValue('同一链接的新稿件')
  expect(ids[3]).not.toBe(ids[0])
  await dialog.getByRole('button', { name: '取消' }).click()
  await row.getByRole('button', { name: '查看' }).click()
  await expect(dialog.getByRole('link', { name: '产业周刊' })).toHaveAttribute('href', link)
})

test('管理端仅日期录入、查看和显式清除时间', async ({ page }) => {
  await page.goto('/console/#news')
  const dialog = page.getByRole('dialog').last()
  const select = async (label: string) => {
    await dialog.getByRole('combobox', { name: '时间精度' }).click()
    await page.locator('.ant-select-item-option').filter({ hasText: label }).click()
  }
  const save = () => dialog.getByRole('button', { name: '保存', exact: true }).click()
  await page.getByRole('button', { name: '新增资讯' }).click()
  await dialog.getByLabel('标题', { exact: true }).fill('来源仅提供日期')
  await select('仅日期')
  await dialog.getByLabel('发布日期').fill('2026-12-22')
  await dialog
    .getByRole('textbox', { name: 'Markdown 原文' })
    .fill('正文内容\n\n![配图](/assets/warehouse.webp)')
  await save()
  const row = page.getByRole('row').filter({ hasText: '来源仅提供日期' })
  await expect(row).toContainText('2026-12-22')
  await row.getByText('查看').click()
  await expect(dialog).toContainText('发布时间 2026-12-22')
  await expect(dialog).not.toContainText('00:00')
  await page.keyboard.press('Escape')
  await row.getByText('编辑').click()
  await expect(dialog.getByLabel('发布日期')).toHaveValue('2026-12-22')
  await select('未注明')
  await save()
  await expect(row).toContainText('来源未注明发布时间')
})
