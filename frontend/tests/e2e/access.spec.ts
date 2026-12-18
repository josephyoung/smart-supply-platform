import { test, expect } from '@playwright/test'

test('撤掉网关认证阻止管理请求，公开客户页面可访问，五个服务只展示后端提示', async ({
  page,
  context,
}) => {
  let authorized = false
  const calls: number[] = []
  await page.route('**/admin/**', (route) => {
    const headers = route.request().headers()
    expect(headers.authorization).toBeUndefined()
    if (!authorized) delete headers['x-requested-with']
    return route.continue({ headers })
  })
  page.on('response', (r) => {
    if (new URL(r.url()).pathname.startsWith('/admin/')) calls.push(r.status())
  })
  await page.goto('/console/')
  await expect(page.getByText(/已停止管理请求/)).toBeVisible()
  expect(calls).toEqual([401])
  await page.getByRole('link', { name: '企业看板' }).click()
  await expect(page.locator('.board').getByText(/管理会话已失效/)).toBeVisible()
  expect(calls).toEqual([401])
  const customer = await context.newPage()
  const urls: string[] = []
  customer.on('request', (r) => urls.push(new URL(r.url()).pathname))
  await customer.goto('/')
  await expect(customer.locator('.model').first()).toBeVisible()
  await customer.locator('.navItem').nth(2).click()
  await expect(customer.getByText('企业优势', { exact: true })).toBeVisible()
  await customer.locator('.navItem').last().click()
  const items = (await (await customer.request.get('/v1/services')).json()).items
  expect(items.map((s: { name: string }) => s.name)).toEqual([
    '支付结算',
    '开发票',
    '物流',
    '客服',
    '售后',
  ])
  await expect(customer.locator('.shortcut')).toHaveCount(5)
  await expect(customer.locator('.profile')).toHaveText('我的')
  const count = urls.length
  for (const item of items) {
    await customer.getByRole('button', { name: item.name, exact: true }).click()
    const dialog = customer.getByRole('dialog', { name: item.name })
    await expect(dialog.getByText(item.message, { exact: true })).toBeVisible()
    await dialog.getByRole('button', { name: '关闭' }).click()
    await expect(dialog).not.toBeVisible()
  }
  expect(urls.length).toBe(count)
  expect(urls.some((url) => url.startsWith('/admin/'))).toBe(false)
  await page.getByRole('button', { name: '恢复会话' }).click()
  await expect.poll(() => calls.slice()).toEqual([401, 401])
  authorized = true
  await page.getByRole('button', { name: '恢复会话' }).click()
  await expect(page.getByRole('button', { name: '编辑企业简介' })).toBeVisible()
  expect(calls.slice(2)).toEqual([200, 200])
})

test('编辑遇到 503 暂停写入，弹窗内恢复并保留草稿', async ({ page }) => {
  let failed = 0
  await page.route('**/admin/products', (route) => {
    if (route.request().method() !== 'POST') return route.continue()
    failed++
    return route.fulfill({ status: 503, json: { detail: 'db_unavailable' } })
  })
  await page.goto('/console/')
  await page.getByRole('button', { name: '新增型号' }).click()
  const modal = page.getByRole('dialog')
  await modal.getByLabel('型号', { exact: true }).fill('应保留的本地草稿')
  await modal.getByLabel('系列').fill('独立库')
  const save = modal.getByRole('button', { name: '保存' })
  await save.click()
  await expect(modal.getByText(/已暂停写入/)).toBeVisible()
  await expect(save).toBeDisabled()
  await modal.getByRole('button', { name: '重新检查' }).click()
  await expect(save).toBeEnabled()
  await expect(modal.getByLabel('型号', { exact: true })).toHaveValue('应保留的本地草稿')
  await page.keyboard.press('Escape')
  await expect(modal).not.toBeVisible()
  expect(failed).toBe(1)
})
