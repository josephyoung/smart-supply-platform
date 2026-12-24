import { test, expect } from '@playwright/test'

const headers = { 'X-Requested-With': 'SupplyConsole' }
test('分类排序和启停与前台一致，封面和正文加载失败按候选去重回退', async ({ page, context }) => {
  const client = await context.newPage()
  await client.setViewportSize({ width: 375, height: 765 })
  const modal = page.getByRole('dialog')
  const save = () => modal.getByRole('button', { name: '保存' }).click()
  await page.goto('/console/#news')
  await page.getByRole('tab', { name: '资讯分类' }).click()
  await page.getByText('新增分类').click()
  await modal.getByLabel('分类名称').fill('动态联调')
  await modal.getByLabel('分类描述').fill('测试分类展示')
  await save()
  const row = page.locator('tbody tr').filter({ hasText: '测试分类展示' })
  await row.getByText('编辑').click()
  await modal.getByLabel('分类名称').fill('配图联调')
  await modal.getByLabel('排序').fill('0')
  await save()
  await expect(row).toContainText('配图联调')
  await expect(page.locator('.categoryPreview')).not.toContainText('配图联调')
  const category = (
    await (await page.request.get('/admin/news-categories', { headers })).json()
  ).items.find((c: { name: string }) => c.name === '配图联调')
  expect(category.sort).toBe(0)
  const response = await page.request.post('/admin/news', {
    headers,
    data: {
      title: '图片失败测试',
      published_on: '2026-12-05',
      url: 'https://example.org/fallback',
      source_name: '数据中心',
      source_id: 'local',
      cover: '/assets/inspection.webp',
      markdown:
        '## 正文\n\n商品验收\n\n![仓储配图](/assets/warehouse.webp)\n\n![第三张](/assets/vera.webp)',
      visible: true,
      category_id: category.id,
      alt: '封面配图',
    },
  })
  expect(response.ok()).toBe(true)
  const item = await response.json()
  await page.reload()
  await page.getByRole('tab', { name: '资讯分类' }).click()
  await expect(page.locator('.categoryPreview')).toContainText('配图联调')
  const reads: string[] = []
  await client.route('**/assets/*.webp', (route) => {
    reads.push(new URL(route.request().url()).pathname)
    return route.abort('failed')
  })
  await client.goto('/#/pages/news/index')
  await expect(client.locator('.cover .imageFallback').filter({ hasText: '封面配图' })).toBeVisible()
  expect(reads).toEqual([...new Set(item.image_fallbacks)])
  expect(await client.locator('.pill').allTextContents()).toEqual(
    await page.locator('.categoryPreview span').allTextContents(),
  )
  reads.length = 0
  await client.getByText('图片失败测试').click()
  await expect(client.locator('.richPhoto .imageFallback').first()).toHaveText('仓储配图')
  await expect(client.getByText('发布时间 2026-12-05', { exact: true }).last()).toBeVisible()
  expect([...new Set(reads)]).toEqual(
    expect.arrayContaining([item.body_image, ...item.image_fallbacks]),
  )
  await row.getByRole('button', { name: '停用' }).click()
  await modal.getByRole('button', { name: '确认' }).click()
  await expect(row.getByRole('button', { name: '启用' })).toBeVisible()
  await client.getByRole('button', { name: '返回', exact: true }).click()
  await expect(client.locator('.pill').first()).toHaveText('全部')
  await expect(client.locator('.pill').filter({ hasText: '配图联调' })).toHaveCount(0)
  await expect(page.locator('.categoryPreview')).not.toContainText('配图联调')
})

test('Markdown 导入、资质和活动维护，客户详情、排序与分类筛选', async ({ page, context }) => {
  const client = await context.newPage()
  const modal = page.getByRole('dialog')
  const save = async () => {
    await modal.getByRole('button', { name: '保存' }).click()
    await expect(modal).not.toBeVisible()
  }
  const title = modal.getByLabel('标题')
  const markdown = modal.getByLabel('Markdown 原文')
  await page.goto('/console/#company')
  await page.getByRole('button', { name: '新增资质' }).click()
  await title.fill('质量资质')
  const text = '### 联调证书\n\n**审核** & 核验\n\n<script>window.alert(1)</script>'
  await modal
    .locator('input[accept*=".md"]')
    .setInputFiles({ name: '资质.markdown', mimeType: 'text/markdown', buffer: Buffer.from(text) })
  await expect(markdown).toHaveValue(text)
  await expect(modal.locator('.preview')).toContainText('联调证书')
  await expect(modal.locator('.preview script')).toHaveCount(0)
  await save()
  const record = page.locator('.companyRow').filter({ hasText: '质量资质' })
  await record.getByText('查看').click()
  await expect(modal).toContainText('联调证书')
  await page.keyboard.press('Escape')
  await record.getByText('编辑').click()
  await title.fill('质量资质（已更新）')
  await save()
  for (const [name, date, kind] of [
    ['供应链论坛', '2026-06-12', '线上活动'],
    ['硬件大会', '2026-07-10', '国内展会'],
  ]) {
    await page.getByRole('button', { name: '新增活动' }).click()
    await title.fill(name)
    await modal.getByLabel('活动日期').fill(date)
    await modal.getByRole('combobox').click()
    await page.locator('.ant-select-item-option').filter({ hasText: kind }).click()
    await modal.getByLabel('地点或平台').fill('上海')
    await markdown.fill('**活动内容**　' + name)
    await save()
  }
  await client.setViewportSize({ width: 390, height: 844 })
  await client.goto('/#/pages/company/index')
  await expect(client.locator('.companyGrid .h2')).toHaveText([
    '企业简介',
    '企业优势',
    '荣誉资质',
    '参展动态',
    '业务概况',
  ])
  await client.getByText('质量资质（已更新）').click()
  const sheet = client.getByRole('dialog')
  await expect(sheet).toContainText('审核 & 核验')
  await expect(sheet.locator('script')).toHaveCount(0)
  await client.keyboard.press('Escape')
  const timeline = client.locator('.event .h3')
  await expect(timeline).toHaveText([
    '算力基础设施展',
    '亚太数据中心展',
    '推理服务器选型分享会',
    '硬件大会',
    '供应链论坛',
    '人工智能应用博览会',
  ])
  await client.getByRole('button', { name: '线上活动', exact: true }).click()
  await expect(timeline).toHaveText(['推理服务器选型分享会', '供应链论坛'])
  await timeline.filter({ hasText: '供应链论坛' }).click()
  await expect(sheet).toContainText('2026-06-12')
  await expect(sheet).toContainText('活动内容')
  await sheet.getByRole('button', { name: '关闭' }).click()
  await client.getByRole('button', { name: '海外展会', exact: true }).click()
  await expect(timeline).toHaveText(['亚太数据中心展'])
  await record.getByText('删除').click()
  await modal.getByRole('button', { name: '取消' }).click()
  await expect(record).toBeVisible()
  await record.getByText('删除').click()
  await modal.getByRole('button', { name: '确认删除' }).click()
  await expect(record).toHaveCount(0)
})
