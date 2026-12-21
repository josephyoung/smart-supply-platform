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
    if (kind === '搜索') await modal.getByLabel('抓取指令').fill('验收超时')
    else {
      await modal.getByRole('combobox').click()
      await page.locator('.ant-select-item-option').filter({ hasText: kind }).click()
      await modal.getByPlaceholder('https://').fill('https://example.org/' + encodeURIComponent(kind))
      await modal.getByLabel('启用来源').click()
    }
    await action('保存')
    await expect(row(name)).toBeVisible()
    if (kind !== '搜索') {
      await expect(row(name).getByText('抓取', { exact: true })).toBeDisabled()
      await row(name).getByText('删除').click()
      await action('确认删除')
      await expect(row(name)).toHaveCount(0)
    }
  }
  const name = '搜索联调来源'
  await row(name).getByText('抓取', { exact: true }).click()
  await expect(modal.getByText(/仅预览，不发布/)).toContainText(name)
  const failed = page.waitForResponse((r) => r.url().endsWith('/admin/news-runs') && r.status() === 202)
  await action('开始预览')
  const first = (await (await failed).json()).job_id
  expect(first).toBeTruthy()
  await expect(modal).not.toBeVisible()
  await page.getByRole('link', { name: '企业看板' }).click()
  await expect(page.getByText('新增活动')).toBeVisible()
  await page.getByRole('link', { name: '资讯管理' }).click()
  await tab('采集任务')
  await expect(row(name)).toContainText('采集超时', { timeout: 14000 })
  await tab('资讯来源')
  await row(name).getByText('编辑').click()
  await modal.getByLabel('抓取指令').fill('按当前配置重新预览')
  await action('保存')
  await expect(row(name)).toContainText('按当前配置重新预览')
  await tab('采集任务')
  await row(name).getByText('重试').click()
  const retried = page.waitForResponse(
    (r) => r.url().endsWith('/' + first + '/retry') && r.status() === 202,
  )
  await action('确认重试')
  const retryId = (await (await retried).json()).job_id
  expect(retryId).not.toBe(first)
  await expect(row(name)).toHaveCount(2)
  const success = row(name).filter({ hasText: '成功' })
  await expect(success).toContainText('候选 1 条', { timeout: 14000 })
  await expect(success.getByText('重试')).toHaveCount(0)
  await success.getByText('查看').click()
  await expect(modal).toContainText(retryId)
  await expect(modal).toContainText('独立测试库算力资讯')
  await page.keyboard.press('Escape')
  expect(await count()).toEqual(before)
})

test('交叉汇率需核对币种、方向、来源和数值，修改后重新确认', async ({ page }) => {
  await page.goto('/console/#rates')
  const dialog = page.getByRole('dialog')
  await page.getByText('录入交叉汇率').click()
  await dialog.getByLabel('原币币种').fill('eur')
  await dialog.getByLabel('每单位原币可兑换美元').fill('1.032')
  await dialog.getByLabel('汇率来源').fill('联调录入')
  const check = () => dialog.getByText('核对汇率').click()
  await check()
  await expect(dialog.getByText(/1 EUR = 1.032 USD/)).toBeVisible()
  await dialog.getByLabel('每单位原币可兑换美元').fill('1.0345')
  await expect(dialog.getByText('确认覆盖')).toHaveCount(0)
  await check()
  await expect(dialog.getByText(/1 EUR = 1.0345 USD/)).toBeVisible()
  const response = page.waitForResponse(
    (r) => r.url().endsWith('/cross/EUR') && r.request().method() === 'PUT',
  )
  await dialog.getByText('确认覆盖').click()
  const res = await response
  expect(res.request().postDataJSON()).toEqual({ source: '联调录入', usd_per_unit: '1.0345' })
  expect(res.status()).toBe(200)
  await expect(dialog).not.toBeVisible()
})
