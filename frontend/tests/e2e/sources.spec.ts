import { test, expect } from '@playwright/test'

test('来源管理、预览失败离页恢复、按最新配置重试，仅跟踪新任务且预览不发布', async ({ page }) => {
  const headers = { 'X-Requested-With': 'SupplyConsole' }
  const count = async () => (await (await page.request.get('/admin/news', { headers })).json()).total
  const modal = page.getByRole('dialog')
  const tab = (name: string) => page.getByRole('tab', { name, exact: true }).click()
  const action = (name: string) => modal.getByRole('button', { name, exact: true }).click()
  const row = (text: string) => page.locator('tbody tr').filter({ hasText: text })
  const before = await count()
  await page.goto('/console/#news')
  await tab('资讯来源')
  for (const kind of ['搜索', '网页', 'RSS']) {
    const name = kind + '联调来源'
    await page.getByText('新增来源').click()
    await modal.getByLabel('来源名称').fill(name)
    if (kind === '搜索') await modal.getByLabel('采集要求').fill('验收超时')
    else {
      await modal.getByRole('combobox').click()
      await page.locator('.ant-select-item-option').filter({ hasText: kind }).click()
      await modal.getByPlaceholder('https://').fill('https://example.org/' + encodeURIComponent(kind))
    }
    await action('保存')
    await expect(row(name)).toBeVisible()
    if (kind !== '搜索') {
      await expect(row(name).getByText('抓取', { exact: true })).toHaveCount(0)
      await row(name).getByText('删除').click()
      await action('确认删除')
      await expect(row(name)).toHaveCount(0)
    }
  }
  const name = '搜索联调来源'
  await page.getByRole('link', { name: '采集中心' }).click()
  const launch = page.getByRole('button', { name: '立即采集 · ' + name })
  await expect(launch).toBeDisabled()
  await row(name).getByText('编辑', { exact: true }).click()
  await modal.getByLabel('采集间隔').fill('92')
  const frequency = page.waitForRequest(
    (r) => r.method() === 'PATCH' && r.url().includes('/admin/news-sources/'),
  )
  await action('保存计划')
  expect((await frequency).postDataJSON()).toEqual({
    expected_version: expect.any(Number),
    interval_minutes: 92,
  })
  await expect(row(name)).toContainText('92 分钟')
  await expect(launch).toBeDisabled()
  await row(name).getByRole('switch').click()
  await launch.click()
  await modal.getByText('仅预览', { exact: true }).click()
  await expect(modal.getByText(/仅预览，不发布/)).toContainText(name)
  await modal.getByLabel('本次重新回溯').fill('7')
  const failed = page.waitForResponse((r) => r.url().endsWith('/admin/news-runs') && r.status() === 202)
  await action('开始预览')
  expect((await failed).request().postDataJSON().backfill_days).toBe(7)
  const first = (await (await failed).json()).job_id
  expect(first).toBeTruthy()
  await expect(modal).not.toBeVisible()
  await page.getByRole('link', { name: '企业看板' }).click()
  await expect(page.getByRole('button', { name: '新增活动' })).toBeVisible()
  await page.getByRole('link', { name: '采集中心' }).click()
  await tab('执行记录')
  await expect(row(name)).toContainText('采集超时', { timeout: 14000 })
  await page.getByRole('link', { name: '资讯管理' }).click()
  await tab('资讯来源')
  await row(name).getByText('编辑').click()
  await modal.getByLabel('采集要求').fill('按当前配置重新预览，仅日期')
  await action('保存')
  await expect(row(name)).toContainText('按当前配置重新预览')
  await page.getByRole('link', { name: '采集中心' }).click()
  await tab('执行记录')
  await row(name).getByText('重试').click()
  const retried = page.waitForResponse(
    (r) => r.url().endsWith('/' + first + '/retry') && r.status() === 202,
  )
  await action('确认重试')
  const retryId = (await (await retried).json()).job_id
  expect(retryId).not.toBe(first)
  await page.getByText('显示全部记录').click()
  await expect(row(name)).toHaveCount(2)
  const success = row(name).filter({ hasText: '已完成' })
  await expect(success).toContainText('候选 1 条', { timeout: 14000 })
  await expect(success.getByText('重试')).toHaveCount(0)
  await success.getByText('详情').click()
  await expect(modal).toContainText(retryId)
  await expect(modal).toContainText('独立测试库算力资讯')
  await expect(modal).toContainText('2026-12-16')
  await page.keyboard.press('Escape')
  expect(await count()).toEqual(before)
})
